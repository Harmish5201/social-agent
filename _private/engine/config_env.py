#!/usr/bin/env python3
"""Central path definitions, .env loader, and brand configuration."""
from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent          # .../social-agent/_private
PROJECT_ROOT = BASE_DIR.parent                             # .../social-agent

ENV_CANDIDATES = [
    PROJECT_ROOT / ".env",
    PROJECT_ROOT.parent / ".env",
]

PDF_DIR = BASE_DIR / "source_pdfs"
VISUALS_DIR = PDF_DIR / "extracted_visuals"
CUSTOM_UPLOADS_DIR = BASE_DIR / "custom_uploads"
DATA_DIR = BASE_DIR / "data"
BATCHES_DIR = DATA_DIR / "batches"
RENDERS_DIR = DATA_DIR / "renders"
CACHE_DIR = DATA_DIR / "cache"
OUTPUT_ROOT = BASE_DIR / "output"
ASSETS_DIR = BASE_DIR / "assets"
FONTS_DIR = BASE_DIR / "fonts"
CONFIG_DIR = BASE_DIR / "config"
PROMPTS_DIR = BASE_DIR / "prompts"
RULES_DIR = BASE_DIR / "rules"
SCHEMAS_DIR = BASE_DIR / "schemas"

_ENV_LOADED = False


def resolve_env_path() -> Path | None:
    explicit = os.getenv("SOCIAL_AGENT_ENV_PATH")
    if explicit:
        p = Path(explicit)
        if p.is_file():
            return p
    for cand in ENV_CANDIDATES:
        if cand.is_file():
            return cand
    return None


def load_social_env(force: bool = False) -> Path | None:
    global _ENV_LOADED
    env_path = resolve_env_path()
    if _ENV_LOADED and not force:
        return env_path
    if env_path is not None:
        load_dotenv(env_path, override=False)
    else:
        load_dotenv(override=False)
    _ENV_LOADED = True
    return env_path


def ensure_runtime_dirs() -> None:
    for d in (
        PDF_DIR,
        VISUALS_DIR,
        CUSTOM_UPLOADS_DIR,
        BATCHES_DIR,
        RENDERS_DIR,
        CACHE_DIR,
        OUTPUT_ROOT,
    ):
        d.mkdir(parents=True, exist_ok=True)


def safe_name(name: str) -> str:
    return Path(str(name or "")).name


load_social_env()

BRAND_NAME = (os.getenv("BRAND_NAME") or "Your Brand").strip()
BRAND_DOMAIN = (os.getenv("BRAND_DOMAIN") or "example.com").strip()
BRAND_URL = (os.getenv("BRAND_URL") or f"https://{BRAND_DOMAIN}").rstrip("/")
BRAND_PROFILE_ID = (os.getenv("BRAND_PROFILE_ID") or "brand_de_v1").strip()
BRAND_LOGO_FILE = (os.getenv("BRAND_LOGO_FILE") or "brand_logo.png").strip()
PRIMARY_COLOR = (os.getenv("BRAND_PRIMARY_COLOR") or "#F28E00").strip()
DARK_COLOR = (os.getenv("BRAND_DARK_COLOR") or "#232F3F").strip()
EXCLUDED_SOURCE_KEYWORD = (os.getenv("EXCLUDED_SOURCE_KEYWORD") or "").strip()
