#!/usr/bin/env python3
"""
Standalone Content Engine for social-agent:
- Researcher (supports both Magazine PDFs and Article URLs)
- Copywriter (Content Core + all 7 channel adapters + Editorial Memory)
- Proofreader (deterministic brand/claim regression + line-by-line German grammar check)
"""
from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config_env import BASE_DIR, BRAND_NAME, CACHE_DIR, DATA_DIR, ensure_runtime_dirs, safe_name
from .llm_client import FAST_TEXT_MODELS, call_json_llm, enforce_du_form
from .source_intake import source_raw_text

EVALS_DIR = BASE_DIR / "evals"
if str(EVALS_DIR) not in sys.path:
    sys.path.insert(0, str(EVALS_DIR))
from run_regression import check as regression_check  # noqa: E402

FEEDBACK_LOG_FILE = DATA_DIR / "feedback_log.json"

CHANNEL_CONFIGS: dict[str, dict[str, str]] = {
    "linkedin_public": {
        "name": "LinkedIn Public",
        "instructions": (
            "Professionell, substanziell, hoher Nutzwert. "
            "Ansprache: NUR Du-Form (Du, Dein), NIEMALS Sie/Ihr. "
            "CTA führt zum vollständigen kostenlosen Artikel."
        ),
        "fields": '"hook": "string", "text": "Post-Text mit klaren Absätzen", "cta": "CTA Text"',
    },
    "facebook_public": {
        "name": "Facebook Public",
        "instructions": (
            "Alltagsnah, dialogisch. Ansprache: NUR Du-Form (Du, Dein), NIEMALS Sie/Ihr. "
            "CTA führt zum vollständigen kostenlosen Artikel."
        ),
        "fields": '"archetype": "Gesprächspost", "text": "Post-Text mit Absätzen", "cta": "CTA Text"',
    },
    "xing_personal": {
        "name": "XING Personal",
        "instructions": (
            "Kompakt (unter 1000 Zeichen), beruflich relevant, persönlicher Absender. "
            "Ansprache: NUR Du-Form."
        ),
        "fields": '"text": "Kompakter Post-Text", "cta": "CTA Text"',
    },
    "instagram": {
        "name": "Instagram",
        "instructions": (
            "Visuell gedacht: Caption + Karussell-/Bildbeschreibung. Ansprache: NUR Du-Form."
        ),
        "fields": (
            '"format": "carousel", "caption": "Instagram Caption", '
            '"visual_structure": ["Folie 1", "Folie 2"], '
            '"cta": "Link in Bio zum kostenlosen Artikel"'
        ),
    },
    "x_twitter": {
        "name": "X Twitter",
        "instructions": (
            "Kurz, prägnant, auf den Punkt (maximal 260 Zeichen inkl. CTA, damit alles in einen "
            "einzelnen Post passt). Kein Hashtag-Spam. Ansprache: NUR Du-Form (Du, Dein)."
        ),
        "fields": '"text": "Kurzer, prägnanter X-Post (max. 220 Zeichen)", "cta": "Kurzer CTA zum kostenlosen Artikel"',
    },
    "threads": {
        "name": "Threads",
        "instructions": (
            "Gesprächig, nahbar, kompakt (unter 480 Zeichen). Lädt zum Antworten ein. "
            "Ansprache: NUR Du-Form (Du, Dein)."
        ),
        "fields": '"text": "Kompakter Threads-Beitrag mit Gesprächsaufhänger", "cta": "CTA zum kostenlosen Artikel"',
    },
    "reddit": {
        "name": "Reddit",
        "instructions": (
            "Authentisch, tiefgehend, hoher Mehrwert, keinerlei Werbesprache "
            "(Reddit lehnt Marketing-Ton ab). Abschluss mit echter Diskussionsfrage für die Community. "
            "Ansprache: NUR Du-Form."
        ),
        "fields": (
            '"title": "Prägnanter, neugierig machender Reddit-Titel (nicht werblich)", '
            '"text": "Substantieller Community-Beitrag mit Absätzen und Diskussionsfrage", '
            '"cta": "Dezent gehaltener Hinweis auf den kostenlosen Volltext"'
        ),
    },
}


