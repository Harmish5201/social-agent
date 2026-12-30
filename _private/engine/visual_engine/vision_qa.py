#!/usr/bin/env python3
"""Stage 2 Vision & Semantic QA (18-point rubric)."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..llm_client import call_vision_json_llm
from .config_loader import AgentConfig

VISION_QA_VERSION = "vision_qa_v1.1"

RUBRIC_KEYS = [
    "message_fidelity",
    "three_second_comprehension",
    "mobile_readability",
    "motif_relevance",
    "brand_fit",
    "visual_quality",
    "information_design",
    "logo_integrity",
    "novelty_variety",
]

BOOLEAN_KEYS = [
    "message_understandable",
    "visual_relevant",
    "hierarchy_clear",
    "not_overloaded",
    "no_generation_artifacts",
    "no_unwanted_text",
    "brand_fit",
    "source_meaning_preserved",
]


def run_vision_and_meaning_qa(
    brief: dict[str, Any],
    art_direction: dict[str, Any],
    image_path: Path,
    cfg: AgentConfig,
) -> tuple[dict[str, Any], str]:
    fmt = brief.get("format") or {}
    dim_str = f"{fmt.get('width', 1080)}x{fmt.get('height', 1350)} ({fmt.get('aspect_ratio', '4:5')})"

    system_prompt = (
        f"{cfg.prompts['00_GLOBAL_SYSTEM']}\n\n"
        f"VISUAL CRITIC:\n{cfg.prompts['09_VISUAL_CRITIC']}\n\n"
        f"SOURCE MEANING QA:\n{cfg.prompts['11_SOURCE_MEANING_QA']}\n\n"
        "Bewerte das Bild nach der 9-Dimensionen-Rubrik (jeweils 0, 1 oder 2 Punkte; PASS erfordert KEINE 0 und Gesamt >= 14/18).\n"
        "Antworte strikt als JSON:\n"
        '{"rubric_scores": {"message_fidelity": 2, "three_second_comprehension": 2, "mobile_readability": 2, "motif_relevance": 2, "brand_fit": 2, "visual_quality": 2, "information_design": 2, "logo_integrity": 2, "novelty_variety": 2}, '
        '"checks": {"message_understandable": true, "visual_relevant": true, "hierarchy_clear": true, "not_overloaded": true, "no_generation_artifacts": true, "no_unwanted_text": true, "brand_fit": true, "source_meaning_preserved": true}, '
        '"hard_fails": {"ai_generated_text_artifact": false, "source_meaning_drift": false, "generated_or_broken_logo": false}, '
        '"violations": [], "concrete_revision_instructions": [], "summary": "Kurzes Fazit auf Deutsch (1-2 Sätze)"}'
    )
    clean_brief = {k: v for k, v in brief.items() if not k.startswith("_")}
    user_prompt = (
        f"VISUAL BRIEF:\n{json.dumps(clean_brief, ensure_ascii=False, indent=2)}\n\n"
        f"ART DIRECTION:\n{json.dumps(art_direction, ensure_ascii=False, indent=2)}\n\n"
        f"Prüfe das angehängte Social-Media-Visual ({dim_str}) streng auf alle Kriterien."
    )
    raw, model_used = call_vision_json_llm(system_prompt, user_prompt, image_path, temperature=0.1)
    scores = raw.get("rubric_scores") or {}
    clean_scores = {k: max(0, min(2, int(scores.get(k, 1)))) for k in RUBRIC_KEYS}
    total_score = sum(clean_scores.values())
    has_zero = any(v == 0 for v in clean_scores.values())
    raw_checks = raw.get("checks") or {}
    clean_checks = {k: bool(raw_checks.get(k, True)) for k in BOOLEAN_KEYS}
    hard_fails = raw.get("hard_fails") or {}
    violations = list(raw.get("violations") or [])
    revisions = list(raw.get("concrete_revision_instructions") or [])

    if hard_fails.get("ai_generated_text_artifact") or not clean_checks["no_unwanted_text"]:
        violations.append("VCA008: AI_GENERATED_TEXT_ARTIFACT detected in background image.")
        revisions.append("Regenerate background image with stronger negative constraints.")
    if hard_fails.get("source_meaning_drift") or not clean_checks["source_meaning_preserved"]:
        violations.append("VCA009: SOURCE_MEANING_DRIFT detected.")
        revisions.append("Restore exact source-grounded framing from VisualBrief.")
    if hard_fails.get("generated_or_broken_logo"):
        violations.append("VCA007: LOGO_INVALID detected by Vision QA.")

    any_hard_fail = any(bool(v) for v in hard_fails.values())
    passed = (not any_hard_fail) and (not has_zero) and (total_score >= 14) and all(clean_checks.values())
    decision = "PASS" if passed else ("FAIL" if any_hard_fail and not revisions else "REVISE")

    vision_block = {
        **clean_checks,
        "rubric_scores": clean_scores,
        "rubric_total": total_score,
        "rubric_max": 18,
        "vision_model": model_used,
        "vision_qa_version": VISION_QA_VERSION,
        "summary": raw.get("summary", ""),
    }
    return {"decision": decision, "vision_checks": vision_block, "violations": violations, "required_changes": revisions}, model_used


def merge_qa_reports(tech_qa: dict[str, Any], vision_res: dict[str, Any]) -> dict[str, Any]:
    all_violations = list(tech_qa.get("violations", [])) + list(vision_res.get("violations", []))
    all_changes = list(tech_qa.get("required_changes", [])) + list(vision_res.get("required_changes", []))
    status = ("REVISE" if all_changes else "FAIL") if tech_qa["status"] != "PASS" else vision_res["decision"]
    return {
        "status": status,
        "technical_checks": tech_qa["technical_checks"],
        "vision_checks": vision_res["vision_checks"],
        "violations": all_violations,
        "required_changes": all_changes,
        "risk_level": tech_qa["risk_level"],
    }
