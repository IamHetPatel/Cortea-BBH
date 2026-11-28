"""Detectors D07-D08: Expense Claims and Payroll fraud families."""

from __future__ import annotations

import numpy as np

from tickmark.analytics.detectors.registry import RawSignal
from tickmark.analytics.stats import binom_cliff_pvalue, eb_log_mad_pvalues
from tickmark.parsers.policy_extractor import CompanyBaseline
from tickmark.storage.duckdb_store import DuckDBStore


def detect_d07_expense_anomalies(db: DuckDBStore, baseline: CompanyBaseline) -> list[RawSignal]:
    """D07: Peer-stratified EB Log-MAD expense claims, threshold cliffs below POL-EXP, & duplicates."""
    t_2nd = baseline.expense_second_approval_from
    t_rcpt = baseline.expense_receipt_required_from

    # 1. Peer-stratified total & mean claim amount by Department
    emp_rows = db.fetchall_dicts(
        """
        SELECT
          le.counterparty_id AS person_id,
          COALESCE(s.name, le.counterparty_name) AS name,
          COALESCE(s.department, 'UNKNOWN') AS dept,
          COUNT(*)::INTEGER AS n_claims,
          SUM(CAST(le.gross_amount AS DOUBLE)) AS total_amt,
          AVG(CAST(le.gross_amount AS DOUBLE)) AS avg_amt,
          MAX(CAST(le.gross_amount AS DOUBLE)) AS max_amt,
          SUM(CASE WHEN le.gross_amount >= ? AND le.gross_amount < ? THEN 1 ELSE 0 END)::INTEGER AS n_cliff_2nd,
          SUM(CASE WHEN le.gross_amount >= ? AND le.gross_amount < ? THEN 1 ELSE 0 END)::INTEGER AS n_cliff_rcpt,
          arg_max(le.entry_number, le.gross_amount) AS max_entry,
          arg_max(le.entry_number, CASE WHEN le.gross_amount >= ? AND le.gross_amount < ? THEN le.gross_amount ELSE 0 END) AS cliff_entry,
          list(le.entry_number ORDER BY le.gross_amount DESC)[1:15] AS top_entries
        FROM ledger_entries le
        LEFT JOIN staff_directory s ON s.person_id = le.counterparty_id
        WHERE le.source = 'Expense Claims' AND NOT le.is_neutralized
        GROUP BY le.counterparty_id, s.name, le.counterparty_name, s.department
        """,
        [t_2nd * 0.85, t_2nd, t_rcpt * 0.80, t_rcpt, t_2nd * 0.85, t_2nd],
    )
    signals: list[RawSignal] = []
    if emp_rows:
        totals = np.array([float(r["total_amt"]) for r in emp_rows])
        avgs = np.array([float(r["avg_amt"]) for r in emp_rows])
        depts = np.array([r["dept"] for r in emp_rows], dtype=object)
        z_tot, p_tot = eb_log_mad_pvalues(totals, depts)
        z_avg, p_avg = eb_log_mad_pvalues(avgs, depts)

        for i, r in enumerate(emp_rows):
            n_cl = int(r["n_claims"])
            n_c2 = int(r["n_cliff_2nd"])
            n_cr = int(r["n_cliff_rcpt"])
            p_c2 = binom_cliff_pvalue(n_c2, n_cl, 0.12) if n_c2 >= 3 else 1.0
            p_cr = binom_cliff_pvalue(n_cr, n_cl, 0.15) if n_cr >= 4 else 1.0
            best_p = float(min(p_tot[i], p_avg[i], p_c2, p_cr))
            if best_p <= 0.005:
                probe_tx = r["cliff_entry"] if (p_c2 < p_tot[i] and n_c2 >= 3) else r["max_entry"]
                signals.append(
                    RawSignal(
                        detector_id="D07",
                        scheme_family="D07_EXPENSE_FRAUD",
                        entity_type="employee",
                        entity_id=r["person_id"],
                        entity_label=r["name"],
                        entry_number=probe_tx,
                        p_value=best_p,
                        effect_size=float(max(z_tot[i], z_avg[i], n_c2)),
                        dollar_exposure=float(r["total_amt"]),
                        summary=(
                            f"Peer-stratified expense outlier ({r['dept']}): {n_cl} claims totaling ${r['total_amt']:,.2f} "
                            f"(z_tot={z_tot[i]:.2f}, z_avg={z_avg[i]:.2f}, {n_c2} just below ${t_2nd:.0f} 2nd-appr cliff)"
                        ),
                        evidence={
                            "department": r["dept"],
                            "n_claims": n_cl,
                            "total_amount": round(float(r["total_amt"]), 2),
                            "z_total": round(float(z_tot[i]), 2),
                            "z_avg": round(float(z_avg[i]), 2),
                            "n_cliff_2nd": n_c2,
                            "n_cliff_rcpt": n_cr,
                        },
                        related_entries=list(r["top_entries"]),
                    )
                )

    # 2. Un-repaid exact duplicate expense claims (same employee, same amount, within <= 14 days)
    dup_rows = db.fetchall_dicts(
        """
        WITH ec AS (
          SELECT entry_number, counterparty_id, counterparty_name, posting_date, gross_amount
          FROM ledger_entries
          WHERE source = 'Expense Claims' AND NOT is_neutralized AND gross_amount >= ?
        ),
        pairs AS (
          SELECT
            a.counterparty_id AS person_id,
            a.counterparty_name AS name,
            b.entry_number AS dup_entry,
            b.gross_amount AS amt
          FROM ec a
          JOIN ec b
            ON a.counterparty_id = b.counterparty_id
           AND a.entry_number < b.entry_number
           AND a.gross_amount = b.gross_amount
           AND ABS(b.posting_date - a.posting_date) <= 14
        )
        SELECT
          person_id,
          MIN(name) AS name,
          COUNT(*)::INTEGER AS dup_pairs,
          SUM(amt) AS dup_amt,
          arg_max(dup_entry, amt) AS best_entry,
          list(DISTINCT dup_entry)[1:15] AS entries
        FROM pairs
        GROUP BY person_id
        HAVING COUNT(*) >= 2
        """,
        [t_rcpt],
    )
    for r in dup_rows:
        signals.append(
            RawSignal(
                detector_id="D07",
                scheme_family="D07_EXPENSE_FRAUD",
                entity_type="employee",
                entity_id=r["person_id"],
                entity_label=r["name"],
                entry_number=r["best_entry"],
                p_value=float(max(1e-6, 0.005 / int(r["dup_pairs"]))),
                effect_size=float(r["dup_pairs"]) * 3.0,
                dollar_exposure=float(r["dup_amt"]),
                summary=f"{r['dup_pairs']} un-repaid exact-amount duplicate expense claims within <=14d",
                evidence={"dup_pairs": r["dup_pairs"], "dup_amount": round(float(r["dup_amt"]), 2)},
                related_entries=list(r["entries"]),
            )
        )
    return signals


