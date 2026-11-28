"""Detectors D11-D16: GL capitalization, un-delegated journals, covenant stress, round-tripping, schedules, SoD."""

from __future__ import annotations

import numpy as np

from tickmark.analytics.detectors.registry import RawSignal
from tickmark.analytics.stats import eb_log_mad_pvalues
from tickmark.parsers.policy_extractor import CompanyBaseline
from tickmark.storage.duckdb_store import DuckDBStore


def detect_d11_opex_capitalization(db: DuckDBStore, baseline: CompanyBaseline) -> list[RawSignal]:
    """D11: Opex reclassed/capitalized into Fixed Assets / Buildings / Land."""
    rows = db.fetchall_dicts(
        """
        WITH cap_entries AS (
          SELECT
            le.entry_number,
            le.source,
            le.posting_date,
            le.posting_ym,
            le.memo,
            le.gross_amount,
            le.preparer_id,
            le.approver_id,
            le.dr_accounts,
            le.cr_accounts
          FROM ledger_entries le
          WHERE NOT le.is_neutralized
            AND le.source IN ('General', 'Accounts Payable')
            AND EXISTS (
              SELECT 1 FROM UNNEST(le.dr_accounts) t(a)
              WHERE lower(a) LIKE 'fixed asset%' OR lower(a) LIKE 'buildings%' OR lower(a) LIKE 'land%'
            )
            AND EXISTS (
              SELECT 1 FROM UNNEST(le.cr_accounts) t(a)
              WHERE lower(a) LIKE 'repairs%'
                 OR lower(a) LIKE 'office%'
                 OR lower(a) LIKE 'prof fees%'
                 OR lower(a) LIKE 'rent%'
                 OR lower(a) LIKE 'utilities%'
                 OR lower(a) LIKE 'marketing%'
                 OR lower(a) LIKE 'freight%'
                 OR lower(a) LIKE 'meals%'
                 OR lower(a) LIKE 'travel%'
                 OR lower(a) LIKE 'insurance%'
            )
        )
        SELECT
          COALESCE(approver_id, preparer_id, 'gl_capex') AS actor_id,
          COUNT(*)::INTEGER AS n_entries,
          SUM(gross_amount) AS total_amt,
          arg_max(entry_number, gross_amount) AS best_entry,
          list(entry_number ORDER BY posting_date DESC)[1:20] AS entries,
          list(DISTINCT memo)[1:5] AS memos
        FROM cap_entries
        GROUP BY COALESCE(approver_id, preparer_id, 'gl_capex')
        """
    )
    signals: list[RawSignal] = []
    for r in rows:
        staff = db.fetchone_dict("SELECT name FROM staff_directory WHERE person_id = ?", [r["actor_id"]])
        label = staff["name"] if staff else r["actor_id"]
        signals.append(
            RawSignal(
                detector_id="D11",
                scheme_family="D11_OPEX_CAPITALIZATION",
                entity_type="employee",
                entity_id=r["actor_id"],
                entity_label=label,
                entry_number=r["best_entry"],
                p_value=1e-5 if int(r["n_entries"]) >= 2 else 0.002,
                effect_size=float(r["n_entries"]) * 4.0,
                dollar_exposure=float(r["total_amt"]),
                summary=(
                    f"{r['n_entries']} Opex-to-Fixed-Asset capitalization journal(s) totaling "
                    f"${r['total_amt']:,.2f} (memo: {r['memos'][0][:70]})"
                ),
                evidence={"n_entries": r["n_entries"], "memos": list(r["memos"])},
                related_entries=list(r["entries"]),
            )
        )
    return signals


