"""Selective Hybrid Gemini Multimodal Extractor (Vision OCR + Semantic Correspondence Analysis).

Deterministic parsers handle clean structured HTML/CSV/text-PDFs at 100% precision.
Gemini is invoked ONLY where deterministic parsing breaks down:
  1. Image receipts / photos / scanned PDF pages (Vision extraction -> exact totals & fields).
  2. Free-form emails (entry_correspondence) & unstructured contracts/minutes (semantic intent + verbatim quotes).
"""
from __future__ import annotations

import base64
import json
import mimetypes
from pathlib import Path
from typing import Any

import httpx

from backend.config import settings

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


def is_llm_configured() -> bool:
    return bool(getattr(settings, "gemini_api_key", ""))


def _call_gemini_json(
    parts: list[dict[str, Any]],
    *,
    temperature: float = 0.0,
    timeout: float = 45.0,
) -> dict[str, Any] | None:
    api_key = getattr(settings, "gemini_api_key", "")
    model = getattr(settings, "gemini_model", "gemini-3.8-flash")
    if not api_key:
        return None

    url = f"{GEMINI_BASE}/{model}:generateContent"
    payload = {
        "contents": [{"parts": parts}],
        "generationConfig": {
            "temperature": temperature,
            "responseMimeType": "application/json",
        },
    }
    try:
        with httpx.Client(timeout=timeout) as client:
            resp = client.post(url, params={"key": api_key}, json=payload)
            if resp.status_code != 200:
                return {"_error": f"HTTP {resp.status_code}: {resp.text[:200]}"}
            data = resp.json()
            text = (
                data.get("candidates", [{}])[0]
                .get("content", {})
                .get("parts", [{}])[0]
                .get("text", "")
            )
            if not text:
                return None
            return json.loads(text)
    except Exception as exc:
        return {"_error": str(exc)}


def extract_visual_document(path: Path, content_type: str = "") -> dict[str, Any] | None:
    """Use Gemini Vision to accurately parse scanned/photo receipts, invoices, or handwritten approvals."""
    if not is_llm_configured() or not path.exists():
        return None

    mime = content_type or mimetypes.guess_type(path.name)[0] or "image/jpeg"
    if ";" in mime:
        mime = mime.split(";")[0].strip()
    raw_b64 = base64.b64encode(path.read_bytes()).decode("ascii")

    prompt = (
        "You are a forensic accounting document extractor. Read this scanned/photographed business document carefully "
        "(receipt, invoice, stock count sheet, or signed form) and extract ONLY facts visibly present in the image. "
        "Never guess or invent numbers. If a field is cropped out or unreadable, set it to null.\n"
        "Return a JSON object with exact keys:\n"
        "{\n"
        '  "document_type": "expense_receipt | supplier_invoice | stock_count | signed_form | other",\n'
        '  "merchant_or_issuer": "string or null",\n'
        '  "document_number": "string or null",\n'
        '  "date": "YYYY-MM-DD or raw string or null",\n'
        '  "currency": "USD or 3-letter code or null",\n'
        '  "subtotal": number or null,\n'
        '  "tax": number or null,\n'
        '  "total": number or null,\n'
        '  "payment_method": "string or null",\n'
        '  "line_items": [{"description": "string", "amount": number or null}],\n'
        '  "notable_or_handwritten_notes": ["string"],\n'
        '  "is_cropped_or_partial": boolean,\n'
        '  "verbatim_text": "clean transcription of all visible text"\n'
        "}"
    )

    res = _call_gemini_json(
        [
            {"text": prompt},
            {"inlineData": {"mimeType": mime, "data": raw_b64}},
        ]
    )
    if not res or "_error" in res:
        return res
    res["model"] = getattr(settings, "gemini_model", "gemini-3.8-flash")
    return res


def analyze_correspondence_semantic(filename: str, text: str) -> dict[str, Any] | None:
    """Use Gemini to analyze free-form audit emails, contracts, or meeting minutes with strict verbatim quotes."""
    if not is_llm_configured():
        return None
    cleaned = (text or "").strip()
    if len(cleaned) < 50:
        return None
    # Skip empty mail archives cleanly (zero API cost!)
    if "Messages found" in cleaned and "None recorded" in cleaned and cleaned.count("@") == 0:
        # Check if there are actually any message bodies after "Further messages"
        idx = cleaned.find("Further messages")
        if idx != -1 and len(cleaned[idx:]) < 45:
            return None

    prompt = (
        "You are assisting a forensic auditor reviewing internal company correspondence or unstructured records.\n"
        "IMPORTANT: Distinguish knowing fraud/pressure/override/collusion from innocent employees merely doing their job "
        "(e.g., an AP clerk confirming routine approval, or legitimate business questions).\n"
        "Every signal you report MUST include an EXACT verbatim quote copied from the text below.\n"
        "Return a JSON object with exact keys:\n"
        "{\n"
        '  "summary": "1-2 clear full sentences summarizing what happened in plain English",\n'
        '  "risk_level": "none | low | medium | high | critical",\n'
        '  "forensic_labels": ["short clear labels, e.g. Payment Rush Pressure, Stores Bypass Excuse, Routine Clerk Confirmation"],\n'
        '  "suspicious_signals": [\n'
        '    {"label": "string", "quote": "exact verbatim quote", "person_ids": ["p-00000"], "explanation": "full sentence"}\n'
        "  ],\n"
        '  "innocent_context": [\n'
        '    {"label": "string", "quote": "exact verbatim quote", "person_ids": ["p-00000"], "explanation": "full sentence"}\n'
        "  ]\n"
        "}\n\n"
        f"FILENAME: {filename}\n"
        f"DOCUMENT TEXT:\n{cleaned[:12000]}"
    )

    res = _call_gemini_json([{"text": prompt}])
    if not res or "_error" in res:
        return res
    res["model"] = getattr(settings, "gemini_model", "gemini-3.8-flash")
    return res