def combine_post_copy(draft: dict[str, Any]) -> str:
    """Combines post text, CTA, and article link cleanly into a single editable text block."""
    if isinstance(draft.get("full_text"), str) and draft["full_text"].strip():
        return draft["full_text"].strip()
    base = (draft.get("text") or draft.get("caption") or "").strip()
    cta = (draft.get("cta") or "").strip()
    url = (draft.get("article_url") or draft.get("destination_url") or "").strip()

    if url and url not in cta and url not in base:
        cta = f"{cta}\n{url}".strip() if cta else url
    if cta and cta not in base:
        return f"{base}\n\n{cta}".strip() if base else cta
    return base


def _load_editorial_memory(channel: str | None = None) -> str:
    if not FEEDBACK_LOG_FILE.is_file():
        return "Keine besonderen Präferenzen oder Ausschlüsse hinterlegt."
    try:
        logs = json.loads(FEEDBACK_LOG_FILE.read_text(encoding="utf-8"))
        if not isinstance(logs, list) or not logs:
            return "Keine besonderen Präferenzen oder Ausschlüsse hinterlegt."
    except Exception:
        return "Keine besonderen Präferenzen oder Ausschlüsse hinterlegt."

    positives = [x for x in logs if x.get("action") == "more_of_this"]
    negatives = [x for x in logs if x.get("action") == "less_of_this"]
    sections: list[str] = []

    seen_titles: list[str] = []
    for item in reversed(positives):
        t = (item.get("title") or "").strip()
        if t and t not in seen_titles:
            seen_titles.append(t)
        if len(seen_titles) >= 5:
            break
    if seen_titles:
        sections.append("BEVORZUGTE THEMEN ('Mehr davon'): " + ", ".join(seen_titles))

    pos_with_text = [p for p in positives if (p.get("text") or "").strip()]
    if channel:
        same_ch = [p for p in reversed(pos_with_text) if p.get("channel") == channel][:2]
        other_ch = [p for p in reversed(pos_with_text) if p.get("channel") != channel][:1]
        selected_pos = same_ch + other_ch
    else:
        selected_pos = list(reversed(pos_with_text))[:2]

    if selected_pos:
        lines = ["STIL-VORBILDER ('Mehr davon' — orientiere dich an Tonalität, Struktur und Aufbau):"]
        for idx, ex in enumerate(selected_pos, 1):
            src_label = "vom Team bearbeitet" if ex.get("edited") else "Original freigegeben"
            ch_label = ex.get("channel", "allgemein")
            snippet = (ex.get("text") or "").strip()[:650]
            cta_str = (ex.get("cta") or "").strip()
            entry_str = f"Beispiel {idx} ({ch_label}, {src_label}):\n{snippet}"
            if cta_str:
                entry_str += f"\nCTA: {cta_str}"
            lines.append(entry_str)
        sections.append("\n\n".join(lines))

    if negatives:
        if channel:
            same_neg = [n for n in reversed(negatives) if n.get("channel") == channel][:3]
            other_neg = [n for n in reversed(negatives) if n.get("channel") != channel][:2]
            selected_neg = same_neg + other_neg
        else:
            selected_neg = list(reversed(negatives))[:5]
        lines = ["VERMEIDEN ('Weniger davon' — solche Muster, Tonalitäten oder Fehler NICHT wiederholen):"]
        for n in selected_neg:
            ch_label = n.get("channel", "allgemein")
            reason = (n.get("reason") or "").strip()
            excerpt = (n.get("text") or "").strip()[:220].replace("\n", " ")
            parts = [f"[{ch_label}]"]
            if reason:
                parts.append(f"Grund: {reason}")
            if excerpt:
                parts.append(f'Abgelehnter Ausschnitt: "{excerpt}"')
            lines.append("- " + " | ".join(parts))
        sections.append("\n".join(lines))

    return "\n\n".join(sections) if sections else "Keine besonderen Präferenzen oder Ausschlüsse hinterlegt."


