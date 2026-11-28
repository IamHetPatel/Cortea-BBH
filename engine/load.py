"""Free-data loader: ledger and company records into the engine SQLite store.

Run from the repo root:  python3 -m engine.load <dataset>      (e.g. practice)

Standard library only, no network. Refills (delete then insert, idempotent) the tables
entry, line, invoice_payment, person, supplier, customer, role_limit, access_right,
delegation, disclosure. Every memo and record value is untrusted data: it is only
matched against the patterns below and stored, never executed or interpreted.
"""
from __future__ import annotations

import argparse
import csv
import pathlib
import re
import sqlite3
import sys
import time
from collections import Counter, defaultdict
from datetime import date
from typing import Dict, Iterable, Iterator, List, NamedTuple, Optional, Sequence, Set, Tuple

from engine import db

# =====================================================================================
# CONFIG: everything that depends on the data format lives here. Fix this on new data.
# =====================================================================================

LEDGER_FILE = "ledger.csv"
RECORDS_DIR = "records"

# Ledger column headers.
L_ENTRY, L_LINE_ID, L_DATE, L_SOURCE = "Entry number", "Line ID", "Posting date", "Source"
L_DOC, L_MEMO, L_ACCOUNT, L_DEBIT, L_CREDIT = "Document number", "Memo", "Account", "Debit", "Credit"
L_PREPARER_ID, L_APPROVER_ID = "Preparer ID", "Approver ID"
LEDGER_REQUIRED = (L_ENTRY, L_LINE_ID, L_DATE, L_SOURCE, L_DOC, L_MEMO, L_ACCOUNT, L_DEBIT,
                   L_CREDIT, L_PREPARER_ID, L_APPROVER_ID)

ACCOUNT_PREFIX = "Source account "          # removed from the Account column
UNLIMITED_WORDS = {"unlimited", "no limit"}  # approval limit values stored as NULL
EMPTY_VALUES = {"", "-", "n/a", "none"}      # record cells that mean "nothing"
# Fallback only: the id inside "Name (p-00123)" when there is no staff directory to derive the
# real pattern from (see derive_person_id_regex / person_id_pattern).
PERSON_ID_RE = re.compile(r"\bp-\d+\b")
MAX_ID_SHAPES = 20                           # more id shapes than this: match the ids literally
NON_PERSON_ACTORS = {"system", "auto", "automatic", "batch", "interface", "scheduler", "integration", "erp"}  # no person -> NULL
# Date order of a/b/yyyy cells: 'mdy' or 'dmy' to force it, None to detect it per file
# (a first number above 12 proves day-first). DATE_ORDER_DEFAULT is used when nothing proves it.
DATE_ORDER: Optional[str] = None
DATE_ORDER_DEFAULT = "mdy"
# Decimal separator of money cells: True = comma, False = dot, None = detect per file.
DECIMAL_COMMA: Optional[bool] = None
CURRENCY_RE = re.compile(r"[$\u20ac\u00a3\u00a5\u20b9]|\b[A-Z]{3}\b")   # symbols and ISO codes removed from money cells
# Columns that are loaded when present. A missing or mostly empty one is printed in the summary.
OPTIONAL_COLUMNS: Dict[str, Tuple[str, ...]] = {
    "person": ("department", "site", "manager", "role"),
    "supplier": ("city",),
    "customer": ("city",),
    "role_limit": ("scope",),
    "delegation": ("scope",),
    "disclosure": ("supplier id",),
}
BATCH = 50_000                               # rows per executemany call

# Records CSV files are found by their header row (lower-cased column set), not by path,
# so a renamed or paged file still loads. Each value is the set of required columns.
RECORD_HEADERS: Dict[str, Set[str]] = {
    "person": {"person id", "employee no", "name", "title"},
    "supplier": {"supplier id", "name", "category"},
    "customer": {"customer id", "name"},
    "role_limit": {"role", "title", "approval limit"},
    "access_right": {"role", "title", "right"},
    "delegation": {"from", "to", "valid from", "valid to"},
    "disclosure": {"filed on", "employee", "supplier", "nature"},
}

# Ledger Source names, grouped so one pattern can serve several sources.
SRC_AP = ("Accounts Payable",)
SRC_PAY = ("Cash Disbursements",)
SRC_RCPT = ("Cash Receipts",)
SRC_SALES = ("Sales",)
SRC_INV = ("Inventory",)
SRC_EXP = ("Expense Claims",)
SRC_PAYROLL = ("Payroll",)
SRC_WIRE = ("General", "Property", "Treasury")
SRC_TREASURY = ("Treasury",)
SRC_GENERAL = ("General",)
SRC_BANK = ("Bank",)


class MemoPattern(NamedTuple):
    """One memo shape. Named groups used: party, tail, ref, empno."""
    name: str                 # also the role of the entry: ap_invoice, ap_payment, ...
    sources: Tuple[str, ...]  # tried first for these sources, then as a fallback for any other
    hint: str                 # which list to look the party up in first: supplier | customer | ''
    regex: "re.Pattern[str]"
    anchored: bool = True     # has fixed wording; only anchored patterns may match another Source


def _p(name: str, sources: Tuple[str, ...], hint: str, pattern: str, anchored: bool = True) -> MemoPattern:
    """Build one compiled memo pattern."""
    return MemoPattern(name, sources, hint, re.compile(pattern), anchored)


# Wording that starts an AP adjustment memo ('<prefix> - <Supplier> inv <ref>'). Any other
# '<text> - <text> inv <ref>' memo is an invoice whose supplier name contains a dash; such
# prefixes of unlisted suppliers are printed in the summary so a new wording can be added here.
AP_ADJUSTMENT_PREFIXES = ("Void duplicate entry", "Correction of keying error")


