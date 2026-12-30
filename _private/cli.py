#!/usr/bin/env python3
"""Unified JSON CLI bridge for social-agent (Content + Knowledge + Visual + SocialBu)."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
from pathlib import Path
import sys
import traceback
from typing import Any

from engine.config_env import (
    BATCHES_DIR,
    BRAND_NAME,
    CACHE_DIR,
    CUSTOM_UPLOADS_DIR,
    OUTPUT_ROOT,
    RENDERS_DIR,
    VISUALS_DIR,
    ensure_runtime_dirs,
    load_social_env,
    safe_name,
)
from engine.content_engine import (
    combine_post_copy,
    run_copywriter_channel_adapter,
    run_copywriter_content_core,
    run_german_grammar_check,
    run_proofreader_qa,
    run_researcher,
    save_editorial_feedback,
)
from engine.knowledge_engine import (
    BOARD_TITLE_V1,
    FORMAT_PRESETS,
    compose_atoms_to_topics,
    delete_topic_from_batch,
    evaluate_topic_gates,
    extract_custom_topic_atoms,
    find_topic,
    load_batch,
    log_more_of_this,
    record_human_decision,
    resolve_format_preset,
    rewrite_topic_with_instruction,
    save_batch,
    scan_source_topics,
    topic_to_visual_brief,
    update_topic_copy,
)
from engine.socialbu_client import get_socialbu_accounts, publish_to_socialbu
from engine.source_intake import (
    archivist_scan_pdf,
    ingest_unified_source,
    list_magazine_library,
    render_pdf_page,
)
from engine.visual_engine.runner import (
    render_clean_card_for_topic,
    review_visual_action,
    run_visual_job,
)

load_social_env()


def _source_cache_path(source_id: str) -> Path:
    return CACHE_DIR / f"{safe_name(source_id)}_source.json"


def _save_source_cache(src: dict[str, Any]) -> None:
    ensure_runtime_dirs()
    _source_cache_path(src["source_id"]).write_text(
        json.dumps(src, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def _load_or_ingest_source(payload: dict[str, Any]) -> dict[str, Any]:
    src_id = (payload.get("source_id") or "").strip()
    if src_id and not payload.get("force_refresh"):
        cpath = _source_cache_path(src_id)
        if cpath.is_file():
            return json.loads(cpath.read_text(encoding="utf-8"))
    src = ingest_unified_source(payload)
    if src.get("fetch_status") == "ok":
        _save_source_cache(src)
    return src


def _resolve_media_path(item: dict[str, Any]) -> Path | None:
    mtype = str(item.get("type") or "").strip().lower()
    raw = str(item.get("path") or item.get("file") or "").strip().replace("\\", "/").lstrip("/")
    if not raw or ".." in raw:
        return None
    if mtype == "magazine":
        base = VISUALS_DIR.resolve()
        cand = (VISUALS_DIR / safe_name(raw)).resolve()
    elif mtype == "custom":
        base = CUSTOM_UPLOADS_DIR.resolve()
        cand = (CUSTOM_UPLOADS_DIR / safe_name(raw)).resolve()
    elif mtype == "render":
        base = RENDERS_DIR.resolve()
        cand = (RENDERS_DIR / raw).resolve()
    elif mtype == "visual":
        base = OUTPUT_ROOT.resolve()
        cand = (OUTPUT_ROOT / raw).resolve()
    else:
        return None
    if not str(cand).startswith(str(base)) or not cand.is_file():
        return None
    return cand


# ---------- 1. Source & Library ----------

def action_list_state(payload: dict[str, Any]) -> dict[str, Any]:
    lib = list_magazine_library(selected_pdf=payload.get("pdf") or "")
    return {
        "ok": True,
        **lib,
        "format_presets": list(FORMAT_PRESETS.values()),
    }


def action_archivist_scan(payload: dict[str, Any]) -> dict[str, Any]:
    res = archivist_scan_pdf(payload["pdf"])
    return {"ok": True, "result": res}


def action_render_page(payload: dict[str, Any]) -> dict[str, Any]:
    out_name = render_pdf_page(
        pdf_name=payload["pdf"],
        segment_id=str(payload.get("segment_id") or "MAG"),
        page_num=int(payload.get("page") or 1),
    )
    return {"ok": True, "visual_file": out_name}


def action_prepare_source(payload: dict[str, Any]) -> dict[str, Any]:
    src = ingest_unified_source(payload)
    if src.get("fetch_status") != "ok":
        return {"ok": False, "error": src.get("error") or "Quelle konnte nicht gelesen werden."}
    _save_source_cache(src)
    meta = {k: v for k, v in src.items() if k != "sections"}
    meta["section_count"] = len(src.get("sections") or [])
    return {"ok": True, "source": meta}


# ---------- 2. Content Engine (Right Branch) ----------

def action_content_research(payload: dict[str, Any]) -> dict[str, Any]:
    src = _load_or_ingest_source(payload)
    if src.get("fetch_status") != "ok":
        return {"ok": False, "error": src.get("error") or "Quelle konnte nicht gelesen werden."}
    analysis, cached = run_researcher(src, force=bool(payload.get("force", False)))
    return {"ok": True, "cached": cached, "source_meta": analysis}


def action_content_core(payload: dict[str, Any]) -> dict[str, Any]:
    core = run_copywriter_content_core(payload["source_meta"])
    return {"ok": True, "core": core}


def action_content_channel_draft(payload: dict[str, Any]) -> dict[str, Any]:
    draft = run_copywriter_channel_adapter(
        channel=payload["channel"],
        core=payload["core"],
        source_data=payload["source_meta"],
        visual_label=payload.get("visual_label") or "Artikelbild",
        article_url=payload.get("article_url") or "",
    )
    errors, warns = run_proofreader_qa(draft)
    return {"ok": True, "draft": draft, "errors": errors, "warns": warns}


def action_content_proofread(payload: dict[str, Any]) -> dict[str, Any]:
    errors, warns = run_proofreader_qa(payload["draft"])
    return {"ok": True, "errors": errors, "warns": warns}


def action_content_proofread_full(payload: dict[str, Any]) -> dict[str, Any]:
    draft = payload["draft"]
    errors, warns = run_proofreader_qa(draft)
    full_text = combine_post_copy(draft)
    grammar = run_german_grammar_check(full_text, cta="")
    return {"ok": True, "errors": errors, "warns": warns, "grammar": grammar}


def action_content_feedback(payload: dict[str, Any]) -> dict[str, Any]:
    entry = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "source_id": payload.get("source_id"),
        "channel": payload.get("channel"),
        "title": payload.get("title"),
        "action": payload.get("action", "more_of_this"),
        "edited": bool(payload.get("edited", False)),
        "text": (payload.get("text") or "").strip(),
        "cta": (payload.get("cta") or "").strip(),
        "reason": (payload.get("reason") or "").strip(),
    }
    save_editorial_feedback(entry)
    return {"ok": True}


# ---------- 3. Knowledge Engine (Left Branch: L1-L3) ----------

def action_knowledge_scan(payload: dict[str, Any]) -> dict[str, Any]:
    src = _load_or_ingest_source(payload)
    if src.get("fetch_status") != "ok":
        return {"ok": False, "error": src.get("error") or "Quelle konnte nicht gelesen werden."}
    max_topics = max(1, min(10, int(payload.get("max_topics", 8))))
    atoms, model_used = scan_source_topics(src, max_topics=max_topics)
    meta = {k: v for k, v in src.items() if k != "sections"}
    return {"ok": True, "source": meta, "topics": atoms, "model": model_used}


def action_knowledge_create_batch(payload: dict[str, Any]) -> dict[str, Any]:
    src = _load_or_ingest_source(payload)
    if src.get("fetch_status") != "ok":
        return {"ok": False, "error": src.get("error") or "Quelle konnte nicht gelesen werden."}
    source_meta = {k: v for k, v in src.items() if k != "sections"}
    format_key = payload.get("format_key") or "4:5"

    selected_atoms = payload.get("selected_atoms") if isinstance(payload.get("selected_atoms"), list) else []
    custom_topic = (payload.get("custom_topic") or "").strip()
    atoms_to_compose: list[dict[str, Any]] = list(selected_atoms)
    m2_model = "scan_selected"

    if custom_topic:
        custom_atoms, m2_model = extract_custom_topic_atoms(src, custom_topic)
        atoms_to_compose.extend(custom_atoms)

    if not atoms_to_compose:
        return {"ok": False, "error": "Bitte wähle mindestens ein Thema aus oder gib ein Wunschthema ein."}

    topics, model_meta = compose_atoms_to_topics(
        source_meta=source_meta,
        atoms=atoms_to_compose,
        format_key=format_key,
        start_pin_number=1,
        m2_model=m2_model,
    )

    now = datetime.now(timezone.utc)
    bid = payload.get("batch_id") or f"BATCH-{now.strftime('%Y%m%d-%H%M%S')}"
    render_errors: list[str] = []
    for t in topics:
        try:
            render_clean_card_for_topic(t, bid)
        except Exception as exc:
            render_errors.append(f"{t.get('pin_id')}: {exc}")
        evaluate_topic_gates(t)

    batch_doc = {
        "batch_id": bid,
        "title": f"Social Knowledge Batch — {source_meta['title']}",
        "version": "2.0",
        "language": "de",
        "created_at": now.isoformat(),
        "format": resolve_format_preset(format_key),
        "scope": {
            "pin_count": len(topics),
            "source_count": 1,
            "publication_enabled": False,
            "human_approval_required": True,
        },
        "board_plan": {
            "status": "active",
            "board_title": BOARD_TITLE_V1,
            "brand_name": BRAND_NAME,
        },
        "source_record": source_meta,
        "model_meta": model_meta,
        "pins": topics,
    }
    save_batch(batch_doc)
    return {"ok": True, "batch_id": bid, "batch": batch_doc, "render_errors": render_errors}


def action_knowledge_edit_topic(payload: dict[str, Any]) -> dict[str, Any]:
    batch, path = load_batch(payload["batch_id"])
    update_topic_copy(
        batch,
        pin_id=payload["pin_id"],
        kicker=payload.get("kicker"),
        title=payload.get("title"),
        subtitle=payload.get("subtitle"),
        image_copy=payload.get("image_copy"),
        image_direction=payload.get("image_direction"),
        format_key=payload.get("format_key"),
        reviewer=payload.get("reviewer") or "team",
    )
    topic = find_topic(batch, payload["pin_id"])
    render_res = render_clean_card_for_topic(topic, batch["batch_id"])
    save_batch(batch, path)
    return {"ok": True, "render": render_res, "pin": topic}


def action_knowledge_rewrite_topic(payload: dict[str, Any]) -> dict[str, Any]:
    batch, path = load_batch(payload["batch_id"])
    rw = rewrite_topic_with_instruction(
        batch,
        pin_id=payload["pin_id"],
        instruction=payload.get("instruction", ""),
        kicker=payload.get("kicker"),
        title=payload.get("title"),
        subtitle=payload.get("subtitle"),
        image_copy=payload.get("image_copy"),
        image_direction=payload.get("image_direction"),
        reviewer=payload.get("reviewer") or "team",
    )
    topic = find_topic(batch, payload["pin_id"])
    render_res = render_clean_card_for_topic(topic, batch["batch_id"])
    save_batch(batch, path)
    return {"ok": True, "rewrite": rw, "render": render_res, "pin": topic}


def action_knowledge_more_of_this(payload: dict[str, Any]) -> dict[str, Any]:
    batch, path = load_batch(payload["batch_id"])
    entry = log_more_of_this(
        batch,
        pin_id=payload["pin_id"],
        kicker=payload.get("kicker"),
        title=payload.get("title"),
        subtitle=payload.get("subtitle"),
        image_copy=payload.get("image_copy"),
        image_direction=payload.get("image_direction"),
        reviewer=payload.get("reviewer") or "team",
    )
    save_batch(batch, path)
    return {"ok": True, "logged": entry}


def action_knowledge_delete_topic(payload: dict[str, Any]) -> dict[str, Any]:
    res = delete_topic_from_batch(payload["batch_id"], payload["pin_id"])
    return {"ok": True, **res}


def action_knowledge_approve_topic(payload: dict[str, Any]) -> dict[str, Any]:
    batch, path = load_batch(payload["batch_id"])
    topic = find_topic(batch, payload["pin_id"])
    reviewer = payload.get("reviewer") or "team"

    if any(k in payload for k in ("kicker", "title", "subtitle", "image_copy", "image_direction")):
        copy = topic.get("pin_copy") or {}
        vb = topic.get("visual_brief") or {}
        old_sub = copy.get("subtitle") if "subtitle" in copy else (topic.get("knowledge_atom_summary") or "")
        changed = (
            (payload.get("kicker") is not None and payload["kicker"].strip() != (copy.get("kicker") or "").strip())
            or (payload.get("title") is not None and payload["title"].strip() != (copy.get("title") or "").strip())
            or (payload.get("subtitle") is not None and payload["subtitle"].strip() != str(old_sub).strip())
            or (payload.get("image_copy") is not None and payload["image_copy"] != list(copy.get("image_copy") or []))
            or (
                payload.get("image_direction") is not None
                and payload["image_direction"].strip() != (vb.get("image_direction") or "").strip()
            )
        )
        if changed:
            update_topic_copy(
                batch,
                pin_id=payload["pin_id"],
                kicker=payload.get("kicker"),
                title=payload.get("title"),
                subtitle=payload.get("subtitle"),
                image_copy=payload.get("image_copy"),
                image_direction=payload.get("image_direction"),
                reviewer=reviewer,
            )
            render_clean_card_for_topic(topic, batch["batch_id"])

    if not (topic.get("visual_brief") or {}).get("asset_record", {}).get("file"):
        render_clean_card_for_topic(topic, batch["batch_id"])

    gates = record_human_decision(batch, payload["pin_id"], "approved", reviewer=reviewer)
    save_batch(batch, path)
    return {"ok": True, "gates": gates, "pin": topic}


# ---------- 4. Visual Engine (Left Branch: L4-L5) ----------

def action_visual_generate(payload: dict[str, Any]) -> dict[str, Any]:
    batch, path = load_batch(payload["batch_id"])
    topic = find_topic(batch, payload["pin_id"])
    mode = (payload.get("mode") or "auto").strip().lower()

    if mode == "copy":
        asset = (topic.get("visual_brief") or {}).get("asset_record") or {}
        if not asset.get("file"):
            render_clean_card_for_topic(topic, batch["batch_id"])
            save_batch(batch, path)
            asset = (topic.get("visual_brief") or {}).get("asset_record") or {}
        fmt = (topic.get("visual_brief") or {}).get("format") or {}
        return {
            "ok": True,
            "mode": "copy",
            "variants": [
                {
                    "variant": "clean_card_copy",
                    "image_type": "render",
                    "image_path": asset.get("file"),
                    "visual_output": {
                        "visual_id": asset.get("asset_id") or f"COPY-{topic['pin_id']}",
                        "asset_path": asset.get("file"),
                        "width": fmt.get("width", 1080),
                        "height": fmt.get("height", 1350),
                        "renderer": "DETERMINISTIC_LAYOUT",
                        "qa_status": asset.get("visual_qa_status", "PASS"),
                        "approval_status": "approved",
                    },
                    "qa_report": {"status": asset.get("visual_qa_status", "PASS"), "violations": []},
                }
            ],
        }

    brief = topic_to_visual_brief(topic, batch["batch_id"])
    if mode == "auto":
        # Exact production settings: Layout Style Auto, Variants 3 (A+B+C), Renderer Auto, Stage 2 QA On
        num_variants = 3
        force_renderer = None
        force_variant = None
        skip_vision_qa = False
    else:
        force_variant = (payload.get("layout_style") or "").strip() or None
        num_variants = 1 if force_variant else max(1, min(3, int(payload.get("variants") or 3)))
        force_renderer = (payload.get("force_renderer") or "").strip() or None
        skip_vision_qa = not bool(payload.get("run_vision_qa", True))

    res = run_visual_job(
        brief,
        num_variants=num_variants,
        force_renderer=force_renderer,
        force_variant=force_variant,
        skip_vision_qa=skip_vision_qa,
        skip_art_director=False,
    )
    if not res.get("ok"):
        return res

    for v in res.get("variants", []):
        v["image_type"] = "visual"
        v["image_path"] = v["visual_output"]["asset_path"]
    res["mode"] = mode
    return res


def action_visual_review(payload: dict[str, Any]) -> dict[str, Any]:
    res = review_visual_action(
        asset_path=payload.get("asset_path", ""),
        action=payload.get("action", ""),
        free_text=payload.get("free_text", ""),
    )
    if res.get("ok") and res.get("visual_output"):
        res["image_type"] = "visual"
        res["image_path"] = res["visual_output"]["asset_path"]
    return res


# ---------- 5. SocialBu Publishing (Center Step 5) ----------

def action_socialbu_accounts(payload: dict[str, Any]) -> dict[str, Any]:
    accounts, err = get_socialbu_accounts()
    return {"ok": err is None, "accounts": accounts, "error": err}


def action_socialbu_publish(payload: dict[str, Any]) -> dict[str, Any]:
    image_items = payload.get("image_items")
    resolved_paths: list[Path] = []
    if isinstance(image_items, list):
        for item in image_items:
            if isinstance(item, dict):
                p = _resolve_media_path(item)
                if p:
                    resolved_paths.append(p)

    ok, detail = publish_to_socialbu(
        post=payload["post"],
        account_id=int(payload["account_id"]),
        mode=payload.get("mode", "draft"),
        scheduled_utc_str=payload.get("scheduled_utc_str"),
        image_paths=resolved_paths,
        options=payload.get("options"),
    )
    err_msg = None
    if not ok:
        if isinstance(detail, dict):
            err_msg = f"SocialBu HTTP {detail.get('status_code')}: {detail.get('response', '')}"
        else:
            err_msg = str(detail)
    return {"ok": ok, "detail": detail, "error": err_msg}


ACTIONS = {
    "list_state": action_list_state,
    "archivist_scan": action_archivist_scan,
    "render_page": action_render_page,
    "prepare_source": action_prepare_source,
    "content_research": action_content_research,
    "content_core": action_content_core,
    "content_channel_draft": action_content_channel_draft,
    "content_proofread": action_content_proofread,
    "content_proofread_full": action_content_proofread_full,
    "content_feedback": action_content_feedback,
    "knowledge_scan": action_knowledge_scan,
    "knowledge_create_batch": action_knowledge_create_batch,
    "knowledge_edit_topic": action_knowledge_edit_topic,
    "knowledge_rewrite_topic": action_knowledge_rewrite_topic,
    "knowledge_more_of_this": action_knowledge_more_of_this,
    "knowledge_delete_topic": action_knowledge_delete_topic,
    "knowledge_approve_topic": action_knowledge_approve_topic,
    "visual_generate": action_visual_generate,
    "visual_review": action_visual_review,
    "socialbu_accounts": action_socialbu_accounts,
    "socialbu_publish": action_socialbu_publish,
}


def main() -> None:
    parser = argparse.ArgumentParser(description="Social Agent Unified CLI")
    parser.add_argument("--action", required=True, choices=ACTIONS.keys())
    parser.add_argument("--input", default="")
    args = parser.parse_args()

    payload: dict[str, Any] = {}
    if args.input:
        payload = json.loads(Path(args.input).read_text(encoding="utf-8"))

    try:
        result = ACTIONS[args.action](payload)
        print(json.dumps(result, ensure_ascii=False))
        sys.exit(0 if result.get("ok") else 1)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": str(exc), "trace": traceback.format_exc()}, ensure_ascii=False))
        sys.exit(1)


if __name__ == "__main__":
    main()
