"""Gate 2A Mock-Server Tests: zero double-metering, crash replay, 422/429/503/409, X-Content-SHA256."""

from __future__ import annotations

import hashlib
from pathlib import Path

import httpx
import pytest
import respx

from tickmark.api.client import ApiContractError, AuditClueClient
from tickmark.api.rate_limiter import GlobalRateLimiter
from tickmark.config import Settings
from tickmark.storage.sqlite_store import BudgetExceededError, SQLiteStore


def _make_settings(tmp_path: Path, max_units: int = 10) -> Settings:
    return Settings(
        audit_clue_base_url="https://mock.audit-clue.test",
        audit_clue_token="test-jwt-token",
        practice_max_units=max_units,
        max_units_per_lead=3,
        repo_root=tmp_path,
    )


@pytest.mark.asyncio
async def test_cache_hit_prevents_double_metering_and_verifies_sha256(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    sqlite = SQLiteStore(settings.sqlite_path("practice"))
    html_bytes = b"<html><body class='t-purchase_order'><div class='cell'><div class='lb'>PO</div><div class='vl'>PO-1</div></div></body></html>"
    html_sha = hashlib.sha256(html_bytes).hexdigest()

    pbc_calls = 0
    with respx.mock(base_url="https://mock.audit-clue.test") as mock:
        def _pbc_handler(request: httpx.Request) -> httpx.Response:
            nonlocal pbc_calls
            pbc_calls += 1
            assert request.headers.get("Idempotency-Key")
            assert request.headers.get("Authorization") == "Bearer test-jwt-token"
            return httpx.Response(
                200,
                json={
                    "request_id": "req-1",
                    "dataset": "practice",
                    "dataset_version": "v1",
                    "status": "ready",
                    "resolved_scope": {"transaction_ids": ["GJ-2025-0000123"], "sources": []},
                    "documents": [
                        {
                            "document_id": "d-abc123",
                            "filename": "po.html",
                            "content_type": "text/html",
                            "bytes": None,      # Lazy generation quirk!
                            "sha256": None,     # Lazy generation quirk!
                            "download_path": "/api/practice/documents/d-abc123",
                        }
                    ],
                    "unavailable": [],
                    "usage": {
                        "requests": 1, "unique_transaction_ids": 1, "source_requests": 0,
                        "bytes_downloaded": 0, "transaction_units": 1, "question_documents": 0, "metered_units": 1,
                    },
                    "metered": {"transaction_units": 1, "question_documents": 0},
                },
            )

        mock.post("/api/practice/pbc").mock(side_effect=_pbc_handler)
        mock.get("/api/practice/documents/d-abc123").mock(
            return_value=httpx.Response(
                200,
                content=html_bytes,
                headers={"X-Content-SHA256": html_sha, "Content-Type": "text/html"},
            )
        )

        async with AuditClueClient(settings=settings, rate_limiter=GlobalRateLimiter()) as client:
            r1 = await client.request_pbc_single(
                dataset="practice", tx_id="GJ-2025-0000123", sqlite=sqlite, lead_id="lead-1"
            )
            assert not r1.cache_hit
            assert r1.metered_delta == 1
            assert len(r1.documents) == 1
            assert r1.documents[0]["sha256"] == html_sha
            assert r1.documents[0]["bytes"] == len(html_bytes)

            # Second request MUST hit SQLite cache -> 0 HTTP calls, 0 metered units!
            r2 = await client.request_pbc_single(
                dataset="practice", tx_id="GJ-2025-0000123", sqlite=sqlite, lead_id="lead-1"
            )
            assert r2.cache_hit
            assert r2.metered_delta == 0
            assert pbc_calls == 1
            assert sqlite.get_cache_hits_saved("practice") == 1
    sqlite.close()


@pytest.mark.asyncio
async def test_crash_replay_reuses_same_idempotency_key(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    sqlite = SQLiteStore(settings.sqlite_path("practice"))
    # Simulate crash right after BEGIN IMMEDIATE lease was written
    status, lease = sqlite.acquire_pbc_lease(
        dataset="practice",
        dataset_version="v0",
        tx_id="GJ-2025-0000999",
        lead_id="lead-x",
        rationale="pre-crash",
        max_dataset_units=10,
        max_lead_units=3,
    )
    assert status == "acquired"
    saved_key = lease["idempotency_key"]

    seen_keys: list[str] = []
    with respx.mock(base_url="https://mock.audit-clue.test") as mock:
        def _handler(req: httpx.Request) -> httpx.Response:
            seen_keys.append(req.headers["Idempotency-Key"])
            return httpx.Response(
                200,
                json={
                    "request_id": "req-replay",
                    "dataset": "practice",
                    "dataset_version": "v1",
                    "status": "ready",
                    "resolved_scope": {"transaction_ids": ["GJ-2025-0000999"], "sources": []},
                    "documents": [],
                    "unavailable": [],
                    "usage": {
                        "requests": 1, "unique_transaction_ids": 1, "source_requests": 0,
                        "bytes_downloaded": 0, "transaction_units": 1, "question_documents": 0, "metered_units": 1,
                    },
                    "metered": {"transaction_units": 1, "question_documents": 0},
                },
            )

        mock.post("/api/practice/pbc").mock(side_effect=_handler)
        async with AuditClueClient(settings=settings, rate_limiter=GlobalRateLimiter()) as client:
            res = await client.request_pbc_single(
                dataset="practice", tx_id="GJ-2025-0000999", sqlite=sqlite, lead_id="lead-x"
            )
            assert res.state == "ready"
            assert seen_keys == [saved_key]
    sqlite.close()


@pytest.mark.asyncio
async def test_free_422_and_retry_429_503_and_invalid_jel(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, max_units=1)
    sqlite = SQLiteStore(settings.sqlite_path("practice"))

    with respx.mock(base_url="https://mock.audit-clue.test") as mock:
        # 429 Retry-After: 0 -> 503 Retry-After: 0 -> 422 no_evidence (0u!)
        mock.post("/api/practice/pbc").mock(
            side_effect=[
                httpx.Response(429, headers={"Retry-After": "0"}, json={"code": "RATE_LIMIT", "message": "slow down", "retryable": True}),
                httpx.Response(503, headers={"Retry-After": "0"}, json={"code": "UNAVAILABLE", "message": "retry", "retryable": True}),
                httpx.Response(422, json={"code": "CLARIFICATION_REQUIRED", "reason": "no_evidence", "message": "none", "retryable": False}),
            ]
        )

        async with AuditClueClient(settings=settings, rate_limiter=GlobalRateLimiter()) as client:
            # Must reject Line ID JEL-* before ever calling HTTP!
            with pytest.raises(ApiContractError):
                await client.request_pbc_single(dataset="practice", tx_id="JEL-00000001", sqlite=sqlite)

            res = await client.request_pbc_single(dataset="practice", tx_id="GJ-2025-0000777", sqlite=sqlite)
            assert res.state == "no_evidence"
            assert res.metered_delta == 0
            assert sqlite.count_metered_units_spent("practice") == 0
    sqlite.close()


@pytest.mark.asyncio
async def test_budget_circuit_breaker(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path, max_units=0)
    sqlite = SQLiteStore(settings.sqlite_path("practice"))
    async with AuditClueClient(settings=settings, rate_limiter=GlobalRateLimiter()) as client:
        with pytest.raises(BudgetExceededError):
            await client.request_pbc_single(dataset="practice", tx_id="GJ-2025-0000555", sqlite=sqlite)
    sqlite.close()
