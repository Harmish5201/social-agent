#!/usr/bin/env python3
"""Revision Agent: translates QA or human feedback into targeted render fixes."""
from __future__ import annotations

import json
from typing import Any

from ..llm_client import call_json_llm
from .config_loader import AgentConfig

REVISION_AGENT_VERSION = "revision_agent_v1.1"


def plan_revision(
    brief: dict[str, Any],
    art_direction: dict[str, Any],
    qa_report: dict[str, Any],
    current_variant: str,
    human_note: str | None,
    cfg: AgentConfig,
) -> dict[str, Any]:
    system_prompt = (
        f"{cfg.prompts['00_GLOBAL_SYSTEM']}\n\n"
        f"{cfg.prompts['12_REVISION_AGENT']}\n\n"
        "Übersetze die beanstandeten Punkte oder Nutzerfeedback in gezielte technische Anpassungen als striktes JSON:\n"
        '{"regenerate_background": true|false, "updated_image_prompt_brief": "verbesserte Motivbeschreibung oder null", '
        '"switch_variant": "editorial_hero|bottom_sheet|minimal_symbolic|information_first|editorial_split|null", '
        '"layout_adjustments": {"reduce_text_density": false, "calm_style": false, "dark_cards": false, "extra_caution_footer": null}, '
        '"revision_summary": "Kurze Begründung (1 Satz)"}'
    )
    user_prompt = (
        f"CURRENT VARIANT: {current_variant}\n"
        f"BRIEF HEADLINE & CORE: {brief['headline']} | {brief['core_message']}\n"
        f"CLAIM RISK: {brief.get('claim_risk')}\n"
        f"ART DIRECTION: {json.dumps(art_direction, ensure_ascii=False)}\n"
        f"QA VIOLATIONS: {json.dumps(qa_report.get('violations', []), ensure_ascii=False)}\n"
        f"REQUIRED CHANGES: {json.dumps(qa_report.get('required_changes', []), ensure_ascii=False)}\n"
        f"HUMAN FEEDBACK: {human_note or 'none'}"
    )
    plan, model_used = call_json_llm(system_prompt, user_prompt, temperature=0.15)
    plan["revision_model"] = model_used
    plan["revision_agent_version"] = REVISION_AGENT_VERSION
    return plan
