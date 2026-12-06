"""More free-data lead detectors: the Cortea pattern families practice did not plant.

Registered in engine.detect_free.run_detectors, so `python3 -m engine.detect_free <dataset>` runs them with the
others, stores their leads the same way (one evidence row per pattern, source='free', slot='none') and feeds
them to the cross detector. Leads only rank the queue; they never fill a proof slot (docs/33_engine_confidence.md).

    splits            purchases split under an approval limit (authority matrix, policy amounts, cliffs)
    price_drift       one counterparty's amounts trend up against its peers, approved by one person
    costs_as_assets   costs booked to an asset account against the supplier's own or its category's habit,
                      and journals that move purchased cost out of an expense account into an asset
    asset_relief      stock or assets leaving the books outside sales and the regular count process,
                      count losses far outside the count history, disposals to a buyer below book value
    round_trip        a customer's receipt that follows an outgoing payment of about the same amount to the
                      same name, and customers that are also suppliers outside a regular two-way trade
    purchase_cutoff   a supplier's invoices missing from the last month of the financial year and piling up
                      in the first month after it, with no accrual that names the supplier or matches the amount
    reciprocal        two people who approve each other's entries far more than their approval shares explain
    delegation_scope  approvals above the approver's own limit covered only by a delegation whose scope (as the
                      data shows it is used) does not reach the entry's family

Nothing here names a company, a person, an account, a memo wording or an amount. Limits come from the
role_limit table, amounts written in the policy files and cliffs in the data; account types come from the
chart of accounts (a type column when it has one) or, failing that, from the opening balances and how the
ledger uses each account. A rule whose input is missing prints "NOT EVALUATED" and returns no leads.

Dry run on any database (writes nothing):  python3 -m engine.detect_more --db path/to/engine.sqlite
Standard library only, no network.
"""
from __future__ import annotations

import argparse
import html
import math
import pathlib
import re
import sqlite3
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date, timedelta
from typing import Callable, Dict, Iterable, List, Optional, Sequence, Set, Tuple

from engine import acts, load
from engine import detect_free as df
from engine.detect_free import Ctx, Lead, examples, excess_z, find_cliffs, money, placeholder

# =====================================================================================
# CONFIG: tunables and the loader vocabulary these rules read. No company data below.
# =====================================================================================
WEAK, MEDIUM, STRONG = df.WEAK, df.MEDIUM, df.STRONG

INVOICE_KINDS = df.INVOICE_KINDS
WIRE_KINDS = df.WIRE_KINDS
SALES_KINDS = df.SALES_KINDS
PAYMENT_KINDS = ["ap_payment"]            # payables-run payments (paired to invoices in invoice_payment)
RECEIPT_KINDS = ["customer_deposit"]      # money received from customers (refunds from suppliers are not here)
ACCRUAL_KINDS = ["accrual"]
OPENING_KINDS = ["opening_balances"]      # the entry that carries opening balances: its accounts are balance sheet

# Chart-of-accounts columns that may hold an account type, and words in those cells (lower case).
COA_TYPE_COLUMNS = ("type", "account type", "class", "account class", "category", "statement", "group")
COA_TYPE_WORDS = {
    "asset": ("asset",), "liability": ("liabilit", "equity", "capital", "contra"),
    "expense": ("expense", "cost"), "revenue": ("revenue", "income", "sales"),
}

KIND_WEIGHTS: Dict[str, float] = {
    "split_under_limit": MEDIUM,          # party: 3+ entries just under a limit inside a few days (requester unknown)
    "split_approved": MEDIUM,             # person (not a processor) approved the whole cluster
    "split_within_own_limit": MEDIUM,     # same, and each piece sits under their own limit while the sum does not
    "split_prepared": WEAK,               # person (not a processor) keyed the whole cluster
    "price_drift": WEAK,                  # party: amounts trend up against peers
    "price_drift_same_approver": MEDIUM,  # person (not a processor) approves most of the drifting counterparty
    "asset_booking_unusual": MEDIUM,      # party: cost booked to an asset against the supplier's own habit
    "asset_booking_unusual_category": WEAK,   # party: same, against its category's habit only
    "cost_moved_to_asset": MEDIUM,        # person (not a processor) moved purchased cost from expense to an asset
    "asset_relief_unexplained": MEDIUM,   # person (not a processor) wrote stock / assets off outside the count process
    "asset_relief_outlier": WEAK,         # count loss far outside the count history (log scale)
    "disposal_below_book": WEAK,          # party: asset handed to a buyer for less than its book value
    "round_trip_payment": MEDIUM,         # party: receipt follows an outgoing payment of about the same amount
    "round_trip_payer": MEDIUM,           # person (not a processor) prepared those outgoing payments
    "round_trip_rep": WEAK,               # sales rep holding most of that customer's sales
    "customer_is_supplier": WEAK,         # party: in both lists, two-way trade not regular
    "purchase_cutoff": MEDIUM,            # party: invoices missing from year end, piling up after it, no accrual
    "reciprocal_approval": MEDIUM,        # person: two people approve each other far above their approval spread
    "delegation_out_of_scope": MEDIUM,    # person (not a processor): over own limit, only an out-of-scope delegation
}
for _k in (df.ROLE_BOUND_PREPARER, df.ROLE_BOUND_APPROVER):
    KIND_WEIGHTS[_k] = df.KIND_WEIGHTS[_k]

SPLIT_WINDOWS_DAYS = (0, 7)        # pieces on the same day, or within a week of the first one (both tested)

CONFIG: Dict[str, float] = {
    "alpha": 0.05,                 # expected chance hits allowed per rule over the whole ledger
    # (1) splits
    "split_band": 0.05,            # a piece sits in [L x (1 - band), L) (the cliff window of detect_free)
    "split_min_pieces": 3,         # smallest cluster considered: on practice a chance same-day pair just under a
                                   # limit is as unlikely as a real four-piece split at a busy supplier
    "split_alpha": 0.2,            # expected chance split leads per entry type over all counterparty x limit x
                                   # window tests (leads only rank, so a little looser than alpha)
    # (2) price drift
    "drift_min_entries": 8,
    "drift_min_months": 6,
    "drift_max_points": 150,       # thin longer series to this many points (both trend statistics are quadratic)
    "drift_peer_min": 5,           # peers needed in a category, else every counterparty is a peer
    "drift_concentration_z": 3.0,  # top approver's share above their usual share (binomial z)
    # (3) costs as assets
    "habit_min_entries": 4,        # other entries of the supplier (or category peers) needed to speak of a habit
    "rare_flow_share": 0.05,       # an expense -> asset journal is rare in its memo kind below this share
    # (4) asset relief
    "relief_min_history": 8,       # loss entries of a kind needed for a robust comparison
    "relief_z": 4.0,               # robust z (log amounts) for an outlier count loss
    "relief_recurring_dates": 3,   # a kind whose losses fall on this many distinct dates is a count process
    "reciprocal_focus": 0.5,       # (7) each one's approvals must be mostly the other's entries
    # (5) round trip
    "round_trip_days": 30,         # receipt within this many days after the payment
    "round_trip_tolerance": 0.02,  # relative difference allowed between payment and receipt
    "netting_month_share": 0.5,    # two-way trade in this share of active months looks like a netting arrangement
    # (6) purchase cut-off
    "cutoff_min_months": 6,        # months with invoices a supplier needs for a usual rate
    "cutoff_z": 4.0,               # robust z of the year-end month total (low) and the next month's (high)
    "cutoff_accrual_tolerance": 0.005,  # an accrual this close to a late invoice (or their total) covers them;
                                        # practice books several estimate accruals per account each month, so a
                                        # looser match would cover almost anything by chance
}
# =====================================================================================
# END CONFIG
# =====================================================================================


# ----------------------------------------------------------------------------- helpers
def _lead(detector: str, person_id: str, target: Tuple[str, str], kind: str, key: str, note: str,
          entries: Iterable[str], size: float = 0.0) -> Lead:
    entries = list(entries)
    return Lead(detector, person_id, target[0], target[1], kind, key, KIND_WEIGHTS[kind], note,
                examples(entries), float(size), frozenset(entries))


def _marks(kinds: Sequence[str]) -> str:
    return ",".join("?" * len(kinds))


def _day(iso: str) -> int:
    return date.fromisoformat(iso).toordinal()


def binom_tail(k: int, n: int, p: float) -> float:
    """P(X >= k) for X ~ Binomial(n, p)."""
    if k <= 0:
        return 1.0
    if k > n or p <= 0:
        return 0.0
    if p >= 1:
        return 1.0
    return min(1.0, sum(math.comb(n, i) * p ** i * (1 - p) ** (n - i) for i in range(k, n + 1)))


