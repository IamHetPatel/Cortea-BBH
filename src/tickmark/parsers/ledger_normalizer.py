"""Streamed DuckDB ledger & company-records ingest with strict normalization and TB reconciliation."""

from __future__ import annotations

import hashlib
import json
import re
import time
import zipfile
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from tickmark.config import DatasetName, Settings, get_settings
from tickmark.parsers.csv_parser import parse_csv_file
from tickmark.parsers.dates import (
    extract_customer_id,
    extract_person_id,
    extract_supplier_id,
    normalize_name,
    parse_date,
    parse_decimal,
)
from tickmark.parsers.html_parser import parse_html_file
from tickmark.parsers.pdf_vision_parser import parse_pdf_file
from tickmark.parsers.policy_extractor import (
    CompanyBaseline,
    extract_company_baseline,
    extract_free_text_entities,
)
from tickmark.storage.duckdb_store import DuckDBStore
from tickmark.storage.sqlite_store import SQLiteStore


@dataclass
class IngestReport:
    dataset: str
    wall_seconds: float
    ledger_lines: int
    ledger_entries: int
    unbalanced_entries: int
    parent_mismatch_lines: int
    non_posted_lines: int
    tb_accounts_checked: int
    tb_max_abs_diff: float
    account_join_pct: float
    preparer_join_pct: float
    approver_join_pct: float
    ap_supplier_join_pct: float
    customer_join_pct: float
    records_parsed: int
    records_errors: int
    further_pages_warnings: list[str]
    baseline: CompanyBaseline


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def ensure_records_extracted(settings: Settings, dataset: DatasetName) -> Path:
    rec_dir = settings.records_dir(dataset)
    rec_zip = settings.records_zip_path(dataset)
    if rec_dir.exists() and (rec_dir / "index.csv").exists():
        return rec_dir
    if not rec_zip.exists():
        raise FileNotFoundError(f"Missing records archive: {rec_zip}")
    rec_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(rec_zip, "r") as zf:
        zf.extractall(rec_dir)
    return rec_dir


