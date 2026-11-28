"""Sacred SQLite WAL state store — NEVER wiped; crash-safe PBC metering & workpapers."""

from __future__ import annotations

import hashlib
import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class BudgetExceededError(RuntimeError):
    """Raised when a PBC call would exceed a configured dataset or per-lead unit cap."""


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def compute_idempotency_key(dataset: str, dataset_version: str, tx_id: str) -> str:
    digest = hashlib.sha256(f"{dataset}:{dataset_version}:{tx_id}".encode("utf-8")).hexdigest()[:32]
    return f"pbc-{dataset}-{digest}"


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS dataset_meta (
  dataset TEXT PRIMARY KEY,
  dataset_version TEXT NOT NULL DEFAULT 'v0',
  ledger_sha256 TEXT,
  records_sha256 TEXT,
  last_usage_json TEXT,
  synced_at TEXT
);

CREATE TABLE IF NOT EXISTS pbc_requests (
  dataset TEXT NOT NULL,
  dataset_version TEXT NOT NULL,
  transaction_id TEXT NOT NULL,
  idempotency_key TEXT UNIQUE NOT NULL,
  state TEXT NOT NULL CHECK(state IN ('inflight','ready','no_evidence','too_broad','unknown_tx','failed')),
  request_id TEXT,
  lead_id TEXT,
  rationale TEXT,
  metered_units INTEGER NOT NULL DEFAULT 0,
  http_status INTEGER,
  response_json TEXT,
  unavailable_json TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  PRIMARY KEY (dataset, dataset_version, transaction_id)
);

CREATE TABLE IF NOT EXISTS pbc_documents (
  dataset TEXT NOT NULL,
  document_id TEXT NOT NULL,
  filename TEXT NOT NULL,
  content_type TEXT NOT NULL,
  download_path TEXT NOT NULL,
  bytes INTEGER,
  sha256 TEXT,
  local_path TEXT,
  download_status TEXT NOT NULL CHECK(download_status IN ('pending','verified','error')),
  doc_type_class TEXT,
  parsed_json TEXT,
  plain_text TEXT,
  downloaded_at TEXT,
  PRIMARY KEY (dataset, document_id)
);

CREATE TABLE IF NOT EXISTS pbc_tx_documents (
  dataset TEXT NOT NULL,
  transaction_id TEXT NOT NULL,
  document_id TEXT NOT NULL,
  PRIMARY KEY (dataset, transaction_id, document_id)
);