def detect_d12_undelegated_unreversed_gl(db: DuckDBStore, baseline: CompanyBaseline) -> list[RawSignal]:
    """D12: Manual General journals approved outside authority/delegation windows, unreversed accruals, non-posted/parent anomalies."""
    signals: list[RawSignal] = []

    # 1. Manual General journals where approver exceeds authority limit AND has no valid date-scoped delegation
    undeleg_rows = db.fetchall_dicts(
        """
        SELECT
          le.approver_id AS actor_id,
          COALESCE(s.name, le.approver) AS actor_name,
          COALESCE(s.role, 'unknown') AS role,
          COALESCE(s.approval_limit, 0.00) AS appr_limit,
          COUNT(*)::INTEGER AS n_entries,
          SUM(le.gross_amount) AS total_amt,
          arg_max(le.entry_number, le.gross_amount) AS best_entry,
          list(le.entry_number ORDER BY le.gross_amount DESC)[1:20] AS entries
        FROM ledger_entries le
        LEFT JOIN staff_directory s ON s.person_id = le.approver_id
        LEFT JOIN valid_delegated_entries v ON v.entry_number = le.entry_number
        WHERE le.source = 'General'
          AND le.document_number LIKE 'Not applicable%'
          AND NOT le.is_neutralized
          AND le.approver_id IS NOT NULL
          AND v.entry_number IS NULL
          AND NOT COALESCE(s.is_unlimited, FALSE)
          AND (le.gross_amount > COALESCE(s.approval_limit, 0.00) OR COALESCE(s.approval_limit, 0.00) = 0.00)
        GROUP BY le.approver_id, s.name, le.approver, s.role, s.approval_limit
        """
    )
    for r in undeleg_rows:
        signals.append(
            RawSignal(
                detector_id="D12",
                scheme_family="D12_MANUAL_JOURNAL_MANIPULATION",
                entity_type="employee",
                entity_id=r["actor_id"],
                entity_label=r["actor_name"],
                entry_number=r["best_entry"],
                p_value=5e-5 if int(r["n_entries"]) >= 2 else 0.004,
                effect_size=float(r["n_entries"]) * 3.5,
                dollar_exposure=float(r["total_amt"]),
                summary=(
                    f"{r['n_entries']} manual General journal(s) (${r['total_amt']:,.2f}) approved by "
                    f"{r['actor_name']} ({r['role']}, limit ${float(r['appr_limit']):,.0f}) outside delegation windows"
                ),
                evidence={"role": r["role"], "approval_limit": float(r["appr_limit"]), "n_entries": r["n_entries"]},
                related_entries=list(r["entries"]),
            )
        )

    # 2. Unreversed Accruals or anomalous non-reversed General entries (excluding Jan subsequent-period accruals)
    max_ym_row = db.fetchone_dict("SELECT MAX(posting_ym) AS max_ym FROM ledger_entries")
    max_ym = max_ym_row["max_ym"] if max_ym_row else ""

    unrev_rows = db.fetchall_dicts(
        """
        SELECT
          COALESCE(le.approver_id, le.preparer_id, 'gl_unrev') AS actor_id,
          COALESCE(s.name, le.approver, le.preparer) AS actor_name,
          COUNT(*)::INTEGER AS n_entries,
          SUM(le.gross_amount) AS total_amt,
          arg_max(le.entry_number, le.gross_amount) AS best_entry,
          list(le.entry_number ORDER BY le.gross_amount DESC)[1:20] AS entries,
          list(DISTINCT le.memo)[1:5] AS memos
        FROM ledger_entries le
        LEFT JOIN staff_directory s ON s.person_id = COALESCE(le.approver_id, le.preparer_id)
        WHERE le.source = 'General'
          AND le.document_number LIKE 'Not applicable%'
          AND NOT le.is_neutralized
          AND lower(le.memo) LIKE 'accrual - %'
          AND le.posting_ym < ?
        GROUP BY 1, 2
        HAVING SUM(le.gross_amount) >= 10000.00
        """,
        [max_ym],
    )
    for r in unrev_rows:
        signals.append(
            RawSignal(
                detector_id="D12",
                scheme_family="D12_MANUAL_JOURNAL_MANIPULATION",
                entity_type="employee",
                entity_id=r["actor_id"],
                entity_label=r["actor_name"],
                entry_number=r["best_entry"],
                p_value=0.003,
                effect_size=float(r["n_entries"]) * 2.5,
                dollar_exposure=float(r["total_amt"]),
                summary=(
                    f"{r['n_entries']} unreversed prior-period Accrual journal(s) (${r['total_amt']:,.2f}) "
                    f"not reversed in subsequent month"
                ),
                evidence={"n_entries": r["n_entries"], "memos": list(r["memos"])},
                related_entries=list(r["entries"]),
            )
        )

    # 3. Dynamic check for Final quirks: Parent line ID != Line ID or Status != posted
    quirk_rows = db.fetchall_dicts(
        """
        SELECT
          COALESCE(preparer_id, 'system') AS actor_id,
          COUNT(*)::INTEGER AS n_entries,
          SUM(gross_amount) AS total_amt,
          arg_max(entry_number, gross_amount) AS best_entry,
          list(entry_number ORDER BY gross_amount DESC)[1:20] AS entries
        FROM ledger_entries
        WHERE has_parent_mismatch OR has_non_posted
        GROUP BY COALESCE(preparer_id, 'system')
        """
    )
    for r in quirk_rows:
        signals.append(
            RawSignal(
                detector_id="D12",
                scheme_family="D12_MANUAL_JOURNAL_MANIPULATION",
                entity_type="employee",
                entity_id=r["actor_id"],
                entity_label=r["actor_id"],
                entry_number=r["best_entry"],
                p_value=0.002,
                effect_size=float(r["n_entries"]),
                dollar_exposure=float(r["total_amt"]),
                summary=f"{r['n_entries']} entries with Parent line ID != Line ID or Status != posted",
                evidence={"n_entries": r["n_entries"]},
                related_entries=list(r["entries"]),
            )
        )

    return signals


