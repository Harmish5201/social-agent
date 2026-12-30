#!/usr/bin/env python3
"""
Unified Source Intake for both Magazine PDFs and Article URLs.
Produces a normalized SourceRecord usable by both Content Engine and Knowledge Engine.
"""
from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import pymupdf
import requests
from bs4 import BeautifulSoup
from pypdf import PdfReader

from .config_env import (
    BRAND_DOMAIN,
    BRAND_NAME,
    BRAND_URL,
    EXCLUDED_SOURCE_KEYWORD,
    PDF_DIR,
    VISUALS_DIR,
    ensure_runtime_dirs,
    safe_name,
)
from .llm_client import FAST_TEXT_MODELS, call_json_llm

USER_AGENT = f"{re.sub(r'[^A-Za-z0-9]', '', BRAND_NAME) or 'Brand'}-SocialAgent/1.0 (+{BRAND_URL})"


def _normalize_segments_doc(raw: Any, doc_id: str = "", total_pages: int = 0) -> dict[str, Any]:
    if isinstance(raw, list):
        if len(raw) == 1 and isinstance(raw[0], dict) and "segments" in raw[0]:
            raw = raw[0]
        elif all(isinstance(x, dict) and "title" in x for x in raw):
            raw = {"document_id": doc_id, "total_pages": total_pages, "segments": raw}
        else:
            raw = {"document_id": doc_id, "total_pages": total_pages, "segments": []}
    if not isinstance(raw, dict):
        return {"document_id": doc_id, "total_pages": total_pages, "segments": []}
    if "segments" not in raw and isinstance(raw.get("items"), list):
        raw["segments"] = raw["items"]
    raw.setdefault("document_id", doc_id)
    raw.setdefault("total_pages", total_pages)
    raw.setdefault("segments", [])
    return raw


def list_magazine_library(selected_pdf: str = "") -> dict[str, Any]:
    """Lists uploaded PDFs in _private/source_pdfs/ and loads segments if segmented."""
    ensure_runtime_dirs()
    pdfs = sorted([p.name for p in PDF_DIR.glob("*.pdf")])
    chosen = safe_name(selected_pdf) if selected_pdf else (pdfs[0] if pdfs else "")
    if chosen and chosen not in pdfs:
        chosen = pdfs[0] if pdfs else ""

    segments: list[dict[str, Any]] = []
    if chosen:
        seg_file = PDF_DIR / f"{Path(chosen).stem}_segments.json"
        if seg_file.is_file():
            try:
                segments = _normalize_segments_doc(json.loads(seg_file.read_text(encoding="utf-8")), doc_id=Path(chosen).stem).get("segments", [])
            except Exception:
                segments = []
        for seg in segments:
            s_id = seg.get("segment_id", "MAG")
            pages = seg.get("pdf_pages", [1, 1])
            start_p = pages[0] if isinstance(pages, list) and pages else 1
            img_name = f"{s_id}_page_{start_p}.png"
            seg["visual_file"] = img_name
            seg["visual_exists"] = (VISUALS_DIR / img_name).is_file()

    return {
        "pdfs": pdfs,
        "selected_pdf": chosen,
        "segments": segments,
    }


