#!/usr/bin/env python3
"""Multi-format Art Director & Renderer Router."""
from __future__ import annotations

import json
from typing import Any

from jsonschema import Draft202012Validator

from ..llm_client import call_json_llm
from .config_loader import AgentConfig
from .feedback_interpreter import format_preferences_for_prompt

ART_DIRECTOR_VERSION = "art_director_v1.2"
VALID_RENDERERS = {"DETERMINISTIC_LAYOUT", "AI_IMAGE", "ASSET_COMPOSE", "INFOGRAPHIC", "HYBRID"}


def run_art_director(brief: dict[str, Any], cfg: AgentConfig) -> tuple[dict[str, Any], str]:
    fmt = brief.get("format") or {"width": 1080, "height": 1350, "aspect_ratio": "4:5"}
    dim_label = f"{fmt.get('width')}x{fmt.get('height')} ({fmt.get('aspect_ratio', '4:5')})"

    system_prompt = (
        f"{cfg.prompts['00_GLOBAL_SYSTEM']}\n\n"
        f"ART DIRECTOR:\n{cfg.prompts['02_ART_DIRECTOR']}\n\n"
        f"RENDERER SELECTOR:\n{cfg.prompts['03_RENDERER_SELECTOR']}\n\n"
        f"VARIANT GENERATOR:\n{cfg.prompts['08_VARIANT_GENERATOR']}\n\n"
        "Layout-Engine-Fähigkeiten:\n"
        "- Das offizielle Marken-Logo wird immer deterministisch im sauberen weißen Footer-Streifen unten platziert.\n"
        "- Bei HYBRID/AI_IMAGE nutzt die Engine wahlweise helle halbtransparente Textkarten (#FFFFFF mit #232F3F Text und #F28E00 Akzent) "
        "oder dunkle #232F3F Textkarten bzw. dunklen Verlaufs-Scrim.\n\n"
        "Gib ausschließlich valides JSON zurück:\n"
        "{\n"
        '  "renderer": "DETERMINISTIC_LAYOUT|AI_IMAGE|ASSET_COMPOSE|INFOGRAPHIC|HYBRID",\n'
        '  "visual_family": "string",\n'
        f'  "layout_strategy": "konkrete Kompositionsbeschreibung für {dim_label} (Logo im unteren Footer)",\n'
        '  "text_density": "low|medium|high",\n'
        '  "image_generation": true|false,\n'
        '  "image_prompt_brief": "knappe Motiv- und Lichtbeschreibung (OHNE Text/Logo) oder null",\n'
        '  "asset_selection": [],\n'
        '  "variant_strategy": ["editorial_hero", "bottom_sheet", "minimal_symbolic"],\n'
        '  "rationale": "Begründung der Renderer-Wahl in max. 3 Sätzen"\n'
        "}\n"
        "Varianten-Namen:\n"
        '- HYBRID / AI_IMAGE / ASSET_COMPOSE: wähle 2-3 aus ["editorial_hero", "bottom_sheet", "minimal_symbolic"].\n'
        '- INFOGRAPHIC / DETERMINISTIC_LAYOUT: wähle 2-3 aus ["information_first", "editorial_split", "minimal_symbolic"].'
    )

    clean_brief = {k: v for k, v in brief.items() if not k.startswith("_")}
    pref_hints = format_preferences_for_prompt(brief.get("channel", "social_4_5"))
    user_prompt = (
        f"VISUAL BRIEF:\n{json.dumps(clean_brief, ensure_ascii=False, indent=2)}\n\n"
        f"RENDERER RULES:\n{json.dumps(cfg.renderer_rules, ensure_ascii=False, indent=2)}\n\n"
        f"BRAND COLORS: Orange {cfg.core_orange}, Dunkelgrau {cfg.core_dark_gray}.\n"
        f"VISUAL RULES:\n{json.dumps(cfg.visual_rules, ensure_ascii=False, indent=2)}\n\n"
        f"GESPEICHERTE NUTZER-PRÄFERENZEN:\n{pref_hints}"
    )

    art_dir, model_used = call_json_llm(system_prompt, user_prompt, temperature=0.25)
    if art_dir.get("renderer") not in VALID_RENDERERS:
        art_dir["renderer"] = "HYBRID"
    if art_dir.get("text_density") not in {"low", "medium", "high"}:
        art_dir["text_density"] = "medium"
    if art_dir["renderer"] in {"HYBRID", "AI_IMAGE"}:
        art_dir["image_generation"] = True
        if not art_dir.get("image_prompt_brief"):
            art_dir["image_prompt_brief"] = (
                f"Calm editorial photograph symbolizing: {brief.get('image_direction') or brief.get('knowledge_atom') or brief['headline']}"
            )
    else:
        art_dir["image_generation"] = bool(art_dir.get("image_generation", False))

    art_dir.setdefault("asset_selection", [])
    if not isinstance(art_dir.get("variant_strategy"), list) or len(art_dir["variant_strategy"]) < 2:
        if art_dir["renderer"] in {"HYBRID", "AI_IMAGE", "ASSET_COMPOSE"}:
            art_dir["variant_strategy"] = ["editorial_hero", "bottom_sheet", "minimal_symbolic"]
        else:
            art_dir["variant_strategy"] = ["information_first", "editorial_split"]

    Draft202012Validator(cfg.schemas["art_direction"]).validate(art_dir)
    return art_dir, model_used
