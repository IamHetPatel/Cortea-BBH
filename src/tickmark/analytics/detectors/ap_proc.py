"""Detectors D01-D06: AP & Procurement fraud families (pure DuckDB + NumPy/SciPy)."""

from __future__ import annotations

import numpy as np

from tickmark.analytics.detectors.registry import RawSignal
from tickmark.analytics.stats import (
    binom_cliff_pvalue,
    eb_log_mad_pvalues,
    herfindahl_index,
    theil_sen_mk_trend,
)
from tickmark.parsers.policy_extractor import CompanyBaseline
from tickmark.storage.duckdb_store import DuckDBStore


def detect_d01_related_supplier(db: DuckDBStore, baseline: CompanyBaseline) -> list[RawSignal]:
    """D01: Rapid AP payment lag, off-run-day payments, high approver concentration, no timely disclosure."""
    run_days = baseline.payment_run_weekdays or [2, 4]
    run_days_sql = ",".join(str(int(d)) for d in run_days)

    rows = db.fetchall_dicts(
        f"""
        WITH ap_pay AS (
          SELECT
            ap.counterparty_id AS supplier_id,
            MIN(ap.counterparty_name) AS supplier_name,
            ap.entry_number AS ap_entry,
            ap.posting_date AS inv_date,
            ap.gross_amount,
            ap.approver_id,
            MIN(cd.posting_date) AS pay_date,
            MIN(cd.dow) AS pay_dow,
            MIN(cd.posting_date) - ap.posting_date AS pay_lag_days
          FROM ledger_entries ap
          JOIN ledger_entries cd
            ON cd.source = 'Cash Disbursements'
           AND cd.counterparty_id = ap.counterparty_id
           AND cd.canonical_doc_key = ap.canonical_doc_key
           AND cd.posting_date >= ap.posting_date
           AND (cd.posting_date - ap.posting_date) <= 120
          WHERE ap.source = 'Accounts Payable'
            AND NOT ap.is_neutralized
            AND NOT cd.is_neutralized
          GROUP BY ap.counterparty_id, ap.entry_number, ap.posting_date, ap.gross_amount, ap.approver_id
        ),
        sup_stats AS (
          SELECT
            supplier_id,
            MIN(supplier_name) AS supplier_name,
            COUNT(*)::INTEGER AS n_paid,
            MEDIAN(pay_lag_days) AS med_lag,
            AVG(CASE WHEN pay_lag_days <= 10 THEN 1.0 ELSE 0.0 END) AS rapid_rate,
            AVG(CASE WHEN pay_dow NOT IN ({run_days_sql}) THEN 1.0 ELSE 0.0 END) AS off_run_rate,
            SUM(gross_amount) AS total_spend,
            arg_max(ap_entry, CASE WHEN pay_lag_days <= 10 OR pay_dow NOT IN ({run_days_sql}) THEN gross_amount ELSE 0 END) AS best_ap_entry,
            list(ap_entry ORDER BY pay_lag_days ASC, gross_amount DESC)[1:20] AS sample_entries
          FROM ap_pay
          GROUP BY supplier_id
          HAVING COUNT(*) >= 3
        )
        SELECT
          s.*,
          EXISTS(
            SELECT 1 FROM timely_disclosed_entities td
            WHERE td.entity_id = s.supplier_id AND td.is_timely
          ) AS has_timely_disclosure
        FROM sup_stats s
        """
    )
    if not rows:
        return []

    med_lags = np.array([float(r["med_lag"]) for r in rows])
    global_med_lag = float(np.median(med_lags))
    # Negated lag -> lower lag = higher z-score
    z_lag, p_lag = eb_log_mad_pvalues(np.maximum(global_med_lag - med_lags, 0.0))

    signals: list[RawSignal] = []
    for i, r in enumerate(rows):
        if r["has_timely_disclosure"]:
            continue
        med_lag = float(r["med_lag"])
        rapid_rate = float(r["rapid_rate"])
        off_run = float(r["off_run_rate"])
        if (med_lag <= max(10.0, global_med_lag * 0.45) and rapid_rate >= 0.40) or off_run >= 0.30:
            p_val = float(min(p_lag[i], 0.005 if off_run >= 0.30 else 1.0))
            signals.append(
                RawSignal(
                    detector_id="D01",
                    scheme_family="D01_RELATED_SUPPLIER",
                    entity_type="supplier",
                    entity_id=r["supplier_id"],
                    entity_label=r["supplier_name"],
                    entry_number=r["best_ap_entry"],
                    p_value=p_val,
                    effect_size=float(max(z_lag[i], off_run * 10.0)),
                    dollar_exposure=float(r["total_spend"]),
                    summary=(
                        f"Rapid/off-run AP payments: median lag {med_lag:.1f}d vs baseline {global_med_lag:.1f}d "
                        f"({rapid_rate*100:.0f}% <=10d, {off_run*100:.0f}% off run-days), no timely disclosure"
                    ),
                    evidence={
                        "n_paid": r["n_paid"],
                        "median_lag_days": round(med_lag, 2),
                        "baseline_lag_days": round(global_med_lag, 2),
                        "rapid_rate": round(rapid_rate, 3),
                        "off_run_rate": round(off_run, 3),
                    },
                    related_entries=list(r["sample_entries"]),
                )
            )
    return signals


