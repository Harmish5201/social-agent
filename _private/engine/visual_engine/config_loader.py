#!/usr/bin/env python3
"""Loads configs, schemas, and prompts for the standalone Visual Engine."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from ..config_env import (
    ASSETS_DIR,
    BASE_DIR,
    BRAND_LOGO_FILE,
    CONFIG_DIR,
    FONTS_DIR,
    OUTPUT_ROOT,
    PROMPTS_DIR,
    SCHEMAS_DIR,
)

VISUAL_SCHEMAS_DIR = SCHEMAS_DIR / "visual"


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


class AgentConfig:
    def __init__(self) -> None:
        self.brand_profile = load_json(CONFIG_DIR / "brand_profile.json")
        self.channel_formats = load_json(CONFIG_DIR / "channel_formats.json")
        self.renderer_rules = load_json(CONFIG_DIR / "renderer_rules.json")
        self.qa_rules = load_json(CONFIG_DIR / "qa_rules.json")
        self.visual_rules = load_json(CONFIG_DIR / "visual_rules.json")
        self.status_machine = load_json(CONFIG_DIR / "status_machine.json")
        self.folder_mapping = load_json(CONFIG_DIR / "folder_mapping.json")
        self.error_codes = load_json(CONFIG_DIR / "error_codes.json")
        self.prompts = load_json(PROMPTS_DIR / "visual_creative_agent_1_0_prompts.json")
        self.schemas = {
            "visual_brief": load_json(VISUAL_SCHEMAS_DIR / "visual_brief.schema.json"),
            "art_direction": load_json(VISUAL_SCHEMAS_DIR / "art_direction.schema.json"),
            "visual_output": load_json(VISUAL_SCHEMAS_DIR / "visual_output.schema.json"),
            "qa_report": load_json(VISUAL_SCHEMAS_DIR / "qa_report.schema.json"),
            "human_feedback": load_json(VISUAL_SCHEMAS_DIR / "human_feedback.schema.json"),
        }

    @property
    def logo_path(self) -> Path:
        rel = self.brand_profile["logo"]["asset"]
        p = BASE_DIR / rel
        if p.is_file():
            return p
        return ASSETS_DIR / BRAND_LOGO_FILE

    @property
    def core_orange(self) -> str:
        return self.brand_profile["colors"]["core"]["orange"]

    @property
    def core_dark_gray(self) -> str:
        return self.brand_profile["colors"]["core"]["dark_gray"]

    def get_channel_config(self, channel: str) -> dict[str, Any] | None:
        return self.channel_formats.get(channel)
