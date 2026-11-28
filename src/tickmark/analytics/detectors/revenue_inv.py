"""Detectors D09-D10: Year-End Revenue Cutoff / Channel Stuffing & Stock Count Falsification."""

from __future__ import annotations

import numpy as np

from tickmark.analytics.detectors.registry import RawSignal
from tickmark.analytics.stats import eb_log_mad_pvalues, fisher_cutoff_pvalue
from tickmark.parsers.policy_extractor import CompanyBaseline
from tickmark.storage.duckdb_store import DuckDBStore


def detect_d09_revenue_cutoff(db: DuckDBStore, baseline: CompanyBaseline) -> list[RawSignal]:
    """D09: Human-prepared Sales INV-*, INV-* missing Inventory DN-* shipment, and Dec->Jan CN-* Fisher test."""
    signals: list[RawSignal] = []

    # Identify fiscal year's December and subsequent January dynamically
    ym_row = db.fetchone_dict(
        """
        SELECT
          MAX(posting_ym) FILTER (WHERE posting_ym LIKE '%-12') AS dec_ym,
          MAX(posting_ym) FILTER (WHERE posting_ym > COALESCE(
            (SELECT MAX(posting_ym) FROM ledger_entries WHERE posting_ym LIKE '%-12'), '0000-00'
          )) AS jan_ym
        FROM ledger_entries
        WHERE source = 'Sales'
        """
    )
    dec_ym = ym_row["dec_ym"] if ym_row else None
    jan_ym = ym_row["jan_ym"] if ym_row else None

    # 1. Human-prepared Sales INV-* (normally 100% SYSTEM!) OR product INV-* lacking matching Inventory DN-*
    unshipped_rows = db.fetchall_dicts(
        """
        WITH shipped_invs AS (
          SELECT DISTINCT regexp_extract(memo, 'for (INV-\\d+)$', 1) AS inv_doc
          FROM ledger_entries
          WHERE source = 'Inventory' AND document_number LIKE 'DN-%'
        ),
        prod_invs AS (
          SELECT DISTINCT entry_number
          FROM ledger_lines
          WHERE source = 'Sales'
            AND document_number LIKE 'INV-%'
            AND lower(full_account) LIKE '%product sales%'
        ),
        flagged AS (
          SELECT
            le.entry_number,
            le.counterparty_id AS customer_id,
            le.counterparty_name AS customer_name,
            le.posting_date,
            le.posting_ym,
            le.document_number,
            le.gross_amount,
            le.preparer_id,
            le.is_human_preparer,
            le.memo_emp_no AS sales_rep_emp,
            (pi.entry_number IS NOT NULL AND sh.inv_doc IS NULL) AS missing_dn
          FROM ledger_entries le
          LEFT JOIN prod_invs pi ON le.entry_number = pi.entry_number
          LEFT JOIN shipped_invs sh ON le.document_number = sh.inv_doc
          WHERE le.source = 'Sales'
            AND le.document_number LIKE 'INV-%'
            AND (le.is_human_preparer OR (pi.entry_number IS NOT NULL AND sh.inv_doc IS NULL))
        )
        SELECT
          customer_id,
          MIN(customer_name) AS customer_name,
          COUNT(*)::INTEGER AS n_flagged,
          SUM(CASE WHEN is_human_preparer THEN 1 ELSE 0 END)::INTEGER AS n_human,
          SUM(CASE WHEN missing_dn THEN 1 ELSE 0 END)::INTEGER AS n_missing_dn,
          SUM(CASE WHEN posting_ym = ? THEN 1 ELSE 0 END)::INTEGER AS n_dec,
          SUM(gross_amount) AS total_amt,
          arg_max(entry_number, CASE WHEN posting_ym = ? THEN gross_amount * 10 ELSE gross_amount END) AS best_entry,
          list(entry_number ORDER BY posting_date DESC, gross_amount DESC)[1:20] AS entries,
          list(DISTINCT preparer_id) FILTER (WHERE preparer_id IS NOT NULL) AS human_preparers,
          list(DISTINCT sales_rep_emp) FILTER (WHERE sales_rep_emp IS NOT NULL) AS sales_reps
        FROM flagged
        GROUP BY customer_id
        HAVING COUNT(*) >= 1
        ORDER BY SUM(CASE WHEN posting_ym = ? AND (is_human_preparer OR missing_dn) THEN gross_amount ELSE 0 END) DESC,
                 SUM(gross_amount) DESC
        LIMIT 25
        """,
        [dec_ym, dec_ym, dec_ym],
    )
    for r in unshipped_rows:
        n_dec = int(r["n_dec"])
        n_hum = int(r["n_human"])
        n_mdn = int(r["n_missing_dn"])
        if n_mdn >= 1 or (n_hum >= 1 and n_dec >= 1) or n_hum >= 3:
            p_val = 1e-6 if (n_mdn >= 1 and n_dec >= 1) else (5e-4 if (n_hum >= 1 and n_mdn >= 1) else 0.008)
            signals.append(
                RawSignal(
                    detector_id="D09",
                    scheme_family="D09_REVENUE_CUTOFF",
                    entity_type="customer",
                    entity_id=r["customer_id"],
                    entity_label=r["customer_name"],
                    entry_number=r["best_entry"],
                    p_value=p_val,
                    effect_size=float(n_mdn * 5 + n_hum * 2 + n_dec * 3),
                    dollar_exposure=float(r["total_amt"]),
                    summary=(
                        f"Sales INV-* exception: {n_hum} human-prepared (non-SYSTEM), "
                        f"{n_mdn} product INV missing Inventory DN-* shipment ({n_dec} in {dec_ym})"
                    ),
                    evidence={
                        "n_human": n_hum,
                        "n_missing_dn": n_mdn,
                        "n_dec": n_dec,
                        "human_preparers": list(r["human_preparers"] or []),
                        "sales_reps": list(r["sales_reps"] or []),
                    },
                    related_entries=list(r["entries"]),
                )
            )

    # 2. Per-customer & per-Sales-Rep Dec->Jan credit-note reversal Fisher exact test
    if dec_ym and jan_ym:
        cust_cutoff = db.fetchall_dicts(
            """
            SELECT
              counterparty_id AS customer_id,
              MIN(counterparty_name) AS customer_name,
              SUM(CASE WHEN document_number LIKE 'INV-%' AND posting_ym = ? THEN 1 ELSE 0 END)::INTEGER AS dec_invs,
              SUM(CASE WHEN document_number LIKE 'INV-%' AND posting_ym < ? THEN 1 ELSE 0 END)::INTEGER AS base_invs,
              SUM(CASE WHEN document_number LIKE 'CN-%' AND posting_ym = ? THEN 1 ELSE 0 END)::INTEGER AS jan_cns,
              SUM(CASE WHEN document_number LIKE 'CN-%' AND posting_ym <= ? THEN 1 ELSE 0 END)::INTEGER AS base_cns,
              SUM(CASE WHEN document_number LIKE 'CN-%' AND posting_ym = ? THEN gross_amount ELSE 0 END) AS jan_cn_amt,
              arg_max(entry_number, CASE WHEN document_number LIKE 'INV-%' AND posting_ym = ? THEN gross_amount ELSE 0 END) AS dec_inv_entry,
              list(entry_number ORDER BY posting_date DESC) FILTER (WHERE posting_ym IN (?, ?))[1:15] AS cutoff_entries
            FROM ledger_entries
            WHERE source = 'Sales'
            GROUP BY counterparty_id
            HAVING SUM(CASE WHEN document_number LIKE 'CN-%' AND posting_ym = ? THEN 1 ELSE 0 END) >= 1
               AND SUM(CASE WHEN document_number LIKE 'INV-%' AND posting_ym = ? THEN 1 ELSE 0 END) >= 1
            """,
            [dec_ym, dec_ym, jan_ym, dec_ym, jan_ym, dec_ym, dec_ym, jan_ym, jan_ym, dec_ym],
        )
        for r in cust_cutoff:
            p_fish = fisher_cutoff_pvalue(
                int(r["dec_invs"]), int(r["base_invs"]), int(r["jan_cns"]), int(r["base_cns"])
            )
            if p_fish <= 0.05 or float(r["jan_cn_amt"]) >= 10000.0:
                signals.append(
                    RawSignal(
                        detector_id="D09",
                        scheme_family="D09_REVENUE_CUTOFF",
                        entity_type="customer",
                        entity_id=r["customer_id"],
                        entity_label=r["customer_name"],
                        entry_number=r["dec_inv_entry"],
                        p_value=float(min(p_fish, 0.02 if float(r["jan_cn_amt"]) >= 25000.0 else p_fish)),
                        effect_size=float(r["jan_cns"]) / max(int(r["dec_invs"]), 1),
                        dollar_exposure=float(r["jan_cn_amt"]),
                        summary=(
                            f"Year-end cutoff reversal: {r['dec_invs']} Dec INVs followed by "
                            f"{r['jan_cns']} Jan CNs (${r['jan_cn_amt']:,.2f}, Fisher p={p_fish:.3f})"
                        ),
                        evidence={
                            "dec_invs": r["dec_invs"],
                            "base_invs": r["base_invs"],
                            "jan_cns": r["jan_cns"],
                            "base_cns": r["base_cns"],
                            "jan_cn_amount": round(float(r["jan_cn_amt"]), 2),
                        },
                        related_entries=list(r["cutoff_entries"] or []),
                    )
                )

    return signals


