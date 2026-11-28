"""Universal Record Viewer endpoints including the 25-line Server-Injected HTML Tickmark Highlighter."""

from __future__ import annotations

import json
import re
from html import escape
from pathlib import Path
from typing import Any

from bs4 import BeautifulSoup, NavigableString
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import FileResponse, HTMLResponse

from tickmark.config import DatasetName, get_settings
from tickmark.parsers.csv_parser import parse_csv_file
from tickmark.parsers.pdf_vision_parser import extract_pdf_text
from tickmark.web.backend.deps import get_sqlite

router = APIRouter(prefix="/api/render", tags=["render"])


def _inject_html_tickmarks(html_text: str, queries: list[str], tick: str) -> str:
    """25-line server-injected HTML tickmark highlighter (never mutates <style>/<script>/<svg>)."""
    soup = BeautifulSoup(html_text, "lxml")
    css = soup.new_tag("style")
    css.string = (
        "mark.tm-hl{background:#FEF08A;border-bottom:2px solid #D97706;padding:0 2px;border-radius:2px;color:#111}"
        ".tm-badge{background:#B91C1C;color:#fff;font:700 9px/1 monospace;padding:1px 4px;border-radius:3px;margin-left:3px}"
    )
    (soup.head or soup).append(css)
    patterns = [re.compile(re.escape(term.strip()), re.IGNORECASE) for term in queries if term.strip()]
    first_set = False
    if patterns and soup.body:
        for node in list(soup.body.descendants):
            if isinstance(node, NavigableString) and node.parent and node.parent.name not in {"script", "style", "svg", "title"}:
                text = str(node)
                for pat in patterns:
                    if pat.search(text):
                        frag_id = ' id="tm-first"' if not first_set else ""
                        first_set = True
                        repl = pat.sub(
                            rf'<mark class="tm-hl"{frag_id}>\g<0><span class="tm-badge">{escape(tick)}</span></mark>',
                            escape(text),
                        )
                        node.replace_with(BeautifulSoup(repl, "html.parser"))
                        break
    if first_set and soup.body:
        sc = soup.new_tag("script")
        sc.string = "document.getElementById('tm-first')?.scrollIntoView({behavior:'smooth',block:'center'});"
        soup.body.append(sc)
    return str(soup)


def _resolve_pbc_file(dataset: DatasetName, doc_id: str) -> tuple[dict[str, Any], Path]:
    sqlite = get_sqlite(dataset)
    doc = sqlite.get_document(dataset, doc_id)
    if not doc or not doc.get("local_path"):
        raise HTTPException(status_code=404, detail=f"Held PBC document '{doc_id}' not found")
    p = Path(doc["local_path"])
    if not p.exists():
        raise HTTPException(status_code=404, detail=f"Vault file missing on disk for '{doc_id}'")
    return doc, p


def _resolve_record_file(dataset: DatasetName, rel_path: str) -> Path:
    settings = get_settings()
    base = settings.records_dir(dataset).resolve()
    target = (base / rel_path).resolve()
    if not str(target).startswith(str(base)) or not target.is_file():
        raise HTTPException(status_code=404, detail=f"Record '{rel_path}' not found")
    return target


@router.get("/html/{dataset}/{doc_id}", response_class=HTMLResponse)
def render_pbc_html(
    dataset: DatasetName,
    doc_id: str,
    q: list[str] = Query(default=[]),
    tick: str = "T1",
) -> HTMLResponse:
    _, p = _resolve_pbc_file(dataset, doc_id)
    rendered = _inject_html_tickmarks(p.read_text("utf-8"), q, tick)
    return HTMLResponse(
        rendered,
        headers={
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:;"
        },
    )


@router.get("/pdf/{dataset}/{doc_id}")
def render_pbc_pdf(dataset: DatasetName, doc_id: str) -> FileResponse:
    _, p = _resolve_pbc_file(dataset, doc_id)
    return FileResponse(str(p), media_type="application/pdf")


@router.get("/pdf-excerpt/{dataset}/{doc_id}")
def render_pbc_pdf_excerpt(
    dataset: DatasetName,
    doc_id: str,
    q: str = "",
) -> dict[str, Any]:
    doc, p = _resolve_pbc_file(dataset, doc_id)
    text = doc.get("plain_text") or extract_pdf_text(p)[0]
    matches: list[str] = []
    if q.strip():
        ql = q.strip().lower()
        for ln in text.splitlines():
            if ql in ln.lower():
                matches.append(ln.strip())
    return {"document_id": doc_id, "filename": doc["filename"], "matched_lines": matches[:8], "full_text": text}


@router.get("/csv/{dataset}/{doc_id}")
def render_pbc_csv(dataset: DatasetName, doc_id: str) -> dict[str, Any]:
    doc, p = _resolve_pbc_file(dataset, doc_id)
    pc = parse_csv_file(p)
    return {
        "document_id": doc_id,
        "filename": doc["filename"],
        "banner_pairs": pc.banner_pairs,
        "headers": pc.headers,
        "rows": pc.rows,
        "footers": pc.footers,
        "is_empty_sentinel": pc.is_empty_sentinel,
        "sentinel_raw": pc.sentinel_raw,
        "has_further_pages": pc.has_further_pages,
    }


@router.get("/image/{dataset}/{doc_id}")
def render_pbc_image(dataset: DatasetName, doc_id: str) -> FileResponse:
    doc, p = _resolve_pbc_file(dataset, doc_id)
    return FileResponse(str(p), media_type=doc["content_type"])


@router.get("/image-vlm/{dataset}/{doc_id}")
def render_pbc_image_vlm(dataset: DatasetName, doc_id: str) -> dict[str, Any]:
    doc, _ = _resolve_pbc_file(dataset, doc_id)
    parsed = json.loads(doc["parsed_json"]) if doc.get("parsed_json") else {}
    return {
        "document_id": doc_id,
        "filename": doc["filename"],
        "vlm_fields": parsed.get("vlm_fields", {}),
        "plain_text": doc.get("plain_text", ""),
    }


@router.get("/record-html/{dataset}/{rel_path:path}", response_class=HTMLResponse)
def render_record_html(
    dataset: DatasetName,
    rel_path: str,
    q: list[str] = Query(default=[]),
    tick: str = "T1",
) -> HTMLResponse:
    p = _resolve_record_file(dataset, rel_path)
    rendered = _inject_html_tickmarks(p.read_text("utf-8"), q, tick)
    return HTMLResponse(
        rendered,
        headers={
            "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:;"
        },
    )


@router.get("/record-csv/{dataset}/{rel_path:path}")
def render_record_csv(dataset: DatasetName, rel_path: str) -> dict[str, Any]:
    p = _resolve_record_file(dataset, rel_path)
    pc = parse_csv_file(p)
    return {
        "path": rel_path,
        "banner_pairs": pc.banner_pairs,
        "headers": pc.headers,
        "rows": pc.rows[:500],
        "total_rows": len(pc.rows),
        "footers": pc.footers,
        "is_empty_sentinel": pc.is_empty_sentinel,
        "has_further_pages": pc.has_further_pages,
    }


@router.get("/record-pdf/{dataset}/{rel_path:path}")
def render_record_pdf(dataset: DatasetName, rel_path: str) -> FileResponse:
    p = _resolve_record_file(dataset, rel_path)
    return FileResponse(str(p), media_type="application/pdf")