def _load_master_tables(db: DuckDBStore, rec_dir: Path, baseline: CompanyBaseline) -> None:
    # 1. Authority matrix & Access rights
    auth_path = rec_dir / "authority_matrix" / "all.csv"
    if not auth_path.exists():
        auth_path = rec_dir / "company" / "authority-matrix.csv"
    auth_csv = parse_csv_file(auth_path)
    db.execute(
        """
        CREATE TABLE authority_matrix (
          role VARCHAR,
          title VARCHAR,
          title_norm VARCHAR,
          approval_limit DECIMAL(18,2),
          is_unlimited BOOLEAN,
          scope VARCHAR
        )
        """
    )
    title_to_role: dict[str, tuple[str, Decimal | None, bool]] = {}
    auth_rows = []
    for r in auth_csv.rows:
        lim_raw = r["Approval limit"].strip()
        is_unlim = lim_raw.lower() == "unlimited"
        lim_val = None if is_unlim else (parse_decimal(lim_raw) or Decimal("0.00"))
        tnorm = normalize_name(r["Title"])
        title_to_role[tnorm] = (r["Role"].strip(), lim_val, is_unlim)
        auth_rows.append((r["Role"].strip(), r["Title"].strip(), tnorm, lim_val, is_unlim, r["Scope"].strip()))
    db.executemany("INSERT INTO authority_matrix VALUES (?, ?, ?, ?, ?, ?)", auth_rows)

    ar_path = rec_dir / "access_rights" / "all.csv"
    if not ar_path.exists():
        ar_path = rec_dir / "company" / "access-rights.csv"
    ar_csv = parse_csv_file(ar_path)
    db.execute("CREATE TABLE access_rights (role VARCHAR, title VARCHAR, right_name VARCHAR)")
    db.executemany(
        "INSERT INTO access_rights VALUES (?, ?, ?)",
        [(r["Role"].strip(), r["Title"].strip(), r["Right"].strip()) for r in ar_csv.rows],
    )

    # 2. Staff directory (bridges p-NNNNN <-> 6-digit Employee no <-> Name)
    staff_csv = parse_csv_file(rec_dir / "company" / "staff-directory.csv")
    db.execute(
        """
        CREATE TABLE staff_directory (
          person_id VARCHAR PRIMARY KEY,
          employee_no VARCHAR,
          name VARCHAR,
          name_norm VARCHAR,
          title VARCHAR,
          role VARCHAR,
          department VARCHAR,
          site VARCHAR,
          manager_id VARCHAR,
          approval_limit DECIMAL(18,2),
          is_unlimited BOOLEAN
        )
        """
    )
    staff_rows = []
    for r in staff_csv.rows:
        tnorm = normalize_name(r["Title"])
        if tnorm in title_to_role:
            role, lim, is_unlim = title_to_role[tnorm]
        else:
            # Unlisted production/engineering titles roll up to role 'staff' (0.00 limit)
            role, lim, is_unlim = "staff", Decimal("0.00"), False
        mgr = r["Manager"].strip() or None
        if mgr == "-":
            mgr = None
        staff_rows.append(
            (
                r["Person ID"].strip(),
                r["Employee no"].strip(),
                r["Name"].strip(),
                normalize_name(r["Name"]),
                r["Title"].strip(),
                role,
                r["Department"].strip(),
                r["Site"].strip(),
                mgr,
                lim,
                is_unlim,
            )
        )
    db.executemany("INSERT INTO staff_directory VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", staff_rows)

    # 3. Suppliers & Customers & Chart of Accounts & Item Master
    sup_csv = parse_csv_file(rec_dir / "company" / "supplier-list.csv")
    db.execute(
        "CREATE TABLE suppliers (supplier_id VARCHAR PRIMARY KEY, name VARCHAR, name_norm VARCHAR, category VARCHAR, city VARCHAR)"
    )
    db.executemany(
        "INSERT INTO suppliers VALUES (?, ?, ?, ?, ?)",
        [
            (r["Supplier ID"].strip(), r["Name"].strip(), normalize_name(r["Name"]), r["Category"].strip(), r["City"].strip())
            for r in sup_csv.rows
        ],
    )

    cust_csv = parse_csv_file(rec_dir / "company" / "customer-list.csv")
    db.execute(
        "CREATE TABLE customers (customer_id VARCHAR PRIMARY KEY, name VARCHAR, name_norm VARCHAR, city VARCHAR)"
    )
    db.executemany(
        "INSERT INTO customers VALUES (?, ?, ?, ?)",
        [
            (r["Customer ID"].strip(), r["Name"].strip(), normalize_name(r["Name"]), r["City"].strip())
            for r in cust_csv.rows
        ],
    )

    coa_csv = parse_csv_file(rec_dir / "chart_of_accounts" / "all.csv")
    db.execute(
        "CREATE TABLE chart_of_accounts (account_code VARCHAR PRIMARY KEY, account_name VARCHAR, full_account VARCHAR)"
    )
    db.executemany(
        "INSERT INTO chart_of_accounts VALUES (?, ?, ?)",
        [(r["Account"].strip(), r["Name"].strip(), f"{r['Account'].strip()} {r['Name'].strip()}") for r in coa_csv.rows],
    )

    im_path = rec_dir / "item_master" / "list.csv"
    db.execute(
        "CREATE TABLE item_master (item VARCHAR, description VARCHAR, unit VARCHAR, standard_cost DECIMAL(18,2), stocked_at VARCHAR, reorder_qty INTEGER)"
    )
    if im_path.exists():
        im_csv = parse_csv_file(im_path)
        db.executemany(
            "INSERT INTO item_master VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    r["Item"].strip(),
                    r["Description"].strip(),
                    r["Unit"].strip(),
                    parse_decimal(r["Standard cost"]) or Decimal("0.00"),
                    r["Stocked at"].strip(),
                    int(r["Reorder quantity"]) if r["Reorder quantity"].strip().isdigit() else 0,
                )
                for r in im_csv.rows
            ],
        )

    # 4. Delegations & Disclosures & Opening items
    del_csv = parse_csv_file(rec_dir / "delegations" / "all.csv")
    db.execute(
        "CREATE TABLE delegations (from_person_id VARCHAR, to_person_id VARCHAR, valid_from DATE, valid_to DATE, scope VARCHAR)"
    )
    db.executemany(
        "INSERT INTO delegations VALUES (?, ?, ?, ?, ?)",
        [
            (
                extract_person_id(r["From"]),
                extract_person_id(r["To"]),
                parse_date(r["Valid from"]),
                parse_date(r["Valid to"]),
                r["Scope"].strip(),
            )
            for r in del_csv.rows
        ],
    )

    disc_csv = parse_csv_file(rec_dir / "disclosures" / "all.csv")
    db.execute(
        """
        CREATE TABLE disclosures (
          filed_on DATE,
          person_id VARCHAR,
          employee_raw VARCHAR,
          supplier_name VARCHAR,
          supplier_id VARCHAR,
          nature VARCHAR,
          extracted_entities VARCHAR[]
        )
        """
    )
    disc_rows = []
    for r in disc_csv.rows:
        sup_id = r["Supplier ID"].strip()
        sup_id = None if sup_id in ("", "-") else sup_id
        sup_name = r["Supplier"].strip()
        sup_name = None if sup_name in ("", "-") else sup_name
        extracted = extract_free_text_entities(r["Nature"])
        disc_rows.append(
            (
                parse_date(r["Filed on"]),
                extract_person_id(r["Employee"]),
                r["Employee"].strip(),
                sup_name,
                sup_id,
                r["Nature"].strip(),
                [normalize_name(e) for e in extracted],
            )
        )
    db.executemany("INSERT INTO disclosures VALUES (?, ?, ?, ?, ?, ?, ?)", disc_rows)

    oi_path = rec_dir / "opening_items" / "all.csv"
    db.execute(
        "CREATE TABLE opening_items (item_type VARCHAR, party_raw VARCHAR, party_id VARCHAR, document VARCHAR, doc_date DATE, amount DECIMAL(18,2), settled_by VARCHAR)"
    )
    if oi_path.exists():
        oi_csv = parse_csv_file(oi_path)
        db.executemany(
            "INSERT INTO opening_items VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (
                    r["Type"].strip(),
                    r["Party"].strip(),
                    extract_supplier_id(r["Party"]) or extract_customer_id(r["Party"]),
                    r["Document"].strip(),
                    parse_date(r["Document date"]),
                    parse_decimal(r["Amount"]) or Decimal("0.00"),
                    r["Settled by"].strip(),
                )
                for r in oi_csv.rows
            ],
        )

    # 5. Schedules: Trial balance, Rent schedules, Loan statements, Tax filings, Insurance, Covenants, Policy rules
    db.execute(
        "CREATE TABLE trial_balance_lines (period_file VARCHAR, full_account VARCHAR, opening_balance DECIMAL(18,2), debits DECIMAL(18,2), credits DECIMAL(18,2), closing_balance DECIMAL(18,2))"
    )
    tb_dir = rec_dir / "trial_balance"
    if tb_dir.exists():
        tb_rows = []
        for f in sorted(tb_dir.glob("*.csv")):
            pc = parse_csv_file(f)
            for r in pc.rows:
                tb_rows.append(
                    (
                        f.stem,
                        r["Account"].strip(),
                        parse_decimal(r["Opening balance"]) or Decimal("0.00"),
                        parse_decimal(r["Debits"]) or Decimal("0.00"),
                        parse_decimal(r["Credits"]) or Decimal("0.00"),
                        parse_decimal(r["Closing balance"]) or Decimal("0.00"),
                    )
                )
        db.executemany("INSERT INTO trial_balance_lines VALUES (?, ?, ?, ?, ?, ?)", tb_rows)

    db.execute(
        "CREATE TABLE rent_schedules (lease_id VARCHAR, lessor VARCHAR, premises VARCHAR, monthly_rent DECIMAL(18,2), period VARCHAR, paid_on DATE, amount DECIMAL(18,2), journal_entry VARCHAR, source_path VARCHAR)"
    )
    rent_dir = rec_dir / "rent_schedule"
    if rent_dir.exists():
        r_rows = []
        for f in sorted(rent_dir.glob("*.csv")):
            pc = parse_csv_file(f)
            lease_id = pc.banner_first("Lease", f.stem) or f.stem
            lessor = pc.banner_first("Lessor", "") or ""
            premises = pc.banner_first("Premises", "") or ""
            monthly = parse_decimal(pc.banner_first("Monthly rent")) or Decimal("0.00")
            rel = str(f.relative_to(rec_dir))
            for r in pc.rows:
                r_rows.append(
                    (
                        lease_id,
                        lessor,
                        premises,
                        monthly,
                        r["Period"].strip(),
                        parse_date(r["Paid on"]),
                        parse_decimal(r["Amount"]) or Decimal("0.00"),
                        r["Journal entry"].strip(),
                        rel,
                    )
                )
        db.executemany("INSERT INTO rent_schedules VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)", r_rows)

    db.execute(
        "CREATE TABLE loan_statements (facility VARCHAR, lender VARCHAR, ledger_account VARCHAR, tx_date DATE, journal_entry VARCHAR, tx_type VARCHAR, period VARCHAR, due_on DATE, amount DECIMAL(18,2), principal_balance DECIMAL(18,2), source_path VARCHAR)"
    )
    loan_dir = rec_dir / "loan_statement"
    if loan_dir.exists():
        l_rows = []
        for f in sorted(loan_dir.glob("*.csv")):
            pc = parse_csv_file(f)
            fac = pc.banner_first("Facility", f.stem) or f.stem
            lender = pc.banner_first("Lender", "") or ""
            acct = pc.banner_first("Ledger account", "") or ""
            rel = str(f.relative_to(rec_dir))
            for r in pc.rows:
                l_rows.append(
                    (
                        fac,
                        lender,
                        acct,
                        parse_date(r["Date"]),
                        r["Journal entry"].strip(),
                        r["Type"].strip(),
                        r["Period"].strip(),
                        parse_date(r["Due on"]),
                        parse_decimal(r["Amount"]) or Decimal("0.00"),
                        parse_decimal(r["Principal balance"]) or Decimal("0.00"),
                        rel,
                    )
                )
        db.executemany("INSERT INTO loan_statements VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", l_rows)

    db.execute(
        "CREATE TABLE tax_filings (filed_on DATE, tax_type VARCHAR, period VARCHAR, tax_authority VARCHAR, amount DECIMAL(18,2), journal_entry VARCHAR)"
    )
    tax_path = rec_dir / "tax_filings" / "all.csv"
    if tax_path.exists():
        t_csv = parse_csv_file(tax_path)
        db.executemany(
            "INSERT INTO tax_filings VALUES (?, ?, ?, ?, ?, ?)",
            [
                (
                    parse_date(r["Filed on"]),
                    r["Tax"].strip(),
                    r["Period"].strip(),
                    r["Tax authority"].strip(),
                    parse_decimal(r["Amount"]) or Decimal("0.00"),
                    r["Journal entry"].strip(),
                )
                for r in t_csv.rows
            ],
        )

    db.execute(
        "CREATE TABLE insurance_policies (policy_no VARCHAR, insurer VARCHAR, annual_premium DECIMAL(18,2), source_path VARCHAR)"
    )
    ins_dir = rec_dir / "insurance_policy"
    if ins_dir.exists():
        ins_rows = []
        for f in sorted(ins_dir.iterdir()):
            if not f.is_file():
                continue
            rel = str(f.relative_to(rec_dir))
            txt = parse_html_file(f).plain_text if f.suffix.lower() == ".html" else parse_pdf_file(f).text
            m_prem = re.search(r"(?:Annual\s+premium|Premium)[^\d]{0,20}(?:USD\s*)?([\d,]+(?:\.\d{2})?)", txt, re.IGNORECASE)
            m_ins = re.search(r"(?:Insurer|Underwriter|Issued by)[:\s]+([^\n]+)", txt, re.IGNORECASE)
            prem = parse_decimal(m_prem.group(1)) if m_prem else Decimal("0.00")
            ins_rows.append((f.stem, m_ins.group(1).strip() if m_ins else "", prem, rel))
        db.executemany("INSERT INTO insurance_policies VALUES (?, ?, ?, ?)", ins_rows)

    db.execute(
        "CREATE TABLE covenants (facility VARCHAR, quarter VARCHAR, covenant_name VARCHAR, operator VARCHAR, threshold DOUBLE, reported DOUBLE, complied_reported BOOLEAN, certified_by_id VARCHAR, source_path VARCHAR)"
    )
    db.executemany(
        "INSERT INTO covenants VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                c.facility,
                c.quarter,
                c.covenant_name,
                c.operator,
                c.threshold,
                c.reported,
                c.complied_reported,
                c.certified_by_id,
                c.source_path,
            )
            for c in baseline.covenants
        ],
    )

    db.execute(
        "CREATE TABLE policy_rules (policy_id VARCHAR, section_key VARCHAR, value_raw VARCHAR, numeric_val DOUBLE)"
    )
    db.executemany(
        "INSERT INTO policy_rules VALUES (?, ?, ?, ?)",
        [(r.policy_id, r.section_key, r.value_raw, r.numeric_val) for r in baseline.policy_rules],
    )

    db.execute("CREATE TABLE baseline_meta (key VARCHAR PRIMARY KEY, val_json VARCHAR)")
    db.execute("INSERT INTO baseline_meta VALUES ('company_baseline', ?)", [baseline.model_dump_json()])