def poisson_cdf(k: int, lam: float) -> float:
    """P(X <= k) for X ~ Poisson(lam)."""
    if k < 0:
        return 0.0
    term = total = math.exp(-lam)
    for i in range(1, k + 1):
        term *= lam / i
        total += term
    return min(1.0, total)


def mann_kendall_z(values: Sequence[float]) -> float:
    """Mann-Kendall trend statistic (values in time order); positive means rising."""
    n = len(values)
    if n < 3:
        return 0.0
    s = sum((values[j] > values[i]) - (values[j] < values[i]) for i in range(n) for j in range(i + 1, n))
    var = n * (n - 1) * (2 * n + 5) / 18.0
    return (s - (1 if s > 0 else -1 if s < 0 else 0)) / math.sqrt(var)


def theil_sen(xs: Sequence[float], ys: Sequence[float]) -> float:
    """Median of pairwise slopes; 0.0 when no two x differ."""
    slopes = [(ys[j] - ys[i]) / (xs[j] - xs[i]) for i in range(len(xs)) for j in range(i + 1, len(xs))
              if xs[j] != xs[i]]
    return statistics.median(slopes) if slopes else 0.0


def robust_z(value: float, peers: Sequence[float]) -> float:
    """(value - median) / (1.4826 x MAD) of the peers, with a tiny floor so identical peers do not divide by 0."""
    if not peers:
        return 0.0
    med = statistics.median(peers)
    mad = statistics.median(abs(p - med) for p in peers)
    return (value - med) / max(1.4826 * mad, 1e-9)


def z_crit(tests: int) -> float:
    """One-sided normal quantile for alpha spread over `tests` tests (Bonferroni)."""
    return statistics.NormalDist().inv_cdf(1.0 - CONFIG["alpha"] / max(1, tests))


def _records_dir(con: sqlite3.Connection) -> Optional[pathlib.Path]:
    """data/<dataset>/records next to the database file, when the database is a file and the folder exists."""
    for row in con.execute("PRAGMA database_list"):
        if row[1] == "main" and row[2]:
            path = pathlib.Path(row[2]).parent / "records"
            return path if path.is_dir() else None
    return None


# ------------------------------------------------------------------- shared ledger facts
class Ledger:
    """Lines, account types and entry facts the rules share; built once per run and cached on the Ctx."""

    def __init__(self, ctx: Ctx) -> None:
        con = ctx.con
        self.lines: Dict[str, List[Tuple[str, float, float]]] = defaultdict(list)
        for e, account, debit, credit in con.execute("SELECT entry_number, account, debit, credit FROM line"):
            self.lines[e].append((account, debit or 0.0, credit or 0.0))
        self.entry: Dict[str, sqlite3.Row] = {r["entry_number"]: r for r in con.execute(
            "SELECT entry_number, posting_date, source, memo, amount, preparer_id, approver_id, party_name,"
            " party_id, employee_id, memo_kind FROM entry")}
        self.notes: List[str] = []
        self.types = self._account_types(con)
        self.purchase_debited: Set[str] = set()      # accounts that supplier invoices and wires debit
        self.cash_like: Set[str] = set()              # asset accounts that pay or receive money
        self.receivable_like: Set[str] = set()        # asset accounts sales debit
        kinds = defaultdict(set)
        for e, rows in self.lines.items():
            k = (self.entry[e]["memo_kind"] if e in self.entry else None) or ""
            for account, debit, credit in rows:
                if debit > 0:
                    kinds[("dr", k)].add(account)
                if credit > 0:
                    kinds[("cr", k)].add(account)
        for k in INVOICE_KINDS + WIRE_KINDS:
            self.purchase_debited |= kinds[("dr", k)]
        # an income-statement account is typed by use before its net sign (one big capitalisation credit must not
        # turn a repairs account into revenue): debited by purchases = expense, credited by sales = revenue
        sales_credited = {a for k in SALES_KINDS for a in kinds[("cr", k)]}
        for a, t in list(self.types.items()):
            if t in ("expense", "revenue") and not self._typed_by_coa.get(a):
                if a in self.purchase_debited:
                    self.types[a] = "expense"
                elif a in sales_credited:
                    self.types[a] = "revenue"
        for k in PAYMENT_KINDS + WIRE_KINDS:
            self.cash_like |= {a for a in kinds[("cr", k)] if self.types.get(a) == "asset"}
        for k in RECEIPT_KINDS:
            self.cash_like |= {a for a in kinds[("dr", k)] if self.types.get(a) == "asset"}
        for k in SALES_KINDS:
            self.receivable_like |= {a for a in kinds[("dr", k)] if self.types.get(a) == "asset"}
        # transfers: a non-purchase entry whose lines are all assets and which credits a cash account funds another
        # cash account (a payroll or sub-account); repeat until nothing new is found
        purchase = set(INVOICE_KINDS + WIRE_KINDS)
        pays: Set[str] = set()       # asset accounts credited in an entry that debits an expense or a liability
        for rows in self.lines.values():
            if any(d > 0 and self.types.get(a) in ("expense", "liability") for a, d, _ in rows):
                pays |= {a for a, _, c in rows if c > 0 and self.types.get(a) == "asset"}
        candidates = pays - self.purchase_debited
        grew = True
        while grew:
            grew = False
            for e, rows in self.lines.items():
                r = self.entry.get(e)
                if r is None or (r["memo_kind"] or "") in purchase or (r["memo_kind"] or "") in OPENING_KINDS:
                    continue
                if not rows or any(self.types.get(a) != "asset" for a, _, _ in rows):
                    continue
                if any(c > 0 and a in self.cash_like for a, _, c in rows):
                    new = ({a for a, d, _ in rows if d > 0} & candidates) - self.cash_like - self.receivable_like
                    if new:
                        self.cash_like |= new
                        grew = True
        self.capitalisable = {a for a, t in self.types.items() if t == "asset"} - self.cash_like - self.receivable_like
        self.fy_start = self._fy_start(con)

    # --- account types
    def _account_types(self, con: sqlite3.Connection) -> Dict[str, str]:
        """account -> asset | liability | expense | revenue.

        1. a type column in the chart of accounts, when there is one;
        2. else balance sheet = accounts in the opening-balances entry or with an opening balance in the first
           trial balance (or in one where every income-statement account restarts at zero); normal side from
           the opening balance (debit = asset) or, for income-statement accounts, from the net of all lines.
        """
        accounts = sorted({a for rows in self.lines.values() for a, _, _ in rows})
        net: Dict[str, float] = defaultdict(float)
        opening_side: Dict[str, float] = {}
        marks = _marks(OPENING_KINDS)
        opening = {r[0] for r in con.execute(f"SELECT entry_number FROM entry WHERE memo_kind IN ({marks})",
                                             OPENING_KINDS)}
        for e, rows in self.lines.items():
            for a, debit, credit in rows:
                if e in opening:
                    opening_side[a] = opening_side.get(a, 0.0) + debit - credit
                else:
                    net[a] += debit - credit
        records = _records_dir(con)
        coa = self._coa_types(records, accounts) if records else {}
        self._typed_by_coa = {a: True for a in coa}
        tb = self._tb_openings(records, accounts) if records else {}
        for a, v in tb.items():
            opening_side.setdefault(a, v)
        out: Dict[str, str] = {}
        for a in accounts:
            if a in coa:
                out[a] = coa[a]
            elif a in opening_side and abs(opening_side[a]) > 0:
                out[a] = "asset" if opening_side[a] > 0 else "liability"
            elif opening_side or coa:
                out[a] = "expense" if net[a] > 0 else "revenue"
        if not out:
            self.notes.append("no chart-of-accounts type, opening balances entry or trial balance: account types unknown")
        else:
            src = "chart of accounts" if coa else "opening balances and trial balances"
            self.notes.append(f"account types from {src}: " + ", ".join(
                f"{t} {n}" for t, n in sorted(Counter(out.values()).items())))
        return out

    @staticmethod
    def _match(code: str, accounts: Sequence[str]) -> List[str]:
        code = code.strip()
        return [a for a in accounts if a == code or a.startswith(code + " ")] if code else []

    def _coa_types(self, records: pathlib.Path, accounts: Sequence[str]) -> Dict[str, str]:
        out: Dict[str, str] = {}
        for path in sorted((records / "chart_of_accounts").glob("*.csv")) if (records / "chart_of_accounts").is_dir() else []:
            header, body = load.read_record_csv(path)
            col = next((c for c in COA_TYPE_COLUMNS if c in header), None)
            code = next((c for c in ("account", "code", "account code", "number") if c in header), None)
            if not col or not code:
                continue
            for r in body:
                cell = (r.get(col) or "").casefold()
                kind = next((t for t, words in COA_TYPE_WORDS.items() if any(w in cell for w in words)), None)
                if kind:
                    for a in self._match(r.get(code) or "", accounts):
                        out[a] = kind
        return out

    def _tb_openings(self, records: pathlib.Path, accounts: Sequence[str]) -> Dict[str, float]:
        """Opening balances from trial balances that start a financial year (the first one, and any later one
        where every account that was zero at the start of the first is zero again)."""
        folder = records / "trial_balance"
        if not folder.is_dir():
            return {}
        tables: List[Dict[str, float]] = []
        for path in sorted(folder.glob("*.csv")):
            header, body = load.read_record_csv(path)
            col = next((c for c in header if "opening" in c), None)
            if not col or "account" not in header:
                continue
            table: Dict[str, float] = {}
            for r in body:
                amount = load.to_amount(r.get(col) or "")
                for a in self._match(r.get("account") or "", accounts):
                    table[a] = amount or 0.0
            if table:
                tables.append(table)
        if not tables:
            return {}
        first = tables[0]
        zero = {a for a, v in first.items() if not v}
        out = {a: v for a, v in first.items() if v}
        for t in tables[1:]:
            if zero and all(not t.get(a) for a in zero if a in t):
                for a, v in t.items():
                    if v:
                        out.setdefault(a, v)
        return out

    def _fy_start(self, con: sqlite3.Connection) -> Optional[date]:
        """First day of the financial year: the opening-balances entry's date when it is a first of a month."""
        marks = _marks(OPENING_KINDS)
        row = con.execute(f"SELECT MIN(posting_date) FROM entry WHERE memo_kind IN ({marks})", OPENING_KINDS).fetchone()
        if row and row[0]:
            d = date.fromisoformat(row[0])
            if d.day == 1:
                return d
        first = con.execute("SELECT MIN(posting_date) FROM entry").fetchone()[0]
        if first and date.fromisoformat(first).day == 1:
            self.notes.append(f"no opening-balances entry: financial year assumed to start with the ledger on {first}")
            return date.fromisoformat(first)
        return None

    # --- per entry
    def debit_accounts(self, e: str) -> List[str]:
        return [a for a, d, _ in self.lines.get(e, []) if d > 0]

    def credit_accounts(self, e: str) -> List[str]:
        return [a for a, _, c in self.lines.get(e, []) if c > 0]