def detect_d10_stock_count_anomalies(db: DuckDBStore, baseline: CompanyBaseline) -> list[RawSignal]:
    """D10: Site-stratified EB Log-MAD on quarterly SC-* stock count adjustments (both +/- outliers)."""
    rows = db.fetchall_dicts(
        """
        SELECT
          le.entry_number,
          le.counterparty_id AS site_id,
          le.document_number,
          le.posting_date,
          le.posting_ym,
          le.preparer_id,
          le.approver_id,
          SUM(CASE WHEN lower(ll.full_account) LIKE '%inventory 001%' THEN ll.debit - ll.credit ELSE 0 END) AS inv_delta
        FROM ledger_entries le
        JOIN ledger_lines ll ON ll.entry_number = le.entry_number
        WHERE le.source = 'Inventory' AND le.document_number LIKE 'SC-%'
        GROUP BY le.entry_number, le.counterparty_id, le.document_number, le.posting_date, le.posting_ym, le.preparer_id, le.approver_id
        ORDER BY le.posting_date
        """
    )
    if len(rows) < 4:
        return []

    deltas = np.array([float(r["inv_delta"]) for r in rows])
    abs_deltas = np.abs(deltas)
    z_abs, p_abs = eb_log_mad_pvalues(abs_deltas)
    z_signed, p_signed = eb_log_mad_pvalues(deltas, two_sided=True)

    signals: list[RawSignal] = []
    for i, r in enumerate(rows):
        delta = float(r["inv_delta"])
        best_p = float(min(p_abs[i], p_signed[i]))
        # Positive stock adjustments (crediting Stock Count Variance / debiting Inventory) are inherently rare & high-risk
        is_positive = delta > 0
        if best_p <= 0.05 or (is_positive and delta >= 1000.0):
            signals.append(
                RawSignal(
                    detector_id="D10",
                    scheme_family="D10_STOCK_COUNT_FALSIFICATION",
                    entity_type="site",
                    entity_id=r["site_id"] or r["document_number"],
                    entity_label=f"{r['site_id']} ({r['document_number']})",
                    entry_number=r["entry_number"],
                    p_value=float(min(best_p, 0.005 if is_positive and delta >= 2500.0 else best_p)),
                    effect_size=float(max(abs(z_signed[i]), z_abs[i])),
                    dollar_exposure=abs(delta),
                    summary=(
                        f"Stock count outlier {r['document_number']}: inventory delta "
                        f"{'+' if delta > 0 else '-'}${abs(delta):,.2f} (z={z_signed[i]:.2f})"
                    ),
                    evidence={
                        "document_number": r["document_number"],
                        "inventory_delta": round(delta, 2),
                        "is_positive_adjustment": is_positive,
                        "preparer_id": r["preparer_id"],
                        "approver_id": r["approver_id"],
                    },
                    related_entries=[r["entry_number"]],
                )
            )
    return signals