def _load_ledger_sql(db: DuckDBStore, ledger_path: Path) -> None:
    """Native DuckDB streaming load + vectorized SQL normalization (handles 1M+ rows in seconds)."""
    lp = str(ledger_path).replace("'", "''")
    db.execute(
        f"""
        CREATE TABLE ledger_lines AS
        WITH raw AS (
          SELECT * FROM read_csv(
            '{lp}',
            header = true,
            all_varchar = true,
            auto_detect = false,
            columns = {{
              'Entry number': 'VARCHAR',
              'Line': 'VARCHAR',
              'Line ID': 'VARCHAR',
              'Parent line ID': 'VARCHAR',
              'Posting date': 'VARCHAR',
              'Source': 'VARCHAR',
              'Document number': 'VARCHAR',
              'Memo': 'VARCHAR',
              'Account': 'VARCHAR',
              'Debit': 'VARCHAR',
              'Credit': 'VARCHAR',
              'Preparer': 'VARCHAR',
              'Approver': 'VARCHAR',
              'Status': 'VARCHAR',
              'Company': 'VARCHAR',
              'Company code': 'VARCHAR',
              'Preparer ID': 'VARCHAR',
              'Approver ID': 'VARCHAR'
            }}
          )
        ),
        parsed AS (
          SELECT
            trim("Entry number") AS entry_number,
            CAST(trim("Line") AS INTEGER) AS line_no,
            trim("Line ID") AS line_id,
            trim("Parent line ID") AS parent_line_id,
            COALESCE(
              try_strptime(trim("Posting date"), '%m/%d/%Y')::DATE,
              try_strptime(trim("Posting date"), '%Y-%m-%d')::DATE
            ) AS posting_date,
            trim("Source") AS source,
            trim("Document number") AS document_number,
            trim("Memo") AS memo,
            trim("Account") AS account_raw,
            regexp_replace(trim("Account"), '^Source account\\s+', '') AS full_account,
            COALESCE(TRY_CAST(NULLIF(trim("Debit"), '') AS DECIMAL(18,2)), 0.00::DECIMAL(18,2)) AS debit,
            COALESCE(TRY_CAST(NULLIF(trim("Credit"), '') AS DECIMAL(18,2)), 0.00::DECIMAL(18,2)) AS credit,
            trim("Preparer") AS preparer,
            NULLIF(trim("Preparer ID"), '') AS preparer_id,
            NULLIF(trim("Approver"), '') AS approver,
            NULLIF(trim("Approver ID"), '') AS approver_id,
            trim("Status") AS status,
            trim("Company") AS company,
            trim("Company code") AS company_code
          FROM raw
        ),
        enriched AS (
          SELECT
            p.*,
            strftime(p.posting_date, '%Y-%m') AS posting_ym,
            p.debit - p.credit AS amount_signed,
            (p.parent_line_id <> p.line_id) AS is_parent_mismatch,
            (lower(p.status) <> 'posted') AS is_non_posted,
            -- Strip leading AP correction/void prefix for clean supplier joining
            CASE
              WHEN p.memo LIKE 'Correction of keying error - %' THEN 'Correction of keying error'
              WHEN p.memo LIKE 'Void duplicate entry - %' THEN 'Void duplicate entry'
              WHEN p.memo LIKE 'Refund - %' THEN 'Refund'
              WHEN p.memo LIKE 'Repayment of overclaimed amount %' THEN 'Repayment of overclaimed amount'
              ELSE NULL
            END AS memo_prefix,
            -- Extract raw counterparty string per Source schema
            CASE
              WHEN p.source = 'Accounts Payable' THEN
                regexp_extract(
                  regexp_replace(p.memo, '^(?:Correction of keying error|Void duplicate entry) - ', ''),
                  '^(.+?) inv \\S+$', 1
                )
              WHEN p.source = 'Cash Disbursements' THEN
                regexp_extract(p.memo, '^AP pymt - (.+?) inv \\S+$', 1)
              WHEN p.source = 'Sales' THEN
                COALESCE(
                  NULLIF(regexp_extract(p.memo, '^(.+?) inv INV-\\d+ SR \\d+$', 1), ''),
                  NULLIF(regexp_extract(p.memo, '^(.+?) credit note CN-\\d+$', 1), '')
                )
              WHEN p.source = 'Cash Receipts' THEN
                COALESCE(
                  NULLIF(regexp_extract(p.memo, '^Deposit - (.+)$', 1), ''),
                  NULLIF(regexp_extract(p.memo, '^Refund - (.+?) duplicate pymt', 1), '')
                )
              WHEN p.source = 'Property' THEN
                COALESCE(
                  NULLIF(regexp_extract(p.memo, '^Wire payment - (.+?) (?:rent|purchase|property tax)', 1), ''),
                  NULLIF(regexp_extract(p.memo, '^Wire payment - (.+)$', 1), '')
                )
              WHEN p.source = 'General' AND p.document_number LIKE 'WIRE-%' THEN
                COALESCE(
                  NULLIF(regexp_extract(p.memo, '^Wire payment - ([^-]+?)(?:\\s+(?:settlement|insurance|monthly|service|membership|rent|per agreement|retainer|payroll|sales tax|tax).*)?$', 1), ''),
                  NULLIF(regexp_extract(p.memo, '^([^\\-]+?)\\s+-\\s+', 1), ''),
                  p.memo
                )
              ELSE NULL
            END AS counterparty_raw,
            -- Extract 6-digit employee number when present in Payroll / Expense Claims / Sales SR
            COALESCE(
              NULLIF(regexp_extract(p.memo, 'employee (\\d+)', 1), ''),
              NULLIF(regexp_extract(p.memo, ' SR (\\d+)$', 1), '')
            ) AS memo_emp_no,
            NULLIF(regexp_extract(p.memo, '(GJ-\\d{{4}}-\\d{{7}})', 1), '') AS memo_ref_entry,
            -- Canonical document key: for Cash Disbursements use the invoice doc from memo (`inv <doc>`)
            CASE
              WHEN p.document_number LIKE 'Not applicable%' THEN p.document_number
              WHEN p.source = 'Cash Disbursements' AND regexp_extract(p.memo, ' inv (\\S+)$', 1) <> '' THEN
                regexp_replace(
                  regexp_replace(
                    regexp_replace(
                      regexp_replace(upper(regexp_extract(p.memo, ' inv (\\S+)$', 1)), '^(?:CR-|R-|A-)([A-Z0-9])', '\\1'),
                      '/\\d+$', ''
                    ),
                    '(?:-A|R)$', ''
                  ),
                  '^((?:INV|SI)-\\d+|(?:IN|A)\\d+|\\d{{5,}}|\\d{{4}}-\\d+)-\\d$', '\\1'
                )
              ELSE
                regexp_replace(
                  regexp_replace(
                    regexp_replace(
                      regexp_replace(upper(p.document_number), '^(?:CR-|R-|A-)([A-Z0-9])', '\\1'),
                      '/\\d+$', ''
                    ),
                    '(?:-A|R)$', ''
                  ),
                  '^((?:INV|SI)-\\d+|(?:IN|A)\\d+|\\d{{5,}}|\\d{{4}}-\\d+)-\\d$', '\\1'
                )
            END AS canonical_doc_key
          FROM parsed p
        )
        SELECT
          e.*,
          c.account_code,
          c.account_name
        FROM enriched e
        LEFT JOIN chart_of_accounts c ON e.full_account = c.full_account
        """
    )

    # Materialize 1-row-per-entry rollup table with normalized master joins
    db.execute(
        """
        CREATE TABLE ledger_entries AS
        WITH entry_agg AS (
          SELECT
            entry_number,
            MIN(posting_date) AS posting_date,
            MIN(posting_ym) AS posting_ym,
            CAST(isodow(MIN(posting_date)) AS INTEGER) AS dow,
            MIN(source) AS source,
            MIN(document_number) AS document_number,
            MIN(canonical_doc_key) AS canonical_doc_key,
            MIN(memo) AS memo,
            MIN(memo_prefix) AS memo_prefix,
            MIN(counterparty_raw) AS counterparty_raw,
            MIN(memo_emp_no) AS memo_emp_no,
            MIN(memo_ref_entry) AS memo_ref_entry,
            SUM(debit) AS gross_amount,
            SUM(credit) AS total_credit,
            list(DISTINCT full_account ORDER BY full_account) FILTER (WHERE debit > 0) AS dr_accounts,
            list(DISTINCT full_account ORDER BY full_account) FILTER (WHERE credit > 0) AS cr_accounts,
            COUNT(*)::INTEGER AS line_count,
            MIN(preparer) AS preparer,
            MIN(preparer_id) AS preparer_id,
            MIN(approver) AS approver,
            MIN(approver_id) AS approver_id,
            BOOL_OR(is_parent_mismatch) AS has_parent_mismatch,
            BOOL_OR(is_non_posted) AS has_non_posted
          FROM ledger_lines
          GROUP BY entry_number
        ),
        normed AS (
          SELECT
            ea.*,
            trim(regexp_replace(lower(COALESCE(ea.counterparty_raw, '')), '[^a-z0-9]+', ' ', 'g')) AS cp_norm,
            ea.source || '|' || array_to_string(COALESCE(ea.dr_accounts, []), ',') || '|' || array_to_string(COALESCE(ea.cr_accounts, []), ',') AS acct_signature
          FROM entry_agg ea
        ),
        sup_dedup AS (
          SELECT name_norm, MIN(supplier_id) AS supplier_id, MIN(name) AS name FROM suppliers GROUP BY name_norm
        ),
        cust_dedup AS (
          SELECT name_norm, MIN(customer_id) AS customer_id, MIN(name) AS name FROM customers GROUP BY name_norm
        ),
        staff_emp AS (
          SELECT employee_no, MIN(person_id) AS person_id, MIN(name) AS name FROM staff_directory GROUP BY employee_no
        )
        SELECT
          n.entry_number,
          n.posting_date,
          n.posting_ym,
          n.dow,
          n.source,
          n.document_number,
          n.canonical_doc_key,
          n.memo,
          n.memo_prefix,
          n.memo_emp_no,
          n.memo_ref_entry,
          CASE
            WHEN n.source IN ('Accounts Payable', 'Cash Disbursements') AND s.supplier_id IS NOT NULL THEN s.supplier_id
            WHEN n.source IN ('Sales', 'Cash Receipts') AND c.customer_id IS NOT NULL THEN c.customer_id
            WHEN n.source = 'Cash Receipts' AND n.memo_prefix = 'Refund' AND s.supplier_id IS NOT NULL THEN s.supplier_id
            WHEN n.source IN ('Payroll', 'Expense Claims') AND se.person_id IS NOT NULL THEN se.person_id
            WHEN n.source = 'General' AND n.document_number LIKE 'WIRE-%' AND s.supplier_id IS NOT NULL THEN s.supplier_id
            WHEN n.source = 'General' AND n.document_number LIKE 'WIRE-%' THEN 'wire:' || COALESCE(NULLIF(n.cp_norm, ''), lower(n.document_number))
            WHEN n.source = 'Property' THEN 'prop:' || COALESCE(NULLIF(n.cp_norm, ''), lower(n.document_number))
            WHEN n.source = 'Inventory' AND n.document_number LIKE 'SC-%' THEN regexp_extract(n.document_number, '(SITE-\\d+)', 1)
            ELSE COALESCE(n.preparer_id, 'system')
          END AS counterparty_id,
          CASE
            WHEN n.source IN ('Accounts Payable', 'Cash Disbursements') AND s.supplier_id IS NOT NULL THEN 'supplier'
            WHEN n.source IN ('Sales', 'Cash Receipts') AND c.customer_id IS NOT NULL THEN 'customer'
            WHEN n.source = 'Cash Receipts' AND n.memo_prefix = 'Refund' AND s.supplier_id IS NOT NULL THEN 'supplier'
            WHEN n.source IN ('Payroll', 'Expense Claims') AND se.person_id IS NOT NULL THEN 'employee'
            WHEN n.source = 'General' AND n.document_number LIKE 'WIRE-%' THEN 'direct_wire'
            WHEN n.source = 'Property' THEN 'property'
            WHEN n.source = 'Inventory' AND n.document_number LIKE 'SC-%' THEN 'site'
            ELSE 'internal'
          END AS counterparty_type,
          COALESCE(s.name, c.name, se.name, n.counterparty_raw, n.preparer) AS counterparty_name,
          n.gross_amount,
          n.total_credit,
          n.dr_accounts,
          n.cr_accounts,
          n.acct_signature,
          n.line_count,
          n.preparer,
          n.preparer_id,
          n.approver,
          n.approver_id,
          (n.preparer <> 'SYSTEM') AS is_human_preparer,
          (n.approver_id IS NOT NULL) AS has_approver,
          n.has_parent_mismatch,
          n.has_non_posted,
          FALSE AS is_neutralized,
          CAST(NULL AS VARCHAR) AS neutralization_reason,
          CAST(NULL AS VARCHAR) AS clearing_evidence_path
        FROM normed n
        LEFT JOIN sup_dedup s ON n.cp_norm <> '' AND n.cp_norm = s.name_norm
        LEFT JOIN cust_dedup c ON n.cp_norm <> '' AND n.cp_norm = c.name_norm
        LEFT JOIN staff_emp se ON n.memo_emp_no IS NOT NULL AND n.memo_emp_no = se.employee_no
        """
    )

    # Helpful indexes for fast analytical lookups on 1M+ rows
    db.execute("CREATE INDEX idx_le_source ON ledger_entries(source)")
    db.execute("CREATE INDEX idx_le_cp ON ledger_entries(counterparty_id)")
    db.execute("CREATE INDEX idx_le_date ON ledger_entries(posting_date)")
    db.execute("CREATE INDEX idx_ll_entry ON ledger_lines(entry_number)")


