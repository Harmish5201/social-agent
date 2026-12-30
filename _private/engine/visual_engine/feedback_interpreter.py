#!/usr/bin/env python3
"""Human Visual Feedback Interpreter & Preference Log."""
from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Any

from jsonschema import Draft202012Validator

from ..config_env import DATA_DIR, ensure_runtime_dirs
from ..llm_client import call_json_llm
from .config_loader import AgentConfig

PREF_LOG_PATH = DATA_DIR / "visual_preferences_log.json"


def load_preferences(channel: str | None = None, limit: int = 8) -> list[dict[str, Any]]:
    if not PREF_LOG_PATH.is_file():
        return []
    try:
        items = json.loads(PREF_LOG_PATH.read_text(encoding="utf-8"))
        if not isinstance(items, list):
            return []
    except Exception:
        return []
    if channel:
        items = [x for x in items if x.get("channel") in (channel, None, "")]
    return items[-limit:]


def format_preferences_for_prompt(channel: str = "social_4_5") -> str:
    entries = load_preferences(channel=channel, limit=6)
    if not entries:
        return "Keine gespeicherten Präferenz-Hinweise vorhanden."
    lines = []
    for e in entries:
        act = e.get("action", "")
        topic = e.get("topic", "")
        prefs = e.get("parsed_preferences") or []
        note = e.get("free_text") or ""
        lines.append(
            f"- [{act} | Thema: {topic}] Präferenzen: {json.dumps(prefs, ensure_ascii=False)}"
            + (f" | Hinweis: {note}" if note else "")
        )
    return "\n".join(lines)


def interpret_and_store_feedback(
    action: str,
    free_text: str | None,
    brief: dict[str, Any],
    visual_output: dict[str, Any],
    art_direction: dict[str, Any],
    cfg: AgentConfig,
) -> dict[str, Any]:
    ensure_runtime_dirs()
    parsed_prefs: list[dict[str, Any]] = []
    if action in {"change", "reject", "more_like_this"} and (free_text or action == "more_like_this"):
        system_prompt = (
            f"{cfg.prompts['00_GLOBAL_SYSTEM']}\n\n"
            f"{cfg.prompts['13_HUMAN_FEEDBACK_INTERPRETER']}\n\n"
            "Gib strikt JSON zurück:\n"
            '{"parsed_preferences": [{"dimension": "visual_family|text_density|image_type|composition|typography_mood|people_preference|color_usage|complexity", "direction": "konkreter Hinweis", "scope": "job|topic|channel"}]}'
        )
        user_prompt = (
            f"ACTION: {action}\n"
            f"FREE TEXT: {free_text or '(positiv Mehr davon)'}\n"
            f"CHANNEL: {brief.get('channel')}\n"
            f"TOPIC: {brief.get('knowledge_atom') or brief.get('headline')}\n"
            f"RENDERER: {visual_output.get('renderer')}\n"
            f"VISUAL FAMILY: {art_direction.get('visual_family')}\n"
            f"TEXT DENSITY: {art_direction.get('text_density')}"
        )
        try:
            res, _ = call_json_llm(system_prompt, user_prompt, temperature=0.1)
            raw_prefs = res.get("parsed_preferences")
            if isinstance(raw_prefs, list):
                parsed_prefs = [p for p in raw_prefs if isinstance(p, dict)]
        except Exception:
            if free_text:
                parsed_prefs = [{"dimension": "composition", "direction": free_text, "scope": "job"}]

    feedback_obj = {
        "action": action,
        "free_text": free_text if free_text else None,
        "parsed_preferences": parsed_prefs,
        "reference_visual_ids": [visual_output["visual_id"]],
    }
    Draft202012Validator(cfg.schemas["human_feedback"]).validate(feedback_obj)

    if action in {"change", "reject", "more_like_this"}:
        log: list[dict[str, Any]] = []
        if PREF_LOG_PATH.is_file():
            try:
                loaded = json.loads(PREF_LOG_PATH.read_text(encoding="utf-8"))
                if isinstance(loaded, list):
                    log = loaded
            except Exception:
                log = []
        log.append(
            {
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "channel": brief.get("channel", "social_4_5"),
                "topic": brief.get("knowledge_atom") or brief.get("headline"),
                "renderer": visual_output.get("renderer"),
                **feedback_obj,
            }
        )
        PREF_LOG_PATH.write_text(json.dumps(log, ensure_ascii=False, indent=2), encoding="utf-8")

    return feedback_obj
