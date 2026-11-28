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
PERSON_ID_RE = re.compile(r"\bp-\d+\b")      # the id inside "Name (p-00123)"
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


def _p(name: str, sources: Tuple[str, ...], hint: str, pattern: str) -> MemoPattern:
    """Build one compiled memo pattern."""
    return MemoPattern(name, sources, hint, re.compile(pattern))


# Order: when several patterns match, the first whose party is found in the supplier/customer
# lists wins, else the first that matched. Keep patterns with a fixed prefix ('AP pymt - ')
# above the open ones ('<Supplier> inv <ref>') so an unknown Source still gets the right one.
# Group "tail" = payee followed by free text; the payee is cut out by split_payee().
MEMO_PATTERNS: List[MemoPattern] = [
    # 'AP pymt - <Supplier> inv <ref>'
    _p("ap_payment", SRC_PAY, "supplier", r"^AP pymt - (?P<party>.+) inv (?P<ref>\S+)$"),
    # 'Refund - <Supplier> duplicate pymt inv <ref>'
    _p("supplier_refund", SRC_RCPT, "supplier", r"^Refund - (?P<party>.+?)(?: duplicate)? pymt inv (?P<ref>\S+)$"),
    # 'Deposit - <Customer>'
    _p("customer_deposit", SRC_RCPT, "customer", r"^Deposit - (?P<party>.+)$"),
    # '<Adjustment text> - <Supplier> inv <ref>'  (void duplicate, keying correction, ...)
    _p("ap_adjustment", SRC_AP, "supplier", r"^(?P<adj>[A-Z][^-]*?) - (?P<party>.+) inv (?P<ref>\S+)$"),
    # '<Supplier> inv <ref>'
    _p("ap_invoice", SRC_AP, "supplier", r"^(?P<party>.+) inv (?P<ref>\S+)$"),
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
       r"^[A-Z][a-z]+(?: [a-z]+| \d+)* (?P<ref>[A-Z]+-\d+)(?: [\dQ][\w-]*)? (?P<party>[A-Z].*)$"),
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

# invoice_payment pairs entries of these two pattern names on (party_name, ref).
INVOICE_PATTERN, PAYMENT_PATTERN = "ap_invoice", "ap_payment"

# Payee splitting when the payee is in no list: the name is the leading run of words that
# start with a capital letter; these lower-case words may sit inside a name.
NAME_JOINERS = {"of", "and", "the", "de", "for", "&"}
UNMATCHED_TOP = 15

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

def to_iso(value: str) -> Optional[str]:
    """Convert MM/DD/YYYY (or an already ISO date) to yyyy-mm-dd, None when empty."""
    v = (value or "").strip()
    if not v:
        return None
    if len(v) == 10 and v[2] == "/" and v[5] == "/":
        return f"{v[6:10]}-{v[0:2]}-{v[3:5]}"
    m = re.match(r"^(\d{1,2})/(\d{1,2})/(\d{4})$", v)
    if m:
        return f"{m.group(3)}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    return v


def to_amount(value: str) -> Optional[float]:
    """Parse a money cell, None when empty or not a number."""
    v = (value or "").strip().replace(",", "")
    if not v:
        return None
    try:
        return float(v)
    except ValueError:
        return None


def clean(value: Optional[str]) -> Optional[str]:
    """Trim a record cell and turn placeholders such as '-' into None."""
    v = (value or "").strip()
    return None if v.lower() in EMPTY_VALUES else v


def person_id_in(value: Optional[str]) -> Optional[str]:
    """Extract p-xxxxx from 'Name (p-xxxxx)' or a bare id."""
    m = PERSON_ID_RE.search(value or "")
    return m.group(0) if m else None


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
    """Read a records CSV, skipping the preamble: the header is the first row after a blank line."""
    with open(path, newline="", encoding="utf-8-sig", errors="replace") as fh:
        rows = [[c.strip() for c in r] for r in csv.reader(fh)]
    blank = next((i for i, r in enumerate(rows) if not any(r)), None)
    start = 0 if blank is None else blank + 1
    while start < len(rows) and not any(rows[start]):
        start += 1
    if start >= len(rows):
        return [], []
    header = [h.lower() for h in rows[start]]
    body = [dict(zip(header, r)) for r in rows[start + 1:] if any(r)]
    return header, body


def find_records(records_dir: pathlib.Path) -> Dict[str, List[Dict[str, str]]]:
    """Group the rows of every records CSV by target table, matched on header columns."""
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
        if table is None or not body:
            continue
        fingerprint = tuple(tuple(r.get(h, "") for h in header) for r in body)
        if fingerprint in seen[table]:      # same register published under two paths
            continue
        seen[table].add(fingerprint)
        found[table].extend(body)
    return found