# Order: when several patterns match, the first whose party is found in the supplier/customer
# lists wins, else the first that matched. Keep patterns with a fixed prefix ('AP pymt - ')
# above the open ones ('<Supplier> inv <ref>') so an unknown Source still gets the right one.
# Open patterns (anchored=False) are a bare shape with no fixed wording: they only ever match
# their own Sources, so a renamed Source lands in the unmatched report instead of a wrong label.
# Group "tail" = payee followed by free text; the payee is cut out by split_payee().
MEMO_PATTERNS: List[MemoPattern] = [
    # 'AP pymt - <Supplier> inv <ref>'
    _p("ap_payment", SRC_PAY, "supplier", r"^AP pymt - (?P<party>.+) inv (?P<ref>\S+)$"),
    # 'Refund - <Supplier> duplicate pymt inv <ref>'
    _p("supplier_refund", SRC_RCPT, "supplier", r"^Refund - (?P<party>.+?)(?: duplicate)? pymt inv (?P<ref>\S+)$"),
    # 'Deposit - <Customer>'
    _p("customer_deposit", SRC_RCPT, "customer", r"^Deposit - (?P<party>.+)$"),
    # '<Adjustment text> - <Supplier> inv <ref>'  (void duplicate, keying correction, ...)
    _p("ap_adjustment", SRC_AP, "supplier",
       r"^(?P<adj>(?i:%s)) - (?P<party>.+) inv (?P<ref>\S+)$" % "|".join(map(re.escape, AP_ADJUSTMENT_PREFIXES)),
       anchored=False),
    # '<Supplier> inv <ref>'
    _p("ap_invoice", SRC_AP, "supplier", r"^(?P<party>.+) inv (?P<ref>\S+)$", anchored=False),
    # '<Customer> inv <ref> SR <employee no>'
    _p("sales_invoice", SRC_SALES, "customer", r"^(?P<party>.+) inv (?P<ref>\S+) SR (?P<empno>\d+)$"),
    # '<Customer> credit note <ref>'
    _p("sales_credit_note", SRC_SALES, "customer", r"^(?P<party>.+) credit note (?P<ref>\S+)$"),
    # 'Cost of goods sold relief on shipment <DN> for <invoice ref>'
    _p("cogs_relief", SRC_INV, "", r"^Cost of goods sold relief on shipment \S+ for (?P<ref>\S+)$"),
    # 'Stock count adjustment <ref>'
    _p("stock_count", SRC_INV, "", r"^Stock count adjustment (?P<ref>\S+)$"),
    # 'Expense claim <ref> employee <no>'
    _p("expense_claim", SRC_EXP, "", r"^Expense claim (?P<ref>\S+) employee (?P<empno>\d+)$"),
    # 'Repayment of overclaimed amount <ref> employee <no>'
    _p("expense_repayment", SRC_EXP, "", r"^Repayment of .*?(?P<ref>\S+) employee (?P<empno>\d+)$"),
    # 'Payroll <period> employee <no> [final pay|severance]'
    _p("payroll", SRC_PAYROLL, "", r"^Payroll (?P<ref>\S+) employee (?P<empno>\d+)(?: .*)?$"),
    # 'Wire payment - <Payee> <free text>'
    _p("wire", SRC_WIRE, "supplier", r"^Wire payment - (?P<tail>.+)$"),
    # 'Dividend declared to <Party>'
    _p("dividend_declared", SRC_TREASURY, "", r"^Dividend declared to (?P<party>.+)$"),
    # 'Interest accrual <facility> <period>'
    _p("loan_accrual", SRC_TREASURY, "", r"^Interest accrual (?P<ref>\S+)(?: \S+)?$"),
    # '<Interest|Instalment 1|Drawdown|... fee> <facility> [period] <Lender>'
    _p("loan_movement", SRC_TREASURY, "",
       r"^[A-Z][a-z]+(?: [a-z]+| \d+)* (?P<ref>[A-Z]+-\d+)(?: [\dQ][\w-]*)? (?P<party>[A-Z].*)$",
       anchored=False),
    # 'Reversal of <entry number> accrual - ...'   (ref = the reversed entry)
    _p("accrual_reversal", SRC_GENERAL, "", r"^Reversal of (?P<ref>\S+) "),
    # Internal journals with no counterparty.
    _p("accrual", SRC_GENERAL, "", r"^Accrual - "),
    _p("reclass", SRC_GENERAL, "", r"^Reclass "),
    _p("depreciation", SRC_GENERAL, "", r"^Monthly depreciation\b"),
    _p("opening_balances", SRC_GENERAL, "", r"^Opening balances\b"),
    _p("bank_charge", SRC_BANK, "", r"^Bank service charge\b"),
    _p("bank_interest", SRC_BANK, "", r"^Interest credited\b"),
    _p("funding_transfer", SRC_BANK, "", r"\bfunding transfer\b"),
]

# invoice_payment pairs entries of these two pattern names on (party_name, ref). The invoice
# must sit in an SRC_AP source and the payment in an SRC_PAY source.
INVOICE_PATTERN, PAYMENT_PATTERN = "ap_invoice", "ap_payment"

# Payee splitting when the payee is in no list: the name is the leading run of words that
# start with a capital letter; these lower-case words may sit inside a name.
NAME_JOINERS = {"of", "and", "the", "de", "for", "&", "la", "le", "del", "der", "van", "von", "di", "da", "du"}
UNMATCHED_TOP = 15
SUMMARY_TOP = 5                              # examples printed per warning

# =====================================================================================
# END CONFIG
# =====================================================================================

LOADED_TABLES = ("entry", "line", "invoice_payment", "person", "supplier", "customer",
                 "role_limit", "access_right", "delegation", "disclosure")

EntryRow = List[object]  # mutable row in the column order of ENTRY_COLS
ENTRY_COLS = ("entry_number", "posting_date", "source", "document_number", "memo", "amount",
              "preparer_id", "approver_id", "party_kind", "party_name", "party_id", "ref",
              "employee_no", "employee_id", "memo_kind")
E_DATE, E_SOURCE, E_MEMO, E_AMOUNT, E_PREP, E_APPR = 1, 2, 4, 5, 6, 7
E_KIND, E_PARTY, E_PARTY_ID, E_REF, E_EMPNO, E_EMPID, E_MEMO_KIND = 8, 9, 10, 11, 12, 13, 14


# ----------------------------------------------------------------------------- helpers

_DATE_NUM = re.compile(r"^(\d{1,2})[/.\-](\d{1,2})[/.\-](\d{4})(?:[ T].*)?$")
_DATE_ISO = re.compile(r"^(\d{4})[/.\-](\d{1,2})[/.\-](\d{1,2})(?:[ T].*)?$")


def to_iso(value: str, order: str = DATE_ORDER_DEFAULT) -> Optional[str]:
    """Convert a/b/yyyy (order 'mdy' or 'dmy') or yyyy-mm-dd to ISO; None when empty or not a real date."""
    v = (value or "").strip()
    if not v:
        return None
    m = _DATE_ISO.match(v)
    if m:
        year, month, day = m.group(1), m.group(2), m.group(3)
    else:
        m = _DATE_NUM.match(v)
        if not m:
            return None
        year = m.group(3)
        month, day = (m.group(2), m.group(1)) if order == "dmy" else (m.group(1), m.group(2))
    iso = f"{int(year):04d}-{int(month):02d}-{int(day):02d}"
    try:
        date.fromisoformat(iso)
    except ValueError:
        return None
    return iso


def detect_date_order(values: Iterable[str]) -> Optional[str]:
    """'dmy' or 'mdy' when a cell proves it, 'mixed' when cells prove both, None when none does."""
    first = second = False
    for v in values:
        m = _DATE_NUM.match((v or "").strip())
        if m:
            first = first or int(m.group(1)) > 12
            second = second or int(m.group(2)) > 12
    if first and second:
        return "mixed"
    return "dmy" if first else "mdy" if second else None


def choose_date_order(values: Iterable[str], inherit: Optional[str] = None) -> Tuple[str, str]:
    """Return (order, how it was decided) for one file: configured, detected or assumed."""
    if DATE_ORDER:
        return DATE_ORDER, "configured in DATE_ORDER"
    found = detect_date_order(values)
    if found in ("dmy", "mdy"):
        return found, "detected" + (", day-first" if found == "dmy" else "")
    why = "cells disagree: some are day-first, some month-first" if found == "mixed" else "no cell proves the order"
    return inherit or DATE_ORDER_DEFAULT, f"ASSUMED, {why}; set DATE_ORDER if wrong"


def _decimal_vote(cell: str) -> Optional[str]:
    """'comma' or 'dot' when a money cell shows its decimal separator beyond doubt, else None."""
    c = cell.strip()
    dot, comma = c.rfind("."), c.rfind(",")
    if dot >= 0 and comma >= 0:
        return "comma" if comma > dot else "dot"
    if comma >= 0 and c.count(",") == 1 and re.search(r",\d{1,2}\D*$", c):
        return "comma"
    if dot >= 0 and c.count(".") == 1 and re.search(r"\.\d{1,2}\D*$", c):
        return "dot"
    return None


def choose_decimal_comma(votes: Counter) -> Tuple[Optional[bool], str]:
    """Return (decimal comma flag or None for per-cell, how it was decided) from _decimal_vote counts."""
    if DECIMAL_COMMA is not None:
        return DECIMAL_COMMA, "configured in DECIMAL_COMMA"
    comma, dot = votes.get("comma", 0), votes.get("dot", 0)
    if comma and not dot:
        return True, f"comma, detected in {comma:,} cells"
    if dot and not comma:
        return False, f"dot, detected in {dot:,} cells"
    if comma and dot:
        return None, f"MIXED ({dot:,} dot cells, {comma:,} comma cells), decided per cell; set DECIMAL_COMMA"
    return None, "no cell proves it, decided per cell"


