"""Accusation lifecycle: list, draft, preflight, file (behind the server-side gate) and withdraw."""
from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from backend import clickhouse_analytics, het_engine
from backend.api.common import get_client, get_store, validate_dataset
from backend.api.schemas import AccuseRequestBody, DraftReasoningBody
from backend.auth import require_auditor
from backend.dataset_loader import DatasetStore
from backend.evidence_analyzer import EvidenceAnalyzer
from backend.pbc_client import PBCClientError

log = logging.getLogger("vouch")

router = APIRouter(dependencies=[Depends(require_auditor)])


@router.get("/api/datasets/{dataset}/accusations")
def list_accusations(dataset: str) -> dict[str, Any]:
    ds = validate_dataset(dataset)
    store = get_store(ds)
    client = get_client(ds)
    try:
        data = client.list_accusations()
    except PBCClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.payload) from exc

    # Enrich each accusation with ledger entry summaries & document previews for Presentation Mode (Conclusion -> Source!)
    analyzer = EvidenceAnalyzer(store, client) if store.is_ready() else None
    all_docs_map = {d["document_id"]: d for d in client.get_all_cached_documents()}

    for acc in data.get("accusations", []):
        tx_ids = acc.get("transaction_ids") or []
        doc_ids = acc.get("document_ids") or []
        entry_summaries = []
        total_amt = 0.0
        if store.is_ready() and tx_ids:
            placeholders = ",".join("?" for _ in tx_ids)
            rows = store.fetchall(
                f"SELECT entry_id, posting_date::VARCHAR, source, doc_num, memo, ROUND(total_debit, 2), preparer, approver FROM entries WHERE entry_id IN ({placeholders}) ORDER BY posting_date",
                tx_ids,
            )
            for r in rows:
                total_amt += r[5]
                entry_summaries.append(
                    {
                        "entry_id": r[0],
                        "posting_date": r[1],
                        "source": r[2],
                        "doc_num": r[3],
                        "memo": r[4],
                        "total_debit": r[5],
                        "preparer": r[6],
                        "approver": r[7],
                    }
                )
        acc["total_amount"] = round(total_amt, 2)
        acc["entry_summaries"] = entry_summaries
        acc["cited_documents"] = [
            {
                "document_id": did,
                "filename": all_docs_map[did]["filename"],
                "content_type": all_docs_map[did]["content_type"],
            }
            for did in doc_ids
            if did in all_docs_map
        ]
        if analyzer and tx_ids:
            g = analyzer.build_evidence_graph(tx_filter=tx_ids)
            acc["smoking_guns"] = g["smoking_guns"]
        else:
            acc["smoking_guns"] = []

    return data


@router.post("/api/datasets/{dataset}/accusations/draft")
def draft_accusation(dataset: str, body: DraftReasoningBody) -> dict[str, Any]:
    ds = validate_dataset(dataset)
    store = get_store(ds)
    client = get_client(ds)
    analyzer = EvidenceAnalyzer(store, client)
    return analyzer.draft_accusation_reasoning(
        person_id=body.person_id,
        transaction_ids=body.transaction_ids,
        document_ids=body.document_ids,
    )


@router.post("/api/datasets/{dataset}/accusations/preflight")
def preflight_accusation(dataset: str, body: DraftReasoningBody) -> dict[str, Any]:
    """Run the hard Factual-Contradiction + Keyer-Only + Collusion-Safe + 5-Slot Proof Engine safety check."""
    ds = validate_dataset(dataset)
    store = get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' not downloaded yet.")
    client = get_client(ds)
    analyzer = EvidenceAnalyzer(store, client)
    res = analyzer.evaluate_accusation_safety(
        person_id=body.person_id,
        transaction_ids=body.transaction_ids,
        document_ids=body.document_ids,
    )
    engine_ver = het_engine.verify_accusation_with_engine(ds, body.person_id, body.transaction_ids)
    res["engine_verification"] = engine_ver
    if engine_ver.get("status") == "vetoed":
        veto_reasons = ", ".join(v.get("kind", "veto") for v in (engine_ver.get("vetoes") or [])) or "exculpatory veto"
        res.setdefault("blockers", []).append(
            f"5-Slot Proof Engine vetoed this case ({veto_reasons}): an exculpatory explanation blocks accusing."
        )
        res["can_auto_accuse"] = False
        res["verdict"] = "high_false_accusation_risk"
    return res


