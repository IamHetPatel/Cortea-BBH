"""Practice clean slate: every server start can forget what was fetched from the API for the practice company.

Only the free base files are kept, so each run on practice starts at 0 units and 0 accusations. Never touches `final`.
"""
from __future__ import annotations

import gzip
import logging
import shutil
from typing import Any

from backend import het_engine
from backend.api.common import CLIENTS, LEADS_CACHE
from backend.config import settings

log = logging.getLogger("vouch")


def reset_practice_clean_slate() -> dict[str, Any]:
    """Wipe all API-fetched PBC files, caches, accusations, and derived doc state for Practice ONLY.

    Keeps only the free base files (`ledger.csv.gz`, `ledger.csv`, `records.zip`, `records/`, `ledger.duckdb`)
    and rebuilds a clean base-files-only `engine.sqlite`. Never touches `final`.
    """
    ds = "practice"
    ds_dir = settings.data_dir / ds
    removed: list[str] = []

    LEADS_CACHE.pop(ds, None)
    CLIENTS.pop(ds, None)
    het_engine.invalidate_cache(ds)

    if ds_dir.exists():
        for fname in (
            "pbc_cache.db",
            "pbc_cache.db-wal",
            "pbc_cache.db-shm",
            "engine.sqlite",
            "engine.sqlite-wal",
            "engine.sqlite-shm",
        ):
            p = ds_dir / fname
            if p.exists():
                try:
                    p.unlink()
                    removed.append(fname)
                except OSError as exc:
                    log.warning("practice clean-slate: could not remove %s: %s", p, exc)

        for dname in ("pbc_docs", "pbc", "llm_cache"):
            d = ds_dir / dname
            if d.exists():
                try:
                    shutil.rmtree(d)
                    removed.append(f"{dname}/")
                except OSError as exc:
                    log.warning("practice clean-slate: could not remove %s: %s", d, exc)

        # Rebuild base-files-only engine.sqlite if the free base files are already present
        records_idx = ds_dir / "records" / "index.csv"
        plain_csv = ds_dir / "ledger.csv"
        gz_csv = ds_dir / "ledger.csv.gz"
        if records_idx.exists() and (plain_csv.exists() or gz_csv.exists()):
            if not plain_csv.exists() and gz_csv.exists():
                try:
                    with gzip.open(gz_csv, "rb") as src, plain_csv.open("wb") as dst:
                        shutil.copyfileobj(src, dst)
                except OSError as exc:
                    log.warning("practice clean-slate: could not decompress ledger.csv.gz: %s", exc)
            if plain_csv.exists():
                try:
                    het_engine.ensure_engine_db(ds, rebuild=True)
                except Exception as exc:  # noqa: BLE001
                    log.warning("practice clean-slate: could not rebuild base engine.sqlite: %s", exc)

    log.info("practice clean-slate reset complete (removed=%s)", removed)
    return {"dataset": ds, "removed": removed}