def to_amount(value: str, decimal_comma: Optional[bool] = None) -> Optional[float]:
    """Parse a money cell; None when empty or not a number (callers count the non-empty failures).

    Handles (1,234.50) and trailing-minus negatives, currency symbols and codes, space or
    apostrophe thousands separators, and a decimal comma: per cell when the cell shows it
    (1.234,56 or 1234,56), else by the file-level flag `decimal_comma`.
    """
    v = (value or "").strip()
    if not v:
        return None
    if not decimal_comma and v.isascii() and v.replace(".", "", 1).isdigit():
        return float(v)                  # plain 1234.56: the common case, no further checks needed
    negative = False
    if v.startswith("(") and v.endswith(")"):
        negative, v = True, v[1:-1]
    v = re.sub(r"[\s\u00a0\u202f']", "", CURRENCY_RE.sub("", v))
    if v.endswith("-"):
        negative, v = not negative, v[:-1]
    if v[:1] in "+-":
        negative, v = negative != (v[0] == "-"), v[1:]
    if not re.fullmatch(r"\d[\d.,]*|[.,]\d+", v):
        return None
    dots, commas = v.count("."), v.count(",")
    if dots and commas:
        dec = "," if v.rfind(",") > v.rfind(".") else "."
    elif commas:
        if decimal_comma is None:
            dec = "," if commas == 1 and not re.search(r",\d{3}$", v) else "."
        else:
            dec = "," if decimal_comma else "."
    elif dots:
        if decimal_comma:
            dec = "," if re.fullmatch(r"\d{1,3}(?:\.\d{3})+", v) else "."
        else:
            dec = "." if dots == 1 else ","
    else:
        dec = "."
    thousands = "," if dec == "." else "."
    whole, _, frac = v.partition(dec)
    if dec in frac or thousands in frac:
        return None
    if thousands in whole and not re.fullmatch(r"\d{1,3}(?:[.,]\d{3})+", whole):
        return None                      # e.g. 1234,56 in a dot-decimal file: not a valid grouping
    try:
        number = float(f"{whole.replace(thousands, '') or '0'}.{frac or '0'}")
    except ValueError:
        return None
    return -number if negative else number


def norm_name(value: str) -> str:
    """Name key for matching: case-folded, single spaces, no trailing punctuation."""
    return re.sub(r"\s+", " ", value or "").strip().rstrip(".,;:").strip().casefold()


def clean(value: Optional[str]) -> Optional[str]:
    """Trim a record cell and turn placeholders such as '-' into None."""
    v = (value or "").strip()
    return None if v.lower() in EMPTY_VALUES else v


def person_id_in(value: Optional[str], pattern: "re.Pattern[str]" = PERSON_ID_RE) -> Optional[str]:
    """Extract the person id from 'Name (id)' or a bare id (pattern: see person_id_pattern)."""
    m = pattern.search(value or "")
    return m.group(0) if m else None


def derive_person_id_regex(ids: Iterable[object]) -> "re.Pattern[str]":
    """Build the person-id regex from the ids actually used in the staff directory.

    Each id becomes a shape (letters and punctuation literal, every digit run '\\d+'), so
    'p-00123' gives 'p-\\d+' and 'EMP00123' gives 'EMP\\d+'. Ids with no letter or no digit, and
    directories with more than MAX_ID_SHAPES shapes, are matched literally. Case-insensitive.
    Returns the PERSON_ID_RE fallback when there are no ids.
    """
    values = sorted({str(i).strip() for i in ids if i is not None and str(i).strip()})
    if not values:
        return PERSON_ID_RE
    shapes: Set[str] = set()
    for pid in values:
        if re.search(r"[A-Za-z]", pid) and re.search(r"\d", pid) and not re.search(r"\s", pid):
            shapes.add("".join(r"\d+" if part[0].isdigit() else re.escape(part)
                               for part in re.split(r"(\d+)", pid) if part))
        else:
            shapes.add(re.escape(pid))
    if len(shapes) > MAX_ID_SHAPES:
        shapes = {re.escape(pid) for pid in values}
    body = "|".join(sorted(shapes, key=lambda x: (-len(x), x)))
    return re.compile(r"(?<![A-Za-z0-9-])(?:%s)(?![A-Za-z0-9])" % body, re.IGNORECASE)


def person_id_pattern(con: sqlite3.Connection) -> "re.Pattern[str]":
    """The person-id regex for this dataset, derived from the ids in the loaded person table.

    For other modules (e.g. document parsing): use `.search` / `.findall` on a cell. Falls back
    to PERSON_ID_RE when the person table is empty.
    """
    return derive_person_id_regex(r[0] for r in con.execute("SELECT person_id FROM person"))


class PersonIndex:
    """Finds the person a cell names: by the id pattern derived from the directory, else by unique full name."""

    def __init__(self, ids: Iterable[object] = (), names: Optional[Dict[str, str]] = None) -> None:
        known = [str(i).strip() for i in ids if i is not None and str(i).strip()]
        self.derived = bool(known)
        self.regex = derive_person_id_regex(known)
        self.canon = {i.casefold(): i for i in known}   # id as written in the directory
        self.names = names or {}                        # norm_name(unique full name) -> id

    @classmethod
    def from_rows(cls, rows: Sequence[Dict[str, str]]) -> "PersonIndex":
        """Index the staff directory rows (lower-cased column names)."""
        people = {r.get("person id", ""): r.get("name", "") for r in reversed(list(rows)) if r.get("person id")}
        counts = Counter(norm_name(n) for n in people.values())
        return cls(people, {norm_name(n): pid for pid, n in people.items() if n and counts[norm_name(n)] == 1})

    def find(self, cell: Optional[str]) -> Optional[str]:
        """Person id in 'Name (id)', a bare id, or a unique full name; None when nothing resolves."""
        text = cell or ""
        m = self.regex.search(text)
        if m:
            return self.canon.get(m.group(0).casefold(), m.group(0))
        name = norm_name(re.sub(r"\s*[(\[].*$", "", text))
        return self.names.get(name) if name else None


def memo_shape(memo: str) -> str:
    """Memo with every digit replaced by '#', for the unmatched report."""
    return re.sub(r"\d", "#", memo)


def days_between(start_iso: str, end_iso: str) -> Optional[int]:
    """Whole days from start to end, None when either date is not ISO."""
    try:
        return (date.fromisoformat(end_iso) - date.fromisoformat(start_iso)).days
    except (TypeError, ValueError):
        return None


# ----------------------------------------------------------------------- records files

def read_record_csv(path: pathlib.Path) -> Tuple[List[str], List[Dict[str, str]]]:
    """Read a records CSV. The header is the first row that holds the columns of a known table
    (RECORD_HEADERS); for any other file it is the first row after the first blank line.
    Blank rows and repeated header rows are skipped."""
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as fh:
        rows = [[c.strip() for c in r] for r in csv.reader(fh)]
    start = next((i for i, r in enumerate(rows) if _table_for({c.lower() for c in r}) is not None), None)
    if start is None:
        blank = next((i for i, r in enumerate(rows) if not any(r)), None)
        start = 0 if blank is None else blank + 1
        while start < len(rows) and not any(rows[start]):
            start += 1
    if start >= len(rows):
        return [], []
    header = [h.lower() for h in rows[start]]
    body = [dict(zip(header, r)) for r in rows[start + 1:] if any(r) and [c.lower() for c in r] != header]
    return header, body