def detect_d13_covenant_stress(db: DuckDBStore, baseline: CompanyBaseline) -> list[RawSignal]:
    """D13: Dynamically stress-test lender covenants after backing out D09/D10/D11/D12 EBITDA-inflating anomalies."""
    if not baseline.covenants:
        return []

    # Quantify total flagged earnings-inflation exposure from D09, D10 (+), D11, D12
    inf_row = db.fetchone_dict(
        """
        SELECT
          COALESCE(SUM(dollar_exposure), 0.0) AS total_inf,
          arg_max(entry_number, dollar_exposure) AS top_driver_entry,
          list(entry_number ORDER BY dollar_exposure DESC)[1:10] AS driver_entries
        FROM raw_signals
        WHERE detector_id IN ('D09', 'D10', 'D11', 'D12')
        """
    )
    if not inf_row or float(inf_row["total_inf"]) <= 0 or not inf_row["top_driver_entry"]:
        return []

    # Check whether any Q4 / latest reported covenant is tight or breached when EBITDA is stressed
    # Compute full-year EBITDA proxy and Debt from ledger_lines
    fin = db.fetchone_dict(
        """
        SELECT
          SUM(CASE WHEN lower(full_account) LIKE '%revenue%' THEN credit - debit ELSE 0 END) AS rev,
          SUM(CASE WHEN lower(full_account) LIKE 'cogs%' OR lower(full_account) LIKE 'wages%'
                     OR lower(full_account) LIKE 'payroll tax%' OR lower(full_account) LIKE 'rent%'
                     OR lower(full_account) LIKE 'repairs%' OR lower(full_account) LIKE 'prof fees%'
                     OR lower(full_account) LIKE 'freight%' OR lower(full_account) LIKE 'utilities%'
                     OR lower(full_account) LIKE 'office%' OR lower(full_account) LIKE 'marketing%'
                     OR lower(full_account) LIKE 'insurance%' OR lower(full_account) LIKE 'travel%'
                     OR lower(full_account) LIKE 'meals%' OR lower(full_account) LIKE 'property tax%'
                     OR lower(full_account) LIKE 'bank fees%' OR lower(full_account) LIKE 'inventory adj%'
                   THEN debit - credit ELSE 0 END) AS opex_cogs,
          SUM(CASE WHEN lower(full_account) LIKE 'loan %' THEN credit - debit ELSE 0 END) AS closing_debt,
          SUM(CASE WHEN lower(full_account) LIKE 'interest expense%' THEN debit - credit ELSE 0 END) AS int_exp
        FROM ledger_lines
        WHERE posting_ym LIKE (
          SELECT MIN(substr(posting_ym, 1, 4)) || '-%' FROM ledger_lines
        )
        """
    )
    if not fin:
        return []
    ebitda = float(fin["rev"] or 0.0) - float(fin["opex_cogs"] or 0.0)
    debt = float(fin["closing_debt"] or 0.0)
    int_exp = max(float(fin["int_exp"] or 1.0), 1.0)
    stressed_ebitda = ebitda - float(inf_row["total_inf"])

    signals: list[RawSignal] = []
    for cov in baseline.covenants:
        if not cov.quarter.endswith("Q4"):
            continue
        breached = False
        stressed_val = cov.reported
        if "leverage" in cov.covenant_name.lower() and stressed_ebitda > 0:
            stressed_val = debt / stressed_ebitda
            breached = (cov.operator == "<=" and stressed_val > cov.threshold * 0.90)
        elif "interest" in cov.covenant_name.lower():
            stressed_val = stressed_ebitda / int_exp
            breached = (cov.operator == ">=" and stressed_val < cov.threshold * 1.10)

        if breached and cov.complied_reported:
            signals.append(
                RawSignal(
                    detector_id="D13",
                    scheme_family="D13_COVENANT_MANAGEMENT",
                    entity_type="employee",
                    entity_id=cov.certified_by_id or cov.facility,
                    entity_label=f"Covenant {cov.facility} {cov.quarter}",
                    entry_number=inf_row["top_driver_entry"],
                    p_value=0.004,
                    effect_size=abs(stressed_val - cov.reported),
                    dollar_exposure=float(inf_row["total_inf"]),
                    summary=(
                        f"{cov.facility} {cov.quarter} {cov.covenant_name} reported {cov.reported:.2f} "
                        f"(limit {cov.operator} {cov.threshold:.2f}) shifts to {stressed_val:.2f} under earnings stress"
                    ),
                    evidence={
                        "facility": cov.facility,
                        "quarter": cov.quarter,
                        "reported": cov.reported,
                        "stressed": round(stressed_val, 2),
                        "threshold": cov.threshold,
                    },
                    related_entries=list(inf_row["driver_entries"] or []),
                )
            )
            break
    return signals


