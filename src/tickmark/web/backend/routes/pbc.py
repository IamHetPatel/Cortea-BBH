"""Controlled PBC Pre-Flight Gate & real-time SSE execution stepper (strictly b=1)."""

from __future__ import annotations

import asyncio
import json
import re
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from tickmark.api.client import AuditClueClient
from tickmark.config import DatasetName, get_settings
from tickmark.storage.sqlite_store import compute_idempotency_key
from tickmark.web.backend.deps import get_duck, get_sqlite

router = APIRouter(prefix="/api/ui/{dataset}/pbc", tags=["pbc"])
ENTRY_TX_RE = re.compile(r"^GJ-\d{4}-\d{7}$")


class PbcPreflightRequest(BaseModel):
    transaction_id: str
    lead_id: str | None = None
    rationale: str = ""


@router.post("/preflight")
def pbc_preflight(dataset: DatasetName, body: PbcPreflightRequest) -> dict[str, Any]:
    settings = get_settings()
    db = get_duck(dataset)
    sqlite = get_sqlite(dataset)
    tx = body.transaction_id.strip()

    valid_format = bool(ENTRY_TX_RE.match(tx))
    entry = (
        db.fetchone_dict(
            """
            SELECT entry_number, CAST(posting_date AS VARCHAR) AS posting_date, source,
                   document_number, memo, counterparty_id, counterparty_name,
                   CAST(gross_amount AS DOUBLE) AS gross_amount, preparer, approver
            FROM ledger_entries WHERE entry_number = ?
            """,
            [tx],
        )
        if valid_format and db.table_exists("ledger_entries")
        else None
    )

    meta = sqlite.get_dataset_meta(dataset)
    existing = sqlite.get_pbc_request(dataset, tx)
    is_cached = bool(existing and existing["state"] in ("ready", "no_evidence", "unknown_tx"))
    idem_key = existing["idempotency_key"] if existing else compute_idempotency_key(dataset, meta["dataset_version"], tx)

    used = sqlite.count_metered_units_spent(dataset)
    cap = settings.max_units_for_dataset(dataset)
    lead_used = sqlite.count_lead_units_spent(dataset, body.lead_id)
    lead_cap = settings.max_units_per_lead
    delta = 0 if is_cached else 1

    warnings: list[str] = []
    if not valid_format:
        warnings.append("Must be ledger Entry number (GJ-YYYY-NNNNNNN), NEVER Line ID (JEL-...).")
    elif entry is None:
        warnings.append(f"Transaction {tx} not found in ingested ledger.")
    if not is_cached and used + 1 > cap:
        warnings.append(f"Would exceed dataset budget cap ({used}/{cap}).")
    if not is_cached and body.lead_id and lead_used + 1 > lead_cap:
        warnings.append(f"Would exceed per-lead cap ({lead_used}/{lead_cap}).")

    return {
        "transaction_id": tx,
        "valid_format": valid_format,
        "exists_in_ledger": entry is not None,
        "entry": entry,
        "cache_hit": is_cached,
        "cached_state": existing["state"] if existing else None,
        "estimated_cost_units": delta,
        "idempotency_key": idem_key,
        "budget": {
            "current_used": used,
            "projected_used": used + delta,
            "dataset_cap": cap,
            "lead_used": lead_used,
            "lead_cap": lead_cap,
        },
        "rationale": body.rationale or "Targeted b=1 forensic probe (pulls entry paperwork + bundled entity records)",
        "can_execute": bool(valid_format and entry is not None and (is_cached or (used + 1 <= cap))),
        "warnings": warnings,
    }


@router.post("/execute")
async def pbc_execute_sse(dataset: DatasetName, body: PbcPreflightRequest) -> StreamingResponse:
    settings = get_settings()
    db = get_duck(dataset)
    sqlite = get_sqlite(dataset)
    tx = body.transaction_id.strip()
    if not ENTRY_TX_RE.match(tx):
        raise HTTPException(status_code=422, detail="Invalid transaction_id format (use GJ-YYYY-NNNNNNN)")

    queue: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    async def _on_event(evt: dict[str, Any]) -> None:
        await queue.put(evt)

    async def _runner() -> None:
        try:
            async with AuditClueClient(settings=settings) as client:
                res = await client.request_pbc_single(
                    dataset=dataset,
                    tx_id=tx,
                    sqlite=sqlite,
                    db=db,
                    lead_id=body.lead_id,
                    rationale=body.rationale,
                    on_event=_on_event,
                )
                await queue.put(
                    {
                        "stage": "done",
                        "result": {
                            "transaction_id": res.transaction_id,
                            "state": res.state,
                            "cache_hit": res.cache_hit,
                            "metered_delta": res.metered_delta,
                            "documents": [
                                {
                                    "document_id": d["document_id"],
                                    "filename": d["filename"],
                                    "content_type": d["content_type"],
                                    "bytes": d.get("bytes"),
                                    "sha256": d.get("sha256"),
                                    "doc_type_class": d.get("doc_type_class"),
                                }
                                for d in res.documents
                            ],
                            "unavailable": res.unavailable,
                            "collisions": res.collisions,
                            "usage": res.usage,
                        },
                    }
                )
        except Exception as exc:
            await queue.put({"stage": "error", "message": str(exc)})
        finally:
            await queue.put(None)

    async def _stream():
        task = asyncio.create_task(_runner())
        try:
            while True:
                item = await queue.get()
                if item is None:
                    break
                yield f"data: {json.dumps(item)}\n\n"
        finally:
            if not task.done():
                task.cancel()

    return StreamingResponse(_stream(), media_type="text/event-stream")