def find_records(records_dir: pathlib.Path,
                 report: Optional[Dict[str, list]] = None) -> Dict[str, List[Dict[str, str]]]:
    """Group the rows of every records CSV by target table, matched on header columns.

    `report`, when given, receives 'files': (table, path, rows) per loaded file and
    'unmatched': (path, header) per CSV whose header matched no table.
    """
    found: Dict[str, List[Dict[str, str]]] = {t: [] for t in RECORD_HEADERS}
    seen: Dict[str, Set[Tuple[Tuple[str, ...], ...]]] = defaultdict(set)
    for path in sorted(records_dir.rglob("*.csv")):
        try:
            header, body = read_record_csv(path)
        except (OSError, csv.Error) as exc:
            print(f"  ! could not read {path}: {exc}", file=sys.stderr)
            continue
        cols = set(header)
        table = _table_for(cols)
        if table is None:
            if report is not None:
                report.setdefault("unmatched", []).append((str(path.relative_to(records_dir)), tuple(header)))
            continue
        if not body:
            if report is not None:
                report.setdefault("files", []).append((table, str(path.relative_to(records_dir)), 0))
            continue
        fingerprint = tuple(tuple(r.get(h, "") for h in header) for r in body)
        if fingerprint in seen[table]:      # same register published under two paths
            continue
        seen[table].add(fingerprint)
        found[table].extend(body)
        if report is not None:
            report.setdefault("files", []).append((table, str(path.relative_to(records_dir)), len(body)))
    return found


def _table_for(cols: Set[str]) -> Optional[str]:
    """Pick the table whose required columns are all present (most specific wins)."""
    hits = [t for t, need in RECORD_HEADERS.items() if need <= cols]
    return max(hits, key=lambda t: len(RECORD_HEADERS[t])) if hits else None


Stats = Optional[Dict[str, Counter]]   # summary counters; builders count into it when given


def build_role_limits(rows: Iterable[Dict[str, str]],
                      stats: Stats = None) -> List[Tuple[str, str, Optional[float], Optional[str]]]:
    """Authority matrix rows -> (role, title, approval_limit or None for unlimited, scope).

    NULL means unlimited, so a limit that is neither an UNLIMITED_WORDS value nor a number is
    never stored: the row is skipped and counted in stats['role_limit_skipped']. A second,
    different row for a role cannot be stored (one row per role): counted as a collision.
    """
    out: Dict[str, Tuple[str, str, Optional[float], Optional[str]]] = {}
    for r in rows:
        role = r.get("role", "")
        if not role:
            continue
        raw = (r.get("approval limit") or "").strip()
        if raw.lower() in UNLIMITED_WORDS:
            limit = None
        else:
            limit = to_amount(raw, DECIMAL_COMMA)
            if limit is None:
                if stats is not None:
                    stats["role_limit_skipped"][f"role '{role}': approval limit {raw!r}"] += 1
                continue
        row = (role, r.get("title", ""), limit, clean(r.get("scope")))
        if role not in out:
            out[role] = row
        elif out[role] != row and stats is not None:
            stats["records"]["role_limit rows dropped: a different row for the same role was already kept"] += 1
    return list(out.values())


def build_persons(rows: Iterable[Dict[str, str]], title_role: Dict[str, str],
                  pidx: Optional[PersonIndex] = None, stats: Stats = None) -> List[Tuple[object, ...]]:
    """Staff directory rows -> person tuples. Role: the directory's own 'role' column when it
    holds a known role key, else resolved by title (case-insensitive exact match)."""
    rows = list(rows)
    pidx = pidx or PersonIndex.from_rows(rows)
    known_roles = set(title_role.values())
    out: Dict[str, Tuple[object, ...]] = {}
    for r in rows:
        pid = r.get("person id", "")
        if not pid:
            continue
        title = clean(r.get("title"))
        own_role = clean(r.get("role"))
        role = own_role if own_role in known_roles else title_role.get((title or "").lower())
        manager = clean(r.get("manager"))
        manager_id = pidx.find(manager) if manager else None
        row = (pid, clean(r.get("employee no")), r.get("name", ""), title,
               clean(r.get("department")), clean(r.get("site")), manager_id, role)
        if pid in out:
            if out[pid] != row and stats is not None:
                stats["records"]["person rows dropped: a different row with the same id was already kept"] += 1
            continue
        out[pid] = row
        if stats is not None:
            if manager and manager_id is None:
                stats["person_unresolved"]["person.manager"] += 1
            stats["role"]["total"] += 1
            if role:
                stats["role"]["resolved"] += 1
            else:
                stats["role_unresolved_titles"][title or "(no title)"] += 1
    return list(out.values())


def build_simple(rows: Iterable[Dict[str, str]], id_col: str, cols: Sequence[str],
                 stats: Stats = None) -> List[Tuple[object, ...]]:
    """Rows keyed by id_col -> (id, name, *cols), first occurrence of an id wins (others are counted)."""
    out: Dict[str, Tuple[object, ...]] = {}
    for r in rows:
        key = r.get(id_col, "")
        if not key:
            continue
        row = (key, r.get("name", ""), *[clean(r.get(c)) for c in cols])
        if key not in out:
            out[key] = row
        elif out[key] != row and stats is not None:
            stats["records"][f"rows dropped: a different row with the same '{id_col}' was already kept"] += 1
    return list(out.values())


def build_access_rights(rows: Iterable[Dict[str, str]]) -> List[Tuple[str, Optional[str], str]]:
    """Access rights rows -> distinct (role, title, right)."""
    out = {(r.get("role", ""), clean(r.get("title")), r.get("right", "")) for r in rows}
    return sorted((x for x in out if x[0] and x[2]), key=lambda x: (x[0], x[2]))


def _person_cell(cell: Optional[str], pidx: PersonIndex, stats: Stats, field: str) -> Optional[str]:
    """Resolve a 'Name (id)' record cell; a non-empty cell that does not resolve is counted."""
    text = clean(cell)
    if text is None:
        return None
    pid = pidx.find(text)
    if pid is None and stats is not None:
        stats["person_unresolved"][field] += 1
    return pid


def _record_date(cell: Optional[str], order: str, stats: Stats, table: str) -> Optional[str]:
    """ISO date of a record cell; a non-empty cell that is not a real date is counted and stored NULL."""
    iso = to_iso(cell or "", order)
    if iso is None and clean(cell) is not None and stats is not None:
        stats["bad_dates"][table] += 1
    return iso


def build_delegations(rows: Iterable[Dict[str, str]], pidx: Optional[PersonIndex] = None, stats: Stats = None,
                      order: str = DATE_ORDER_DEFAULT) -> List[Tuple[object, ...]]:
    """Delegation rows -> (from_id, to_id, valid_from, valid_to, scope)."""
    pidx = pidx or PersonIndex()
    return [(_person_cell(r.get("from"), pidx, stats, "delegation.from"),
             _person_cell(r.get("to"), pidx, stats, "delegation.to"),
             _record_date(r.get("valid from"), order, stats, "delegation"),
             _record_date(r.get("valid to"), order, stats, "delegation"), clean(r.get("scope"))) for r in rows]


def build_disclosures(rows: Iterable[Dict[str, str]], pidx: Optional[PersonIndex] = None, stats: Stats = None,
                      order: str = DATE_ORDER_DEFAULT) -> List[Tuple[object, ...]]:
    """Disclosure rows -> (filed_on, person_id, supplier_name, supplier_id, nature)."""
    pidx = pidx or PersonIndex()
    return [(_record_date(r.get("filed on"), order, stats, "disclosure"),
             _person_cell(r.get("employee"), pidx, stats, "disclosure.employee"), clean(r.get("supplier")),
             clean(r.get("supplier id")), clean(r.get("nature"))) for r in rows]


# ------------------------------------------------------------------------ memo parsing

class Lookups(NamedTuple):
    """Exact-name and employee-number lookups built from the records."""
    supplier: Dict[str, str]       # name -> supplier id
    customer: Dict[str, str]       # name -> customer id
    empno: Dict[str, str]          # employee no -> person id
    person_name: Dict[str, Tuple[str, Optional[str]]]   # unique staff name -> (person id, employee no)
    # kind -> norm_name(unique name) -> (id, name as listed); used when the exact name misses
    norm: Optional[Dict[str, Dict[str, Tuple[str, str]]]] = None
    # employee no without leading zeros -> person id, only where that is one person
    empno_loose: Optional[Dict[str, str]] = None


