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
import re
from pathlib import Path
from typing import Any

import httpx

from backend.config import settings
import logging

_log = logging.getLogger(__name__)

GEMINI_BASE = "https://generativelanguage.googleapis.com/v1beta/models"


def is_llm_configured() -> bool:
    return bool(getattr(settings, "gemini_api_key", ""))


def verify_quote_in_text(quote: str, source_text: str) -> tuple[bool, int, int]:
    """Verify an LLM-returned quote exists verbatim in source_text (with whitespace-normalized fallback)."""
    q = (quote or "").strip().strip('"').strip("'").strip("“”")
    if len(q) < 6 or not source_text:
        return False, -1, -1

    # 1. Exact substring match
    idx = source_text.find(q)
    if idx != -1:
        return True, idx, idx + len(q)

    # 2. Case-insensitive exact match
    idx_ci = source_text.lower().find(q.lower())
    if idx_ci != -1:
        return True, idx_ci, idx_ci + len(q)

    # 3. Whitespace-normalized match mapped back to character offsets in source_text
    tokens = [re.escape(t) for t in q.split() if t]
    if not tokens:
        return False, -1, -1
    pat = re.compile(r"\s+".join(tokens), re.I)
    m = pat.search(source_text)
    if m:
        return True, m.start(), m.end()

    return False, -1, -1


def ground_ai_analysis(ai_res: dict[str, Any], source_text: str) -> dict[str, Any]:
    """Enforce zero-hallucination quote grounding: discard any signal whose quote cannot be mapped to source offsets."""
    discarded = 0
    for field in ("suspicious_signals", "innocent_context"):
        raw_items = ai_res.get(field) or []
        kept = []
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            ok, start, end = verify_quote_in_text(str(item.get("quote", "")), source_text)
            if ok:
                item["verified_offset"] = [start, end]
                item["quote_verified"] = True
                kept.append(item)
            else:
                discarded += 1
        ai_res[field] = kept
    ai_res["discarded_ungrounded_count"] = discarded
    ai_res["grounding_verified"] = True
    return ai_res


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
            # Key in a header, not the URL, so it never lands in proxy or access logs.
            resp = client.post(url, headers={"x-goog-api-key": api_key}, json=payload)
            if resp.status_code != 200:
                _log.warning("Gemini %s returned HTTP %s: %s", model, resp.status_code, resp.text[:200])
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
        _log.warning("Gemini %s call failed: %s", model, exc)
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
    res = ground_ai_analysis(res, cleaned)
    res["model"] = getattr(settings, "gemini_model", "gemini-3.8-flash")
    return res
