"""Shared per-dataset DuckDB and SQLite store registry for FastAPI routes."""

from __future__ import annotations

import threading

from tickmark.config import DatasetName, get_settings
from tickmark.storage.duckdb_store import DuckDBStore
from tickmark.storage.sqlite_store import SQLiteStore

_LOCK = threading.RLock()
_DUCK: dict[str, DuckDBStore] = {}
_SQLITE: dict[str, SQLiteStore] = {}


def get_duck(dataset: DatasetName) -> DuckDBStore:
    with _LOCK:
        if dataset not in _DUCK:
            settings = get_settings()
            _DUCK[dataset] = DuckDBStore(settings.duckdb_path(dataset))
        return _DUCK[dataset]


def get_sqlite(dataset: DatasetName) -> SQLiteStore:
    with _LOCK:
        if dataset not in _SQLITE:
            settings = get_settings()
            _SQLITE[dataset] = SQLiteStore(settings.sqlite_path(dataset))
        return _SQLITE[dataset]