def run_researcher(source_record: dict[str, Any], force: bool = False) -> tuple[dict[str, Any], bool]:
    """Performs factual & claim-caution analysis on a normalized SourceRecord (PDF or URL)."""
    ensure_runtime_dirs()
    src_id = safe_name(str(source_record.get("source_id") or "SRC"))
    cache_file = CACHE_DIR / f"{src_id}_analysis.json"

    if cache_file.is_file() and not force:
        cached = json.loads(cache_file.read_text(encoding="utf-8"))
        cached.setdefault("article_url", source_record.get("article_url") or "")
        cached.setdefault("is_magazine", bool(source_record.get("is_magazine", False)))
        cached.setdefault("source_mode", source_record.get("source_mode", "url"))
        return cached, True

    raw_text = source_raw_text(source_record, max_chars=20000)
    if not raw_text.strip():
        raise ValueError("Kein Artikeltext zur Analyse vorhanden.")

    meta_summary = {
        "source_id": src_id,
        "source_mode": source_record.get("source_mode"),
        "title": source_record.get("title"),
        "author": source_record.get("author", "noch zu verifizieren"),
        "type": source_record.get("type"),
        "url": source_record.get("url"),
        "pdf_pages": source_record.get("pdf_pages"),
    }

    sys_prompt = f"""Du bist der 'Researcher' im {BRAND_NAME} Marketing OS.
Deine Aufgabe: Analysiere den Artikeltext quellengebunden.
Trenne strikt:
- Belegte Fakten
- Modellbeschreibungen (Modelle als Modelle bezeichnen)
- Autorenerfahrungen (niemals fremde Erfahrungen dem Markenabsender zuschreiben)
- Wirksamkeits-Claims
- Wissenschaftliche Cautions und methodische Grenzen (keine Heil- oder Erfolgsversprechen)
- Veröffentlichbare Content-Angles (als Reflexionsfragen oder Nutzwert)
Output strikt als valides JSON."""

    user_prompt = f"""QUELLE_METADATA:
{json.dumps(meta_summary, ensure_ascii=False, indent=2)}

ARTIKELTEXT:
{raw_text}

Gib die Analyse nach diesem JSON-Schema zurück:
{{
  "source_id": "{src_id}",
  "title": "{source_record.get('title', 'Artikel')}",
  "author": "{source_record.get('author', 'noch zu verifizieren')}",
  "summary": "Prägnante Zusammenfassung (1-2 Sätze)",
  "facts": ["Fakt 1", "Fakt 2"],
  "model_descriptions": ["Modell 1"],
  "author_experiences": [],
  "examples": ["Beispiel aus dem Text"],
  "claims": ["Claim"],
  "cautions": ["Einschränkung/Grenze"],
  "content_angles": ["Angle 1 (als Frage)", "Angle 2", "Angle 3"],
  "excluded_material": []
}}"""

    analysis, _ = call_json_llm(sys_prompt, user_prompt, temperature=0.1, models=FAST_TEXT_MODELS)
    analysis["source_id"] = src_id
    analysis["source_mode"] = source_record.get("source_mode", "url")
    analysis["article_url"] = source_record.get("article_url") or ""
    analysis["is_magazine"] = bool(source_record.get("is_magazine", False))
    analysis["visual_file"] = source_record.get("visual_file") or ""
    analysis["start_page"] = source_record.get("start_page")

    cache_file.write_text(json.dumps(analysis, ensure_ascii=False, indent=2), encoding="utf-8")
    return analysis, False


