"""SQLite store for the engine. One database per dataset: data/<dataset>/engine.sqlite.

Standard library only. Scores and proof slots are never stored: they are recomputed
by replaying the append-only `evidence` table (see docs/33_engine_confidence.md).
"""
import pathlib
import sqlite3

ROOT = pathlib.Path(__file__).resolve().parent.parent

SCHEMA = """
-- ---------- free data: ledger
CREATE TABLE IF NOT EXISTS entry (
    entry_number    TEXT PRIMARY KEY,      -- e.g. GJ-2025-0000123, the API transaction id
    posting_date    TEXT NOT NULL,         -- ISO yyyy-mm-dd
    source          TEXT NOT NULL,         -- Sales, Accounts Payable, Cash Disbursements, ...
    document_number TEXT,
    memo            TEXT,
    amount          REAL NOT NULL,         -- sum of debit lines
    preparer_id     TEXT,                  -- p-xxxxx or NULL for SYSTEM
    approver_id     TEXT,                  -- p-xxxxx or NULL
    party_kind      TEXT,                  -- supplier | customer | other | NULL
    party_name      TEXT,                  -- counterparty name parsed from memo
    party_id        TEXT,                  -- supplier-xxxxx / customer-xxxxxx when the name matches a list
    ref             TEXT,                  -- invoice / claim / payslip reference parsed from memo
    employee_no     TEXT,                  -- employee number parsed from memo (payroll, expenses, sales rep)
    employee_id     TEXT,                  -- p-xxxxx resolved from employee_no
    memo_kind       TEXT                   -- memo pattern that matched: ap_invoice, ap_adjustment, ap_payment, wire, ... NULL if none
);
CREATE INDEX IF NOT EXISTS ix_entry_source   ON entry(source);
CREATE INDEX IF NOT EXISTS ix_entry_party    ON entry(party_name, ref);
CREATE INDEX IF NOT EXISTS ix_entry_preparer ON entry(preparer_id);
CREATE INDEX IF NOT EXISTS ix_entry_approver ON entry(approver_id);
CREATE INDEX IF NOT EXISTS ix_entry_employee ON entry(employee_id);

CREATE TABLE IF NOT EXISTS line (
    line_id      TEXT PRIMARY KEY,
    entry_number TEXT NOT NULL,
    account      TEXT NOT NULL,            -- e.g. "AP 001 Accounts payable" (prefix "Source account " removed)
    debit        REAL,
    credit       REAL
);
CREATE INDEX IF NOT EXISTS ix_line_entry ON line(entry_number);

-- AP invoice entry paid by a cash-disbursement entry (same supplier, same full ref)
CREATE TABLE IF NOT EXISTS invoice_payment (
    invoice_entry TEXT NOT NULL,
    payment_entry TEXT NOT NULL,
    lag_days      INTEGER,
    PRIMARY KEY (invoice_entry, payment_entry)
);

-- ---------- free data: company records
CREATE TABLE IF NOT EXISTS person (
    person_id   TEXT PRIMARY KEY,          -- p-xxxxx
    employee_no TEXT,
    name        TEXT NOT NULL,
    title       TEXT,
    department  TEXT,
    site        TEXT,
    manager_id  TEXT,
    role        TEXT                       -- authority-matrix role key resolved from title, may be NULL
);
CREATE INDEX IF NOT EXISTS ix_person_empno ON person(employee_no);
CREATE INDEX IF NOT EXISTS ix_person_name  ON person(name);

CREATE TABLE IF NOT EXISTS supplier (supplier_id TEXT PRIMARY KEY, name TEXT NOT NULL, category TEXT, city TEXT);
CREATE TABLE IF NOT EXISTS customer (customer_id TEXT PRIMARY KEY, name TEXT NOT NULL, city TEXT);
CREATE TABLE IF NOT EXISTS role_limit (role TEXT PRIMARY KEY, title TEXT, approval_limit REAL, scope TEXT);  -- limit NULL = unlimited
CREATE TABLE IF NOT EXISTS access_right (role TEXT NOT NULL, title TEXT, right TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS delegation (from_id TEXT, to_id TEXT, valid_from TEXT, valid_to TEXT, scope TEXT);
CREATE TABLE IF NOT EXISTS disclosure (filed_on TEXT, person_id TEXT, supplier_name TEXT, supplier_id TEXT, nature TEXT);

-- ---------- requested documents (from the PBC cache)
CREATE TABLE IF NOT EXISTS document (
    document_id  TEXT PRIMARY KEY,         -- doc-xxxxxxxx from the API
    kind         TEXT NOT NULL,            -- filename prefix: purchase_order, ap_voucher, registry_extract, ...
    filename     TEXT NOT NULL,
    content_type TEXT,
    path         TEXT,                     -- local file
    content_sha  TEXT,
    parsed       INTEGER NOT NULL DEFAULT 0   -- 1 when doc_field rows exist; 0 for PDF/JPEG awaiting extraction
);
CREATE TABLE IF NOT EXISTS entry_document (
    entry_number TEXT NOT NULL,
    document_id  TEXT NOT NULL,
    PRIMARY KEY (entry_number, document_id)
);
-- every label/value pair and every table cell of a parsed document
CREATE TABLE IF NOT EXISTS doc_field (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id TEXT NOT NULL,
    section     TEXT,                      -- heading or table name the field sits under, '' for the top block
    row_index   INTEGER,                   -- NULL for label/value pairs, 0..n for table rows
    label       TEXT NOT NULL,             -- field label or column header, as written
    value       TEXT,                      -- raw value, as written
    person_id   TEXT                       -- p-xxxxx when the value contains "Name (p-xxxxx)"
);
CREATE INDEX IF NOT EXISTS ix_field_doc    ON doc_field(document_id);
CREATE INDEX IF NOT EXISTS ix_field_label  ON doc_field(label);
CREATE INDEX IF NOT EXISTS ix_field_person ON doc_field(person_id);

-- ---------- engine state
CREATE TABLE IF NOT EXISTS hypothesis (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    person_id  TEXT NOT NULL,
    act        TEXT NOT NULL,              -- short machine name, e.g. self_approved_wire, dup_check_override
    party      TEXT NOT NULL DEFAULT '',   -- supplier/customer/payee name or ''
    status     TEXT NOT NULL DEFAULT 'open',   -- open | accusable | accused | dropped | vetoed
    created_at TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (person_id, act, party)
);
-- append-only: never UPDATE or DELETE rows here
CREATE TABLE IF NOT EXISTS evidence (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    hypothesis_id INTEGER NOT NULL,
    kind          TEXT NOT NULL,           -- evidence type, e.g. approval_override_self
    slot          TEXT NOT NULL DEFAULT 'none',   -- S1 | S2 | S3 | S4 | S5 | veto | none
    weight_db     REAL NOT NULL DEFAULT 0,
    group_key     TEXT NOT NULL,           -- facts with the same key are one event and count once
    entry_number  TEXT,
    document_id   TEXT,
    field_label   TEXT,
    field_value   TEXT,
    source        TEXT NOT NULL,           -- free | doc
    note          TEXT,
    created_at    TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE (hypothesis_id, kind, group_key)
);
CREATE INDEX IF NOT EXISTS ix_evidence_hyp ON evidence(hypothesis_id);

CREATE TABLE IF NOT EXISTS role_record (
    hypothesis_id INTEGER NOT NULL,
    person_id     TEXT NOT NULL,
    role_on_case  TEXT NOT NULL,           -- preparer, approver, requester, receiver, ...
    verdict       TEXT NOT NULL,           -- did_their_job | cleared | open
    reason        TEXT,
    PRIMARY KEY (hypothesis_id, person_id, role_on_case)
);
CREATE TABLE IF NOT EXISTS request_log (
    entry_number  TEXT PRIMARY KEY,
    hypothesis_id INTEGER,
    reason        TEXT,
    expected_slot TEXT,
    requested_at  TEXT NOT NULL DEFAULT (datetime('now'))
);
"""

# Columns added after the first release, as (table, column, declaration). SCHEMA already has
# them for new databases; connect() adds them to a database created before the change.
ADDED_COLUMNS = (("entry", "memo_kind", "TEXT"),)


def migrate(con: sqlite3.Connection) -> None:
    """Add any column of ADDED_COLUMNS that an older database lacks."""
    for table, column, decl in ADDED_COLUMNS:
        have = {row[1] for row in con.execute(f"PRAGMA table_info({table})")}
        if column not in have:
            con.execute(f"ALTER TABLE {table} ADD COLUMN {column} {decl}")


def db_path(dataset: str) -> pathlib.Path:
    return ROOT / "data" / dataset / "engine.sqlite"


def connect(dataset: str) -> sqlite3.Connection:
    """Open (and create if needed) the dataset's database with the schema applied."""
    path = db_path(dataset)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA journal_mode=WAL")
    con.execute("PRAGMA synchronous=NORMAL")
    con.executescript(SCHEMA)
    migrate(con)
    return con
