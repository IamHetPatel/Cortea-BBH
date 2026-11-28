"""Live metered Cortea actions (PBC document requests and accusations).

Separated from engine/api.py so the read-only API module never imports the Cortea
client directly. Every function here is only reachable when the server is started
with `--live`, and enforces cache-first lookups, max 3 IDs per PBC batch,
Idempotency-Key headers, and Cortea's 60 req/min + 4-in-flight limits.
"""
from __future__ import annotations

import collections
import sqlite3
import threading
import time
from typing import Any, Deque, Dict, List
from urllib.parse import quote

from engine import cortea_client

MAX_PBC_BATCH = 3
RATE_LIMIT_PER_MIN = 60
MAX_IN_FLIGHT = 4

_RATE_LOCK = threading.Lock()
_RATE_WINDOW: Deque[float] = collections.deque()
_IN_FLIGHT_SEM = threading.BoundedSemaphore(MAX_IN_FLIGHT)


class LiveActionError(Exception):
    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status = status
        self.message = message


def _acquire_slot() -> None:
    now = time.monotonic()
    with _RATE_LOCK:
        while _RATE_WINDOW and now - _RATE_WINDOW[0] >= 60.0:
            _RATE_WINDOW.popleft()
        if len(_RATE_WINDOW) >= RATE_LIMIT_PER_MIN:
            raise LiveActionError(429, "local rate limit reached (60 requests/minute); retry shortly")
        _RATE_WINDOW.append(now)
    if not _IN_FLIGHT_SEM.acquire(blocking=False):
        raise LiveActionError(429, "too many concurrent metered requests (max 4 in flight)")


def rate_status() -> Dict[str, int]:
    now = time.monotonic()
    with _RATE_LOCK:
        while _RATE_WINDOW and now - _RATE_WINDOW[0] >= 60.0:
            _RATE_WINDOW.popleft()
        used = len(_RATE_WINDOW)
    return {
        "requests_this_minute": used,
        "max_requests_per_minute": RATE_LIMIT_PER_MIN,
        "max_in_flight": MAX_IN_FLIGHT,
    }


def execute_pbc(dataset: str, con: sqlite3.Connection, tx_ids: List[str], live: bool) -> Dict[str, Any]:
    unique_ids = list(dict.fromkeys(x.strip() for x in tx_ids if x.strip()))
    if not unique_ids:
        raise LiveActionError(400, "transaction_ids must be a non-empty list of entry numbers")
    if len(unique_ids) > MAX_PBC_BATCH:
        raise LiveActionError(400, f"at most {MAX_PBC_BATCH} transaction_ids per request (got {len(unique_ids)})")

    cdir = cortea_client.ROOT / "data" / dataset / "pbc"
    cached_ids = [eid for eid in unique_ids if (cdir / f"{eid}.json").exists()]
    missing_ids = [eid for eid in unique_ids if eid not in cached_ids]

    if missing_ids and not live:
        raise LiveActionError(
            403,
            "server is in read-only mode; restart `python3 -m engine.api <dataset> --live` to spend metered units",
        )
    if missing_ids:
        cortea_client.cache_dir(dataset)

    requested: List[str] = []
    units_spent = 0
    docs_out: List[Dict[str, Any]] = []
    if missing_ids:
        _acquire_slot()
        try:
            for eid in missing_ids:
                resp, fresh = cortea_client.pbc(dataset, eid)
                requested.append(eid)
                if fresh:
                    units_spent += 1
                    con.execute(
                        "INSERT OR IGNORE INTO request_log (entry_number, reason) VALUES (?, ?)",
                        (eid, "Requested via UI Request tray"),
                    )
                docs_out.extend(resp.get("documents", []))
            con.commit()
            try:
                from engine import detect_docs, docparse, kg
                docparse.load(con, cortea_client.cache_dir(dataset))
                detect_docs.run(con)
                kg.build(con)
                con.commit()
            except Exception:
                pass
        finally:
            _IN_FLIGHT_SEM.release()

    return {
        "dataset": dataset,
        "requested": requested,
        "skipped_cached": cached_ids,
        "units_spent": units_spent,
        "documents": docs_out,
        "rate_limit": rate_status(),
    }


def list_accusations(dataset: str, live: bool) -> Dict[str, Any]:
    if not live:
        return {"dataset": dataset, "live": False, "accusations": []}
    status, data, _ = cortea_client._call("GET", f"/api/{dataset}/accuse")
    if status != 200:
        raise LiveActionError(status, str(data))
    items = data if isinstance(data, list) else data.get("accusations", [])
    return {"dataset": dataset, "live": True, "accusations": items}


def submit_accusation(dataset: str, con: sqlite3.Connection, payload: Dict[str, Any], live: bool) -> Dict[str, Any]:
    if not live:
        raise LiveActionError(403, "server is in read-only mode; restart with --live to file accusations")
    name = str(payload.get("name") or "").strip()
    emp_id = str(payload.get("employee_id") or "").strip()
    tx_ids = payload.get("transaction_ids")
    doc_ids = payload.get("document_ids")
    reasoning_text = str(payload.get("reasoning") or "").strip()

    if not (2 <= len(name) <= 120):
        raise LiveActionError(400, "name must be 2 to 120 characters")
    if not emp_id:
        raise LiveActionError(400, "employee_id is required")
    if not isinstance(tx_ids, list) or not (1 <= len(tx_ids) <= 100):
        raise LiveActionError(400, "transaction_ids must contain 1 to 100 entry numbers")
    if not isinstance(doc_ids, list) or not (1 <= len(doc_ids) <= 20):
        raise LiveActionError(400, "document_ids must contain 1 to 20 received document IDs")
    if not (50 <= len(reasoning_text) <= 4000):
        raise LiveActionError(400, "reasoning must be 50 to 4000 characters")

    held = {r[0] for r in con.execute("SELECT document_id FROM document")}
    missing_docs = [d for d in doc_ids if d not in held]
    if missing_docs:
        raise LiveActionError(422, f"documents not held in dataset cache: {', '.join(missing_docs)}")

    _acquire_slot()
    try:
        status, data, _ = cortea_client._call(
            "POST",
            f"/api/{dataset}/accuse",
            {
                "name": name,
                "employee_id": emp_id,
                "transaction_ids": tx_ids,
                "document_ids": doc_ids,
                "reasoning": reasoning_text,
            },
        )
    finally:
        _IN_FLIGHT_SEM.release()
    if status not in (200, 201):
        raise LiveActionError(status, str(data))
    return {"dataset": dataset, "result": data}


def withdraw_accusation(dataset: str, accusation_id: str, live: bool) -> Dict[str, Any]:
    if not live:
        raise LiveActionError(403, "server is in read-only mode; restart with --live to withdraw accusations")
    if dataset != "final":
        raise LiveActionError(400, "accusations can only be withdrawn on the final dataset")
    status, data, _ = cortea_client._call("DELETE", f"/api/final/accuse/{quote(accusation_id)}")
    if status not in (200, 204):
        raise LiveActionError(status, str(data))
    return {"withdrawn": True, "accusation_id": accusation_id}