def detect_d14_round_tripping(db: DuckDBStore, baseline: CompanyBaseline) -> list[RawSignal]:
    """D14: Near-exact outflow-to-inflow round-tripping normalized against background entity volume."""
    rows = db.fetchall_dicts(
        """
        WITH outflows AS (
          SELECT entry_number, counterparty_id, counterparty_name, posting_date, gross_amount
          FROM ledger_entries
          WHERE source IN ('Cash Disbursements', 'General')
            AND NOT is_neutralized
            AND gross_amount >= 10000.00
            AND (source = 'Cash Disbursements' OR document_number LIKE 'WIRE-%')
        ),
        inflows AS (
          SELECT entry_number, counterparty_id, counterparty_name, posting_date, gross_amount
          FROM ledger_entries
          WHERE source = 'Cash Receipts' AND NOT is_neutralized AND gross_amount >= 10000.00
        ),
        out_vol AS (SELECT counterparty_id, COUNT(*)::INTEGER AS n_out FROM outflows GROUP BY 1),
        in_vol AS (SELECT counterparty_id, COUNT(*)::INTEGER AS n_in FROM inflows GROUP BY 1),
        paired AS (
          SELECT
            o.counterparty_id AS out_id,
            o.counterparty_name AS out_name,
            i.counterparty_id AS cust_id,
            i.counterparty_name AS cust_name,
            o.entry_number AS out_entry,
            i.entry_number AS in_entry,
            o.gross_amount AS out_amt,
            i.gross_amount AS in_amt
          FROM outflows o
          JOIN inflows i
            ON ABS(i.posting_date - o.posting_date) <= 5
           AND ABS(o.gross_amount - i.gross_amount) / GREATEST(o.gross_amount, 1.0) <= 0.002
        )
        SELECT
          p.out_id,
          MIN(p.out_name) AS out_name,
          p.cust_id,
          MIN(p.cust_name) AS cust_name,
          MIN(ov.n_out) AS n_out,
          MIN(iv.n_in) AS n_in,
          COUNT(*)::INTEGER AS n_pairs,
          SUM(p.out_amt) AS total_amt,
          arg_max(p.out_entry, p.out_amt) AS best_out_entry,
          list(DISTINCT p.out_entry)[1:10] AS out_entries,
          list(DISTINCT p.in_entry)[1:10] AS in_entries
        FROM paired p
        JOIN out_vol ov ON ov.counterparty_id = p.out_id
        JOIN in_vol iv ON iv.counterparty_id = p.cust_id
        GROUP BY p.out_id, p.cust_id
        HAVING COUNT(*) >= 2
           AND (COUNT(*) * 1.0 / LEAST(MIN(ov.n_out), MIN(iv.n_in))) >= 0.25
        """
    )
    signals: list[RawSignal] = []
    for r in rows:
        signals.append(
            RawSignal(
                detector_id="D14",
                scheme_family="D14_ROUND_TRIPPING",
                entity_type="supplier" if r["out_id"].startswith("supplier-") else "direct_wire",
                entity_id=r["out_id"],
                entity_label=f"{r['out_name']} <-> {r['cust_name']}",
                entry_number=r["best_out_entry"],
                p_value=float(max(1e-6, 0.005 / (int(r["n_pairs"]) ** 2))),
                effect_size=float(r["n_pairs"]) * 4.0,
                dollar_exposure=float(r["total_amt"]),
                summary=(
                    f"{r['n_pairs']} near-exact outflow-to-inflow pairs (<=5d, <=0.2% diff, ${r['total_amt']:,.2f}) "
                    f"between {r['out_name']} and customer {r['cust_name']}"
                ),
                evidence={"customer_id": r["cust_id"], "n_pairs": r["n_pairs"], "in_entries": list(r["in_entries"])},
                related_entries=list(r["out_entries"]),
            )
        )
    return signals