def _table_for(cols: Set[str]) -> Optional[str]:
    """Pick the table whose required columns are all present (most specific wins)."""
    hits = [t for t, need in RECORD_HEADERS.items() if need <= cols]
    return max(hits, key=lambda t: len(RECORD_HEADERS[t])) if hits else None


def build_role_limits(rows: Iterable[Dict[str, str]]) -> List[Tuple[str, str, Optional[float], Optional[str]]]:
    """Authority matrix rows -> (role, title, approval_limit or None for unlimited, scope)."""
    out: Dict[str, Tuple[str, str, Optional[float], Optional[str]]] = {}
    for r in rows:
        role = r.get("role", "")
        if not role:
            continue
        raw = r.get("approval limit", "")
        limit = None if raw.strip().lower() in UNLIMITED_WORDS else to_amount(raw)
        out.setdefault(role, (role, r.get("title", ""), limit, clean(r.get("scope"))))
    return list(out.values())


def build_persons(rows: Iterable[Dict[str, str]], title_role: Dict[str, str]) -> List[Tuple[object, ...]]:
    """Staff directory rows -> person tuples, role resolved by title (case-insensitive)."""
    out: Dict[str, Tuple[object, ...]] = {}
    for r in rows:
        pid = r.get("person id", "")
        if not pid:
            continue
        title = clean(r.get("title"))
        role = title_role.get((title or "").lower())
        out.setdefault(pid, (pid, clean(r.get("employee no")), r.get("name", ""), title,
                             clean(r.get("department")), clean(r.get("site")),
                             person_id_in(r.get("manager")), role))
    return list(out.values())


def build_simple(rows: Iterable[Dict[str, str]], id_col: str, cols: Sequence[str]) -> List[Tuple[object, ...]]:
    """Rows keyed by id_col -> (id, name, *cols), first occurrence of an id wins."""
    out: Dict[str, Tuple[object, ...]] = {}
    for r in rows:
        key = r.get(id_col, "")
        if key:
            out.setdefault(key, (key, r.get("name", ""), *[clean(r.get(c)) for c in cols]))
    return list(out.values())


def build_access_rights(rows: Iterable[Dict[str, str]]) -> List[Tuple[str, Optional[str], str]]:
    """Access rights rows -> distinct (role, title, right)."""
    out = {(r.get("role", ""), clean(r.get("title")), r.get("right", "")) for r in rows}
    return sorted((x for x in out if x[0] and x[2]), key=lambda x: (x[0], x[2]))


def build_delegations(rows: Iterable[Dict[str, str]]) -> List[Tuple[object, ...]]:
    """Delegation rows -> (from_id, to_id, valid_from, valid_to, scope)."""
    return [(person_id_in(r.get("from")), person_id_in(r.get("to")), to_iso(r.get("valid from", "")),
             to_iso(r.get("valid to", "")), clean(r.get("scope"))) for r in rows]


def build_disclosures(rows: Iterable[Dict[str, str]]) -> List[Tuple[object, ...]]:
    """Disclosure rows -> (filed_on, person_id, supplier_name, supplier_id, nature)."""
    return [(to_iso(r.get("filed on", "")), person_id_in(r.get("employee")), clean(r.get("supplier")),
             clean(r.get("supplier id")), clean(r.get("nature"))) for r in rows]


# ------------------------------------------------------------------------ memo parsing

class Lookups(NamedTuple):
    """Exact-name and employee-number lookups built from the records."""
    supplier: Dict[str, str]       # name -> supplier id
    customer: Dict[str, str]       # name -> customer id
    empno: Dict[str, str]          # employee no -> person id
    person_name: Dict[str, Tuple[str, Optional[str]]]   # unique staff name -> (person id, employee no)


class Parsed(NamedTuple):
    """What a memo yielded."""
    pattern: Optional[str]
    party_kind: Optional[str]
    party_name: Optional[str]
    party_id: Optional[str]
    ref: Optional[str]
    employee_no: Optional[str]


NO_MATCH = Parsed(None, None, None, None, None, None)


def build_lookups(persons: Sequence[Tuple[object, ...]], suppliers: Sequence[Tuple[object, ...]],
                  customers: Sequence[Tuple[object, ...]]) -> Lookups:
    """Index the lists by exact name / employee number; ambiguous names are dropped."""
    names = Counter(p[2] for p in persons)
    return Lookups(
        supplier=_unique_names(suppliers),
        customer=_unique_names(customers),
        empno={str(p[1]): str(p[0]) for p in persons if p[1]},
        person_name={str(p[2]): (str(p[0]), p[1]) for p in persons if names[p[2]] == 1},  # type: ignore[misc]
    )