CREATE TABLE IF NOT EXISTS vlm_cache (
  file_sha256 TEXT PRIMARY KEY,
  model TEXT NOT NULL,
  extracted_json TEXT NOT NULL,
  raw_text TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS cases (
  case_id TEXT PRIMARY KEY,
  dataset TEXT NOT NULL,
  lead_id TEXT NOT NULL,
  scheme_family TEXT NOT NULL,
  primary_entity_id TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('open','probing','ready_for_review','cleared','accused','withdrawn')),
  evidence_tier TEXT CHECK(evidence_tier IN ('A','B','C','D','UNSCORED')) DEFAULT 'UNSCORED',
  posterior_prob REAL,
  sprt_llr REAL DEFAULT 0.0,
  units_spent INTEGER NOT NULL DEFAULT 0,
  suspect_person_id TEXT,
  suspect_name TEXT,
  suspect_employee_no TEXT,
  prosecutor_json TEXT,
  defense_json TEXT,
  tickmarks_json TEXT,
  reasoning_draft TEXT,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS case_person_dispositions (
  case_id TEXT NOT NULL REFERENCES cases(case_id) ON DELETE CASCADE,
  person_id TEXT NOT NULL,
  name TEXT NOT NULL,
  role_on_ledger TEXT NOT NULL,
  disposition TEXT NOT NULL CHECK(disposition IN ('pending','accused','cleared_with_evidence','escalated')),
  evidence_doc_id TEXT,
  notes TEXT,
  PRIMARY KEY (case_id, person_id)
);

CREATE TABLE IF NOT EXISTS accusations (
  local_id TEXT PRIMARY KEY,
  dataset TEXT NOT NULL,
  case_id TEXT REFERENCES cases(case_id),
  accusation_id TEXT,
  name TEXT NOT NULL,
  employee_id TEXT NOT NULL,
  transaction_ids_json TEXT NOT NULL,
  document_ids_json TEXT NOT NULL,
  reasoning TEXT NOT NULL,
  status TEXT NOT NULL CHECK(status IN ('draft','submitted','withdrawn','rejected')),
  correct INTEGER,
  entries_matched INTEGER,
  entries_cited INTEGER,
  server_response_json TEXT,
  submitted_at TEXT,
  withdrawn_at TEXT
);

CREATE TABLE IF NOT EXISTS api_audit_log (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,
  dataset TEXT NOT NULL,
  method TEXT NOT NULL,
  path TEXT NOT NULL,
  idempotency_key TEXT,
  http_status INTEGER,
  metered_delta INTEGER NOT NULL DEFAULT 0,
  cache_hit INTEGER NOT NULL DEFAULT 0,
  latency_ms INTEGER,
  error_code TEXT,
  note TEXT
);
"""


class SQLiteStore:
    """Thread-safe SQLite WAL store for sacred PBC state, vault index, and case workpapers."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(
            str(self.db_path),
            isolation_level=None,  # explicit BEGIN IMMEDIATE control
            check_same_thread=False,
        )
        self._conn.row_factory = sqlite3.Row
        self._init_db()

    def _init_db(self) -> None:
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL;")
            self._conn.execute("PRAGMA synchronous=FULL;")
            self._conn.execute("PRAGMA busy_timeout=5000;")
            self._conn.execute("PRAGMA foreign_keys=ON;")
            self._conn.executescript(SCHEMA_SQL)

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    # ------------------------------------------------------------------
    # Dataset Metadata
    # ------------------------------------------------------------------
    def get_dataset_meta(self, dataset: str) -> dict[str, Any]:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM dataset_meta WHERE dataset = ?", (dataset,)
            ).fetchone()
            if not row:
                now = utc_now_iso()
                self._conn.execute(
                    "INSERT OR IGNORE INTO dataset_meta (dataset, dataset_version, synced_at) VALUES (?, 'v0', ?)",
                    (dataset, now),
                )
                return {
                    "dataset": dataset,
                    "dataset_version": "v0",
                    "ledger_sha256": None,
                    "records_sha256": None,
                    "last_usage_json": None,
                    "synced_at": now,
                }
            return dict(row)

    def update_dataset_meta(
        self,
        dataset: str,
        *,
        dataset_version: str | None = None,
        ledger_sha256: str | None = None,
        records_sha256: str | None = None,
        usage: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            cur = self.get_dataset_meta(dataset)
            now = utc_now_iso()
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute(
                    """
                    INSERT INTO dataset_meta (dataset, dataset_version, ledger_sha256, records_sha256, last_usage_json, synced_at)
                    VALUES (?, ?, ?, ?, ?, ?)
                    ON CONFLICT(dataset) DO UPDATE SET
                      dataset_version = COALESCE(excluded.dataset_version, dataset_meta.dataset_version),
                      ledger_sha256 = COALESCE(excluded.ledger_sha256, dataset_meta.ledger_sha256),
                      records_sha256 = COALESCE(excluded.records_sha256, dataset_meta.records_sha256),
                      last_usage_json = COALESCE(excluded.last_usage_json, dataset_meta.last_usage_json),
                      synced_at = excluded.synced_at
                    """,
                    (
                        dataset,
                        dataset_version or cur["dataset_version"],
                        ledger_sha256,
                        records_sha256,
                        json.dumps(usage) if usage is not None else None,
                        now,
                    ),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    # ------------------------------------------------------------------
    # Crash-Safe PBC Lease & Caching
    # ------------------------------------------------------------------
    def get_pbc_request(self, dataset: str, tx_id: str, dataset_version: str | None = None) -> dict[str, Any] | None:
        with self._lock:
            if dataset_version:
                row = self._conn.execute(
                    "SELECT * FROM pbc_requests WHERE dataset = ? AND dataset_version = ? AND transaction_id = ?",
                    (dataset, dataset_version, tx_id),
                ).fetchone()
            else:
                row = self._conn.execute(
                    "SELECT * FROM pbc_requests WHERE dataset = ? AND transaction_id = ? ORDER BY updated_at DESC LIMIT 1",
                    (dataset, tx_id),
                ).fetchone()
            return dict(row) if row else None

    def count_metered_units_spent(self, dataset: str) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(SUM(metered_units), 0) AS total FROM pbc_requests WHERE dataset = ? AND state = 'ready'",
                (dataset,),
            ).fetchone()
            local_total = int(row["total"]) if row else 0
            meta = self.get_dataset_meta(dataset)
            server_total = 0
            if meta.get("last_usage_json"):
                try:
                    server_total = int(json.loads(meta["last_usage_json"]).get("metered_units", 0))
                except Exception:
                    server_total = 0
            return max(local_total, server_total)

    def count_lead_units_spent(self, dataset: str, lead_id: str | None) -> int:
        if not lead_id:
            return 0
        with self._lock:
            row = self._conn.execute(
                "SELECT COALESCE(SUM(metered_units), 0) AS total FROM pbc_requests WHERE dataset = ? AND lead_id = ? AND state = 'ready'",
                (dataset, lead_id),
            ).fetchone()
            return int(row["total"]) if row else 0

    def acquire_pbc_lease(
        self,
        *,
        dataset: str,
        dataset_version: str,
        tx_id: str,
        lead_id: str | None,
        rationale: str,
        max_dataset_units: int,
        max_lead_units: int,
        force_budget: bool = False,
    ) -> tuple[str, dict[str, Any]]:
        """Atomically check cache or insert an inflight lease BEFORE any HTTP POST.

        Returns:
          - ("cached", row_dict) if already settled ('ready', 'no_evidence', 'unknown_tx')
          - ("inflight_replay", row_dict) if an interrupted inflight lease exists (reuse same Idempotency-Key!)
          - ("acquired", row_dict) if a fresh inflight lease was written
        """
        with self._lock:
            now = utc_now_iso()
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                existing = self._conn.execute(
                    """
                    SELECT * FROM pbc_requests
                    WHERE dataset = ? AND transaction_id = ?
                    ORDER BY CASE WHEN state = 'ready' THEN 0 WHEN state = 'inflight' THEN 1 ELSE 2 END, updated_at DESC
                    LIMIT 1
                    """,
                    (dataset, tx_id),
                ).fetchone()

                if existing:
                    row = dict(existing)
                    if row["state"] in ("ready", "no_evidence", "unknown_tx"):
                        self._conn.execute(
                            """
                            INSERT INTO api_audit_log (ts, dataset, method, path, idempotency_key, http_status, metered_delta, cache_hit, latency_ms, note)
                            VALUES (?, ?, 'CACHE', ?, ?, 200, 0, 1, 0, ?)
                            """,
                            (now, dataset, f"/api/{dataset}/pbc", row["idempotency_key"], f"Cache hit for {tx_id}"),
                        )
                        self._conn.execute("COMMIT")
                        return "cached", row
                    if row["state"] == "inflight":
                        self._conn.execute("COMMIT")
                        return "inflight_replay", row
                    # Previously failed/too_broad -> promote back to inflight with same key
                    self._conn.execute(
                        "UPDATE pbc_requests SET state = 'inflight', rationale = ?, updated_at = ? WHERE idempotency_key = ?",
                        (rationale, now, row["idempotency_key"]),
                    )
                    row["state"] = "inflight"
                    self._conn.execute("COMMIT")
                    return "inflight_replay", row

                # New transaction_id -> enforce budget circuit breakers BEFORE sending
                if not force_budget:
                    cur_ds_row = self._conn.execute(
                        "SELECT COALESCE(SUM(metered_units), 0) AS total FROM pbc_requests WHERE dataset = ? AND state = 'ready'",
                        (dataset,),
                    ).fetchone()
                    ds_used = int(cur_ds_row["total"]) if cur_ds_row else 0
                    meta_row = self._conn.execute(
                        "SELECT last_usage_json FROM dataset_meta WHERE dataset = ?", (dataset,)
                    ).fetchone()
                    if meta_row and meta_row["last_usage_json"]:
                        ds_used = max(ds_used, int(json.loads(meta_row["last_usage_json"]).get("metered_units", 0)))
                    inflight_row = self._conn.execute(
                        "SELECT COUNT(*) AS cnt FROM pbc_requests WHERE dataset = ? AND state = 'inflight'",
                        (dataset,),
                    ).fetchone()
                    ds_inflight = int(inflight_row["cnt"]) if inflight_row else 0
                    if ds_used + ds_inflight + 1 > max_dataset_units:
                        self._conn.execute("ROLLBACK")
                        raise BudgetExceededError(
                            f"Dataset '{dataset}' budget cap reached: used={ds_used}, inflight={ds_inflight}, cap={max_dataset_units}"
                        )
                    if lead_id:
                        lead_row = self._conn.execute(
                            "SELECT COUNT(*) AS cnt FROM pbc_requests WHERE dataset = ? AND lead_id = ? AND state IN ('ready','inflight')",
                            (dataset, lead_id),
                        ).fetchone()
                        lead_used = int(lead_row["cnt"]) if lead_row else 0
                        if lead_used + 1 > max_lead_units:
                            self._conn.execute("ROLLBACK")
                            raise BudgetExceededError(
                                f"Lead '{lead_id}' per-lead cap reached: used={lead_used}, cap={max_lead_units}"
                            )

                idem_key = compute_idempotency_key(dataset, dataset_version, tx_id)
                self._conn.execute(
                    """
                    INSERT INTO pbc_requests (
                      dataset, dataset_version, transaction_id, idempotency_key,
                      state, lead_id, rationale, metered_units, created_at, updated_at
                    ) VALUES (?, ?, ?, ?, 'inflight', ?, ?, 0, ?, ?)
                    """,
                    (dataset, dataset_version, tx_id, idem_key, lead_id, rationale, now, now),
                )
                row = dict(
                    self._conn.execute(
                        "SELECT * FROM pbc_requests WHERE idempotency_key = ?", (idem_key,)
                    ).fetchone()
                )
                self._conn.execute("COMMIT")
                return "acquired", row
            except Exception:
                if self._conn.in_transaction:
                    self._conn.execute("ROLLBACK")
                raise

    def record_pbc_result(
        self,
        *,
        dataset: str,
        idempotency_key: str,
        tx_id: str,
        state: str,
        http_status: int,
        latency_ms: int,
        request_id: str | None = None,
        server_dataset_version: str | None = None,
        metered_units: int = 0,
        response_payload: dict[str, Any] | None = None,
        documents: list[dict[str, Any]] | None = None,
        unavailable: list[dict[str, Any]] | None = None,
        usage: dict[str, Any] | None = None,
        error_code: str | None = None,
        note: str | None = None,
    ) -> None:
        with self._lock:
            now = utc_now_iso()
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute(
                    """
                    UPDATE pbc_requests
                    SET state = ?, request_id = ?, metered_units = ?, http_status = ?,
                        response_json = ?, unavailable_json = ?, updated_at = ?
                    WHERE idempotency_key = ?
                    """,
                    (
                        state,
                        request_id,
                        metered_units,
                        http_status,
                        json.dumps(response_payload) if response_payload is not None else None,
                        json.dumps(unavailable or []),
                        now,
                        idempotency_key,
                    ),
                )
                for doc in documents or []:
                    self._conn.execute(
                        """
                        INSERT INTO pbc_documents (
                          dataset, document_id, filename, content_type, download_path,
                          bytes, sha256, download_status
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, 'pending')
                        ON CONFLICT(dataset, document_id) DO UPDATE SET
                          filename = excluded.filename,
                          content_type = excluded.content_type,
                          download_path = excluded.download_path,
                          bytes = COALESCE(pbc_documents.bytes, excluded.bytes),
                          sha256 = COALESCE(pbc_documents.sha256, excluded.sha256)
                        """,
                        (
                            dataset,
                            doc["document_id"],
                            doc["filename"],
                            doc["content_type"],
                            doc["download_path"],
                            doc.get("bytes"),
                            doc.get("sha256"),
                        ),
                    )
                    self._conn.execute(
                        "INSERT OR IGNORE INTO pbc_tx_documents (dataset, transaction_id, document_id) VALUES (?, ?, ?)",
                        (dataset, tx_id, doc["document_id"]),
                    )

                if usage is not None or server_dataset_version is not None:
                    self._conn.execute(
                        """
                        INSERT INTO dataset_meta (dataset, dataset_version, last_usage_json, synced_at)
                        VALUES (?, COALESCE(?, 'v0'), ?, ?)
                        ON CONFLICT(dataset) DO UPDATE SET
                          dataset_version = COALESCE(?, dataset_meta.dataset_version),
                          last_usage_json = COALESCE(?, dataset_meta.last_usage_json),
                          synced_at = excluded.synced_at
                        """,
                        (
                            dataset,
                            server_dataset_version,
                            json.dumps(usage) if usage is not None else None,
                            now,
                            server_dataset_version,
                            json.dumps(usage) if usage is not None else None,
                        ),
                    )

                self._conn.execute(
                    """
                    INSERT INTO api_audit_log (
                      ts, dataset, method, path, idempotency_key, http_status,
                      metered_delta, cache_hit, latency_ms, error_code, note
                    ) VALUES (?, ?, 'POST', ?, ?, ?, ?, 0, ?, ?, ?)
                    """,
                    (
                        now,
                        dataset,
                        f"/api/{dataset}/pbc",
                        idempotency_key,
                        http_status,
                        metered_units,
                        latency_ms,
                        error_code,
                        note or f"tx={tx_id} state={state}",
                    ),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    # ------------------------------------------------------------------
    # Documents & VLM Cache
    # ------------------------------------------------------------------
    def get_document(self, dataset: str, document_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM pbc_documents WHERE dataset = ? AND document_id = ?",
                (dataset, document_id),
            ).fetchone()
            return dict(row) if row else None

    def list_documents_for_tx(self, dataset: str, tx_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT d.* FROM pbc_documents d
                JOIN pbc_tx_documents m ON d.dataset = m.dataset AND d.document_id = m.document_id
                WHERE m.dataset = ? AND m.transaction_id = ?
                ORDER BY d.filename
                """,
                (dataset, tx_id),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_all_documents(self, dataset: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM pbc_documents WHERE dataset = ? ORDER BY downloaded_at DESC, filename",
                (dataset,),
            ).fetchall()
            return [dict(r) for r in rows]

    def list_held_document_ids(self, dataset: str) -> set[str]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT document_id FROM pbc_documents WHERE dataset = ?",
                (dataset,),
            ).fetchall()
            return {r["document_id"] for r in rows}

    def mark_document_downloaded(
        self,
        *,
        dataset: str,
        document_id: str,
        local_path: str,
        num_bytes: int,
        sha256: str,
        latency_ms: int,
    ) -> None:
        with self._lock:
            now = utc_now_iso()
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute(
                    """
                    UPDATE pbc_documents
                    SET local_path = ?, bytes = ?, sha256 = ?, download_status = 'verified', downloaded_at = ?
                    WHERE dataset = ? AND document_id = ?
                    """,
                    (local_path, num_bytes, sha256, now, dataset, document_id),
                )
                self._conn.execute(
                    """
                    INSERT INTO api_audit_log (ts, dataset, method, path, http_status, metered_delta, cache_hit, latency_ms, note)
                    VALUES (?, ?, 'GET', ?, 200, 0, 0, ?, ?)
                    """,
                    (now, dataset, f"/api/{dataset}/documents/{document_id}", latency_ms, f"{num_bytes}B sha256={sha256[:12]}"),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def save_document_parsed(
        self,
        *,
        dataset: str,
        document_id: str,
        doc_type_class: str,
        parsed_json: dict[str, Any],
        plain_text: str,
    ) -> None:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute(
                    """
                    UPDATE pbc_documents
                    SET doc_type_class = ?, parsed_json = ?, plain_text = ?
                    WHERE dataset = ? AND document_id = ?
                    """,
                    (doc_type_class, json.dumps(parsed_json), plain_text, dataset, document_id),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def get_vlm_cache(self, file_sha256: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM vlm_cache WHERE file_sha256 = ?", (file_sha256,)
            ).fetchone()
            return dict(row) if row else None

    def save_vlm_cache(self, file_sha256: str, model: str, extracted: dict[str, Any], raw_text: str) -> None:
        with self._lock:
            now = utc_now_iso()
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute(
                    """
                    INSERT OR REPLACE INTO vlm_cache (file_sha256, model, extracted_json, raw_text, created_at)
                    VALUES (?, ?, ?, ?, ?)
                    """,
                    (file_sha256, model, json.dumps(extracted), raw_text, now),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    # ------------------------------------------------------------------
    # Cases, Dispositions, Accusations & Audit Log
    # ------------------------------------------------------------------
    def upsert_case(self, case: dict[str, Any]) -> None:
        with self._lock:
            now = utc_now_iso()
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute(
                    """
                    INSERT INTO cases (
                      case_id, dataset, lead_id, scheme_family, primary_entity_id,
                      status, evidence_tier, posterior_prob, sprt_llr, units_spent,
                      suspect_person_id, suspect_name, suspect_employee_no,
                      prosecutor_json, defense_json, tickmarks_json, reasoning_draft, updated_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(case_id) DO UPDATE SET
                      status = excluded.status,
                      evidence_tier = excluded.evidence_tier,
                      posterior_prob = excluded.posterior_prob,
                      sprt_llr = excluded.sprt_llr,
                      units_spent = excluded.units_spent,
                      suspect_person_id = excluded.suspect_person_id,
                      suspect_name = excluded.suspect_name,
                      suspect_employee_no = excluded.suspect_employee_no,
                      prosecutor_json = COALESCE(excluded.prosecutor_json, cases.prosecutor_json),
                      defense_json = COALESCE(excluded.defense_json, cases.defense_json),
                      tickmarks_json = COALESCE(excluded.tickmarks_json, cases.tickmarks_json),
                      reasoning_draft = COALESCE(excluded.reasoning_draft, cases.reasoning_draft),
                      updated_at = excluded.updated_at
                    """,
                    (
                        case["case_id"],
                        case["dataset"],
                        case["lead_id"],
                        case["scheme_family"],
                        case["primary_entity_id"],
                        case.get("status", "open"),
                        case.get("evidence_tier", "UNSCORED"),
                        case.get("posterior_prob"),
                        case.get("sprt_llr", 0.0),
                        case.get("units_spent", 0),
                        case.get("suspect_person_id"),
                        case.get("suspect_name"),
                        case.get("suspect_employee_no"),
                        json.dumps(case["prosecutor"]) if case.get("prosecutor") is not None else case.get("prosecutor_json"),
                        json.dumps(case["defense"]) if case.get("defense") is not None else case.get("defense_json"),
                        json.dumps(case["tickmarks"]) if case.get("tickmarks") is not None else case.get("tickmarks_json"),
                        case.get("reasoning_draft"),
                        now,
                    ),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def get_case(self, case_id: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM cases WHERE case_id = ?", (case_id,)).fetchone()
            if not row:
                return None
            out = dict(row)
            disps = self._conn.execute(
                "SELECT * FROM case_person_dispositions WHERE case_id = ? ORDER BY person_id",
                (case_id,),
            ).fetchall()
            out["dispositions"] = [dict(d) for d in disps]
            return out

    def list_cases(self, dataset: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM cases WHERE dataset = ? ORDER BY updated_at DESC", (dataset,)
            ).fetchall()
            out = []
            for r in rows:
                item = dict(r)
                disps = self._conn.execute(
                    "SELECT * FROM case_person_dispositions WHERE case_id = ? ORDER BY person_id",
                    (item["case_id"],),
                ).fetchall()
                item["dispositions"] = [dict(d) for d in disps]
                out.append(item)
            return out

    def upsert_person_dispositions(self, case_id: str, dispositions: list[dict[str, Any]]) -> None:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                for d in dispositions:
                    self._conn.execute(
                        """
                        INSERT INTO case_person_dispositions (
                          case_id, person_id, name, role_on_ledger, disposition, evidence_doc_id, notes
                        ) VALUES (?, ?, ?, ?, ?, ?, ?)
                        ON CONFLICT(case_id, person_id) DO UPDATE SET
                          name = excluded.name,
                          role_on_ledger = excluded.role_on_ledger,
                          disposition = excluded.disposition,
                          evidence_doc_id = COALESCE(excluded.evidence_doc_id, case_person_dispositions.evidence_doc_id),
                          notes = COALESCE(excluded.notes, case_person_dispositions.notes)
                        """,
                        (
                            case_id,
                            d["person_id"],
                            d["name"],
                            d["role_on_ledger"],
                            d.get("disposition", "pending"),
                            d.get("evidence_doc_id"),
                            d.get("notes"),
                        ),
                    )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def save_accusation(self, acc: dict[str, Any]) -> None:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute(
                    """
                    INSERT INTO accusations (
                      local_id, dataset, case_id, accusation_id, name, employee_id,
                      transaction_ids_json, document_ids_json, reasoning, status,
                      correct, entries_matched, entries_cited, server_response_json,
                      submitted_at, withdrawn_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(local_id) DO UPDATE SET
                      accusation_id = COALESCE(excluded.accusation_id, accusations.accusation_id),
                      status = excluded.status,
                      correct = excluded.correct,
                      entries_matched = excluded.entries_matched,
                      entries_cited = excluded.entries_cited,
                      server_response_json = excluded.server_response_json,
                      submitted_at = COALESCE(excluded.submitted_at, accusations.submitted_at),
                      withdrawn_at = COALESCE(excluded.withdrawn_at, accusations.withdrawn_at)
                    """,
                    (
                        acc["local_id"],
                        acc["dataset"],
                        acc.get("case_id"),
                        acc.get("accusation_id"),
                        acc["name"],
                        acc["employee_id"],
                        json.dumps(acc["transaction_ids"]),
                        json.dumps(acc["document_ids"]),
                        acc["reasoning"],
                        acc["status"],
                        None if acc.get("correct") is None else (1 if acc["correct"] else 0),
                        acc.get("entries_matched"),
                        acc.get("entries_cited"),
                        json.dumps(acc["server_response"]) if acc.get("server_response") is not None else None,
                        acc.get("submitted_at"),
                        acc.get("withdrawn_at"),
                    ),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def list_accusations(self, dataset: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM accusations WHERE dataset = ? ORDER BY submitted_at DESC, local_id",
                (dataset,),
            ).fetchall()
            return [dict(r) for r in rows]

    def append_audit_log(
        self,
        *,
        dataset: str,
        method: str,
        path: str,
        http_status: int | None,
        metered_delta: int = 0,
        cache_hit: int = 0,
        latency_ms: int = 0,
        idempotency_key: str | None = None,
        error_code: str | None = None,
        note: str | None = None,
    ) -> None:
        with self._lock:
            self._conn.execute("BEGIN IMMEDIATE")
            try:
                self._conn.execute(
                    """
                    INSERT INTO api_audit_log (
                      ts, dataset, method, path, idempotency_key, http_status,
                      metered_delta, cache_hit, latency_ms, error_code, note
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        utc_now_iso(),
                        dataset,
                        method,
                        path,
                        idempotency_key,
                        http_status,
                        metered_delta,
                        cache_hit,
                        latency_ms,
                        error_code,
                        note,
                    ),
                )
                self._conn.execute("COMMIT")
            except Exception:
                self._conn.execute("ROLLBACK")
                raise

    def list_audit_log(self, dataset: str, limit: int = 200) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM api_audit_log WHERE dataset = ? ORDER BY id DESC LIMIT ?",
                (dataset, limit),
            ).fetchall()
            return [dict(r) for r in rows]

    def get_cache_hits_saved(self, dataset: str) -> int:
        with self._lock:
            row = self._conn.execute(
                "SELECT COUNT(*) AS cnt FROM api_audit_log WHERE dataset = ? AND cache_hit = 1",
                (dataset,),
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def list_pbc_requests(self, dataset: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM pbc_requests WHERE dataset = ? ORDER BY created_at DESC",
                (dataset,),
            ).fetchall()
            return [dict(r) for r in rows]