def _ledger(ctx: Ctx) -> Ledger:
    led = getattr(ctx, "_more_ledger", None)
    if led is None:
        led = Ledger(ctx)
        ctx._more_ledger = led   # type: ignore[attr-defined]
    return led


def _processor(ctx: Ctx, memo_kind: Optional[str], source: Optional[str], person_id: Optional[str]) -> Tuple[bool, float]:
    """(role-bound, share) of a preparer. A parsed entry is judged within its memo_kind (detect_free's rule); an
    unparsed one within every person-prepared entry of its ledger source, since the unparsed pool may be tiny."""
    if memo_kind:
        return ctx.preparer_is_processor(memo_kind, person_id), ctx.preparer_share(memo_kind, person_id)
    cache = getattr(ctx, "_more_source_prep", None)
    if cache is None:
        cache = defaultdict(Counter)
        for src, pid, n in ctx.con.execute("SELECT source, preparer_id, COUNT(*) FROM entry WHERE preparer_id IS NOT NULL"
                                           " GROUP BY 1, 2"):
            cache[src][pid] = n
        ctx._more_source_prep = cache   # type: ignore[attr-defined]
    counts = cache[source or ""]
    total = sum(counts.values())
    share = counts[person_id] / total if total and person_id else 0.0
    return share > ctx.processing_bar(counts), share


def _who(ctx: Ctx, rows: Sequence[sqlite3.Row], detector: str, target: Tuple[str, str], key: str, what: str,
         approver_kind: Optional[str], preparer_kind: Optional[str]) -> List[Lead]:
    """Person leads for a pattern: the approver and the preparer who handled at least the dominant share of its
    entries. A person who processes a large share of all entries of that memo_kind gets the role-bound kind."""
    leads: List[Lead] = []
    for col, kind, rb, is_proc, share_of in (
            ("approver_id", approver_kind, df.ROLE_BOUND_APPROVER, ctx.approver_is_processor, ctx.approver_share),
            ("preparer_id", preparer_kind, df.ROLE_BOUND_PREPARER, ctx.preparer_is_processor, ctx.preparer_share)):
        if not kind:
            continue
        people = Counter(r[col] for r in rows if r[col])
        if not people:
            continue
        pid, n = people.most_common(1)[0]
        if n / len(rows) < df.CONFIG["dominant_share"]:
            continue
        mk = Counter(r["memo_kind"] or "" for r in rows if r[col] == pid).most_common(1)[0][0]
        role_bound = is_proc(mk, pid)
        verb = "approved" if col == "approver_id" else "prepared"
        leads.append(_lead(detector, pid, target, rb if role_bound else kind, f"{key}:{verb}",
                           f"{verb} {n} of the {len(rows)} entries of this pattern ({what}); {verb} "
                           f"{share_of(mk, pid):.0%} of all {mk} entries{' (routine role)' if role_bound else ''}",
                           [r["entry_number"] for r in rows if r[col] == pid], n))
    return leads


# ------------------------------------------------------------- (1) splits under a limit
def _policy_amounts(records: Optional[pathlib.Path]) -> Dict[float, str]:
    """Amounts written with a currency code or symbol in the policy files: amount -> file name."""
    out: Dict[float, str] = {}
    if not records or not (records / "policy").is_dir():
        return out
    money_re = re.compile(r"(?:\b[A-Z]{3}|[$€£])\s?(\d[\d,.' ]*\d|\d)")
    for path in sorted((records / "policy").iterdir()):
        if path.suffix.lower() not in (".html", ".htm", ".txt", ".md"):
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        text = re.sub(r"(?is)<(style|script)\b.*?</\1>", " ", text)
        text = html.unescape(re.sub(r"<[^>]+>", " ", text))
        for m in money_re.finditer(text):
            value = load.to_amount(m.group(1).strip())
            if value and value > 0:
                out.setdefault(value, path.name)
    return out


def split_limits(ctx: Ctx, amounts: Sequence[float]) -> Dict[float, str]:
    """Candidate limits: role limits, policy amounts and cliffs in the amounts themselves -> where each came from."""
    limits: Dict[float, str] = {}
    for role, limit in ctx.con.execute("SELECT role, approval_limit FROM role_limit WHERE approval_limit > 0"):
        limits.setdefault(float(limit), f"approval limit of {role}")
    for value, name in _policy_amounts(_records_dir(ctx.con)).items():
        limits.setdefault(value, f"amount in {name}")
    for t, below, above in find_cliffs(amounts):
        limits.setdefault(float(t), f"cliff in the data ({below} just below, {above} just above)")
    return limits


def _clusters(rows: Sequence[sqlite3.Row], lo: float, hi: float, window: int) -> List[List[sqlite3.Row]]:
    """Greedy clusters of entries in [lo, hi) whose dates lie within `window` days of the cluster's first entry."""
    band = [r for r in rows if lo <= r["amount"] < hi]
    out, i = [], 0
    while i < len(band):
        start = _day(band[i]["posting_date"])
        j = i
        while j + 1 < len(band) and _day(band[j + 1]["posting_date"]) - start <= window:
            j += 1
        if j - i + 1 >= CONFIG["split_min_pieces"]:
            out.append(list(band[i:j + 1]))
        i = j + 1
    return out


