#!/usr/bin/env python3
"""
Standalone Knowledge Engine for social-agent:
- Scans Magazine PDFs or Article URLs for distinct knowledge topics
- Extracts optional user-specified custom topics
- Composes structured on-image copy + image direction in any chosen format preset
- Runs 6-gate QA (schema, evidence, standalone value, destination, copy, visual/approval)
- Manages topic editing, AI rewrite ('Ändern'), learning memory ('Mehr davon'), deletion ('Verwerfen')
- Builds schema-valid VisualBrief payloads for the Multi-Format Visual Engine
"""
from __future__ import annotations

from copy import deepcopy
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from typing import Any

from jsonschema import Draft202012Validator

from .config_env import (
    BATCHES_DIR,
    BRAND_NAME,
    BRAND_PROFILE_ID,
    DARK_COLOR,
    DATA_DIR,
    PRIMARY_COLOR,
    RENDERS_DIR,
    SCHEMAS_DIR,
    ensure_runtime_dirs,
    safe_name,
)
from .llm_client import call_json_llm, enforce_du_form
from .source_intake import format_source_for_prompt

LEARNING_FILE = DATA_DIR / "learning_memory.json"
PIN_SCHEMA_PATH = SCHEMAS_DIR / "knowledge" / "pinterest_pin.schema.json"

BOARD_TITLE_V1 = "NLP-Wissen & Übungen"

FORMAT_PRESETS: dict[str, dict[str, Any]] = {
    "1:1": {
        "key": "1:1",
        "channel_key": "social_1_1",
        "aspect_ratio": "1:1",
        "width": 1080,
        "height": 1080,
        "label": "Quadrat (1:1)",
    },
    "4:5": {
        "key": "4:5",
        "channel_key": "social_4_5",
        "aspect_ratio": "4:5",
        "width": 1080,
        "height": 1350,
        "label": "Hochformat (4:5)",
    },
    "2:3": {
        "key": "2:3",
        "channel_key": "pinterest",
        "aspect_ratio": "2:3",
        "width": 1000,
        "height": 1500,
        "label": "Vertikal (2:3)",
    },
    "16:9": {
        "key": "16:9",
        "channel_key": "social_16_9",
        "aspect_ratio": "16:9",
        "width": 1200,
        "height": 675,
        "label": "Querformat (16:9)",
    },
    "9:16": {
        "key": "9:16",
        "channel_key": "social_9_16",
        "aspect_ratio": "9:16",
        "width": 1080,
        "height": 1920,
        "label": "Story / Reel (9:16)",
    },
}

ARCHETYPE_TO_CONTENT_TYPE = {
    "comparison": "comparison",
    "steps": "checklist",
    "checklist": "checklist",
    "framework": "model",
    "exercise": "reflection",
    "question_answer": "reflection",
    "decision_guide": "knowledge_card",
    "example": "knowledge_card",
    "definition": "knowledge_card",
    "misconception": "knowledge_card",
}

META_COPY_PATTERNS = [
    r"\bder\s+(?:artikel|beitrag|text|autor|lexikonartikel)\s+(?:beschreibt|erklärt|zeigt|nennt|empfiehlt|stellt|skizziert|führt|weist|grenzt|lädt)\b",
    r"\bdas\s+e-?book\s+(?:beschreibt|nennt|schlägt|führt|empfiehlt|stellt|leitet)\b",
    r"\bdie\s+(?:quelle|bibliotheksseite|seite)\s+(?:beschreibt|erklärt|nennt|zeigt|stellt|weist|führt)\b",
    r"\bim\s+(?:artikel|magazinartikel|beitrag|e-?book)\s+(?:wird|werden|vorgestellt|beschrieben)\b",
]

OVERCLAIM_PATTERNS = [
    r"\bwissenschaftlich\s+bewiesen\b",
    r"\bgarantiert(?:e|er|es|en)?\s+(?:erfolg|wirkung|heilung|lösung)\b",
    r"\bheilt\s+(?:zuverlässig|sofort|dauerhaft)\b",
    r"\bfunktioniert\s+immer\b",
]

LOWERCASE_DU_RE = re.compile(
    r"(?<![A-Za-zÄÖÜäöüß])(du|dich|dir|dein(?:e|en|em|er|es)?)(?![A-Za-zÄÖÜäöüß])"
)

STEUERPROMPT = f"""Du bist der Knowledge Agent für {BRAND_NAME}.
Erstelle deutschsprachige Social-Media-Wissensthemen als eigenständige, nützliche Lernstücke für visuelle Grafiken.
Der verlinkte Artikel ist optionale Vertiefung, nicht der eigentliche Bild-Inhalt.

HARTE REGELN:
1. Quellenbindung: Arbeite ausschließlich mit der übergebenen Quelle. Erfinde keine Fakten, Studien oder Schritte. Erhalte pro Thema die exakte Fundstelle (locator aus den [Abschnitt/S. X]-Markern).
2. Eigenständiger Lernnutzen: Jedes Thema muss ohne Klick einen konkreten Impuls, einen erhellenden Gedanken oder einen anwendbaren Ablauf liefern. Eine bloße Überschrift oder unkommentierte Stichwortliste genügt NICHT!
   - Ein Ablauf nennt nachvollziehbare Schritte.
   - Ein Impuls gibt eine konkrete Beobachtungs-, Reflexions- oder Entscheidungsfrage mit.
3. Kein Metakommentar zur Quelle: VERBOTEN sind Formulierungen wie "Der Artikel beschreibt...", "Im Beitrag wird erklärt...", "Die Quelle zeigt...", "Der Autor schreibt..." in Titel oder Bildtext. Formuliere direkt aus dem Wissen heraus!
4. Direkte Ansprache: Schreibe Du, Dich, Dir, Dein, Deine, Deinen, Deinem, Deiner, Deines IMMER groß. Niemals förmliches "Sie".
5. Wirkungs- & Claim-Schutz: Keine unbelegten oder garantierten Wirkversprechen (kein "löst sofort", "garantiert Erfolg", "wissenschaftlich bewiesen"). Formuliere Übungen als einladenden Vorschlag. Bei heiklen Themen setze entsprechende editorial_flags.
6. Suchintention: evidence_type MUSS immer "editorial_hypothesis" sein.
7. Visual Brief: Beschreibe für jedes Thema eine konkrete, thematisch passende Bildszene oder Bildmetapher (keine generische Deko, kein Text/Logo im Bildmotiv).
   - Marke: {BRAND_NAME}, Primärfarbe {PRIMARY_COLOR}, Dunkel {DARK_COLOR}, Original-Logo unverändert.
8. Keine Duplikate: Jedes Thema aus derselben Quelle beleuchtet einen klar abgrenzbaren Wissensaspekt."""


