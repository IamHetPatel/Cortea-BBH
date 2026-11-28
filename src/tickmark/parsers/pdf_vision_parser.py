"""PDF text extraction via /usr/bin/pdftotext -layout + VLM fallback for image/jpeg & scanned PDFs."""

from __future__ import annotations

import hashlib
import json
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from tickmark.config import get_settings
from tickmark.parsers.dates import (
    ACCT_RE,
    CUSTOMER_ID_RE,
    ENTRY_NUM_RE,
    INV_RE,
    PERSON_ID_RE,
    PO_RE,
    REG_RE,
    SUPPLIER_ID_RE,
)
from tickmark.storage.sqlite_store import SQLiteStore


@dataclass
class ParsedMedia:
    path: str
    content_type: str
    pages: int
    text: str
    used_vlm: bool = False
    vlm_fields: dict[str, Any] = field(default_factory=dict)
    entities: dict[str, list[str]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "content_type": self.content_type,
            "pages": self.pages,
            "used_vlm": self.used_vlm,
            "vlm_fields": self.vlm_fields,
            "entities": self.entities,
        }


def _extract_entities(text: str) -> dict[str, list[str]]:
    return {
        "person_ids": sorted(set(PERSON_ID_RE.findall(text))),
        "supplier_ids": sorted(set(SUPPLIER_ID_RE.findall(text))),
        "customer_ids": sorted(set(CUSTOMER_ID_RE.findall(text))),
        "entry_numbers": sorted(set(ENTRY_NUM_RE.findall(text))),
        "bank_accounts": sorted(set(ACCT_RE.findall(text))),
        "registry_nos": sorted(set(REG_RE.findall(text))),
        "po_numbers": sorted(set(PO_RE.findall(text))),
        "invoice_numbers": sorted(set(INV_RE.findall(text))),
    }


def _file_sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def _pdf_page_count(path: Path) -> int:
    try:
        res = subprocess.run(
            ["pdfinfo", str(path)],
            capture_output=True,
            text=True,
            check=False,
            timeout=15,
        )
        for line in res.stdout.splitlines():
            if line.lower().startswith("pages:"):
                return max(int(line.split(":", 1)[1].strip()), 1)
    except Exception:
        pass
    return 1


def extract_pdf_text(path: Path) -> tuple[str, int]:
    pages = _pdf_page_count(path)
    res = subprocess.run(
        ["pdftotext", "-layout", str(path), "-"],
        capture_output=True,
        text=True,
        check=True,
        timeout=30,
    )
    return res.stdout, pages


def _call_gemini_vision(image_bytes_list: list[tuple[bytes, str]], file_sha256: str, sqlite: SQLiteStore | None) -> tuple[str, dict[str, Any]]:
    if sqlite is not None:
        cached = sqlite.get_vlm_cache(file_sha256)
        if cached:
            return cached["raw_text"], json.loads(cached["extracted_json"])

    settings = get_settings()
    api_key = settings.effective_gemini_api_key
    if not api_key:
        stub = {
            "status": "vlm_api_key_not_configured",
            "note": "Set GEMINI_API_KEY in .env to enable automated Gemini Vision OCR for image receipts.",
        }
        return "[IMAGE RECEIPT — set GEMINI_API_KEY for automated VLM transcription]", stub

    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    prompt = (
        "You are a forensic audit OCR engine. Transcribe ALL text, dates, merchant/vendor names, "
        "invoice/receipt numbers, line items, currency, total amount, bank/account numbers, and any "
        "handwritten signatures/notes verbatim from this document image. Return strict JSON with keys: "
        "merchant, date, doc_number, currency, total_amount, line_items, person_names, bank_accounts, "
        "anomalies_or_alterations, verbatim_text."
    )
    parts: list[Any] = [prompt]
    for img_bytes, mime in image_bytes_list[:4]:
        parts.append(types.Part.from_bytes(data=img_bytes, mime_type=mime))

    resp = client.models.generate_content(
        model=settings.gemini_vision_model,
        contents=parts,
        config=types.GenerateContentConfig(response_mime_type="application/json", temperature=0.0),
    )
    raw = resp.text or "{}"
    try:
        parsed = json.loads(raw)
    except Exception:
        parsed = {"verbatim_text": raw}
    verbatim = str(parsed.get("verbatim_text") or raw)
    if sqlite is not None:
        sqlite.save_vlm_cache(file_sha256, settings.gemini_vision_model, parsed, verbatim)
    return verbatim, parsed


def parse_pdf_file(path: Path, *, sqlite: SQLiteStore | None = None) -> ParsedMedia:
    text, pages = extract_pdf_text(path)
    chars_per_page = len(text.strip()) / max(pages, 1)
    used_vlm = False
    vlm_fields: dict[str, Any] = {}

    if chars_per_page < 40.0:
        import pymupdf as fitz

        sha = _file_sha256(path)
        doc = fitz.open(str(path))
        imgs: list[tuple[bytes, str]] = []
        for page in doc[:4]:
            pix = page.get_pixmap(dpi=150)
            imgs.append((pix.tobytes("jpeg"), "image/jpeg"))
        doc.close()
        vlm_text, vlm_fields = _call_gemini_vision(imgs, sha, sqlite)
        text = (text.strip() + "\n" + vlm_text).strip()
        used_vlm = True

    return ParsedMedia(
        path=str(path),
        content_type="application/pdf",
        pages=pages,
        text=text,
        used_vlm=used_vlm,
        vlm_fields=vlm_fields,
        entities=_extract_entities(text),
    )


def parse_image_file(path: Path, *, content_type: str = "image/jpeg", sqlite: SQLiteStore | None = None) -> ParsedMedia:
    sha = _file_sha256(path)
    raw_bytes = path.read_bytes()
    text, vlm_fields = _call_gemini_vision([(raw_bytes, content_type)], sha, sqlite)
    return ParsedMedia(
        path=str(path),
        content_type=content_type,
        pages=1,
        text=text,
        used_vlm=True,
        vlm_fields=vlm_fields,
        entities=_extract_entities(text),
    )