def detect_splits(ctx: Ctx) -> List[Lead]:
    """Per counterparty: three or more entries on one day or within a week, each in [L x (1 - band), L), together
    over L, where L is a role limit, an amount in a policy file or a cliff in that entry type's amounts.

    Significance comes from the data: the expected number of such clusters at that counterparty if band amounts
    fell at random over its own entries (binomial over its entries in each window, band rate = its own rate
    outside the cluster, never below everyone's), times every counterparty x limit x window tested. Milestone
    billing (pieces weeks apart) and suppliers whose normal invoices sit in the band do not qualify. Payments
    already paired to an invoice are skipped (the invoice is the event). The requester is not in the ledger, so
    the lead sits on the counterparty placeholder; an approver (or preparer) who handled the whole cluster gets a
    person lead, role-bound when they process a large share of that entry type."""
    name = "splits"
    kinds = INVOICE_KINDS + WIRE_KINDS + PAYMENT_KINDS
    if not ctx.have(name, kinds, "invoices, wires and payments"):
        return []
    paired = {r[0] for r in ctx.con.execute("SELECT payment_entry FROM invoice_payment")}
    limits_used: Set[float] = set()
    leads: List[Lead] = []
    windows = sorted({int(d) for d in SPLIT_WINDOWS_DAYS})
    w = CONFIG["split_band"]
    no_party = 0
    for kind in kinds:
        rows = [r for r in ctx.rows([kind], "entry_number, posting_date, amount, preparer_id, approver_id, party_name,"
                                            " memo_kind") if r["entry_number"] not in paired and r["amount"] > 0]
        if not rows:
            continue
        by_party: Dict[str, List[sqlite3.Row]] = defaultdict(list)
        for r in rows:
            if r["party_name"]:
                by_party[r["party_name"]].append(r)
            else:
                no_party += 1
        # per window: entries of the same counterparty inside the window after each entry (any amount)
        after: Dict[Tuple[int, str], int] = {}
        for window in windows:
            for _party, prow in by_party.items():
                days = [_day(r["posting_date"]) for r in prow]
                j = 0
                for i in range(len(prow)):
                    j = max(j, i)
                    while j + 1 < len(prow) and days[j + 1] - days[i] <= window:
                        j += 1
                    after[(window, prow[i]["entry_number"])] = j - i
        limits = split_limits(ctx, [r["amount"] for r in rows])
        tests = len(windows) * len(limits) * sum(1 for prow in by_party.values()
                                                 if len(prow) >= CONFIG["split_min_pieces"])
        for limit, origin in sorted(limits.items()):
            lo = limit * (1 - w)
            p = sum(1 for r in rows if lo <= r["amount"] < limit) / len(rows)
            if not p:
                continue
            for party, prow in sorted(by_party.items()):
                best: Optional[Tuple[float, int, List[List[sqlite3.Row]], float]] = None
                for window in windows:
                    clusters = [c for c in _clusters(prow, lo, limit, window) if sum(r["amount"] for r in c) > limit]
                    if not clusters:
                        continue
                    # the counterparty's own band rate outside the clusters, never below everyone's: a supplier
                    # whose normal invoices sit in this band produces clusters by chance and is judged on that rate
                    inside = {r["entry_number"] for c in clusters for r in c}
                    n_out = len(prow) - len(inside)
                    k_out = sum(1 for r in prow if lo <= r["amount"] < limit and r["entry_number"] not in inside)
                    p_party = max(p, k_out / n_out) if n_out else p

                    def chance(k: int) -> float:
                        """Expected clusters of k or more at this counterparty, times the tests made (Bonferroni)."""
                        return tests * sum(p_party * binom_tail(k - 1, after[(window, r["entry_number"])], p_party)
                                           for r in prow)

                    keep = [c for c in clusters if chance(len(c)) <= CONFIG["split_alpha"]]
                    if keep:
                        e_min = min(chance(len(c)) for c in keep)
                        if best is None or e_min < best[0]:
                            best = (e_min, window, keep, p_party)
                if best is None:
                    continue
                e_min, window, keep, p_party = best
                limits_used.add(limit)
                cited = sorted((r for c in keep for r in c), key=lambda r: (r["posting_date"], r["entry_number"]))
                total = sum(r["amount"] for r in cited)
                target = ctx.target([(cited[0]["entry_number"], party)])
                shown = "; ".join(f"{len(c)} between {c[0]['posting_date']} and {c[-1]['posting_date']} "
                                  f"({money(sum(r['amount'] for r in c))})" for c in keep[:3])
                key = f"free:split:{kind}:{limit:g}"
                what = f"pieces under {money(limit)}, {origin}"
                leads.append(_lead(name, placeholder(party), target, "split_under_limit", key,
                                   f"{len(cited)} {kind} entries in [{money(lo)}, {money(limit)}) within "
                                   f"{window} days of the first, together {money(total)}: {shown}; {money(limit)} is "
                                   f"the {origin}; {p:.1%} of all {kind} entries and {p_party:.1%} of this "
                                   f"counterparty's other entries fall in that band; chance of such a cluster over "
                                   f"{tests} counterparty x limit tests {e_min:.2g}",
                                   [r["entry_number"] for r in cited], len(cited)))
                person_leads = _who(ctx, cited, name, target, key, what, "split_approved", "split_prepared")
                for i, l in enumerate(person_leads):     # an approver whose own limit the pieces sit under
                    role = ctx.persons.get(l.person_id, (None, None, None))[2]
                    own = ctx.con.execute("SELECT approval_limit FROM role_limit WHERE role = ?", (role,)).fetchone()
                    if (l.kind == "split_approved" and own and own[0] is not None
                            and lo <= own[0] <= limit and max(len(c) for c in keep) >= 2):
                        person_leads[i] = _lead(name, l.person_id, target, "split_within_own_limit", l.group_key,
                                                l.note + f"; their own limit is {money(own[0])}, the pieces together "
                                                         f"exceed it", l.covers, l.size)
                leads.extend(person_leads)
    if no_party:
        ctx.warn(name, f"{no_party} entries name no counterparty: not evaluated")
    if not limits_used:
        ctx.warn(name, "no cluster just under any limit is unlikely enough to be chance")
    return leads


# ------------------------------------------------------------------- (2) price drift
def detect_price_drift(ctx: Ctx) -> List[Lead]:
    """Per counterparty: log amounts trend up over time (Mann-Kendall, Bonferroni over counterparties), still trend
    up after removing the median Theil-Sen slope of its category peers (a category-wide rise is inflation, not a
    scheme), and rise in both halves of the series (a single price step, such as a contract indexation, is flat
    in one half). The approver who approves most of
    it, far above their usual share, gets the person lead. Unit prices are not in the ledger: amounts only."""
    name = "price_drift"
    kinds = INVOICE_KINDS + WIRE_KINDS
    if not ctx.have(name, kinds, "invoices and wires"):
        return []
    led = _ledger(ctx)
    category = {r[0]: r[1] for r in ctx.con.execute("SELECT supplier_id, category FROM supplier")}
    by_party: Dict[str, List[sqlite3.Row]] = defaultdict(list)
    for r in ctx.rows(kinds, "entry_number, posting_date, amount, preparer_id, approver_id, party_name, party_id,"
                             " memo_kind", "AND party_name IS NOT NULL AND amount > 0"):
        by_party[r["party_name"]].append(r)
    stats: Dict[str, Tuple[float, float, bool, float]] = {}   # party -> (mk z, slope, both halves up, span days)
    series: Dict[str, Tuple[List[float], List[float]]] = {}
    group: Dict[str, str] = {}
    for party, rows in by_party.items():
        if len(rows) < CONFIG["drift_min_entries"] or len({r["posting_date"][:7] for r in rows}) < CONFIG["drift_min_months"]:
            continue
        step = max(1, math.ceil(len(rows) / CONFIG["drift_max_points"]))
        pts = rows[::step]
        xs = [float(_day(r["posting_date"])) for r in pts]
        ys = [math.log(r["amount"]) for r in pts]
        half = len(pts) // 2
        halves = theil_sen(xs[:half], ys[:half]) > 0 and theil_sen(xs[half:], ys[half:]) > 0
        stats[party] = (mann_kendall_z(ys), theil_sen(xs, ys), halves, xs[-1] - xs[0])
        series[party] = (xs, ys)
        cat = category.get(rows[0]["party_id"] or "")
        group[party] = f"category {cat}" if cat else "account " + ",".join(sorted(set(led.debit_accounts(rows[0]["entry_number"]))))
    if not stats:
        ctx.warn(name, f"no counterparty has {int(CONFIG['drift_min_entries'])} entries over "
                       f"{int(CONFIG['drift_min_months'])} months: not evaluated")
        return []
    crit = z_crit(len(stats))
    members: Dict[str, List[str]] = defaultdict(list)
    for party, g in group.items():
        members[g].append(party)
    leads: List[Lead] = []
    for party, (z, slope, halves, span) in sorted(stats.items()):
        if z < crit or slope <= 0 or not halves:
            continue
        # take out the peers' common trend (inflation, an index rise for the whole category) and test again
        peers = [stats[p][1] for p in members[group[party]] if p != party]
        label = group[party]
        if len(peers) < CONFIG["drift_peer_min"]:
            peers, label = [s[1] for p, s in stats.items() if p != party], "all counterparties"
        common = statistics.median(peers) if peers else 0.0
        xs, ys = series[party]
        rz = mann_kendall_z([y - common * x for x, y in zip(xs, ys)])
        if rz < crit or slope <= common:
            continue
        rows = sorted(by_party[party], key=lambda r: (r["posting_date"], r["entry_number"]))
        growth = math.exp((slope - common) * span) - 1
        target = ctx.target([(rows[-1]["entry_number"], party)])
        key = "free:price_drift"
        cited = [r["entry_number"] for r in reversed(rows)]
        leads.append(_lead(name, placeholder(party), target, "price_drift", key,
                           f"amounts of {len(rows)} entries rise about {growth:.0%} more than its peers' over {span:.0f}"
                           f" days (trend z = {z:.1f}, after removing the median trend of {label} z = {rz:.1f}, needed "
                           f"{crit:.1f} for {len(stats)} counterparties); rises in both halves of the series, so not "
                           f"a single price step", cited, rz))
        approved = [r for r in rows if r["approver_id"]]
        if not approved:
            continue
        top, n = Counter(r["approver_id"] for r in approved).most_common(1)[0]
        mk = approved[0]["memo_kind"] or ""
        total_top = ctx._appr[mk][top]
        total = sum(ctx._appr[mk].values())
        cz = excess_z(n, len(approved), total_top, total)
        if n / len(approved) < df.CONFIG["dominant_share"] or cz < CONFIG["drift_concentration_z"]:
            continue
        role_bound = ctx.approver_is_processor(mk, top)
        leads.append(_lead(name, top, target, df.ROLE_BOUND_APPROVER if role_bound else "price_drift_same_approver",
                           f"{key}:approved",
                           f"approved {n} of the {len(approved)} approved entries of a counterparty whose amounts "
                           f"rise about {growth:.0%} against its peers (their usual share of {mk} approvals is "
                           f"{ctx.approver_share(mk, top):.0%}, z = {cz:.1f}){' (routine role)' if role_bound else ''}",
                           [r["entry_number"] for r in reversed(approved) if r["approver_id"] == top], n))
    return leads


