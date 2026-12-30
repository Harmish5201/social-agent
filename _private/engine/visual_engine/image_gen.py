#!/usr/bin/env python3
"""Multi-aspect-ratio AI Image Prompt Builder & Text-Free Background Generator."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..llm_client import call_json_llm, generate_background_image
from .config_loader import AgentConfig

IMAGE_PROMPT_VERSION = "ai_image_prompt_v1.1"
MANDATORY_NEGATIVES = "no text, no typography, no letters, no numbers, no logo, no watermark, no signature, no badges"


def build_image_prompt(
    brief: dict[str, Any],
    art_direction: dict[str, Any],
    variant: str,
    cfg: AgentConfig,
) -> tuple[str, str]:
    fmt = brief.get("format") or {}
    ar = fmt.get("aspect_ratio") or "4:5"
    is_landscape = ar == "16:9"

    if is_landscape:
        negative_space_hint = (
            "Wide horizontal composition: place the main photographic subject cleanly on the right 45% "
            "and leave calm, uncluttered softly blurred negative space on the left 55% for typography overlays."
        )
    else:
        negative_space_hint = {
            "editorial_hero": "Leave calm clean open space in the top 25% and bottom 30% for text cards, with the main visual subject clearly visible in the middle band.",
            "bottom_sheet": "Place the main visual subject clearly in the upper half (top 50%) with faces/key objects well above the midpoint, leaving calmer texture in the lower half for an overlay card.",
            "minimal_symbolic": "Minimalist atmospheric scene with strong focal metaphor in the upper-middle and dark calm negative space in the lower 40% for clean typography.",
        }.get(variant, "Leave calm negative space for layout overlays.")

    system_prompt = (
        f"{cfg.prompts['00_GLOBAL_SYSTEM']}\n\n"
        f"{cfg.prompts['06_AI_IMAGE_PROMPT_BUILDER']}\n\n"
        "Antworte strikt als JSON:\n"
        '{"image_prompt": "English photographic/editorial image generation prompt describing subject, composition, natural lighting, warm subtle amber/slate tones, depth of field, and negative space. MUST end with: no text, no logo, no watermark, no signature."}'
    )
    user_prompt = (
        f"ASPECT RATIO: {ar}\n"
        f"TOPIC / KNOWLEDGE ATOM: {brief.get('knowledge_atom')}\n"
        f"CORE MESSAGE (for visual metaphor ONLY - do NOT put any words in the image): {brief.get('core_message')}\n"
        f"USER IMAGE IDEA: {brief.get('image_direction') or ''}\n"
        f"ART DIRECTOR MOTIF BRIEF: {art_direction.get('image_prompt_brief')}\n"
        f"COMPOSITION / NEGATIVE SPACE REQUIREMENT: {negative_space_hint}\n"
        f"MUST NOT INCLUDE: {json.dumps(brief.get('must_not_include', []), ensure_ascii=False)}\n"
        "STYLE TARGET: Authentic, warm, calm editorial photography or refined modern editorial illustration for a German "
        "personal-development & NLP brand. Natural warm sunlight accents harmonizing softly with warm orange (#F28E00) "
        "and slate gray (#232F3F), never cheesy stock clichés or neon."
    )
    res, prompt_model = call_json_llm(system_prompt, user_prompt, temperature=0.35)
    prompt_text = (res.get("image_prompt") or "").strip()
    if "no text" not in prompt_text.lower() or "no logo" not in prompt_text.lower():
        prompt_text = f"{prompt_text}. Strictly {MANDATORY_NEGATIVES}."
    return prompt_text, prompt_model


def generate_and_save_background(
    brief: dict[str, Any],
    art_direction: dict[str, Any],
    variant: str,
    save_path: Path,
    cfg: AgentConfig,
) -> dict[str, Any]:
    ar = (brief.get("format") or {}).get("aspect_ratio") or "4:5"
    prompt_text, prompt_model = build_image_prompt(brief, art_direction, variant, cfg)
    img_bytes, img_model = generate_background_image(prompt_text, aspect_ratio=ar)
    save_path.parent.mkdir(parents=True, exist_ok=True)
    save_path.write_bytes(img_bytes)
    return {
        "background_path": str(save_path),
        "image_prompt": prompt_text,
        "prompt_builder_model": prompt_model,
        "generation_model": img_model,
        "generation_prompt_version": IMAGE_PROMPT_VERSION,
    }
