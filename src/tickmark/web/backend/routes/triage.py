"""Triage Board routes: 0-unit ingestion health, noise funnel, ranked leads, Auto-Cleared Look-Alikes."""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter

from tickmark.analytics.graph import detect_graph_collisions
from tickmark.config import DatasetName, get_settings
from tickmark.web.backend.deps import get_duck, get_sqlite

router = APIRouter(prefix="/api/ui/{dataset}", tags=["triage"])


@router.get("/summary")
def get_summary(dataset: DatasetName) -> dict[str, Any]:
    settings = get_settings()
    db = get_duck(dataset)
    sqlite = get_sqlite(dataset)

    ingest_row = db.fetchone_dict("SELECT val_json FROM baseline_meta WHERE key = 'ingest_report'") if db.table_exists("baseline_meta") else None
    base_row = db.fetchone_dict("SELECT val_json FROM baseline_meta WHERE key = 'company_baseline'") if db.table_exists("baseline_meta") else None
    ingest_report = json.loads(ingest_row["val_json"]) if ingest_row else {}
    baseline = json.loads(base_row["val_json"]) if base_row else {}

    funnel = {"total_entries": 0, "neutralized_entries": 0, "raw_signals": 0, "total_clusters": 0, "fdr_clusters": 0, "lookalike_groups": 0}
    if db.table_exists("ledger_entries"):
        le = db.fetchone_dict("SELECT COUNT(*) AS tot, SUM(CASE WHEN is_neutralized THEN 1 ELSE 0 END) AS neut FROM ledger_entries")
        funnel["total_entries"] = int(le["tot"])
        funnel["neutralized_entries"] = int(le["neut"])
    if db.table_exists("raw_signals"):
        funnel["raw_signals"] = int(db.fetchone_dict("SELECT COUNT(*) AS n FROM raw_signals")["n"])
    if db.table_exists("lead_clusters"):
        lc = db.fetchone_dict("SELECT COUNT(*) AS tot, SUM(CASE WHEN bh_q <= 0.10 THEN 1 ELSE 0 END) AS sig FROM lead_clusters")
        funnel["total_clusters"] = int(lc["tot"])
        funnel["fdr_clusters"] = int(lc["sig"] or 0)
    if db.table_exists("auto_cleared_lookalikes"):
        funnel["lookalike_groups"] = int(db.fetchone_dict("SELECT COUNT(*) AS n FROM auto_cleared_lookalikes")["n"])

    meta = sqlite.get_dataset_meta(dataset)
    server_usage = json.loads(meta["last_usage_json"]) if meta.get("last_usage_json") else None
    cases = sqlite.list_cases(dataset)
    accusations = sqlite.list_accusations(dataset)
    submitted_acc = [a for a in accusations if a["status"] == "submitted"]

    return {
        "dataset": dataset,
        "ingest_report": ingest_report,
        "baseline": baseline,
        "funnel": funnel,
        "budget": {
            "metered_units": sqlite.count_metered_units_spent(dataset),
            "budget_cap": settings.max_units_for_dataset(dataset),
            "max_units_per_lead": settings.max_units_per_lead,
            "cache_hits_saved": sqlite.get_cache_hits_saved(dataset),
            "server_usage": server_usage,
        },
        "progress": {
            "cases_total": len(cases),
            "cases_ready": sum(1 for c in cases if c["status"] == "ready_for_review"),
            "cases_accused": sum(1 for c in cases if c["status"] == "accused"),
            "cases_cleared": sum(1 for c in cases if c["status"] == "cleared"),
            "accusations_submitted": len(submitted_acc),
            "accusations_correct": sum(1 for a in submitted_acc if a.get("correct") == 1),
            "accusations_wrong": sum(1 for a in submitted_acc if a.get("correct") == 0),
        },
        "gemini_configured": bool(settings.effective_gemini_api_key),
    }


@router.get("/leads")
def list_leads(dataset: DatasetName, limit: int = 100) -> dict[str, Any]:
    db = get_duck(dataset)
    sqlite = get_sqlite(dataset)
    if not db.table_exists("lead_clusters"):
        return {"leads": []}

    leads = db.fetchall_dicts(
        "SELECT * FROM lead_clusters ORDER BY priority_score DESC, dollar_exposure DESC LIMIT ?",
        [limit],
    )
    cases_by_lead = {c["lead_id"]: c for c in sqlite.list_cases(dataset)}
    pbc_reqs = sqlite.list_pbc_requests(dataset)
    probed_tx_set = {r["transaction_id"] for r in pbc_reqs if r["state"] == "ready"}

    enriched = []
    for ld in leads:
        c = cases_by_lead.get(ld["lead_id"])
        top_entries = json.loads(ld["top_entries_json"] or "[]")
        enriched.append(
            {
                "lead_id": ld["lead_id"],
                "case_id": c["case_id"] if c else f"case-{dataset}-{ld['lead_id']}",
                "scheme_family": ld["scheme_family"],
                "detector_ids": list(ld["detector_ids"]),
                "entity_type": ld["entity_type"],
                "entity_id": ld["entity_id"],
                "entity_label": ld["entity_label"],
                "signal_count": int(ld["signal_count"]),
                "cct_p": float(ld["cct_p"]),
                "bh_q": float(ld["bh_q"]),
                "priority_score": float(ld["priority_score"]),
                "dollar_exposure": float(ld["dollar_exposure"]),
                "first_probe_tx": ld["first_probe_tx"],
                "first_probe_cached": ld["first_probe_tx"] in probed_tx_set,
                "summaries": json.loads(ld["summaries_json"] or "[]"),
                "entry_count": len(top_entries),
                "case_status": c["status"] if c else "unprobed",
                "evidence_tier": c["evidence_tier"] if c else "UNSCORED",
                "posterior_prob": c["posterior_prob"] if c else None,
                "units_spent": c["units_spent"] if c else sqlite.count_lead_units_spent(dataset, ld["lead_id"]),
                "suspect_name": c["suspect_name"] if c else None,
                "suspect_person_id": c["suspect_person_id"] if c else None,
            }
        )
    return {"leads": enriched}


@router.get("/cleared")
def list_auto_cleared(dataset: DatasetName) -> dict[str, Any]:
    db = get_duck(dataset)
    if not db.table_exists("auto_cleared_lookalikes"):
        return {"items": [], "categories": []}
    items = db.fetchall_dicts(
        """
        SELECT clear_id, category, entity_id, entity_name, entry_count,
               CAST(dollar_amount AS DOUBLE) AS dollar_amount,
               sample_entries, reason, evidence_path
        FROM auto_cleared_lookalikes
        ORDER BY category, dollar_amount DESC
        """
    )
    cats = db.fetchall_dicts(
        "SELECT category, COUNT(*)::INTEGER AS groups, SUM(entry_count)::INTEGER AS entries, CAST(SUM(dollar_amount) AS DOUBLE) AS total_amount FROM auto_cleared_lookalikes GROUP BY category ORDER BY groups DESC"
    )
    return {"items": items, "categories": cats}


@router.get("/graph/collisions")
def get_graph_collisions(dataset: DatasetName) -> dict[str, Any]:
    db = get_duck(dataset)
    return {"collisions": detect_graph_collisions(db)}
