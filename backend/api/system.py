"""Service health, status and the outbound-request kill switch."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from backend import clickhouse_analytics, security_zen
from backend.api import common
from backend.api.common import get_client
from backend.api.schemas import BlockApiBody
from backend.auth import require_auditor
from backend.config import settings
from backend.dataset_loader import DatasetStore

router = APIRouter(dependencies=[Depends(require_auditor)])
public_router = APIRouter()


@public_router.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "Vouch",
        "version": "1.2.0",
        "server_boot_id": common.SERVER_BOOT_ID,
        "practice_clean_slate": bool(settings.practice_clean_slate),
        "partners": {
            "clickhouse": clickhouse_analytics.get_clickhouse_status(),
            "aikido_zen": security_zen.get_zen_status(),
        },
    }


@router.get("/api/status")
def get_status() -> dict[str, Any]:
    datasets: dict[str, Any] = {}
    for ds in ("practice", "final"):
        store = DatasetStore.get(ds)
        client = get_client(ds)
        ready = store.is_ready()
        usage: dict[str, Any] | None = None
        acc_summary: dict[str, Any] | None = None
        try:
            usage = client.get_usage()
        except Exception:
            usage = None
        try:
            acc_data = client.list_accusations()
            accs = acc_data.get("accusations", [])
            acc_summary = {
                "total": len(accs),
                "confirmed": sum(1 for a in accs if a.get("correct") is True),
                "wrong": sum(1 for a in accs if a.get("correct") is False),
                "standing": sum(1 for a in accs if not a.get("withdrawn")),
            }
        except Exception:
            acc_summary = None

        cached_tx = client.get_cached_tx_ids()
        cached_docs = client.get_all_cached_documents()
        datasets[ds] = {
            "ready": ready,
            "cached_transactions": len(cached_tx),
            "cached_documents": len(cached_docs),
            "usage": usage,
            "accusations": acc_summary,
        }
    return {
        "team": "Vouch",
        "api_base": settings.audit_clue_base_url,
        "token_configured": bool(settings.audit_clue_token),
        "block_api_requests": bool(settings.block_api_requests),
        "server_boot_id": common.SERVER_BOOT_ID,
        "practice_clean_slate": bool(settings.practice_clean_slate),
        "datasets": datasets,
    }


@router.post("/api/dev/block-api")
def set_block_api_requests(body: BlockApiBody) -> dict[str, Any]:
    """Toggle the outbound Audit Clue kill switch; the value is kept in data/.block_api_requests across restarts."""
    blocked = settings.set_block_api(bool(body.blocked))
    out: dict[str, Any] = {"block_api_requests": blocked}
    if blocked and not body.blocked:
        out["note"] = "Still blocked: BLOCK_API_REQUESTS=true in the environment or .env forces the switch on."
    return out