def _unique_names(rows: Sequence[Tuple[object, ...]]) -> Dict[str, str]:
    """name -> id for names that occur once (a shared name cannot be resolved exactly)."""
    counts = Counter(r[1] for r in rows)
    return {str(r[1]): str(r[0]) for r in rows if counts[r[1]] == 1}


def resolve_party(name: str, hint: str, lk: Lookups) -> Tuple[str, Optional[str]]:
    """Return (party_kind, party_id) by exact name, hinted list first."""
    order = ("customer", "supplier") if hint == "customer" else ("supplier", "customer")
    for kind in order:
        pid = getattr(lk, kind).get(name)
        if pid:
            return kind, pid
    return "other", None


def split_payee(tail: str, lk: Lookups) -> str:
    """Cut the payee name off the front of '<Payee> <free text>'."""
    words = tail.split()
    for n in range(len(words), 0, -1):       # longest prefix that is a known name
        cand = " ".join(words[:n])
        if cand in lk.supplier or cand in lk.customer or cand in lk.person_name:
            return cand
    keep = 0
    for i, w in enumerate(words):            # else: leading run of capitalised words
        if w[:1].isupper():
            keep = i + 1
        elif not (w.lower() in NAME_JOINERS and i + 1 < len(words) and words[i + 1][:1].isupper()):
            break
    return " ".join(words[:keep]) if keep else tail


class MemoParser:
    """Applies MEMO_PATTERNS to a memo, source-specific patterns first."""

    def __init__(self, lookups: Lookups, patterns: Sequence[MemoPattern] = tuple(MEMO_PATTERNS)) -> None:
        self.lk = lookups
        self.patterns = list(patterns)
        self._by_source: Dict[str, Tuple[List[MemoPattern], List[MemoPattern]]] = {}

    def _for_source(self, source: str) -> Tuple[List[MemoPattern], List[MemoPattern]]:
        """Patterns declared for this source, and the rest as fallback."""
        if source not in self._by_source:
            own = [p for p in self.patterns if source in p.sources]
            self._by_source[source] = (own, [p for p in self.patterns if source not in p.sources])
        return self._by_source[source]

    def parse(self, source: str, memo: str) -> Parsed:
        """Parse one memo into party, ref and employee number."""
        own, rest = self._for_source(source)
        return self._first(own, memo) or self._first(rest, memo) or NO_MATCH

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
        if party is None and groups.get("tail"):
            party = split_payee(groups["tail"] or "", self.lk)
        kind, pid = resolve_party(party, pat.hint, self.lk) if party else (None, None)
        return Parsed(pat.name, kind, party, pid, groups.get("ref"), groups.get("empno"))


# ------------------------------------------------------------------------------ ledger

def read_ledger(path: pathlib.Path, entries: Dict[str, EntryRow], stats: Counter) -> Iterator[Tuple[object, ...]]:
    """Single pass over the ledger: yield line tuples and fold entry-level values into `entries`."""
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
            number = row[i_entry]
            debit, credit = to_amount(row[i_dr]), to_amount(row[i_cr])
            account = row[i_acct]
            if account.startswith(ACCOUNT_PREFIX):
                account = account[plen:]
            e = entries.get(number)
            if e is None:
                e = [number, to_iso(row[i_date]) or "", row[i_src], row[i_doc] or None,
                     row[i_memo].strip(), 0.0, None, None, None, None, None, None, None, None, None]
                entries[number] = e
            if debit:
                e[E_AMOUNT] += debit  # type: ignore[operator]
            if e[E_PREP] is None and row[i_prep]:
                e[E_PREP] = person_id_in(row[i_prep]) or row[i_prep].strip() or None
            if e[E_APPR] is None and row[i_appr]:
                e[E_APPR] = person_id_in(row[i_appr]) or row[i_appr].strip() or None
            yield (row[i_line], number, account, debit, credit)


def enrich_entries(entries: Dict[str, EntryRow], parser: MemoParser, lk: Lookups,
                   stats: Dict[str, Counter]) -> Dict[str, str]:
    """Fill party, ref and employee columns on every entry; return entry -> pattern name."""
    roles: Dict[str, str] = {}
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
            e[E_EMPID] = lk.empno.get(parsed.employee_no)
        elif parsed.party_name in lk.person_name and parsed.party_id is None:
            e[E_EMPID], e[E_EMPNO] = lk.person_name[parsed.party_name]   # payee is a staff member
        _count(stats, source, memo, parsed, e)
        if parsed.pattern:
            roles[number] = parsed.pattern
    return roles


