"""Multi-format date parsing, name normalization, and canonical document-key helpers."""

from __future__ import annotations

import re
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

DATE_FORMATS = (
    "%Y-%m-%d",
    "%m/%d/%Y",
    "%B %d, %Y",
    "%d %B %Y",
    "%b %d, %Y",
    "%d %b %Y",
)

DATETIME_FORMATS = (
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%dT%H:%M:%S",
)

PERSON_ID_RE = re.compile(r"\b(p-\d{5})\b")
SUPPLIER_ID_RE = re.compile(r"\b(supplier-\d{4,6})\b")
CUSTOMER_ID_RE = re.compile(r"\b(customer-\d{5,7})\b")
ENTRY_NUM_RE = re.compile(r"\b(GJ-\d{4}-\d{7})\b")
ACCT_RE = re.compile(r"\b(ACCT-\d+)\b")
REG_RE = re.compile(r"\b(REGX?-\d+)\b")
PO_RE = re.compile(r"\b(PO-\d+)\b")
INV_RE = re.compile(r"\b(INV-\d+)\b")

# Mutated invoice number patterns verified on Practice (85 special entries):
# R-INV-658329, A-..., CR-INV-849079, IN241699-1, INV-670886/2, INV-926068-A, A620365R
_DOC_PREFIX_RE = re.compile(r"^(?:CR-|R-|A-)(?=[A-Z0-9])", re.IGNORECASE)
_DOC_SLASH_SUFFIX_RE = re.compile(r"/\d+$")
_DOC_ALPHA_SUFFIX_RE = re.compile(r"(?:-A|R)$", re.IGNORECASE)
# Strip trailing -1 / -2 ONLY when the stem already looks like a full invoice key (NOT 2025-1234!)
_DOC_SINGLE_DIGIT_SUFFIX_RE = re.compile(
    r"^((?:INV|SI)-\d+|(?:IN|A)\d+|\d{5,}|\d{4}-\d+)-\d$", re.IGNORECASE
)


def parse_date(raw: str | None) -> date | None:
    if not raw:
        return None
    s = raw.strip()
    if not s or s == "-":
        return None
    for fmt in DATE_FORMATS:
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    # Try ISO prefix if timestamp attached
    if len(s) >= 10:
        try:
            return datetime.strptime(s[:10], "%Y-%m-%d").date()
        except ValueError:
            pass
    return None


def parse_datetime(raw: str | None) -> datetime | None:
    if not raw:
        return None
    s = raw.strip()
    for fmt in DATETIME_FORMATS:
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    d = parse_date(s)
    if d is not None:
        return datetime(d.year, d.month, d.day)
    return None


def parse_decimal(raw: str | None) -> Decimal | None:
    if raw is None:
        return None
    s = raw.strip()
    if not s or s == "-":
        return None
    cleaned = re.sub(r"^(?:USD|EUR|GBP|\$|€|£)\s*", "", s, flags=re.IGNORECASE).replace(",", "")
    try:
        return Decimal(cleaned)
    except InvalidOperation:
        return None


def normalize_name(name: str | None) -> str:
    if not name:
        return ""
    s = re.sub(r"\([^)]*\)", " ", name)  # drop "(p-00031)" or "(supplier-00004)"
    s = re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()
    return s


def extract_person_id(text: str | None) -> str | None:
    if not text:
        return None
    m = PERSON_ID_RE.search(text)
    return m.group(1) if m else None


def extract_supplier_id(text: str | None) -> str | None:
    if not text:
        return None
    m = SUPPLIER_ID_RE.search(text)
    return m.group(1) if m else None


def extract_customer_id(text: str | None) -> str | None:
    if not text:
        return None
    m = CUSTOMER_ID_RE.search(text)
    return m.group(1) if m else None


def canonical_doc_key(doc: str | None) -> str:
    if not doc:
        return ""
    s = doc.strip().upper()
    if not s or s.startswith("NOT APPLICABLE"):
        return s
    s = _DOC_PREFIX_RE.sub("", s)
    s = _DOC_SLASH_SUFFIX_RE.sub("", s)
    s = _DOC_ALPHA_SUFFIX_RE.sub("", s)
    m = _DOC_SINGLE_DIGIT_SUFFIX_RE.match(s)
    if m:
        s = m.group(1)
    return s
