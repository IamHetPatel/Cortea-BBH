"""Zero-waste Audit Clue API client (strict b=1 PBC, crash-safe Idempotency-Key, Range resume, SHA-256 checks)."""

from __future__ import annotations

import asyncio
import hashlib
import json
import mimetypes
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

import httpx

from tickmark.analytics.graph import ingest_pbc_doc_into_graph
from tickmark.api.rate_limiter import GlobalRateLimiter, get_global_rate_limiter
from tickmark.config import DatasetName, Settings, get_settings
from tickmark.parsers.csv_parser import parse_csv_file
from tickmark.parsers.html_parser import parse_html_file
from tickmark.parsers.pdf_vision_parser import parse_image_file, parse_pdf_file
from tickmark.storage.duckdb_store import DuckDBStore
from tickmark.storage.sqlite_store import SQLiteStore

ENTRY_TX_RE = re.compile(r"^GJ-\d{4}-\d{7}$")

EventCallback = Callable[[dict[str, Any]], Awaitable[None] | None]

EXT_MAP = {
    "text/html": ".html",
    "text/csv": ".csv",
    "application/pdf": ".pdf",
    "image/jpeg": ".jpg",
    "image/png": ".png",
}


class ApiContractError(RuntimeError):
    def __init__(self, message: str, *, status_code: int | None = None, code: str | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code


@dataclass
class PbcProbeResult:
    dataset: str
    transaction_id: str
    state: str
    cache_hit: bool
    metered_delta: int
    idempotency_key: str
    documents: list[dict[str, Any]] = field(default_factory=list)
    unavailable: list[dict[str, Any]] = field(default_factory=list)
    usage: dict[str, Any] | None = None
    collisions: list[dict[str, Any]] = field(default_factory=list)
    error_code: str | None = None


async def _emit(cb: EventCallback | None, event: dict[str, Any]) -> None:
    if cb is None:
        return
    res = cb(event)
    if asyncio.iscoroutine(res):
        await res


def _parse_retry_after(resp: httpx.Response, attempt: int) -> float:
    raw = resp.headers.get("Retry-After")
    if raw is not None:
        try:
            return max(float(int(raw.strip())), 0.5)
        except ValueError:
            pass
    return min(2.0 ** attempt, 20.0)


class AuditClueClient:
    """Async HTTP/2 client adhering strictly to /api_data/openapi.json."""

    def __init__(
        self,
        *,
        settings: Settings | None = None,
        rate_limiter: GlobalRateLimiter | None = None,
        http_client: httpx.AsyncClient | None = None,
    ) -> None:
        self.settings = settings or get_settings()
        self.rate_limiter = rate_limiter or get_global_rate_limiter()
        self._owns_client = http_client is None
        self._client = http_client or httpx.AsyncClient(
            base_url=self.settings.audit_clue_base_url.rstrip("/"),
            http2=True,
            timeout=httpx.Timeout(connect=15.0, read=90.0, write=30.0, pool=30.0),
        )

    async def aclose(self) -> None:
        if self._owns_client:
            await self._client.aclose()

    async def __aenter__(self) -> "AuditClueClient":
        return self

    async def __aexit__(self, *args: Any) -> None:
        await self.aclose()

    def _auth_headers(self, *, extra: dict[str, str] | None = None, require_auth: bool = True) -> dict[str, str]:
        hdrs: dict[str, str] = {}
        tok = self.settings.audit_clue_token
        if tok:
            hdrs["Authorization"] = f"Bearer {tok}"
        elif require_auth:
            raise ApiContractError("AUDIT_CLUE_TOKEN is not configured in .env")
        if extra:
            hdrs.update(extra)
        return hdrs

    async def _request_with_retry(
        self,
        method: str,
        path: str,
        *,
        headers: dict[str, str] | None = None,
        json_body: dict[str, Any] | None = None,
        max_attempts: int = 5,
    ) -> tuple[httpx.Response, int]:
        t0 = time.perf_counter()
        last_resp: httpx.Response | None = None
        for attempt in range(max_attempts):
            await self.rate_limiter.acquire()
            try:
                resp = await self._client.request(method, path, headers=headers, json=json_body)
            finally:
                self.rate_limiter.release()

            last_resp = resp
            if resp.status_code in (429, 503):
                if attempt + 1 < max_attempts:
                    await asyncio.sleep(_parse_retry_after(resp, attempt))
                    continue
            elif resp.status_code == 409:
                # Retry ONLY if response marks retryable=true (active lease); never retry payload conflicts
                try:
                    err = resp.json()
                except Exception:
                    err = {}
                if err.get("retryable") and attempt + 1 < max_attempts:
                    await asyncio.sleep(_parse_retry_after(resp, attempt))
                    continue
            return resp, int((time.perf_counter() - t0) * 1000)

        assert last_resp is not None
        return last_resp, int((time.perf_counter() - t0) * 1000)

    # ------------------------------------------------------------------
    # Team Registration (Explicit only)
    # ------------------------------------------------------------------
    async def register_team(self, team_name: str) -> dict[str, Any]:
        resp, _ = await self._request_with_retry(
            "POST",
            "/api/teams/register",
            json_body={"team_name": team_name},
        )
        if resp.status_code != 200:
            raise ApiContractError(
                f"Team registration failed ({resp.status_code}): {resp.text}",
                status_code=resp.status_code,
            )
        return resp.json()

    # ------------------------------------------------------------------
    # Free Downloads (GET Range probe + resumable download; NEVER HEAD)
    # ------------------------------------------------------------------
    async def download_dataset_file(
        self,
        dataset: DatasetName,
        file_id: str,
        dest_path: Path,
    ) -> dict[str, Any]:
        """Download ledger or records using GET Range: bytes=0-0 probe and resumable append."""
        if file_id not in ("ledger", "records"):
            raise ValueError(f"Unsupported file_id: {file_id}")
        path = f"/api/{dataset}/downloads/{file_id}"
        dest_path.parent.mkdir(parents=True, exist_ok=True)
        hdrs = self._auth_headers(extra={"Range": "bytes=0-0"}, require_auth=False)
        probe_resp, _ = await self._request_with_retry("GET", path, headers=hdrs)
        if probe_resp.status_code not in (200, 206):
            raise ApiContractError(
                f"Download probe failed ({probe_resp.status_code}): {probe_resp.text}",
                status_code=probe_resp.status_code,
            )
        remote_sha = probe_resp.headers.get("X-Content-SHA256")
        content_range = probe_resp.headers.get("Content-Range", "")
        total_size: int | None = None
        if "/" in content_range:
            try:
                total_size = int(content_range.split("/")[-1])
            except ValueError:
                total_size = None

        # Check if existing local file already matches remote SHA-256
        if dest_path.exists() and remote_sha:
            local_sha = self._file_sha256(dest_path)
            if local_sha.lower() == remote_sha.lower():
                return {"path": str(dest_path), "bytes": dest_path.stat().st_size, "sha256": local_sha, "skipped": True}

        part_path = dest_path.with_suffix(dest_path.suffix + ".part")
        existing_bytes = part_path.stat().st_size if part_path.exists() else 0
        if total_size is not None and existing_bytes > total_size:
            part_path.unlink(missing_ok=True)
            existing_bytes = 0

        dl_hdrs = self._auth_headers(require_auth=False)
        mode = "wb"
        if existing_bytes > 0:
            dl_hdrs["Range"] = f"bytes={existing_bytes}-"
            mode = "ab"

        await self.rate_limiter.acquire()
        try:
            async with self._client.stream("GET", path, headers=dl_hdrs) as stream:
                if stream.status_code == 200 and mode == "ab":
                    # Server returned full file instead of 206 -> overwrite cleanly
                    mode = "wb"
                elif stream.status_code not in (200, 206):
                    body = await stream.aread()
                    raise ApiContractError(
                        f"Download failed ({stream.status_code}): {body.decode('utf-8', 'ignore')}",
                        status_code=stream.status_code,
                    )
                remote_sha = stream.headers.get("X-Content-SHA256") or remote_sha
                with part_path.open(mode) as fh:
                    async for chunk in stream.aiter_bytes(chunk_size=1 << 18):
                        fh.write(chunk)
        finally:
            self.rate_limiter.release()

        actual_sha = self._file_sha256(part_path)
        if remote_sha and actual_sha.lower() != remote_sha.lower():
            part_path.unlink(missing_ok=True)
            raise ApiContractError(f"SHA-256 mismatch on {file_id}: expected {remote_sha}, got {actual_sha}")
        part_path.replace(dest_path)
        return {"path": str(dest_path), "bytes": dest_path.stat().st_size, "sha256": actual_sha, "skipped": False}

    # ------------------------------------------------------------------
    # Strictly b = 1 Sequential PBC Request + Download + Parse + Graph
    # ------------------------------------------------------------------
    async def request_pbc_single(
        self,
        *,
        dataset: DatasetName,
        tx_id: str,
        sqlite: SQLiteStore,
        db: DuckDBStore | None = None,
        lead_id: str | None = None,
        rationale: str = "",
        force_budget: bool = False,
        on_event: EventCallback | None = None,
    ) -> PbcProbeResult:
        """Strictly b=1 crash-safe PBC probe with zero double-metering guarantee."""
        tx_clean = tx_id.strip()
        if not ENTRY_TX_RE.match(tx_clean):
            raise ApiContractError(
                f"Invalid transaction_id '{tx_clean}': must be ledger Entry number (GJ-YYYY-NNNNNNN), never Line ID (JEL-...)",
                code="INVALID_TX_FORMAT",
            )

        meta = sqlite.get_dataset_meta(dataset)
        ds_ver = meta["dataset_version"]

        await _emit(on_event, {"stage": "preflight", "tx_id": tx_clean, "dataset": dataset})

        lease_status, lease_row = sqlite.acquire_pbc_lease(
            dataset=dataset,
            dataset_version=ds_ver,
            tx_id=tx_clean,
            lead_id=lead_id,
            rationale=rationale,
            max_dataset_units=self.settings.max_units_for_dataset(dataset),
            max_lead_units=self.settings.max_units_per_lead,
            force_budget=force_budget,
        )
        idem_key = lease_row["idempotency_key"]

        if lease_status == "cached":
            docs = sqlite.list_documents_for_tx(dataset, tx_clean)
            # Ensure any previously pending downloads complete cleanly
            docs = await self._ensure_docs_downloaded_and_parsed(
                dataset=dataset, tx_id=tx_clean, docs=docs, sqlite=sqlite, db=db, on_event=on_event
            )
            unavail = json.loads(lease_row.get("unavailable_json") or "[]")
            usage = json.loads(meta["last_usage_json"]) if meta.get("last_usage_json") else None
            await _emit(on_event, {"stage": "complete", "cache_hit": True, "metered_delta": 0, "doc_count": len(docs)})
            return PbcProbeResult(
                dataset=dataset,
                transaction_id=tx_clean,
                state=lease_row["state"],
                cache_hit=True,
                metered_delta=0,
                idempotency_key=idem_key,
                documents=docs,
                unavailable=unavail,
                usage=usage,
            )

        await _emit(
            on_event,
            {
                "stage": "http_post",
                "tx_id": tx_clean,
                "idempotency_key": idem_key,
                "replay": lease_status == "inflight_replay",
            },
        )
        hdrs = self._auth_headers(extra={"Idempotency-Key": idem_key})
        resp, latency_ms = await self._request_with_retry(
            "POST",
            f"/api/{dataset}/pbc",
            headers=hdrs,
            json_body={"transaction_ids": [tx_clean]},
        )

        if resp.status_code == 200:
            body = resp.json()
            metered_delta = int((body.get("metered") or {}).get("transaction_units", 1))
            sqlite.record_pbc_result(
                dataset=dataset,
                idempotency_key=idem_key,
                tx_id=tx_clean,
                state="ready",
                http_status=200,
                latency_ms=latency_ms,
                request_id=body.get("request_id"),
                server_dataset_version=body.get("dataset_version"),
                metered_units=metered_delta,
                response_payload=body,
                documents=body.get("documents", []),
                unavailable=body.get("unavailable", []),
                usage=body.get("usage"),
            )
            docs = sqlite.list_documents_for_tx(dataset, tx_clean)
            collisions: list[dict[str, Any]] = []
            docs, collisions = await self._download_parse_and_graph(
                dataset=dataset, tx_id=tx_clean, docs=docs, sqlite=sqlite, db=db, on_event=on_event
            )
            await _emit(
                on_event,
                {
                    "stage": "complete",
                    "cache_hit": False,
                    "metered_delta": metered_delta,
                    "doc_count": len(docs),
                    "collisions": collisions,
                },
            )
            return PbcProbeResult(
                dataset=dataset,
                transaction_id=tx_clean,
                state="ready",
                cache_hit=False,
                metered_delta=metered_delta,
                idempotency_key=idem_key,
                documents=docs,
                unavailable=body.get("unavailable", []),
                usage=body.get("usage"),
                collisions=collisions,
            )

        # Free 422 / 4xx / 5xx rejections (0 metered units!)
        try:
            err = resp.json()
        except Exception:
            err = {"code": f"HTTP_{resp.status_code}", "message": resp.text}
        err_code = str(err.get("code") or f"HTTP_{resp.status_code}")
        reason = err.get("reason")

        if resp.status_code == 422 and reason == "no_evidence":
            state = "no_evidence"
        elif resp.status_code == 422 and reason == "too_broad":
            state = "too_broad"
        elif resp.status_code == 422 and err_code == "UNKNOWN_TRANSACTION":
            state = "unknown_tx"
        else:
            state = "failed"

        sqlite.record_pbc_result(
            dataset=dataset,
            idempotency_key=idem_key,
            tx_id=tx_clean,
            state=state,
            http_status=resp.status_code,
            latency_ms=latency_ms,
            request_id=err.get("request_id"),
            metered_units=0,
            response_payload=err,
            error_code=f"{err_code}:{reason}" if reason else err_code,
            note=err.get("message"),
        )
        await _emit(on_event, {"stage": "complete", "cache_hit": False, "metered_delta": 0, "state": state, "error": err})
        if state == "failed":
            raise ApiContractError(
                f"PBC failed ({resp.status_code} {err_code}): {err.get('message')}",
                status_code=resp.status_code,
                code=err_code,
            )
        return PbcProbeResult(
            dataset=dataset,
            transaction_id=tx_clean,
            state=state,
            cache_hit=False,
            metered_delta=0,
            idempotency_key=idem_key,
            error_code=f"{err_code}:{reason}" if reason else err_code,
        )

    async def _ensure_docs_downloaded_and_parsed(
        self,
        *,
        dataset: DatasetName,
        tx_id: str,
        docs: list[dict[str, Any]],
        sqlite: SQLiteStore,
        db: DuckDBStore | None,
        on_event: EventCallback | None,
    ) -> list[dict[str, Any]]:
        updated, _ = await self._download_parse_and_graph(
            dataset=dataset, tx_id=tx_id, docs=docs, sqlite=sqlite, db=db, on_event=on_event
        )
        return updated

    async def _download_parse_and_graph(
        self,
        *,
        dataset: DatasetName,
        tx_id: str,
        docs: list[dict[str, Any]],
        sqlite: SQLiteStore,
        db: DuckDBStore | None,
        on_event: EventCallback | None,
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        collisions: list[dict[str, Any]] = []
        vault = self.settings.vault_dir(dataset)

        for d in docs:
            doc_id = d["document_id"]
            if d["download_status"] != "verified" or not d.get("local_path") or not Path(d["local_path"]).exists():
                await _emit(on_event, {"stage": "downloading_doc", "document_id": doc_id, "filename": d["filename"]})
                dl_path = d["download_path"] or f"/api/{dataset}/documents/{doc_id}"
                resp, latency_ms = await self._request_with_retry("GET", dl_path, headers=self._auth_headers())
                if resp.status_code != 200:
                    raise ApiContractError(
                        f"Document download failed for {doc_id} ({resp.status_code}): {resp.text}",
                        status_code=resp.status_code,
                    )
                content = resp.content
                actual_sha = hashlib.sha256(content).hexdigest()
                header_sha = resp.headers.get("X-Content-SHA256")
                if header_sha and actual_sha.lower() != header_sha.lower():
                    raise ApiContractError(
                        f"Document {doc_id} X-Content-SHA256 mismatch: expected {header_sha}, got {actual_sha}"
                    )
                ct = d["content_type"].split(";")[0].strip().lower()
                ext = EXT_MAP.get(ct) or Path(d["filename"]).suffix or mimetypes.guess_extension(ct) or ".bin"
                target = vault / f"{doc_id}{ext}"
                tmp = vault / f".{doc_id}{ext}.tmp"
                tmp.write_bytes(content)
                tmp.replace(target)
                sqlite.mark_document_downloaded(
                    dataset=dataset,
                    document_id=doc_id,
                    local_path=str(target),
                    num_bytes=len(content),
                    sha256=actual_sha,
                    latency_ms=latency_ms,
                )
                d = sqlite.get_document(dataset, doc_id) or d
                await _emit(
                    on_event,
                    {
                        "stage": "sha256_verified",
                        "document_id": doc_id,
                        "bytes": len(content),
                        "sha256": actual_sha[:16],
                    },
                )

            # Parse locally if not yet parsed
            if not d.get("parsed_json") and d.get("local_path"):
                local_p = Path(d["local_path"])
                ct = d["content_type"].split(";")[0].strip().lower()
                if ct == "text/html" or local_p.suffix.lower() == ".html":
                    ph = parse_html_file(local_p)
                    doc_cls = ph.doc_type or "html"
                    parsed_obj = ph.to_dict()
                    plain_text = ph.plain_text
                elif ct == "text/csv" or local_p.suffix.lower() == ".csv":
                    pc = parse_csv_file(local_p)
                    doc_cls = "csv"
                    parsed_obj = {
                        "banner_pairs": pc.banner_pairs,
                        "headers": pc.headers,
                        "rows": pc.rows,
                        "footers": pc.footers,
                        "is_empty_sentinel": pc.is_empty_sentinel,
                        "has_further_pages": pc.has_further_pages,
                    }
                    plain_text = local_p.read_text(encoding="utf-8-sig")
                elif ct == "application/pdf" or local_p.suffix.lower() == ".pdf":
                    pm = parse_pdf_file(local_p, sqlite=sqlite)
                    doc_cls = "pdf"
                    parsed_obj = pm.to_dict()
                    plain_text = pm.text
                else:
                    pm = parse_image_file(local_p, content_type=ct, sqlite=sqlite)
                    doc_cls = ct
                    parsed_obj = pm.to_dict()
                    plain_text = pm.text

                sqlite.save_document_parsed(
                    dataset=dataset,
                    document_id=doc_id,
                    doc_type_class=doc_cls,
                    parsed_json=parsed_obj,
                    plain_text=plain_text,
                )
                await _emit(on_event, {"stage": "parsed", "document_id": doc_id, "doc_type": doc_cls})

                if db is not None:
                    collisions = ingest_pbc_doc_into_graph(
                        db,
                        doc_id=doc_id,
                        doc_type=doc_cls,
                        parsed=parsed_obj,
                        plain_text=plain_text,
                        entry_number=tx_id,
                    )
                    await _emit(
                        on_event,
                        {"stage": "graph_enriched", "document_id": doc_id, "collision_count": len(collisions)},
                    )

        return sqlite.list_documents_for_tx(dataset, tx_id), collisions

    # ------------------------------------------------------------------
    # Usage, Accusations & Final Withdraw (Strictly OpenAPI)
    # ------------------------------------------------------------------
    async def get_usage(self, dataset: DatasetName, *, sqlite: SQLiteStore | None = None) -> dict[str, Any]:
        resp, latency_ms = await self._request_with_retry(
            "GET", f"/api/{dataset}/usage", headers=self._auth_headers()
        )
        if resp.status_code != 200:
            raise ApiContractError(f"GET /usage failed ({resp.status_code}): {resp.text}", status_code=resp.status_code)
        usage = resp.json()
        if sqlite is not None:
            sqlite.update_dataset_meta(dataset, usage=usage)
            sqlite.append_audit_log(
                dataset=dataset,
                method="GET",
                path=f"/api/{dataset}/usage",
                http_status=200,
                latency_ms=latency_ms,
                note=f"metered_units={usage.get('metered_units')}",
            )
        return usage

    async def list_accusations(self, dataset: DatasetName) -> dict[str, Any]:
        resp, _ = await self._request_with_retry(
            "GET", f"/api/{dataset}/accuse", headers=self._auth_headers()
        )
        if resp.status_code != 200:
            raise ApiContractError(f"GET /accuse failed ({resp.status_code}): {resp.text}", status_code=resp.status_code)
        return resp.json()

    async def submit_accusation(
        self,
        dataset: DatasetName,
        payload: dict[str, Any],
        *,
        sqlite: SQLiteStore | None = None,
    ) -> dict[str, Any]:
        resp, latency_ms = await self._request_with_retry(
            "POST",
            f"/api/{dataset}/accuse",
            headers=self._auth_headers(),
            json_body=payload,
        )
        if sqlite is not None:
            sqlite.append_audit_log(
                dataset=dataset,
                method="POST",
                path=f"/api/{dataset}/accuse",
                http_status=resp.status_code,
                latency_ms=latency_ms,
                note=f"accuse {payload.get('name')} ({payload.get('employee_id')})",
            )
        if resp.status_code != 200:
            raise ApiContractError(f"POST /accuse failed ({resp.status_code}): {resp.text}", status_code=resp.status_code)
        return resp.json()

    async def withdraw_final_accusation(
        self,
        accusation_id: str,
        *,
        sqlite: SQLiteStore | None = None,
    ) -> dict[str, Any]:
        """Final only: Practice accusations cannot be withdrawn per OpenAPI."""
        resp, latency_ms = await self._request_with_retry(
            "DELETE",
            f"/api/final/accuse/{accusation_id}",
            headers=self._auth_headers(),
        )
        if sqlite is not None:
            sqlite.append_audit_log(
                dataset="final",
                method="DELETE",
                path=f"/api/final/accuse/{accusation_id}",
                http_status=resp.status_code,
                latency_ms=latency_ms,
                note=f"withdraw {accusation_id}",
            )
        if resp.status_code != 200:
            raise ApiContractError(f"DELETE /accuse failed ({resp.status_code}): {resp.text}", status_code=resp.status_code)
        return resp.json()

    @staticmethod
    def _file_sha256(path: Path) -> str:
        h = hashlib.sha256()
        with path.open("rb") as f:
            for chunk in iter(lambda: f.read(1 << 20), b""):
                h.update(chunk)
        return h.hexdigest()
