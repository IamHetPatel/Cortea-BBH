"""Start an isolated Vouch test server on port 8011 for Playwright golden tests.

Copies data/practice/ledger.duckdb to a temporary file so it never contends with a
running dev server's DuckDB file lock, and always serves the latest backend + built frontend.
"""
from __future__ import annotations

import atexit
import os
import shutil
import tempfile
from pathlib import Path

import uvicorn

# Golden Playwright suite asserts populated Practice dossiers and pre-cached documents.
os.environ.setdefault("PRACTICE_CLEAN_SLATE", "false")

from backend.config import settings
from backend.dataset_loader import DatasetStore

PORT = int(os.environ.get("GOLDEN_PORT", "8011"))


def _prepare_isolated_store() -> None:
    tmp_dir = Path(tempfile.mkdtemp(prefix="vouch_golden_"))

    def _cleanup() -> None:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    atexit.register(_cleanup)

    for ds in ("practice", "final"):
        src_db = settings.dataset_dir(ds) / "ledger.duckdb"
        if src_db.exists():
            dst_db = tmp_dir / f"{ds}_ledger.duckdb"
            shutil.copy2(src_db, dst_db)
            store = DatasetStore(ds)
            store.db_path = dst_db
            DatasetStore._instances[ds] = store


if __name__ == "__main__":
    _prepare_isolated_store()
    from backend.main import app  # noqa: E402

    uvicorn.run(app, host="127.0.0.1", port=PORT, log_level="warning")