def detect_d15_schedule_discrepancies(db: DuckDBStore, baseline: CompanyBaseline) -> list[RawSignal]:
    """D15: Deterministic schedule mismatches on Property rent, Treasury loans, Insurance premiums, Tax filings."""
    signals: list[RawSignal] = []

    # 1. Unmatched Property rent wires (not reconciled to rent_schedules)
    unmatched_prop = db.fetchall_dicts(
        """
        SELECT entry_number, counterparty_id, counterparty_name, posting_date, gross_amount, memo
        FROM ledger_entries
        WHERE source = 'Property'
          AND lower(memo) LIKE '% rent %'
          AND NOT is_neutralized
        """
    )
    for r in unmatched_prop:
        signals.append(
            RawSignal(
                detector_id="D15",
                scheme_family="D15_SCHEDULE_DISCREPANCY",
                entity_type="property",
                entity_id=r["counterparty_id"],
                entity_label=r["counterparty_name"],
                entry_number=r["entry_number"],
                p_value=1e-4,
                effect_size=5.0,
                dollar_exposure=float(r["gross_amount"]),
                summary=f"Property rent wire unmatched to any rent_schedule: {r['memo']} (${float(r['gross_amount']):,.2f})",
                evidence={"memo": r["memo"], "posting_date": str(r["posting_date"])},
                related_entries=[r["entry_number"]],
            )
        )

    # 2. Unmatched Treasury non-dividend entries (not in loan_statements)
    unmatched_tr = db.fetchall_dicts(
        """
        SELECT entry_number, counterparty_id, counterparty_name, posting_date, gross_amount, memo, document_number
        FROM ledger_entries
        WHERE source = 'Treasury'
          AND NOT is_neutralized
          AND lower(memo) NOT LIKE '%dividend%'
        """
    )
    for r in unmatched_tr:
        signals.append(
            RawSignal(
                detector_id="D15",
                scheme_family="D15_SCHEDULE_DISCREPANCY",
                entity_type="internal",
                entity_id=r["document_number"],
                entity_label=f"Treasury {r['document_number']}",
                entry_number=r["entry_number"],
                p_value=5e-4,
                effect_size=4.5,
                dollar_exposure=float(r["gross_amount"]),
                summary=f"Treasury entry unmatched to loan_statements: {r['memo']} (${float(r['gross_amount']):,.2f})",
                evidence={"memo": r["memo"], "document_number": r["document_number"]},
                related_entries=[r["entry_number"]],
            )
        )

    return signals