class Parsed(NamedTuple):
    """What a memo yielded."""
    pattern: Optional[str]
    party_kind: Optional[str]
    party_name: Optional[str]
    party_id: Optional[str]
    ref: Optional[str]
    employee_no: Optional[str]
    fallback: bool = False     # matched by a pattern declared for another Source
    split: bool = False        # party cut out of free text by split_payee()
    normalised: bool = False   # party matched a list only after norm_name(); party_name is the listed spelling


NO_MATCH = Parsed(None, None, None, None, None, None)


def build_lookups(persons: Sequence[Tuple[object, ...]], suppliers: Sequence[Tuple[object, ...]],
                  customers: Sequence[Tuple[object, ...]]) -> Lookups:
    """Index the lists by exact name / employee number; ambiguous names are dropped."""
    names = Counter(p[2] for p in persons)
    stripped: Dict[str, Set[str]] = defaultdict(set)   # number without leading zeros -> person ids
    for p in persons:
        if p[1]:
            stripped[str(p[1]).lstrip("0")].add(str(p[0]))
    return Lookups(
        supplier=_unique_names(suppliers),
        customer=_unique_names(customers),
        empno={str(p[1]): str(p[0]) for p in persons if p[1]},
        person_name={str(p[2]): (str(p[0]), p[1]) for p in persons if names[p[2]] == 1},  # type: ignore[misc]
        norm={"supplier": _norm_names(suppliers), "customer": _norm_names(customers)},
        empno_loose={key: next(iter(ids)) for key, ids in stripped.items() if key and len(ids) == 1},
    )


def _unique_names(rows: Sequence[Tuple[object, ...]]) -> Dict[str, str]:
    """name -> id for names that occur once (a shared name cannot be resolved exactly)."""
    counts = Counter(r[1] for r in rows)
    return {str(r[1]): str(r[0]) for r in rows if counts[r[1]] == 1}


def _norm_names(rows: Sequence[Tuple[object, ...]]) -> Dict[str, Tuple[str, str]]:
    """norm_name(name) -> (id, listed name) for names that are unique after normalising."""
    counts = Counter(norm_name(str(r[1])) for r in rows)
    return {norm_name(str(r[1])): (str(r[0]), str(r[1])) for r in rows if counts[norm_name(str(r[1]))] == 1}


def employee_id_for(number: str, lk: Lookups) -> Optional[str]:
    """Person id for an employee number, ignoring leading zeros when that is unambiguous."""
    return lk.empno.get(number) or (lk.empno_loose or {}).get(number.lstrip("0"))


def resolve_party(name: str, hint: str, lk: Lookups) -> Tuple[str, Optional[str]]:
    """Return (party_kind, party_id) by exact name, hinted list first."""
    order = ("customer", "supplier") if hint == "customer" else ("supplier", "customer")
    for kind in order:
        pid = getattr(lk, kind).get(name)
        if pid:
            return kind, pid
    return "other", None


def resolve_party_normalised(name: str, hint: str, lk: Lookups) -> Optional[Tuple[str, str, str]]:
    """(party_kind, party_id, listed name) when the name matches a list ignoring case, spacing
    and trailing punctuation; None otherwise."""
    key = norm_name(name)
    order = ("customer", "supplier") if hint == "customer" else ("supplier", "customer")
    for kind in order:
        hit = (lk.norm or {}).get(kind, {}).get(key)
        if hit:
            return kind, hit[0], hit[1]
    return None


def split_payee(tail: str, lk: Lookups) -> str:
    """Cut the payee name off the front of '<Payee> <free text>'."""
    words = tail.split()
    norm = lk.norm or {}
    for n in range(len(words), 0, -1):       # longest prefix that is a known name
        cand = " ".join(words[:n])
        if cand in lk.supplier or cand in lk.customer or cand in lk.person_name:
            return cand
        if norm and any(norm_name(cand) in names for names in norm.values()):
            return cand
    keep = 0
    for i, w in enumerate(words):            # else: leading run of capitalised words
        if i and any(ch.isdigit() for ch in w):
            break                            # a reference or period (Q3, INV-9) ends the name
        if i == 0 or w[:1].isupper():
            keep = i + 1                     # the first word always belongs to the name (eBay, 3M)
        elif w.lower() not in NAME_JOINERS:
            break                            # joiners stay only when a capitalised word follows
    return " ".join(words[:keep]) if keep else tail


def merge_split_payees(entries: Dict[str, "EntryRow"], numbers: Sequence[str], stats: Dict[str, Counter]) -> None:
    """One payee split into several names ('X Planning', 'X Planning Per Agreement') is merged
    into the shortest name of two or more words that occurs at least twice. Counted in stats['wire']."""
    names = Counter(str(entries[n][E_PARTY]) for n in numbers)
    target: Dict[str, str] = {}
    for name in names:
        words = name.split()
        for n in range(2, len(words)):
            cand = " ".join(words[:n])
            if names.get(cand, 0) >= 2:
                target[name] = cand
                break
    for n in numbers:
        new = target.get(str(entries[n][E_PARTY]))
        if new:
            entries[n][E_PARTY] = new
            stats["wire"]["entries_merged_into_shorter_payee_name"] += 1
    stats["wire"]["distinct_unlisted_payees"] = len(set(names) - set(target))


class MemoParser:
    """Applies MEMO_PATTERNS to a memo, source-specific patterns first."""

    def __init__(self, lookups: Lookups, patterns: Sequence[MemoPattern] = tuple(MEMO_PATTERNS)) -> None:
        self.lk = lookups
        self.patterns = list(patterns)
        self._open = {p.name for p in self.patterns if not p.anchored}
        self._by_source: Dict[str, Tuple[List[MemoPattern], List[MemoPattern]]] = {}

    def _for_source(self, source: str) -> Tuple[List[MemoPattern], List[MemoPattern]]:
        """Patterns declared for this source, and the anchored patterns of other sources as fallback."""
        if source not in self._by_source:
            own = [p for p in self.patterns if source in p.sources]
            self._by_source[source] = (own, [p for p in self.patterns if source not in p.sources and p.anchored])
        return self._by_source[source]

    def parse(self, source: str, memo: str) -> Parsed:
        """Parse one memo into party, ref and employee number.

        The Source's own patterns come first. Anchored patterns of other Sources are tried when
        none matched, or when only an open own pattern matched and its party is in no list
        (so 'AP pymt - X inv 5' is a payment even under an AP Source). Open patterns never
        match another Source.
        """
        own, rest = self._for_source(source)
        hit = self._first(own, memo)
        if hit and not (hit.pattern in self._open and hit.party_name and hit.party_id is None):
            return hit
        other = self._first(rest, memo)
        if other:
            return other._replace(fallback=True)
        return hit or NO_MATCH

    def _first(self, patterns: Sequence[MemoPattern], memo: str) -> Optional[Parsed]:
        """First match whose party is in a list, else the first match."""
        fallback: Optional[Parsed] = None
        for pat in patterns:
            m = pat.regex.search(memo)
            if not m:
                continue
            parsed = self._build(pat, m.groupdict())
            if parsed.party_name is None or parsed.party_id is not None:
                return fallback if (fallback and parsed.party_name is None) else parsed
            fallback = fallback or parsed
        return fallback

    def _build(self, pat: MemoPattern, groups: Dict[str, Optional[str]]) -> Parsed:
        """Turn regex groups into a Parsed result."""
        party = (groups.get("party") or "").strip() or None
        split = normalised = False
        if party is None and groups.get("tail"):
            party, split = split_payee(groups["tail"] or "", self.lk), True
        kind, pid = resolve_party(party, pat.hint, self.lk) if party else (None, None)
        if party and pid is None:
            hit = resolve_party_normalised(party, pat.hint, self.lk)
            if hit:
                (kind, pid, party), normalised = hit, True
        return Parsed(pat.name, kind, party, pid, groups.get("ref"), groups.get("empno"),
                      False, split and pid is None, normalised)


