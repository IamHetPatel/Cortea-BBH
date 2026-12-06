"""Ledger explorer (paged, filtered) and the full detail of one journal entry."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException

from backend import het_engine
from backend.api.common import get_client, get_store, validate_dataset
from backend.auth import require_auditor
from backend.evidence_analyzer import EvidenceAnalyzer

router = APIRouter(dependencies=[Depends(require_auditor)])


@router.get("/api/datasets/{dataset}/ledger")
def search_ledger(
    dataset: str,
    q: str = "",
    source: str = "",
    account: str = "",
    preparer: str = "",
    approver: str = "",
    date_from: str = "",
    date_to: str = "",
    min_amount: float | None = None,
    max_amount: float | None = None,
    sort: str = "date_desc",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    ds = validate_dataset(dataset)
    store = get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' not downloaded yet.")
    client = get_client(ds)
    cached_tx = client.get_cached_tx_ids()
    res = store.search_ledger(
        q=q,
        source=source,
        account=account,
        preparer=preparer,
        approver=approver,
        date_from=date_from,
        date_to=date_to,
        min_amount=min_amount,
        max_amount=max_amount,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    for item in res["items"]:
        item["pbc_cached"] = item["entry_id"] in cached_tx
    return res


@router.get("/api/datasets/{dataset}/entries/{entry_id}")
def get_entry_detail(dataset: str, entry_id: str) -> dict[str, Any]:
    ds = validate_dataset(dataset)
    store = get_store(ds)
    detail = store.get_entry_detail(entry_id)
    if not detail:
        raise HTTPException(status_code=404, detail=f"Entry '{entry_id}' not found")
    client = get_client(ds)
    cached_tx = client.get_cached_tx_ids()
    pbc_cached = entry_id in cached_tx
    docs = client.get_documents_for_transactions([entry_id]) if pbc_cached else []
    unavailable = client.get_unavailable_for_transactions([entry_id]) if pbc_cached else []

    analyzer = EvidenceAnalyzer(store, client)
    all_cached = client.get_all_cached_documents()
    home_idx = analyzer._extract_personnel_home_addresses(all_cached)

    analyzed_docs = []
    smoking_guns = []
    for d in docs:
        info = analyzer.analyze_document(d)
        analyzed_docs.append(
            {
                "document_id": d["document_id"],
                "filename": d["filename"],
                "content_type": d["content_type"],
                "bytes": d.get("bytes"),
                "transaction_ids": d.get("transaction_ids", []),
                "red_flags": info["red_flags"],
                "accounts": info["accounts"],
                "person_ids": info["person_ids"],
                "entry_ids": info["entry_ids"],
                "parsed": d.get("parsed"),
            }
        )
        for fl in info["red_flags"]:
            if fl.get("severity") == "smoking_gun":
                smoking_guns.append({"document_id": d["document_id"], "filename": d["filename"], **fl})

    if docs:
        smoking_guns.extend(analyzer._check_expense_receipt_delta(entry_id, docs))
        smoking_guns.extend(analyzer._check_payee_address_mismatch(entry_id, docs, home_idx))

    traps = analyzer.evaluate_transaction_traps(entry_id, docs)
    person_attributions = analyzer.compute_person_attribution(detail, docs, smoking_guns)
    evidence_verdict = analyzer.evaluate_evidence_verdict(detail, docs, smoking_guns, traps, person_attributions)
    evidence_verdict = het_engine.reconcile_verdict(ds, entry_id, evidence_verdict)

    for rel in detail["related_entries"]:
        rel["pbc_cached"] = rel["entry_id"] in cached_tx

    entry_pids = list(
        dict.fromkeys(
            pid
            for pid in (
                [detail["entry"].get("preparer_id"), detail["entry"].get("approver_id")]
                + [a.get("person_id") for a in person_attributions]
                + [p for d in analyzed_docs for p in (d.get("person_ids") or [])]
            )
            if isinstance(pid, str) and pid.startswith("p-")
        )
    )
    engine_context = het_engine.get_engine_for_entry(
        ds,
        entry_id,
        person_ids=entry_pids,
        memo=detail["entry"].get("memo", ""),
    )

    # Pull in any cross-referenced cached documents mentioned by smoking guns, verdict checks, or the 5-slot engine
    # (e.g., the personnel file whose home address matches a payee bank account's address) so the auditor can open them directly.
    cached_by_id = {d["document_id"]: d for d in all_cached}
    existing_doc_ids = {ad["document_id"] for ad in analyzed_docs}
    cross_refs: dict[str, str] = {}

    def _note_ref(did: str | None, reason: str) -> None:
        if did and did in cached_by_id and did not in existing_doc_ids and did not in cross_refs:
            cross_refs[did] = reason

    for sg in smoking_guns:
        _note_ref(sg.get("document_id"), sg.get("label") or "Referenced by smoking gun")
        lp = sg.get("linked_person")
        if isinstance(lp, dict):
            _note_ref(lp.get("source_doc"), f"Linked personnel record ({lp.get('name') or lp.get('person_id')})")
            lp_pid = lp.get("person_id")
            if lp_pid:
                for cd in all_cached:
                    if cd["filename"].startswith(f"personnel_file-{lp_pid}"):
                        _note_ref(cd["document_id"], f"Personnel file for {lp.get('name') or lp_pid}")

    for chk in (evidence_verdict or {}).get("checks") or []:
        _note_ref(chk.get("document_id"), chk.get("label") or "Referenced by verdict check")

    if engine_context and engine_context.get("ready"):
        for hyp in engine_context.get("hypotheses") or []:
            if hyp.get("status") == "dropped":
                continue
            for slot_key, sdet in (hyp.get("slot_details") or {}).items():
                for item in sdet.get("items") or []:
                    _note_ref(item.get("document_id"), f"Proof {slot_key}: {sdet.get('label') or item.get('kind')}")
            for veto in hyp.get("veto_details") or []:
                _note_ref(veto.get("document_id"), f"Exculpatory veto: {veto.get('kind')}")
        for col in engine_context.get("kg_collisions") or []:
            for did in col.get("documents") or []:
                _note_ref(did, f"Shared entity collision ({(col.get('key') or {}).get('label') or col.get('kind')})")

    for ref_did, ref_reason in cross_refs.items():
        cd = cached_by_id[ref_did]
        info = analyzer.analyze_document(cd)
        analyzed_docs.append(
            {
                "document_id": cd["document_id"],
                "filename": cd["filename"],
                "content_type": cd["content_type"],
                "bytes": cd.get("bytes"),
                "transaction_ids": cd.get("transaction_ids", []),
                "red_flags": info["red_flags"],
                "accounts": info["accounts"],
                "person_ids": info["person_ids"],
                "entry_ids": info["entry_ids"],
                "parsed": cd.get("parsed"),
                "cross_referenced": True,
                "cross_ref_reason": ref_reason,
            }
        )
        existing_doc_ids.add(ref_did)

    highlights_by_doc = analyzer.compute_document_highlights(
        detail,
        analyzed_docs,
        smoking_guns,
        traps,
        evidence_verdict,
        engine_context,
    )
    for ad in analyzed_docs:
        ad["highlights"] = highlights_by_doc.get(ad["document_id"], [])

    return {
        **detail,
        "pbc_cached": pbc_cached,
        "pbc_cost_if_fetched": 0 if pbc_cached else 1,
        "documents": analyzed_docs,
        "unavailable": unavailable,
        "smoking_guns": smoking_guns,
        "trap_warnings": traps,
        "person_attributions": person_attributions,
        "evidence_verdict": evidence_verdict,
        "engine_context": engine_context,
    }