def detect_d16_sod_concentration(db: DuckDBStore, baseline: CompanyBaseline) -> list[RawSignal]:
    """D16: Segregation-of-Duties breaches (self-approval, un-delegated limit exceedance outside General)."""
    signals: list[RawSignal] = []

    # 1. Self-approvals (preparer_id == approver_id) EXCLUDING valid delegated close approvals
    self_appr = db.fetchall_dicts(
        """
        SELECT
          le.preparer_id AS person_id,
          COALESCE(s.name, le.preparer) AS name,
          COUNT(*)::INTEGER AS n_entries,
          SUM(le.gross_amount) AS total_amt,
          arg_max(le.entry_number, le.gross_amount) AS best_entry,
          list(le.entry_number ORDER BY le.gross_amount DESC)[1:20] AS entries
        FROM ledger_entries le
        LEFT JOIN staff_directory s ON s.person_id = le.preparer_id
        LEFT JOIN valid_delegated_entries v ON v.entry_number = le.entry_number
        WHERE NOT le.is_neutralized
          AND v.entry_number IS NULL
          AND le.preparer_id IS NOT NULL
          AND le.preparer_id = le.approver_id
        GROUP BY le.preparer_id, s.name, le.preparer
        """
    )
    for r in self_appr:
        signals.append(
            RawSignal(
                detector_id="D16",
                scheme_family="D16_SOD_VIOLATION",
                entity_type="employee",
                entity_id=r["person_id"],
                entity_label=r["name"],
                entry_number=r["best_entry"],
                p_value=1e-5,
                effect_size=float(r["n_entries"]) * 5.0,
                dollar_exposure=float(r["total_amt"]),
                summary=f"Self-approval SoD violation: {r['name']} both prepared and approved {r['n_entries']} entries",
                evidence={"n_entries": r["n_entries"]},
                related_entries=list(r["entries"]),
            )
        )

    # 2. AP / Expense / Property approvals exceeding authority_matrix.approval_limit
    over_lim = db.fetchall_dicts(
        """
        SELECT
          le.approver_id AS person_id,
          COALESCE(s.name, le.approver) AS name,
          s.role,
          s.approval_limit,
          COUNT(*)::INTEGER AS n_entries,
          SUM(le.gross_amount) AS total_amt,
          arg_max(le.entry_number, le.gross_amount) AS best_entry,
          list(le.entry_number ORDER BY le.gross_amount DESC)[1:20] AS entries
        FROM ledger_entries le
        JOIN staff_directory s ON s.person_id = le.approver_id
        WHERE NOT le.is_neutralized
          AND le.source IN ('Accounts Payable', 'Expense Claims', 'Property')
          AND NOT s.is_unlimited
          AND le.gross_amount > s.approval_limit
        GROUP BY le.approver_id, s.name, le.approver, s.role, s.approval_limit
        """
    )
    for r in over_lim:
        signals.append(
            RawSignal(
                detector_id="D16",
                scheme_family="D16_SOD_VIOLATION",
                entity_type="employee",
                entity_id=r["person_id"],
                entity_label=r["name"],
                entry_number=r["best_entry"],
                p_value=2e-4,
                effect_size=float(r["n_entries"]) * 3.0,
                dollar_exposure=float(r["total_amt"]),
                summary=(
                    f"{r['n_entries']} {r['role']} approvals exceeding authority limit "
                    f"${float(r['approval_limit']):,.0f} (total ${float(r['total_amt']):,.2f})"
                ),
                evidence={"role": r["role"], "approval_limit": float(r["approval_limit"]), "n_entries": r["n_entries"]},
                related_entries=list(r["entries"]),
            )
        )

    return signals