# ------------------------------------------------------------------------------ ledger

def sniff_ledger(path: pathlib.Path) -> Tuple[Set[str], Counter]:
    """Pre-pass over the ledger: the distinct date cells and the decimal-separator votes of the
    money cells, for choose_date_order() and choose_decimal_comma()."""
    dates: Set[str] = set()
    votes: Counter = Counter()
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as fh:
        reader = csv.reader(fh)
        header = [h.strip() for h in next(reader, [])]
        if any(c not in header for c in (L_DATE, L_DEBIT, L_CREDIT)):
            return dates, votes              # read_ledger raises the clear error
        i_date, i_dr, i_cr, width = header.index(L_DATE), header.index(L_DEBIT), header.index(L_CREDIT), len(header)
        for row in reader:
            if len(row) < width:
                continue
            dates.add(row[i_date])
            for cell in (row[i_dr], row[i_cr]):
                if cell:
                    vote = _decimal_vote(cell)
                    if vote:
                        votes[vote] += 1
    return dates, votes


def _actor_id(cell: str, pidx: PersonIndex, stats: Counter) -> Optional[str]:
    """Preparer/Approver ID cell -> person id; NULL for NON_PERSON_ACTORS; the raw cell (counted) otherwise."""
    raw = cell.strip()
    if not raw or raw.lower() in NON_PERSON_ACTORS:
        return None
    pid = pidx.find(raw)
    if pid is None:
        stats["preparer_or_approver_id_not_a_known_person_id_kept_as_written"] += 1
        return raw
    return pid


def read_ledger(path: pathlib.Path, entries: Dict[str, EntryRow], stats: Counter,
                pidx: Optional[PersonIndex] = None, date_order: str = DATE_ORDER_DEFAULT,
                decimal_comma: Optional[bool] = None,
                examples: Optional[Counter] = None) -> Iterator[Tuple[object, ...]]:
    """Single pass over the ledger: yield line tuples and fold entry-level values into `entries`.

    Counted in `stats`, never guessed: amount cells that are not numbers, dates that are not
    real dates (stored as written), rows whose Line ID was already seen (dropped, and not
    added to the entry amount). `examples` collects the offending cell texts.
    """
    pidx = pidx or PersonIndex()
    seen_lines: Set[str] = set()
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as fh:
        reader = csv.reader(fh)
        header = [h.strip() for h in next(reader, [])]
        missing = [c for c in LEDGER_REQUIRED if c not in header]
        if missing:
            raise ValueError(f"ledger is missing columns: {missing}")
        ix = {c: header.index(c) for c in LEDGER_REQUIRED}
        i_entry, i_line, i_date, i_src = ix[L_ENTRY], ix[L_LINE_ID], ix[L_DATE], ix[L_SOURCE]
        i_doc, i_memo, i_acct, i_dr, i_cr = ix[L_DOC], ix[L_MEMO], ix[L_ACCOUNT], ix[L_DEBIT], ix[L_CREDIT]
        i_prep, i_appr = ix[L_PREPARER_ID], ix[L_APPROVER_ID]
        width, plen = len(header), len(ACCOUNT_PREFIX)
        for row in reader:
            if len(row) < width:
                if any(row):
                    stats["ledger_rows_skipped_short"] += 1
                continue
            stats["rows_read"] += 1
            number = row[i_entry]
            debit, credit = to_amount(row[i_dr], decimal_comma), to_amount(row[i_cr], decimal_comma)
            for cell, value in ((row[i_dr], debit), (row[i_cr], credit)):
                if value is None and cell.strip():
                    stats["amount_cells_not_a_number_stored_as_NULL"] += 1
                    if examples is not None:
                        examples[("amount", cell.strip())] += 1
            account = row[i_acct]
            if account.startswith(ACCOUNT_PREFIX):
                account = account[plen:]
            e = entries.get(number)
            if e is None:
                posted = to_iso(row[i_date], date_order)
                if posted is None:
                    stats["entry_dates_not_a_real_date_stored_as_written"] += 1
                    if examples is not None:
                        examples[("date", row[i_date].strip())] += 1
                e = [number, posted or row[i_date].strip(), row[i_src], row[i_doc] or None,
                     row[i_memo].strip(), 0.0, None, None, None, None, None, None, None, None, None]
                entries[number] = e
            if e[E_PREP] is None and row[i_prep]:
                e[E_PREP] = _actor_id(row[i_prep], pidx, stats)
            if e[E_APPR] is None and row[i_appr]:
                e[E_APPR] = _actor_id(row[i_appr], pidx, stats)
            if row[i_line] in seen_lines:
                stats["rows_dropped_duplicate_line_id"] += 1
                continue
            seen_lines.add(row[i_line])
            if debit:
                e[E_AMOUNT] += debit  # type: ignore[operator]
            yield (row[i_line], number, account, debit, credit)


def enrich_entries(entries: Dict[str, EntryRow], parser: MemoParser, lk: Lookups,
                   stats: Dict[str, Counter]) -> Dict[str, str]:
    """Fill party, ref and employee columns on every entry; return entry -> pattern name."""
    roles: Dict[str, str] = {}
    split: List[str] = []
    cache: Dict[Tuple[str, str], Parsed] = {}
    for number, e in entries.items():
        source, memo = str(e[E_SOURCE]), str(e[E_MEMO])
        key = (source, memo)
        parsed = cache.get(key)
        if parsed is None:
            parsed = cache[key] = parser.parse(source, memo)
        e[E_AMOUNT] = round(float(e[E_AMOUNT]), 2)  # type: ignore[arg-type]
        e[E_KIND], e[E_PARTY], e[E_PARTY_ID] = parsed.party_kind, parsed.party_name, parsed.party_id
        e[E_REF], e[E_EMPNO], e[E_MEMO_KIND] = parsed.ref, parsed.employee_no, parsed.pattern
        if parsed.employee_no:
            e[E_EMPID] = employee_id_for(parsed.employee_no, lk)
        elif parsed.party_name in lk.person_name and parsed.party_id is None:
            e[E_EMPID], e[E_EMPNO] = lk.person_name[parsed.party_name]   # payee is a staff member
        elif parsed.split:
            split.append(number)                                         # unlisted payee cut from free text
        _count(stats, source, memo, parsed, e)
        if parsed.pattern:
            roles[number] = parsed.pattern
    if split:
        merge_split_payees(entries, split, stats)
    return roles


def _count(stats: Dict[str, Counter], source: str, memo: str, parsed: Parsed, e: EntryRow) -> None:
    """Update the summary counters for one entry."""
    stats["entries"][source] += 1
    if parsed.pattern is None:
        stats["unmatched"][(source, memo_shape(memo))] += 1
        return
    stats["matched"][source] += 1
    stats["kinds"][(source, parsed.pattern)] += 1
    if parsed.fallback:
        stats["fallback"][source] += 1
    if parsed.normalised:
        stats["party_normalised"][source] += 1
    if (parsed.pattern == INVOICE_PATTERN and parsed.party_id is None and parsed.party_name
            and " - " in parsed.party_name):
        stats["ap_dash_prefix"][parsed.party_name.split(" - ")[0]] += 1
    if parsed.party_name:
        stats["party_named"][source] += 1
    if parsed.party_id:
        stats["party_resolved"][source] += 1
    if parsed.employee_no:
        stats["emp_named"][source] += 1
        if e[E_EMPID]:
            stats["emp_resolved"][source] += 1