def resolve_format_preset(format_key: str | None = None) -> dict[str, Any]:
    key = (format_key or "4:5").strip()
    if key in FORMAT_PRESETS:
        return dict(FORMAT_PRESETS[key])
    for preset in FORMAT_PRESETS.values():
        if preset["channel_key"] == key:
            return dict(preset)
    return dict(FORMAT_PRESETS["4:5"])


def _load_compatible_schema() -> dict[str, Any]:
    schema = deepcopy(json.loads(PIN_SCHEMA_PATH.read_text(encoding="utf-8")))
    try:
        schema["properties"]["visual_brief"]["properties"]["asset_record"]["properties"]["asset_type"]["type"] = [
            "string",
            "null",
        ]
    except KeyError:
        pass
    try:
        schema["properties"]["qa"]["properties"]["editorial_flags"]["items"] = {
            "type": ["string", "object"]
        }
    except KeyError:
        pass
    try:
        fmt_props = schema["properties"]["visual_brief"]["properties"]["format"]["properties"]
        fmt_props["aspect_ratio"] = {"type": "string", "enum": list(FORMAT_PRESETS.keys())}
        fmt_props["width"] = {"type": "integer", "minimum": 400}
        fmt_props["height"] = {"type": "integer", "minimum": 400}
    except KeyError:
        pass
    return schema


