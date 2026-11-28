"""Cluster raw signals into prioritized (Entity, Scheme Family) leads via CCT + Stratified BH FDR."""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from typing import Any

import numpy as np

from tickmark.analytics.stats import cauchy_combine, stratified_bh_fdr
from tickmark.storage.duckdb_store import DuckDBStore


@dataclass
class ClusterSummary:
    total_raw_signals: int
    total_clusters: int
    fdr_significant_clusters: int
    top_leads: list[dict[str, Any]]


def build_lead_clusters(db: DuckDBStore, *, fdr_alpha: float = 0.10) -> ClusterSummary:
    raw = db.fetchall_dicts("SELECT * FROM raw_signals")
    db.execute("DROP TABLE IF EXISTS lead_clusters")
    db.execute(
        """
        CREATE TABLE lead_clusters (
          lead_id VARCHAR PRIMARY KEY,
          scheme_family VARCHAR,
          detector_ids VARCHAR[],
          entity_type VARCHAR,
          entity_id VARCHAR,
          entity_label VARCHAR,
          signal_count INTEGER,
          cct_p DOUBLE,
          bh_q DOUBLE,
          priority_score DOUBLE,
          dollar_exposure DECIMAL(18,2),
          first_probe_tx VARCHAR,
          top_entries_json VARCHAR,
          summaries_json VARCHAR,
          status VARCHAR
        )
        """
    )
    if not raw:
        return ClusterSummary(0, 0, 0, [])

    # Group by (entity_id, scheme_family) — keeping multi-detector corroboration intact
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in raw:
        key = (row["entity_id"], row["scheme_family"])
        grouped.setdefault(key, []).append(row)

    clusters: list[dict[str, Any]] = []
    for (ent_id, family), sigs in grouped.items():
        pvals = [float(s["p_value"]) for s in sigs]
        cct_p = cauchy_combine(pvals)
        max_exp = max(float(s["dollar_exposure"]) for s in sigs)
        # Pick best first_probe_tx from signal with lowest p-value (tie-break highest exposure)
        best_sig = min(sigs, key=lambda s: (float(s["p_value"]), -float(s["dollar_exposure"])))
        all_entries: list[str] = [best_sig["entry_number"]]
        for s in sigs:
            if s["entry_number"] not in all_entries:
                all_entries.append(s["entry_number"])
            for rel in json.loads(s["related_entries_json"] or "[]"):
                if rel not in all_entries:
                    all_entries.append(rel)

        lead_hash = hashlib.sha1(f"{family}:{ent_id}".encode("utf-8")).hexdigest()[:10]
        lead_id = f"lead-{lead_hash}"
        clusters.append(
            {
                "lead_id": lead_id,
                "scheme_family": family,
                "detector_ids": sorted({s["detector_id"] for s in sigs}),
                "entity_type": best_sig["entity_type"],
                "entity_id": ent_id,
                "entity_label": best_sig["entity_label"],
                "signal_count": len(sigs),
                "cct_p": cct_p,
                "dollar_exposure": max_exp,
                "first_probe_tx": best_sig["entry_number"],
                "top_entries": all_entries[:50],
                "summaries": [s["summary"] for s in sigs],
            }
        )

    # Stratified Benjamini-Hochberg FDR per scheme_family
    cct_arr = np.array([c["cct_p"] for c in clusters], dtype=float)
    fams = [c["scheme_family"] for c in clusters]
    q_arr = stratified_bh_fdr(cct_arr, fams)

    # Also compute entity cross-family corroboration boost (same entity flagged in >=2 families!)
    ent_fam_counts: dict[str, int] = {}
    for c in clusters:
        ent_fam_counts[c["entity_id"]] = ent_fam_counts.get(c["entity_id"], 0) + 1

    insert_rows = []
    fdr_sig = 0
    for i, c in enumerate(clusters):
        bh_q = float(q_arr[i])
        if bh_q <= fdr_alpha:
            fdr_sig += 1
        cross_boost = 1.5 if ent_fam_counts[c["entity_id"]] >= 2 else 1.0
        # Priority combines statistical strength (-log10 cct_p), materiality (log1p exposure), and cross-family corroboration
        stat_score = min(-math.log10(max(c["cct_p"], 1e-12)), 12.0)
        mat_score = math.log10(max(c["dollar_exposure"], 100.0))
        priority = round(stat_score * mat_score * cross_boost, 3)
        c["bh_q"] = bh_q
        c["priority_score"] = priority
        c["status"] = "active" if bh_q <= fdr_alpha or c["cct_p"] <= 0.01 else "secondary"
        insert_rows.append(
            (
                c["lead_id"],
                c["scheme_family"],
                c["detector_ids"],
                c["entity_type"],
                c["entity_id"],
                c["entity_label"],
                c["signal_count"],
                c["cct_p"],
                c["bh_q"],
                c["priority_score"],
                round(c["dollar_exposure"], 2),
                c["first_probe_tx"],
                json.dumps(c["top_entries"]),
                json.dumps(c["summaries"]),
                c["status"],
            )
        )

    db.executemany(
        "INSERT INTO lead_clusters VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        insert_rows,
    )

    top_leads = db.fetchall_dicts(
        "SELECT * FROM lead_clusters ORDER BY priority_score DESC, dollar_exposure DESC LIMIT 30"
    )
    return ClusterSummary(
        total_raw_signals=len(raw),
        total_clusters=len(clusters),
        fdr_significant_clusters=fdr_sig,
        top_leads=top_leads,
    )