def archivist_scan_pdf(pdf_name: str) -> dict[str, Any]:
    """Scans TOC + page headers via Gemini without rendering images (low RAM)."""
    ensure_runtime_dirs()
    clean_pdf = safe_name(pdf_name)
    pdf_path = PDF_DIR / clean_pdf
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF nicht gefunden: {clean_pdf}")

    doc = pymupdf.open(pdf_path)
    try:
        total_pages = len(doc)
        toc_pages = []
        for p_idx in range(1, min(6, total_pages)):
            toc_pages.append(
                f"--- [Page {p_idx + 1}] ---\n{doc.load_page(p_idx).get_text('text').strip()}"
            )
        toc_text = "\n\n".join(toc_pages)

        header_list = []
        for p_idx in range(total_pages):
            page_lines = [
                ln.strip()
                for ln in doc.load_page(p_idx).get_text("text").splitlines()
                if ln.strip()
            ]
            header = " | ".join(page_lines[:3]) if page_lines else "[Empty / Full-image]"
            header_list.append(f"S. {p_idx + 1}: {header[:100]}")
        document_map = "\n".join(header_list)
    finally:
        doc.close()

    exclusion_line = (
        f"\n- Segmente mit '{EXCLUDED_SOURCE_KEYWORD}' ausschließen."
        if EXCLUDED_SOURCE_KEYWORD
        else ""
    )
    sys_prompt = f"""Du arbeitest als 'Archivist' im {BRAND_NAME} Marketing OS.
Deine Aufgabe: Analysiere das Inhaltsverzeichnis und den Seitenüberblick des gesamten Magazins.
Identifiziere alle eigenständigen Fachartikel, deren Rubrik, Autor und exakte PDF-Seitenbereiche.
Harte Regeln:
- Erfinde keine Artikel oder Autoren.
- Ist der Autor nicht genannt, setze 'noch zu verifizieren'. Niemals den Markeninhaber raten.{exclusion_line}
Output strikt als JSON."""

    user_prompt = f"""DOKUMENT: {pdf_path.name} (Gesamtseiten: {total_pages})

INHALTSVERZEICHNIS:
{toc_text}

SEITEN-ÜBERSICHT:
{document_map}

Gib die Liste aller Artikel nach folgendem JSON-Schema zurück:
{{
  "document_id": "{pdf_path.stem}",
  "total_pages": {total_pages},
  "segments": [
    {{
      "segment_id": "MAG01-001",
      "title": "Titel des Artikels",
      "rubric": "Rubrik",
      "author": "string|null",
      "pdf_pages": [1, 2],
      "confidence": 0.95
    }}
  ]
}}"""

    raw_res, _ = call_json_llm(sys_prompt, user_prompt, temperature=0.1, models=FAST_TEXT_MODELS)
    result = _normalize_segments_doc(raw_res, doc_id=pdf_path.stem, total_pages=total_pages)
    segments_file = PDF_DIR / f"{pdf_path.stem}_segments.json"
    segments_file.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
    return result


def render_pdf_page(pdf_name: str, segment_id: str, page_num: int) -> str:
    """Renders a single PDF page to PNG so memory is freed immediately."""
    ensure_runtime_dirs()
    clean_pdf = safe_name(pdf_name)
    pdf_path = PDF_DIR / clean_pdf
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF nicht gefunden: {clean_pdf}")

    s_id = safe_name(str(segment_id or "MAG"))
    p_num = int(page_num or 1)
    out_name = f"{s_id}_page_{p_num}.png"
    out_img = VISUALS_DIR / out_name

    doc = pymupdf.open(pdf_path)
    try:
        p_idx = max(0, min(p_num - 1, len(doc) - 1))
        page = doc.load_page(p_idx)
        pix = page.get_pixmap(dpi=150)
        pix.save(str(out_img))
    finally:
        doc.close()
    return out_name


def _infer_source_kind(url: str, is_pdf: bool) -> str:
    if is_pdf:
        return "E-Book PDF" if "ebook" in url.lower() else f"{BRAND_NAME} Magazinartikel (PDF)"
    host = (urlparse(url).netloc or "").lower()
    path = (urlparse(url).path or "").lower()
    domain_key = BRAND_DOMAIN.lower().removeprefix("www.")
    if domain_key and domain_key in host and "magazin" in path:
        return f"{BRAND_NAME} Magazinartikel"
    if "nlp-lexikon" in path:
        return "NLP-Lexikon"
    if "nlp-bibliothek" in path:
        return "NLP-Bibliothek"
    return "Webseite"


def _extract_remote_pdf_pages(pdf_bytes: bytes) -> tuple[str, list[dict[str, Any]]]:
    reader = PdfReader(BytesIO(pdf_bytes))
    title = ""
    if reader.metadata and getattr(reader.metadata, "title", None):
        title = str(reader.metadata.title).strip()
    sections: list[dict[str, Any]] = []
    for idx, page in enumerate(reader.pages, 1):
        txt = re.sub(r"[ \t]+", " ", (page.extract_text() or "").strip())
        if txt:
            sections.append({"locator": f"S. {idx}", "text": txt})
    return title, sections


