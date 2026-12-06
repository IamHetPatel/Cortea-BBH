"""Metered document requests (cost preview, cache-first fetch) and the locker of held documents."""
from __future__ import annotations

import mimetypes
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse

from backend import clickhouse_analytics, het_engine
from backend.api.common import get_client, get_store, validate_dataset
from backend.api.schemas import PBCRequestBody
from backend.auth import require_auditor
from backend.evidence_analyzer import EvidenceAnalyzer
from backend.pbc_client import PBCClientError

router = APIRouter(dependencies=[Depends(require_auditor)])


@router.post("/api/datasets/{dataset}/pbc/preview")
def preview_pbc_cost(dataset: str, body: PBCRequestBody) -> dict[str, Any]:
    ds = validate_dataset(dataset)
    client = get_client(ds)
    cleaned = list(dict.fromkeys(tx.strip() for tx in body.transaction_ids if tx.strip()))
    cached = client.get_cached_tx_ids()
    already_cached = [tx for tx in cleaned if tx in cached]
    new_to_bill = [tx for tx in cleaned if tx not in cached]
    return {
        "dataset": ds,
        "requested": cleaned,
        "already_cached": already_cached,
        "new_to_bill": new_to_bill,
        "estimated_metered_units": len(new_to_bill),
        "units_saved_by_cache": len(already_cached),
    }


@router.post("/api/datasets/{dataset}/pbc")
def fetch_pbc(dataset: str, body: PBCRequestBody) -> dict[str, Any]:
    ds = validate_dataset(dataset)
    store = get_store(ds)
    client = get_client(ds)
    t0 = time.perf_counter()
    try:
        res = client.request_pbc(body.transaction_ids, download_docs=body.download_docs)
    except PBCClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.payload) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    clickhouse_analytics.log_telemetry_event(
        dataset=ds,
        event_type="pbc_fetch",
        elapsed_ms=(time.perf_counter() - t0) * 1000.0,
        units_delta=int(res.get("metered_units_spent_now") or 0),
        cache_hit=len(res.get("fetched_from_api") or []) == 0,
        detail=f"requested={len(res.get('requested_ids') or [])}, cached={len(res.get('served_from_cache') or [])}",
    )

    engine_refresh = None
    if res.get("fetched_from_api"):
        try:
            engine_refresh = het_engine.refresh_after_pbc(ds)
        except Exception:
            engine_refresh = None

    analyzer = EvidenceAnalyzer(store, client)
    graph = analyzer.build_evidence_graph(tx_filter=res["requested_ids"])
    return {
        **res,
        "smoking_guns": graph["smoking_guns"],
        "shared_accounts": graph["shared_accounts"],
        "engine_refresh": engine_refresh,
    }


@router.get("/api/datasets/{dataset}/documents")
def list_documents(dataset: str, q: str = "", flagged_only: bool = False) -> dict[str, Any]:
    ds = validate_dataset(dataset)
    store = get_store(ds)
    client = get_client(ds)
    docs = client.get_all_cached_documents()
    analyzer = EvidenceAnalyzer(store, client)

    items = []
    ql = q.lower().strip()
    for d in docs:
        info = analyzer.analyze_document(d)
        if flagged_only and not info["red_flags"]:
            continue
        if ql:
            hay = f"{d['filename']} {d['document_id']} {' '.join(d.get('transaction_ids', []))} {info['text_preview']}".lower()
            if ql not in hay:
                continue
        items.append(
            {
                "document_id": d["document_id"],
                "filename": d["filename"],
                "content_type": d["content_type"],
                "bytes": d.get("bytes"),
                "transaction_ids": d.get("transaction_ids", []),
                "accounts": info["accounts"],
                "person_ids": info["person_ids"],
                "red_flags": info["red_flags"],
                "text_preview": info["text_preview"],
            }
        )
    return {"dataset": ds, "total": len(items), "documents": items}


@router.get("/api/datasets/{dataset}/documents/{document_id}")
def get_document_detail(dataset: str, document_id: str) -> dict[str, Any]:
    ds = validate_dataset(dataset)
    store = get_store(ds)
    client = get_client(ds)
    doc = client.get_document_by_id(document_id)
    if not doc:
        raise HTTPException(status_code=404, detail=f"Document '{document_id}' not found in local cache")
    analyzer = EvidenceAnalyzer(store, client)
    info = analyzer.analyze_document(doc)
    return {
        **doc,
        "red_flags": info["red_flags"],
        "accounts": info["accounts"],
        "person_ids": info["person_ids"],
        "entry_ids": info["entry_ids"],
    }


@router.post("/api/datasets/{dataset}/documents/{document_id}/analyze")
def analyze_document_ai(dataset: str, document_id: str, force: bool = False) -> dict[str, Any]:
    """Invoke Gemini Vision (for scans/images) or semantic email/contract analysis on demand and cache in SQLite."""
    ds = validate_dataset(dataset)
    client = get_client(ds)
    try:
        doc = client.analyze_document_with_ai(document_id, force=force)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"AI analysis failed: {exc}") from exc
    return {
        "document_id": doc["document_id"],
        "filename": doc["filename"],
        "parsed": doc.get("parsed"),
    }


@router.get("/api/datasets/{dataset}/documents/{document_id}/raw")
def stream_document_raw(dataset: str, document_id: str) -> Any:
    ds = validate_dataset(dataset)
    client = get_client(ds)
    doc = client.get_document_by_id(document_id)
    if not doc or not doc.get("local_path"):
        raise HTTPException(status_code=404, detail=f"Raw file for '{document_id}' not found")
    p = Path(doc["local_path"]).resolve()
    ds_root = client.ds_dir.resolve()
    if ds_root not in p.parents:
        raise HTTPException(status_code=403, detail="Refused: document path escapes dataset directory")
    if not p.exists():
        raise HTTPException(status_code=404, detail="Local cached file missing on disk")
    ctype = doc.get("content_type") or mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    return FileResponse(
        p,
        media_type=ctype,
        filename=doc["filename"],
        content_disposition_type="inline",
        headers={"Content-Security-Policy": "sandbox"},
    )
