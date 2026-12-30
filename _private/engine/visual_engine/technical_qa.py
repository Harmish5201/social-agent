#!/usr/bin/env python3
"""Stage 1 Deterministic Technical QA (multi-format)."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image

from .config_loader import AgentConfig

MIN_READABLE_FONT_1X = 18


def run_technical_qa(
    brief: dict[str, Any],
    output_path: Path,
    telemetry: dict[str, Any],
    cfg: AgentConfig,
) -> dict[str, Any]:
    violations: list[str] = []
    required_changes: list[str] = []
    expected_w = int(brief["format"]["width"])
    expected_h = int(brief["format"]["height"])
    safe = cfg.get_channel_config(brief["channel"])["safe_area_px"]

    file_decodes = False
    dimensions_match = False
    try:
        with Image.open(output_path) as img:
            img.verify()
        with Image.open(output_path) as img:
            actual_w, actual_h = img.size
            file_decodes = True
            dimensions_match = (actual_w == expected_w and actual_h == expected_h)
            if not dimensions_match:
                violations.append(f"VCA003: Dimensions {actual_w}x{actual_h} != expected {expected_w}x{expected_h}")
    except Exception as exc:
        violations.append(f"VCA005: Output image failed to decode ({exc})")

    safe_area_ok = True
    min_x, min_y = safe["left"], safe["top"]
    max_x, max_y = expected_w - safe["right"], expected_h - safe["bottom"]
    for box in telemetry.get("element_boxes_1x", []):
        bx0, by0, bx1, by1 = box
        if bx0 < min_x - 2 or by0 < min_y - 2 or bx1 > max_x + 2 or by1 > max_y + 2:
            safe_area_ok = False
            violations.append(f"VCA006: Element box {box} violates safe area [{min_x}, {min_y}, {max_x}, {max_y}]")
            required_changes.append("Adjust layout padding so all text and logo sit strictly inside safe area.")
            break

    no_text_overflow = not telemetry.get("text_overflow", False)
    if not no_text_overflow:
        for note in telemetry.get("overflow_notes", []):
            violations.append(f"VCA006: {note}")
        required_changes.append("Shorten supporting copy or reduce text density to eliminate overflow.")

    sizes = telemetry.get("font_sizes_used", [])
    font_size_readable = bool(sizes) and min(sizes) >= MIN_READABLE_FONT_1X
    if not font_size_readable:
        violations.append(f"VCA006: Font size dropped below readable floor ({MIN_READABLE_FONT_1X}px).")
        required_changes.append("Reduce text density to restore readable typography.")

    logo_required = any("logo" in m.lower() for m in brief.get("must_include", []))
    logo_present = telemetry.get("logo_present", False)
    logo_present_when_required = (not logo_required) or logo_present
    if not logo_present_when_required:
        violations.append("VCA007: Official brand logo missing.")
        required_changes.append("Composite official assets/brand_logo.png in footer safe area.")

    logo_not_distorted = logo_present and telemetry.get("logo_ratio_delta", 1.0) <= 0.03
    if logo_present and not logo_not_distorted:
        violations.append("VCA007: Logo aspect ratio distortion detected.")

    no_missing_asset_refs = len(telemetry.get("missing_assets", [])) == 0
    if not no_missing_asset_refs:
        violations.append(f"VCA002: Missing asset refs: {telemetry['missing_assets']}")

    technical_checks = {
        "dimensions_match": dimensions_match,
        "safe_area_ok": safe_area_ok,
        "no_text_overflow": no_text_overflow,
        "font_size_readable": font_size_readable,
        "logo_present_when_required": logo_present_when_required,
        "logo_not_distorted": logo_not_distorted,
        "file_decodes": file_decodes,
        "no_missing_asset_refs": no_missing_asset_refs,
    }
    status = "PASS" if all(technical_checks.values()) and not violations else "FAIL"
    risk_level = brief.get("claim_risk", "low")
    if risk_level not in {"low", "medium", "high"}:
        risk_level = "medium"

    return {
        "status": status,
        "technical_checks": technical_checks,
        "vision_checks": {},
        "violations": violations,
        "required_changes": required_changes,
        "risk_level": risk_level,
    }
