"""Rebuildable DuckDB OLAP store (no Pandas/Polars; direct NumPy export)."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import duckdb
import numpy as np


class DuckDBStore:
    """Thread-safe DuckDB wrapper for analytical queries over ledger + company records."""

    def __init__(self, db_path: Path, *, recreate: bool = False) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        if recreate:
            for suffix in ("", ".wal"):
                p = Path(f"{self.db_path}{suffix}")
                if p.exists():
                    p.unlink()
        self._lock = threading.RLock()
        self._conn = duckdb.connect(str(self.db_path))
        self._conn.execute("SET threads TO 4;")
        self._conn.execute("SET memory_limit = '3GB';")

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def execute(self, sql: str, params: list[Any] | tuple[Any, ...] | None = None) -> duckdb.DuckDBPyConnection:
        with self._lock:
            if params is not None:
                return self._conn.execute(sql, params)
            return self._conn.execute(sql)

    def executemany(self, sql: str, rows: list[tuple[Any, ...]]) -> None:
        if not rows:
            return
        with self._lock:
            self._conn.executemany(sql, rows)

    def fetchall_dicts(self, sql: str, params: list[Any] | tuple[Any, ...] | None = None) -> list[dict[str, Any]]:
        with self._lock:
            cur = self._conn.execute(sql, params) if params is not None else self._conn.execute(sql)
            cols = [d[0] for d in cur.description]
            return [dict(zip(cols, row)) for row in cur.fetchall()]

    def fetchone_dict(self, sql: str, params: list[Any] | tuple[Any, ...] | None = None) -> dict[str, Any] | None:
        with self._lock:
            cur = self._conn.execute(sql, params) if params is not None else self._conn.execute(sql)
            row = cur.fetchone()
            if row is None:
                return None
            cols = [d[0] for d in cur.description]
            return dict(zip(cols, row))

    def fetch_numpy(self, sql: str, params: list[Any] | tuple[Any, ...] | None = None) -> dict[str, np.ndarray]:
        with self._lock:
            cur = self._conn.execute(sql, params) if params is not None else self._conn.execute(sql)
            return cur.fetchnumpy()

    def table_exists(self, table_name: str) -> bool:
        row = self.fetchone_dict(
            "SELECT COUNT(*) AS cnt FROM information_schema.tables WHERE table_name = ?",
            [table_name],
        )
        return bool(row and row["cnt"] > 0)
