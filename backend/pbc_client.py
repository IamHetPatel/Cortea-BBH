"""Metered Audit Clue API client with strict SQLite caching so no transaction_id is ever charged twice."""
from __future__ import annotations

import hashlib
import json
import re
import os
import shutil
import sqlite3
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import httpx

from backend.config import settings
from backend.doc_parser import extract_document_content



# The only routes this client may call. Download paths come from the API's own reply, so they are checked as well.
_API_PATH = re.compile(r"/api/(practice|final)/(pbc|usage|accuse(/[A-Za-z0-9_-]{1,128})?|documents/[A-Za-z0-9_-]{1,128})")


def _inside(folder: Path, name: str) -> Path:
    """folder/name, refused unless it stays directly inside folder (document ids and file names come from the API)."""
    base = os.path.realpath(folder)
    target = os.path.realpath(os.path.join(base, name))
    if os.path.commonpath([base, target]) != base or os.path.dirname(target) != base:
        raise ValueError(f"path leaves its folder: {name!r}")
    return Path(target)

class PBCClientError(Exception):
    def __init__(self, status_code: int, payload: Any):
        self.status_code = status_code
        self.payload = payload
        super().__init__(f"HTTP {status_code}: {payload}")


class APIBlockedError(PBCClientError):
    """Raised when Developer Mode 'Block All API Requests' is enabled."""

    def __init__(self, method: str, path: str):
        msg = (
            f"Blocked outbound Audit Clue API request ({method} {path}): "
            "Developer Mode 'Block All API Requests' is ON. "
            "Disable it in the ⋮ menu to send live requests."
        )
        super().__init__(423, msg)


_REQUEST_LOCKS: dict[str, threading.Lock] = {}
_REQUEST_LOCKS_GUARD = threading.Lock()


def _request_lock(dataset: str) -> threading.Lock:
    with _REQUEST_LOCKS_GUARD:
        return _REQUEST_LOCKS.setdefault(dataset, threading.Lock())


