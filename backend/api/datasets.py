"""Dataset download and indexing, overview, statistics, the detector pipeline trace, and ranked leads."""
from __future__ import annotations

import time
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from backend import het_engine
from backend.api.common import LEADS_CACHE, get_client, get_leads, get_store, validate_dataset
from backend.auth import require_auditor
from backend.evidence_analyzer import EvidenceAnalyzer
from backend.forensic_engine import ForensicEngine
from backend.voi_ranker import apply_adaptive_voi_ranking

router = APIRouter(dependencies=[Depends(require_auditor)])


@router.post("/api/datasets/{dataset}/sync")
def sync_dataset(dataset: str, rebuild: bool = False) -> dict[str, Any]:
    """Download free ledger.csv.gz + records.zip and build DuckDB index (works live when Final releases!)."""
    ds = validate_dataset(dataset)
    store = get_store(ds)
    t0 = time.perf_counter()
    try:
        dl = store.ensure_downloaded()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to download dataset '{ds}': {exc}") from exc
    if rebuild:
        store.rebuild()
    else:
        store.connect()
    LEADS_CACHE.pop(ds, None)
    engine_ready = False
    try:
        engine_ready = het_engine.ensure_engine_db(ds, rebuild=rebuild)
    except Exception:
        engine_ready = False
    overview = store.get_company_overview()
    return {
        "sync": dl,
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "overview": overview,
        "engine_ready": engine_ready,
    }


@router.get("/api/datasets/{dataset}/overview")
def get_overview(dataset: str) -> dict[str, Any]:
    ds = validate_dataset(dataset)
    store = get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' is not downloaded yet. Click Sync to download.")
    client = get_client(ds)
    overview = store.get_company_overview()
    cached_tx = client.get_cached_tx_ids()
    cached_docs = client.get_all_cached_documents()
    analyzer = EvidenceAnalyzer(store, client)
    graph = analyzer.build_evidence_graph()

    usage = None
    accusations = None
    try:
        usage = client.get_usage()
    except Exception:
        pass
    try:
        accusations = client.list_accusations()
    except Exception:
        pass

    return {
        **overview,
        "cached_transactions": len(cached_tx),
        "cached_documents": len(cached_docs),
        "smoking_gun_count": len(graph["smoking_guns"]),
        "smoking_guns": graph["smoking_guns"],
        "shared_account_count": len(graph["shared_accounts"]),
        "usage": usage,
        "accusations_summary": {
            "total": len((accusations or {}).get("accusations", [])),
            "confirmed": sum(1 for a in (accusations or {}).get("accusations", []) if a.get("correct") is True),
            "wrong": sum(1 for a in (accusations or {}).get("accusations", []) if a.get("correct") is False),
        },
    }


@router.get("/api/datasets/{dataset}/statistics")
def get_ledger_statistics(dataset: str) -> dict[str, Any]:
    """Comprehensive zero-cost statistics computed directly over the initial CSV ledger."""
    ds = validate_dataset(dataset)
    store = get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' is not downloaded yet.")
    return store.get_ledger_statistics()


@router.get("/api/datasets/{dataset}/pipeline")
def get_pipeline_trace(dataset: str) -> dict[str, Any]:
    """Live per-detector telemetry showing how raw ledger lines reduce down to prioritized leads."""
    ds = validate_dataset(dataset)
    store = get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' is not downloaded yet.")

    engine = ForensicEngine(store)
    trace = engine.run_with_trace()

    # Also compute live Empirical-Bayes category posteriors (0 API calls)
    client = get_client(ds)
    cached_tx = client.get_cached_tx_ids()
    analyzer = EvidenceAnalyzer(store, client)
    graph = analyzer.build_evidence_graph()
    sg_by_tx: dict[str, list[dict[str, Any]]] = {}
    for sg in graph["smoking_guns"]:
        for tx in sg.get("transaction_ids", []):
            sg_by_tx.setdefault(tx, []).append(sg)

    verdict_by_tx: dict[str, dict[str, Any]] = {}
    all_cached = client.get_all_cached_documents()
    home_idx = analyzer._extract_personnel_home_addresses(all_cached)
    for tx_id in cached_tx:
        det = store.get_entry_detail(tx_id)
        if not det:
            continue
        tx_docs = client.get_documents_for_transactions([tx_id])
        tx_sgs = list(sg_by_tx.get(tx_id, []))
        tx_sgs.extend(analyzer._check_expense_receipt_delta(tx_id, tx_docs))
        tx_sgs.extend(analyzer._check_payee_address_mismatch(tx_id, tx_docs, home_idx))
        tx_traps = analyzer.evaluate_transaction_traps(tx_id, tx_docs)
        tx_attrs = analyzer.compute_person_attribution(det, tx_docs, tx_sgs)
        verdict_by_tx[tx_id] = het_engine.reconcile_verdict(
            ds, tx_id, analyzer.evaluate_evidence_verdict(det, tx_docs, tx_sgs, tx_traps, tx_attrs)
        )

    confirmed_tx_ids: set[str] = set()
    confirmed_person_ids: set[str] = set()
    accs: list[dict[str, Any]] = []
    try:
        accs = (client.list_accusations() or {}).get("accusations", [])
        for a in accs:
            if a.get("correct") is True and not a.get("withdrawn"):
                for tx in a.get("transaction_ids") or []:
                    confirmed_tx_ids.add(tx)
                if a.get("employee_id"):
                    confirmed_person_ids.add(str(a["employee_id"]).strip().lower())
    except Exception:
        pass

    voi_meta = apply_adaptive_voi_ranking(
        trace["leads"],
        verdict_by_tx=verdict_by_tx,
        confirmed_tx_ids=confirmed_tx_ids,
        confirmed_person_ids=confirmed_person_ids,
        accusations=accs,
    )

    return {
        "dataset": ds,
        "funnel": trace["funnel"],
        "source_counts": trace["source_counts"],
        "policy_thresholds": trace["policy_thresholds"],
        "detectors": trace["detectors"],
        "category_posteriors": voi_meta["category_posteriors"],
        "next_recommended_pull": voi_meta["next_recommended_pull"],
        "pending_leads_count": voi_meta["pending_leads_count"],
        "het_engine": het_engine.get_engine_summary(ds),
    }


