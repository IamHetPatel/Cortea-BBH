"""Zero-unit full-text search over retrieved PBC documents and the free company records.

Local files only: no Audit Clue request and no LLM call. Records are extracted here on purpose instead of through
``doc_parser.extract_document_content``, which can send a file to Gemini (semantic read picked by filename, Vision
on PDF pages with little text). Searching must never do that.

The corpus is a few MB, so a cached in-memory scan is enough; there is no index table to keep in sync.
Query parsing is mirrored in ``frontend/src/searchTerms.ts`` (it marks the same matches in the viewer).
"""
from __future__ import annotations

import logging
import re
import threading
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pymupdf

from backend.doc_parser import extract_html_text

log = logging.getLogger("vouch")

MIN_QUERY_CHARS = 2
MAX_TERMS = 8
SNIPPET_CHARS = 120
# Joins the name fields. Not whitespace, so a phrase can never match across two fields.
_FIELD_SEP = "\x00"

_RE_TOKEN = re.compile(r'"([^"]*)"|(\S+)')
_RE_NUMBER = re.compile(r"^\$?(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?$")


@dataclass(frozen=True)
class _Doc:
    filename: str
    text: str
    names: tuple[str, ...]
    ref: str  # document_id for PBC documents, relative path for records
    title: str = ""
    transaction_ids: tuple[str, ...] = ()


_CACHE: dict[str, tuple[Any, list[_Doc]]] = {}
_CACHE_LOCK = threading.Lock()


def parse_query(q: str) -> list[str]:
    """Split into terms. ``"quoted text"`` is one term; repeats are dropped (case-insensitive)."""
    q = (q or "").strip()
    if len(q) < MIN_QUERY_CHARS:
        return []
    terms: dict[str, str] = {}
    for m in _RE_TOKEN.finditer(q):
        raw = m.group(1) if m.group(1) is not None else m.group(2).strip('"')
        term = " ".join(raw.split())
        if term:
            terms.setdefault(term.casefold(), term)
    return list(terms.values())[:MAX_TERMS]


def term_pattern(term: str) -> re.Pattern[str]:
    """Literal, case-insensitive pattern. Whitespace is flexible; numbers also match with thousands separators."""
    number = _RE_NUMBER.match(term)
    if number:
        digits = number.group(1).replace(",", "")
        head = len(digits) % 3 or 3
        groups = [digits[:head]] + [digits[i : i + 3] for i in range(head, len(digits), 3)]
        body = ",?".join(groups) + re.escape(number.group(2) or "")
    else:
        body = r"\s+".join(re.escape(part) for part in term.split())
    return re.compile(body, re.IGNORECASE)


# ------------------------------------------------------------------
# Corpus
# ------------------------------------------------------------------
def _cached(key: str, signature: Any, build: Any) -> list[_Doc]:
    with _CACHE_LOCK:
        hit = _CACHE.get(key)
        if hit and hit[0] == signature:
            return hit[1]
        docs = build()
        _CACHE[key] = (signature, docs)
        return docs


def _pbc_corpus(client: Any) -> list[_Doc]:
    def build() -> list[_Doc]:
        return [
            _Doc(
                filename=d["filename"],
                text=(d.get("parsed") or {}).get("text") or "",
                names=(d["filename"], d["document_id"]),
                ref=d["document_id"],
                transaction_ids=tuple(sorted(d.get("transaction_ids") or [])),
            )
            for d in client.get_all_cached_documents()
        ]

    return _cached(f"pbc:{client.db_path}", client.corpus_signature(), build)


def _record_text(path: Path) -> str:
    """Same text the Records drawer shows, using local parsers only (no OCR, no LLM)."""
    suffix = path.suffix.lower()
    if suffix in (".html", ".htm"):
        return extract_html_text(path.read_bytes())
    if suffix == ".pdf":
        with pymupdf.open(str(path)) as pdf:
            return "\n\n".join(t for t in (page.get_text("text").strip() for page in pdf) if t)
    if suffix in (".csv", ".txt", ".md", ".json"):
        return path.read_text(encoding="utf-8", errors="replace")
    return ""


