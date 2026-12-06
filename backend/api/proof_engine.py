"""Endpoints over the five-slot proof engine (`engine/`): cases, plan and knowledge-graph collisions."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from backend import het_engine
from backend.api.common import get_client, validate_dataset
from backend.auth import require_auditor

router = APIRouter(dependencies=[Depends(require_auditor)])


@router.get("/api/datasets/{dataset}/engine/summary")
def engine_summary(dataset: str) -> dict[str, Any]:
    ds = validate_dataset(dataset)
    return het_engine.get_engine_summary(ds)


@router.get("/api/datasets/{dataset}/engine/hypotheses")
def engine_hypotheses(
    dataset: str,
    status: str = Query("", description="Comma-separated statuses: accusable, open, vetoed"),
    limit: int = Query(100, ge=1, le=500),
    include_evidence: bool = False,
) -> dict[str, Any]:
    ds = validate_dataset(dataset)
    return het_engine.get_engine_hypotheses(ds, status=status, limit=limit, include_evidence=include_evidence)


@router.get("/api/datasets/{dataset}/engine/hypotheses/{hypothesis_id}")
def engine_hypothesis_detail(dataset: str, hypothesis_id: int) -> dict[str, Any]:
    ds = validate_dataset(dataset)
    detail = het_engine.get_engine_hypothesis_detail(ds, hypothesis_id)
    if not detail:
        raise HTTPException(status_code=404, detail=f"Engine hypothesis {hypothesis_id} not found for '{ds}'")
    return detail


@router.post("/api/datasets/{dataset}/engine/hypotheses/{hypothesis_id}/reasoning")
def engine_hypothesis_reasoning(
    dataset: str,
    hypothesis_id: int,
    draft: bool = Query(False, description="Allow drafting even before all 5 proof slots are filled"),
) -> dict[str, Any]:
    ds = validate_dataset(dataset)
    try:
        return het_engine.write_engine_reasoning(ds, hypothesis_id, draft=draft)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Engine hypothesis {hypothesis_id} not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.get("/api/datasets/{dataset}/engine/plan")
def engine_plan(dataset: str, n: int = Query(15, ge=1, le=100)) -> dict[str, Any]:
    ds = validate_dataset(dataset)
    client = get_client(ds)
    return het_engine.get_engine_plan(ds, n=n, cached_tx=client.get_cached_tx_ids())


@router.get("/api/datasets/{dataset}/engine/kg/collisions")
def engine_kg_collisions(
    dataset: str,
    person_id: str = Query("", description="Optional staff person_id filter"),
    limit: int = Query(20, ge=1, le=100),
    doc_only: bool = False,
) -> dict[str, Any]:
    ds = validate_dataset(dataset)
    return het_engine.get_engine_kg_collisions(
        ds,
        person_id=person_id or None,
        limit=limit,
        doc_only=doc_only,
    )


@router.post("/api/datasets/{dataset}/engine/refresh")
def engine_refresh(dataset: str, rebuild: bool = False) -> dict[str, Any]:
    """Refresh (or rebuild) Het's deterministic SQLite proof engine & Knowledge Graph locally (0 API units)."""
    ds = validate_dataset(dataset)
    if rebuild:
        ok = het_engine.ensure_engine_db(ds, rebuild=True)
        return {"ready": ok, "dataset": ds, "summary": het_engine.get_engine_summary(ds)}
    return het_engine.refresh_after_pbc(ds)