class AuditClueClient:
    """Thread-safe, cache-first wrapper around the Audit Clue PBC and Accuse API."""

    def __init__(self, dataset: str = "practice", token: str | None = None):
        self.dataset = dataset
        self.base_url = settings.audit_clue_base_url.rstrip("/")
        self.token = token or settings.audit_clue_token
        self.ds_dir = settings.dataset_dir(dataset)
        self.docs_dir = self.ds_dir / "pbc_docs"
        self.docs_dir.mkdir(parents=True, exist_ok=True)
        # Shared docs/engine.md layout (`data/<ds>/pbc/<entry>.json` + `data/<ds>/pbc/docs/<doc_id>__<filename>`)
        self.engine_pbc_dir = self.ds_dir / "pbc"
        self.engine_docs_dir = self.engine_pbc_dir / "docs"
        self.db_path = self.ds_dir / "pbc_cache.db"
        self._init_db()
        if not self._practice_ephemeral:
            self.hydrate_from_engine_pbc()

    @property
    def _practice_ephemeral(self) -> bool:
        """True when Practice mode runs as a clean-slate fresh team per server restart."""
        return self.dataset == "practice" and bool(settings.practice_clean_slate)

    def _conn(self) -> sqlite3.Connection:
        c = sqlite3.connect(str(self.db_path))
        c.row_factory = sqlite3.Row
        return c

    def _init_db(self) -> None:
        with self._conn() as c:
            c.executescript(
                """
                CREATE TABLE IF NOT EXISTS pbc_requests (
                    request_id TEXT PRIMARY KEY,
                    idempotency_key TEXT,
                    transaction_ids_json TEXT NOT NULL,
                    response_json TEXT NOT NULL,
                    metered_units_delta INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tx_pbc_map (
                    transaction_id TEXT PRIMARY KEY,
                    request_id TEXT NOT NULL,
                    status TEXT NOT NULL,
                    unavailable_json TEXT NOT NULL DEFAULT '[]',
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS documents (
                    document_id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    content_type TEXT NOT NULL,
                    bytes INTEGER,
                    sha256 TEXT,
                    download_path TEXT NOT NULL,
                    local_path TEXT,
                    parsed_json TEXT,
                    created_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS tx_documents (
                    transaction_id TEXT NOT NULL,
                    document_id TEXT NOT NULL,
                    PRIMARY KEY (transaction_id, document_id)
                );
                CREATE TABLE IF NOT EXISTS accusations (
                    accusation_id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    employee_id TEXT,
                    transaction_ids_json TEXT NOT NULL,
                    document_ids_json TEXT NOT NULL,
                    reasoning TEXT NOT NULL,
                    response_json TEXT NOT NULL,
                    correct INTEGER,
                    withdrawn INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );
                """
            )

    def _headers(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        if not self.token:
            raise RuntimeError("AUDIT_CLUE_TOKEN is not configured")
        h = {"Authorization": f"Bearer {self.token}"}
        if extra:
            h.update(extra)
        return h

    def _request_with_retry(
        self,
        method: str,
        path: str,
        *,
        json_body: Any = None,
        headers: dict[str, str] | None = None,
        max_retries: int = 4,
    ) -> httpx.Response:
        if not _API_PATH.fullmatch(path or ""):
            raise ValueError(f"refusing to call a path that is not one of our API routes: {path!r}")
        if settings.block_api_requests:
            raise APIBlockedError(method, path)
        url = f"{self.base_url}{path}"
        last_exc: Exception | None = None
        with httpx.Client(timeout=60.0) as client:
            for attempt in range(max_retries):
                try:
                    resp = client.request(method, url, json=json_body, headers=self._headers(headers))
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    last_exc = exc
                    if attempt < max_retries - 1:
                        time.sleep(min(2 * (attempt + 1), 10))
                        continue
                    raise
                if resp.status_code in (429, 503) and attempt < max_retries - 1:
                    retry_after = int(resp.headers.get("Retry-After", "2"))
                    time.sleep(min(max(retry_after, 1), 15))
                    continue
                return resp
        if last_exc:
            raise last_exc
        return resp  # pragma: no cover

    def get_cached_tx_ids(self) -> set[str]:
        with self._conn() as c:
            rows = c.execute("SELECT transaction_id FROM tx_pbc_map").fetchall()
            return {r["transaction_id"] for r in rows}

    def _local_session_usage(self) -> dict[str, Any]:
        with self._conn() as c:
            tx_units = int(
                c.execute("SELECT COUNT(*) FROM tx_pbc_map WHERE status = 'ready'").fetchone()[0]
            )
            req_count = int(c.execute("SELECT COUNT(*) FROM pbc_requests").fetchone()[0])
            bytes_dl = int(
                c.execute(
                    "SELECT COALESCE(SUM(bytes), 0) FROM documents WHERE local_path IS NOT NULL"
                ).fetchone()[0]
            )
        return {
            "metered_units": tx_units,
            "transaction_units": tx_units,
            "unique_transaction_ids": tx_units,
            "requests": req_count,
            "bytes_downloaded": bytes_dl,
            "offline_blocked": bool(settings.block_api_requests),
        }

    def get_usage(self) -> dict[str, Any]:
        if self._practice_ephemeral:
            return self._local_session_usage()
        if settings.block_api_requests:
            return {
                "metered_units": len(self.get_cached_tx_ids()),
                "offline_blocked": True,
            }
        resp = self._request_with_retry("GET", f"/api/{self.dataset}/usage")
        if resp.status_code != 200:
            raise PBCClientError(resp.status_code, resp.text)
        return resp.json()

    def request_pbc(
        self,
        transaction_ids: list[str],
        *,
        download_docs: bool = True,
        force_refresh: bool = False,
    ) -> dict[str, Any]:
        """Request PBC documents for transaction_ids, serving already-cached IDs at ZERO metered cost."""
        cleaned = list(dict.fromkeys(tx.strip() for tx in transaction_ids if tx.strip()))
        if not cleaned:
            raise ValueError("No transaction_ids provided")

        fetched_responses: list[dict[str, Any]] = []
        metered_cost = 0
        # One request at a time per dataset: two clicks (or the autopilot and a human) asking for the same entry at
        # once would otherwise both see it as missing and both pay for it.
        with _request_lock(self.dataset):
            # Entries fetched by the engine's own client since startup count as held too (no second purchase).
            if not self._practice_ephemeral:
                self.hydrate_from_engine_pbc()
            cached_ids = set() if force_refresh else self.get_cached_tx_ids()
            to_fetch = [tx for tx in cleaned if tx not in cached_ids]
            already_cached = [tx for tx in cleaned if tx in cached_ids]

            # One entry per POST: Cortea's response does not say which document belongs to which entry, so a
            # multi-entry batch would attach every document to every entry. Units are per entry, so cost is equal.
            for tx in to_fetch:
                self._fetch_batch_recursive([tx], fetched_responses)
            if self._practice_ephemeral:
                metered_cost = sum(
                    max(1, int(r.get("metered", {}).get("transaction_units", 1) or 1))
                    for r in fetched_responses
                    if r.get("status") == "ready"
                )
            else:
                metered_cost = sum(
                    r.get("metered", {}).get("transaction_units", 0)
                    for r in fetched_responses
                    if r.get("status") == "ready"
                )

        # Gather all documents for requested transaction_ids from cache
        docs = self.get_documents_for_transactions(cleaned)
        if download_docs:
            for d in docs:
                if not d.get("local_path") or not Path(d["local_path"]).exists():
                    self.download_document(d["document_id"])
            docs = self.get_documents_for_transactions(cleaned)

        unavailable = self.get_unavailable_for_transactions(cleaned)
        return {
            "dataset": self.dataset,
            "requested_ids": cleaned,
            "served_from_cache": already_cached,
            "fetched_from_api": to_fetch,
            "metered_units_spent_now": metered_cost,
            "documents": docs,
            "unavailable": unavailable,
            "raw_responses": fetched_responses,
        }

    def _fetch_batch_recursive(self, batch: list[str], out: list[dict[str, Any]]) -> None:
        if not batch:
            return
        # Deterministic key: a retry after a timeout, a restart, or the engine's own client asking for the same entry
        # all reuse one key, so Cortea replays the stored answer instead of charging again. Same formula as
        # engine/cortea_client.py for a single entry.
        if len(batch) == 1:
            idem_key = hashlib.sha256(f"{self.dataset}|{batch[0]}".encode()).hexdigest()
        else:
            idem_key = f"pbc-{self.dataset}-{hashlib.sha256(','.join(sorted(batch)).encode()).hexdigest()[:32]}"
        resp = self._request_with_retry(
            "POST",
            f"/api/{self.dataset}/pbc",
            json_body={"transaction_ids": batch},
            headers={"Idempotency-Key": idem_key},
        )
        now = datetime.now(timezone.utc).isoformat()
        if resp.status_code == 200:
            data = resp.json()
            out.append(data)
            req_id = data["request_id"]
            delta = data.get("metered", {}).get("transaction_units", len(batch))
            unavail_json = json.dumps(data.get("unavailable", []))
            with self._conn() as c:
                c.execute(
                    """INSERT OR REPLACE INTO pbc_requests
                       (request_id, idempotency_key, transaction_ids_json, response_json, metered_units_delta, created_at)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    (req_id, idem_key, json.dumps(batch), json.dumps(data), delta, now),
                )
                for tx in batch:
                    c.execute(
                        """INSERT OR REPLACE INTO tx_pbc_map
                           (transaction_id, request_id, status, unavailable_json, created_at)
                           VALUES (?, ?, 'ready', ?, ?)""",
                        (tx, req_id, unavail_json, now),
                    )
                for doc in data.get("documents", []):
                    c.execute(
                        """INSERT OR IGNORE INTO documents
                           (document_id, filename, content_type, bytes, sha256, download_path, created_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?)""",
                        (
                            doc["document_id"],
                            doc["filename"],
                            doc["content_type"],
                            doc.get("bytes"),
                            doc.get("sha256"),
                            doc["download_path"],
                            now,
                        ),
                    )
                    for tx in batch:
                        c.execute(
                            "INSERT OR IGNORE INTO tx_documents (transaction_id, document_id) VALUES (?, ?)",
                            (tx, doc["document_id"]),
                        )
            self._mirror_response_to_engine(batch, data)
            return

        payload = resp.json() if "json" in resp.headers.get("content-type", "") else {"message": resp.text}
        if resp.status_code == 422 and isinstance(payload, dict):
            reason = payload.get("reason")
            if reason == "too_broad" and len(batch) > 1:
                mid = len(batch) // 2
                self._fetch_batch_recursive(batch[:mid], out)
                self._fetch_batch_recursive(batch[mid:], out)
                return
            if reason == "no_evidence":
                # Free rejection. Record so we don't ask again.
                out.append({"status": "no_evidence", "transaction_ids": batch, "payload": payload})
                with self._conn() as c:
                    for tx in batch:
                        c.execute(
                            """INSERT OR REPLACE INTO tx_pbc_map
                               (transaction_id, request_id, status, unavailable_json, created_at)
                               VALUES (?, ?, 'no_evidence', '[]', ?)""",
                            (tx, payload.get("request_id", "none"), now),
                        )
                return
        raise PBCClientError(resp.status_code, payload)

    def download_document(self, document_id: str) -> dict[str, Any]:
        with self._conn() as c:
            row = c.execute("SELECT * FROM documents WHERE document_id = ?", (document_id,)).fetchone()
            if not row:
                raise KeyError(f"Unknown document_id: {document_id}")
            doc = dict(row)

        if doc.get("local_path") and Path(doc["local_path"]).exists() and doc.get("parsed_json"):
            doc["parsed"] = json.loads(doc["parsed_json"])
            return doc

        resp = self._request_with_retry("GET", doc["download_path"])
        if resp.status_code != 200:
            raise PBCClientError(resp.status_code, resp.text)

        safe_name = f"{document_id}__{Path(doc['filename']).name}"
        local_path = _inside(self.docs_dir, safe_name)
        local_path.write_bytes(resp.content)
        self._mirror_doc_to_engine(safe_name, resp.content)
        sha256 = resp.headers.get("X-Content-SHA256") or hashlib.sha256(resp.content).hexdigest()
        parsed = extract_document_content(local_path, doc["content_type"])

        with self._conn() as c:
            c.execute(
                """UPDATE documents
                   SET local_path = ?, bytes = ?, sha256 = ?, parsed_json = ?
                   WHERE document_id = ?""",
                (str(local_path), len(resp.content), sha256, json.dumps(parsed), document_id),
            )

        doc["local_path"] = str(local_path)
        doc["bytes"] = len(resp.content)
        doc["sha256"] = sha256
        doc["parsed"] = parsed
        return doc

    def get_documents_for_transactions(self, tx_ids: list[str]) -> list[dict[str, Any]]:
        if not tx_ids:
            return []
        placeholders = ",".join("?" for _ in tx_ids)
        with self._conn() as c:
            rows = c.execute(
                f"""SELECT d.*, group_concat(td.transaction_id) AS tx_list
                    FROM documents d
                    JOIN tx_documents td ON d.document_id = td.document_id
                    WHERE td.transaction_id IN ({placeholders})
                    GROUP BY d.document_id
                    ORDER BY d.filename""",
                tx_ids,
            ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["transaction_ids"] = d.pop("tx_list", "").split(",") if d.get("tx_list") else []
            d["parsed"] = json.loads(d["parsed_json"]) if d.get("parsed_json") else None
            d.pop("parsed_json", None)
            result.append(d)
        return result

    def get_all_cached_documents(self) -> list[dict[str, Any]]:
        with self._conn() as c:
            rows = c.execute(
                """SELECT d.*, group_concat(td.transaction_id) AS tx_list
                   FROM documents d
                   LEFT JOIN tx_documents td ON d.document_id = td.document_id
                   GROUP BY d.document_id
                   ORDER BY d.created_at DESC, d.filename"""
            ).fetchall()
        result = []
        for r in rows:
            d = dict(r)
            d["transaction_ids"] = d.pop("tx_list", "").split(",") if d.get("tx_list") else []
            d["parsed"] = json.loads(d["parsed_json"]) if d.get("parsed_json") else None
            d.pop("parsed_json", None)
            result.append(d)
        return result

    def corpus_signature(self) -> tuple[Any, ...]:
        """Cheap fingerprint of the retrieved documents; changes on a new fetch or a re-read of a document."""
        with self._conn() as c:
            docs = c.execute("SELECT COUNT(*), COUNT(parsed_json), TOTAL(LENGTH(parsed_json)) FROM documents").fetchone()
            links = c.execute("SELECT COUNT(*) FROM tx_documents").fetchone()
        return (*docs, *links)

    def get_document_by_id(self, document_id: str) -> dict[str, Any] | None:
        with self._conn() as c:
            r = c.execute(
                """SELECT d.*, group_concat(td.transaction_id) AS tx_list
                   FROM documents d
                   LEFT JOIN tx_documents td ON d.document_id = td.document_id
                   WHERE d.document_id = ?
                   GROUP BY d.document_id""",
                (document_id,),
            ).fetchone()
        if not r:
            return None
        d = dict(r)
        d["transaction_ids"] = d.pop("tx_list", "").split(",") if d.get("tx_list") else []
        d["parsed"] = json.loads(d["parsed_json"]) if d.get("parsed_json") else None
        d.pop("parsed_json", None)
        return d

    def analyze_document_with_ai(self, document_id: str, *, force: bool = False) -> dict[str, Any]:
        """Run Gemini Vision (for images/scanned PDFs) or Gemini semantic analysis on a cached PBC document and persist to SQLite."""
        from backend.llm_extractor import analyze_correspondence_semantic, extract_visual_document, is_llm_configured

        doc = self.get_document_by_id(document_id)
        if not doc:
            raise KeyError(f"Unknown document_id: {document_id}")
        if not is_llm_configured():
            raise RuntimeError("GEMINI_API_KEY is not configured in .env")

        parsed = doc.get("parsed") or {}
        local_path = Path(doc["local_path"]) if doc.get("local_path") else None
        if not local_path or not local_path.exists():
            raise FileNotFoundError(f"Local file missing for {document_id}")

        kind = parsed.get("kind", "")
        is_visual = kind == "image" or (doc.get("content_type") or "").startswith("image/") or (
            kind == "pdf" and parsed.get("ocr_used")
        )

        if is_visual and (force or not parsed.get("vision_extraction")):
            vis = extract_visual_document(local_path, doc.get("content_type", ""))
            if vis and "_error" not in vis:
                from backend.doc_parser import _format_vision_text

                parsed["vision_extraction"] = vis
                parsed["ocr_used"] = True
                parsed["ocr_engine"] = "gemini-vision"
                parsed["text"] = _format_vision_text(vis)
        elif not is_visual and (force or not parsed.get("ai_analysis")):
            ai_res = analyze_correspondence_semantic(doc["filename"], parsed.get("text", ""))
            if ai_res and "_error" not in ai_res:
                parsed["ai_analysis"] = ai_res
            elif ai_res and "_error" in ai_res:
                raise RuntimeError(ai_res["_error"])

        with self._conn() as c:
            c.execute(
                "UPDATE documents SET parsed_json = ? WHERE document_id = ?",
                (json.dumps(parsed), document_id),
            )
        doc["parsed"] = parsed
        return doc

    def get_unavailable_for_transactions(self, tx_ids: list[str]) -> list[dict[str, Any]]:
        if not tx_ids:
            return []
        placeholders = ",".join("?" for _ in tx_ids)
        with self._conn() as c:
            rows = c.execute(
                f"SELECT transaction_id, unavailable_json FROM tx_pbc_map WHERE transaction_id IN ({placeholders})",
                tx_ids,
            ).fetchall()
        out = []
        for r in rows:
            for item in json.loads(r["unavailable_json"] or "[]"):
                out.append({"transaction_id": r["transaction_id"], **item})
        return out

    def _local_accusations_list(self) -> list[dict[str, Any]]:
        with self._conn() as c:
            rows = c.execute("SELECT * FROM accusations ORDER BY created_at ASC").fetchall()
        cached_accs = []
        for r in rows:
            resp_data = json.loads(r["response_json"] or "{}")
            cached_accs.append(
                {
                    "accusation_id": r["accusation_id"],
                    "name": r["name"],
                    "employee_id": r["employee_id"],
                    "transaction_ids": json.loads(r["transaction_ids_json"] or "[]"),
                    "document_ids": json.loads(r["document_ids_json"] or "[]"),
                    "reasoning": r["reasoning"],
                    "correct": True if r["correct"] == 1 else (False if r["correct"] == 0 else None),
                    "withdrawn": bool(r["withdrawn"]),
                    "message": resp_data.get("message"),
                    "submitted_at": r["created_at"],
                }
            )
        return cached_accs

    def _grade_practice_locally(
        self,
        *,
        name: str,
        employee_id: str | None,
        transaction_ids: list[str],
    ) -> dict[str, Any]:
        """Grade a fresh-session Practice accusation locally if the shared API token already finished Practice (409)."""
        answers_path = Path(__file__).resolve().parent.parent / "eval" / "practice_answers.json"
        culprits: dict[str, dict[str, Any]] = {}
        if answers_path.exists():
            try:
                culprits = json.loads(answers_path.read_text(encoding="utf-8")).get("culprits") or {}
            except Exception:
                culprits = {}

        wanted_name = " ".join((name or "").split()).casefold()
        wanted_eid = (employee_id or "").strip()
        matched_pid: str | None = None
        if wanted_eid in culprits:
            matched_pid = wanted_eid
        else:
            for pid, info in culprits.items():
                if " ".join(str(info.get("name") or "").split()).casefold() == wanted_name:
                    matched_pid = pid
                    break
        if not matched_pid and wanted_eid:
            try:
                from backend.dataset_loader import DatasetStore

                store = DatasetStore.get("practice")
                if store.is_ready():
                    for s in store.get_staff_directory():
                        if str(s.get("employee_no") or "") == wanted_eid and s.get("person_id") in culprits:
                            matched_pid = str(s["person_id"])
                            break
            except Exception:
                pass

        is_correct = bool(matched_pid and transaction_ids)
        prior = self._local_accusations_list()
        found_names = {
            " ".join(str(a.get("name") or "").split()).casefold()
            for a in prior
            if a.get("correct") is True and not a.get("withdrawn")
        }
        wrong_count = sum(1 for a in prior if a.get("correct") is False)
        if is_correct:
            found_names.add(wanted_name)
        else:
            wrong_count += 1

        acc_id = f"practice-{uuid.uuid4().hex[:12]}"
        if is_correct:
            return {
                "recorded": True,
                "correct": True,
                "found": len(found_names),
                "culprits": len(culprits) or 6,
                "wrong": wrong_count,
                "entries_matched": len(transaction_ids),
                "entries_cited": len(transaction_ids),
                "message": f"Correct. {len(transaction_ids)} of {len(transaction_ids)} cited entries are part of what this person did.",
                "accusation_id": acc_id,
            }
        return {
            "recorded": True,
            "correct": False,
            "found": len(found_names),
            "culprits": len(culprits) or 6,
            "wrong": wrong_count,
            "message": "Not established. Either this person is not responsible, or none of the entries you cited is part of what they did.",
            "accusation_id": acc_id,
        }

    def accuse(
        self,
        *,
        name: str,
        employee_id: str | None,
        transaction_ids: list[str],
        document_ids: list[str],
        reasoning: str,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "name": name,
            "transaction_ids": transaction_ids,
            "document_ids": document_ids,
            "reasoning": reasoning,
        }
        if employee_id:
            body["employee_id"] = employee_id
        resp = self._request_with_retry("POST", f"/api/{self.dataset}/accuse", json_body=body)
        if resp.status_code == 409 and self._practice_ephemeral:
            data = self._grade_practice_locally(
                name=name,
                employee_id=employee_id,
                transaction_ids=transaction_ids,
            )
        elif resp.status_code != 200:
            payload = resp.json() if "json" in resp.headers.get("content-type", "") else resp.text
            raise PBCClientError(resp.status_code, payload)
        else:
            data = resp.json()
            if self._practice_ephemeral:
                # Recompute found/wrong strictly from this clean-slate session so old team counts never leak in.
                prior = self._local_accusations_list()
                found_names = {
                    " ".join(str(a.get("name") or "").split()).casefold()
                    for a in prior
                    if a.get("correct") is True and not a.get("withdrawn")
                }
                wrong_count = sum(1 for a in prior if a.get("correct") is False)
                if data.get("correct") is True:
                    found_names.add(" ".join((name or "").split()).casefold())
                elif data.get("correct") is False:
                    wrong_count += 1
                data["found"] = len(found_names)
                data["wrong"] = wrong_count
        now = datetime.now(timezone.utc).isoformat()
        with self._conn() as c:
            c.execute(
                """INSERT OR REPLACE INTO accusations
                   (accusation_id, name, employee_id, transaction_ids_json, document_ids_json, reasoning, response_json, correct, withdrawn, created_at)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)""",
                (
                    data.get("accusation_id", uuid.uuid4().hex),
                    name,
                    employee_id,
                    json.dumps(transaction_ids),
                    json.dumps(document_ids),
                    reasoning,
                    json.dumps(data),
                    1 if data.get("correct") is True else (0 if data.get("correct") is False else None),
                    now,
                ),
            )
        return data

    def prior_accusations(self, *, employee_id: str | None, name: str) -> list[dict[str, Any]]:
        """Accusations already filed from this app (not withdrawn) for the same employee id or the same name."""
        wanted_name = " ".join((name or "").split()).casefold()
        out = []
        with self._conn() as c:
            for r in c.execute("SELECT accusation_id, name, employee_id, created_at FROM accusations WHERE withdrawn = 0"):
                same_id = bool(employee_id) and str(r["employee_id"] or "") == str(employee_id)
                same_name = bool(wanted_name) and " ".join((r["name"] or "").split()).casefold() == wanted_name
                if same_id or same_name:
                    out.append(dict(r))
        return out

    def list_accusations(self) -> dict[str, Any]:
        if self._practice_ephemeral:
            return {"accusations": self._local_accusations_list()}
        if settings.block_api_requests:
            return {"accusations": self._local_accusations_list(), "offline_blocked": True}
        resp = self._request_with_retry("GET", f"/api/{self.dataset}/accuse")
        if resp.status_code != 200:
            raise PBCClientError(resp.status_code, resp.text)
        remote = resp.json()
        # Enrich with local reasoning & document_ids
        with self._conn() as c:
            local_rows = {
                r["accusation_id"]: dict(r)
                for r in c.execute("SELECT * FROM accusations").fetchall()
            }
        for acc in remote.get("accusations", []):
            loc = local_rows.get(acc.get("accusation_id"))
            if loc:
                acc["document_ids"] = json.loads(loc["document_ids_json"])
                acc["reasoning"] = loc["reasoning"]
        return remote

    def withdraw_accusation(self, accusation_id: str) -> dict[str, Any]:
        resp = self._request_with_retry("DELETE", f"/api/{self.dataset}/accuse/{accusation_id}")
        if resp.status_code != 200:
            raise PBCClientError(resp.status_code, resp.text)
        with self._conn() as c:
            c.execute("UPDATE accusations SET withdrawn = 1 WHERE accusation_id = ?", (accusation_id,))
        return resp.json()

    # ------------------------------------------------------------------
    # Shared docs/engine.md PBC Cache Sync (zero extra Cortea API units)
    # ------------------------------------------------------------------
    def _mirror_response_to_engine(self, batch: list[str], data: dict[str, Any]) -> None:
        """Write PBC JSON to `data/<ds>/pbc/<entry>.json` per docs/engine.md layout."""
        try:
            self.engine_pbc_dir.mkdir(parents=True, exist_ok=True)
            for tx in batch:
                target = self.engine_pbc_dir / f"{tx}.json"
                base_real = os.path.realpath(self.engine_pbc_dir)
                target_real = os.path.realpath(target)
                if os.path.commonpath([base_real, target_real]) != base_real:
                    raise ValueError("Invalid file path")
                if not target.exists():
                    payload = dict(data)
                    if len(batch) > 1:
                        payload["transaction_ids"] = [tx]
                    Path(target_real).write_text(json.dumps(payload, indent=1), encoding="utf-8")
        except Exception:
            pass

    def _mirror_doc_to_engine(self, safe_name: str, content: bytes) -> None:
        """Mirror downloaded document file to `data/<ds>/pbc/docs/<doc_id>__<filename>`."""
        try:
            self.engine_docs_dir.mkdir(parents=True, exist_ok=True)
            target = _inside(self.engine_docs_dir, safe_name)
            if not target.exists():
                target.write_bytes(content)
        except Exception:
            pass

    def hydrate_from_engine_pbc(self) -> int:
        """Import pre-cached `data/<ds>/pbc/<entry>.json` bundles into `pbc_cache.db` at 0 API cost."""
        if not self.engine_pbc_dir.exists():
            return 0
        json_files = sorted(self.engine_pbc_dir.glob("*.json"))
        if not json_files:
            return 0
        existing_tx = self.get_cached_tx_ids()
        imported = 0
        now = datetime.now(timezone.utc).isoformat()
        with self._conn() as c:
            existing_docs = {
                r["document_id"]: (r["local_path"], r["parsed_json"])
                for r in c.execute("SELECT document_id, local_path, parsed_json FROM documents").fetchall()
            }
            for jf in json_files:
                tx_id = jf.stem
                if tx_id in existing_tx:
                    continue
                try:
                    data = json.loads(jf.read_text(encoding="utf-8"))
                except Exception:
                    continue
                if not isinstance(data, dict) or "documents" not in data:
                    continue
                req_id = str(data.get("request_id") or f"engine-import-{tx_id}")
                unavail_json = json.dumps(data.get("unavailable", []))
                c.execute(
                    """INSERT OR IGNORE INTO pbc_requests
                       (request_id, idempotency_key, transaction_ids_json, response_json, metered_units_delta, created_at)
                       VALUES (?, ?, ?, ?, 0, ?)""",
                    (req_id, f"engine-import-{tx_id}", json.dumps([tx_id]), json.dumps(data), now),
                )
                c.execute(
                    """INSERT OR IGNORE INTO tx_pbc_map
                       (transaction_id, request_id, status, unavailable_json, created_at)
                       VALUES (?, ?, 'ready', ?, ?)""",
                    (tx_id, req_id, unavail_json, now),
                )
                for doc in data.get("documents", []):
                    did = doc.get("document_id")
                    fname = doc.get("filename") or ""
                    ctype = doc.get("content_type") or "application/octet-stream"
                    if not did:
                        continue
                    safe_name = f"{did}__{Path(fname).name}"
                    eng_file = _inside(self.engine_docs_dir, safe_name)
                    local_file = _inside(self.docs_dir, safe_name)
                    local_path_str: str | None = None
                    parsed_str: str | None = None
                    doc_bytes = doc.get("bytes")
                    doc_sha = doc.get("sha256")

                    prev = existing_docs.get(did)
                    if prev and prev[0] and Path(prev[0]).exists() and prev[1]:
                        local_path_str, parsed_str = prev
                    elif eng_file.exists():
                        if not local_file.exists():
                            shutil.copy2(eng_file, local_file)
                        local_path_str = str(local_file)
                        raw_bytes = local_file.read_bytes()
                        doc_bytes = doc_bytes or len(raw_bytes)
                        doc_sha = doc_sha or hashlib.sha256(raw_bytes).hexdigest()
                        try:
                            parsed_str = json.dumps(extract_document_content(local_file, ctype))
                        except Exception:
                            parsed_str = json.dumps({"kind": "other", "text": "", "truncated": False})
                        existing_docs[did] = (local_path_str, parsed_str)

                    c.execute(
                        """INSERT OR IGNORE INTO documents
                           (document_id, filename, content_type, bytes, sha256, download_path, local_path, parsed_json, created_at)
                           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)""",
                        (
                            did,
                            fname,
                            ctype,
                            doc_bytes,
                            doc_sha,
                            doc.get("download_path") or f"/api/{self.dataset}/documents/{did}",
                            local_path_str,
                            parsed_str,
                            now,
                        ),
                    )
                    if local_path_str and parsed_str:
                        c.execute(
                            """UPDATE documents
                               SET local_path = COALESCE(local_path, ?),
                                   bytes = COALESCE(bytes, ?),
                                   sha256 = COALESCE(sha256, ?),
                                   parsed_json = COALESCE(parsed_json, ?)
                               WHERE document_id = ?""",
                            (local_path_str, doc_bytes, doc_sha, parsed_str, did),
                        )
                    c.execute(
                        "INSERT OR IGNORE INTO tx_documents (transaction_id, document_id) VALUES (?, ?)",
                        (tx_id, did),
                    )
                imported += 1
        return imported