# ---------------------------------------------------------------- (3) costs recorded as assets
def detect_costs_as_assets(ctx: Ctx) -> List[Lead]:
    """(a) A supplier's invoice or wire debiting a capitalisable asset account when most of the supplier's entries
    are expensed, or (weaker) when its category peers expense at least the dominant share of theirs. A real capex supplier books to assets
    every time, and so does its category, so it is not flagged. (b) A journal that credits an expense account
    which purchases debit and debits a capitalisable asset account, in a memo kind where that flow is rare
    (stock-count gains credit a variance account no purchase uses, so they are not flagged)."""
    name = "costs_as_assets"
    led = _ledger(ctx)
    if not led.types:
        ctx.warn(name, "NOT EVALUATED: " + "; ".join(led.notes))
        return []
    if not led.capitalisable:
        ctx.warn(name, "NOT EVALUATED: no capitalisable asset account (assets other than cash and receivables)")
        return []
    leads: List[Lead] = []
    kinds = INVOICE_KINDS + WIRE_KINDS
    category = {r[0]: r[1] for r in ctx.con.execute("SELECT supplier_id, category FROM supplier")}
    by_party: Dict[str, List[Tuple[sqlite3.Row, str]]] = defaultdict(list)   # party -> (entry, 'asset'|'expense')
    for r in ctx.rows(kinds, "entry_number, posting_date, amount, preparer_id, approver_id, party_name, party_id,"
                             " memo_kind", "AND party_name IS NOT NULL"):
        debits = led.debit_accounts(r["entry_number"])
        if any(a in led.capitalisable for a in debits):
            by_party[r["party_name"]].append((r, "asset"))
        elif any(led.types.get(a) == "expense" for a in debits):
            by_party[r["party_name"]].append((r, "expense"))
    cat_counts: Dict[str, Counter] = defaultdict(Counter)
    party_cat: Dict[str, str] = {}
    for party, items in by_party.items():
        cat = category.get(items[0][0]["party_id"] or "") or ""
        party_cat[party] = cat
        if cat:
            for _, t in items:
                cat_counts[cat][(party, t)] += 1
    need = CONFIG["habit_min_entries"]
    dom = df.CONFIG["dominant_share"]
    for party, items in sorted(by_party.items()):
        assets = [r for r, t in items if t == "asset"]
        if not assets:
            continue
        own_exp = sum(1 for _, t in items if t == "expense")
        kind = None
        why = ""
        if own_exp >= need and own_exp > len(assets):        # the supplier is mostly expensed
            kind, why = "asset_booking_unusual", f"its other {own_exp} entries are expensed"
        else:
            cat = party_cat[party]
            peer = Counter()
            for (p, t), n in cat_counts.get(cat, Counter()).items():
                if p != party:
                    peer[t] += n
            peers_n = sum(peer.values())
            if cat and peers_n >= need and peer["expense"] / peers_n >= dom:
                kind = "asset_booking_unusual_category"
                why = f"its category '{cat}' expenses {peer['expense']} of {peers_n} entries from other suppliers"
        if not kind:
            continue
        assets.sort(key=lambda r: -r["amount"])
        accounts = sorted({a for r in assets for a in led.debit_accounts(r["entry_number"]) if a in led.capitalisable})
        ends = sum(1 for r in assets if df._period_end(r["posting_date"]))
        target = ctx.target([(assets[0]["entry_number"], party)])
        key = "free:costs_as_assets:supplier"
        leads.append(_lead(name, placeholder(party), target, kind, key,
                           f"{len(assets)} entries ({money(sum(r['amount'] for r in assets))}) booked to "
                           f"{', '.join(accounts)} while {why}; {ends} of them in the last "
                           f"{int(df.CONFIG['period_end_days'])} days of a month",
                           [r["entry_number"] for r in assets], len(assets)))
        leads.extend(_who(ctx, assets, name, target, key, "cost booked to an asset", None, None))
    # (b) journals moving purchased cost into an asset
    flows: Dict[str, List[str]] = defaultdict(list)
    per_kind = Counter()
    purchase_kinds = set(kinds)
    for e, r in led.entry.items():
        if (r["memo_kind"] or "") in purchase_kinds or not r["preparer_id"]:
            continue
        per_kind[r["memo_kind"] or ""] += 1
        cr = [a for a in led.credit_accounts(e) if led.types.get(a) == "expense" and a in led.purchase_debited]
        dr = [a for a in led.debit_accounts(e) if a in led.capitalisable]
        if cr and dr:
            flows[r["memo_kind"] or ""].append(e)
    skipped = 0
    for mk, found in sorted(flows.items()):
        if mk and len(found) / per_kind[mk] > CONFIG["rare_flow_share"]:
            skipped += len(found)
            continue
        by_prep: Dict[str, List[sqlite3.Row]] = defaultdict(list)
        for e in found:
            by_prep[led.entry[e]["preparer_id"]].append(led.entry[e])
        for pid, rows in sorted(by_prep.items()):
            rows.sort(key=lambda r: -r["amount"])
            role_bound, share = _processor(ctx, mk, rows[0]["source"], pid)
            ends = sum(1 for r in rows if df._period_end(r["posting_date"]))
            pairs = sorted({f"{c} -> {d}" for r in rows for c in led.credit_accounts(r["entry_number"])
                            if led.types.get(c) == "expense" for d in led.debit_accounts(r["entry_number"])
                            if d in led.capitalisable})
            leads.append(_lead(name, pid, ctx.target([(r["entry_number"], r["party_name"]) for r in rows]),
                               df.ROLE_BOUND_PREPARER if role_bound else "cost_moved_to_asset",
                               f"free:costs_as_assets:journal:{mk or 'unparsed'}",
                               f"prepared {len(rows)} {mk or 'unparsed'} journals ({money(sum(r['amount'] for r in rows))})"
                               f" moving cost from an expense account that purchases use into an asset ({'; '.join(pairs[:3])});"
                               f" {len(found)} of {per_kind[mk]} such journals do this; {ends} in the last "
                               f"{int(df.CONFIG['period_end_days'])} days of a month; prepares "
                               f"{share:.0%} of {'them' if mk else 'person-prepared ' + str(rows[0]['source']) + ' entries'}"
                               f"{' (routine role)' if role_bound else ''}",
                               [r["entry_number"] for r in rows], len(rows)))
    if skipped:
        ctx.warn(name, f"{skipped} expense -> asset journals sit in memo kinds where that flow is common: not written")
    return leads


