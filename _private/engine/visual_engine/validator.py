#!/usr/bin/env python3
"""Multi-format VisualBrief Validator."""
from __future__ import annotations

from copy import deepcopy
from typing import Any

from jsonschema import Draft202012Validator

from .config_loader import AgentConfig

VALID_RIGHTS_VALUES = {"at_publish", "verified", "not_applicable"}


def validate_visual_brief(brief: dict[str, Any], cfg: AgentConfig) -> dict[str, Any]:
    errors: list[dict[str, str]] = []
    warnings: list[str] = []
    normalized = deepcopy(brief)

    schema_validator = Draft202012Validator(cfg.schemas["visual_brief"])
    for err in sorted(schema_validator.iter_errors(brief), key=lambda e: list(e.path)):
        path = ".".join(str(p) for p in err.path) or "(root)"
        errors.append({"code": "VCA001", "field": path, "message": f"Schema violation at '{path}': {err.message}"})

    if not cfg.logo_path.is_file():
        errors.append({"code": "VCA002", "field": "brand_profile.logo", "message": f"Logo fehlt unter {cfg.logo_path}"})

    if brief.get("generated_logo") is True:
        errors.append({"code": "VCA007", "field": "generated_logo", "message": "Generatives Logo ist verboten."})

    channel = brief.get("channel", "")
    ch_cfg = cfg.get_channel_config(channel)
    if not ch_cfg or not ch_cfg.get("enabled_v1", False):
        errors.append({"code": "VCA003", "field": "channel", "message": f"Format-Kanal '{channel}' ist nicht aktiviert."})
    else:
        fmt = brief.get("format") or {}
        expected_w, expected_h = ch_cfg["default_size"]
        if fmt.get("width") != expected_w or fmt.get("height") != expected_h:
            errors.append(
                {
                    "code": "VCA003",
                    "field": "format",
                    "message": f"Kanal '{channel}' erfordert {expected_w}x{expected_h}, erhalten: {fmt.get('width')}x{fmt.get('height')}.",
                }
            )
        normalized.setdefault("format", {})["aspect_ratio"] = ch_cfg.get("aspect_ratio", "4:5")

    rights = brief.get("rights_check")
    if rights not in VALID_RIGHTS_VALUES:
        errors.append({"code": "VCA004", "field": "rights_check", "message": f"Ungültiges rights_check '{rights}'."})

    for opt in ("source_content_id", "audience", "desired_effect"):
        if not normalized.get(opt):
            normalized[opt] = "noch zu hinterlegen"
            warnings.append(f"Optionales Feld '{opt}' als 'noch zu hinterlegen' markiert.")

    if not normalized.get("claim_risk"):
        normalized["claim_risk"] = "unknown"
    normalized.setdefault("supporting_points", [])
    normalized.setdefault("source_assets", [])
    normalized.setdefault("must_include", ["official brand logo"])
    normalized.setdefault("must_not_include", [])

    return {
        "status": "PASS" if not errors else "FAIL",
        "errors": errors,
        "warnings": warnings,
        "normalized_brief": normalized if not errors else None,
    }