def _extract_html_sections(html: str) -> tuple[str, list[dict[str, Any]]]:
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["script", "style", "noscript", "nav", "footer", "header", "aside", "form", "iframe"]):
        tag.decompose()
    h1 = soup.find("h1")
    title_tag = soup.find("title")
    title = (h1.get_text(" ", strip=True) if h1 else "") or (
        title_tag.get_text(" ", strip=True) if title_tag else ""
    )
    main = soup.find("main") or soup.find("article") or soup.body or soup
    sections: list[dict[str, Any]] = []
    current_heading = "Einleitung"
    buf: list[str] = []

    for node in main.find_all(["h1", "h2", "h3", "h4", "p", "li"]):
        txt = node.get_text(" ", strip=True)
        if not txt or len(txt) < 3:
            continue
        if node.name in ("h1", "h2", "h3", "h4"):
            if buf:
                sections.append({"locator": f"Abschnitt: {current_heading}", "text": "\n".join(buf)})
                buf = []
            current_heading = txt[:100]
        else:
            prefix = "- " if node.name == "li" else ""
            buf.append(f"{prefix}{txt}")

    if buf:
        sections.append({"locator": f"Abschnitt: {current_heading}", "text": "\n".join(buf)})

    if not sections:
        raw = main.get_text("\n", strip=True)
        chunks = [c.strip() for c in raw.split("\n\n") if len(c.strip()) > 30]
        for idx, chunk in enumerate(chunks[:30], 1):
            sections.append({"locator": f"Abschnitt {idx}", "text": chunk})

    return title.strip(), sections


def ingest_magazine_segment(pdf_name: str, segment: dict[str, Any]) -> dict[str, Any]:
    """Extracts a specific magazine article's page range into a normalized SourceRecord."""
    ensure_runtime_dirs()
    clean_pdf = safe_name(pdf_name)
    pdf_path = PDF_DIR / clean_pdf
    if not pdf_path.is_file():
        raise FileNotFoundError(f"PDF nicht gefunden: {clean_pdf}")

    pages = segment.get("pdf_pages") or [1, 1]
    start_p = max(1, int(pages[0]))
    end_p = max(start_p, int(pages[-1]))
    seg_id = str(segment.get("segment_id") or f"MAG-{Path(clean_pdf).stem}-{start_p}")
    title = str(segment.get("title") or Path(clean_pdf).stem).strip()
    author = str(segment.get("author") or "noch zu verifizieren").strip()
    rubric = str(segment.get("rubric") or "Magazin").strip()

    doc = pymupdf.open(pdf_path)
    sections: list[dict[str, Any]] = []
    try:
        total = len(doc)
        for p_num in range(start_p, min(end_p, total) + 1):
            txt = (doc.load_page(p_num - 1).get_text("text") or "").strip()
            if txt:
                sections.append({"locator": f"S. {p_num}", "text": txt})
    finally:
        doc.close()

    img_name = f"{safe_name(seg_id)}_page_{start_p}.png"
    visual_exists = (VISUALS_DIR / img_name).is_file()

    return {
        "source_mode": "magazine",
        "source_id": seg_id,
        "title": title,
        "author": author,
        "rubric": rubric,
        "pdf": clean_pdf,
        "pdf_pages": [start_p, end_p],
        "start_page": start_p,
        "visual_file": img_name if visual_exists else "",
        "type": f"{BRAND_NAME} Magazinartikel (PDF)",
        "url": f"{BRAND_URL}/magazin/{clean_pdf}#page={start_p}",
        "article_url": "",
        "domain": BRAND_DOMAIN,
        "is_magazine": True,
        "fetch_status": "ok" if sections else "blocked",
        "error": None if sections else "Kein lesbarer Artikeltext auf diesen Seiten gefunden.",
        "fetched_at": datetime.now(timezone.utc).isoformat(),
        "locator_granularity": "page",
        "sections": sections,
    }