def run_copywriter_content_core(source_data: dict[str, Any]) -> dict[str, Any]:
    """Builds the channel-neutral Content Core with active editorial memory."""
    source_id = source_data.get("source_id", "MAG-UNKNOWN")
    angles = source_data.get("content_angles") or []
    selected_angle = angles[0] if angles else source_data.get("title", "NLP Thema")
    feedback_context = _load_editorial_memory()

    sys_prompt = f"""Du bist der 'Copywriter' im {BRAND_NAME} Marketing OS.
Erzeuge den kanalneutralen Content Core.
Regeln:
- Keine erfundenen Fakten oder persönlichen Anekdoten.
- Behalte alle wissenschaftlichen Grenzen (cautions) bei.
- ANSPRACHE (STRIKT): Ausschließlich die persönliche Du-Form (Du, Dein). Falls die Quelle die Sie-Form nutzt, übersetze zwingend in Du/Dein!
- Berücksichtige das Editorial Memory ('Mehr davon' Vorbilder und 'Weniger davon' Vermeidungsregeln).
Output als valides JSON."""

    user_prompt = f"""SOURCE_ANALYSIS:
{json.dumps(source_data, ensure_ascii=False, indent=2)}

EDITORIAL MEMORY (TEAM-FEEDBACK):
{feedback_context}

Erzeuge genau einen Content Core:
{{
  "content_core_id": "CORE-{source_id}-A",
  "source_refs": ["{source_id}"],
  "topic": "{source_data.get('title', 'NLP Thema')}",
  "angle": "{selected_angle}",
  "core_message": "string (Großes Du/Dein, keine Sie-Form)",
  "key_points": ["string", "string"],
  "allowed_claims": {json.dumps(source_data.get("claims", []), ensure_ascii=False)},
  "claim_cautions": {json.dumps(source_data.get("cautions", []), ensure_ascii=False)},
  "cta_intent": "FULL_ARTICLE_FREE",
  "risk_level": "niedrig"
}}"""

    core, _ = call_json_llm(sys_prompt, user_prompt, temperature=0.2, models=FAST_TEXT_MODELS)
    if "core_message" in core and isinstance(core["core_message"], str):
        core["core_message"] = enforce_du_form(core["core_message"])
    return core


def run_copywriter_channel_adapter(
    channel: str,
    core: dict[str, Any],
    source_data: dict[str, Any],
    visual_label: str = "Artikelbild",
    article_url: str = "",
) -> dict[str, Any]:
    """Adapts Content Core to native channel format and produces unified single-box full_text."""
    if channel not in CHANNEL_CONFIGS:
        raise ValueError(f"Unbekannter Kanal: {channel}")
    cfg = CHANNEL_CONFIGS[channel]
    source_id = source_data.get("source_id", "SRC")
    feedback_context = _load_editorial_memory(channel=channel)

    sys_prompt = f"""Du bist der 'Copywriter' im {BRAND_NAME} Marketing OS für {cfg['name']}.
{cfg['instructions']}
Harte Regeln:
- Du/Dich/Dir/Dein immer großschreiben. Niemals die formelle Sie-Form (Sie, Ihnen, Ihr)!
- Keine generischen KI-Phrasen wie 'In einer Welt...'.
- CTA ausschließlich zum kostenlosen Artikel ('FULL_ARTICLE_FREE').
- Nutze die Stil-Vorbilder ('Mehr davon') als Inspiration für Tonalität & Struktur und beachte strikt alle 'Weniger davon'-Ausschlüsse.
Output strikt als JSON."""

    user_prompt = f"""VALIDATED_CONTENT_CORE:
{json.dumps(core, ensure_ascii=False, indent=2)}

EDITORIAL MEMORY (TEAM-FEEDBACK FÜR {cfg['name']}):
{feedback_context}

Erzeuge die {cfg['name']} Fassung als valides JSON:
{{
  {cfg['fields']},
  "channel": "{channel}",
  "link_target": "FULL_ARTICLE_FREE",
  "cta_rule": "FULL_ARTICLE_FREE",
  "visual_recommendation": "{visual_label}",
  "rights_check": "at_publish",
  "status": "ready_for_review"
}}"""

    draft, _ = call_json_llm(sys_prompt, user_prompt, temperature=0.2, models=FAST_TEXT_MODELS)
    for field in ("title", "text", "hook", "caption", "cta", "discussion_prompt"):
        if field in draft and isinstance(draft[field], str):
            draft[field] = enforce_du_form(draft[field])

    resolved_url = (article_url or source_data.get("article_url") or "").strip()
    draft["channel"] = channel
    draft["source_id"] = source_id
    draft["content_core_id"] = core.get("content_core_id", f"CORE-{source_id}")
    draft["link_target"] = "FULL_ARTICLE_FREE"
    draft["cta_rule"] = "FULL_ARTICLE_FREE"
    draft["rights_check"] = "at_publish"
    draft["is_magazine"] = bool(source_data.get("is_magazine", False))
    draft["article_url"] = resolved_url
    draft["destination_url"] = resolved_url
    draft["full_text"] = combine_post_copy(draft)
    return draft


