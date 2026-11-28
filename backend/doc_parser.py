"""Universal document parser for HTML, PDF, Images (OCR), and CSV company/PBC records."""
from __future__ import annotations

import csv
import io
import re
from pathlib import Path
from typing import Any

import pymupdf
from bs4 import BeautifulSoup
from PIL import Image

try:
    import pytesseract
except ImportError:
    pytesseract = None


# Regex patterns for forensic entity extraction
RE_PERSON_ID = re.compile(r"\bp-\d{4,6}\b")
RE_SUPPLIER_ID = re.compile(r"\bsupplier-\d{4,6}\b", re.I)
RE_CUSTOMER_ID = re.compile(r"\bcustomer-\d{4,6}\b", re.I)
RE_ENTRY_ID = re.compile(r"\bGJ-\d{4}-\d{6,8}\b")
RE_BANK_ACCT = re.compile(
    r"\b(?:ACCT[- ]?\d{4,12}|IBAN[: ]?[A-Z]{2}\d{2}[A-Z0-9]{8,24}|\d{4}[- ]\d{4}[- ]\d{4}|\*{2,4}\d{4}|(?:account|acct|routing|sort\s*code|iban)[\s:#]*[A-Z0-9-]{5,24})\b",
    re.I,
)
RE_AMOUNT = re.compile(r"(?:\$|USD\s*)?\b\d{1,3}(?:,\d{3})*\.\d{2}\b")
RE_DATE = re.compile(r"\b(?:\d{4}-\d{2}-\d{2}|\d{2}/\d{2}/\d{4})\b")
RE_EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")


def parse_prefixed_csv(text: str) -> tuple[dict[str, str], list[str], list[dict[str, str]]]:
    """Parse Audit Clue CSV files that begin with key,value metadata lines followed by a blank line."""
    lines = text.splitlines()
    meta: dict[str, str] = {}
    table_start = 0

    # Detect blank separator line after metadata header block
    for idx, line in enumerate(lines[:20]):
        stripped = line.strip()
        if stripped == "":
            table_start = idx + 1
            break
    else:
        # No blank line in first 20 rows -> standard CSV
        table_start = 0

    if table_start > 0:
        for line in lines[: table_start - 1]:
            row = next(csv.reader([line]), [])
            if len(row) >= 2:
                meta[row[0].strip()] = row[1].strip()

    csv_body = "\n".join(lines[table_start:])
    reader = csv.DictReader(io.StringIO(csv_body))
    headers = list(reader.fieldnames or [])
    rows = [dict(r) for r in reader]
    return meta, headers, rows


def extract_html_text(raw: bytes | str) -> str:
    html = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
    soup = BeautifulSoup(html, "html.parser")
    for tag in soup(["style", "script", "svg"]):
        tag.decompose()
    # Keep structural line breaks for tables/paragraphs
    lines: list[str] = []
    for elem in soup.find_all(["h1", "h2", "h3", "p", "tr", "li", "div"]):
        # Only leaf-like containers or table rows
        if elem.name == "div" and elem.find(["p", "table", "div", "section", "h1", "h2", "h3"]):
            continue
        if elem.name == "tr":
            cells = [" ".join(c.get_text(" ", strip=True).split()) for c in elem.find_all(["th", "td"])]
            line = " | ".join(c for c in cells if c)
        else:
            line = " ".join(elem.get_text(" ", strip=True).split())
        if line and (not lines or lines[-1] != line):
            lines.append(line)
    if not lines:
        return " ".join(soup.get_text(" ", strip=True).split())
    return "\n".join(lines)


def extract_pdf_text(path: Path) -> str:
    doc = pymupdf.open(str(path))
    pages_text: list[str] = []
    for i, page in enumerate(doc):
        txt = page.get_text("text").strip()
        if len(txt) < 30 and pytesseract is not None:
            # Scanned PDF page -> OCR fallback
            pix = page.get_pixmap(dpi=220)
            img = Image.open(io.BytesIO(pix.tobytes("png")))
            ocr_txt = pytesseract.image_to_string(img).strip()
            if ocr_txt:
                txt = f"[OCR Page {i + 1}]\n{ocr_txt}"
        pages_text.append(txt)
    doc.close()
    return "\n\n".join(t for t in pages_text if t)


def extract_image_text(path: Path) -> str:
    if pytesseract is None:
        return "[OCR unavailable]"
    img = Image.open(path)
    return pytesseract.image_to_string(img).strip()


def extract_document_content(path: Path, content_type: str = "") -> dict[str, Any]:
    """Extract readable text, structured tables (if CSV), and forensic entity mentions."""
    suffix = path.suffix.lower()
    ct = (content_type or "").lower()
    text = ""
    meta: dict[str, str] = {}
    table_headers: list[str] = []
    table_rows: list[dict[str, str]] = []
    kind = "unknown"

    if suffix in (".html", ".htm") or "html" in ct:
        kind = "html"
        text = extract_html_text(path.read_bytes())
    elif suffix == ".pdf" or "pdf" in ct:
        kind = "pdf"
        text = extract_pdf_text(path)
    elif suffix in (".jpg", ".jpeg", ".png", ".webp", ".tiff") or "image/" in ct:
        kind = "image"
        text = extract_image_text(path)
    elif suffix == ".csv" or "csv" in ct:
        kind = "csv"
        raw_text = path.read_text(encoding="utf-8", errors="replace")
        meta, table_headers, table_rows = parse_prefixed_csv(raw_text)
        text = raw_text
    else:
        kind = "text"
        text = path.read_text(encoding="utf-8", errors="replace")

    entities = {
        "person_ids": sorted(set(RE_PERSON_ID.findall(text))),
        "supplier_ids": sorted(set(RE_SUPPLIER_ID.findall(text))),
        "customer_ids": sorted(set(RE_CUSTOMER_ID.findall(text))),
        "entry_ids": sorted(set(RE_ENTRY_ID.findall(text))),
        "bank_refs": sorted(set(m.strip() for m in RE_BANK_ACCT.findall(text)))[:20],
        "emails": sorted(set(RE_EMAIL.findall(text)))[:20],
        "dates": sorted(set(RE_DATE.findall(text)))[:30],
    }

    return {
        "kind": kind,
        "text": text,
        "meta": meta,
        "table_headers": table_headers,
        "table_rows": table_rows[:200],
        "total_rows": len(table_rows),
        "entities": entities,
    }