@router.post("/api/datasets/{dataset}/accusations")
def submit_accusation(dataset: str, body: AccuseRequestBody) -> dict[str, Any]:
    """File an accusation, but only past the server-side gate (the UI's preflight is advice, this is the rule).

    The gate: the accused matches a staff record, the 5-slot proof engine has an `accusable` case on the cited
    entries, the evidence analyzer reports no blocker, and nobody with that id or name was already accused from
    this app. Failing any of these answers 409 with the reasons, unless `override_reason` (20+ characters) is given;
    an override is logged and recorded in ClickHouse telemetry.
    """
    ds = validate_dataset(dataset)
    client = get_client(ds)
    gate = accusation_gate(ds, body.name, body.employee_id, body.transaction_ids, body.document_ids)
    override = (body.override_reason or "").strip()
    if not gate["allowed"]:
        if len(override) < 20:
            raise HTTPException(status_code=409, detail={
                "code": gate["code"],
                "message": gate["message"],
                "blockers": gate["blockers"],
                "engine_status": gate["engine_status"],
            })
        log.warning("accusation override on %s for %r: %s | blockers: %s", ds, body.name, override, gate["blockers"])
        try:
            clickhouse_analytics.log_telemetry_event(
                dataset=ds, event_type="accusation_override", actor="auditor", elapsed_ms=0.0,
                detail=f"{body.name}: {override}"[:160])
        except Exception:  # noqa: BLE001 - telemetry must never block a filing decision
            pass
    try:
        return client.accuse(
            name=body.name,
            employee_id=body.employee_id,
            transaction_ids=body.transaction_ids,
            document_ids=body.document_ids,
            reasoning=body.reasoning,
        )
    except PBCClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.payload) from exc


def _resolve_person_id(store: DatasetStore, employee_id: str | None, name: str) -> str | None:
    """Map what the UI sends (person id, employee number or name) to the staff person id."""
    eid = (employee_id or "").strip()
    if eid.startswith("p-"):
        return eid
    wanted = " ".join((name or "").split()).casefold()
    by_name = None
    for s in store.get_staff_directory():
        if eid and str(s.get("employee_no") or "") == eid:
            return s.get("person_id")
        if wanted and " ".join(str(s.get("name") or "").split()).casefold() == wanted:
            by_name = by_name or s.get("person_id")
    return by_name


def accusation_gate(
    ds: str, name: str, employee_id: str | None, transaction_ids: list[str], document_ids: list[str]
) -> dict[str, Any]:
    store = get_store(ds)
    client = get_client(ds)
    blockers: list[str] = []
    engine_status: str | None = None
    prior = client.prior_accusations(employee_id=employee_id, name=name)
    if not prior:
        # accusations filed from a teammate's machine are only in the team-wide list (the cache when the kill switch is on)
        wanted = " ".join((name or "").split()).casefold()
        try:
            for a in (client.list_accusations() or {}).get("accusations", []):
                if a.get("withdrawn"):
                    continue
                same_id = bool(employee_id) and str(a.get("employee_id") or "") == str(employee_id)
                same_name = bool(wanted) and " ".join(str(a.get("name") or "").split()).casefold() == wanted
                if same_id or same_name:
                    prior.append({"accusation_id": a.get("accusation_id"),
                                  "created_at": a.get("submitted_at") or a.get("created_at")})
        except Exception as exc:  # noqa: BLE001
            log.warning("accusation gate: team accusation list unavailable (%s); checked this machine only", exc)
    if prior:
        when = ", ".join(str(p.get("created_at") or "")[:16] for p in prior[:3])
        return {"allowed": False, "code": "already_accused", "engine_status": None,
                "message": f"{name} was already accused from this app ({when}). Withdraw that one first or override.",
                "blockers": [f"Earlier accusation {p.get('accusation_id')} is still standing." for p in prior[:3]]}
    person_id = _resolve_person_id(store, employee_id, name) if store.is_ready() else None
    if not person_id:
        blockers.append(f"No staff record matches {name!r} / {employee_id!r}, so nothing can verify this person.")
    else:
        analyzer = EvidenceAnalyzer(store, client)
        safety = analyzer.evaluate_accusation_safety(
            person_id=person_id, transaction_ids=transaction_ids, document_ids=document_ids, require_multi_doc=False)
        if safety.get("verdict") == "high_false_accusation_risk" or safety.get("blockers"):
            blockers.extend(safety.get("blockers") or [f"Safety check verdict: {safety.get('verdict')}"])
        engine_ver = het_engine.verify_accusation_with_engine(ds, person_id, transaction_ids)
        engine_status = engine_ver.get("status")
        if engine_status != "accusable":
            blockers.append(f"5-slot proof engine: {engine_ver.get('summary') or engine_status}")
    if not blockers:
        return {"allowed": True, "code": None, "message": "", "blockers": [], "engine_status": engine_status}
    return {"allowed": False, "code": "accusation_gate_blocked", "engine_status": engine_status,
            "message": "The server gate did not pass; the reasons are listed. File anyway only with a written reason.",
            "blockers": blockers}


@router.delete("/api/datasets/{dataset}/accusations/{accusation_id}")
def withdraw_accusation(dataset: str, accusation_id: str) -> dict[str, Any]:
    ds = validate_dataset(dataset)
    client = get_client(ds)
    try:
        return client.withdraw_accusation(accusation_id)
    except PBCClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.payload) from exc