@router.get("/api/datasets/{dataset}/leads")
def list_leads(
    dataset: str,
    category: str = Query("", description="Filter by category"),
    severity: str = Query("", description="Filter by severity"),
    q: str = Query("", description="Search text"),
    refresh: bool = False,
) -> dict[str, Any]:
    ds = validate_dataset(dataset)
    store = get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' not downloaded yet.")

    leads = get_leads(ds, refresh=refresh)
    client = get_client(ds)
    cached_tx = client.get_cached_tx_ids()
    analyzer = EvidenceAnalyzer(store, client)
    graph = analyzer.build_evidence_graph()

    sg_by_tx: dict[str, list[dict[str, Any]]] = {}
    for sg in graph["smoking_guns"]:
        for tx in sg.get("transaction_ids", []):
            sg_by_tx.setdefault(tx, []).append(sg)

    enriched = []
    categories: dict[str, int] = {}
    for lead in leads:
        cat = lead["category"]
        categories[cat] = categories.get(cat, 0) + 1
        if category and cat != category:
            continue
        if severity and lead["severity"] != severity:
            continue
        if q and q.lower() not in (lead["title"] + " " + lead["description"]).lower():
            continue

        rec_ids = lead.get("recommended_pbc_ids", [])
        all_ids = lead.get("all_transaction_ids", [])
        cached_rec = [tx for tx in rec_ids if tx in cached_tx]
        uncached_rec = [tx for tx in rec_ids if tx not in cached_tx]
        cached_any = [tx for tx in all_ids if tx in cached_tx]
        lead_sgs = []
        seen = set()
        for tx in set(rec_ids + all_ids):
            for sg in sg_by_tx.get(tx, []):
                if sg["label"] not in seen:
                    seen.add(sg["label"])
                    lead_sgs.append({"code": sg["code"], "label": sg["label"]})

        proof = het_engine.match_lead_proof(ds, lead)
        enriched.append(
            {
                **lead,
                "cached_rec_count": len(cached_rec),
                "uncached_rec_cost": len(uncached_rec),
                "cached_total_count": len(cached_any),
                "cached_entry_ids": list(dict.fromkeys(cached_rec + cached_any)),
                "smoking_guns": lead_sgs,
                "engine_proof": proof,
                # proof entries whose documents are held: "Inspect proof" opens one of these, 0 units
                "proof_entries_held": [e for e in (proof or {}).get("entry_numbers", []) if e in cached_tx],
            }
        )

    # Adaptive Active-Feature-Acquisition (Empirical-Bayes VoI) enrichment over already-cached bundles (0 API calls!)
    verdict_by_tx: dict[str, dict[str, Any]] = {}
    all_cached = client.get_all_cached_documents()
    home_idx = analyzer._extract_personnel_home_addresses(all_cached)
    for tx_id in cached_tx:
        det = store.get_entry_detail(tx_id)
        if not det:
            continue
        tx_docs = client.get_documents_for_transactions([tx_id])
        tx_sgs = list(sg_by_tx.get(tx_id, []))
        tx_sgs.extend(analyzer._check_expense_receipt_delta(tx_id, tx_docs))
        tx_sgs.extend(analyzer._check_payee_address_mismatch(tx_id, tx_docs, home_idx))
        tx_traps = analyzer.evaluate_transaction_traps(tx_id, tx_docs)
        tx_attrs = analyzer.compute_person_attribution(det, tx_docs, tx_sgs)
        verdict_by_tx[tx_id] = het_engine.reconcile_verdict(
            ds, tx_id, analyzer.evaluate_evidence_verdict(det, tx_docs, tx_sgs, tx_traps, tx_attrs)
        )

    confirmed_tx_ids: set[str] = set()
    confirmed_person_ids: set[str] = set()
    accs: list[dict[str, Any]] = []
    try:
        accs = (client.list_accusations() or {}).get("accusations", [])
        for a in accs:
            if a.get("correct") is True and not a.get("withdrawn"):
                for tx in a.get("transaction_ids") or []:
                    confirmed_tx_ids.add(tx)
                if a.get("employee_id"):
                    confirmed_person_ids.add(str(a["employee_id"]).strip().lower())
    except Exception:
        pass

    voi_meta = apply_adaptive_voi_ranking(
        enriched,
        verdict_by_tx=verdict_by_tx,
        confirmed_tx_ids=confirmed_tx_ids,
        confirmed_person_ids=confirmed_person_ids,
        accusations=accs,
    )

    return {
        "dataset": ds,
        "total": len(enriched),
        "categories": categories,
        "leads": enriched,
        **voi_meta,
    }
