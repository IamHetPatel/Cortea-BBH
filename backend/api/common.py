"""State and helpers shared by the API routers: dataset validation, per-dataset clients and the leads cache."""
from __future__ import annotations

import time
import uuid
from typing import Any

from fastapi import HTTPException

from backend.dataset_loader import DatasetStore
from backend.forensic_engine import ForensicEngine
from backend.pbc_client import AuditClueClient

# A new id on every server start; the browser drops practice-only session state when it changes.
SERVER_BOOT_ID: str = uuid.uuid4().hex

# Per-dataset in-memory caches for fast interactive UX
LEADS_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}
CLIENTS: dict[str, AuditClueClient] = {}
VALID_DATASETS = {"practice", "final"}


def validate_dataset(dataset: str) -> str:
    ds = dataset.lower().strip()
    if ds not in VALID_DATASETS:
        raise HTTPException(status_code=400, detail=f"Invalid dataset '{dataset}'. Must be 'practice' or 'final'.")
    return ds


def get_store(dataset: str) -> DatasetStore:
    ds = validate_dataset(dataset)
    return DatasetStore.get(ds)


def get_client(dataset: str) -> AuditClueClient:
    ds = validate_dataset(dataset)
    if ds not in CLIENTS:
        CLIENTS[ds] = AuditClueClient(ds)
    return CLIENTS[ds]


def get_leads(dataset: str, refresh: bool = False) -> list[dict[str, Any]]:
    ds = validate_dataset(dataset)
    cached = LEADS_CACHE.get(ds)
    if cached and not refresh and (time.time() - cached[0]) < 600:
        return cached[1]
    store = get_store(ds)
    engine = ForensicEngine(store)
    leads = engine.run_all()
    LEADS_CACHE[ds] = (time.time(), leads)
    return leads