def pair_invoices(entries: Dict[str, EntryRow], roles: Dict[str, str],
                  stats: Stats = None) -> List[Tuple[str, str, Optional[int]]]:
    """Pair each AP invoice entry with payment entries on (party_name, full ref).

    Only invoices posted in an SRC_AP source and payments posted in an SRC_PAY source are
    paired; entries with those memo kinds under any other Source are counted, not paired.
    """
    counts: Counter = Counter()
    payments: Dict[Tuple[object, object], List[str]] = defaultdict(list)
    for number, role in roles.items():
        if role == PAYMENT_PATTERN:
            e = entries[number]
            if e[E_SOURCE] not in SRC_PAY:
                counts[f"{PAYMENT_PATTERN} entries outside the payment sources {SRC_PAY}, not paired"] += 1
                continue
            payments[(e[E_PARTY], e[E_REF])].append(number)
    pairs: List[Tuple[str, str, Optional[int]]] = []
    invoices = fan_out = 0
    for number, role in roles.items():
        if role != INVOICE_PATTERN:
            continue
        inv = entries[number]
        if inv[E_SOURCE] not in SRC_AP:
            counts[f"{INVOICE_PATTERN} entries outside the AP sources {SRC_AP}, not paired"] += 1
            continue
        invoices += 1
        paid_by = payments.get((inv[E_PARTY], inv[E_REF]), ())
        fan_out = max(fan_out, len(paid_by))
        for pay in paid_by:
            pairs.append((number, pay, days_between(str(inv[E_DATE]), str(entries[pay][E_DATE]))))
    if stats is not None:
        stats["pairing"].update(counts)
        stats["pairing_info"].update({"invoices": invoices, "payments": sum(map(len, payments.values())),
                                      "pairs": len(pairs), "max_payments_per_invoice": fan_out,
                                      "pairs_without_lag": sum(1 for p in pairs if p[2] is None)})
    return pairs


# ----------------------------------------------------------------------------- storage

def _batches(rows: Iterable[Tuple[object, ...]], size: int = BATCH) -> Iterator[List[Tuple[object, ...]]]:
    """Chunk an iterable into lists of at most `size` rows."""
    batch: List[Tuple[object, ...]] = []
    for row in rows:
        batch.append(row)
        if len(batch) >= size:
            yield batch
            batch = []
    if batch:
        yield batch


def insert(con: sqlite3.Connection, table: str, width: int, rows: Iterable[Sequence[object]],
           cols: Optional[Sequence[str]] = None) -> None:
    """executemany into a table, in batches; `cols` names the columns when order must not be assumed."""
    names = f" ({','.join(cols)})" if cols else ""
    sql = f"INSERT OR IGNORE INTO {table}{names} VALUES ({','.join('?' * width)})"
    for batch in _batches(rows):  # type: ignore[arg-type]
        con.executemany(sql, batch)


def clear_tables(con: sqlite3.Connection) -> None:
    """Delete every row of the tables this loader owns."""
    for table in LOADED_TABLES:
        con.execute(f"DELETE FROM {table}")


def table_counts(con: sqlite3.Connection) -> Dict[str, int]:
    """Row count per loaded table."""
    return {t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in LOADED_TABLES}


# -------------------------------------------------------------------------------- main

def _optional_columns(rec: Dict[str, List[Dict[str, str]]]) -> Dict[str, List[Tuple[str, bool, int, int]]]:
    """Per table: (optional column, missing from every file, empty cells, rows)."""
    out: Dict[str, List[Tuple[str, bool, int, int]]] = {}
    for table, cols in OPTIONAL_COLUMNS.items():
        rows = rec.get(table) or []
        if rows:
            out[table] = [(c, all(c not in r for r in rows), sum(1 for r in rows if clean(r.get(c)) is None),
                           len(rows)) for c in cols]
    return out


def load(dataset: str, con: Optional[sqlite3.Connection] = None,
         data_dir: Optional[pathlib.Path] = None) -> Dict[str, object]:
    """Refill the free-data tables for a dataset and return the summary."""
    base = data_dir or (db.ROOT / "data" / dataset)
    if con is not None and con.in_transaction:
        raise RuntimeError("engine.load.load() needs a connection with no open transaction: "
                           "commit or roll back your pending changes first (nothing was changed)")
    own = con is None
    con = con or db.connect(dataset)
    con.execute("PRAGMA busy_timeout=30000")
    db.migrate(con)
    stats: Dict[str, Counter] = defaultdict(Counter)
    report: Dict[str, list] = {}
    formats: Dict[str, str] = {}

    ledger_dates, votes = sniff_ledger(base / LEDGER_FILE)
    ledger_order, how = choose_date_order(ledger_dates)
    formats["date order, ledger"] = f"{ledger_order} ({how})"
    decimal_comma, how = choose_decimal_comma(votes)
    formats["decimal separator, ledger"] = how

    rec = find_records(base / RECORDS_DIR, report)
    orders: Dict[str, str] = {}
    for table, cols in (("delegation", ("valid from", "valid to")), ("disclosure", ("filed on",))):
        cells = [r.get(c, "") for r in rec[table] for c in cols]
        orders[table], how = choose_date_order(cells, inherit=ledger_order)
        if any(_DATE_NUM.match(c.strip()) for c in cells):     # ISO-only files have no order to report
            formats[f"date order, {table}"] = f"{orders[table]} ({how})"
    role_limits = build_role_limits(rec["role_limit"], stats)
    title_role = {str(r[1]).lower(): r[0] for r in reversed(role_limits) if r[1]}
    pidx = PersonIndex.from_rows(rec["person"])
    formats["person id pattern"] = (f"{pidx.regex.pattern} (derived from {len(pidx.canon):,} staff directory ids)"
                                    if pidx.derived else
                                    f"{pidx.regex.pattern} (FALLBACK PERSON_ID_RE: no staff directory ids found)")
    persons = build_persons(rec["person"], title_role, pidx, stats)
    suppliers = build_simple(rec["supplier"], "supplier id", ("category", "city"), stats)
    customers = build_simple(rec["customer"], "customer id", ("city",), stats)
    lookups = build_lookups(persons, suppliers, customers)

    entries: Dict[str, EntryRow] = {}
    try:
        con.execute("BEGIN IMMEDIATE")
        clear_tables(con)
        insert(con, "role_limit", 4, role_limits)
        insert(con, "person", 8, persons)
        insert(con, "supplier", 4, suppliers)
        insert(con, "customer", 3, customers)
        insert(con, "access_right", 3, build_access_rights(rec["access_right"]))
        insert(con, "delegation", 5, build_delegations(rec["delegation"], pidx, stats, orders["delegation"]))
        insert(con, "disclosure", 5, build_disclosures(rec["disclosure"], pidx, stats, orders["disclosure"]))
        insert(con, "line", 5, read_ledger(base / LEDGER_FILE, entries, stats["ledger"], pidx, ledger_order,
                                           decimal_comma, stats["examples"]))
        roles = enrich_entries(entries, MemoParser(lookups), lookups, stats)
        insert(con, "entry", len(ENTRY_COLS), entries.values(), ENTRY_COLS)
        insert(con, "invoice_payment", 3, pair_invoices(entries, roles, stats))
        con.commit()
    except BaseException:
        con.rollback()
        raise
    tables = table_counts(con)
    ledger = stats["ledger"]
    rows_read = ledger.pop("rows_read", 0)
    lost = rows_read - ledger["rows_dropped_duplicate_line_id"] - tables["line"]
    if lost:
        ledger["ledger_rows_read_but_not_stored_in_line"] = lost
    for key in [k for k, n in ledger.items() if not n]:
        del ledger[key]
    summary: Dict[str, object] = {"tables": tables, "stats": stats, "ledger_rows_read": rows_read,
                                  "missing_records": [t for t, rows in rec.items() if not rows],
                                  "formats": formats, "records_report": report,
                                  "optional_columns": _optional_columns(rec)}
    if own:
        con.close()
    return summary


def _top(counter: Counter, n: int = SUMMARY_TOP) -> str:
    """'a (3), b (1), ...' for the most common keys."""
    items = [f"{k} ({v:,})" for k, v in counter.most_common(n)]
    return ", ".join(items) + (", ..." if len(counter) > n else "")


