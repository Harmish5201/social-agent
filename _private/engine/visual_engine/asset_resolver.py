#!/usr/bin/env python3
"""Asset Resolver: evaluates existing source photos vs. generating a new AI background."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from PIL import Image

from ..config_env import BASE_DIR


def resolve_assets(brief: dict[str, Any], art_direction: dict[str, Any]) -> dict[str, Any]:
    candidates = brief.get("source_assets") or []
    renderer = art_direction.get("renderer", "HYBRID")
    selected: list[dict[str, Any]] = []
    rejected: list[dict[str, str]] = []
    person_driven = any(
        kw in ((brief.get("knowledge_atom") or "") + " " + (brief.get("content_type") or "")).lower()
        for kw in ("interview", "autor", "speaker", "biografie", "portrait")
    )

    for item in candidates:
        if isinstance(item, str):
            item = {"path": item, "rights_check": brief.get("rights_check", "at_publish")}
        raw_path = item.get("path") or item.get("file") or ""
        role = (item.get("role") or "").lower()
        rights = item.get("rights_check") or brief.get("rights_check")
        if not raw_path:
            rejected.append({"asset": str(item), "reason": "Missing asset path."})
            continue
        resolved = Path(raw_path) if Path(raw_path).is_absolute() else (BASE_DIR / raw_path)
        if not resolved.is_file():
            rejected.append({"asset": raw_path, "reason": "Asset file not found."})
            continue
        if "portrait" in role and not person_driven:
            rejected.append({"asset": raw_path, "reason": "Portrait deprioritized for non-person content."})
            continue
        if not rights:
            rejected.append({"asset": raw_path, "reason": "VCA004: Missing rights_check metadata."})
            continue
        try:
            with Image.open(resolved) as img:
                w, h = img.size
                if w < 600 or h < 400:
                    rejected.append({"asset": raw_path, "reason": f"Resolution too low ({w}x{h})."})
                    continue
        except Exception as exc:
            rejected.append({"asset": raw_path, "reason": f"Unreadable image: {exc}"})
            continue
        selected.append({"path": str(resolved), "display_ref": raw_path, "rights_check": rights, "role": role or "editorial_photo"})

    needs_photo = renderer in {"HYBRID", "AI_IMAGE", "ASSET_COMPOSE"} or art_direction.get("image_generation") is True
    return {
        "selected_assets": selected,
        "rejected_assets_with_reason": rejected,
        "new_asset_needed": needs_photo and len(selected) == 0,
    }
