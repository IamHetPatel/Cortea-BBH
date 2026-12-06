"""Free company records and zero-cost full-text search over held documents and records."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from backend import file_search
from backend.api.common import get_client, get_store, validate_dataset
from backend.api.schemas import FileSearchBody
from backend.auth import require_auditor

router = APIRouter(dependencies=[Depends(require_auditor)])


@router.get("/api/datasets/{dataset}/records")
def list_records(dataset: str, q: str = "") -> dict[str, Any]:
    ds = validate_dataset(dataset)
    store = get_store(ds)
    files = store.list_record_files()
    if q:
        ql = q.lower()
        files = [f for f in files if any(ql in str(v).lower() for v in f.values())]
    return {"dataset": ds, "total": len(files), "records": files}


@router.get("/api/datasets/{dataset}/records/file")
def read_record_file(dataset: str, path: str = Query(..., description="Relative path inside records/")) -> dict[str, Any]:
    ds = validate_dataset(dataset)
    store = get_store(ds)
    try:
        return store.read_record_file(path)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/api/datasets/{dataset}/search")
def search_files(dataset: str, body: FileSearchBody) -> dict[str, Any]:
    """Full-text search by file name and content over retrieved documents and records (0 metered units)."""
    ds = validate_dataset(dataset)
    res = file_search.search_files(
        store=get_store(ds),
        client=get_client(ds),
        q=body.q,
        limit=body.limit,
        tx_ids=body.tx_ids,
    )
    return {"dataset": ds, **res}