# ------------------------------------------------------------- (4) stock or assets leaving
def detect_asset_relief(ctx: Ctx) -> List[Lead]:
    """Entries that credit a capitalisable asset and debit an expense (a write-off), outside routine system
    relief (memo kinds mostly entered by the system, such as cost of sales on shipment):
    - from a memo kind that is not a recurring count process (losses on fewer than relief_recurring_dates
      dates): an unexplained write-off, on its preparer;
    - inside a recurring count process: a loss far outside the process's own history (robust z on log amounts);
    - disposals (asset credited against a credit-normal balance sheet account such as accumulated
      depreciation) handed to a named buyer for less than book value. A scrapping with no buyer is the
      documented-decoy shape and is only counted in a warning."""
    name = "asset_relief"
    led = _ledger(ctx)
    if not led.types or not led.capitalisable:
        ctx.warn(name, "NOT EVALUATED: " + ("; ".join(led.notes) if not led.types else "no capitalisable asset account"))
        return []
    system_share: Dict[str, float] = {}
    tot, sysn = Counter(), Counter()
    for r in led.entry.values():
        mk = r["memo_kind"] or ""
        tot[mk] += 1
        sysn[mk] += r["preparer_id"] is None
    for mk in tot:
        system_share[mk] = sysn[mk] / tot[mk]
    losses: Dict[str, List[Tuple[sqlite3.Row, float]]] = defaultdict(list)
    disposals: List[Tuple[sqlite3.Row, float, float]] = []
    for e, rows in led.lines.items():
        r = led.entry.get(e)
        if r is None or (r["memo_kind"] or "") in OPENING_KINDS:
            continue
        mk = r["memo_kind"] or ""
        credit_asset = sum(c for a, _, c in rows if a in led.capitalisable)
        if credit_asset <= 0:
            continue
        contra = sum(d for a, d, _ in rows if d > 0 and led.types.get(a) == "liability")
        proceeds = sum(d for a, d, _ in rows if d > 0 and (a in led.cash_like or a in led.receivable_like))
        expensed = sum(d for a, d, _ in rows if d > 0 and led.types.get(a) == "expense")
        if contra > 0 and expensed + proceeds > 0 and sum(d for a, d, _ in rows if a in led.capitalisable) == 0:
            disposals.append((r, credit_asset - contra, proceeds))
        elif expensed > 0 and system_share.get(mk, 0.0) < df.CONFIG["system_min_share"]:
            losses[mk].append((r, min(expensed, credit_asset)))
    leads: List[Lead] = []
    for mk, items in sorted(losses.items()):
        dates = {r["posting_date"] for r, _ in items}
        if mk and len(dates) >= CONFIG["relief_recurring_dates"]:
            if len(items) < CONFIG["relief_min_history"]:
                continue
            logs = [math.log(v) for _, v in items if v > 0]
            for r, v in items:
                if v <= 0:
                    continue
                others = [x for x in logs if x != math.log(v)] or logs
                z = robust_z(math.log(v), others)
                if z < CONFIG["relief_z"]:
                    continue
                med = math.exp(statistics.median(others))
                target = ctx.target([(r["entry_number"], r["party_name"])])
                role_bound = bool(r["preparer_id"]) and _processor(ctx, mk, r["source"], r["preparer_id"])[0]
                leads.append(_lead(name, r["preparer_id"] or placeholder(f"{mk} {r['entry_number']}"), target,
                                   df.ROLE_BOUND_PREPARER if role_bound else "asset_relief_outlier",
                                   f"free:asset_relief:outlier:{mk}:{r['entry_number']}",
                                   f"{mk} loss of {money(v)} on {r['posting_date']} against a typical {money(med)} over "
                                   f"{len(items)} {mk} losses (robust z on log amounts = {z:.1f})"
                                   f"{'; keyed by the person who keys these (routine role)' if role_bound else ''}",
                                   [r["entry_number"]], z))
            continue
        by_prep: Dict[str, List[Tuple[sqlite3.Row, float]]] = defaultdict(list)
        for r, v in items:
            by_prep[r["preparer_id"] or ""].append((r, v))
        for pid, mine in sorted(by_prep.items()):
            mine.sort(key=lambda x: -x[1])
            rows = [r for r, _ in mine]
            target = ctx.target([(r["entry_number"], r["party_name"]) for r in rows])
            note = (f"{len(mine)} {mk or 'unparsed'} entries write {money(sum(v for _, v in mine))} of assets off to "
                    f"expense on {len({r['posting_date'] for r in rows})} date(s), outside the system's routine relief "
                    f"and any recurring count process")
            if not pid:
                leads.append(_lead(name, placeholder(f"{mk or 'unparsed'} write-off"), target,
                                   "asset_relief_unexplained", f"free:asset_relief:{mk or 'unparsed'}", note,
                                   [r["entry_number"] for r in rows], len(rows)))
                continue
            role_bound, share = _processor(ctx, mk, rows[0]["source"], pid)
            leads.append(_lead(name, pid, target, df.ROLE_BOUND_PREPARER if role_bound else "asset_relief_unexplained",
                               f"free:asset_relief:{mk or 'unparsed'}",
                               note + f"; prepares {share:.0%} of {mk or 'person-prepared ' + str(rows[0]['source'])} entries"
                                      f"{' (routine role)' if role_bound else ''}", [r["entry_number"] for r in rows],
                               len(rows)))
    scrapped = 0
    for r, book, proceeds in disposals:
        if not r["party_name"]:
            scrapped += 1
            continue
        if book <= 0 or proceeds >= book * (1 - CONFIG["round_trip_tolerance"]):
            continue
        target = ctx.target([(r["entry_number"], r["party_name"])])
        leads.append(_lead(name, placeholder(r["party_name"]), target, "disposal_below_book", "free:asset_relief:disposal",
                           f"asset with book value {money(book)} went to {r['party_name']} for {money(proceeds)} on "
                           f"{r['posting_date']}", [r["entry_number"]], book - proceeds))
    if scrapped:
        ctx.warn(name, f"{scrapped} disposals name no buyer (scrapping): not written")
    return leads


# ----------------------------------------------------------------------- (5) round trip
def detect_round_trip(ctx: Ctx) -> List[Lead]:
    """A customer's receipt within round_trip_days after an outgoing payment or wire of about the same amount to
    the same name (normalised), and names in both the supplier and the customer list. A netting arrangement
    settles the difference, so it shows no equal gross amounts both ways; a supplier-customer pair trading both
    ways in most active months is that regular shape and is only counted in a warning. Supplier refunds are not
    receipts here (a refunded duplicate payment is the honest twin)."""
    name = "round_trip"
    if not ctx.have(name, RECEIPT_KINDS, "customer receipts"):
        return []
    norm = load.norm_name
    out_rows: Dict[str, List[sqlite3.Row]] = defaultdict(list)
    for r in ctx.rows(PAYMENT_KINDS + WIRE_KINDS, "entry_number, posting_date, amount, preparer_id, approver_id,"
                                                  " party_name, memo_kind", "AND party_name IS NOT NULL"):
        out_rows[norm(r["party_name"])].append(r)
    in_rows: Dict[str, List[sqlite3.Row]] = defaultdict(list)
    for r in ctx.rows(RECEIPT_KINDS, "entry_number, posting_date, amount, party_name, memo_kind",
                      "AND party_name IS NOT NULL"):
        in_rows[norm(r["party_name"])].append(r)
    sales: Dict[str, List[sqlite3.Row]] = defaultdict(list)
    for r in ctx.rows(SALES_KINDS, "entry_number, posting_date, amount, employee_id, preparer_id, party_name,"
                                   " memo_kind", "AND party_name IS NOT NULL"):
        sales[norm(r["party_name"])].append(r)
    suppliers = {norm(r[0]) for r in ctx.con.execute("SELECT name FROM supplier") if r[0]}
    customers = {norm(r[0]) for r in ctx.con.execute("SELECT name FROM customer") if r[0]}
    leads: List[Lead] = []
    tol, window = CONFIG["round_trip_tolerance"], int(CONFIG["round_trip_days"])
    paired_names: Set[str] = set()
    for key in sorted(set(out_rows) & set(in_rows)):
        pairs: List[Tuple[sqlite3.Row, sqlite3.Row]] = []
        used: Set[str] = set()
        for o in out_rows[key]:
            for i in in_rows[key]:
                gap = _day(i["posting_date"]) - _day(o["posting_date"])
                if i["entry_number"] in used or not 0 <= gap <= window:
                    continue
                if abs(i["amount"] - o["amount"]) <= tol * max(i["amount"], o["amount"]):
                    pairs.append((o, i))
                    used.add(i["entry_number"])
                    break
        if not pairs:
            continue
        paired_names.add(key)
        outs = [o for o, _ in pairs]
        party = in_rows[key][0]["party_name"]
        target = ctx.target([(pairs[0][1]["entry_number"], party)])
        gkey = "free:round_trip"
        leads.append(_lead(name, placeholder(party), target, "round_trip_payment", gkey,
                           f"{len(pairs)} receipts from {party} each follow an outgoing payment of about the same amount "
                           f"to the same name within {window} days ({money(sum(o['amount'] for o in outs))} out, "
                           f"{money(sum(i['amount'] for _, i in pairs))} back)",
                           [e for o, i in pairs for e in (o["entry_number"], i["entry_number"])], len(pairs)))
        leads.extend(_who(ctx, outs, name, target, gkey, "outgoing leg of a round trip", None, "round_trip_payer"))
        reps = Counter(s["employee_id"] for s in sales.get(key, []) if s["employee_id"])
        if reps:
            rep, n = reps.most_common(1)[0]
            if n / sum(reps.values()) >= df.CONFIG["dominant_share"]:
                leads.append(_lead(name, rep, target, "round_trip_rep", f"{gkey}:rep",
                                   f"sales rep on {n} of {sum(reps.values())} sales to a customer whose receipts follow "
                                   f"the company's own payments to it",
                                   [s["entry_number"] for s in sales[key] if s["employee_id"] == rep], n))
    regular = 0
    for key in sorted((suppliers & customers) - paired_names):
        buy_months = {r["posting_date"][:7] for r in out_rows.get(key, [])}
        sell_months = {r["posting_date"][:7] for r in sales.get(key, [])} | {r["posting_date"][:7] for r in in_rows.get(key, [])}
        active = buy_months | sell_months
        if not sell_months or not buy_months:
            continue
        if len(buy_months & sell_months) / len(active) >= CONFIG["netting_month_share"]:
            regular += 1
            continue
        rows = sales.get(key, []) or in_rows.get(key, [])
        party = rows[0]["party_name"]
        leads.append(_lead(name, placeholder(party), ctx.target([(rows[0]["entry_number"], party)]),
                           "customer_is_supplier", "free:round_trip:both_lists",
                           f"{party} is in both the supplier and the customer list; it sells to us in "
                           f"{len(buy_months)} months and buys in {len(sell_months)}, both in only "
                           f"{len(buy_months & sell_months)} of {len(active)} active months",
                           [r["entry_number"] for r in rows] + [r["entry_number"] for r in out_rows.get(key, [])],
                           len(rows)))
    if regular:
        ctx.warn(name, f"{regular} counterparties in both lists trade both ways in most active months (netting shape): "
                       f"not written")
    return leads