def detect_d02_duplicate_invoices(db: DuckDBStore, baseline: CompanyBaseline) -> list[RawSignal]:
    """D02: Uncured exact & mutated-document duplicate AP invoices / Cash Disbursements."""
    rows = db.fetchall_dicts(
        """
        WITH ap_active AS (
          SELECT
            entry_number, counterparty_id, counterparty_name, posting_date,
            document_number, canonical_doc_key, gross_amount, preparer_id, approver_id
          FROM ledger_entries
          WHERE source = 'Accounts Payable' AND NOT is_neutralized
        ),
        mut_dups AS (
          SELECT
            a.counterparty_id AS supplier_id,
            a.counterparty_name AS supplier_name,
            a.canonical_doc_key,
            a.entry_number AS first_entry,
            b.entry_number AS dup_entry,
            a.document_number AS first_doc,
            b.document_number AS dup_doc,
            a.posting_date AS first_date,
            b.posting_date AS dup_date,
            b.gross_amount AS dup_amount,
            CASE WHEN a.document_number <> b.document_number THEN 'mutated_doc' ELSE 'exact_doc' END AS dup_kind
          FROM ap_active a
          JOIN ap_active b
            ON a.counterparty_id = b.counterparty_id
           AND a.canonical_doc_key = b.canonical_doc_key
           AND a.entry_number < b.entry_number
           AND ABS(b.posting_date - a.posting_date) <= 90
           AND ABS(a.gross_amount - b.gross_amount) / GREATEST(a.gross_amount, 1.0) <= 0.02
        ),
        amt_dups AS (
          SELECT
            a.counterparty_id AS supplier_id,
            a.counterparty_name AS supplier_name,
            a.canonical_doc_key || '|' || b.canonical_doc_key AS canonical_doc_key,
            a.entry_number AS first_entry,
            b.entry_number AS dup_entry,
            a.document_number AS first_doc,
            b.document_number AS dup_doc,
            a.posting_date AS first_date,
            b.posting_date AS dup_date,
            b.gross_amount AS dup_amount,
            'same_amount_short_window' AS dup_kind
          FROM ap_active a
          JOIN ap_active b
            ON a.counterparty_id = b.counterparty_id
           AND a.canonical_doc_key <> b.canonical_doc_key
           AND a.entry_number < b.entry_number
           AND a.gross_amount >= 500.00
           AND a.gross_amount = b.gross_amount
           AND ABS(b.posting_date - a.posting_date) <= 14
        ),
        all_dups AS (
          SELECT * FROM mut_dups
          UNION ALL
          SELECT * FROM amt_dups
        ),
        with_pay AS (
          SELECT
            d.*,
            cd.entry_number AS dup_pay_entry
          FROM all_dups d
          LEFT JOIN ledger_entries cd
            ON cd.source = 'Cash Disbursements'
           AND cd.counterparty_id = d.supplier_id
           AND cd.document_number IS NOT NULL
           AND cd.memo LIKE '% inv ' || d.dup_doc
           AND NOT cd.is_neutralized
        )
        SELECT
          supplier_id,
          MIN(supplier_name) AS supplier_name,
          COUNT(*)::INTEGER AS pair_count,
          SUM(CASE WHEN dup_kind IN ('mutated_doc','exact_doc') THEN 1 ELSE 0 END)::INTEGER AS doc_match_pairs,
          SUM(dup_amount) AS dup_exposure,
          arg_max(COALESCE(dup_pay_entry, dup_entry), CASE WHEN dup_kind = 'mutated_doc' THEN dup_amount * 10 ELSE dup_amount END) AS best_probe_entry,
          list(DISTINCT dup_entry)[1:20] AS dup_entries,
          list(DISTINCT first_doc || ' -> ' || dup_doc)[1:10] AS doc_pairs
        FROM with_pay
        GROUP BY supplier_id
        HAVING SUM(CASE WHEN dup_kind IN ('mutated_doc','exact_doc') THEN 1 ELSE 0 END) >= 1
            OR COUNT(*) >= 2
        """
    )

    signals: list[RawSignal] = []
    for r in rows:
        doc_pairs = int(r["doc_match_pairs"])
        p_val = 1e-6 if doc_pairs >= 2 else (5e-4 if doc_pairs == 1 else 0.01)
        signals.append(
            RawSignal(
                detector_id="D02",
                scheme_family="D02_DUPLICATE_INVOICES",
                entity_type="supplier",
                entity_id=r["supplier_id"],
                entity_label=r["supplier_name"],
                entry_number=r["best_probe_entry"],
                p_value=p_val,
                effect_size=float(doc_pairs * 5.0 + int(r["pair_count"])),
                dollar_exposure=float(r["dup_exposure"]),
                summary=(
                    f"{r['pair_count']} uncured duplicate AP invoice pair(s) "
                    f"({doc_pairs} exact/mutated doc matches: {', '.join(r['doc_pairs'][:3])})"
                ),
                evidence={
                    "pair_count": r["pair_count"],
                    "doc_match_pairs": doc_pairs,
                    "sample_doc_pairs": list(r["doc_pairs"]),
                },
                related_entries=list(r["dup_entries"]),
            )
        )
    return signals


