#!/usr/bin/env python3
"""
SocialBu API Client for social-agent.
Supports account listing, full per-channel options sanitization,
and single or multi-image attachments (existing_attachments array).
"""
from __future__ import annotations

import base64
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import requests

from .config_env import BRAND_NAME, load_social_env
from .content_engine import combine_post_copy


def _get_api_key() -> str:
    load_social_env()
    return (os.getenv("SOCIALBU_API_KEY") or "").strip()


def get_socialbu_accounts() -> tuple[list[dict[str, Any]], str | None]:
    api_key = _get_api_key()
    if not api_key or api_key == "CHANGE_ME":
        return [], "SOCIALBU_API_KEY fehlt in .env"
    headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
    try:
        res = requests.get("https://socialbu.com/api/v1/accounts", headers=headers, timeout=12)
        if res.status_code == 200:
            data = res.json()
            accounts = data if isinstance(data, list) else data.get("data", data.get("accounts", []))
            return accounts, None
        return [], f"HTTP {res.status_code}"
    except Exception as exc:
        return [], str(exc)


def upload_image_to_socialbu(image_path: Path) -> str | None:
    api_key = _get_api_key()
    if not api_key or not image_path or not image_path.is_file():
        return None
    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }
    ext = image_path.suffix.lower()
    mime = "image/jpeg" if ext in (".jpg", ".jpeg") else "image/png"
    b64_str = base64.b64encode(image_path.read_bytes()).decode("utf-8")
    data_url = f"data:{mime};base64,{b64_str}"
    try:
        res = requests.post(
            "https://socialbu.com/api/v1/upload_media_by_url",
            headers=headers,
            json={"url": data_url},
            timeout=35,
        )
        if res.status_code in (200, 201):
            data = res.json()
            return data.get("upload_token") or (data.get("data") or {}).get("upload_token")
    except Exception:
        pass
    return None


def _clean_threaded_replies(raw_replies: Any) -> list[dict[str, str]] | None:
    if not isinstance(raw_replies, list):
        return None
    cleaned: list[dict[str, str]] = []
    for item in raw_replies:
        if isinstance(item, dict):
            txt = str(item.get("text") or "").strip()
            if txt:
                cleaned.append({"text": txt})
        elif isinstance(item, str) and item.strip():
            cleaned.append({"text": item.strip()})
    return cleaned if cleaned else None