def evaluate_topic_gates(topic: dict[str, Any]) -> dict[str, Any]:
    """Runs all 6 QA gates on a Topic Record and updates qa/workflow_status in-place."""
    schema_errors: list[str] = []
    if PIN_SCHEMA_PATH.is_file():
        validator = Draft202012Validator(_load_compatible_schema())
        for err in validator.iter_errors(topic):
            loc = ".".join(str(p) for p in err.path) or "(root)"
            schema_errors.append(f"Schema ({loc}): {err.message}")

    # Gate 1: Evidence & Traceability
    src = topic.get("source") or {}
    ev_issues: list[str] = []
    if not str(src.get("url", "")).startswith(("http://", "https://")):
        ev_issues.append("Fehlende oder ungültige Quell-URL.")
    if not str(src.get("locator", "")).strip():
        ev_issues.append("Fehlende Fundstelle (source.locator).")
    if not str(topic.get("knowledge_atom_summary", "")).strip():
        ev_issues.append("Fehlende knowledge_atom_summary.")
    if (topic.get("search_intent") or {}).get("evidence_type") not in {
        "editorial_hypothesis",
        "search_data",
        "user_provided",
    }:
        ev_issues.append("Ungültiger search_intent.evidence_type.")

    # Gate 2: Standalone Depth Value
    copy = topic.get("pin_copy") or {}
    img_lines = [str(x).strip() for x in (copy.get("image_copy") or []) if str(x).strip()]
    depth_issues: list[str] = []
    total_words = sum(len(line.split()) for line in img_lines)
    if len(img_lines) < 2:
        depth_issues.append("Zu dünner Bildtext (< 2 Textblöcke); bietet keinen eigenständigen Lernnutzen.")
    elif total_words < 8 and not any("?" in line for line in img_lines):
        depth_issues.append(
            "Stichwortliste ohne konkreten Nutzen erkannt (< 8 Wörter und keine Reflexionsfrage). Bitte konkretisieren."
        )

    # Gate 3: Destination Match
    dest = topic.get("destination_match") or {}
    dest_issues: list[str] = []
    if not str(dest.get("url", "")).startswith(("http://", "https://")):
        dest_issues.append("Ungültige Ziel-URL (destination_match.url).")
    if dest.get("status") not in {"matched_to_source", "matched_verified"}:
        dest_issues.append(f"Zielseite nicht verifiziert ({dest.get('status')}).")

    # Gate 4: Copy Quality (No Meta-Copy, Du-Form, Claim Safety)
    copy_issues: list[str] = []
    combined_copy = "\n".join([copy.get("title", ""), *img_lines])
    lower_copy = combined_copy.lower()
    for pat in META_COPY_PATTERNS:
        if re.search(pat, lower_copy):
            copy_issues.append("Metakommentar zur Quelle erkannt (z.B. 'Der Artikel beschreibt...'). Direkt formulieren.")
            break
    for pat in OVERCLAIM_PATTERNS:
        if re.search(pat, lower_copy):
            copy_issues.append("Unbelegtes oder garantiertes Wirkversprechen erkannt.")
            break
    if LOWERCASE_DU_RE.search(combined_copy):
        copy_issues.append("Kleingeschriebenes du/dich/dir/dein erkannt (muss großgeschrieben werden).")

    # Gate 5: Visual Spec & Asset Rights (Multi-format)
    vb = topic.get("visual_brief") or {}
    fmt = vb.get("format") or {}
    asset = vb.get("asset_record") or {}
    visual_spec_issues: list[str] = []
    visual_asset_issues: list[str] = []

    ar = str(fmt.get("aspect_ratio") or "")
    preset = FORMAT_PRESETS.get(ar)
    if not preset or fmt.get("width") != preset["width"] or fmt.get("height") != preset["height"]:
        visual_spec_issues.append(
            f"Ungültiges Format ({ar} / {fmt.get('width')}x{fmt.get('height')}). Erlaubt: {', '.join(FORMAT_PRESETS.keys())}."
        )
    if not str(vb.get("image_direction", "")).strip():
        visual_spec_issues.append("Fehlende konkrete Bildidee (image_direction).")
    if not asset.get("file"):
        visual_asset_issues.append("Noch kein Vorschau-Bild gerendert.")
    if asset.get("visual_qa_status") and asset.get("visual_qa_status") != "PASS":
        visual_asset_issues.append(f"Visual-QA nicht bestanden ({asset.get('visual_qa_status')}).")
    if asset.get("usage_rights_review") not in {"approved", "at_publish", "verified"}:
        visual_asset_issues.append(f"Nutzungsrechte-Prüfung offen ({asset.get('usage_rights_review')}).")

    # Gate 6: Human Approval
    qa_obj = topic.setdefault("qa", {})
    approval_issues: list[str] = []
    if qa_obj.get("approval_required_before_publish") is not True:
        approval_issues.append("approval_required_before_publish muss true bleiben.")
    if qa_obj.get("approval_status") != "approved":
        approval_issues.append("Persönliche Freigabe steht noch aus.")

    gates = {
        "schema": {"pass": not schema_errors, "issues": schema_errors},
        "evidence": {"pass": not ev_issues, "issues": ev_issues},
        "standalone_value": {"pass": not depth_issues, "issues": depth_issues},
        "destination": {"pass": not dest_issues, "issues": dest_issues},
        "copy": {"pass": not copy_issues, "issues": copy_issues},
        "visual_spec": {"pass": not visual_spec_issues, "issues": visual_spec_issues},
        "visual_asset_and_rights": {"pass": not visual_asset_issues, "issues": visual_asset_issues},
        "human_approval": {"pass": not approval_issues, "issues": approval_issues},
    }
    editorial_ok = all(
        gates[k]["pass"] for k in ("schema", "evidence", "standalone_value", "destination", "copy", "visual_spec")
    )
    export_ready = editorial_ok and gates["visual_asset_and_rights"]["pass"] and gates["human_approval"]["pass"]

    qa_obj["gates"] = gates
    qa_obj["depth_review_status"] = "passed" if gates["standalone_value"]["pass"] else "needs_revision"
    qa_obj["qa_status"] = "pass" if editorial_ok else "needs_revision"

    if not gates["evidence"]["pass"] or not gates["destination"]["pass"]:
        topic["workflow_status"] = "blocked"
    elif not editorial_ok:
        topic["workflow_status"] = "needs_revision"
    elif qa_obj.get("approval_status") == "rejected":
        topic["workflow_status"] = "rejected"
    elif export_ready:
        topic["workflow_status"] = "export_ready"
    else:
        topic["workflow_status"] = "approval_pending"

    return {
        "pin_id": topic.get("pin_id"),
        "editorial_qa_pass": editorial_ok,
        "export_ready": export_ready,
        "workflow_status": topic["workflow_status"],
        "gates": gates,
    }


def load_learning_context(max_rules: int = 6, max_examples: int = 4) -> str:
    if not LEARNING_FILE.is_file():
        return ""
    try:
        entries = json.loads(LEARNING_FILE.read_text(encoding="utf-8"))
        if not isinstance(entries, list):
            return ""
    except Exception:
        return ""

    aendern_rules = [e for e in entries if e.get("action") == "aendern" and e.get("instruction")][-max_rules:]
    mehr_davon = [e for e in entries if e.get("action") == "mehr_davon"][-max_examples:]
    parts: list[str] = []
    if aendern_rules:
        lines = [f"- {e['instruction']}" for e in aendern_rules]
        parts.append("GELERNTE STIL- & TEXTREGELN AUS 'ÄNDERN'-FEEDBACK:\n" + "\n".join(lines))
    if mehr_davon:
        ex_lines = []
        for e in mehr_davon:
            pts = " | ".join(e.get("image_copy") or [])
            ex_lines.append(f"- Top Label: {e.get('kicker', '')} / Titel: {e.get('title', '')} / Punkte: {pts}")
        parts.append(
            "GELERNTE POSITIV-BEISPIELE ('MEHR DAVON' — ORIENTIERE DICH AN DIESEM STIL):\n" + "\n".join(ex_lines)
        )
    return ("\n\n" + "\n\n".join(parts)) if parts else ""