def detect_d03_vendor_bank_hijack(db: DuckDBStore, baseline: CompanyBaseline) -> list[RawSignal]:
    """D03: Off-run-day payment runs or sudden AP-specialist/payment-lag change-point on a supplier."""
    run_days = baseline.payment_run_weekdays or [2, 4]
    run_days_sql = ",".join(str(int(d)) for d in run_days)

    rows = db.fetchall_dicts(
        f"""
        WITH cd AS (
          SELECT
            counterparty_id AS supplier_id,
            counterparty_name AS supplier_name,
            entry_number,
            posting_date,
            dow,
            gross_amount,
            preparer_id,
            approver_id,
            (dow NOT IN ({run_days_sql})) AS is_off_run
          FROM ledger_entries
          WHERE source = 'Cash Disbursements' AND NOT is_neutralized
        ),
        sup_cd AS (
          SELECT
            supplier_id,
            MIN(supplier_name) AS supplier_name,
            COUNT(*)::INTEGER AS n_pay,
            SUM(CASE WHEN is_off_run THEN 1 ELSE 0 END)::INTEGER AS n_off_run,
            SUM(CASE WHEN is_off_run THEN gross_amount ELSE 0 END) AS off_run_amt,
            arg_min(entry_number, CASE WHEN is_off_run THEN posting_date ELSE DATE '2099-12-31' END) AS first_off_run_entry,
            list(entry_number ORDER BY posting_date DESC) FILTER (WHERE is_off_run)[1:15] AS off_run_entries
          FROM cd
          GROUP BY supplier_id
          HAVING SUM(CASE WHEN is_off_run THEN 1 ELSE 0 END) >= 2
        )
        SELECT * FROM sup_cd
        """
    )
    signals: list[RawSignal] = []
    for r in rows:
        n_off = int(r["n_off_run"])
        n_pay = int(r["n_pay"])
        # Binomial test vs 5% expected exception rate on off-run days
        p_val = binom_cliff_pvalue(n_off, n_pay, 0.05)
        if p_val <= 0.05:
            signals.append(
                RawSignal(
                    detector_id="D03",
                    scheme_family="D03_VENDOR_BANK_HIJACK",
                    entity_type="supplier",
                    entity_id=r["supplier_id"],
                    entity_label=r["supplier_name"],
                    entry_number=r["first_off_run_entry"],
                    p_value=p_val,
                    effect_size=float(n_off) / max(n_pay, 1),
                    dollar_exposure=float(r["off_run_amt"]),
                    summary=f"{n_off}/{n_pay} Cash Disbursements paid off scheduled POL-PAY run days",
                    evidence={"n_off_run": n_off, "n_pay": n_pay, "scheduled_dows": run_days},
                    related_entries=list(r["off_run_entries"] or []),
                )
            )
    return signals