# ------------------------------------------------------------------- (6) purchase cut-off
def _month_index(d: date) -> int:
    return d.year * 12 + d.month - 1


def detect_purchase_cutoff(ctx: Ctx) -> List[Lead]:
    """At each financial-year end inside the ledger: suppliers with a usual monthly rate whose invoices are
    unusually few in the year's last month and unusually many in the first month after it (Poisson, joint
    probability, Bonferroni over suppliers). The late invoices are the earliest ones of the next month, up to the
    excess. They are covered (the honest late invoice) when an accrual in the closing month names the supplier,
    or matches their amount within cutoff_accrual_tolerance on the same expense account."""
    name = "purchase_cutoff"
    if not ctx.have(name, INVOICE_KINDS, "supplier invoices"):
        return []
    led = _ledger(ctx)
    if led.fy_start is None:
        ctx.warn(name, "NOT EVALUATED: no opening-balances entry on the first of a month, so the financial year is unknown")
        return []
    rows = ctx.rows(INVOICE_KINDS, "entry_number, posting_date, amount, preparer_id, approver_id, party_name, memo_kind",
                    "AND party_name IS NOT NULL")
    if not rows:
        return []
    months = sorted({_month_index(date.fromisoformat(r["posting_date"])) for r in rows})
    first_m, last_m = months[0], months[-1]
    start_m = _month_index(led.fy_start)
    year_ends = [m for m in range(start_m + 11, last_m, 12) if m >= first_m]   # the last month of each year
    if not year_ends:
        ctx.warn(name, "NOT EVALUATED: no financial-year end with a month of data after it")
        return []
    accruals: Dict[int, List[Tuple[sqlite3.Row, List[str]]]] = defaultdict(list)
    for r in ctx.rows(ACCRUAL_KINDS, "entry_number, posting_date, amount, memo") if ACCRUAL_KINDS else []:
        accruals[_month_index(date.fromisoformat(r["posting_date"]))].append((r, led.debit_accounts(r["entry_number"])))
    by_party: Dict[str, List[sqlite3.Row]] = defaultdict(list)
    for r in rows:
        by_party[r["party_name"]].append(r)
    leads: List[Lead] = []
    covered = 0
    tol = CONFIG["cutoff_accrual_tolerance"]
    for ye in year_ends:
        span = [m for m in range(first_m, last_m + 1) if m not in (ye, ye + 1)]
        tested: List[Tuple[str, float, float, List[sqlite3.Row], int, float]] = []
        for party, prow in by_party.items():
            counts = Counter(_month_index(date.fromisoformat(r["posting_date"])) for r in prow)
            if sum(1 for m in span if counts[m]) < CONFIG["cutoff_min_months"]:
                continue
            totals = Counter()
            for r in prow:
                totals[_month_index(date.fromisoformat(r["posting_date"]))] += r["amount"]
            rate = sum(counts[m] for m in span) / len(span)
            c_end, c_next = counts[ye], counts[ye + 1]
            p = poisson_cdf(c_end, rate) * (1 - poisson_cdf(c_next - 1, rate))
            usual = [totals[m] for m in span]           # months with no invoice count as zero
            z = min(-robust_z(totals[ye], usual), robust_z(totals[ye + 1], usual))
            nxt = sorted((r for r in prow if _month_index(date.fromisoformat(r["posting_date"])) == ye + 1),
                         key=lambda r: (r["posting_date"], r["entry_number"]))
            excess_amount = totals[ye + 1] - statistics.median(usual)
            late: List[sqlite3.Row] = []
            for r in nxt:                                # earliest invoices of the next month, up to the excess
                if sum(x["amount"] for x in late) >= excess_amount and len(late) >= c_next - rate:
                    break
                late.append(r)
            tested.append((party, p, z, late, c_end, rate))
        for party, p, z, late, c_end, rate in sorted(tested, key=lambda t: (t[1], -t[2])):
            by_count = p * len(tested) <= CONFIG["alpha"]
            by_amount = z >= CONFIG["cutoff_z"]
            if not late or not (by_count or by_amount):
                continue
            total = sum(r["amount"] for r in late)
            accounts = {a for r in late for a in led.debit_accounts(r["entry_number"])}
            key_name = load.norm_name(party)
            cover = [a for a, accs in accruals.get(ye, []) if key_name and key_name in load.norm_name(a["memo"] or "")]
            if not cover:      # an accrual of the same amount on the same account (one invoice or all of them)
                cover = [a for a, accs in accruals.get(ye, []) if set(accs) & accounts
                         and any(abs(a["amount"] - v) <= tol * v for v in [total] + [r["amount"] for r in late])]
            if cover:
                covered += 1
                continue
            year_end = date.fromordinal(date(ye // 12, ye % 12 + 1, 1).toordinal()) + timedelta(days=31)
            year_end = year_end.replace(day=1) - timedelta(days=1)
            target = ctx.target([(late[0]["entry_number"], party)])
            gkey = f"free:purchase_cutoff:{year_end.isoformat()}"
            leads.append(_lead(name, placeholder(party), target, "purchase_cutoff", gkey,
                               f"{c_end} invoices in the last month of the year to {year_end.isoformat()} and the "
                               f"first {len(late)} of the next month taken as late (usual {rate:.1f} a month; count "
                               f"chance {p:.2g} for one of {len(tested)} suppliers; monthly total robust z {z:.1f} low "
                               f"then high); {money(total)} with no accrual naming the supplier or matching the amount",
                               [r["entry_number"] for r in late], max(z, len(late))))
            leads.extend(_who(ctx, late, name, target, gkey, "invoice posted after the year end", None, None))
    if covered:
        ctx.warn(name, f"{covered} year-end invoice shifts are covered by an accrual (honest late invoice): not written")
    return leads


# ----------------------------------------------------------- (7) reciprocal approvals (collusion)
def detect_reciprocal(ctx: Ctx) -> List[Lead]:
    """Two people who approve each other's entries far more than their approval spread explains.

    For A's approved entries of each memo kind, B's expected approvals are A's count times B's share of all
    approvals of that kind (approval routing by entry type is the null). p(A->B) is the Poisson chance of at
    least the observed count; a pair is a lead when p(A->B) x p(B->A) x pairs tested <= alpha. A two-person team
    whose cross-approval is the documented workflow approves many others' entries as well: the pair must also
    make up at least reciprocal_focus of each one's approvals (their approval spread), else it is only counted
    in a warning."""
    name = "reciprocal"
    rows = list(ctx.con.execute(
        "SELECT entry_number, posting_date, amount, preparer_id, approver_id, employee_id, party_name, memo_kind"
        " FROM entry WHERE approver_id IS NOT NULL"))
    if not rows:
        ctx.warn(name, "NOT EVALUATED: no entry has an approver")
        return []
    expense = set(df.EXPENSE_KINDS)

    def doer(r: sqlite3.Row) -> Optional[str]:
        return r["employee_id"] if (r["memo_kind"] or "") in expense and r["employee_id"] else r["preparer_id"]

    share: Dict[str, Counter] = defaultdict(Counter)       # memo kind -> approver -> approvals
    done: Dict[str, Counter] = defaultdict(Counter)        # doer -> memo kind -> entries approved by someone else
    pair: Dict[Tuple[str, str], List[sqlite3.Row]] = defaultdict(list)
    for r in rows:
        a, b, k = doer(r), r["approver_id"], r["memo_kind"] or ""
        share[k][b] += 1
        if a and a != b:
            done[a][k] += 1
            pair[(a, b)].append(r)
    totals = {k: sum(c.values()) for k, c in share.items()}

    def expected(a: str, b: str) -> float:
        return sum(n * share[k][b] / totals[k] for k, n in done[a].items() if totals.get(k))

    def chance(a: str, b: str) -> float:
        return 1.0 - poisson_cdf(len(pair[(a, b)]) - 1, expected(a, b))

    def focus(a: str, b: str) -> float:
        """Share of B's approvals of the entry types concerned that are A's entries: low for a team member who
        approves many people's entries of those types (approvals of other types, such as a manager's team
        expense claims, do not dilute it)."""
        mine = Counter(r["memo_kind"] or "" for r in pair[(a, b)])
        base = sum(share[k][b] for k in mine)
        return sum(mine.values()) / base if base else 0.0

    candidates = sorted({tuple(sorted(p)) for p in pair if (p[1], p[0]) in pair})
    if not candidates:
        ctx.warn(name, "no two people approve each other's entries")
        return []
    leads: List[Lead] = []
    team = 0
    for a, b in candidates:
        p_ab, p_ba = chance(a, b), chance(b, a)
        if p_ab * p_ba * len(candidates) > CONFIG["alpha"]:
            continue
        if min(focus(a, b), focus(b, a)) < CONFIG["reciprocal_focus"]:
            team += 1
            continue
        both = sorted(pair[(a, b)] + pair[(b, a)], key=lambda r: -r["amount"])
        target = ctx.target([(r["entry_number"], r["party_name"]) for r in both])
        for me, other in ((a, b), (b, a)):
            leads.append(_lead(name, me, target, "reciprocal_approval", f"free:reciprocal:{other}",
                               f"{other} approved {len(pair[(me, other)])} of this person's entries (expected "
                               f"{expected(me, other):.1f} from {other}'s share of approvals) and this person approved "
                               f"{len(pair[(other, me)])} of {other}'s (expected {expected(other, me):.1f}); chance "
                               f"{p_ab * p_ba:.2g} for one of {len(candidates)} pairs that approve each other; "
                               f"{focus(other, me):.0%} of this person's approvals are {other}'s entries",
                               [r["entry_number"] for r in both], len(both)))
    if team:
        ctx.warn(name, f"{team} pairs approve each other more than routing explains but also approve many others "
                       f"(team workflow shape): not written")
    return leads


# ----------------------------------------------------- (8) approval under a delegation out of scope
def _words(text: Optional[str]) -> Set[str]:
    return {w for w in re.split(r"[^a-z]+", (text or "").casefold()) if len(w) > 2}


def detect_delegation_scope(ctx: Ctx) -> List[Lead]:
    """Approvals above the approver's own limit whose only cover is a delegation in force that does not reach
    the entry's family. What a scope covers is learned from the data, not read into its wording: a family is in
    scope when the scope text shares a word with the family, memo kind or source, or when it makes up at least
    rare_flow_share of the over-limit approvals its delegates made inside its windows (a scope abused
    often enough would look normal: the rule sees only the odd use). Approvals within
    the approver's own limit never need a delegation and are not judged."""
    name = "delegation_scope"
    dels = list(ctx.con.execute("SELECT from_id, to_id, valid_from, valid_to, scope FROM delegation"))
    if not dels:
        ctx.warn(name, "NOT EVALUATED: the delegation table is empty")
        return []
    limits = {r[0]: r[1] for r in ctx.con.execute("SELECT role, approval_limit FROM role_limit")}
    if not limits:
        ctx.warn(name, "NOT EVALUATED: the role_limit table is empty")
        return []
    rows = list(ctx.con.execute(
        "SELECT entry_number, posting_date, amount, preparer_id, approver_id, party_name, memo_kind, source"
        " FROM entry WHERE approver_id IS NOT NULL ORDER BY posting_date, entry_number"))

    by_delegate: Dict[str, List[sqlite3.Row]] = defaultdict(list)
    for d in dels:
        by_delegate[d["to_id"]].append(d)

    def in_force(pid: str, day: str) -> List[sqlite3.Row]:
        return [d for d in by_delegate.get(pid, []) if (not d["valid_from"] or d["valid_from"] <= day)
                and (not d["valid_to"] or day <= d["valid_to"])]

    def family(r: sqlite3.Row) -> str:
        return acts.act_for_kind(r["memo_kind"], r["source"])

    def needs_cover(r: sqlite3.Row) -> bool:
        role = ctx.persons.get(r["approver_id"], (None, None, None))[2]
        return (role in limits and limits[role] is not None
                and r["amount"] > limits[role] + df.CONFIG["amount_tolerance"])

    # scope -> family -> approvals that needed a delegation, made by its delegates inside its windows
    learned: Dict[str, Counter] = defaultdict(Counter)
    for r in rows:
        if needs_cover(r):
            for d in in_force(r["approver_id"], r["posting_date"]):
                learned[d["scope"] or ""][family(r)] += 1

    def covers(scope: str, r: sqlite3.Row) -> bool:
        fam = family(r)
        if _words(scope) & (_words(fam) | _words(r["memo_kind"]) | _words(r["source"])):
            return True
        seen = learned[scope]
        return bool(seen) and seen[fam] / sum(seen.values()) >= CONFIG["rare_flow_share"]

    found: Dict[Tuple[str, str], List[Tuple[sqlite3.Row, str]]] = defaultdict(list)
    for r in rows:
        if not needs_cover(r):
            continue
        cover = in_force(r["approver_id"], r["posting_date"])
        if not cover:
            continue        # no delegation at all: detect_free's approval_over_limit writes it
        if any(covers(d["scope"] or "", r) for d in cover):
            continue
        found[(r["approver_id"], family(r))].append((r, ", ".join(sorted({d["scope"] or "?" for d in cover}))))
    leads: List[Lead] = []
    for (pid, fam), items in sorted(found.items()):
        items.sort(key=lambda x: -x[0]["amount"])
        rws = [r for r, _ in items]
        mk = Counter(r["memo_kind"] or "" for r in rws).most_common(1)[0][0]
        role_bound = ctx.approver_is_processor(mk, pid)
        scopes = sorted({s for _, s in items})
        leads.append(_lead(name, pid, ctx.target([(r["entry_number"], r["party_name"]) for r in rws]),
                           df.ROLE_BOUND_APPROVER if role_bound else "delegation_out_of_scope",
                           f"free:delegation_scope:{fam}",
                           f"approved {len(rws)} {fam} entries above their own limit (largest "
                           f"{money(rws[0]['amount'])}) while the only delegations in force were '{'; '.join(scopes)}', "
                           f"which neither names that family nor covers it in what its delegates approve"
                           f"{' (routine role)' if role_bound else ''}", [r["entry_number"] for r in rws], len(rws)))
    return leads


DETECTORS: List[Tuple[str, Callable[[Ctx], List[Lead]]]] = [
    ("splits", detect_splits),
    ("price_drift", detect_price_drift),
    ("costs_as_assets", detect_costs_as_assets),
    ("asset_relief", detect_asset_relief),
    ("round_trip", detect_round_trip),
    ("purchase_cutoff", detect_purchase_cutoff),
    ("reciprocal", detect_reciprocal),
    ("delegation_scope", detect_delegation_scope),
]


def main(argv: Optional[Sequence[str]] = None) -> int:
    """Dry run of these detectors on a database file: print the summary, write nothing."""
    parser = argparse.ArgumentParser(prog="python3 -m engine.detect_more", description=__doc__.split("\n")[0])
    parser.add_argument("--db", required=True, help="path to an engine.sqlite (opened read-only)")
    parser.add_argument("--only", action="append", metavar="NAME", help=", ".join(n for n, _ in DETECTORS))
    args = parser.parse_args(argv)
    con = sqlite3.connect(f"file:{args.db}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        ctx = Ctx(con)
        results: Dict[str, List[Lead]] = {}
        for name, fn in DETECTORS:
            if not args.only or name in args.only:
                results[name] = fn(ctx)
        led = getattr(ctx, "_more_ledger", None)
        if led:
            print("ledger: " + "; ".join(led.notes))
        print(df.format_summary(con, results, ctx.warnings))
        return 0
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
