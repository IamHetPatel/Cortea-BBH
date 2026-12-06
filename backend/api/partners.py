"""Partner integrations: status of each, ClickHouse analytics and the read-only SQL explorer."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from backend import clickhouse_analytics, security_zen
from backend.api.common import get_store, validate_dataset
from backend.api.schemas import ClickHouseQueryBody
from backend.auth import require_auditor
from backend.config import settings

router = APIRouter(dependencies=[Depends(require_auditor)])


@router.get("/api/partners/status")
def partners_status() -> dict[str, Any]:
    """Live integration status for all 4 partner technologies (ClickHouse, Aikido, Vonage, Gemini)."""
    from backend.auth import auth_service
    from backend.llm_extractor import is_llm_configured

    auth_cfg = auth_service.get_public_config()
    return {
        "clickhouse": clickhouse_analytics.get_clickhouse_status(),
        "aikido": security_zen.get_zen_status(),
        "vonage": {
            "configured": bool(auth_cfg.get("vonage_configured")),
            "sandbox_mode": bool(auth_cfg.get("sandbox_mode")),
            "oauth_enabled": True,
            "channels": auth_cfg.get("channels", []),
        },
        "gemini": {
            "configured": bool(is_llm_configured()),
            "model": settings.gemini_model,
        },
    }


@router.get("/api/datasets/{dataset}/clickhouse/analytics")
def clickhouse_olap_analytics(dataset: str, refresh: bool = False) -> dict[str, Any]:
    """Run real ClickHouse SQL OLAP analytics & agent telemetry via embedded chDB / ClickHouse Cloud."""
    ds = validate_dataset(dataset)
    store = get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' not downloaded yet.")
    return clickhouse_analytics.get_forensic_olap(ds, refresh=refresh)


@router.post("/api/datasets/{dataset}/clickhouse/query")
def clickhouse_readonly_query(dataset: str, body: ClickHouseQueryBody) -> dict[str, Any]:
    """Execute a sanitized read-only ClickHouse SELECT/WITH SQL query over the dataset ledger."""
    ds = validate_dataset(dataset)
    store = get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' not downloaded yet.")
    try:
        return clickhouse_analytics.run_readonly_sql(ds, body.sql)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"ClickHouse SQL error: {exc}") from exc