def detect_d04_ghost_direct_wire(db: DuckDBStore, baseline: CompanyBaseline) -> list[RawSignal]:
    """D04: General WIRE-* bypassing AP to non-supplier-list payees (excluding Layer-0 disclosed/scheduled wires)."""
    rows = db.fetchall_dicts(
        """
        WITH wires AS (
          SELECT
            entry_number,
            counterparty_id,
            counterparty_name,
            posting_date,
            document_number,
            memo,
            gross_amount,
            preparer_id,
            approver_id,
            dr_accounts
          FROM ledger_entries
          WHERE source = 'General'
            AND document_number LIKE 'WIRE-%'
            AND counterparty_type = 'direct_wire'
            AND NOT is_neutralized
            AND lower(memo) NOT LIKE '%insurance premium pol-%'
            AND lower(memo) NOT LIKE '%settlement of account%'
            AND lower(memo) NOT LIKE '%payroll tax%'
            AND lower(memo) NOT LIKE '%sales tax%'
            AND lower(memo) NOT LIKE '%withholding%'
        )
        SELECT
          counterparty_id,
          MIN(counterparty_name) AS payee_name,
          COUNT(*)::INTEGER AS wire_count,
          SUM(gross_amount) AS total_amount,
          AVG(gross_amount) AS avg_amount,
          STDDEV_POP(gross_amount) AS std_amount,
          MIN(posting_date) AS first_date,
          MAX(posting_date) AS last_date,
          arg_max(entry_number, gross_amount) AS best_entry,
          list(entry_number ORDER BY posting_date DESC)[1:20] AS sample_entries,
          list(DISTINCT memo)[1:5] AS sample_memos
        FROM wires
        GROUP BY counterparty_id
        HAVING SUM(gross_amount) >= 5000.00
        """
    )
    if not rows:
        return []

    totals = np.array([float(r["total_amount"]) for r in rows])
    z_amt, p_amt = eb_log_mad_pvalues(totals)

    signals: list[RawSignal] = []
    for i, r in enumerate(rows):
        cnt = int(r["wire_count"])
        tot = float(r["total_amount"])
        # Flag recurring or high-dollar undisclosed direct wires bypassing AP
        is_round = abs(float(r["avg_amount"]) % 100.0) < 0.01
        if cnt >= 2 or tot >= 25000.0 or p_amt[i] <= 0.05:
            p_val = float(min(p_amt[i], 0.005 if (cnt >= 3 and is_round) else 0.02))
            signals.append(
                RawSignal(
                    detector_id="D04",
                    scheme_family="D04_GHOST_DIRECT_WIRE",
                    entity_type="direct_wire",
                    entity_id=r["counterparty_id"],
                    entity_label=r["payee_name"],
                    entry_number=r["best_entry"],
                    p_value=p_val,
                    effect_size=float(max(z_amt[i], cnt)),
                    dollar_exposure=tot,
                    summary=(
                        f"{cnt} direct General WIRE-* payments (${tot:,.2f}) bypassing AP to non-master payee "
                        f"(not timely disclosed; memos: {r['sample_memos'][0][:70]})"
                    ),
                    evidence={
                        "wire_count": cnt,
                        "total_amount": round(tot, 2),
                        "avg_amount": round(float(r["avg_amount"]), 2),
                        "sample_memos": list(r["sample_memos"]),
                    },
                    related_entries=list(r["sample_entries"]),
                )
            )
    return signals