def _count(stats: Dict[str, Counter], source: str, memo: str, parsed: Parsed, e: EntryRow) -> None:
    """Update the summary counters for one entry."""
    stats["entries"][source] += 1
    if parsed.pattern is None:
        stats["unmatched"][(source, memo_shape(memo))] += 1
        return
    stats["matched"][source] += 1
    if parsed.party_name:
        stats["party_named"][source] += 1
    if parsed.party_id:
        stats["party_resolved"][source] += 1
    if parsed.employee_no:
        stats["emp_named"][source] += 1
        if e[E_EMPID]:
            stats["emp_resolved"][source] += 1


def pair_invoices(entries: Dict[str, EntryRow], roles: Dict[str, str]) -> List[Tuple[str, str, Optional[int]]]:
    """Pair each AP invoice entry with payment entries on (party_name, full ref)."""
    payments: Dict[Tuple[object, object], List[str]] = defaultdict(list)
    for number, role in roles.items():
        if role == PAYMENT_PATTERN:
            e = entries[number]
            payments[(e[E_PARTY], e[E_REF])].append(number)
    pairs: List[Tuple[str, str, Optional[int]]] = []
    for number, role in roles.items():
        if role != INVOICE_PATTERN:
            continue
        inv = entries[number]
        for pay in payments.get((inv[E_PARTY], inv[E_REF]), ()):
            pairs.append((number, pay, days_between(str(inv[E_DATE]), str(entries[pay][E_DATE]))))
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

def load(dataset: str, con: Optional[sqlite3.Connection] = None,
         data_dir: Optional[pathlib.Path] = None) -> Dict[str, object]:
    """Refill the free-data tables for a dataset and return the summary."""
    base = data_dir or (db.ROOT / "data" / dataset)
    own = con is None
    con = con or db.connect(dataset)
    con.execute("PRAGMA busy_timeout=30000")
    db.migrate(con)
    stats: Dict[str, Counter] = defaultdict(Counter)

    rec = find_records(base / RECORDS_DIR)
    role_limits = build_role_limits(rec["role_limit"])
    title_role = {str(r[1]).lower(): r[0] for r in reversed(role_limits) if r[1]}
    persons = build_persons(rec["person"], title_role)
    suppliers = build_simple(rec["supplier"], "supplier id", ("category", "city"))
    customers = build_simple(rec["customer"], "customer id", ("city",))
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
        insert(con, "delegation", 5, build_delegations(rec["delegation"]))
        insert(con, "disclosure", 5, build_disclosures(rec["disclosure"]))
        insert(con, "line", 5, read_ledger(base / LEDGER_FILE, entries, stats["ledger"]))
        roles = enrich_entries(entries, MemoParser(lookups), lookups, stats)
        insert(con, "entry", len(ENTRY_COLS), entries.values(), ENTRY_COLS)
        insert(con, "invoice_payment", 3, pair_invoices(entries, roles))
        con.commit()
    except BaseException:
        con.rollback()
        raise
    summary: Dict[str, object] = {"tables": table_counts(con), "stats": stats,
                                  "missing_records": [t for t, rows in rec.items() if not rows]}
    if own:
        con.close()
    return summary


def print_summary(summary: Dict[str, object], seconds: float) -> None:
    """Print rows per table, party resolution by source and unmatched memo shapes."""
    stats: Dict[str, Counter] = summary["stats"]  # type: ignore[assignment]
    print("Rows per table")
    for table, n in summary["tables"].items():  # type: ignore[union-attr]
        print(f"  {table:<16}{n:>10,}")
    for table in summary["missing_records"]:  # type: ignore[union-attr]
        print(f"  ! no records file found for table '{table}' (check RECORD_HEADERS)")
    for key, n in stats["ledger"].items():
        print(f"  ! {key}: {n:,}")
    print("\nParty resolution by Source (share of entries)")
    print(f"  {'source':<20}{'entries':>9}{'pattern':>9}{'party':>8}{'party_id':>10}{'emp_no':>8}{'emp_id':>8}")
    for source, n in sorted(stats["entries"].items(), key=lambda kv: -kv[1]):
        cells = [f"{100 * stats[k][source] / n:.1f}%" for k in
                 ("matched", "party_named", "party_resolved", "emp_named", "emp_resolved")]
        print(f"  {source:<20}{n:>9,}{cells[0]:>9}{cells[1]:>8}{cells[2]:>10}{cells[3]:>8}{cells[4]:>8}")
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
