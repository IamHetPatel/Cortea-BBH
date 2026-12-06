"""Which private practice data is on this machine, for the tests that need it.

The practice company is downloaded from the Audit Clue API with a team token, so it never ships with the repository.
Tests that read it skip with a clear reason when it is missing; every other test runs on a fresh clone and in CI.
"""
from __future__ import annotations

import sqlite3
import unittest
from pathlib import Path

PRACTICE = Path(__file__).resolve().parents[1] / "data" / "practice"


def _documents_cached() -> bool:
    db = PRACTICE / "pbc_cache.db"
    if not db.exists():
        return False
    try:
        con = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
        try:
            return con.execute("SELECT COUNT(*) FROM documents").fetchone()[0] > 0
        finally:
            con.close()
    except sqlite3.Error:
        return False


HAS_LEDGER = (PRACTICE / "ledger.csv").exists()
HAS_LEDGER_DB = (PRACTICE / "ledger.duckdb").exists()
HAS_DOCUMENTS = HAS_LEDGER_DB and (PRACTICE / "engine.sqlite").exists() and _documents_cached()

_WHY = "(downloaded from the Audit Clue API with a team token)"
requires_ledger = unittest.skipUnless(HAS_LEDGER, f"practice ledger.csv not present {_WHY}")
requires_ledger_db = unittest.skipUnless(HAS_LEDGER_DB, f"practice ledger.duckdb not present {_WHY}")
requires_documents = unittest.skipUnless(HAS_DOCUMENTS, f"practice documents not cached {_WHY}")