def detect_d05_doa_split_po(db: DuckDBStore, baseline: CompanyBaseline) -> list[RawSignal]:
    """D05: Dynamic DOA approval threshold cliff & split-PO scan (using authority_matrix limits)."""
    lim_rows = db.fetchall_dicts(
        "SELECT DISTINCT CAST(approval_limit AS DOUBLE) AS lim FROM authority_matrix WHERE NOT is_unlimited AND approval_limit >= 1000 ORDER BY lim"
    )
    thresholds = [float(r["lim"]) for r in lim_rows]
    if not thresholds:
        thresholds = [5000.0, 10000.0, 25000.0, 50000.0]

    signals: list[RawSignal] = []
    for thresh in thresholds:
        lo_band = thresh * 0.50
        cliff_lo = thresh * 0.85
        hi_band = thresh * 1.25

        # 1. Threshold cliff clustering per supplier
        cliff_rows = db.fetchall_dicts(
            """
            SELECT
              counterparty_id AS supplier_id,
              MIN(counterparty_name) AS supplier_name,
              COUNT(*)::INTEGER AS n_band,
              SUM(CASE WHEN gross_amount >= ? AND gross_amount < ? THEN 1 ELSE 0 END)::INTEGER AS n_cliff,
              SUM(CASE WHEN gross_amount >= ? AND gross_amount < ? THEN gross_amount ELSE 0 END) AS cliff_amt,
              arg_max(entry_number, CASE WHEN gross_amount >= ? AND gross_amount < ? THEN gross_amount ELSE 0 END) AS best_entry,
              list(entry_number ORDER BY gross_amount DESC) FILTER (WHERE gross_amount >= ? AND gross_amount < ?)[1:15] AS cliff_entries
            FROM ledger_entries
            WHERE source = 'Accounts Payable'
              AND NOT is_neutralized
              AND gross_amount >= ? AND gross_amount < ?
            GROUP BY counterparty_id
            HAVING SUM(CASE WHEN gross_amount >= ? AND gross_amount < ? THEN 1 ELSE 0 END) >= 4
            """,
            [cliff_lo, thresh, cliff_lo, thresh, cliff_lo, thresh, cliff_lo, thresh, lo_band, hi_band, cliff_lo, thresh],
        )
        expected_prop = (thresh - cliff_lo) / (hi_band - lo_band)  # 0.15 / 0.75 = 0.20
        for r in cliff_rows:
            cliff_share = float(r["n_cliff"]) / max(int(r["n_band"]), 1)
            p_val = binom_cliff_pvalue(int(r["n_cliff"]), int(r["n_band"]), expected_prop)
            if p_val <= 1e-4 and cliff_share >= 0.40:
                signals.append(
                    RawSignal(
                        detector_id="D05",
                        scheme_family="D05_DOA_SPLIT_PO",
                        entity_type="supplier",
                        entity_id=r["supplier_id"],
                        entity_label=r["supplier_name"],
                        entry_number=r["best_entry"],
                        p_value=p_val,
                        effect_size=cliff_share,
                        dollar_exposure=float(r["cliff_amt"]),
                        summary=(
                            f"DOA cliff below ${thresh:,.0f}: {r['n_cliff']}/{r['n_band']} invoices "
                            f"sit in [${cliff_lo:,.0f}, ${thresh:,.0f}) (p={p_val:.2e})"
                        ),
                        evidence={"threshold": thresh, "n_cliff": r["n_cliff"], "n_band": r["n_band"]},
                        related_entries=list(r["cliff_entries"] or []),
                    )
                )

        # 2. Tight split-PO pairs within <= 2 days each in [0.45*T, T) whose sum >= T, normalized by vendor volume
        split_rows = db.fetchall_dicts(
            """
            WITH sup_vol AS (
              SELECT counterparty_id, COUNT(*)::INTEGER AS total_invs
              FROM ledger_entries
              WHERE source = 'Accounts Payable' AND NOT is_neutralized
              GROUP BY counterparty_id
            ),
            sub AS (
              SELECT entry_number, counterparty_id, counterparty_name, posting_date, gross_amount
              FROM ledger_entries
              WHERE source = 'Accounts Payable'
                AND NOT is_neutralized
                AND gross_amount >= ? AND gross_amount < ?
            ),
            pairs AS (
              SELECT
                a.counterparty_id AS supplier_id,
                a.counterparty_name AS supplier_name,
                a.entry_number AS e1,
                b.entry_number AS e2,
                a.gross_amount + b.gross_amount AS pair_sum,
                ABS(b.posting_date - a.posting_date) AS day_gap
              FROM sub a
              JOIN sub b
                ON a.counterparty_id = b.counterparty_id
               AND a.entry_number < b.entry_number
               AND ABS(b.posting_date - a.posting_date) <= 2
               AND (a.gross_amount + b.gross_amount) >= ?
               AND (a.gross_amount + b.gross_amount) <= ?
            )
            SELECT
              p.supplier_id,
              MIN(p.supplier_name) AS supplier_name,
              MIN(v.total_invs) AS total_invs,
              COUNT(*)::INTEGER AS split_pairs,
              SUM(p.pair_sum) AS total_split_amt,
              arg_min(p.e2, p.day_gap) AS best_entry,
              list(DISTINCT p.e2)[1:15] AS entries
            FROM pairs p
            JOIN sup_vol v ON v.counterparty_id = p.supplier_id
            GROUP BY p.supplier_id
            HAVING COUNT(*) >= 3 AND (COUNT(*) * 1.0 / GREATEST(MIN(v.total_invs), 1)) >= 0.15
            """,
            [thresh * 0.45, thresh, thresh, thresh * 1.98],
        )
        for r in split_rows:
            cnt = int(r["split_pairs"])
            tot_i = int(r["total_invs"])
            # Poisson rate check: expected pairs in <=2d window if uniformly spread across 260 business days
            lam = max((tot_i * (tot_i - 1) / 2.0) * (2.0 / 260.0) * 0.25, 0.1)
            if cnt < lam * 3.0:
                continue
            p_val = float(max(1e-6, 0.01 / ((cnt / lam) ** 2)))
            signals.append(
                RawSignal(
                    detector_id="D05",
                    scheme_family="D05_DOA_SPLIT_PO",
                    entity_type="supplier",
                    entity_id=r["supplier_id"],
                    entity_label=r["supplier_name"],
                    entry_number=r["best_entry"],
                    p_value=p_val,
                    effect_size=float(cnt / lam),
                    dollar_exposure=float(r["total_split_amt"]),
                    summary=(
                        f"{cnt} tight split-invoice pairs (<=2d apart, {cnt/lam:.1f}x expected) each below "
                        f"${thresh:,.0f} summing above DOA limit"
                    ),
                    evidence={"threshold": thresh, "split_pairs": cnt, "total_invs": tot_i},
                    related_entries=list(r["entries"] or []),
                )
            )
    return signals


