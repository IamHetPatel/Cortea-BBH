"""Case Workpaper routes: Proof Spine, Artifact Tree, Prosecutor vs Defense, Clerk Disposition Guardrail."""

from __future__ import annotations

import json
from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from tickmark.agents.investigator import (
    build_case_evidence_bundle,
    investigate_lead_with_gemini,
)
from tickmark.config import DatasetName, get_settings
from tickmark.web.backend.deps import get_duck, get_sqlite

router = APIRouter(prefix="/api/ui/{dataset}/cases", tags=["cases"])


class DispositionUpdate(BaseModel):
    person_id: str
    disposition: Literal["pending", "accused", "cleared_with_evidence", "escalated"]
    evidence_doc_id: str | None = None
    notes: str = ""


def _resolve_lead_id(dataset: DatasetName, case_or_lead_id: str) -> str:
    prefix = f"case-{dataset}-"
    if case_or_lead_id.startswith(prefix):
        return case_or_lead_id[len(prefix) :]
    return case_or_lead_id


@router.get("")
def list_cases(dataset: DatasetName) -> dict[str, Any]:
    sqlite = get_sqlite(dataset)
    return {"cases": sqlite.list_cases(dataset)}


@router.get("/{case_or_lead_id}")
def get_case_workpaper(dataset: DatasetName, case_or_lead_id: str) -> dict[str, Any]:
    db = get_duck(dataset)
    sqlite = get_sqlite(dataset)
    lead_id = _resolve_lead_id(dataset, case_or_lead_id)
    case_id = f"case-{dataset}-{lead_id}"

    try:
        bundle = build_case_evidence_bundle(dataset=dataset, lead_id=lead_id, db=db, sqlite=sqlite)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc

    case = sqlite.get_case(case_id)
    if case is None:
        # Materialize an open draft workpaper with all co-touching ledger clerks pre-populated
        sqlite.upsert_case(
            {
                "case_id": case_id,
                "dataset": dataset,
                "lead_id": lead_id,
                "scheme_family": bundle["lead"]["scheme_family"],
                "primary_entity_id": bundle["lead"]["entity_id"],
                "status": "probing" if bundle["pbc_documents"] else "open",
                "evidence_tier": "UNSCORED",
                "units_spent": bundle["units_spent"],
            }
        )
        sqlite.upsert_person_dispositions(
            case_id,
            [
                {
                    "person_id": ct["person_id"],
                    "name": ct["name"],
                    "role_on_ledger": f"{ct['role_on_ledger']} ({ct['entry_count']} entries)",
                    "disposition": "pending",
                    "notes": "Co-touching ledger person — verify against PBC evidence before accusing",
                }
                for ct in bundle["co_touching_personnel"]
            ],
        )
        case = sqlite.get_case(case_id)

    assert case is not None
    dispositions = case.get("dispositions", [])
    all_clerks_resolved = all(d["disposition"] != "pending" for d in dispositions)

    # Relevant records.zip shortcuts for left provenance tree
    record_refs = [
        {"path": "disclosures/all.csv", "label": "Disclosures Register (all.csv)", "kind": "csv"},
        {"path": "delegations/all.csv", "label": "Delegations Register (all.csv)", "kind": "csv"},
        {"path": "authority_matrix/all.csv", "label": "Authority Matrix (all.csv)", "kind": "csv"},
        {"path": "access_rights/all.csv", "label": "ERP Access Rights (all.csv)", "kind": "csv"},
        {"path": "policy/POL-PROC.html", "label": "Procurement Policy (POL-PROC)", "kind": "html"},
        {"path": "policy/POL-PAY.html", "label": "Payments Policy (POL-PAY)", "kind": "html"},
        {"path": "policy/POL-EXP.html", "label": "Expenses Policy (POL-EXP)", "kind": "html"},
        {"path": "policy/POL-REV.html", "label": "Revenue Policy (POL-REV)", "kind": "html"},
        {"path": "policy/POL-DOA.html", "label": "Delegation Policy (POL-DOA)", "kind": "html"},
    ]

    prosecutor = json.loads(case["prosecutor_json"]) if case.get("prosecutor_json") else None
    defense = json.loads(case["defense_json"]) if case.get("defense_json") else None
    tickmarks = json.loads(case["tickmarks_json"]) if case.get("tickmarks_json") else []

    return {
        "case_id": case_id,
        "dataset": dataset,
        "status": case["status"],
        "evidence_tier": case["evidence_tier"],
        "posterior_prob": case["posterior_prob"],
        "sprt_llr": case["sprt_llr"],
        "units_spent": bundle["units_spent"],
        "suspect": {
            "person_id": case.get("suspect_person_id"),
            "name": case.get("suspect_name"),
            "employee_no": case.get("suspect_employee_no"),
        },
        "lead": bundle["lead"],
        "prosecutor": prosecutor,
        "defense": defense,
        "tickmarks": tickmarks,
        "reasoning_draft": case.get("reasoning_draft") or "",
        "dispositions": dispositions,
        "all_clerks_resolved": all_clerks_resolved,
        "artifact_tree": {
            "ledger": bundle["ledger_entries"],
            "records": record_refs,
            "pbc_vault": [
                {
                    "document_id": d["document_id"],
                    "filename": d["filename"],
                    "content_type": d["content_type"],
                    "doc_type_class": d["doc_type_class"],
                    "sha256": d["sha256"],
                }
                for d in bundle["pbc_documents"]
            ],
            "unavailable": bundle["unavailable_records"],
        },
        "graph_collisions": bundle["graph_collisions"],
        "probed_transactions": bundle["probed_transactions"],
    }


@router.post("/{case_id}/disposition")
def update_person_disposition(dataset: DatasetName, case_id: str, body: DispositionUpdate) -> dict[str, Any]:
    sqlite = get_sqlite(dataset)
    case = sqlite.get_case(case_id)
    if not case:
        raise HTTPException(status_code=404, detail=f"Case '{case_id}' not found")
    existing = next((d for d in case["dispositions"] if d["person_id"] == body.person_id), None)
    if not existing:
        raise HTTPException(status_code=404, detail=f"Person '{body.person_id}' not in case dispositions")

    sqlite.upsert_person_dispositions(
        case_id,
        [
            {
                "person_id": body.person_id,
                "name": existing["name"],
                "role_on_ledger": existing["role_on_ledger"],
                "disposition": body.disposition,
                "evidence_doc_id": body.evidence_doc_id,
                "notes": body.notes or existing.get("notes") or "",
            }
        ],
    )
    updated = sqlite.get_case(case_id)
    assert updated is not None
    return {
        "dispositions": updated["dispositions"],
        "all_clerks_resolved": all(d["disposition"] != "pending" for d in updated["dispositions"]),
    }


@router.post("/{case_id}/investigate")
def trigger_gemini_investigation(dataset: DatasetName, case_id: str) -> dict[str, Any]:
    settings = get_settings()
    if not settings.effective_gemini_api_key:
        raise HTTPException(
            status_code=400,
            detail="GEMINI_API_KEY not configured in .env. Add GEMINI_API_KEY for automated Gemini Prosecutor/Defense runs.",
        )
    db = get_duck(dataset)
    sqlite = get_sqlite(dataset)
    lead_id = _resolve_lead_id(dataset, case_id)
    verdict = investigate_lead_with_gemini(dataset=dataset, lead_id=lead_id, db=db, sqlite=sqlite)
    return verdict.model_dump()
