#!/usr/bin/env python3
"""In-process Visual Engine runner for social-agent."""
from __future__ import annotations

import json
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator

from ..config_env import OUTPUT_ROOT, RENDERS_DIR, ensure_runtime_dirs, safe_name
from ..knowledge_engine import evaluate_topic_gates, topic_to_visual_brief
from .art_director import ART_DIRECTOR_VERSION, run_art_director
from .asset_resolver import resolve_assets
from .config_loader import AgentConfig, load_json
from .feedback_interpreter import interpret_and_store_feedback
from .image_gen import generate_and_save_background
from .layout_engine import LAYOUT_VERSION, LayoutEngine
from .revision_agent import plan_revision
from .technical_qa import run_technical_qa
from .validator import validate_visual_brief
from .vision_qa import merge_qa_reports, run_vision_and_meaning_qa

VARIANT_SUFFIX_MAP = {
    "editorial_hero": "A",
    "bottom_sheet": "B",
    "minimal_symbolic": "C",
    "information_first": "A",
    "editorial_split": "B",
}
PHOTO_VARIANTS = {"editorial_hero", "bottom_sheet", "minimal_symbolic"}
INFOGRAPHIC_VARIANTS = {"information_first", "editorial_split"}


def _job_bundle_paths(source_id: str, channel: str, job_id: str) -> tuple[Path, Path]:
    rel_dir = Path("100_Marketing_OS") / "DE" / safe_name(source_id) / "visuals" / safe_name(channel) / safe_name(job_id)
    return rel_dir, OUTPUT_ROOT / rel_dir