def append_learning_entry(entry: dict[str, Any]) -> None:
    ensure_runtime_dirs()
    items: list[dict[str, Any]] = []
    if LEARNING_FILE.is_file():
        try:
            loaded = json.loads(LEARNING_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                items = loaded
        except Exception:
            items = []
    items.append(entry)
    LEARNING_FILE.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")


def scan_source_topics(source_record: dict[str, Any], max_topics: int = 8) -> tuple[list[dict[str, Any]], str]:
    """Scans a normalized SourceRecord (Magazine PDF or URL) for selectable topics."""
    if source_record.get("fetch_status") != "ok":
        raise ValueError(source_record.get("error") or "Quelle konnte nicht gelesen werden.")
    source_text = format_source_for_prompt(source_record)
    max_topics = max(1, min(10, int(max_topics)))

    sys_prompt = (
        f"{STEUERPROMPT}\n\n"
        "AUFGABE (Quelle nach Themen scannen):\n"
        f"Identifiziere alle klar abgrenzbaren, eigenständig nützlichen Themen im Quelltext (bis zu {max_topics} Themen). "
        "Jedes Thema braucht die exakte Fundstelle (locator), Kerninhalt, konkreten Alltags-/Übungsnutzen "
        "und eventuelle methodische Grenzen (cautions).\n"
        "Antworte strikt als JSON:\n"
        "{\n"
        '  "knowledge_atoms": [\n'
        "    {\n"
        '      "atom_id": "A1",\n'
        '      "topic": "Prägnantes Thema (kurz, max. 65 Zeichen)",\n'
        '      "locator": "Exakte Fundstelle aus den [Abschnitt/S. X]-Markern",\n'
        '      "summary": "Belegte Kernaussage (1-2 Sätze)",\n'
        '      "actionable_value": "Konkreter Impuls, Reflexionsfrage oder anwendbarer Ablauf",\n'
        '      "recommended_archetype": "steps|checklist|comparison|exercise|framework|decision_guide|question_answer|example|definition|misconception",\n'
        '      "cautions": ["Einschränkung oder Risiko-Hinweis"],\n'
        '      "editorial_flags": [{"type": "efficacy_claim|personal_experience|sensitive_topic|editorial_interpretation", "severity": "review", "reason": "Begründung"}]\n'
        "    }\n"
        "  ]\n"
        "}"
    )
    user_prompt = (
        f"QUELLE: {source_record['title']} ({source_record['type']})\n"
        f"URL: {source_record['url']}\n"
        f"MAXIMALE ANZAHL THEMEN: {max_topics}\n\n"
        f"QUELLENTEXT MIT FUNDSTELLEN:\n{source_text}"
    )
    mined, model_used = call_json_llm(sys_prompt, user_prompt, temperature=0.15)
    atoms = mined.get("knowledge_atoms") or []
    if not atoms:
        raise RuntimeError("Keine verwertbaren Themen in dieser Quelle gefunden.")
    return atoms[:max_topics], model_used


def extract_custom_topic_atoms(source_record: dict[str, Any], custom_topic: str) -> tuple[list[dict[str, Any]], str]:
    """Extracts 1+ Knowledge Atoms matching a user-specified topic from PDF or URL."""
    if source_record.get("fetch_status") != "ok":
        raise ValueError(source_record.get("error") or "Quelle konnte nicht gelesen werden.")
    source_text = format_source_for_prompt(source_record)
    sys_prompt = (
        f"{STEUERPROMPT}\n\n"
        "AUFGABE (Gezieltes Wunschthema extrahieren):\n"
        "Der Nutzer möchte ein bestimmtes Thema (oder mehrere explizit genannte Themen) aus dieser Quelle extrahieren.\n"
        "- Prüfe, ob das gewünschte Thema in der Quelle belegt vorkommt.\n"
        "- Wenn es belegt vorkommt, extrahiere genau dazu 1 fokussiertes Knowledge Atom (oder je 1 Atom bei mehreren).\n"
        '- Erfinde NIEMALS Inhalte außerhalb der Quelle. Falls nicht vorhanden, setze "found": false.\n'
        "Antworte strikt als JSON:\n"
        "{\n"
        '  "found": true,\n'
        '  "not_found_reason": "",\n'
        '  "knowledge_atoms": [\n'
        "    {\n"
        '      "atom_id": "C1",\n'
        '      "topic": "Prägnantes Thema",\n'
        '      "locator": "Exakte Fundstelle aus den [Abschnitt/S. X]-Markern",\n'
        '      "summary": "Belegte Kernaussage (1-2 Sätze)",\n'
        '      "actionable_value": "Konkreter Impuls, Reflexionsfrage oder anwendbarer Ablauf",\n'
        '      "recommended_archetype": "steps|checklist|comparison|exercise|framework|decision_guide|question_answer|example|definition|misconception",\n'
        '      "cautions": [],\n'
        '      "editorial_flags": []\n'
        "    }\n"
        "  ]\n"
        "}"
    )
    user_prompt = (
        f"QUELLE: {source_record['title']} ({source_record['type']})\n"
        f"URL: {source_record['url']}\n"
        f"WUNSCHTHEMA DES NUTZERS: {custom_topic.strip()}\n\n"
        f"QUELLENTEXT MIT FUNDSTELLEN:\n{source_text}"
    )
    res, model_used = call_json_llm(sys_prompt, user_prompt, temperature=0.15)
    if res.get("found") is False or not (res.get("knowledge_atoms") or []):
        reason = (res.get("not_found_reason") or "").strip()
        raise ValueError(
            f"Das gewünschte Thema '{custom_topic.strip()}' wurde in dieser Quelle nicht belegt gefunden."
            + (f" ({reason})" if reason else "")
        )
    return list(res["knowledge_atoms"]), model_used


def compose_atoms_to_topics(
    source_meta: dict[str, Any],
    atoms: list[dict[str, Any]],
    format_key: str = "4:5",
    start_pin_number: int = 1,
    m2_model: str = "scan",
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Composes selected Knowledge Atoms into Topic Records configured for the chosen format."""
    if not atoms:
        raise ValueError("Keine Themen ausgewählt.")

    fmt = resolve_format_preset(format_key)
    rules_block = load_learning_context()
    max_points_hint = "2 bis 3" if fmt["aspect_ratio"] == "16:9" else "2 bis 5"

    sys_prompt = (
        f"{STEUERPROMPT}{rules_block}\n\n"
        "AUFGABE (Themen-Text für das Bild & Bildidee):\n"
        "Erstelle für jedes übergebene Thema genau einen Datensatz in derselben Reihenfolge.\n"
        "WICHTIG FÜR kicker: Sehr kurzes Dachzeilen-Label oben im Bild (2-4 Wörter, max. 32 Zeichen).\n"
        f"WICHTIG FÜR image_copy (Array aus {max_points_hint} kurzen, mobil lesbaren Zeilen/Schritten):\n"
        "- Keine nackte 1-Wort-Stichwortliste ohne Nutzen! Formuliere konkrete Schritte, klare Mini-Übungen oder präzise Reflexionsfragen.\n"
        f"- Jede Zeile kompakt und gut lesbar für ein {fmt['width']}x{fmt['height']} ({fmt['aspect_ratio']}) Social-Media-Bild.\n"
        "Antworte strikt als JSON:\n"
        "{\n"
        '  "pins": [\n'
        "    {\n"
        '      "atom_id": "A1",\n'
        '      "locator": "Exakte Fundstelle aus Atom",\n'
        '      "kicker": "Kurzes Label oben im Bild (max. 32 Zeichen)",\n'
        '      "knowledge_atom_summary": "Kurzer Untertitel unter der Headline (1 prägnanter Satz)",\n'
        '      "query_hypothesis": "Plausible deutsche Suchanfrage",\n'
        '      "archetype": "steps|checklist|comparison|exercise|framework|decision_guide|question_answer|example|definition|misconception",\n'
        '      "title": "Prägnanter Titel für das Bild (max. 70 Zeichen)",\n'
        '      "image_copy": ["Zeile/Schritt 1", "Zeile/Schritt 2", "Zeile/Schritt 3"],\n'
        '      "visual_goal": "Konkrete visuelle Zielsetzung passend zum Inhalt",\n'
        '      "image_direction": "Konkrete bildgeführte Fotoszene oder klare Bildmetapher (keine generische Deko, kein Text im Bild)",\n'
        '      "image_led_default": true,\n'
        '      "editorial_flags": []\n'
        "    }\n"
        "  ]\n"
        "}"
    )
    user_prompt = (
        f"QUELLE: {source_meta['title']} ({source_meta['url']})\n"
        f"ZIELFORMAT: {fmt['label']} ({fmt['width']}x{fmt['height']})\n"
        f"THEMEN:\n{json.dumps(atoms, ensure_ascii=False, indent=2)}"
    )
    composed, m5_model = call_json_llm(sys_prompt, user_prompt, temperature=0.25)
    raw_pins = composed.get("pins") or []
    now_iso = datetime.now(timezone.utc).isoformat()
    records: list[dict[str, Any]] = []

    for idx, rp in enumerate(raw_pins[: len(atoms)]):
        pin_num = start_pin_number + idx
        pin_id = f"P{pin_num:02d}"
        src_atom = atoms[idx] if idx < len(atoms) else {}
        kicker = enforce_du_form((rp.get("kicker") or source_meta["title"][:32]).strip())
        title = enforce_du_form((rp.get("title") or src_atom.get("topic") or "NLP-Impuls").strip())
        image_copy = [enforce_du_form(str(line).strip()) for line in (rp.get("image_copy") or []) if str(line).strip()]
        summary = enforce_du_form((rp.get("knowledge_atom_summary") or src_atom.get("summary") or title).strip())
        flags = list(rp.get("editorial_flags") or [])
        if not flags and src_atom.get("editorial_flags"):
            flags = list(src_atom["editorial_flags"])

        record = {
            "pin_id": pin_id,
            "pin_version": 1,
            "workflow_status": "draft",
            "created_at": now_iso,
            "updated_at": now_iso,
            "source": {
                "source_id": source_meta.get("source_id", "src01"),
                "title": source_meta["title"],
                "type": source_meta.get("type", "Webseite"),
                "url": source_meta["url"],
                "locator": (rp.get("locator") or src_atom.get("locator") or "Quelle").strip(),
            },
            "knowledge_atom_summary": summary,
            "search_intent": {
                "query_hypothesis": (rp.get("query_hypothesis") or title).strip(),
                "evidence_type": "editorial_hypothesis",
            },
            "archetype": (rp.get("archetype") or src_atom.get("recommended_archetype") or "exercise").strip(),
            "pin_copy": {
                "kicker": kicker,
                "title": title,
                "subtitle": summary,
                "image_copy": image_copy,
                "description": summary,
                "direct_address_rule": "Du/Dich/Dein groß",
            },
            "destination_match": {
                "url": source_meta["url"],
                "status": "matched_to_source",
                "reason": "Ziel-URL ist die verifizierte Quellseite.",
            },
            "board_candidate": {
                "name": BOARD_TITLE_V1,
                "evidence_type": "selected_for_pilot",
                "description_source": "board_plan",
            },
            "visual_brief": {
                "format": {
                    "aspect_ratio": fmt["aspect_ratio"],
                    "width": fmt["width"],
                    "height": fmt["height"],
                    "channel_key": fmt["channel_key"],
                },
                "brand": BRAND_NAME,
                "primary_color": PRIMARY_COLOR,
                "dark_color": DARK_COLOR,
                "visual_goal": (rp.get("visual_goal") or rp.get("image_direction") or "").strip(),
                "image_direction": (rp.get("image_direction") or rp.get("visual_goal") or "").strip(),
                "image_led_default": bool(rp.get("image_led_default", True)),
                "asset_record": {
                    "status": "not_selected",
                    "asset_type": None,
                    "file": None,
                    "subject_fit": (rp.get("image_direction") or "").strip(),
                    "provenance": "pending",
                    "usage_rights_review": "pending",
                    "visual_fit_review": "required_before_approval",
                },
            },
            "qa": {
                "qa_status": "pending",
                "editorial_flags": flags,
                "approval_status": "pending",
                "approval_required_before_publish": True,
                "depth_review_status": "pending",
                "gates": {},
            },
            "review_log": [],
            "pilot_notes": [],
        }
        evaluate_topic_gates(record)
        records.append(record)

    meta = {
        "m2_model": m2_model,
        "m5_model": m5_model,
        "format": fmt,
        "atoms_mined": len(atoms),
        "pins_composed": len(records),
    }
    return records, meta


def load_batch(batch_id: str) -> tuple[dict[str, Any], Path]:
    safe_id = safe_name(batch_id)
    path = BATCHES_DIR / f"{safe_id}.json"
    if not path.is_file():
        raise FileNotFoundError(f"Batch '{safe_id}' nicht gefunden.")
    return json.loads(path.read_text(encoding="utf-8")), path


def save_batch(batch: dict[str, Any], path: Path | None = None) -> Path:
    ensure_runtime_dirs()
    out = path or (BATCHES_DIR / f"{safe_name(batch['batch_id'])}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(batch, ensure_ascii=False, indent=2), encoding="utf-8")
    return out


def find_topic(batch: dict[str, Any], pin_id: str) -> dict[str, Any]:
    for p in batch.get("pins", []):
        if p.get("pin_id") == pin_id:
            return p
    raise KeyError(f"Thema '{pin_id}' nicht im Batch '{batch.get('batch_id')}' gefunden.")


def update_topic_copy(
    batch: dict[str, Any],
    pin_id: str,
    kicker: str | None = None,
    title: str | None = None,
    subtitle: str | None = None,
    image_copy: list[str] | None = None,
    image_direction: str | None = None,
    format_key: str | None = None,
    reviewer: str = "team",
) -> dict[str, Any]:
    topic = find_topic(batch, pin_id)
    now = datetime.now(timezone.utc).isoformat()

    if kicker is not None:
        topic["pin_copy"]["kicker"] = enforce_du_form(kicker.strip())
    if title is not None:
        topic["pin_copy"]["title"] = enforce_du_form(title.strip())
    if subtitle is not None:
        clean_sub = enforce_du_form(subtitle.strip())
        topic["pin_copy"]["subtitle"] = clean_sub
        if clean_sub:
            topic["knowledge_atom_summary"] = clean_sub
            topic["pin_copy"]["description"] = clean_sub
    if image_copy is not None:
        topic["pin_copy"]["image_copy"] = [enforce_du_form(str(x).strip()) for x in image_copy if str(x).strip()]
    if image_direction is not None:
        topic["visual_brief"]["image_direction"] = image_direction.strip()
        topic["visual_brief"]["visual_goal"] = image_direction.strip()
    if format_key:
        fmt = resolve_format_preset(format_key)
        topic["visual_brief"]["format"] = {
            "aspect_ratio": fmt["aspect_ratio"],
            "width": fmt["width"],
            "height": fmt["height"],
            "channel_key": fmt["channel_key"],
        }

    if not str(topic.get("knowledge_atom_summary") or "").strip():
        topic["knowledge_atom_summary"] = topic["pin_copy"].get("title") or pin_id
    if not str(topic["pin_copy"].get("description") or "").strip():
        topic["pin_copy"]["description"] = topic["knowledge_atom_summary"]

    topic["pin_version"] = int(topic.get("pin_version", 1)) + 1
    topic["updated_at"] = now
    topic["qa"]["approval_status"] = "pending"
    topic.setdefault("review_log", []).append(
        {"timestamp": now, "reviewer": reviewer, "action": "edited", "pin_version": topic["pin_version"]}
    )
    return evaluate_topic_gates(topic)


def rewrite_topic_with_instruction(
    batch: dict[str, Any],
    pin_id: str,
    instruction: str,
    kicker: str | None = None,
    title: str | None = None,
    subtitle: str | None = None,
    image_copy: list[str] | None = None,
    image_direction: str | None = None,
    reviewer: str = "team",
) -> dict[str, Any]:
    instr = instruction.strip()
    if not instr:
        raise ValueError("Bitte gib eine Änderungsanweisung ein.")
    topic = find_topic(batch, pin_id)
    copy = topic.get("pin_copy") or {}
    vb = topic.get("visual_brief") or {}
    src = topic.get("source") or {}

    current_state = {
        "kicker": (kicker if kicker is not None else (copy.get("kicker") or src.get("title", ""))).strip(),
        "title": (title if title is not None else (copy.get("title") or "")).strip(),
        "subtitle": (
            subtitle
            if subtitle is not None
            else (copy.get("subtitle") if "subtitle" in copy else (topic.get("knowledge_atom_summary") or ""))
        ).strip(),
        "image_copy": (
            [str(x).strip() for x in image_copy if str(x).strip()]
            if image_copy is not None
            else list(copy.get("image_copy") or [])
        ),
        "image_direction": (
            image_direction if image_direction is not None else (vb.get("image_direction") or "")
        ).strip(),
    }

    sys_prompt = (
        f"{STEUERPROMPT}\n\n"
        "AUFGABE ('ÄNDERN' — EINZELNES THEMA ÜBERARBEITEN):\n"
        "Überarbeite die Bildtexte dieses einen Themas exakt nach dem Wunsch des Nutzers. "
        "Erfinde keine neuen Fakten außerhalb des bestehenden Inhalts. "
        'Wenn \'subtitle\' vorher leer war und der Nutzer keinen Untertitel wünscht, lass \'subtitle\' leer ("").\n'
        "Antworte strikt als JSON:\n"
        '{"kicker": "...", "title": "...", "subtitle": "...", "image_copy": ["..."], "image_direction": "..."}'
    )
    user_prompt = (
        f"ÄNDERUNGSWUNSCH: {instr}\n\n"
        f"AKTUELLE TEXTE:\n{json.dumps(current_state, ensure_ascii=False, indent=2)}"
    )
    rev, model_used = call_json_llm(sys_prompt, user_prompt, temperature=0.25)
    now = datetime.now(timezone.utc).isoformat()

    new_kicker = enforce_du_form(str(rev.get("kicker") or current_state["kicker"]).strip())
    new_title = enforce_du_form(str(rev.get("title") or current_state["title"]).strip())
    new_subtitle = enforce_du_form(
        str(rev["subtitle"]).strip() if "subtitle" in rev and rev["subtitle"] is not None else current_state["subtitle"]
    )
    new_copy = (
        [enforce_du_form(str(x).strip()) for x in rev["image_copy"] if str(x).strip()]
        if isinstance(rev.get("image_copy"), list) and rev["image_copy"]
        else current_state["image_copy"]
    )
    new_img_dir = str(rev.get("image_direction") or current_state["image_direction"]).strip()

    topic["pin_copy"]["kicker"] = new_kicker
    topic["pin_copy"]["title"] = new_title
    topic["pin_copy"]["subtitle"] = new_subtitle
    topic["pin_copy"]["image_copy"] = new_copy
    if new_subtitle:
        topic["knowledge_atom_summary"] = new_subtitle
        topic["pin_copy"]["description"] = new_subtitle
    if not str(topic.get("knowledge_atom_summary") or "").strip():
        topic["knowledge_atom_summary"] = new_title
    if not str(topic["pin_copy"].get("description") or "").strip():
        topic["pin_copy"]["description"] = topic["knowledge_atom_summary"]
    topic["visual_brief"]["image_direction"] = new_img_dir
    topic["visual_brief"]["visual_goal"] = new_img_dir
    topic["pin_version"] = int(topic.get("pin_version", 1)) + 1
    topic["updated_at"] = now
    topic["qa"]["approval_status"] = "pending"
    topic.setdefault("review_log", []).append(
        {"timestamp": now, "reviewer": reviewer, "action": "aendern", "note": instr, "pin_version": topic["pin_version"]}
    )

    append_learning_entry(
        {
            "timestamp": now,
            "action": "aendern",
            "reviewer": reviewer,
            "batch_id": batch.get("batch_id"),
            "pin_id": pin_id,
            "source_title": src.get("title") or "",
            "archetype": topic.get("archetype") or "",
            "instruction": instr,
            "before": current_state,
            "after": {
                "kicker": new_kicker,
                "title": new_title,
                "subtitle": new_subtitle,
                "image_copy": new_copy,
                "image_direction": new_img_dir,
            },
            "model": model_used,
        }
    )
    gate_res = evaluate_topic_gates(topic)
    return {"gates": gate_res, "model": model_used, "instruction": instr}


def log_more_of_this(
    batch: dict[str, Any],
    pin_id: str,
    kicker: str | None = None,
    title: str | None = None,
    subtitle: str | None = None,
    image_copy: list[str] | None = None,
    image_direction: str | None = None,
    reviewer: str = "team",
) -> dict[str, Any]:
    topic = find_topic(batch, pin_id)
    copy = topic.get("pin_copy") or {}
    vb = topic.get("visual_brief") or {}
    src = topic.get("source") or {}
    now = datetime.now(timezone.utc).isoformat()

    entry = {
        "timestamp": now,
        "action": "mehr_davon",
        "reviewer": reviewer,
        "batch_id": batch.get("batch_id"),
        "pin_id": pin_id,
        "source_title": src.get("title") or "",
        "archetype": topic.get("archetype") or "",
        "kicker": (kicker if kicker is not None else (copy.get("kicker") or "")).strip(),
        "title": (title if title is not None else (copy.get("title") or "")).strip(),
        "subtitle": (
            subtitle
            if subtitle is not None
            else (copy.get("subtitle") if "subtitle" in copy else (topic.get("knowledge_atom_summary") or ""))
        ).strip(),
        "image_copy": (
            [str(x).strip() for x in image_copy if str(x).strip()]
            if image_copy is not None
            else list(copy.get("image_copy") or [])
        ),
        "image_direction": (
            image_direction if image_direction is not None else (vb.get("image_direction") or "")
        ).strip(),
    }
    append_learning_entry(entry)
    topic.setdefault("review_log", []).append(
        {"timestamp": now, "reviewer": reviewer, "action": "mehr_davon", "pin_version": int(topic.get("pin_version", 1))}
    )
    return entry


def delete_topic_from_batch(batch_id: str, pin_id: str) -> dict[str, Any]:
    batch, path = load_batch(batch_id)
    pins = batch.get("pins", [])
    remaining = [p for p in pins if p.get("pin_id") != pin_id]
    if len(remaining) == len(pins):
        raise KeyError(f"Thema '{pin_id}' nicht im Batch '{batch_id}' gefunden.")
    render_dir = RENDERS_DIR / safe_name(batch["batch_id"])
    if render_dir.is_dir():
        for png in render_dir.glob(f"{safe_name(pin_id)}_*.png"):
            png.unlink(missing_ok=True)
    if not remaining:
        path.unlink(missing_ok=True)
        return {"deleted_pin_id": pin_id, "batch_deleted": True, "remaining_count": 0}
    batch["pins"] = remaining
    if isinstance(batch.get("scope"), dict):
        batch["scope"]["pin_count"] = len(remaining)
    save_batch(batch, path)
    return {"deleted_pin_id": pin_id, "batch_deleted": False, "remaining_count": len(remaining)}


def record_human_decision(
    batch: dict[str, Any],
    pin_id: str,
    decision: str,
    reviewer: str = "team",
    note: str = "",
) -> dict[str, Any]:
    if decision not in {"approved", "rejected", "pending"}:
        raise ValueError(f"Ungültige Entscheidung '{decision}'.")
    topic = find_topic(batch, pin_id)
    now = datetime.now(timezone.utc).isoformat()
    if decision == "approved":
        pre = evaluate_topic_gates(topic)
        if not pre["editorial_qa_pass"]:
            blocking = []
            for gname, gdata in pre["gates"].items():
                if gname not in ("human_approval", "visual_asset_and_rights") and not gdata["pass"]:
                    blocking.extend(gdata["issues"])
            raise ValueError("Freigabe blockiert — bitte prüfen: " + " | ".join(blocking))
        topic["visual_brief"]["asset_record"]["visual_fit_review"] = "approved"
        topic["visual_brief"]["asset_record"]["usage_rights_review"] = "approved"

    topic["qa"]["approval_status"] = decision
    topic["updated_at"] = now
    topic.setdefault("review_log", []).append(
        {
            "timestamp": now,
            "reviewer": reviewer,
            "decision": decision,
            "pin_version": int(topic.get("pin_version", 1)),
            "note": note.strip(),
        }
    )
    return evaluate_topic_gates(topic)


def _derive_claim_risk(topic: dict[str, Any]) -> str:
    flags = (topic.get("qa") or {}).get("editorial_flags") or []
    flag_types = set()
    for f in flags:
        flag_types.add(str(f.get("type", "") if isinstance(f, dict) else f).lower())
    if flag_types & {"sensitive_topic", "scientific_claim", "therapeutic_claim"}:
        return "high"
    if flag_types & {"efficacy_claim", "personal_experience", "editorial_interpretation"}:
        return "medium"
    return "low"


def topic_to_visual_brief(topic: dict[str, Any], batch_id: str) -> dict[str, Any]:
    """Translates a Knowledge Topic Record into a schema-valid VisualBrief for the Visual Engine."""
    pin_id = topic["pin_id"]
    source = topic.get("source") or {}
    copy = topic.get("pin_copy") or {}
    vb = topic.get("visual_brief") or {}
    fmt_raw = vb.get("format") or {}
    preset = resolve_format_preset(fmt_raw.get("aspect_ratio") or fmt_raw.get("channel_key") or "4:5")
    archetype = (topic.get("archetype") or "knowledge_card").lower()

    must_not = [
        "wissenschaftliche Wirksamkeitsbehauptung",
        "generiertes Logo",
        "Pseudo-Text im Bild",
    ]
    for flag in (topic.get("qa") or {}).get("editorial_flags") or []:
        if isinstance(flag, dict) and flag.get("reason"):
            must_not.append(str(flag["reason"])[:120])

    kicker = (copy.get("kicker") or source.get("title") or pin_id).strip()
    headline = (copy.get("title") or "").strip()
    if "subtitle" in copy and copy["subtitle"] is not None:
        subtitle = str(copy["subtitle"]).strip()
    else:
        subtitle = (topic.get("knowledge_atom_summary") or "").strip()
    core_message = (topic.get("knowledge_atom_summary") or headline).strip()
    supporting_points = [str(x).strip() for x in (copy.get("image_copy") or []) if str(x).strip()]

    return {
        "visual_job_id": f"VJOB-DE-{safe_name(batch_id)}-{safe_name(pin_id)}",
        "source_content_id": f"{safe_name(str(source.get('source_id', 'SRC')))}-{safe_name(pin_id)}",
        "channel": preset["channel_key"],
        "language": "de",
        "format": {
            "width": int(preset["width"]),
            "height": int(preset["height"]),
            "aspect_ratio": preset["aspect_ratio"],
        },
        "knowledge_atom": kicker,
        "core_message": core_message,
        "subtitle": subtitle,
        "headline": headline,
        "supporting_points": supporting_points,
        "audience": "Persönlichkeitsentwicklung / NLP-Interessierte (Social Media)",
        "desired_effect": "eigenständiger Lernnutzen, schnell verstehen und speichern",
        "content_type": ARCHETYPE_TO_CONTENT_TYPE.get(archetype, "knowledge_card"),
        "source_assets": [],
        "must_include": [f"official {BRAND_NAME} logo"],
        "must_not_include": must_not,
        "claim_risk": _derive_claim_risk(topic),
        "brand_profile": BRAND_PROFILE_ID,
        "rights_check": "at_publish",
        "visual_goal": vb.get("visual_goal") or "",
        "image_direction": vb.get("image_direction") or "",
        "image_led_default": bool(vb.get("image_led_default", True)),
        "source_locator": source.get("locator") or "",
    }
