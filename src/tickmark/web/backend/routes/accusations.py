"""Accusation Ledger, Pre-Submit Linter Preview, POST /accuse, Final DELETE, & Immutable API Audit Log."""

from __future__ import annotations

import json
import uuid
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from tickmark.agents.reasoning_builder import lint_accusation
from tickmark.agents.schemas import AccusationPayload
from tickmark.api.client import AuditClueClient
from tickmark.config import DatasetName, get_settings
from tickmark.storage.sqlite_store import utc_now_iso
from tickmark.web.backend.deps import get_duck, get_sqlite

router = APIRouter(prefix="/api/ui/{dataset}", tags=["accusations"])


class SubmitAccusationBody(BaseModel):
    name: str
    employee_id: str
    transaction_ids: list[str]
    document_ids: list[str]
    reasoning: str


@router.get("/accusations")
def list_accusations_and_log(dataset: DatasetName) -> dict[str, Any]:
    sqlite = get_sqlite(dataset)
    accs = sqlite.list_accusations(dataset)
    parsed_accs = []
    for a in accs:
        parsed_accs.append(
            {
                **a,
                "transaction_ids": json.loads(a["transaction_ids_json"] or "[]"),
                "document_ids": json.loads(a["document_ids_json"] or "[]"),
                "server_response": json.loads(a["server_response_json"]) if a.get("server_response_json") else None,
            }
        )
    return {
        "dataset": dataset,
        "accusations": parsed_accs,
        "audit_log": sqlite.list_audit_log(dataset, limit=200),
    }


@router.get("/accusations/preview/{case_id}")
def preview_accusation(dataset: DatasetName, case_id: str) -> dict[str, Any]:
    db = get_duck(dataset)
    sqlite = get_sqlite(dataset)
    case = sqlite.get_case(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case '{case_id}' not found")

    prosecutor = json.loads(case["prosecutor_json"] or "{}")
    payload_dict = {
        "name": case.get("suspect_name") or "",
        "employee_id": case.get("suspect_employee_no") or case.get("suspect_person_id") or "",
        "transaction_ids": prosecutor.get("cited_entry_numbers") or [],
        "document_ids": prosecutor.get("cited_pbc_document_ids") or [],
        "reasoning": case.get("reasoning_draft") or "",
    }
    lint = lint_accusation(payload_dict, dataset=dataset, db=db, sqlite=sqlite, case_id=case_id)
    all_clerks_resolved = all(d["disposition"] != "pending" for d in case.get("dispositions", []))
    return {
        "case_id": case_id,
        "payload": payload_dict,
        "lint_report": lint.model_dump(),
        "all_clerks_resolved": all_clerks_resolved,
    }


@router.post("/accusations/submit/{case_id}")
async def submit_accusation_route(
    dataset: DatasetName,
    case_id: str,
    body: SubmitAccusationBody,
) -> dict[str, Any]:
    settings = get_settings()
    db = get_duck(dataset)
    sqlite = get_sqlite(dataset)
    case = sqlite.get_case(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case '{case_id}' not found")

    payload = AccusationPayload(**body.model_dump())
    lint = lint_accusation(payload, dataset=dataset, db=db, sqlite=sqlite, case_id=case_id)
    if not lint.passed:
        raise HTTPException(status_code=422, detail={"message": "Pre-Accuse Linter blocked submission", "errors": lint.errors})

    async with AuditClueClient(settings=settings) as client:
        resp = await client.submit_accusation(dataset, payload.model_dump(), sqlite=sqlite)

    local_id = f"acc-{uuid.uuid4().hex[:10]}"
    sqlite.save_accusation(
        {
            "local_id": local_id,
            "dataset": dataset,
            "case_id": case_id,
            "accusation_id": resp.get("accusation_id"),
            "name": payload.name,
            "employee_id": payload.employee_id,
            "transaction_ids": payload.transaction_ids,
            "document_ids": payload.document_ids,
            "reasoning": payload.reasoning,
            "status": "submitted",
            "correct": resp.get("correct"),
            "entries_matched": resp.get("entries_matched"),
            "entries_cited": resp.get("entries_cited"),
            "server_response": resp,
            "submitted_at": utc_now_iso(),
        }
    )
    case["status"] = "accused"
    case["reasoning_draft"] = payload.reasoning
    sqlite.upsert_case(case)
    return {"local_id": local_id, "server_response": resp}


@router.delete("/accusations/{accusation_id}")
async def withdraw_accusation_route(dataset: DatasetName, accusation_id: str) -> dict[str, Any]:
    if dataset != "final":
        raise HTTPException(status_code=400, detail="Practice accusations cannot be withdrawn per Audit Clue OpenAPI.")
    settings = get_settings()
    sqlite = get_sqlite("final")
    async with AuditClueClient(settings=settings) as client:
        resp = await client.withdraw_final_accusation(accusation_id, sqlite=sqlite)
    return resp


@router.post("/usage/sync")
async def sync_usage_route(dataset: DatasetName) -> dict[str, Any]:
    settings = get_settings()
    sqlite = get_sqlite(dataset)
    async with AuditClueClient(settings=settings) as client:
        usage = await client.get_usage(dataset, sqlite=sqlite)
        accs = await client.list_accusations(dataset)
    return {"usage": usage, "server_accusations": accs}