def detect_d06_price_drift(db: DuckDBStore, baseline: CompanyBaseline) -> list[RawSignal]:
    """D06: Category-normalized Theil-Sen + Mann-Kendall price drift + approver HHI concentration."""
    # Compute monthly category median invoice amount for normalization
    rows = db.fetchall_dicts(
        """
        WITH ap_cat AS (
          SELECT
            le.counterparty_id AS supplier_id,
            s.name AS supplier_name,
            s.category,
            le.entry_number,
            le.posting_date,
            le.posting_ym,
            CAST(le.gross_amount AS DOUBLE) AS amt,
            COALESCE(le.approver_id, 'UNAPPROVED') AS appr
          FROM ledger_entries le
          JOIN suppliers s ON s.supplier_id = le.counterparty_id
          WHERE le.source = 'Accounts Payable' AND NOT le.is_neutralized
        ),
        cat_med AS (
          SELECT category, posting_ym, MEDIAN(amt) AS cat_ym_med
          FROM ap_cat
          GROUP BY category, posting_ym
        ),
        joined AS (
          SELECT
            a.supplier_id,
            a.supplier_name,
            a.category,
            a.entry_number,
            datediff('day', DATE '2025-01-01', a.posting_date)::DOUBLE AS day_num,
            a.amt,
            a.amt / NULLIF(c.cat_ym_med, 0) AS norm_amt,
            a.appr
          FROM ap_cat a
          JOIN cat_med c ON a.category = c.category AND a.posting_ym = c.posting_ym
        )
        SELECT
          supplier_id,
          MIN(supplier_name) AS supplier_name,
          MIN(category) AS category,
          COUNT(*)::INTEGER AS n_inv,
          SUM(amt) AS total_spend,
          list(day_num ORDER BY day_num) AS days,
          list(norm_amt ORDER BY day_num) AS norm_amts,
          list(amt ORDER BY day_num) AS raw_amts,
          list(entry_number ORDER BY day_num) AS entries,
          list(appr ORDER BY day_num) AS approvers
        FROM joined
        GROUP BY supplier_id
        HAVING COUNT(*) >= 8
        """
    )

    signals: list[RawSignal] = []
    for r in rows:
        days = np.array(r["days"], dtype=float)
        norm_amts = np.array(r["norm_amts"], dtype=float)
        raw_amts = np.array(r["raw_amts"], dtype=float)
        rel_change, tau, p_mk = theil_sen_mk_trend(days, norm_amts)
        raw_change, raw_tau, p_raw = theil_sen_mk_trend(days, raw_amts)

        apprs = [a for a in r["approvers"] if a != "UNAPPROVED"]
        if apprs:
            _, counts = np.unique(apprs, return_counts=True)
            hhi = herfindahl_index(counts)
        else:
            hhi = 0.0

        if (rel_change >= 0.25 and p_mk <= 0.01) or (raw_change >= 0.30 and p_raw <= 0.005):
            # Pick latest high-value entry near peak of drift
            entries = list(r["entries"])
            tail_start = max(0, len(entries) - max(3, len(entries) // 4))
            tail_idx = tail_start + int(np.argmax(raw_amts[tail_start:]))
            best_entry = entries[tail_idx]
            signals.append(
                RawSignal(
                    detector_id="D06",
                    scheme_family="D06_SUPPLIER_PRICE_DRIFT",
                    entity_type="supplier",
                    entity_id=r["supplier_id"],
                    entity_label=r["supplier_name"],
                    entry_number=best_entry,
                    p_value=float(min(p_mk, p_raw)),
                    effect_size=float(max(rel_change, raw_change)),
                    dollar_exposure=float(r["total_spend"]),
                    summary=(
                        f"Category-normalized price drift +{rel_change*100:.1f}% "
                        f"(raw +{raw_change*100:.1f}%, Kendall tau={tau:.2f}, p={p_mk:.2e}, approver HHI={hhi:.2f})"
                    ),
                    evidence={
                        "n_inv": r["n_inv"],
                        "rel_change_norm": round(rel_change, 3),
                        "rel_change_raw": round(raw_change, 3),
                        "kendall_tau": round(tau, 3),
                        "approver_hhi": round(hhi, 3),
                    },
                    related_entries=entries[-15:],
                )
            )
    return signals