def _record_corpus(store: Any) -> list[_Doc]:
    root = Path(store.records_dir).resolve()
    listed: list[tuple[str, dict[str, str], Path]] = []
    stamps: list[tuple[str, str, int, int]] = []
    for row in store.list_record_files():
        rel = row.get("path") or row.get("Path") or ""
        full = (root / rel).resolve()
        if not rel or not full.is_relative_to(root) or not full.is_file():
            continue
        stat = full.stat()
        listed.append((rel, row, full))
        stamps.append((rel, repr(sorted(row.items(), key=str)), stat.st_mtime_ns, stat.st_size))

    def build() -> list[_Doc]:
        docs = []
        for rel, row, full in listed:
            try:
                text = _record_text(full)
            except Exception:  # noqa: BLE001 - one unreadable file stays findable by name
                log.warning("File search could not read record %s", rel, exc_info=True)
                text = ""
            title = row.get("title") or ""
            docs.append(
                _Doc(
                    filename=Path(rel).name,
                    text=text,
                    names=(rel, title, row.get("kind") or ""),
                    ref=rel,
                    title=title,
                )
            )
        return docs

    return _cached(f"records:{root}", tuple(stamps), build)


# ------------------------------------------------------------------
# Matching
# ------------------------------------------------------------------
def _snippet(text: str, patterns: list[re.Pattern[str]], first_pos: int) -> tuple[str, int]:
    """Return (snippet, 1-based line number) for the line that matches the most terms."""
    lines = re.split(r"\r?\n", text)
    best_idx, best_score = -1, 0
    for i, line in enumerate(lines):
        score = sum(1 for p in patterns if p.search(line))
        if score > best_score:
            best_idx, best_score = i, score
            if score == len(patterns):
                break
    if best_idx < 0:  # only a phrase that wraps over two lines
        best_idx = len(re.findall(r"\n", text[:first_pos]))

    line = " ".join(lines[best_idx].split())
    if len(line) <= SNIPPET_CHARS:
        return line, best_idx + 1
    starts = [m.start() for p in patterns if (m := p.search(line))]
    start = max(0, min(starts, default=0) - SNIPPET_CHARS // 3)
    start = min(start, len(line) - SNIPPET_CHARS)
    end = start + SNIPPET_CHARS
    return f"{'…' if start else ''}{line[start:end]}{'…' if end < len(line) else ''}", best_idx + 1


def _match(doc: _Doc, patterns: list[re.Pattern[str]], names: tuple[str, ...]) -> tuple[tuple[Any, ...], dict] | None:
    name_text = _FIELD_SEP.join(names)
    in_name = [bool(p.search(name_text)) for p in patterns]
    content_hits = 0
    first_pos: int | None = None
    for pattern, named in zip(patterns, in_name):
        positions = [m.start() for m in pattern.finditer(doc.text)]
        if not positions and not named:
            return None
        if positions:
            content_hits += len(positions)
            first_pos = positions[0] if first_pos is None else min(first_pos, positions[0])

    by_name = all(in_name)
    snippet, line_no = ("", None) if first_pos is None else _snippet(doc.text, patterns, first_pos)
    rank = (0 if by_name else 1, -content_hits, doc.filename.casefold(), doc.ref)
    return rank, {
        "filename": doc.filename,
        "match_in": "name" if by_name else "content",
        "content_matched": first_pos is not None,
        "snippet": snippet,
        "line_no": line_no,
    }


def _group(matches: list[tuple[tuple[Any, ...], dict]], limit: int) -> dict[str, Any]:
    matches.sort(key=lambda m: m[0])
    return {"total": len(matches), "hits": [hit for _, hit in matches[:limit]]}


def search_files(
    *,
    store: Any,
    client: Any,
    q: str,
    limit: int = 8,
    tx_ids: list[str] | None = None,
) -> dict[str, Any]:
    """Search both file groups. Every term must appear in a file's name fields or content.

    ``tx_ids=None`` searches every retrieved document. A list limits PBC documents to those entries (an empty list
    means none) and hides their other entry ids. Company records are free and never limited.
    """
    terms = parse_query(q)
    documents: list[tuple[tuple[Any, ...], dict]] = []
    records: list[tuple[tuple[Any, ...], dict]] = []
    if terms:
        patterns = [term_pattern(t) for t in terms]
        allowed = None if tx_ids is None else set(tx_ids)

        if allowed is None or allowed:
            for doc in _pbc_corpus(client):
                entries = [t for t in doc.transaction_ids if allowed is None or t in allowed]
                if allowed is not None and not entries:
                    continue
                found = _match(doc, patterns, (*doc.names, *entries))
                if found:
                    found[1].update(document_id=doc.ref, transaction_ids=entries)
                    documents.append(found)

        for doc in _record_corpus(store):
            found = _match(doc, patterns, doc.names)
            if found:
                found[1].update(path=doc.ref, title=doc.title)
                records.append(found)

    return {"terms": terms, "documents": _group(documents, limit), "records": _group(records, limit)}