def print_checks(summary: Dict[str, object]) -> None:
    """Print the format decisions and every counter of values that were not understood."""
    stats: Dict[str, Counter] = summary["stats"]  # type: ignore[assignment]
    tables: Dict[str, int] = summary["tables"]  # type: ignore[assignment]
    print("\nFormats")
    for key, text in summary.get("formats", {}).items():  # type: ignore[union-attr]
        print(f"  {key}: {text}")
    print("\nRecords files")
    report: Dict[str, list] = summary.get("records_report", {})  # type: ignore[assignment]
    for table, path, n in report.get("files", []):
        print(f"  {'!' if not n else ' '} {table:<13}<- {path} ({n:,} rows)")
    by_header: Dict[Tuple[str, ...], List[str]] = defaultdict(list)
    for path, header in report.get("unmatched", []):
        by_header[header].append(path)
    for header, paths in by_header.items():
        print(f"  ! not loaded, header matches no table: {paths[0]}"
              f"{f' (+{len(paths) - 1} more)' if len(paths) > 1 else ''}  columns: {', '.join(header)}")
    for table, cols in summary.get("optional_columns", {}).items():  # type: ignore[union-attr]
        cells = [f"{c} {'COLUMN MISSING' if gone else f'{100 * empty / n:.0f}% empty'}" for c, gone, empty, n in cols]
        flag = "!" if any(gone and c != "role" for c, gone, _, _ in cols) else " "
        print(f"  {flag} optional columns of {table}: {'; '.join(cells)}")
    for key, n in stats["records"].items():
        print(f"  ! {key}: {n:,}")

    print("\nChecks")
    role = stats["role"]
    print(f"  persons with role resolved: {role['resolved']:,} / {role['total']:,}")
    if stats["role_unresolved_titles"]:
        print(f"  ! top titles with no role in the authority matrix: {_top(stats['role_unresolved_titles'])}")
    for text, n in stats["role_limit_skipped"].items():
        print(f"  ! authority matrix row skipped, limit is neither a number nor unlimited: {text}"
              f"{f' ({n} rows)' if n > 1 else ''}")
    unresolved = stats["person_unresolved"]
    print(f"  person id cells that failed to resolve: {sum(unresolved.values()):,}"
          f"{' ! ' + _top(unresolved, 10) if unresolved else ''}")
    bad = stats["bad_dates"]
    print(f"  record dates that are not a real date (stored NULL): {sum(bad.values()):,}"
          f"{' ! ' + _top(bad, 10) if bad else ''}")
    print(f"  ledger rows read: {summary.get('ledger_rows_read', 0):,}; stored in line: {tables.get('line', 0):,}")
    for key, n in stats["ledger"].items():
        print(f"  ! {key}: {n:,}")
    for kind in ("amount", "date"):
        seen = Counter({cell: n for (k, cell), n in stats["examples"].items() if k == kind})
        if seen:
            print(f"  ! {kind} cells not understood, most common: {_top(seen)}")
    info = stats["pairing_info"]
    print(f"  invoice-payment pairs: {info['pairs']:,} from {info['invoices']:,} invoices and "
          f"{info['payments']:,} payments; most payments on one invoice: {info['max_payments_per_invoice']:,}")
    if info["max_payments_per_invoice"] > 1:
        print("  ! an invoice key (party, ref) has several payments: check for a recurring reference")
    if info["pairs_without_lag"]:
        print(f"  ! pairs with no lag_days because a date is not a real date: {info['pairs_without_lag']:,}")
    if tables.get("entry") and not info["pairs"]:
        print("  ! no invoice-payment pair was made: check SRC_AP / SRC_PAY and the memo patterns")
    for key, n in stats["pairing"].items():
        print(f"  ! {key}: {n:,}")
    if stats["ap_dash_prefix"]:
        print(f"  ! AP invoices of unlisted suppliers whose name contains ' - ' (an adjustment wording missing "
              f"from AP_ADJUSTMENT_PREFIXES?), by text before the dash: {_top(stats['ap_dash_prefix'])}")
    wire = stats["wire"]
    if wire:
        print(f"  unlisted payees cut from free text: {wire['distinct_unlisted_payees']:,} distinct names; "
              f"entries merged into a shorter payee name: {wire['entries_merged_into_shorter_payee_name']:,}")
    if stats["party_normalised"]:
        print(f"  parties matched to a list only after ignoring case and punctuation: "
              f"{sum(stats['party_normalised'].values()):,} ({_top(stats['party_normalised'])})")

    print("\nSource x memo_kind (entries); 'by fallback' = matched by a pattern of another Source")
    by_source: Dict[str, List[Tuple[str, int]]] = defaultdict(list)
    for (source, kind), n in stats["kinds"].items():
        by_source[source].append((kind, n))
    for source, n in sorted(stats["entries"].items(), key=lambda kv: -kv[1]):
        kinds = ", ".join(f"{k} {c:,}" for k, c in sorted(by_source[source], key=lambda kv: -kv[1]))
        none = n - stats["matched"][source]
        fb = stats["fallback"][source]
        print(f"  {'!' if fb or none else ' '} {source:<20}{kinds or '-'}{f', (no pattern) {none:,}' if none else ''}"
              f"; by fallback {fb:,}")


def print_summary(summary: Dict[str, object], seconds: float) -> None:
    """Print rows per table, party resolution by source and unmatched memo shapes."""
    stats: Dict[str, Counter] = summary["stats"]  # type: ignore[assignment]
    print("Rows per table")
    for table, n in summary["tables"].items():  # type: ignore[union-attr]
        print(f"  {table:<16}{n:>10,}")
    for table in summary["missing_records"]:  # type: ignore[union-attr]
        print(f"  ! no records file found for table '{table}' (check RECORD_HEADERS)")
    print_checks(summary)
    print("\nParty resolution by Source (share of entries); '!' = under half of the named parties are in a list")
    print(f"  {'source':<20}{'entries':>9}{'pattern':>9}{'party':>8}{'party_id':>10}{'emp_no':>8}{'emp_id':>8}")
    for source, n in sorted(stats["entries"].items(), key=lambda kv: -kv[1]):
        cells = [f"{100 * stats[k][source] / n:.1f}%" for k in
                 ("matched", "party_named", "party_resolved", "emp_named", "emp_resolved")]
        low = " !" if stats["party_named"][source] and 2 * stats["party_resolved"][source] < stats["party_named"][source] else ""
        print(f"  {source:<20}{n:>9,}{cells[0]:>9}{cells[1]:>8}{cells[2]:>10}{cells[3]:>8}{cells[4]:>8}{low}")
    total = sum(stats["entries"].values()) or 1
    print(f"  {'ALL':<20}{total:>9,}{100 * sum(stats['matched'].values()) / total:>8.1f}%"
          f"{100 * sum(stats['party_named'].values()) / total:>7.1f}%"
          f"{100 * sum(stats['party_resolved'].values()) / total:>9.1f}%")
    unmatched = stats["unmatched"]
    print(f"\nTop {UNMATCHED_TOP} memo shapes that matched no pattern "
          f"({sum(unmatched.values()):,} entries, {len(unmatched):,} shapes)")
    for (source, shape), n in unmatched.most_common(UNMATCHED_TOP):
        print(f"  {n:>7,}  [{source}] {shape}")
    if not unmatched:
        print("  (none)")
    print(f"\nLoaded in {seconds:.1f}s")


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Command line entry point."""
    ap = argparse.ArgumentParser(description="Load the free data (ledger + records) into SQLite.")
    ap.add_argument("dataset", help="folder name under data/, e.g. practice")
    args = ap.parse_args(argv)
    started = time.time()
    summary = load(args.dataset)
    print_summary(summary, time.time() - started)
    return 0


if __name__ == "__main__":
    sys.exit(main())
