"""Human-in-the-loop autopilot: proposes or takes the next document request, never files by itself."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from backend import het_engine
from backend.api.accusations import accusation_gate
from backend.api.common import get_client, get_store, validate_dataset
from backend.api.datasets import list_leads
from backend.api.schemas import AutopilotStepBody
from backend.auth import require_auditor
from backend.dataset_loader import DatasetStore
from backend.evidence_analyzer import EvidenceAnalyzer
from backend.pbc_client import AuditClueClient, PBCClientError

router = APIRouter(dependencies=[Depends(require_auditor)])


# Team decision (29 Nov): a person clicks to file every accusation, on practice and on the Final. Autopilot may fetch
# documents and clear look-alikes on its own, then stops at "ready for your approval". If this is ever switched on,
# automatic filing still goes through accusation_gate, the same check as a manual filing.
AUTOPILOT_MAY_FILE = False


def _extract_entity_label(lead: dict[str, Any]) -> str:
    ent = lead.get("involved_entities") or {}
    for key in ("name", "supplier", "payee", "doc_num", "preparer"):
        val = ent.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    if ent.get("employee_no"):
        return f"Employee #{ent['employee_no']}"
    title = str(lead.get("title") or "")
    return title.split(":", 1)[-1].split("(", 1)[0].strip() or "Unnamed Lead"


def _build_document_evidence_chain(
    store: DatasetStore,
    lead: dict[str, Any],
    entry_id: str,
    already_retrieved: bool,
) -> list[dict[str, str]]:
    ent_name = _extract_entity_label(lead)
    disc = lead.get("declared_disclosure") or []
    det_detail = store.get_entry_detail(entry_id) if entry_id else None
    doa = (det_detail or {}).get("doa_check") or {}

    policy_note = (
        f"Disclosure caution: {disc[0]['employee_raw']} declared {disc[0]['supplier_name']} ({disc[0]['nature']})."
        if disc
        else "No related-party disclosure on file in disclosures/all.csv."
    )
    if doa.get("self_approved"):
        if doa.get("active_delegations"):
            policy_note += " Self-approved during an active delegation window."
        else:
            policy_note += " Self-approved outside any active delegation window."

    return [
        {
            "step": "1. Ledger Signal",
            "detail": str(lead.get("description") or lead.get("title") or ""),
        },
        {
            "step": "2. Free Policy & Control Check (0 units)",
            "detail": policy_note,
        },
        {
            "step": "3. 1-Unit VoI Selection",
            "detail": (
                f"Selected {entry_id} for {ent_name} ({lead.get('voi_reason') or 'highest expected information gain'}). "
                + ("Documents are already retrieved (0 new units)." if already_retrieved else "Requesting 1 metered unit returns all linked entity/approval records.")
            ),
        },
    ]


def _build_accusation_proposal(
    store: DatasetStore,
    client: AuditClueClient,
    analyzer: EvidenceAnalyzer,
    lead: dict[str, Any] | None,
    entry_id: str,
    detail: dict[str, Any],
    tx_docs: list[dict[str, Any]],
    tx_sgs: list[dict[str, Any]],
    tx_attrs: list[dict[str, Any]],
    verdict: dict[str, Any],
    *,
    require_multi_doc: bool = True,
) -> dict[str, Any] | None:
    suspects = [a for a in tx_attrs if a.get("classification") in ("strong_suspect", "suspect")]
    if not suspects:
        return None
    suspect = suspects[0]
    innocent_staff = [a for a in tx_attrs if a.get("classification") == "keyer_only"]

    # Gather proving documents (smoking-gun docs + flagged docs + core entity docs, max 15)
    proving_doc_ids: list[str] = []
    seen_d: set[str] = set()
    for sg in tx_sgs:
        did = sg.get("document_id")
        if did and did not in seen_d:
            seen_d.add(did)
            proving_doc_ids.append(did)
    for d in tx_docs:
        if d.get("red_flags") and d["document_id"] not in seen_d:
            seen_d.add(d["document_id"])
            proving_doc_ids.append(d["document_id"])
    for d in tx_docs:
        if len(proving_doc_ids) >= 8:
            break
        if d["document_id"] not in seen_d:
            seen_d.add(d["document_id"])
            proving_doc_ids.append(d["document_id"])
    proving_doc_ids = proving_doc_ids[:15]

    doc_map = {d["document_id"]: d for d in tx_docs}
    cited_documents = [
        {
            "document_id": did,
            "filename": doc_map[did]["filename"],
            "content_type": doc_map[did].get("content_type", ""),
        }
        for did in proving_doc_ids
        if did in doc_map
    ]

    # Collect cluster transaction IDs (prioritizing the inspected entry + lead cluster)
    tx_ids = list(dict.fromkeys([entry_id] + ((lead or {}).get("all_transaction_ids") or [])))[:50]
    draft = analyzer.draft_accusation_reasoning(
        person_id=suspect["person_id"],
        transaction_ids=tx_ids,
        document_ids=proving_doc_ids,
    )
    reasoning = draft.get("reasoning", "")
    if innocent_staff:
        reasoning += (
            "\n\nOthers reviewed and ruled out as innocent:\n"
            + "\n".join(
                f"- {p['name']} ({p['person_id']}): Routine execution role with no personal financial benefit."
                for p in innocent_staff[:4]
            )
        )

    has_disclosure = bool((lead or {}).get("declared_disclosure"))
    safety = analyzer.evaluate_accusation_safety(
        person_id=suspect["person_id"],
        transaction_ids=tx_ids,
        document_ids=proving_doc_ids,
        require_multi_doc=require_multi_doc,
    )
    engine_ver = het_engine.verify_accusation_with_engine(store.dataset, suspect["person_id"], tx_ids)
    # Fail closed: an engine that is missing, has no case on these entries, or has not proven all five slots never
    # allows an automatic filing (before, "unavailable" counted as allowed, so a cold Final could auto-file blind).
    engine_allows_auto = engine_ver.get("status") == "accusable"
    if not engine_allows_auto:
        safety.setdefault("blockers", []).append(
            f"5-slot proof engine: {engine_ver.get('summary') or engine_ver.get('status') or 'not verified'}"
        )
    auto_ok = (
        safety["can_auto_accuse"]
        and engine_allows_auto
        and engine_ver.get("status") != "vetoed"
        and not has_disclosure
        and len(tx_ids) >= 1
        and len(proving_doc_ids) >= 1
        and len(reasoning.strip()) >= 50
    )

    fail_checks = [c for c in (verdict.get("checks") or []) if c.get("status") == "fail"]
    evidence_chain = [
        {
            "step": "1. Ledger Anomaly",
            "detail": (lead or {}).get("description") or f"Flagged entry {entry_id} ({detail['entry']['memo']}).",
        },
        {
            "step": "2. Cross-Document Proof",
            "detail": "; ".join(f"{c['label']}: {c['detail']}" for c in fail_checks[:3]) or verdict.get("summary", ""),
        },
        {
            "step": "3. Person Attribution (Benefit + Knowledge)",
            "detail": (
                f"{suspect['name']} ({suspect['person_id']}, {suspect['title']}) classified as {suspect['classification_label']} "
                f"across {suspect.get('independent_doc_types', 0)} independent document type(s)."
                + (
                    f" Ruled out as innocent keyer(s): {', '.join(p['name'] for p in innocent_staff[:3])}."
                    if innocent_staff
                    else ""
                )
            ),
        },
    ]

    return {
        "lead_id": (lead or {}).get("lead_id"),
        "entity_name": _extract_entity_label(lead) if lead else detail["entry"]["memo"],
        "category": (lead or {}).get("category", "manual"),
        "entry_id": entry_id,
        "suspect": {
            "person_id": suspect["person_id"],
            "employee_no": suspect.get("employee_no") or draft.get("employee_id") or "",
            "name": suspect["name"],
            "title": suspect.get("title", ""),
            "department": suspect.get("department", ""),
            "classification": suspect.get("classification"),
            "classification_label": suspect.get("classification_label"),
            "independent_doc_types": suspect.get("independent_doc_types", 0),
            "benefit": suspect.get("benefit", []),
            "knowledge": suspect.get("knowledge", []),
        },
        "innocent_staff": [
            {
                "person_id": p["person_id"],
                "name": p["name"],
                "title": p.get("title", ""),
                "classification_label": p.get("classification_label", "Keyer Only"),
            }
            for p in innocent_staff
        ],
        "transaction_ids": tx_ids,
        "document_ids": proving_doc_ids,
        "cited_documents": cited_documents,
        "total_amount": draft.get("total_amount", detail["entry"]["total_debit"]),
        "draft_reasoning": reasoning.strip(),
        "evidence_chain": evidence_chain,
        "checks": verdict.get("checks", []),
        "auto_accuse_eligible": auto_ok,
        "auto_accuse_reason": (
            "Passed Factual-Contradiction + Strong Suspect + multi-document safety gate."
            if auto_ok
            else "; ".join(safety["blockers"] or safety["warnings"])
            or "Requires human review before filing."
        ),
        "safety_check": safety,
    }


def _accused_index(client: Any) -> tuple[set[str], set[str], set[str]]:
    """Who is already accused, for the assisted/autopilot pickers (prior API runs and local cache alike).

    Returns (every accused person, people whose accusation still stands, entries those standing accusations cite).
    Keys are lower-cased person ids, employee numbers and names. Withdrawn accusations are ignored. An accusation
    graded wrong (correct: false) blocks re-accusing that person, but its people and entries stay open for
    investigation: the real culprit is often on the same entries as the innocent who was named.
    """
    every: set[str] = set()
    standing: set[str] = set()
    standing_txs: set[str] = set()
    try:
        accs = (client.list_accusations() or {}).get("accusations", [])
    except Exception:
        accs = []
    for a in accs:
        if a.get("withdrawn"):
            continue
        keys = {str(a.get(k) or "").strip().lower() for k in ("person_id", "employee_id", "name")} - {""}
        every |= keys
        if a.get("correct") is False:
            continue
        standing |= keys
        standing_txs |= {str(tx).strip() for tx in a.get("transaction_ids") or []}
    return every, standing, standing_txs


def _lead_targets_accused(lead: dict[str, Any], people: set[str], txs: set[str]) -> bool:
    """True when the lead is about someone whose accusation stands, so spending another unit on it is wasted."""
    if lead.get("resolution_status") in ("confirmed_culprit", "filed_standing") or lead.get("matched_accusation"):
        return True
    ent = lead.get("involved_entities") or {}
    if any(str(ent.get(k) or "").strip().lower() in people for k in ("person_id", "employee_no", "name", "preparer") if ent.get(k)):
        return True
    pool_tx = (lead.get("recommended_pbc_ids") or []) + (lead.get("all_transaction_ids") or [])
    return any(str(tx).strip() in txs for tx in pool_tx)


def _probe_document(store: Any, probe: dict[str, Any]) -> dict[str, Any]:
    """A benefit probe in the shape of the next-document proposal (lead_id names the engine case, not a lead)."""
    eid = probe["entry_id"]
    det = store.get_entry_detail(eid) or {}
    entry = det.get("entry") or {}
    party = probe.get("party") or ""
    return {
        "lead_id": f"engine-case-{probe['hypothesis_id']}",
        "entity_name": f"Benefit check: {probe['person_name']}" + (f" x {party}" if party else ""),
        "category": "benefit_check",
        "score": round(100 * float(probe.get("probability") or 0), 1),
        "voi_score": 100.0,
        "voi_reason": "Closes an open case: only the proof that the money reached this person is missing.",
        "materiality": float(entry.get("total_debit") or 0),
        "entry_id": eid,
        "posting_date": entry.get("posting_date", ""),
        "source": entry.get("source", ""),
        "doc_num": entry.get("doc_num", ""),
        "memo": entry.get("memo", ""),
        "preparer": entry.get("preparer", ""),
        "approver": entry.get("approver", ""),
        "total_debit": float(entry.get("total_debit") or 0),
        "lines": [
            {
                "account": l.get("account_clean") or l.get("account") or "",
                "debit": round(float(l.get("debit") or 0), 2),
                "credit": round(float(l.get("credit") or 0), 2),
            }
            for l in (det.get("lines") or [])[:8]
        ],
        "already_retrieved": False,
        "cost_units": 1,
        "has_disclosure": False,
        "evidence_chain": [
            {"step": "1. Open case", "detail": f"{probe['person_name']} ({probe['person_id']}), "
                                               f"{probe.get('act')}{(' / ' + party) if party else ''}: act and "
                                               f"contradiction on file (engine case #{probe['hypothesis_id']})."},
            {"step": "2. Missing proof", "detail": "Nothing on file shows the money reached this person."},
            {"step": "3. This request (1 unit)", "detail": probe["reason"]},
        ],
    }


@router.get("/api/datasets/{dataset}/autopilot/proposal")
def get_autopilot_proposal(
    dataset: str,
    exclude: str = Query("", description="Comma-separated lead_ids to skip (user-cleared)"),
) -> dict[str, Any]:
    """Return the next proposed 1-unit document request with its evidence chain + any ready accusation proposals (0 units)."""
    ds = validate_dataset(dataset)
    store = get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' not downloaded yet.")

    excluded = {x.strip() for x in exclude.split(",") if x.strip()}
    leads_resp = list_leads(ds, category="", severity="", q="", refresh=False)
    leads = leads_resp["leads"]
    client = get_client(ds)
    analyzer = EvidenceAnalyzer(store, client)
    cached_tx = client.get_cached_tx_ids()
    graph = analyzer.build_evidence_graph()
    sg_by_tx: dict[str, list[dict[str, Any]]] = {}
    for sg in graph["smoking_guns"]:
        for tx in sg.get("transaction_ids", []):
            sg_by_tx.setdefault(tx, []).append(sg)
    home_idx = analyzer._extract_personnel_home_addresses(client.get_all_cached_documents())

    # Never propose another document or a duplicate accusation for someone whose accusation already stands.
    accused_keys, standing_keys, standing_txs = _accused_index(client)

    # 1. Build pending accusation proposals from smoking_gun_ready leads (0 extra units!)
    pending_accusations: list[dict[str, Any]] = []
    seen_suspects: set[str] = set()
    for lead in leads:
        if lead["lead_id"] in excluded or _lead_targets_accused(lead, standing_keys, standing_txs):
            continue
        if lead.get("declared_disclosure"):
            continue
        if lead.get("resolution_status") != "smoking_gun_ready":
            continue
        pool = list(dict.fromkeys((lead.get("recommended_pbc_ids") or []) + (lead.get("all_transaction_ids") or [])))
        pulled_tx = next((tx for tx in pool if tx in cached_tx), None)
        if not pulled_tx:
            continue
        det = store.get_entry_detail(pulled_tx)
        if not det:
            continue
        tx_docs = client.get_documents_for_transactions([pulled_tx])
        tx_sgs = list(sg_by_tx.get(pulled_tx, []))
        tx_sgs.extend(analyzer._check_expense_receipt_delta(pulled_tx, tx_docs))
        tx_sgs.extend(analyzer._check_payee_address_mismatch(pulled_tx, tx_docs, home_idx))
        tx_traps = analyzer.evaluate_transaction_traps(pulled_tx, tx_docs)
        tx_attrs = analyzer.compute_person_attribution(det, tx_docs, tx_sgs)
        verdict = het_engine.reconcile_verdict(
            ds, pulled_tx, analyzer.evaluate_evidence_verdict(det, tx_docs, tx_sgs, tx_traps, tx_attrs)
        )
        prop = _build_accusation_proposal(
            store, client, analyzer, lead, pulled_tx, det, tx_docs, tx_sgs, tx_attrs, verdict
        )
        if prop:
            # Never propose a filing the proof engine has vetoed on this entry (an innocent explanation was found).
            cases = het_engine.engine_cases_on_entry(ds, pulled_tx, prop["suspect"].get("person_id"))
            if any(c.get("status") == "vetoed" for c in cases) and not any(
                c.get("status") in ("accusable", "accused") for c in cases
            ):
                continue
            s_pid = str(prop["suspect"].get("person_id") or "").strip().lower()
            s_emp = str(prop["suspect"].get("employee_no") or "").strip().lower()
            s_name = str(prop["suspect"].get("name") or "").strip().lower()
            if (s_pid in accused_keys) or (s_emp in accused_keys) or (s_name in accused_keys):
                continue
            if prop["suspect"]["person_id"] not in seen_suspects:
                seen_suspects.add(prop["suspect"]["person_id"])
                pending_accusations.append(prop)
        if len(pending_accusations) >= 5:
            break

    # 2. Next recommended 1-unit document pull (excluding cleared AND already-accused people)
    pending_leads = [
        l
        for l in leads
        if l.get("resolution_status") == "pending"
        and l["lead_id"] not in excluded
        and not _lead_targets_accused(l, standing_keys, standing_txs)
        and not l.get("proof_complete")
        and (l.get("recommended_pbc_ids") or l.get("all_transaction_ids"))
    ]
    pending_leads.sort(
        key=lambda l: (-float(l.get("voi_score") or 0), -float(l.get("score") or 0), -float(l.get("materiality") or 0))
    )

    next_doc = None
    # A case one benefit proof short of accusable comes before any new lead (0 API calls to find it).
    try:
        probes = het_engine.benefit_probe_candidates(ds, skip_people=accused_keys, cached_tx=cached_tx, limit=1)
    except Exception:  # noqa: BLE001 - the engine is optional; the lead queue still works without it
        probes = []
    if probes:
        next_doc = _probe_document(store, probes[0])
    elif pending_leads:
        top = pending_leads[0]
        eid = (top.get("recommended_pbc_ids") or top.get("all_transaction_ids"))[0]
        already_retrieved = eid in cached_tx
        det = store.get_entry_detail(eid)
        entry = (det or {}).get("entry") or {}
        doa = (det or {}).get("doa_check") or {}
        raw_lines = (det or {}).get("lines") or []
        next_doc = {
            "lead_id": top["lead_id"],
            "entity_name": _extract_entity_label(top),
            "category": top["category"],
            "score": top["score"],
            "voi_score": top.get("voi_score", top["score"]),
            "voi_reason": top.get("voi_reason", ""),
            "materiality": top.get("materiality", 0),
            "entry_id": eid,
            "posting_date": entry.get("posting_date", ""),
            "source": entry.get("source", ""),
            "doc_num": entry.get("doc_num", ""),
            "memo": entry.get("memo", ""),
            "preparer": entry.get("preparer", ""),
            "approver": entry.get("approver", ""),
            "total_debit": entry.get("total_debit", top.get("materiality", 0)),
            "lines": [
                {
                    "account": l.get("account_clean") or l.get("account") or "",
                    "debit": round(float(l.get("debit") or 0), 2),
                    "credit": round(float(l.get("credit") or 0), 2),
                }
                for l in raw_lines[:8]
            ],
            "doa_check": {
                "self_approved": bool(doa.get("self_approved")),
                "over_limit": bool(doa.get("over_limit")),
                "approver_limit": doa.get("approver_limit"),
            },
            "already_retrieved": already_retrieved,
            "cost_units": 0 if already_retrieved else 1,
            "has_disclosure": bool(top.get("declared_disclosure")),
            "evidence_chain": _build_document_evidence_chain(store, top, eid, already_retrieved),
        }

    return {
        "dataset": ds,
        "pending_leads_count": len(pending_leads),
        "pending_accusations": pending_accusations,
        "next_document": next_doc,
    }


@router.post("/api/datasets/{dataset}/autopilot/step")
def run_autopilot_step(dataset: str, body: AutopilotStepBody) -> dict[str, Any]:
    """Execute one surgical 1-unit PBC step: load documents, evaluate verdict, and optionally auto-file accusation."""
    ds = validate_dataset(dataset)
    store = get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' not downloaded yet.")

    client = get_client(ds)
    leads_resp = list_leads(ds, category="", severity="", q="", refresh=False)
    leads = leads_resp["leads"]
    excluded = set(body.exclude_lead_ids or [])

    target_lead: dict[str, Any] | None = None
    target_entry_id = body.entry_id

    # Never pick a lead about someone whose accusation already stands.
    every_keys_step, standing_keys_step, standing_txs_step = _accused_index(client)

    if body.lead_id:
        target_lead = next((l for l in leads if l["lead_id"] == body.lead_id), None)

    # Benefit probe first: a case missing only "the money reached them" is closed by the person's own record.
    probe: dict[str, Any] | None = None
    if not target_lead:
        try:
            probes = het_engine.benefit_probe_candidates(
                ds, skip_people=every_keys_step, cached_tx=client.get_cached_tx_ids(), limit=10
            )
        except Exception:  # noqa: BLE001
            probes = []
        if target_entry_id:
            probe = next((p for p in probes if p["entry_id"] == target_entry_id), None)
        elif probes:
            probe = probes[0]
            target_entry_id = probe["entry_id"]

    if not target_lead and not target_entry_id:
        pending = [
            l
            for l in leads
            if l.get("resolution_status") == "pending"
            and l["lead_id"] not in excluded
            and not _lead_targets_accused(l, standing_keys_step, standing_txs_step)
            and not l.get("proof_complete")
            and (l.get("recommended_pbc_ids") or l.get("all_transaction_ids"))
        ]
        pending.sort(
            key=lambda l: (
                -float(l.get("voi_score") or 0),
                -float(l.get("score") or 0),
                -float(l.get("materiality") or 0),
            )
        )
        if not pending:
            return {
                "done": True,
                "outcome": "no_more_leads",
                "metered_units_spent": 0,
                "message": "No pending leads remain to request.",
            }
        target_lead = pending[0]

    if not target_entry_id and target_lead:
        pool = (target_lead.get("recommended_pbc_ids") or []) + (target_lead.get("all_transaction_ids") or [])
        if not pool:
            raise HTTPException(status_code=400, detail="Selected lead has no ledger entries to request.")
        target_entry_id = pool[0]

    if target_entry_id is None:
        raise AssertionError

    # 1. Fetch 1-unit PBC bundle (cache-first)
    try:
        pbc_res = client.request_pbc([target_entry_id], download_docs=True)
    except PBCClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.payload) from exc

    if pbc_res.get("fetched_from_api"):
        try:
            het_engine.refresh_after_pbc(ds)
        except Exception:
            pass

    # 2. Analyze the newly retrieved documents
    analyzer = EvidenceAnalyzer(store, client)
    det = store.get_entry_detail(target_entry_id)
    if not det:
        raise HTTPException(status_code=404, detail=f"Entry '{target_entry_id}' not found in ledger.")

    graph = analyzer.build_evidence_graph()
    tx_docs = client.get_documents_for_transactions([target_entry_id])
    tx_sgs = [sg for sg in graph["smoking_guns"] if target_entry_id in sg.get("transaction_ids", [])]
    home_idx = analyzer._extract_personnel_home_addresses(client.get_all_cached_documents())
    tx_sgs.extend(analyzer._check_expense_receipt_delta(target_entry_id, tx_docs))
    tx_sgs.extend(analyzer._check_payee_address_mismatch(target_entry_id, tx_docs, home_idx))
    tx_traps = analyzer.evaluate_transaction_traps(target_entry_id, tx_docs)
    tx_attrs = analyzer.compute_person_attribution(det, tx_docs, tx_sgs)
    verdict = het_engine.reconcile_verdict(
        ds, target_entry_id, analyzer.evaluate_evidence_verdict(det, tx_docs, tx_sgs, tx_traps, tx_attrs)
    )

    entity_name = _extract_entity_label(target_lead) if target_lead else det["entry"]["memo"]
    units_spent = int(pbc_res.get("metered_units_spent_now") or 0)

    # 3. Determine outcome based on evidence verdict + autonomy mode
    proposal = None
    accusation_result = None
    outcome = "needs_review"

    if probe:
        # The person's own payroll or claim is not the suspicious entry: its verdict says nothing about the case.
        ready = None
        try:
            ready = het_engine.person_case_ready(ds, probe["person_id"])
        except Exception:  # noqa: BLE001
            ready = None
        party = probe.get("party") or ""
        msg = (
            f"Benefit check on {probe['person_name']}: "
            + (
                f"case #{ready['id']} is now complete in the engine (all five proof boxes). Review it and file."
                if ready
                else "no link found between their own record and where the money went; the case stays open."
            )
        )
        return {
            "done": False,
            "outcome": "needs_review",
            "lead_id": None,
            "entity_name": f"Benefit check: {probe['person_name']}" + (f" x {party}" if party else ""),
            "category": "benefit_check",
            "entry_id": target_entry_id,
            "metered_units_spent": units_spent,
            "documents_count": len(tx_docs),
            "message": msg,
            "verdict": verdict,
            "proposal": None,
            "accusation_result": None,
            "engine_case_ready": bool(ready),
            "benefit_probe": {**probe, "case_ready_id": ready["id"] if ready else None},
        }

    if verdict.get("status") == "likely_not_fraud":
        outcome = "cleared_innocent"
    elif verdict.get("status") == "fraud_indicated":
        proposal = _build_accusation_proposal(
            store,
            client,
            analyzer,
            target_lead,
            target_entry_id,
            det,
            tx_docs,
            tx_sgs,
            tx_attrs,
            verdict,
            require_multi_doc=body.require_multi_doc,
        )
        outcome = "proposal_ready" if proposal else "needs_review"

        # Autopilot never sends an accusation by itself (AUTOPILOT_MAY_FILE): the proposal waits for a person's click.
        # If filing is ever switched on, it must pass the same server gate as a manual filing.
        if body.mode == "autonomous" and body.auto_submit_accusation and proposal and proposal.get("auto_accuse_eligible"):
            if not AUTOPILOT_MAY_FILE:
                proposal["filing_note"] = "Ready for your approval: autopilot never files an accusation by itself."
            else:
                gate = accusation_gate(
                    ds,
                    proposal["suspect"]["name"],
                    proposal["suspect"].get("employee_no") or proposal["suspect"]["person_id"],
                    proposal["transaction_ids"],
                    proposal["document_ids"],
                )
                if not gate["allowed"]:
                    accusation_result = {"error": "server gate: " + ("; ".join(gate["blockers"][:3]) or gate["message"])}
                else:
                    try:
                        accusation_result = client.accuse(
                            name=proposal["suspect"]["name"],
                            employee_id=proposal["suspect"].get("employee_no") or proposal["suspect"]["person_id"],
                            transaction_ids=proposal["transaction_ids"],
                            document_ids=proposal["document_ids"],
                            reasoning=proposal["draft_reasoning"],
                        )
                        outcome = "auto_accused"
                    except PBCClientError as exc:
                        accusation_result = {"error": str(exc.payload)}

    return {
        "done": False,
        "outcome": outcome,
        "lead_id": target_lead["lead_id"] if target_lead else None,
        "entity_name": entity_name,
        "category": target_lead["category"] if target_lead else det["entry"]["source"],
        "entry_id": target_entry_id,
        "metered_units_spent": units_spent,
        "documents_count": len(tx_docs),
        "verdict": verdict,
        "proposal": proposal,
        "accusation_result": accusation_result,
    }