def detect_d08_payroll_anomalies(db: DuckDBStore, baseline: CompanyBaseline) -> list[RawSignal]:
    """D08: Post-'final pay' ghost payments, orphan manager, abnormal pay jumps, zero-footprint ghosts."""
    signals: list[RawSignal] = []

    # 1. Paid AFTER a `final pay` entry (highest-precision ghost payroll signal!)
    post_term_rows = db.fetchall_dicts(
        """
        WITH pay AS (
          SELECT
            le.entry_number,
            le.counterparty_id AS person_id,
            COALESCE(s.name, le.counterparty_name) AS name,
            le.posting_date,
            le.posting_ym,
            le.gross_amount,
            (lower(le.memo) LIKE '% final pay') AS is_final
          FROM ledger_entries le
          LEFT JOIN staff_directory s ON s.person_id = le.counterparty_id
          WHERE le.source = 'Payroll'
        ),
        final_dates AS (
          SELECT person_id, MIN(posting_date) AS final_date
          FROM pay
          WHERE is_final
          GROUP BY person_id
        )
        SELECT
          p.person_id,
          MIN(p.name) AS name,
          MIN(f.final_date) AS final_date,
          COUNT(*)::INTEGER AS post_final_count,
          SUM(p.gross_amount) AS post_final_amt,
          arg_max(p.entry_number, p.posting_date) AS latest_post_entry,
          list(p.entry_number ORDER BY p.posting_date DESC)[1:15] AS entries
        FROM pay p
        JOIN final_dates f ON p.person_id = f.person_id
        WHERE p.posting_date > f.final_date
        GROUP BY p.person_id
        """
    )
    for r in post_term_rows:
        signals.append(
            RawSignal(
                detector_id="D08",
                scheme_family="D08_PAYROLL_GHOST",
                entity_type="employee",
                entity_id=r["person_id"],
                entity_label=r["name"],
                entry_number=r["latest_post_entry"],
                p_value=1e-7,
                effect_size=float(r["post_final_count"]) * 10.0,
                dollar_exposure=float(r["post_final_amt"]),
                summary=(
                    f"{r['post_final_count']} payroll payment(s) (${r['post_final_amt']:,.2f}) "
                    f"posted AFTER final pay on {r['final_date']}"
                ),
                evidence={"final_date": str(r["final_date"]), "post_final_count": r["post_final_count"]},
                related_entries=list(r["entries"]),
            )
        )

    # 2. Orphan manager (non-CEO with NULL manager_id) or staff in Payroll NOT in staff_directory
    orphan_rows = db.fetchall_dicts(
        """
        WITH pay_emp AS (
          SELECT
            counterparty_id AS person_id,
            MIN(counterparty_name) AS name,
            COUNT(*)::INTEGER AS n_payslips,
            SUM(gross_amount) AS total_pay,
            arg_max(entry_number, posting_date) AS latest_entry,
            list(entry_number ORDER BY posting_date DESC)[1:15] AS entries
          FROM ledger_entries
          WHERE source = 'Payroll'
          GROUP BY counterparty_id
        )
        SELECT p.*, s.title, s.role, s.manager_id, s.department
        FROM pay_emp p
        LEFT JOIN staff_directory s ON s.person_id = p.person_id
        WHERE (s.person_id IS NULL)
           OR (s.manager_id IS NULL AND COALESCE(s.role, '') <> 'ceo' AND lower(COALESCE(s.title, '')) NOT LIKE '%chief executive%')
        """
    )
    for r in orphan_rows:
        signals.append(
            RawSignal(
                detector_id="D08",
                scheme_family="D08_PAYROLL_GHOST",
                entity_type="employee",
                entity_id=r["person_id"],
                entity_label=r["name"],
                entry_number=r["latest_entry"],
                p_value=1e-5,
                effect_size=8.0,
                dollar_exposure=float(r["total_pay"]),
                summary=f"Payroll recipient with missing staff-directory record or orphan NULL manager ({r['n_payslips']} payslips)",
                evidence={"title": r["title"], "manager_id": r["manager_id"], "n_payslips": r["n_payslips"]},
                related_entries=list(r["entries"]),
            )
        )

    # 3. Peer-stratified abnormal pay jump or salary outlier by Title/Department
    pay_stats = db.fetchall_dicts(
        """
        WITH monthly AS (
          SELECT
            le.counterparty_id AS person_id,
            COALESCE(s.name, le.counterparty_name) AS name,
            COALESCE(s.title, 'UNKNOWN') AS title,
            COALESCE(s.department, 'UNKNOWN') AS dept,
            le.entry_number,
            le.posting_date,
            CAST(le.gross_amount AS DOUBLE) AS amt,
            (lower(le.memo) LIKE '% final pay') AS is_final
          FROM ledger_entries le
          LEFT JOIN staff_directory s ON s.person_id = le.counterparty_id
          WHERE le.source = 'Payroll'
        ),
        agg AS (
          SELECT
            person_id,
            MIN(name) AS name,
            MIN(title) AS title,
            MIN(dept) AS dept,
            COUNT(*)::INTEGER AS n_pay,
            MEDIAN(amt) FILTER (WHERE NOT is_final) AS med_pay,
            MAX(amt) FILTER (WHERE NOT is_final) AS max_pay,
            MIN(amt) FILTER (WHERE NOT is_final) AS min_pay,
            SUM(amt) AS total_pay,
            arg_max(entry_number, CASE WHEN NOT is_final THEN amt ELSE 0 END) AS peak_entry,
            list(entry_number ORDER BY posting_date DESC)[1:15] AS entries
          FROM monthly
          GROUP BY person_id
          HAVING COUNT(*) FILTER (WHERE NOT is_final) >= 2
        )
        SELECT * FROM agg
        """
    )
    if pay_stats:
        meds = np.array([float(r["med_pay"] or 0.0) for r in pay_stats])
        titles = np.array([r["title"] for r in pay_stats], dtype=object)
        z_sal, p_sal = eb_log_mad_pvalues(meds, titles)
        for i, r in enumerate(pay_stats):
            ratio = float(r["max_pay"]) / max(float(r["min_pay"]), 1.0)
            if p_sal[i] <= 0.002 or ratio >= 1.65:
                p_val = float(min(p_sal[i], 0.001 if ratio >= 1.65 else 1.0))
                signals.append(
                    RawSignal(
                        detector_id="D08",
                        scheme_family="D08_PAYROLL_GHOST",
                        entity_type="employee",
                        entity_id=r["person_id"],
                        entity_label=r["name"],
                        entry_number=r["peak_entry"],
                        p_value=p_val,
                        effect_size=float(max(z_sal[i], ratio * 2.0)),
                        dollar_exposure=float(r["total_pay"]),
                        summary=(
                            f"Payroll anomaly ({r['title']}): median ${r['med_pay']:,.2f} (z={z_sal[i]:.2f}), "
                            f"max/min pay ratio={ratio:.2f}x across {r['n_pay']} periods"
                        ),
                        evidence={"title": r["title"], "med_pay": round(float(r["med_pay"]), 2), "max_min_ratio": round(ratio, 2)},
                        related_entries=list(r["entries"]),
                    )
                )

    # 4. Mid-year hires with zero non-payroll footprint (no expense claims, no approvals, no preparations)
    # Only emit top suspicious ones if headcount mismatch exists or late-year sudden joiners with round pay
    ghost_cand = db.fetchall_dicts(
        """
        WITH pay_agg AS (
          SELECT
            counterparty_id AS person_id,
            MIN(posting_date) AS first_pay,
            MAX(posting_date) AS last_pay,
            COUNT(*)::INTEGER AS n_pay,
            SUM(gross_amount) AS total_pay,
            AVG(CAST(gross_amount AS DOUBLE)) AS avg_pay,
            arg_max(entry_number, posting_date) AS latest_entry,
            list(entry_number ORDER BY posting_date DESC)[1:15] AS entries
          FROM ledger_entries
          WHERE source = 'Payroll'
          GROUP BY counterparty_id
        ),
        other_touch AS (
          SELECT DISTINCT person_id FROM (
            SELECT preparer_id AS person_id FROM ledger_entries WHERE preparer_id IS NOT NULL
            UNION
            SELECT approver_id AS person_id FROM ledger_entries WHERE approver_id IS NOT NULL
            UNION
            SELECT counterparty_id AS person_id FROM ledger_entries WHERE source = 'Expense Claims'
          )
        ),
        fy_start AS (SELECT MIN(posting_date) AS min_dt FROM ledger_entries WHERE source = 'Payroll')
        SELECT p.*, s.name, s.title, s.department, s.site, s.manager_id
        FROM pay_agg p
        JOIN staff_directory s ON s.person_id = p.person_id
        LEFT JOIN other_touch o ON o.person_id = p.person_id
        CROSS JOIN fy_start f
        WHERE o.person_id IS NULL
          AND p.first_pay > f.min_dt + INTERVAL 30 DAY
          AND p.n_pay >= 3
        ORDER BY p.total_pay DESC
        LIMIT 10
        """
    )
    if ghost_cand:
        # Check if payroll distinct count in Dec exceeds reported active headcount
        dec_row = db.fetchone_dict(
            """
            SELECT COUNT(DISTINCT counterparty_id) AS dec_cnt
            FROM ledger_entries
            WHERE source = 'Payroll' AND posting_ym = (
              SELECT MAX(posting_ym) FROM ledger_entries WHERE source = 'Payroll' AND posting_ym LIKE '%-12'
            )
            """
        )
        dec_cnt = int(dec_row["dec_cnt"]) if dec_row else 0
        hc_excess = (
            baseline.reported_active_headcount is not None
            and dec_cnt > baseline.reported_active_headcount
        )
        if hc_excess:
            for r in ghost_cand[:5]:
                signals.append(
                    RawSignal(
                        detector_id="D08",
                        scheme_family="D08_PAYROLL_GHOST",
                        entity_type="employee",
                        entity_id=r["person_id"],
                        entity_label=r["name"],
                        entry_number=r["latest_entry"],
                        p_value=0.008,
                        effect_size=float(dec_cnt - (baseline.reported_active_headcount or dec_cnt)),
                        dollar_exposure=float(r["total_pay"]),
                        summary=(
                            f"Mid-year hire ({r['first_pay']}) with 0 ERP footprint (no expenses/approvals) "
                            f"while Dec payroll ({dec_cnt}) exceeds manual headcount ({baseline.reported_active_headcount})"
                        ),
                        evidence={
                            "first_pay": str(r["first_pay"]),
                            "n_pay": r["n_pay"],
                            "dec_payroll_count": dec_cnt,
                            "manual_headcount": baseline.reported_active_headcount,
                        },
                        related_entries=list(r["entries"]),
                    )
                )

    return signals