def run_visual_job(
    brief: dict[str, Any],
    num_variants: int = 1,
    force_renderer: str | None = None,
    force_variant: str | None = None,
    skip_vision_qa: bool = False,
    skip_art_director: bool = False,
) -> dict[str, Any]:
    ensure_runtime_dirs()
    cfg = AgentConfig()
    val = validate_visual_brief(brief, cfg)
    if val["status"] != "PASS":
        return {"ok": False, "stage": "BRIEF_VALIDATOR", "validation": val, "error": "Visual Brief Validierung fehlgeschlagen."}

    norm = val["normalized_brief"]
    job_id = norm["visual_job_id"]
    source_id = norm["source_content_id"]
    channel = norm["channel"]
    max_auto_revisions = int(cfg.qa_rules.get("max_auto_revisions", 2))

    if skip_art_director and force_renderer in {"DETERMINISTIC_LAYOUT", "INFOGRAPHIC"}:
        ad_model = "deterministic_fast"
        art_dir = {
            "renderer": force_renderer,
            "visual_family": "Knowledge Card",
            "layout_strategy": "Clean Card Vorschau",
            "text_density": "medium",
            "image_generation": False,
            "image_prompt_brief": None,
            "asset_selection": [],
            "variant_strategy": [force_variant or "information_first", "editorial_split"],
            "rationale": "Schnelle deterministische Clean-Card-Vorschau ohne KI-Hintergrund.",
        }
    else:
        art_dir, ad_model = run_art_director(norm, cfg)
        if force_renderer:
            art_dir["renderer"] = force_renderer
            art_dir["image_generation"] = force_renderer in {"HYBRID", "AI_IMAGE"}
            if force_renderer in {"INFOGRAPHIC", "DETERMINISTIC_LAYOUT"}:
                art_dir["variant_strategy"] = ["information_first", "editorial_split"]
            else:
                art_dir["variant_strategy"] = ["editorial_hero", "bottom_sheet", "minimal_symbolic"]

    if force_variant:
        if not force_renderer:
            if force_variant in PHOTO_VARIANTS and art_dir["renderer"] in {"INFOGRAPHIC", "DETERMINISTIC_LAYOUT"}:
                art_dir["renderer"] = "HYBRID"
                art_dir["image_generation"] = True
                if not art_dir.get("image_prompt_brief"):
                    art_dir["image_prompt_brief"] = (
                        f"Calm authentic editorial photograph symbolizing: {norm.get('image_direction') or norm['headline']}"
                    )
            elif force_variant in INFOGRAPHIC_VARIANTS and art_dir["renderer"] in {"HYBRID", "AI_IMAGE", "ASSET_COMPOSE"}:
                ctype = (norm.get("content_type") or "").lower()
                art_dir["renderer"] = "INFOGRAPHIC" if ctype == "comparison" else "DETERMINISTIC_LAYOUT"
                art_dir["image_generation"] = False
        variants = [force_variant]
    else:
        variants = art_dir.get("variant_strategy", ["editorial_hero"])[: max(1, min(3, int(num_variants)))]

    renderer = art_dir["renderer"]
    asset_res = resolve_assets(norm, art_dir)
    rel_dir, out_dir = _job_bundle_paths(source_id, channel, job_id)
    (out_dir / "metadata").mkdir(parents=True, exist_ok=True)
    (out_dir / "qa").mkdir(parents=True, exist_ok=True)

    (out_dir / "metadata" / f"{job_id}.visual_brief.json").write_text(
        json.dumps(norm, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (out_dir / "metadata" / f"{job_id}.art_direction.json").write_text(
        json.dumps({"version": ART_DIRECTOR_VERSION, "model": ad_model, **art_dir}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    letters = ["A", "B", "C"]
    engine = LayoutEngine(cfg)
    results = []

    for idx, initial_variant in enumerate(variants):
        suffix = VARIANT_SUFFIX_MAP.get(initial_variant, letters[idx]) if force_variant else letters[idx]
        visual_id = f"VIS-{job_id.replace('VJOB-', '')}-{suffix}"
        img_path = out_dir / f"{visual_id}.png"
        meta_path = out_dir / "metadata" / f"{visual_id}.visual_output.json"
        qa_path = out_dir / "qa" / f"{visual_id}.qa_report.json"

        cur_variant = initial_variant
        cur_art_dir = dict(art_dir)
        layout_adjustments: dict[str, Any] = {}
        revision_history: list[dict[str, Any]] = []
        bg_path: Path | None = None
        gen_model: str | None = None
        gen_prompt_ver: str | None = None
        extra_assets: list[str] = []
        final_qa: dict[str, Any] = {}
        final_telemetry: dict[str, Any] = {}
        escalated = False

        max_attempts = 1 if skip_art_director else (max_auto_revisions + 1)
        for attempt in range(max_attempts):
            need_new_bg = (attempt == 0) or (
                revision_history and revision_history[-1].get("regenerate_background") is True
            )
            if asset_res["selected_assets"] and attempt == 0:
                chosen = asset_res["selected_assets"][0]
                bg_path = Path(chosen["path"])
                extra_assets = [chosen["display_ref"]]
            elif need_new_bg and (asset_res["new_asset_needed"] or renderer in {"HYBRID", "AI_IMAGE"}):
                raw_bg_path = out_dir / "backgrounds" / f"{visual_id}_bg_r{attempt}.png"
                bg_info = generate_and_save_background(norm, cur_art_dir, cur_variant, raw_bg_path, cfg)
                bg_path = Path(bg_info["background_path"])
                gen_model = bg_info["generation_model"]
                gen_prompt_ver = bg_info["generation_prompt_version"]
                extra_assets = [str((rel_dir / "backgrounds" / f"{visual_id}_bg_r{attempt}.png").as_posix())]

            final_telemetry = engine.render(
                norm,
                renderer=renderer,
                output_path=img_path,
                variant=cur_variant,
                background_path=bg_path,
                extra_source_assets=extra_assets,
                layout_adjustments=layout_adjustments,
            )
            tech_qa = run_technical_qa(norm, img_path, final_telemetry, cfg)
            if skip_vision_qa:
                final_qa = tech_qa
            else:
                vision_res, _ = run_vision_and_meaning_qa(norm, cur_art_dir, img_path, cfg)
                final_qa = merge_qa_reports(tech_qa, vision_res)

            if final_qa["status"] == "PASS":
                break
            if attempt >= max_attempts - 1:
                escalated = True
                break

            rev_plan = plan_revision(norm, cur_art_dir, final_qa, cur_variant, human_note=None, cfg=cfg)
            revision_history.append({"attempt": attempt + 1, **rev_plan})
            if rev_plan.get("updated_image_prompt_brief"):
                cur_art_dir["image_prompt_brief"] = rev_plan["updated_image_prompt_brief"]
            if not force_variant and rev_plan.get("switch_variant") and rev_plan["switch_variant"] != "null":
                cur_variant = rev_plan["switch_variant"]
            if isinstance(rev_plan.get("layout_adjustments"), dict):
                layout_adjustments.update(rev_plan["layout_adjustments"])

        visual_output = {
            "visual_id": visual_id,
            "visual_job_id": job_id,
            "asset_path": str((rel_dir / f"{visual_id}.png").as_posix()),
            "width": norm["format"]["width"],
            "height": norm["format"]["height"],
            "renderer": renderer,
            "source_assets": final_telemetry["source_assets_used"],
            "generation_model": gen_model,
            "generation_prompt_version": gen_prompt_ver,
            "layout_version": LAYOUT_VERSION,
            "brand_profile_version": norm["brand_profile"],
            "qa_status": final_qa["status"],
            "rights_check": norm["rights_check"],
            "approval_status": "pending",
        }
        Draft202012Validator(cfg.schemas["qa_report"]).validate(final_qa)
        Draft202012Validator(cfg.schemas["visual_output"]).validate(visual_output)
        meta_path.write_text(json.dumps(visual_output, ensure_ascii=False, indent=2), encoding="utf-8")
        qa_path.write_text(json.dumps(final_qa, ensure_ascii=False, indent=2), encoding="utf-8")
        (out_dir / "metadata" / f"{visual_id}.render_state.json").write_text(
            json.dumps(
                {"variant": cur_variant, "bg_path": str(bg_path) if bg_path else None, "layout_adjustments": layout_adjustments},
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        results.append(
            {
                "variant": cur_variant,
                "revisions_used": len(revision_history),
                "escalated_to_human": escalated,
                "visual_output": visual_output,
                "qa_report": final_qa,
            }
        )

    return {"ok": True, "state": "READY_FOR_REVIEW", "brief": norm, "art_direction": art_dir, "variants": results}


def render_clean_card_for_topic(topic: dict[str, Any], batch_id: str) -> dict[str, Any]:
    """Fast deterministic Clean Card preview (DETERMINISTIC_LAYOUT, no AI background, no Vision QA)."""
    brief = topic_to_visual_brief(topic, batch_id)
    resp = run_visual_job(
        brief,
        num_variants=1,
        force_renderer="DETERMINISTIC_LAYOUT",
        force_variant="information_first",
        skip_vision_qa=True,
        skip_art_director=True,
    )
    if not resp.get("ok") or not resp.get("variants"):
        raise RuntimeError(resp.get("error") or "Clean Card Rendering fehlgeschlagen.")

    v0 = resp["variants"][0]
    vo = v0["visual_output"]
    src_png = OUTPUT_ROOT / vo["asset_path"]
    pin_ver = int(topic.get("pin_version", 1))
    rel_render = Path(safe_name(batch_id)) / f"{safe_name(topic['pin_id'])}_v{pin_ver}.png"
    local_png = RENDERS_DIR / rel_render
    local_png.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src_png, local_png)

    asset_record = topic["visual_brief"].setdefault("asset_record", {})
    asset_record.update(
        {
            "status": "draft_available",
            "asset_id": vo["visual_id"],
            "asset_type": f"Programmatic {vo.get('renderer')} graphic with official logo",
            "file": str(rel_render.as_posix()),
            "visual_agent_asset_path": vo["asset_path"],
            "renderer": vo.get("renderer"),
            "render_version": vo.get("layout_version"),
            "variant_style": v0.get("variant"),
            "subject_fit": topic["visual_brief"].get("image_direction") or "",
            "provenance": f"Social Agent Visual Engine ({vo.get('layout_version')}, deterministic)",
            "usage_rights_review": vo.get("rights_check", "at_publish"),
            "visual_fit_review": "pending_user_review",
            "visual_qa_status": vo.get("qa_status", "PASS"),
            "rendered_at": datetime.now(timezone.utc).isoformat(),
        }
    )
    topic["updated_at"] = datetime.now(timezone.utc).isoformat()
    gates = evaluate_topic_gates(topic)
    return {"visual_output": vo, "local_render_file": str(rel_render.as_posix()), "gates": gates}


def review_visual_action(asset_path: str, action: str, free_text: str = "") -> dict[str, Any]:
    """Handles approve / change / reject / more_like_this for a rendered visual variant."""
    cfg = AgentConfig()
    if action not in {"approve", "change", "reject", "more_like_this"}:
        return {"ok": False, "error": f"Ungültige Aktion: {action}"}
    img_path = (OUTPUT_ROOT / asset_path).resolve()
    if not str(img_path).startswith(str(OUTPUT_ROOT.resolve())) or not img_path.is_file():
        return {"ok": False, "error": "Visual-Datei nicht gefunden."}

    out_dir = img_path.parent
    visual_id = img_path.stem
    meta_path = out_dir / "metadata" / f"{visual_id}.visual_output.json"
    qa_path = out_dir / "qa" / f"{visual_id}.qa_report.json"
    state_path = out_dir / "metadata" / f"{visual_id}.render_state.json"

    vo = load_json(meta_path)
    qa = load_json(qa_path) if qa_path.is_file() else {"status": "PASS", "violations": [], "required_changes": []}
    brief_path = out_dir / "metadata" / f"{vo['visual_job_id']}.visual_brief.json"
    ad_path = out_dir / "metadata" / f"{vo['visual_job_id']}.art_direction.json"
    brief = load_json(brief_path) if brief_path.is_file() else {"channel": "social_4_5", "headline": visual_id, "core_message": ""}
    art_dir = load_json(ad_path) if ad_path.is_file() else {"renderer": vo["renderer"]}

    feedback_obj = interpret_and_store_feedback(action, free_text or None, brief, vo, art_dir, cfg)
    if action == "approve":
        vo["approval_status"] = "approved"
        meta_path.write_text(json.dumps(vo, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"ok": True, "visual_output": vo, "qa_report": qa, "feedback": feedback_obj}
    if action == "reject":
        vo["approval_status"] = "rejected"
        meta_path.write_text(json.dumps(vo, ensure_ascii=False, indent=2), encoding="utf-8")
        return {"ok": True, "visual_output": vo, "qa_report": qa, "feedback": feedback_obj}
    if action == "more_like_this":
        return {"ok": True, "visual_output": vo, "qa_report": qa, "feedback": feedback_obj}

    render_state = load_json(state_path) if state_path.is_file() else {"variant": "editorial_hero", "bg_path": None, "layout_adjustments": {}}
    cur_variant = render_state.get("variant") or "editorial_hero"
    bg_path = Path(render_state["bg_path"]) if render_state.get("bg_path") else None
    adj = dict(render_state.get("layout_adjustments") or {})

    rev_plan = plan_revision(brief, art_dir, qa, cur_variant, human_note=free_text or "Klarheit und Kontrast verbessern", cfg=cfg)
    if rev_plan.get("updated_image_prompt_brief"):
        art_dir["image_prompt_brief"] = rev_plan["updated_image_prompt_brief"]
    if rev_plan.get("switch_variant") and rev_plan["switch_variant"] != "null":
        cur_variant = rev_plan["switch_variant"]
    if isinstance(rev_plan.get("layout_adjustments"), dict):
        adj.update(rev_plan["layout_adjustments"])

    extra_assets = [a for a in vo.get("source_assets", []) if "brand_logo" not in a]
    if rev_plan.get("regenerate_background") and vo["renderer"] in {"HYBRID", "AI_IMAGE"}:
        rel_dir = Path(asset_path).parent
        raw_bg_path = out_dir / "backgrounds" / f"{visual_id}_bg_human.png"
        bg_info = generate_and_save_background(brief, art_dir, cur_variant, raw_bg_path, cfg)
        bg_path = Path(bg_info["background_path"])
        vo["generation_model"] = bg_info["generation_model"]
        vo["generation_prompt_version"] = bg_info["generation_prompt_version"]
        extra_assets = [str((rel_dir / "backgrounds" / f"{visual_id}_bg_human.png").as_posix())]

    engine = LayoutEngine(cfg)
    telemetry = engine.render(
        brief,
        renderer=vo["renderer"],
        output_path=img_path,
        variant=cur_variant,
        background_path=bg_path,
        extra_source_assets=extra_assets,
        layout_adjustments=adj,
    )
    tech_qa = run_technical_qa(brief, img_path, telemetry, cfg)
    vision_res, _ = run_vision_and_meaning_qa(brief, art_dir, img_path, cfg)
    new_qa = merge_qa_reports(tech_qa, vision_res)

    vo["source_assets"] = telemetry["source_assets_used"]
    vo["layout_version"] = LAYOUT_VERSION
    vo["qa_status"] = new_qa["status"]
    vo["approval_status"] = "pending"
    meta_path.write_text(json.dumps(vo, ensure_ascii=False, indent=2), encoding="utf-8")
    qa_path.write_text(json.dumps(new_qa, ensure_ascii=False, indent=2), encoding="utf-8")
    state_path.write_text(
        json.dumps({"variant": cur_variant, "bg_path": str(bg_path) if bg_path else None, "layout_adjustments": adj}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return {"ok": True, "visual_output": vo, "qa_report": new_qa, "feedback": feedback_obj, "revision_plan": rev_plan}