def sanitize_socialbu_options(channel: str, raw_options: Any, post: dict[str, Any]) -> dict[str, Any]:
    """Normalizes exact SocialBu API options per channel."""
    opts = raw_options if isinstance(raw_options, dict) else {}
    clean: dict[str, Any] = {}

    if channel == "instagram":
        raw_collabs = str(opts.get("collaborators") or "")
        usernames: list[str] = []
        for part in raw_collabs.split(","):
            u = part.strip().lstrip("@").strip()
            if u and u not in usernames:
                usernames.append(u)
        if usernames:
            clean["collaborators"] = ",".join(usernames[:5])[:200]
        comment = str(opts.get("comment") or "").strip()
        if comment:
            clean["comment"] = comment[:2000]
        for bkey in (
            "post_as_story",
            "share_reel_to_feed",
            "post_as_trial_reel",
            "trial_reel_graduation_strategy",
            "is_ai_generated",
        ):
            if opts.get(bkey) is True:
                clean[bkey] = True

    elif channel == "linkedin_public":
        comment = str(opts.get("comment") or "").strip()
        if comment:
            clean["comment"] = comment
        poll = opts.get("poll")
        if isinstance(poll, dict):
            q = str(poll.get("question") or "").strip()[:140]
            raw_choices = poll.get("options") or []
            choices: list[dict[str, str]] = []
            for c in raw_choices:
                txt = str(c.get("text") if isinstance(c, dict) else c).strip()[:30]
                if txt:
                    choices.append({"text": txt})
            if q and len(choices) >= 2:
                dur = "THREE_DAYS"
                if isinstance(poll.get("settings"), dict):
                    d_val = str(poll["settings"].get("duration") or "").strip()
                    if d_val in ("ONE_DAY", "THREE_DAYS", "SEVEN_DAYS", "FOURTEEN_DAYS"):
                        dur = d_val
                clean["poll"] = {
                    "question": q,
                    "options": choices[:4],
                    "settings": {"duration": dur},
                }

    elif channel == "facebook_public":
        comment = str(opts.get("comment") or "").strip()
        if comment:
            clean["comment"] = comment
        for bkey in ("post_as_story", "post_as_reel", "is_ai_generated"):
            if opts.get(bkey) is True:
                clean[bkey] = True

    elif channel == "x_twitter":
        for bkey in ("made_with_ai", "paid_partnership"):
            if opts.get(bkey) is True:
                clean[bkey] = True
        replies = _clean_threaded_replies(opts.get("threaded_replies"))
        if replies:
            clean["threaded_replies"] = replies

    elif channel == "threads":
        rc = str(opts.get("reply_control") or "").strip()
        if rc in ("accounts_you_follow", "mentioned_only"):
            clean["reply_control"] = rc
        if opts.get("is_made_with_ai") is True:
            clean["is_made_with_ai"] = True
        replies = _clean_threaded_replies(opts.get("threaded_replies"))
        if replies:
            clean["threaded_replies"] = replies

    elif channel == "reddit":
        title = str(opts.get("title") or post.get("title") or post.get("hook") or "").strip()
        if not title:
            body_text = combine_post_copy(post)
            first_line = body_text.splitlines()[0] if body_text else BRAND_NAME
            title = first_line[:120].strip()
        if title:
            clean["title"] = title
        comment = str(opts.get("comment") or "").strip()
        if comment:
            clean["comment"] = comment
        for bkey in ("is_spoiler", "is_nsfw"):
            if opts.get(bkey) is True:
                clean[bkey] = True
        raw_flair = opts.get("flair_id")
        if raw_flair is not None and str(raw_flair).strip() != "":
            try:
                clean["flair_id"] = int(str(raw_flair).strip())
            except ValueError:
                pass

    return clean


def publish_to_socialbu(
    post: dict[str, Any],
    account_id: int,
    mode: str = "draft",
    scheduled_utc_str: str | None = None,
    image_paths: list[Path] | None = None,
    options: dict[str, Any] | None = None,
) -> tuple[bool, dict[str, Any] | str]:
    api_key = _get_api_key()
    if not api_key or api_key == "CHANGE_ME":
        return False, "SOCIALBU_API_KEY fehlt in .env."

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
        "Accept": "application/json",
    }

    content = combine_post_copy(post)

    if mode == "now":
        pub_time = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
        is_draft = False
    elif mode == "schedule" and scheduled_utc_str:
        pub_time = scheduled_utc_str
        is_draft = False
    else:
        pub_time = (datetime.now(timezone.utc) + timedelta(days=1)).strftime("%Y-%m-%d 10:00:00")
        is_draft = True

    payload: dict[str, Any] = {
        "accounts": [int(account_id)],
        "content": content,
        "publish_at": pub_time,
        "draft": is_draft,
    }

    attachments: list[dict[str, str]] = []
    for p in (image_paths or []):
        if p and p.is_file():
            token = upload_image_to_socialbu(p)
            if token:
                attachments.append({"upload_token": token})
            else:
                return False, f"Bild-Upload zu SocialBu fehlgeschlagen: {p.name}"

    if attachments:
        payload["existing_attachments"] = attachments

    channel = str(post.get("channel") or "")
    clean_options = sanitize_socialbu_options(channel, options, post)
    if clean_options:
        payload["options"] = clean_options

    try:
        res = requests.post("https://socialbu.com/api/v1/posts", headers=headers, json=payload, timeout=30)
        ok = res.status_code in (200, 201)
        return ok, {
            "status_code": res.status_code,
            "response": res.text,
            "image_attached": len(attachments) > 0,
            "images_attached": len(attachments),
            "options_sent": list(clean_options.keys()),
        }
    except Exception as exc:
        return False, str(exc)
