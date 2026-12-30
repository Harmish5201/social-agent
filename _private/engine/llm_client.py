#!/usr/bin/env python3
"""Unified Gemini client for JSON reasoning, Vision QA, and multi-aspect image generation."""
from __future__ import annotations

import base64
import json
import os
import re
import time
from pathlib import Path
from typing import Any

from google import genai
from google.genai import types
from google.genai.errors import ClientError, ServerError

from .config_env import load_social_env

TEXT_MODELS = [
    "gemini-3.5-flash",
    "gemini-2.5-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash-lite",
]

FAST_TEXT_MODELS = [
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-2.5-flash",
    "gemini-3.6-flash",
]

VISION_MODELS = [
    "gemini-3.5-flash",
    "gemini-2.5-flash",
    "gemini-3.6-flash",
]

IMAGE_MODELS = [
    "gemini-3.1-flash-image",
    "gemini-3.1-flash-lite-image",
    "gemini-2.5-flash-image",
    "gemini-3-pro-image",
]


def _get_client(timeout_ms: int = 45_000) -> genai.Client:
    load_social_env()
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key or api_key == "CHANGE_ME":
        raise ValueError("GEMINI_API_KEY fehlt oder ist nicht in .env gesetzt.")
    return genai.Client(
        api_key=api_key,
        http_options=types.HttpOptions(timeout=timeout_ms),
    )


def strip_code_fences(text: str) -> str:
    text = (text or "").strip()
    match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text)
    return match.group(1).strip() if match else text


def enforce_du_form(text: str) -> str:
    """Enforces brand rule (BRD001): capitalize Du/Dich/Dir/Dein*."""
    pattern = r"(?<![A-Za-zÄÖÜäöüß])(du|dich|dir|dein(?:e|en|em|er|es)?)(?![A-Za-zÄÖÜäöüß])"
    return re.sub(pattern, lambda m: m.group(1).capitalize(), text)


def _parse_json_object(raw_text: str) -> dict[str, Any]:
    parsed = json.loads(strip_code_fences(raw_text or ""))
    if isinstance(parsed, list):
        if len(parsed) == 1 and isinstance(parsed[0], dict):
            return parsed[0]
        return {"items": parsed}
    if not isinstance(parsed, dict):
        raise ValueError(f"Expected JSON object, got {type(parsed).__name__}")
    return parsed


def call_json_llm(
    system_prompt: str,
    user_prompt: str,
    temperature: float = 0.2,
    models: list[str] | None = None,
    timeout_ms: int = 45_000,
) -> tuple[dict[str, Any], str]:
    client = _get_client(timeout_ms=timeout_ms)
    last_err: Exception | None = None
    for model_name in (models or TEXT_MODELS):
        for _ in range(2):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=f"SYSTEM INSTRUCTIONS:\n{system_prompt}\n\nUSER PROMPT:\n{user_prompt}",
                    config={
                        "response_mime_type": "application/json",
                        "temperature": temperature,
                    },
                )
                return _parse_json_object(response.text or ""), model_name
            except ServerError as exc:
                last_err = exc
                time.sleep(2)
            except (ClientError, json.JSONDecodeError) as exc:
                last_err = exc
                break
            except Exception as exc:
                last_err = exc
                break
    raise RuntimeError(f"Alle Gemini-Textmodelle sind fehlgeschlagen. Letzter Fehler: {last_err}")


def call_vision_json_llm(
    system_prompt: str,
    user_prompt: str,
    image_path: Path,
    temperature: float = 0.1,
    models: list[str] | None = None,
) -> tuple[dict[str, Any], str]:
    client = _get_client(timeout_ms=45_000)
    img_bytes = image_path.read_bytes()
    mime = "image/jpeg" if image_path.suffix.lower() in {".jpg", ".jpeg"} else "image/png"
    img_part = types.Part.from_bytes(data=img_bytes, mime_type=mime)
    last_err: Exception | None = None
    for model_name in (models or VISION_MODELS):
        for _ in range(2):
            try:
                response = client.models.generate_content(
                    model=model_name,
                    contents=[
                        f"SYSTEM INSTRUCTIONS:\n{system_prompt}\n\nUSER PROMPT:\n{user_prompt}",
                        img_part,
                    ],
                    config={
                        "response_mime_type": "application/json",
                        "temperature": temperature,
                    },
                )
                return _parse_json_object(response.text or ""), model_name
            except ServerError as exc:
                last_err = exc
                time.sleep(2)
            except (ClientError, json.JSONDecodeError) as exc:
                last_err = exc
                break
            except Exception as exc:
                last_err = exc
                break
    raise RuntimeError(f"Alle Gemini-Vision-Modelle sind fehlgeschlagen. Letzter Fehler: {last_err}")


def generate_background_image(
    image_prompt: str,
    aspect_ratio: str = "2:3",
    models: list[str] | None = None,
) -> tuple[bytes, str]:
    client = _get_client(timeout_ms=60_000)
    last_err: Exception | None = None
    for model_name in (models or IMAGE_MODELS):
        for _ in range(2):
            try:
                try:
                    cfg = types.GenerateContentConfig(
                        response_modalities=["IMAGE"],
                        image_config=types.ImageConfig(aspect_ratio=aspect_ratio),
                    )
                except Exception:
                    cfg = types.GenerateContentConfig(response_modalities=["IMAGE"])
                response = client.models.generate_content(
                    model=model_name,
                    contents=image_prompt,
                    config=cfg,
                )
                for cand in (response.candidates or []):
                    content = getattr(cand, "content", None)
                    for part in (getattr(content, "parts", None) or []):
                        inline = getattr(part, "inline_data", None)
                        if inline and getattr(inline, "data", None):
                            data = inline.data
                            if isinstance(data, str):
                                data = base64.b64decode(data)
                            return data, model_name
                last_err = RuntimeError(f"Modell {model_name} hat keine Bilddaten geliefert.")
                break
            except ServerError as exc:
                last_err = exc
                time.sleep(2)
            except ClientError as exc:
                last_err = exc
                break
            except Exception as exc:
                last_err = exc
                break
    raise RuntimeError(f"Alle Gemini-Bildmodelle sind fehlgeschlagen. Letzter Fehler: {last_err}")