def run_proofreader_qa(draft: dict[str, Any]) -> tuple[list[list[str]], list[list[str]]]:
    """Runs deterministic regression checks + formal Sie-Form detection."""
    check_obj = dict(draft)
    if isinstance(check_obj.get("full_text"), str) and check_obj["full_text"].strip():
        check_obj["text"] = check_obj["full_text"]
        check_obj["cta"] = ""
    errors, warns = regression_check(check_obj)
    full_body = combine_post_copy(draft)
    if re.search(r"\b(Sie|Ihnen|Ihre|Ihren|Ihrem|Ihr)\b", full_body):
        warns.append(("BRD003", f"Förmliche Sie-Form erkannt ({BRAND_NAME} verlangt Du-Form)"))
    return [list(e) for e in errors], [list(w) for w in warns]


def run_german_grammar_check(post_text: str, cta: str = "") -> dict[str, Any]:
    """Line-by-line German copy-editing check with concrete 1-click fixes."""
    lines = (post_text or "").splitlines()
    numbered_lines = [f"Zeile {idx}: {line}" for idx, line in enumerate(lines, 1)]
    numbered_body = "\n".join(numbered_lines) if numbered_lines else "(leer)"
    cta_line = f"\nCTA: {cta.strip()}" if (cta or "").strip() else ""

    sys_prompt = f"""Du bist ein präziser deutscher Lektor für {BRAND_NAME}.
Prüfe den Social-Media-Text streng nach aktueller deutscher Rechtschreibung, Grammatik, Zeichensetzung und Satzbau.
Zusätzliche Markenregel: 'Du', 'Dich', 'Dir', 'Dein*' werden großgeschrieben; keine formelle Sie-Form.
Wichtig:
- Melde NUR echte Fehler (Grammatik, Rechtschreibung, fehlende Kommas, falscher Kasus/Genus, unklare oder fehlerhafte Formulierung).
- Erfinde keine Fehler, wenn der Text korrekt ist.
- Gib für jeden Fehler die exakte Zeilennummer (als Zahl; oder "CTA" falls der Fehler im CTA steht), den exakten fehlerhaften Original-Ausschnitt aus dieser Zeile, eine kurze Erklärung auf Deutsch und den korrigierten Vorschlag an.
Output strikt als valides JSON."""

    user_prompt = f"""ZU PRÜFENDER TEXT:
{numbered_body}{cta_line}

Gib das Ergebnis exakt in diesem JSON-Schema zurück:
{{
  "grammar_ok": true,
  "summary": "Kurzes Fazit auf Deutsch (1 Satz)",
  "issues": [
    {{
      "line": 1,
      "original": "exakter fehlerhafter Textabschnitt aus dieser Zeile",
      "issue": "Kurze Erklärung des Grammatik-/Rechtschreibfehlers",
      "suggestion": "Korrigierte Fassung dieses Abschnitts"
    }}
  ]
}}"""

    result, _ = call_json_llm(sys_prompt, user_prompt, temperature=0.0, models=FAST_TEXT_MODELS)
    if not isinstance(result, dict):
        return {"grammar_ok": True, "summary": "Prüfung abgeschlossen.", "issues": []}
    issues = result.get("issues") or []
    return {
        "grammar_ok": len(issues) == 0,
        "summary": result.get("summary")
        or ("Keine Grammatikfehler gefunden." if not issues else f"{len(issues)} Hinweis(e) gefunden."),
        "issues": issues,
    }


def save_editorial_feedback(entry: dict[str, Any]) -> None:
    """Appends 'Mehr davon' / 'Weniger davon' feedback to permanent feedback_log.json."""
    ensure_runtime_dirs()
    data: list[dict[str, Any]] = []
    if FEEDBACK_LOG_FILE.is_file():
        try:
            loaded = json.loads(FEEDBACK_LOG_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                data = loaded
        except Exception:
            data = []
    entry.setdefault("timestamp", datetime.now(timezone.utc).isoformat())
    data.append(entry)
    FEEDBACK_LOG_FILE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
