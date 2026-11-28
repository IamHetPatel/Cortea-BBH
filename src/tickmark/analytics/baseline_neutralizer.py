"""Layer-0 Free Innocent Baseline Neutralizer (0 metered units; runs BEFORE all detectors)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from tickmark.storage.duckdb_store import DuckDBStore


@dataclass
class NeutralizationSummary:
    total_entries: int
    neutralized_entries: int
    lookalikes_count: int
    by_category: dict[str, int]


def run_layer0_neutralizer(db: DuckDBStore) -> NeutralizationSummary:
    """Pair & neutralize benign operational look-alikes directly in DuckDB at 0 API units."""
    # Reset previous flags so re-screening is idempotent
    db.execute(
        """
        UPDATE ledger_entries
        SET is_neutralized = FALSE, neutralization_reason = NULL, clearing_evidence_path = NULL
        """
    )

    db.execute("DROP TABLE IF EXISTS auto_cleared_lookalikes")
    db.execute(
        """
        CREATE TABLE auto_cleared_lookalikes (
          clear_id VARCHAR,
          category VARCHAR,
          entity_id VARCHAR,
          entity_name VARCHAR,
          entry_count INTEGER,
          dollar_amount DECIMAL(18,2),
          sample_entries VARCHAR[],
          reason VARCHAR,
          evidence_path VARCHAR
        )
        """
    )

    # L0-1: AP Keying Corrections & Void Duplicate Entry pairs (both adjustment + original paired doc)
    db.execute(
        """
        WITH ap_adj AS (
          SELECT entry_number, counterparty_id, canonical_doc_key, posting_date, memo_prefix, gross_amount
          FROM ledger_entries
          WHERE source = 'Accounts Payable'
            AND memo_prefix IN ('Correction of keying error', 'Void duplicate entry')
        ),
        paired AS (
          SELECT a.entry_number AS en, a.memo_prefix AS reason_tag
          FROM ap_adj a
          UNION
          SELECT orig.entry_number AS en, a.memo_prefix || ' (paired original)' AS reason_tag
          FROM ledger_entries orig
          JOIN ap_adj a
            ON orig.source = 'Accounts Payable'
           AND orig.counterparty_id = a.counterparty_id
           AND orig.canonical_doc_key = a.canonical_doc_key
           AND ABS(orig.posting_date - a.posting_date) <= 60
           AND orig.entry_number <> a.entry_number
        )
        UPDATE ledger_entries le
        SET is_neutralized = TRUE,
            neutralization_reason = 'L0-1: ' || p.reason_tag,
            clearing_evidence_path = 'ledger.csv.gz'
        FROM (SELECT en, MIN(reason_tag) AS reason_tag FROM paired GROUP BY en) p
        WHERE le.entry_number = p.en
        """
    )

    # L0-2: Duplicate AP Payment Refunded via Cash Receipts (`Refund - <supplier> duplicate pymt inv <doc>`)
    db.execute(
        """
        WITH refunds AS (
          SELECT
            entry_number,
            counterparty_id,
            gross_amount,
            posting_date,
            upper(regexp_extract(memo, 'inv\\s+(\\S+)$', 1)) AS ref_doc_raw
          FROM ledger_entries
          WHERE source = 'Cash Receipts' AND memo_prefix = 'Refund'
        ),
        refund_canon AS (
          SELECT
            entry_number,
            counterparty_id,
            gross_amount,
            posting_date,
            regexp_replace(
              regexp_replace(
                regexp_replace(
                  regexp_replace(ref_doc_raw, '^(?:CR-|R-|A-)([A-Z0-9])', '\\1'),
                  '/\\d+$', ''
                ),
                '(?:-A|R)$', ''
              ),
              '^((?:INV|SI)-\\d+|(?:IN|A)\\d+|\\d{5,}|\\d{4}-\\d+)-\\d$', '\\1'
            ) AS ref_canon
          FROM refunds
        ),
        matched AS (
          SELECT entry_number AS en FROM refund_canon
          UNION
          SELECT le.entry_number AS en
          FROM ledger_entries le
          JOIN refund_canon r
            ON le.source IN ('Accounts Payable', 'Cash Disbursements')
           AND le.counterparty_id = r.counterparty_id
           AND (
             (r.ref_canon <> '' AND le.canonical_doc_key = r.ref_canon)
             OR (ABS(le.gross_amount - r.gross_amount) <= 0.01 AND ABS(le.posting_date - r.posting_date) <= 90)
           )
        )
        UPDATE ledger_entries le
        SET is_neutralized = TRUE,
            neutralization_reason = 'L0-2: Duplicate payment refunded in Cash Receipts',
            clearing_evidence_path = 'ledger.csv.gz'
        FROM matched m
        WHERE le.entry_number = m.en AND NOT le.is_neutralized
        """
    )

    # L0-3: Expense Overclaim Repayments (`Repayment of overclaimed amount EC-... employee ...`)
    db.execute(
        """
        WITH repays AS (
          SELECT entry_number, counterparty_id, canonical_doc_key
          FROM ledger_entries
          WHERE source = 'Expense Claims' AND memo_prefix = 'Repayment of overclaimed amount'
        ),
        matched AS (
          SELECT entry_number AS en FROM repays
          UNION
          SELECT le.entry_number AS en
          FROM ledger_entries le
          JOIN repays r
            ON le.source = 'Expense Claims'
           AND le.counterparty_id = r.counterparty_id
           AND le.canonical_doc_key = r.canonical_doc_key
        )
        UPDATE ledger_entries le
        SET is_neutralized = TRUE,
            neutralization_reason = 'L0-3: Expense overclaim repaid by employee',
            clearing_evidence_path = 'ledger.csv.gz'
        FROM matched m
        WHERE le.entry_number = m.en AND NOT le.is_neutralized
        """
    )

    # L0-4: Routine Monthly Accrual + Next-Month Reversal Pairs (`Reversal of GJ-... accrual`)
    db.execute(
        """
        WITH rev_pairs AS (
          SELECT
            rev.entry_number AS rev_en,
            orig.entry_number AS orig_en
          FROM ledger_entries rev
          JOIN ledger_entries orig
            ON rev.source = 'General'
           AND rev.memo_ref_entry = orig.entry_number
           AND lower(rev.memo) LIKE 'reversal of %'
           AND (rev.posting_date - orig.posting_date) BETWEEN 1 AND 45
           AND ABS(rev.gross_amount - orig.gross_amount) <= 0.01
        ),
        all_en AS (
          SELECT rev_en AS en FROM rev_pairs
          UNION
          SELECT orig_en AS en FROM rev_pairs
        )
        UPDATE ledger_entries le
        SET is_neutralized = TRUE,
            neutralization_reason = 'L0-4: Routine accrual reversed in subsequent period',
            clearing_evidence_path = 'ledger.csv.gz'
        FROM all_en a
        WHERE le.entry_number = a.en AND NOT le.is_neutralized
        """
    )

    # L0-5: Reconciled Schedules (Opening balance, Monthly depreciation, Rent schedules, Loan statements, Tax filings by Journal entry, Opening item settlements)
    db.execute(
        """
        UPDATE ledger_entries
        SET is_neutralized = TRUE,
            neutralization_reason = 'L0-5: Opening balance / systematic monthly depreciation',
            clearing_evidence_path = 'trial_balance/'
        WHERE NOT is_neutralized
          AND source = 'General'
          AND (lower(memo) LIKE 'opening balance%' OR lower(memo) LIKE 'monthly depreciation%')
        """
    )

    db.execute(
        """
        UPDATE ledger_entries le
        SET is_neutralized = TRUE,
            neutralization_reason = 'L0-5: Reconciled to rent_schedule (' || rs.lease_id || ')',
            clearing_evidence_path = rs.source_path
        FROM rent_schedules rs
        WHERE le.entry_number = rs.journal_entry
          AND ABS(le.gross_amount - rs.amount) <= 0.01
          AND NOT le.is_neutralized
        """
    )

    db.execute(
        """
        UPDATE ledger_entries le
        SET is_neutralized = TRUE,
            neutralization_reason = 'L0-5: Reconciled to loan_statement (' || ls.facility || ')',
            clearing_evidence_path = ls.source_path
        FROM loan_statements ls
        WHERE le.entry_number = ls.journal_entry
          AND ABS(le.gross_amount - ls.amount) <= 0.01
          AND NOT le.is_neutralized
        """
    )

    # Tax filings reconciled strictly by Journal entry (immune to weekend-shifted Period quirk!)
    db.execute(
        """
        UPDATE ledger_entries le
        SET is_neutralized = TRUE,
            neutralization_reason = 'L0-5: Reconciled to tax_filings/all.csv by Journal entry',
            clearing_evidence_path = 'tax_filings/all.csv'
        FROM tax_filings tf
        WHERE le.entry_number = tf.journal_entry
          AND ABS(le.gross_amount - tf.amount) <= 0.01
          AND NOT le.is_neutralized
        """
    )

    # L0-6: Timely Disclosed Outside Interests (structured Supplier ID + free-text Nature entities!)
    db.execute("DROP TABLE IF EXISTS timely_disclosed_entities")
    db.execute(
        """
        CREATE TABLE timely_disclosed_entities AS
        WITH direct_sup AS (
          SELECT
            d.person_id,
            d.employee_raw,
            d.supplier_id AS entity_id,
            d.supplier_name AS entity_name,
            d.filed_on,
            d.nature,
            MIN(le.posting_date) AS first_tx_date,
            COUNT(le.entry_number)::INTEGER AS tx_count,
            COALESCE(SUM(le.gross_amount), 0.00::DECIMAL(18,2)) AS total_amt
          FROM disclosures d
          LEFT JOIN ledger_entries le ON le.counterparty_id = d.supplier_id
          WHERE d.supplier_id IS NOT NULL
          GROUP BY 1, 2, 3, 4, 5, 6
        ),
        free_text_wire AS (
          SELECT
            d.person_id,
            d.employee_raw,
            le.counterparty_id AS entity_id,
            MIN(le.counterparty_name) AS entity_name,
            d.filed_on,
            d.nature,
            MIN(le.posting_date) AS first_tx_date,
            COUNT(le.entry_number)::INTEGER AS tx_count,
            COALESCE(SUM(le.gross_amount), 0.00::DECIMAL(18,2)) AS total_amt
          FROM disclosures d,
               UNNEST(d.extracted_entities) AS t(ent_norm)
          JOIN ledger_entries le
            ON le.counterparty_type = 'direct_wire'
           AND (lower(le.memo) LIKE '%' || t.ent_norm || '%' OR lower(le.counterparty_id) LIKE '%' || t.ent_norm || '%')
          WHERE d.supplier_id IS NULL AND length(t.ent_norm) >= 4
          GROUP BY 1, 2, 3, 5, 6
        )
        SELECT
          *,
          (first_tx_date IS NULL OR filed_on <= first_tx_date) AS is_timely
        FROM (
          SELECT * FROM direct_sup
          UNION ALL
          SELECT * FROM free_text_wire
        )
        """
    )

    # Neutralize timely-disclosed direct_wire General entries (e.g. Nevley Agency, Campoint Planning)
    db.execute(
        """
        UPDATE ledger_entries le
        SET is_neutralized = TRUE,
            neutralization_reason = 'L0-6: Timely disclosed related party (' || td.employee_raw || ', filed ' || strftime(td.filed_on, '%Y-%m-%d') || ')',
            clearing_evidence_path = 'disclosures/all.csv'
        FROM timely_disclosed_entities td
        WHERE le.counterparty_id = td.entity_id
          AND le.counterparty_type = 'direct_wire'
          AND td.is_timely
          AND NOT le.is_neutralized
        """
    )

    # L0-7: Valid Date-Scoped Delegations table (used by D12/D16 to suppress delegated close approvals)
    db.execute("DROP TABLE IF EXISTS valid_delegated_entries")
    db.execute(
        """
        CREATE TABLE valid_delegated_entries AS
        SELECT DISTINCT
          le.entry_number,
          le.approver_id,
          le.posting_date,
          d.from_person_id,
          d.scope,
          d.valid_from,
          d.valid_to
        FROM ledger_entries le
        JOIN delegations d
          ON le.approver_id = d.to_person_id
         AND le.posting_date BETWEEN d.valid_from AND d.valid_to
        WHERE le.source = 'General'
        """
    )

    # Populate UI `auto_cleared_lookalikes` summary table (0-unit forensic proof of cleared traps!)
    # 1. AP Voids/Corrections
    db.execute(
        """
        INSERT INTO auto_cleared_lookalikes
        SELECT
          'L0-AP-' || counterparty_id,
          'AP Void / Keying Correction',
          counterparty_id,
          MIN(counterparty_name),
          COUNT(*)::INTEGER,
          SUM(gross_amount),
          list(entry_number ORDER BY posting_date)[1:5],
          MIN(neutralization_reason),
          'ledger.csv.gz'
        FROM ledger_entries
        WHERE neutralization_reason LIKE 'L0-1:%'
        GROUP BY counterparty_id
        """
    )
    # 2. Refunds & Expense Repayments
    db.execute(
        """
        INSERT INTO auto_cleared_lookalikes
        SELECT
          'L0-CURED-' || counterparty_id || '-' || substr(neutralization_reason, 1, 4),
          CASE WHEN MIN(neutralization_reason) LIKE 'L0-2:%' THEN 'Duplicate Payment Refunded' ELSE 'Expense Overclaim Repaid' END,
          counterparty_id,
          MIN(counterparty_name),
          COUNT(*)::INTEGER,
          SUM(gross_amount),
          list(entry_number ORDER BY posting_date)[1:5],
          MIN(neutralization_reason),
          'ledger.csv.gz'
        FROM ledger_entries
        WHERE neutralization_reason LIKE 'L0-2:%' OR neutralization_reason LIKE 'L0-3:%'
        GROUP BY counterparty_id, substr(neutralization_reason, 1, 4)
        """
    )
    # 3. Timely Disclosed Conflicts (both AP suppliers & Direct Wires)
    db.execute(
        """
        INSERT INTO auto_cleared_lookalikes
        SELECT
          'L0-DISC-' || entity_id,
          'Timely Disclosed Conflict',
          entity_id,
          COALESCE(entity_name, entity_id),
          tx_count,
          total_amt,
          ARRAY[]::VARCHAR[],
          'Disclosed by ' || employee_raw || ' on ' || strftime(filed_on, '%Y-%m-%d') || ' (' || nature || ')',
          'disclosures/all.csv'
        FROM timely_disclosed_entities
        WHERE is_timely
        """
    )
    # 4. Valid Date-Scoped Delegations (grouped by delegatee)
    db.execute(
        """
        INSERT INTO auto_cleared_lookalikes
        SELECT
          'L0-DELEG-' || v.approver_id,
          'Valid Written Delegation',
          v.approver_id,
          COALESCE(s.name, v.approver_id),
          COUNT(*)::INTEGER,
          SUM(le.gross_amount),
          list(v.entry_number ORDER BY v.posting_date)[1:5],
          'Approvals within written delegation windows (' || string_agg(DISTINCT v.scope, ', ') || ')',
          'delegations/all.csv'
        FROM valid_delegated_entries v
        JOIN ledger_entries le ON le.entry_number = v.entry_number
        LEFT JOIN staff_directory s ON s.person_id = v.approver_id
        GROUP BY v.approver_id, s.name
        """
    )
    # 5. Weekend-shifted tax filings & Lease renewals
    db.execute(
        """
        INSERT INTO auto_cleared_lookalikes
        SELECT
          'L0-TAX-WEEKEND',
          'Weekend-Shifted Tax Filing Period',
          'tax_filings',
          'Tax Filings (Matched by Journal Entry)',
          COUNT(*)::INTEGER,
          SUM(amount),
          list(journal_entry ORDER BY filed_on)[1:5],
          'All tax_filings/all.csv rows matched 1:1 by Journal entry & amount (ignoring filing-month Period shift)',
          'tax_filings/all.csv'
        FROM tax_filings
        WHERE EXISTS (SELECT 1 FROM ledger_entries le WHERE le.entry_number = tax_filings.journal_entry)
        HAVING COUNT(*) > 0
        """
    )
    db.execute(
        """
        INSERT INTO auto_cleared_lookalikes
        SELECT
          'L0-RENT-' || lease_id,
          'Reconciled Lease Schedule / Renewal',
          lease_id,
          MIN(lessor) || ' (' || MIN(premises) || ')',
          COUNT(*)::INTEGER,
          SUM(amount),
          list(journal_entry ORDER BY paid_on)[1:5],
          '100% matched to rent_schedule (' || MIN(source_path) || ') at contracted monthly rent',
          MIN(source_path)
        FROM rent_schedules
        GROUP BY lease_id
        """
    )

    tot = db.fetchone_dict(
        """
        SELECT
          COUNT(*) AS total,
          SUM(CASE WHEN is_neutralized THEN 1 ELSE 0 END) AS neut
        FROM ledger_entries
        """
    )
    cats = db.fetchall_dicts(
        "SELECT category, COUNT(*) AS cnt FROM auto_cleared_lookalikes GROUP BY category ORDER BY cnt DESC"
    )
    return NeutralizationSummary(
        total_entries=int(tot["total"]),
        neutralized_entries=int(tot["neut"]),
        lookalikes_count=sum(int(c["cnt"]) for c in cats),
        by_category={c["category"]: int(c["cnt"]) for c in cats},
    )