def ingest_dataset(dataset: DatasetName, *, settings: Settings | None = None) -> IngestReport:
    t0 = time.perf_counter()
    settings = settings or get_settings()
    ledger_path = settings.ledger_path(dataset)
    if not ledger_path.exists():
        raise FileNotFoundError(f"Ledger file not found: {ledger_path}")
    rec_dir = ensure_records_extracted(settings, dataset)

    baseline = extract_company_baseline(rec_dir)
    db = DuckDBStore(settings.duckdb_path(dataset), recreate=True)
    sqlite = SQLiteStore(settings.sqlite_path(dataset))
    try:
        _load_master_tables(db, rec_dir, baseline)
        _load_ledger_sql(db, ledger_path)

        # Record checksums in sacred SQLite meta (never wipes existing PBC data!)
        rec_zip = settings.records_zip_path(dataset)
        sqlite.update_dataset_meta(
            dataset,
            ledger_sha256=_sha256_file(ledger_path),
            records_sha256=_sha256_file(rec_zip) if rec_zip.exists() else None,
        )

        # Verify integrity & Trial Balance reconciliation
        stats = db.fetchone_dict(
            """
            SELECT
              (SELECT COUNT(*) FROM ledger_lines) AS lines,
              (SELECT COUNT(*) FROM ledger_entries) AS entries,
              (SELECT COUNT(*) FROM ledger_entries WHERE ABS(gross_amount - total_credit) > 0.01) AS unbalanced,
              (SELECT COUNT(*) FROM ledger_lines WHERE is_parent_mismatch) AS parent_mm,
              (SELECT COUNT(*) FROM ledger_lines WHERE is_non_posted) AS non_posted,
              (SELECT 100.0 * COUNT(account_code) / NULLIF(COUNT(*), 0) FROM ledger_lines) AS acct_pct,
              (SELECT 100.0 * COUNT(s.person_id) / NULLIF(COUNT(DISTINCT l.preparer_id), 0)
                 FROM (SELECT DISTINCT preparer_id FROM ledger_lines WHERE preparer_id IS NOT NULL) l
                 LEFT JOIN staff_directory s ON l.preparer_id = s.person_id) AS prep_pct,
              (SELECT 100.0 * COUNT(s.person_id) / NULLIF(COUNT(DISTINCT l.approver_id), 0)
                 FROM (SELECT DISTINCT approver_id FROM ledger_lines WHERE approver_id IS NOT NULL) l
                 LEFT JOIN staff_directory s ON l.approver_id = s.person_id) AS appr_pct,
              (SELECT 100.0 * SUM(CASE WHEN counterparty_type = 'supplier' THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0)
                 FROM ledger_entries WHERE source IN ('Accounts Payable', 'Cash Disbursements')) AS ap_sup_pct,
              (SELECT 100.0 * SUM(CASE WHEN counterparty_type = 'customer' THEN 1 ELSE 0 END) / NULLIF(COUNT(*), 0)
                 FROM ledger_entries WHERE source IN ('Sales', 'Cash Receipts') AND COALESCE(memo_prefix, '') <> 'Refund') AS cust_pct
            """
        )

        # Reconcile full-year trial balance (find the 4-digit year file e.g. '2025')
        fy_row = db.fetchone_dict(
            "SELECT period_file FROM trial_balance_lines WHERE regexp_matches(period_file, '^\\d{4}$') LIMIT 1"
        )
        tb_checked = 0
        tb_max_diff = 0.0
        if fy_row:
            fy = fy_row["period_file"]
            # Opening entry is the first 'Opening balances%' General entry in that FY
            tb_res = db.fetchone_dict(
                """
                WITH opening_entry AS (
                  SELECT MIN(entry_number) AS open_en
                  FROM ledger_entries
                  WHERE posting_ym LIKE ? AND lower(memo) LIKE 'opening balance%'
                ),
                gl_fy AS (
                  SELECT
                    full_account,
                    SUM(CASE WHEN entry_number = (SELECT open_en FROM opening_entry) THEN debit - credit ELSE 0 END) AS gl_open,
                    SUM(CASE WHEN entry_number <> COALESCE((SELECT open_en FROM opening_entry), '') THEN debit ELSE 0 END) AS gl_dr,
                    SUM(CASE WHEN entry_number <> COALESCE((SELECT open_en FROM opening_entry), '') THEN credit ELSE 0 END) AS gl_cr,
                    SUM(debit - credit) AS gl_close
                  FROM ledger_lines
                  WHERE posting_ym LIKE ?
                  GROUP BY full_account
                )
                SELECT
                  COUNT(*) AS cnt,
                  COALESCE(MAX(GREATEST(
                    ABS(tb.opening_balance - COALESCE(g.gl_open, 0)),
                    ABS(tb.debits - COALESCE(g.gl_dr, 0)),
                    ABS(tb.credits - COALESCE(g.gl_cr, 0)),
                    ABS(tb.closing_balance - COALESCE(g.gl_close, 0))
                  )), 0.0) AS max_diff
                FROM trial_balance_lines tb
                LEFT JOIN gl_fy g ON tb.full_account = g.full_account
                WHERE tb.period_file = ?
                """,
                [f"{fy}-%", f"{fy}-%", fy],
            )
            tb_checked = int(tb_res["cnt"])
            tb_max_diff = float(tb_res["max_diff"])

        # Persist ingest summary in DuckDB for UI health strip
        summary_obj = {
            "dataset": dataset,
            "ledger_lines": int(stats["lines"]),
            "ledger_entries": int(stats["entries"]),
            "unbalanced_entries": int(stats["unbalanced"]),
            "parent_mismatch_lines": int(stats["parent_mm"]),
            "non_posted_lines": int(stats["non_posted"]),
            "tb_accounts_checked": tb_checked,
            "tb_max_abs_diff": tb_max_diff,
            "account_join_pct": float(stats["acct_pct"] or 0.0),
            "preparer_join_pct": float(stats["prep_pct"] or 0.0),
            "approver_join_pct": float(stats["appr_pct"] or 0.0),
            "ap_supplier_join_pct": float(stats["ap_sup_pct"] or 0.0),
            "customer_join_pct": float(stats["cust_pct"] or 0.0),
            "records_parsed": baseline.records_parsed_count,
            "records_errors": baseline.records_error_count,
            "further_pages_warnings": baseline.further_pages_warnings,
        }
        db.execute(
            "INSERT OR REPLACE INTO baseline_meta VALUES ('ingest_report', ?)",
            [json.dumps(summary_obj)],
        )

        return IngestReport(
            dataset=dataset,
            wall_seconds=round(time.perf_counter() - t0, 3),
            ledger_lines=int(stats["lines"]),
            ledger_entries=int(stats["entries"]),
            unbalanced_entries=int(stats["unbalanced"]),
            parent_mismatch_lines=int(stats["parent_mm"]),
            non_posted_lines=int(stats["non_posted"]),
            tb_accounts_checked=tb_checked,
            tb_max_abs_diff=tb_max_diff,
            account_join_pct=float(stats["acct_pct"] or 0.0),
            preparer_join_pct=float(stats["prep_pct"] or 0.0),
            approver_join_pct=float(stats["appr_pct"] or 0.0),
            ap_supplier_join_pct=float(stats["ap_sup_pct"] or 0.0),
            customer_join_pct=float(stats["cust_pct"] or 0.0),
            records_parsed=baseline.records_parsed_count,
            records_errors=baseline.records_error_count,
            further_pages_warnings=baseline.further_pages_warnings,
            baseline=baseline,
        )
    finally:
        db.close()
        sqlite.close()