def ingest_url_source(url: str, override_title: str | None = None, timeout: int = 25) -> dict[str, Any]:
    """Fetches a web article or remote PDF URL into a normalized SourceRecord."""
    fetched_at = datetime.now(timezone.utc).isoformat()
    source_url = (url or "").strip()
    slug_hash = hashlib.sha1(source_url.encode("utf-8")).hexdigest()[:8].upper()
    source_id = f"URL-{slug_hash}"

    if not source_url.startswith(("http://", "https://")):
        return {
            "source_mode": "url",
            "source_id": source_id,
            "title": override_title or "Unbekannte Quelle",
            "author": "noch zu verifizieren",
            "type": "Webseite",
            "url": source_url,
            "article_url": source_url,
            "domain": "",
            "is_magazine": False,
            "fetch_status": "blocked",
            "error": "Bitte gib eine gültige HTTP/HTTPS-URL ein.",
            "fetched_at": fetched_at,
            "locator_granularity": "none",
            "sections": [],
        }

    try:
        resp = requests.get(source_url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
        resp.raise_for_status()
    except Exception as exc:
        return {
            "source_mode": "url",
            "source_id": source_id,
            "title": override_title or source_url,
            "author": "noch zu verifizieren",
            "type": _infer_source_kind(source_url, source_url.lower().endswith(".pdf")),
            "url": source_url,
            "article_url": source_url,
            "domain": urlparse(source_url).netloc,
            "is_magazine": BRAND_DOMAIN.lower().removeprefix("www.") in source_url.lower() and "magazin" in source_url.lower(),
            "fetch_status": "blocked",
            "error": f"URL konnte nicht geladen werden: {exc}",
            "fetched_at": fetched_at,
            "locator_granularity": "none",
            "sections": [],
        }

    ctype = (resp.headers.get("Content-Type") or "").lower()
    is_pdf = ("application/pdf" in ctype) or source_url.lower().endswith(".pdf")
    if is_pdf:
        detected_title, sections = _extract_remote_pdf_pages(resp.content)
        granularity = "page"
    else:
        resp.encoding = resp.apparent_encoding or "utf-8"
        detected_title, sections = _extract_html_sections(resp.text)
        granularity = "section"

    title = (override_title or detected_title or urlparse(source_url).path.split("/")[-1] or "Artikel").strip()
    is_mag = BRAND_DOMAIN.lower().removeprefix("www.") in source_url.lower() and "magazin" in source_url.lower()

    return {
        "source_mode": "url",
        "source_id": source_id,
        "title": title,
        "author": "noch zu verifizieren",
        "rubric": "Online-Artikel",
        "pdf": "",
        "pdf_pages": [],
        "start_page": None,
        "visual_file": "",
        "type": _infer_source_kind(source_url, is_pdf=is_pdf),
        "url": source_url,
        "article_url": source_url,
        "domain": urlparse(source_url).netloc,
        "is_magazine": is_mag,
        "fetch_status": "ok" if sections else "blocked",
        "error": None if sections else "Kein lesbarer Artikelinhalt auf dieser Seite gefunden.",
        "fetched_at": fetched_at,
        "locator_granularity": granularity,
        "sections": sections,
    }


def ingest_unified_source(payload: dict[str, Any]) -> dict[str, Any]:
    """Resolves either a magazine segment or an article URL from a frontend payload."""
    mode = (payload.get("source_mode") or "").strip().lower()
    url = (payload.get("url") or "").strip()
    pdf_name = (payload.get("pdf") or "").strip()
    segment = payload.get("segment") if isinstance(payload.get("segment"), dict) else None

    if mode == "magazine" or (pdf_name and segment):
        if not pdf_name or not segment:
            raise ValueError("Magazin-PDF und Artikel-Segment erforderlich.")
        return ingest_magazine_segment(pdf_name, segment)

    if url:
        return ingest_url_source(url, override_title=(payload.get("title") or "").strip() or None)

    raise ValueError("Bitte wähle ein Magazin-Artikel-Segment oder gib eine Artikel-URL an.")


def format_source_for_prompt(source_record: dict[str, Any], max_chars: int = 24000) -> str:
    """Formats extracted sections with explicit [LOCATOR] markers."""
    blocks = []
    total = 0
    for sec in source_record.get("sections", []):
        chunk = f"[{sec['locator']}]\n{sec['text']}\n"
        if total + len(chunk) > max_chars:
            remaining = max(0, max_chars - total)
            if remaining > 200:
                blocks.append(chunk[:remaining] + "...")
            break
        blocks.append(chunk)
        total += len(chunk)
    return "\n".join(blocks)


def source_raw_text(source_record: dict[str, Any], max_chars: int = 20000) -> str:
    """Returns plain concatenated article text for Researcher / Content Engine."""
    parts = [sec.get("text", "") for sec in source_record.get("sections", []) if sec.get("text")]
    return "\n\n".join(parts)[:max_chars]
