"""Free-data lead detectors: patterns in the ledger and company records, at zero units.

Run from the repo root:  python3 -m engine.detect_free <dataset> [--dry-run] [--only NAME]

Reads only the free tables (entry, line, invoice_payment, person, supplier, customer,
role_limit, access_right, delegation, disclosure) and writes hypotheses and evidence through
engine.evidence. Every row is source='free', slot='none': free data ranks the queue, it never
fills a proof slot and never accuses anyone (docs/33_engine_confidence.md).

How a lead becomes rows
- One PATTERN is one evidence row. Its group_key names the pattern, its note holds the counts
  and, after ' | entries: ', up to CONFIG['max_examples'] entry numbers the planner can request.
- WHO: the lead's person is the one with discretion in the pattern (the claimant, the preparer
  who also approved, the sales rep, the paid employee). A person who merely processes a large
  share of all entries of that type (see processing share below) gets a role-bound kind from
  evidence.ROLE_BOUND_KINDS, so the +3 dB role-bound cap applies to them.
- Processing share is computed from the data, never from a list of roles: a person who prepared
  (or approved) more than CONFIG['processing_share'] of all person-prepared (or approved) entries
  of a memo_kind is role-bound for that memo_kind. When the work is spread over many people the bar
  drops to 1 / (2 x effective number of handlers), so the rule still holds in a larger company.
- Expense claims belong to the employee number in the memo, never to the clerk who keyed them.
- PLACEHOLDER PEOPLE: a pattern with a counterparty but no discretionary person (a supplier paid
  too fast, a payee handled by everyone) is stored on a hypothesis whose person_id is
  'party:<counterparty name>'. It is not a person: it only lets the planner request an entry of
  that counterparty. evidence.replay never marks a person_id that is not in the person table
  accusable, and the planner does not spend units on them.
- act and party of every hypothesis come from engine.acts.act_and_party on one of the pattern's
  entries; the party is kept only when the pattern's entries share one counterparty.

Rerunning is safe: evidence is append-only and unique on (hypothesis, kind, group_key), so a
second run adds nothing. Standard library only, no network.
"""
from __future__ import annotations

import argparse
import bisect
import calendar
import math
import sqlite3
import statistics
import sys
from collections import Counter, defaultdict
from datetime import date
from typing import Callable, Dict, FrozenSet, Iterable, List, NamedTuple, Optional, Sequence, Set, Tuple

from engine import acts, db, evidence

# =====================================================================================
# CONFIG: every tunable and every name that depends on the loader's vocabulary lives here.
# Nothing below this block names a company, a person, a supplier, an amount or an entry.
# A rule whose memo_kind is absent from the data prints "not evaluated" and returns no leads.
# =====================================================================================
WEAK, MEDIUM, STRONG = 3.0, 5.0, 7.0          # the only positive weights used (decibans)
EXCULPATING_WEAK = -3.0

# entry.memo_kind values (set by engine/load.py MEMO_PATTERNS) each rule reads.
INVOICE_KINDS = ["ap_invoice"]                 # supplier invoices
CANCEL_KINDS = ["ap_adjustment", "supplier_refund"]   # entries that void or refund an invoice
WIRE_KINDS = ["wire"]                          # payments made by journal instead of the payables run
EXPENSE_KINDS = ["expense_claim"]
PAYROLL_KINDS = ["payroll"]
SALES_KINDS = ["sales_invoice"]
CREDIT_NOTE_KINDS = ["sales_credit_note"]

# Payroll memo wording, lower case. FINAL marks a leaver's last pay; pay marked with an
# AFTER_FINAL_OK word (or again as final) after it is expected and is not "pay continuing".
PAYROLL_FINAL_MARKERS = ["final pay", "final"]
PAYROLL_AFTER_FINAL_OK_MARKERS = ["severance"]

# Evidence kinds written by this module and their weights. Role-bound kinds come from
# evidence.ROLE_BOUND_KINDS so the role-bound cap applies; the others are discretionary.
ROLE_BOUND_PREPARER = "preparer_on_entries"
ROLE_BOUND_APPROVER = "approver_on_entries"
ROLE_BOUND_DUPLICATE = "keyed_duplicate_invoice"
# The only row filters Ctx.rows() accepts (fixed SQL written here, never built from data).
ROW_FILTERS: Dict[str, str] = {
    "": "",
    "AND party_name IS NOT NULL": "AND party_name IS NOT NULL",
    "AND party_name IS NOT NULL AND amount > 0": "AND party_name IS NOT NULL AND amount > 0",
    "AND party_name IS NOT NULL AND ref IS NOT NULL": "AND party_name IS NOT NULL AND ref IS NOT NULL",
    "AND party_name IS NOT NULL AND party_id IS NULL": "AND party_name IS NOT NULL AND party_id IS NULL",
}

KIND_WEIGHTS: Dict[str, float] = {
    ROLE_BOUND_PREPARER: WEAK, ROLE_BOUND_APPROVER: WEAK, ROLE_BOUND_DUPLICATE: WEAK,
    "double_paid_invoice": MEDIUM,             # party: invoice entered twice, both copies paid
    "entered_altered_duplicate": MEDIUM,       # person (not a processor) keyed the altered copy
    "self_approved_non_supplier_wire": STRONG,  # prepared and approved repeated wires to an unlisted payee
    "self_approved_non_supplier_wire_single": MEDIUM,   # same, fewer than wire_min_repeats times
    "sole_preparer_unlisted_payee": MEDIUM,    # person (not a processor) alone prepares a payee's wires
    "unlisted_payee_wires": WEAK,              # party: repeated wires to a payee in no list
    "self_approval": MEDIUM,                   # prepared (or claimed) and approved the same entry
    "delegation_exists": EXCULPATING_WEAK,     # a delegation to the person was in force on the date
    "approval_over_limit": MEDIUM,             # approved above the role limit, no delegation covers it
    "expense_under_cliff": WEAK,               # claims pile up just under a population cliff
    "expense_under_cliff_extreme": MEDIUM,     # same, at twice the z threshold
    "payroll_peer_outlier": WEAK,              # typical pay far above the title peer group
    "payroll_resumes": MEDIUM,                 # pay continues after a gap or after a final / tiny pay
    "payroll_flat_late_start": WEAK,           # starts after the first period at one flat amount
    "payroll_flat_late_start_shared": MEDIUM,  # same, and others start the same period the same way
    "paid_faster_than_own_usual": WEAK,        # party: some invoices paid far faster than its usual
    "paid_faster_than_own_usual_repeated": MEDIUM,
    "paid_faster_than_peers": WEAK,            # party: always paid far faster than peer counterparties
    "manual_sales_invoice": WEAK,              # rep's sales keyed by a person, not the system
    "period_end_sales_reversed": MEDIUM,       # rep's period-end sales credited back next period
    "cross_detector": WEAK,                    # the person shows up in several detector types
}

CONFIG: Dict[str, float] = {
    "max_examples": 10,            # entry numbers kept per lead
    "processing_share": 0.20,      # above this share of a memo_kind a person is role-bound for it; with many
                                   # handlers the bar drops to 1 / (2 x effective number of handlers), so one of
                                   # twenty clerks who each key 5% is still role-bound in a large company
    "dominant_share": 0.80,        # a pattern "belongs" to one party / preparer above this share
    # (1) double-paid invoices
    "ref_max_extra": 4,            # longest prefix or suffix that may differ between two references
    "ref_min_core": 4,             # shortest shared reference that counts
    "ref_extra_needs_non_digit": 1,  # 1: the added part must hold a non-digit (blocks 1234 vs 12345)
    "amount_tolerance": 0.005,
    # (2) wires to unlisted payees
    "wire_min_repeats": 2,         # payees paid fewer times are only written when self-approved;
                                   # also the self-approved count that makes the strong kind
    "sole_preparer_min_wires": 5,  # a payee needs this many wires before "one person prepared all of them" counts
    "sole_preparer_listed_max": 0.05,  # ... and it is unusual only when at most this share of LISTED payees with
                                   # that many wires have a single preparer (measured on the free ledger each run).
                                   # Then a wire processor who alone pays an unlisted payee is not "routine".
    # (4) expenses
    "cliff_min_population": 100,   # fewer claims than this: no cliff search
    "cliff_window": 0.05,          # windows are [T*(1-w), T) below and [T, T*(1+w)) above
    "cliff_drop_ratio": 3.0,       # below / above count needed to call T a cliff
    "cliff_pile_ratio": 1.3,       # below / the window before it: a pile-up, not a plain decline
    "cliff_min_count": 20,         # claims needed in the below window (also 1% of the population)
    "cliff_max": 3,                # strongest cliffs kept
    "expense_min_hits": 5,         # a claimant needs this many claims in the pattern
    "expense_z": 4.0,              # and this many standard deviations above everyone else's rate
    # (5) payroll
    "peer_min_size": 5,            # other people with the title needed for a peer comparison
    "peer_ratio": 1.4,             # typical pay / peer median needed
    "peer_z": 4.0,                 # and robust z (MAD) needed
    "small_pay_ratio": 0.6,        # a payment under this share of the person's median is "much smaller"
    "normal_pay_ratio": 0.8,       # a later payment above this share is "pay continuing"
    "flat_min_payments": 3,
    "flat_max_population_share": 0.2,   # if more people than this have flat pay, flat is normal
    # (6) payment lag
    "lag_min_invoices": 5,         # paid invoices a counterparty needs
    "lag_fast_ratio": 0.5,         # fast = lag at most this share of the usual lag
    "lag_z": 4.0,                  # and this many robust deviations (MAD) below the counterparty's own usual
    "lag_min_fast": 3,             # fast invoices needed for a lead
    "lag_repeated": 5,             # this many makes it the 'repeated' kind
    "lag_peer_min_size": 5,        # counterparties needed in a category, else all are peers
    "lag_always_fast_max_share": 0.10,  # if more counterparties than this are always fast: normal terms
    # (7) sales
    "system_min_share": 0.5,       # sales must be mostly system-entered for 'manual' to mean anything
    "sales_min_hits": 3,
    "sales_z": 3.0,
    "period_end_days": 5,          # last N days of a calendar month
    "reversal_window_days": 45,
    "period_end_min_hits": 2,
    # (8) cross detector
    "cross_min_detectors": 2,
}
PLACEHOLDER_PREFIX = "party:"
# =====================================================================================
# END CONFIG
# =====================================================================================


class Lead(NamedTuple):
    """One pattern pointing at one hypothesis (person x act x party)."""
    detector: str
    person_id: str               # a person id, or 'party:<name>' when no person has discretion
    act: str
    party: str
    kind: str
    group_key: str
    weight: float
    note: str
    entries: Tuple[str, ...]     # example entry numbers, most telling first
    size: float = 0.0            # how big the pattern is (count or z), for ordering only
    covers: FrozenSet[str] = frozenset()   # every entry of the pattern (not stored; used by the cross detector)


class Ctx:
    """Shared read helpers for the detectors: one connection, cached lookups, loud warnings."""

    def __init__(self, con: sqlite3.Connection) -> None:
        self.con = con
        self.warnings: List[str] = []
        self._entry_cols: Optional[Set[str]] = None
        self.persons: Dict[str, Tuple[str, Optional[str], Optional[str]]] = {
            r[0]: (r[1], r[2], r[3]) for r in con.execute("SELECT person_id, name, title, role FROM person")}
        self._prep: Dict[str, Counter] = defaultdict(Counter)
        self._appr: Dict[str, Counter] = defaultdict(Counter)
        for kind, pid, n in con.execute("SELECT memo_kind, preparer_id, COUNT(*) FROM entry"
                                        " WHERE preparer_id IS NOT NULL GROUP BY 1, 2"):
            self._prep[kind or ""][pid] = n
        for kind, pid, n in con.execute("SELECT memo_kind, approver_id, COUNT(*) FROM entry"
                                        " WHERE approver_id IS NOT NULL GROUP BY 1, 2"):
            self._appr[kind or ""][pid] = n

    def warn(self, detector: str, text: str) -> None:
        """Record something a rule could not evaluate; printed with the detector's summary."""
        self.warnings.append(f"{detector}: {text}")

    def rows(self, kinds: Sequence[str], columns: str, where: str = "") -> List[sqlite3.Row]:
        """Entries of the given memo_kinds, ordered by date then entry number.

        Only values travel as parameters, so the SQL text is checked instead: every column must be a real column of
        the entry table and the filter must be one of ROW_FILTERS. Anything else raises, so no text from data or a
        caller can become SQL.
        """
        if self._entry_cols is None:
            self._entry_cols = {r[1] for r in self.con.execute("PRAGMA table_info(entry)")}
        cols = [c.strip() for c in columns.split(",")]
        unknown = [c for c in cols if c not in self._entry_cols]
        if unknown:
            raise ValueError(f"rows(): not columns of entry: {unknown}")
        if where not in ROW_FILTERS:
            raise ValueError(f"rows(): filter not in ROW_FILTERS: {where!r}")
        marks = ",".join("?" * len(kinds))
        return list(self.con.execute(
            f"SELECT {', '.join(cols)} FROM entry WHERE memo_kind IN ({marks}) {ROW_FILTERS[where]}"
            " ORDER BY posting_date, entry_number", list(kinds)))

    def have(self, detector: str, kinds: Sequence[str], what: str) -> bool:
        """True when any entry has one of the kinds; otherwise warn that the rule is skipped."""
        marks = ",".join("?" * len(kinds))
        n = self.con.execute(f"SELECT COUNT(*) FROM entry WHERE memo_kind IN ({marks})", list(kinds)).fetchone()[0]
        if not n:
            self.warn(detector, f"NOT EVALUATED: no entries with memo_kind in {list(kinds)} ({what})")
        return bool(n)

    def preparer_share(self, memo_kind: str, person_id: Optional[str]) -> float:
        """Share of all person-prepared entries of a memo_kind that this person prepared."""
        total = sum(self._prep[memo_kind].values())
        return self._prep[memo_kind][person_id] / total if total and person_id else 0.0

    def approver_share(self, memo_kind: str, person_id: Optional[str]) -> float:
        """Share of all approved entries of a memo_kind that this person approved."""
        total = sum(self._appr[memo_kind].values())
        return self._appr[memo_kind][person_id] / total if total and person_id else 0.0

    @staticmethod
    def processing_bar(counts: Counter) -> float:
        """Share above which a handler of an entry type is role-bound: the configured share, or lower when the
        work is spread over many people (1 / (2 x n_eff), n_eff = 1 / sum of squared shares)."""
        total = sum(counts.values())
        if not total:
            return float(CONFIG["processing_share"])
        n_eff = 1.0 / sum((c / total) ** 2 for c in counts.values())
        return min(float(CONFIG["processing_share"]), 1.0 / (2.0 * n_eff))

    def preparer_is_processor(self, memo_kind: str, person_id: Optional[str]) -> bool:
        return self.preparer_share(memo_kind, person_id) > self.processing_bar(self._prep[memo_kind])

    def approver_is_processor(self, memo_kind: str, person_id: Optional[str]) -> bool:
        return self.approver_share(memo_kind, person_id) > self.processing_bar(self._appr[memo_kind])

    def target(self, entries: Sequence[Tuple[str, Optional[str]]]) -> Tuple[str, str]:
        """(act, party) for a pattern given its (entry_number, party_name) pairs.

        act always comes from acts.act_and_party. The party is kept only when one counterparty
        holds at least the dominant share of the pattern's entries; a mixed pattern has party ''.
        """
        if not entries:
            return "other", ""
        names = Counter(p or "" for _, p in entries)
        top, n = names.most_common(1)[0]
        if top and n / len(entries) >= CONFIG["dominant_share"]:
            first = next(e for e, p in entries if (p or "") == top)
            return acts.act_and_party(self.con, first)
        return acts.act_and_party(self.con, entries[0][0])[0], ""

    def name(self, person_id: str) -> str:
        """Display name for a person id or placeholder."""
        if person_id.startswith(PLACEHOLDER_PREFIX):
            return "(no person: counterparty lead)"
        return self.persons.get(person_id, ("?",))[0]


# ----------------------------------------------------------------------------- helpers
def placeholder(party: str) -> str:
    """person_id used for a counterparty lead with no discretionary person."""
    return PLACEHOLDER_PREFIX + party


def record_placeholder(person_id: str) -> str:
    """person_id for a lead about an employee record (pay far above peers, flat pay from a late start, pay after
    a final pay). The employee may be fake (a ghost) or only the payee: whoever created or changed the record is
    found from its documents, so the lead is planned like a counterparty lead and is never accusable itself."""
    return PLACEHOLDER_PREFIX + "employee record " + person_id


def examples(entries: Iterable[str]) -> Tuple[str, ...]:
    """First max_examples distinct entry numbers, order kept."""
    out: List[str] = []
    for e in entries:
        if e not in out:
            out.append(e)
        if len(out) >= int(CONFIG["max_examples"]):
            break
    return tuple(out)


def money(value: float) -> str:
    return f"{value:,.2f}"


def excess_z(k: int, n: int, total_k: int, total_n: int) -> float:
    """Standard deviations by which k of n exceeds the rate of everyone else (binomial)."""
    rest = total_n - n
    if n <= 0 or rest <= 0:
        return 0.0
    p0 = max((total_k - k) / rest, 0.5 / rest)   # floor: an unseen event is rare, not impossible
    if p0 >= 1.0:
        return 0.0
    return (k - n * p0) / math.sqrt(n * p0 * (1.0 - p0))


def ref_variant(a: Optional[str], b: Optional[str]) -> bool:
    """True when one reference equals the other plus a short prefix or suffix (or they are equal)."""
    a, b = (a or "").strip().casefold(), (b or "").strip().casefold()
    short, long_ = sorted((a, b), key=len)
    if len(short) < CONFIG["ref_min_core"]:
        return False
    extra_len = len(long_) - len(short)
    if extra_len == 0:
        return a == b
    if extra_len > CONFIG["ref_max_extra"]:
        return False
    if long_.endswith(short):
        extra = long_[:extra_len]
    elif long_.startswith(short):
        extra = long_[len(short):]
    else:
        return False
    return not (CONFIG["ref_extra_needs_non_digit"] and extra.isdigit())


def find_cliffs(amounts: Sequence[float]) -> List[Tuple[float, int, int]]:
    """Amounts T where the population piles up just below T and drops just above it.

    Returns (T, count_below, count_above), strongest first. T is searched on a grid of
    1/20 of the median's power of ten (median 230 -> steps of 5), so no limit is assumed.
    """
    xs = sorted(a for a in amounts if a and a > 0)
    if len(xs) < CONFIG["cliff_min_population"]:
        return []
    step = 10 ** math.floor(math.log10(statistics.median(xs))) / 20.0
    w = CONFIG["cliff_window"]
    need = max(CONFIG["cliff_min_count"], 0.01 * len(xs))

    def count(lo: float, hi: float) -> int:
        return bisect.bisect_left(xs, hi) - bisect.bisect_left(xs, lo)

    found: List[Tuple[float, float, int, int]] = []
    k = max(1, int(xs[0] / step))
    while k * step <= xs[-1]:
        t = round(k * step, 6)
        k += 1
        below = count(t * (1 - w), t)
        if below < need:
            continue
        above, before = count(t, t * (1 + w)), count(t * (1 - 2 * w), t * (1 - w))
        ratio = (below + 1) / (above + 1)
        if ratio >= CONFIG["cliff_drop_ratio"] and below >= CONFIG["cliff_pile_ratio"] * before:
            found.append((ratio, t, below, above))
    found.sort(key=lambda f: (-f[0], f[1]))
    kept: List[Tuple[float, int, int]] = []
    for _, t, below, above in found:
        if all(abs(t - other) > 2 * w * other for other, _, _ in kept):
            kept.append((t, below, above))
        if len(kept) >= CONFIG["cliff_max"]:
            break
    return kept


def _lead(detector: str, person_id: str, target: Tuple[str, str], kind: str, key: str, note: str,
          entries: Iterable[str], size: float = 0.0) -> Lead:
    """Build a lead with the configured weight of its kind."""
    entries = list(entries)
    return Lead(detector, person_id, target[0], target[1], kind, key, KIND_WEIGHTS[kind], note,
                examples(entries), float(size), frozenset(entries))


# ------------------------------------------------------------------ (1) double-paid invoices
def detect_double_paid(ctx: Ctx) -> List[Lead]:
    """Same counterparty and amount, references equal after stripping a short prefix or suffix,
    both copies paid, neither voided nor refunded."""
    name = "double_paid"
    if not ctx.have(name, INVOICE_KINDS, "invoices"):
        return []
    paid = {r[0] for r in ctx.con.execute("SELECT invoice_entry FROM invoice_payment")}
    if not paid:
        ctx.warn(name, "NOT EVALUATED: invoice_payment is empty, so 'both paid' cannot be checked")
        return []
    tol = CONFIG["amount_tolerance"]
    cancels: Dict[Tuple[str, str], List[float]] = defaultdict(list)
    for r in ctx.rows(CANCEL_KINDS, "party_name, ref, amount") if CANCEL_KINDS else []:
        cancels[(r[0] or "", (r[1] or "").casefold())].append(r[2])
    if not cancels:
        ctx.warn(name, f"no entries with memo_kind in {CANCEL_KINDS}: no duplicate can be seen as reversed")
    groups: Dict[Tuple[str, int], List[sqlite3.Row]] = defaultdict(list)
    for r in ctx.rows(INVOICE_KINDS, "entry_number, party_name, ref, amount, preparer_id, approver_id, memo_kind",
                      "AND party_name IS NOT NULL AND ref IS NOT NULL"):
        groups[(r["party_name"], round(r["amount"] * 100))].append(r)

    def cancelled(r: sqlite3.Row) -> bool:
        return any(abs(a - r["amount"]) <= tol for a in cancels.get((r["party_name"], r["ref"].casefold()), []))

    pairs: Dict[str, List[Tuple[sqlite3.Row, sqlite3.Row]]] = defaultdict(list)   # party -> (original, copy)
    skipped = Counter()
    for (party, _), rows in groups.items():
        for i, a in enumerate(rows):
            for b in rows[i + 1:]:
                if not ref_variant(a["ref"], b["ref"]):
                    continue
                original, copy = (a, b) if len(a["ref"]) <= len(b["ref"]) else (b, a)
                if cancelled(a) or cancelled(b):
                    skipped["reversed by an adjustment or refund"] += 1
                elif a["entry_number"] not in paid or b["entry_number"] not in paid:
                    skipped["one copy not paid"] += 1
                else:
                    pairs[party].append((original, copy))
    for why, n in sorted(skipped.items()):
        ctx.warn(name, f"{n} look-alike pairs not written: {why}")
    leads: List[Lead] = []
    for party, found in sorted(pairs.items()):
        found.sort(key=lambda p: -p[1]["amount"])
        total = sum(c["amount"] for _, c in found)
        copies = [c["entry_number"] for _, c in found]
        both = [e for o, c in found for e in (c["entry_number"], o["entry_number"])]
        target = ctx.target([(copies[0], party)])
        shown = ", ".join(f"{o['ref']} / {c['ref']}" for o, c in found[:3])
        leads.append(_lead(name, placeholder(party), target, "double_paid_invoice", "free:double_paid",
                           f"{len(found)} invoices entered twice with an altered reference, both copies paid and "
                           f"not reversed, {money(total)} paid twice (e.g. {shown})", both, len(found)))
        by_preparer: Dict[str, List[sqlite3.Row]] = defaultdict(list)
        for _, c in found:
            if c["preparer_id"]:
                by_preparer[c["preparer_id"]].append(c)
        for pid, rows in sorted(by_preparer.items()):
            share = ctx.preparer_share(rows[0]["memo_kind"], pid)
            role_bound = ctx.preparer_is_processor(rows[0]["memo_kind"], pid)
            kind = ROLE_BOUND_DUPLICATE if role_bound else "entered_altered_duplicate"
            approvers = sorted({r["approver_id"] for r in rows if r["approver_id"]})
            leads.append(_lead(name, pid, target, kind, "free:double_paid:keyed",
                               f"keyed {len(rows)} of the {len(found)} altered copies that were paid twice "
                               f"({money(sum(r['amount'] for r in rows))}); prepares {share:.0%} of all such "
                               f"entries{' (routine role)' if role_bound else ''}; copies approved by "
                               f"{', '.join(approvers) or 'nobody'}", [r["entry_number"] for r in rows], len(rows)))
    return leads


# ---------------------------------------------------------------- (2) wires to unlisted payees
def detect_unlisted_wires(ctx: Ctx) -> List[Lead]:
    """Journal wires to payees in no supplier or customer list, grouped by payee."""
    name = "unlisted_wires"
    if not ctx.have(name, WIRE_KINDS, "journal wires"):
        return []
    listed = {r[0].strip().casefold() for t in ("supplier", "customer")
              for r in ctx.con.execute(f"SELECT name FROM {t}") if r[0]}
    if not listed:
        ctx.warn(name, "NOT EVALUATED: supplier and customer lists are empty, every payee would look unlisted")
        return []
    by_payee: Dict[str, List[sqlite3.Row]] = defaultdict(list)
    for r in ctx.rows(WIRE_KINDS, "entry_number, amount, preparer_id, approver_id, party_name, memo_kind",
                      "AND party_name IS NOT NULL AND party_id IS NULL"):
        if r["party_name"].strip().casefold() not in listed:
            by_payee[r["party_name"]].append(r)
    all_preparers = {p for k in WIRE_KINDS for p in ctx._prep[k]}
    # Baseline from the free ledger: how often does one person prepare EVERY wire to a listed (real) payee?
    min_sole = int(CONFIG["sole_preparer_min_wires"])
    listed_preps: Dict[str, Counter] = defaultdict(Counter)
    for r in ctx.rows(WIRE_KINDS, "party_name, preparer_id", "AND party_name IS NOT NULL"):
        if r["party_name"].strip().casefold() in listed and r["preparer_id"]:
            listed_preps[r["party_name"]][r["preparer_id"]] += 1
    judged = [c for c in listed_preps.values() if sum(c.values()) >= min_sole]
    sole_rate = (sum(1 for c in judged if len(c) == 1) / len(judged)) if len(judged) >= 10 else None
    sole_is_unusual = sole_rate is not None and sole_rate <= CONFIG["sole_preparer_listed_max"]
    leads: List[Lead] = []
    one_off = 0
    for payee, rows in sorted(by_payee.items()):
        rows.sort(key=lambda r: -r["amount"])
        n, total = len(rows), sum(r["amount"] for r in rows)
        target = ctx.target([(rows[0]["entry_number"], payee)])
        preparers = Counter(r["preparer_id"] for r in rows if r["preparer_id"])
        approvers = Counter(r["approver_id"] for r in rows if r["approver_id"])
        who = (f"prepared by {', '.join(f'{p} x{c}' for p, c in preparers.most_common())}; "
               f"approved by {', '.join(f'{p} x{c}' for p, c in approvers.most_common())}")
        selfs: Dict[str, List[sqlite3.Row]] = defaultdict(list)
        for r in rows:
            if r["preparer_id"] and r["preparer_id"] == r["approver_id"]:
                selfs[r["preparer_id"]].append(r)
        for pid, mine in sorted(selfs.items()):
            kind = ("self_approved_non_supplier_wire" if len(mine) >= CONFIG["wire_min_repeats"]
                    else "self_approved_non_supplier_wire_single")
            leads.append(_lead(name, pid, target, kind, "free:unlisted_payee:self_approved",
                               f"prepared AND approved {len(mine)} of {n} wires ({money(sum(r['amount'] for r in mine))}"
                               f" of {money(total)}) to a payee in no supplier or customer list; {who}",
                               [r["entry_number"] for r in mine], len(mine)))
        if selfs:
            continue
        if n < CONFIG["wire_min_repeats"]:
            one_off += 1
            continue
        top, top_n = preparers.most_common(1)[0] if preparers else (None, 0)
        if top and top_n / n >= CONFIG["dominant_share"] and len(all_preparers) > 1:
            share = max(ctx.preparer_share(k, top) for k in WIRE_KINDS)
            role_bound = any(ctx.preparer_is_processor(k, top) for k in WIRE_KINDS)
            sole = top_n == n and n >= min_sole and sole_is_unusual
            if sole:
                role_bound = False   # processors share real payees' wires; nobody owns a listed payee alone
            kind = ROLE_BOUND_PREPARER if role_bound else "sole_preparer_unlisted_payee"
            baseline = (f"; only {sole_rate:.0%} of {len(judged)} listed payees with {min_sole}+ wires have a single"
                        f" preparer" if sole and sole_rate is not None else "")
            leads.append(_lead(name, top, target, kind, "free:unlisted_payee:sole_preparer",
                               f"alone prepared {top_n} of {n} wires ({money(total)}) to a payee in no supplier or "
                               f"customer list; prepares {share:.0%} of all wires"
                               f"{' (routine role)' if role_bound else ''}{baseline}; {who}",
                               [r["entry_number"] for r in rows if r["preparer_id"] == top], n))
        else:
            leads.append(_lead(name, placeholder(payee), target, "unlisted_payee_wires", "free:unlisted_payee",
                               f"{n} wires ({money(total)}) to a payee in no supplier or customer list, no single "
                               f"person behind them; {who}", [r["entry_number"] for r in rows], n))
    if one_off:
        ctx.warn(name, f"{one_off} unlisted payees paid fewer than {int(CONFIG['wire_min_repeats'])} times and "
                       f"not self-approved: not written")
    return leads


# ----------------------------------------------------- (3) self-approval and approval over limit
def _covering_delegation(delegations: Sequence[sqlite3.Row], person_id: str, day: str) -> List[sqlite3.Row]:
    """Delegations to the person in force on the day (open-ended bounds allowed)."""
    return [d for d in delegations if d["to_id"] == person_id
            and (not d["valid_from"] or d["valid_from"] <= day) and (not d["valid_to"] or day <= d["valid_to"])]


def detect_approvals(ctx: Ctx) -> List[Lead]:
    """Entries approved by their own preparer or claimant, and approvals above the approver's role
    limit that no delegation in force on that date covers."""
    name = "approvals"
    rows = list(ctx.con.execute(
        "SELECT entry_number, posting_date, amount, preparer_id, approver_id, employee_id, party_name, memo_kind"
        " FROM entry WHERE approver_id IS NOT NULL ORDER BY posting_date, entry_number"))
    if not rows:
        ctx.warn(name, "NOT EVALUATED: no entry has an approver")
        return []
    delegations = list(ctx.con.execute("SELECT from_id, to_id, valid_from, valid_to, scope FROM delegation"))
    if not delegations:
        ctx.warn(name, "delegation table is empty: no approval can be seen as covered")
    leads: List[Lead] = []

    # --- self-approval, one pattern per (person, act); the party is kept only when one dominates
    act_of: Dict[Tuple[Optional[str], Optional[str]], str] = {}
    groups: Dict[Tuple[str, str], List[sqlite3.Row]] = defaultdict(list)
    for r in rows:
        if r["approver_id"] in (r["preparer_id"], r["employee_id"]):
            key = (r["memo_kind"], r["party_name"])
            if key not in act_of:
                act_of[key] = acts.act_and_party(ctx.con, r["entry_number"])[0]
            groups[(r["approver_id"], act_of[key])].append(r)
    for (pid, _), mine in sorted(groups.items()):
        mine.sort(key=lambda r: -r["amount"])
        target = ctx.target([(r["entry_number"], r["party_name"]) for r in mine])
        covered = [r for r in mine if _covering_delegation(delegations, pid, r["posting_date"])]
        leads.append(_lead(name, pid, target, "self_approval", "free:self_approval",
                           f"approved {len(mine)} of their own {target[0]} entries "
                           f"({money(sum(r['amount'] for r in mine))}, largest {money(mine[0]['amount'])})",
                           [r["entry_number"] for r in mine], len(mine)))
        if covered:
            leads.append(_lead(name, pid, target, "delegation_exists", "free:self_approval:delegation",
                               f"a delegation to this person was in force on the date of {len(covered)} of the "
                               f"{len(mine)} self-approved entries (a delegation does not cover approving your own "
                               f"entry, so this lowers the priority and is not a veto)",
                               [r["entry_number"] for r in covered], len(covered)))

    # --- approval above the role limit
    limits: Dict[str, Optional[float]] = {r[0]: r[1] for r in ctx.con.execute("SELECT role, approval_limit FROM role_limit")}
    if not limits:
        ctx.warn(name, "NOT EVALUATED (limits): role_limit table is empty")
        return leads
    unknown, covered_n, unverifiable = set(), 0, 0
    over: Dict[Tuple[str, str], List[sqlite3.Row]] = defaultdict(list)

    def limit_of(person_id: str) -> Tuple[bool, Optional[float]]:
        """(known, limit); limit None means unlimited."""
        role = ctx.persons.get(person_id, (None, None, None))[2]
        return (role in limits), limits.get(role or "")

    for r in rows:
        known, limit = limit_of(r["approver_id"])
        if not known:
            unknown.add(r["approver_id"])
            continue
        if limit is None or r["amount"] <= limit + CONFIG["amount_tolerance"]:
            continue
        cover = _covering_delegation(delegations, r["approver_id"], r["posting_date"])
        ok = False
        for d in cover:
            d_known, d_limit = limit_of(d["from_id"] or "")
            if not d_known:
                unverifiable += 1
                ok = True
            elif d_limit is None or r["amount"] <= d_limit + CONFIG["amount_tolerance"]:
                ok = True
        if ok:
            covered_n += 1
        else:
            over[(r["approver_id"], r["memo_kind"])].append(r)
    if unknown:
        n = sum(1 for r in rows if r["approver_id"] in unknown)
        ctx.warn(name, f"{len(unknown)} approvers ({n} approvals) have no role limit: not evaluated")
    if covered_n:
        ctx.warn(name, f"{covered_n} approvals above the approver's limit are covered by a delegation: not written"
                       + (f" ({unverifiable} delegations come from a person with no known limit)" if unverifiable else ""))
    for (pid, memo_kind), mine in sorted(over.items(), key=lambda kv: (kv[0][0], kv[0][1] or "")):
        mine.sort(key=lambda r: -r["amount"])
        share = ctx.approver_share(memo_kind, pid)
        role_bound = ctx.approver_is_processor(memo_kind, pid)
        _, limit = limit_of(pid)
        target = ctx.target([(r["entry_number"], r["party_name"]) for r in mine])
        leads.append(_lead(name, pid, target, ROLE_BOUND_APPROVER if role_bound else "approval_over_limit",
                           f"free:over_limit:{memo_kind}",
                           f"approved {len(mine)} {memo_kind} entries above their role limit of {money(limit or 0)} "
                           f"(largest {money(mine[0]['amount'])}) with no covering delegation on the date; approves "
                           f"{share:.0%} of all such entries{' (routine role)' if role_bound else ''}",
                           [r["entry_number"] for r in mine], len(mine)))
    return leads


# ----------------------------------------------------------------------- (4) expense claims
def detect_expenses(ctx: Ctx) -> List[Lead]:
    """Claimants whose odd-amount claims cluster just under a cliff found in the population's own
    distribution. Whole amounts are left out: fixed allowances (per diem, mileage bands) are whole
    numbers and sit under limits by design, so they point at honest claimants; structuring shows as
    odd amounts placed just below the limit."""
    name = "expenses"
    if not ctx.have(name, EXPENSE_KINDS, "expense claims"):
        return []
    by_person: Dict[str, List[sqlite3.Row]] = defaultdict(list)
    no_person = 0
    for r in ctx.rows(EXPENSE_KINDS, "entry_number, amount, employee_id, preparer_id"):
        claimant = r["employee_id"]     # never the preparer: that would pin claims on the clerk who keyed them
        if claimant:
            by_person[claimant].append(r)
        else:
            no_person += 1
    if no_person:
        ctx.warn(name, f"{no_person} claims name no claimant (no employee number in the memo): not evaluated")
    everyone = [r for rows in by_person.values() for r in rows]
    if not everyone:
        return []
    target = ctx.target([(everyone[0]["entry_number"], None)])
    leads: List[Lead] = []

    def whole(r: sqlite3.Row) -> bool:
        return abs(r["amount"] - round(r["amount"])) < CONFIG["amount_tolerance"]

    cliffs = find_cliffs([r["amount"] for r in everyone])
    if not cliffs:
        ctx.warn(name, f"no cliff found in the distribution of {len(everyone)} claim amounts: clustering not evaluated")
    w = CONFIG["cliff_window"]
    for t, below, above in cliffs:
        lo = t * (1 - w)
        below_odd = sum(1 for r in everyone if lo <= r["amount"] < t and not whole(r))
        for pid, rows in sorted(by_person.items()):
            hits = [r for r in rows if lo <= r["amount"] < t and not whole(r)]
            z = excess_z(len(hits), len(rows), below_odd, len(everyone))
            if len(hits) < CONFIG["expense_min_hits"] or z < CONFIG["expense_z"]:
                continue
            hits.sort(key=lambda r: -r["amount"])
            kind = "expense_under_cliff_extreme" if z >= 2 * CONFIG["expense_z"] else "expense_under_cliff"
            leads.append(_lead(name, pid, target, kind, f"free:expense_cliff:{t:g}",
                               f"{len(hits)} of {len(rows)} claims are odd amounts between {money(lo)} and {money(t)},"
                               f" just under a cliff in everyone's claims at {t:g} ({below} claims just below, {above}"
                               f" just above); everyone else's rate is "
                               f"{(below_odd - len(hits)) / max(1, len(everyone) - len(rows)):.1%}"
                               f" (z = {z:.1f})", [r["entry_number"] for r in hits], z))

    return leads


# ------------------------------------------------------------------------------ (5) payroll
def _has(memo: Optional[str], markers: Sequence[str]) -> bool:
    text = (memo or "").casefold()
    return any(m in text for m in markers)


def detect_payroll(ctx: Ctx) -> List[Lead]:
    """Pay far above the title peer group; pay continuing after a gap, a final pay or a much
    smaller payment; people who start after the first period at one flat amount."""
    name = "payroll"
    if not ctx.have(name, PAYROLL_KINDS, "payroll"):
        return []
    rows = ctx.rows(PAYROLL_KINDS, "entry_number, posting_date, ref, amount, employee_id, memo")
    first_seen: Dict[str, str] = {}
    for r in rows:
        period = r["ref"] or r["posting_date"][:7]
        first_seen.setdefault(period, r["posting_date"])
    order = {p: i for i, p in enumerate(sorted(first_seen, key=lambda p: (first_seen[p], p)))}
    by_person: Dict[str, List[Tuple[int, sqlite3.Row]]] = defaultdict(list)
    no_person = 0
    for r in rows:
        if r["employee_id"]:
            by_person[r["employee_id"]].append((order[r["ref"] or r["posting_date"][:7]], r))
        else:
            no_person += 1
    if no_person:
        ctx.warn(name, f"{no_person} payroll entries name no employee: not evaluated")
    if len(order) < 3:
        ctx.warn(name, f"only {len(order)} pay periods: gaps and late starts not evaluated")
    markers_seen = any(_has(r["memo"], PAYROLL_FINAL_MARKERS) for r in rows)
    if not markers_seen:
        ctx.warn(name, f"no payroll memo contains {PAYROLL_FINAL_MARKERS}: 'pay after final pay' judged from "
                       f"amounts and gaps only")
    target = ctx.target([(rows[0]["entry_number"], None)])
    leads: List[Lead] = []

    def special(r: sqlite3.Row) -> bool:
        return _has(r["memo"], PAYROLL_FINAL_MARKERS) or _has(r["memo"], PAYROLL_AFTER_FINAL_OK_MARKERS)

    typical: Dict[str, float] = {}
    for pid, series in by_person.items():
        normal = [r["amount"] for _, r in series if not special(r)] or [r["amount"] for _, r in series]
        typical[pid] = statistics.median(normal)

    # --- far above the title peer group
    by_title: Dict[str, List[str]] = defaultdict(list)
    for pid in by_person:
        title = ctx.persons.get(pid, (None, None, None))[1]
        if title:
            by_title[title].append(pid)
    no_peers = sum(len(v) for v in by_title.values() if len(v) <= CONFIG["peer_min_size"])
    no_peers += sum(1 for pid in by_person if not ctx.persons.get(pid, (None, None, None))[1])
    if no_peers:
        ctx.warn(name, f"{no_peers} paid people have no title peer group of more than "
                       f"{int(CONFIG['peer_min_size'])}: peer comparison not evaluated for them")
    for _title, members in sorted(by_title.items()):
        if len(members) <= CONFIG["peer_min_size"]:
            continue
        for pid in sorted(members):
            peers = [typical[m] for m in members if m != pid]
            med = statistics.median(peers)
            mad = statistics.median(abs(x - med) for x in peers)
            spread = max(1.4826 * mad, 0.05 * med, 1e-9)
            z = (typical[pid] - med) / spread
            if med > 0 and typical[pid] >= CONFIG["peer_ratio"] * med and z >= CONFIG["peer_z"]:
                leads.append(_lead(name, record_placeholder(pid), target, "payroll_peer_outlier", "free:payroll_peer",
                                   f"typical pay {money(typical[pid])} is {typical[pid] / med:.1f}x the median "
                                   f"{money(med)} of the {len(peers)} other people with the same title (robust z = {z:.1f})",
                                   [r["entry_number"] for _, r in sorted(by_person[pid], key=lambda s: -s[1]["amount"])], z))

    # --- pay continuing after a gap, a final pay, or a much smaller payment
    for pid, series in sorted(by_person.items()):
        series.sort(key=lambda s: (s[0], s[1]["entry_number"]))
        reasons: List[str] = []
        cited: List[str] = []
        periods = sorted({i for i, _ in series})
        if len(order) >= 3:
            for a, b in zip(periods, periods[1:]):
                if b - a > 1:
                    reasons.append(f"no pay for {b - a - 1} period(s), then pay resumes")
                    cited += [r["entry_number"] for i, r in series if i == b]
        for pos, (i, r) in enumerate(series):
            later = [x for j, x in series[pos + 1:] if j > i and not special(x)]
            normal_later = [x for x in later if x["amount"] >= CONFIG["normal_pay_ratio"] * typical[pid]]
            if _has(r["memo"], PAYROLL_FINAL_MARKERS) and later:
                reasons.append(f"{len(later)} ordinary payments after an entry marked final pay")
                cited += [x["entry_number"] for x in later] + [r["entry_number"]]
                break
            if pos > 0 and not special(r) and r["amount"] < CONFIG["small_pay_ratio"] * typical[pid] and normal_later:
                reasons.append(f"a payment of {money(r['amount'])} (typical {money(typical[pid])}) followed by "
                               f"{len(normal_later)} normal payments")
                cited += [x["entry_number"] for x in normal_later] + [r["entry_number"]]
                break
        if reasons:
            leads.append(_lead(name, record_placeholder(pid), target, "payroll_resumes", "free:payroll_resumes",
                               "; ".join(dict.fromkeys(reasons)), cited, len(cited)))

    # --- starts after the first period at one flat amount
    enough = {pid: s for pid, s in by_person.items() if len(s) >= CONFIG["flat_min_payments"]}
    flat = {pid for pid, s in enough.items() if len({round(r["amount"] * 100) for _, r in s}) == 1}
    if enough and len(flat) / len(enough) > CONFIG["flat_max_population_share"]:
        ctx.warn(name, f"{len(flat) / len(enough):.0%} of paid people have flat pay: normal here, late flat starts "
                       f"not evaluated")
    elif len(order) >= 3:
        late = {pid: min(i for i, _ in by_person[pid]) for pid in flat}
        late = {pid: i for pid, i in late.items() if i > 0}
        starts = Counter(late.values())
        period_name = {i: p for p, i in order.items()}
        for pid, start in sorted(late.items()):
            shared = starts[start] - 1
            kind = "payroll_flat_late_start_shared" if shared else "payroll_flat_late_start"
            series = by_person[pid]
            leads.append(_lead(name, record_placeholder(pid), target, kind, "free:payroll_flat_start",
                               f"pay starts in period {period_name[start]} (not the first period) and is the same "
                               f"amount {money(series[0][1]['amount'])} in all {len(series)} payments; {shared} other "
                               f"people start that period the same way; only {len(flat)} of {len(enough)} paid people "
                               f"have flat pay", [r["entry_number"] for _, r in series], len(series)))
    return leads


# --------------------------------------------------------------------------- (6) payment lag
def detect_fast_payment(ctx: Ctx) -> List[Lead]:
    """Counterparties with invoices paid far faster than their own usual lag and than peers, and
    counterparties always paid far faster than their peers."""
    name = "fast_payment"
    rows = list(ctx.con.execute(
        "SELECT ip.invoice_entry, ip.lag_days, e.party_name, e.amount, s.category FROM invoice_payment ip"
        " JOIN entry e ON e.entry_number = ip.invoice_entry LEFT JOIN supplier s ON s.supplier_id = e.party_id"
        " ORDER BY e.posting_date, ip.invoice_entry"))
    if not rows:
        ctx.warn(name, "NOT EVALUATED: invoice_payment is empty")
        return []
    bad = sum(1 for r in rows if r["lag_days"] is None or r["lag_days"] < 0 or not r["party_name"])
    if bad:
        ctx.warn(name, f"{bad} invoice/payment pairs have no usable lag or no counterparty: not evaluated")
    by_party: Dict[str, List[sqlite3.Row]] = defaultdict(list)
    category: Dict[str, str] = {}
    for r in rows:
        if r["lag_days"] is not None and r["lag_days"] >= 0 and r["party_name"]:
            by_party[r["party_name"]].append(r)
            category[r["party_name"]] = r["category"] or ""
    usable = {p: v for p, v in by_party.items() if len(v) >= CONFIG["lag_min_invoices"]}
    if len(by_party) - len(usable):
        ctx.warn(name, f"{len(by_party) - len(usable)} counterparties have fewer than "
                       f"{int(CONFIG['lag_min_invoices'])} paid invoices: not evaluated")
    own = {p: statistics.median(r["lag_days"] for r in v) for p, v in usable.items()}
    by_cat: Dict[str, List[str]] = defaultdict(list)
    for p in usable:
        by_cat[category[p]].append(p)
    everyone = statistics.median(own.values()) if own else 0.0

    def peer_median(party: str) -> float:
        peers = [own[p] for p in by_cat[category[party]] if p != party]
        return statistics.median(peers) if len(peers) >= CONFIG["lag_peer_min_size"] else everyone

    ratio = CONFIG["lag_fast_ratio"]
    leads: List[Lead] = []
    always: List[Tuple[str, float]] = []
    for party, v in sorted(usable.items()):
        peer = peer_median(party)
        if own[party] <= ratio * peer:
            always.append((party, peer))
        mad = statistics.median(abs(r["lag_days"] - own[party]) for r in v)
        cut = min(ratio * own[party], own[party] - CONFIG["lag_z"] * 1.4826 * mad, ratio * peer)
        fast = sorted((r for r in v if r["lag_days"] <= cut), key=lambda r: -r["amount"])
        if len(fast) >= CONFIG["lag_min_fast"]:
            kind = ("paid_faster_than_own_usual_repeated" if len(fast) >= CONFIG["lag_repeated"]
                    else "paid_faster_than_own_usual")
            target = ctx.target([(fast[0]["invoice_entry"], party)])
            leads.append(_lead(name, placeholder(party), target, kind, "free:fast_payment:own",
                               f"{len(fast)} of {len(v)} invoices ({money(sum(r['amount'] for r in fast))}) paid in "
                               f"{min(r['lag_days'] for r in fast)} to {max(r['lag_days'] for r in fast)} days; its "
                               f"usual lag is {own[party]:g} days and its peers' is {peer:g}",
                               [r["invoice_entry"] for r in fast], len(fast)))
    if usable and len(always) / len(usable) > CONFIG["lag_always_fast_max_share"]:
        ctx.warn(name, f"{len(always)} of {len(usable)} counterparties are always paid within {ratio:.0%} of their "
                       f"peers' lag: a normal terms class here, not written")
    else:
        for party, peer in always:
            v = sorted(usable[party], key=lambda r: -r["amount"])
            target = ctx.target([(v[0]["invoice_entry"], party)])
            leads.append(_lead(name, placeholder(party), target, "paid_faster_than_peers", "free:fast_payment:peers",
                               f"usually paid in {own[party]:g} days over {len(v)} invoices "
                               f"({money(sum(r['amount'] for r in v))}); peers are paid in {peer:g} days; only "
                               f"{len(always)} of {len(usable)} counterparties are paid this fast",
                               [r["invoice_entry"] for r in v], len(v)))
    return leads


# -------------------------------------------------------------------------------- (7) sales
def _period_end(day: str) -> bool:
    """True when an ISO date falls in the last period_end_days days of its calendar month."""
    try:
        d = date.fromisoformat(day)
    except (TypeError, ValueError):
        return False
    return d.day > calendar.monthrange(d.year, d.month)[1] - int(CONFIG["period_end_days"])


def detect_sales(ctx: Ctx) -> List[Lead]:
    """Per sales rep: sales entered by a person where the system normally does it, and period-end
    sales fully credited back in a later period soon after."""
    name = "sales"
    if not ctx.have(name, SALES_KINDS, "sales invoices"):
        return []
    rows = ctx.rows(SALES_KINDS, "entry_number, posting_date, amount, preparer_id, employee_id, party_name, memo_kind")
    leads: List[Lead] = []
    by_rep: Dict[str, List[sqlite3.Row]] = defaultdict(list)
    for r in rows:
        if r["employee_id"]:
            by_rep[r["employee_id"]].append(r)
    no_rep = len(rows) - sum(len(v) for v in by_rep.values())
    if no_rep:
        ctx.warn(name, f"{no_rep} sales entries name no sales rep: per-rep rules not evaluated for them")

    # --- entered by a person rather than the system
    manual = [r for r in rows if r["preparer_id"]]
    if 1 - len(manual) / len(rows) < CONFIG["system_min_share"]:
        ctx.warn(name, f"only {1 - len(manual) / len(rows):.0%} of sales are system-entered: 'entered by a person' "
                       f"means nothing here, rule not evaluated")
    else:
        in_rep = [r for r in manual if r["employee_id"]]
        total_n = sum(len(v) for v in by_rep.values())
        for rep, mine in sorted(by_rep.items()):
            hits = sorted((r for r in mine if r["preparer_id"]), key=lambda r: -r["amount"])
            z = excess_z(len(hits), len(mine), len(in_rep), total_n)
            if len(hits) < CONFIG["sales_min_hits"] or z < CONFIG["sales_z"]:
                continue
            keyed = Counter(r["preparer_id"] for r in hits)
            leads.append(_lead(name, rep, ctx.target([(r["entry_number"], r["party_name"]) for r in hits]),
                               "manual_sales_invoice", "free:sales_manual",
                               f"{len(hits)} of {len(mine)} of this rep's sales ({money(sum(r['amount'] for r in hits))})"
                               f" were entered by a person, not the system (other reps: "
                               f"{(len(in_rep) - len(hits)) / max(1, total_n - len(mine)):.1%}, z = {z:.1f}); keyed by "
                               f"{', '.join(f'{p} x{c}' for p, c in keyed.most_common())}",
                               [r["entry_number"] for r in hits], z))
        orphan: Dict[str, List[sqlite3.Row]] = defaultdict(list)
        for r in manual:
            if not r["employee_id"]:
                orphan[r["preparer_id"]].append(r)
        for pid, mine in sorted(orphan.items()):
            if len(mine) < CONFIG["sales_min_hits"]:
                continue
            share = ctx.preparer_share(mine[0]["memo_kind"], pid)
            role_bound = ctx.preparer_is_processor(mine[0]["memo_kind"], pid)
            leads.append(_lead(name, pid, ctx.target([(r["entry_number"], r["party_name"]) for r in mine]),
                               ROLE_BOUND_PREPARER if role_bound else "manual_sales_invoice", "free:sales_manual:keyed",
                               f"keyed {len(mine)} sales with no sales rep on them; keys {share:.0%} of all "
                               f"person-entered sales{' (routine role)' if role_bound else ''}",
                               [r["entry_number"] for r in mine], len(mine)))

    # --- period-end sales credited back in a later period
    if not CREDIT_NOTE_KINDS or not ctx.have(name, CREDIT_NOTE_KINDS, "credit notes"):
        return leads
    marks = ",".join("?" * len(SALES_KINDS))
    open_lines: Dict[Tuple[str, str, int], List[Tuple[str, str]]] = defaultdict(list)   # -> (date, invoice)
    for e, party, day, account, debit in ctx.con.execute(
            f"SELECT e.entry_number, e.party_name, e.posting_date, l.account, l.debit FROM entry e JOIN line l"
            f" ON l.entry_number = e.entry_number WHERE e.memo_kind IN ({marks}) AND l.debit > 0"
            f" ORDER BY e.posting_date, e.entry_number", list(SALES_KINDS)):
        open_lines[(party or "", account, round(debit * 100))].append((day, e))
    marks = ",".join("?" * len(CREDIT_NOTE_KINDS))
    reversed_by: Dict[str, Tuple[str, str]] = {}     # invoice -> (credit note, its date)
    notes: Set[str] = set()
    matched: Set[str] = set()
    for e, party, day, account, credit in ctx.con.execute(
            f"SELECT e.entry_number, e.party_name, e.posting_date, l.account, l.credit FROM entry e JOIN line l"
            f" ON l.entry_number = e.entry_number WHERE e.memo_kind IN ({marks}) AND l.credit > 0"
            f" ORDER BY e.posting_date, e.entry_number", list(CREDIT_NOTE_KINDS)):
        notes.add(e)
        if e in matched:
            continue
        for inv_day, inv in reversed(open_lines.get((party or "", account, round(credit * 100)), [])):
            if inv_day <= day and inv not in reversed_by:
                reversed_by[inv] = (e, day)
                matched.add(e)
                break
    if notes - matched:
        ctx.warn(name, f"{len(notes - matched)} of {len(notes)} credit notes match no earlier sale of the same "
                       f"customer, account and amount (partial credits): not evaluated")

    def soon_after(inv: sqlite3.Row) -> bool:
        hit = reversed_by.get(inv["entry_number"])
        if not hit or hit[1][:7] <= inv["posting_date"][:7]:
            return False
        try:
            gap = (date.fromisoformat(hit[1]) - date.fromisoformat(inv["posting_date"])).days
        except ValueError:
            return False
        return gap <= CONFIG["reversal_window_days"]

    ends = {rep: [r for r in mine if _period_end(r["posting_date"])] for rep, mine in by_rep.items()}
    hits_of = {rep: [r for r in v if soon_after(r)] for rep, v in ends.items()}
    total_n, total_k = sum(len(v) for v in ends.values()), sum(len(v) for v in hits_of.values())
    for rep, hits in sorted(hits_of.items()):
        z = excess_z(len(hits), len(ends[rep]), total_k, total_n)
        if len(hits) < CONFIG["period_end_min_hits"] or z < CONFIG["sales_z"]:
            continue
        hits.sort(key=lambda r: -r["amount"])
        cited = [e for r in hits for e in (r["entry_number"], reversed_by[r["entry_number"]][0])]
        leads.append(_lead(name, rep, ctx.target([(r["entry_number"], r["party_name"]) for r in hits]),
                           "period_end_sales_reversed", "free:sales_period_end",
                           f"{len(hits)} of this rep's {len(ends[rep])} sales in the last "
                           f"{int(CONFIG['period_end_days'])} days of a month ({money(sum(r['amount'] for r in hits))}) "
                           f"were fully credited back in a later month within {int(CONFIG['reversal_window_days'])} "
                           f"days (other reps: {(total_k - len(hits)) / max(1, total_n - len(ends[rep])):.1%}, z = {z:.1f})",
                           cited, z))
    return leads


# ----------------------------------------------------------------------- (8) cross detector
def detect_cross(ctx: Ctx, found: Sequence[Lead]) -> List[Lead]:
    """One person with discretionary leads from several detector types. Role-bound leads,
    exculpating rows and placeholders do not count, and a detector only counts when it flags
    entries no other counted detector flagged (the same entries seen twice are one pattern)."""
    name = "cross_detector"
    covered: Dict[str, Dict[str, Set[str]]] = defaultdict(lambda: defaultdict(set))
    hyps: Dict[str, Dict[Tuple[str, str], List[Lead]]] = defaultdict(lambda: defaultdict(list))
    for lead in found:
        if (lead.weight <= 0 or lead.kind in evidence.ROLE_BOUND_KINDS
                or lead.person_id.startswith(PLACEHOLDER_PREFIX)):
            continue
        covered[lead.person_id][lead.detector] |= lead.covers or set(lead.entries)
        hyps[lead.person_id][(lead.act, lead.party)].append(lead)
    leads: List[Lead] = []
    for pid, by_detector in sorted(covered.items()):
        seen: Set[str] = set()
        distinct = []
        for detector in sorted(by_detector, key=lambda d: (-len(by_detector[d]), d)):
            if by_detector[detector] - seen:
                distinct.append(detector)
            seen |= by_detector[detector]
        if len(distinct) < CONFIG["cross_min_detectors"]:
            continue
        for target, members in sorted(hyps[pid].items()):
            leads.append(_lead(name, pid, target, "cross_detector", "free:cross_detector",
                               f"this person has discretionary leads from {len(distinct)} detector types: "
                               f"{', '.join(sorted(distinct))}", [e for m in members for e in m.entries[:3]],
                               len(distinct)))
    return leads


# Each detector is (name, function(ctx) -> leads). The cross detector runs last on the others' leads.
DETECTORS: List[Tuple[str, Callable[[Ctx], List[Lead]]]] = [
    ("double_paid", detect_double_paid),
    ("unlisted_wires", detect_unlisted_wires),
    ("approvals", detect_approvals),
    ("expenses", detect_expenses),
    ("payroll", detect_payroll),
    ("fast_payment", detect_fast_payment),
    ("sales", detect_sales),
]
CROSS_DETECTOR = ("cross_detector", detect_cross)


# ------------------------------------------------------------------------------- run, write
def register_more() -> None:
    """Append engine.detect_more's detectors (splits, price drift, costs as assets, ...) to DETECTORS once.
    Imported here, not at the top, because detect_more imports this module."""
    from engine import detect_more
    have = {n for n, _ in DETECTORS}
    DETECTORS.extend(item for item in detect_more.DETECTORS if item[0] not in have)


def run_detectors(con: sqlite3.Connection, only: Optional[Sequence[str]] = None,
                  strict: bool = True) -> Tuple[Dict[str, List[Lead]], List[str]]:
    """Run the detectors; return ({detector: leads}, warnings). Nothing is written.

    strict=False (the CLI) keeps going when one detector raises and reports it as a warning.
    """
    register_more()
    ctx = Ctx(con)
    results: Dict[str, List[Lead]] = {}
    for name, fn in DETECTORS:
        if only and name not in only:
            continue
        try:
            results[name] = fn(ctx)
        except Exception as exc:   # noqa: BLE001 - one broken rule must not stop the others on new data
            if strict:
                raise
            results[name] = []
            ctx.warn(name, f"DETECTOR FAILED and wrote nothing: {type(exc).__name__}: {exc}")
    if not only or CROSS_DETECTOR[0] in only:
        results[CROSS_DETECTOR[0]] = CROSS_DETECTOR[1](ctx, [l for v in results.values() for l in v])
    return results, ctx.warnings


def write_leads(con: sqlite3.Connection, leads: Iterable[Lead]) -> Tuple[int, int]:
    """Store leads as hypotheses and free evidence rows; return (new rows, rows already there)."""
    new = old = 0
    leads = list(leads)
    # A pattern's group_key names one pattern. When a rule now classifies it differently (e.g. no longer "routine"),
    # the new kind replaces the old free row instead of both counting.
    kinds_now: Dict[Tuple[int, str], Set[str]] = defaultdict(set)
    for lead in leads:
        hyp = evidence.get_or_create_hypothesis(con, lead.person_id, lead.act, lead.party)
        kinds_now[(hyp, lead.group_key)].add(lead.kind)
    for (hyp, group), kinds in kinds_now.items():
        marks = ",".join("?" * len(kinds))
        con.execute(f"DELETE FROM evidence WHERE hypothesis_id = ? AND group_key = ? AND source = 'free'"
                    f" AND slot = 'none' AND kind NOT IN ({marks})", (hyp, group, *sorted(kinds)))
    for lead in leads:
        hyp = evidence.get_or_create_hypothesis(con, lead.person_id, lead.act, lead.party)
        note = lead.note + (" | entries: " + ", ".join(lead.entries) if lead.entries else "")
        added = evidence.add_evidence(con, hyp, lead.kind, lead.group_key, slot="none", weight_db=lead.weight,
                                      entry_number=lead.entries[0] if lead.entries else None,
                                      source="free", note=note)
        new, old = new + int(added), old + int(not added)
    return new, old


def format_summary(con: sqlite3.Connection, results: Dict[str, List[Lead]], warnings: Sequence[str]) -> str:
    """Per detector: leads, distinct people, distinct parties, top 5, and what was not evaluated."""
    ctx_names = {r[0]: r[1] for r in con.execute("SELECT person_id, name FROM person")}
    out: List[str] = []
    for name, leads in results.items():
        people = {l.person_id for l in leads if not l.person_id.startswith(PLACEHOLDER_PREFIX)}
        parties = {l.party for l in leads if l.party}
        out.append(f"[{name}] {len(leads)} leads, {len(people)} distinct people, {len(parties)} distinct parties")
        for w in warnings:
            if w.startswith(name + ":"):
                out.append(f"    ! {w[len(name) + 2:]}")
        for l in sorted(leads, key=lambda l: (-l.weight, -l.size, l.person_id))[:5]:
            who = (l.person_id if l.person_id.startswith(PLACEHOLDER_PREFIX)
                   else f"{evidence._safe(ctx_names.get(l.person_id, '?'), 22)} ({l.person_id})")
            target = l.act + (f" / {evidence._safe(l.party, 34)}" if l.party else "")
            out.append(f"    {l.weight:+3.0f} {l.kind:<34} {who} x {target}")
            out.append(f"        {evidence._safe(l.note, 190)}")
    return "\n".join(out)


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: run every detector, store the leads, print the summary and the top 25 hypotheses."""
    register_more()
    parser = argparse.ArgumentParser(prog="python3 -m engine.detect_free", description=__doc__.split("\n")[0])
    parser.add_argument("dataset", help="folder under data/, e.g. practice")
    parser.add_argument("--dry-run", action="store_true", help="print the leads, write nothing")
    parser.add_argument("--only", action="append", metavar="NAME",
                        help=f"run only this detector (repeatable): {', '.join(n for n, _ in DETECTORS)}, "
                             f"{CROSS_DETECTOR[0]}")
    parser.add_argument("--top", type=int, default=25, help="hypotheses shown in the final ranking")
    args = parser.parse_args(argv)
    if not db.db_path(args.dataset).exists():
        print(f"no database at {db.db_path(args.dataset)}: run the loader first", file=sys.stderr)
        return 1
    con = db.connect(args.dataset)
    try:
        if not con.execute("SELECT COUNT(*) FROM entry").fetchone()[0]:
            print("the entry table is empty: run python3 -m engine.load first", file=sys.stderr)
            return 1
        results, warnings = run_detectors(con, args.only, strict=False)
        print(format_summary(con, results, warnings))
        leads = [l for v in results.values() for l in v]
        if args.dry_run:
            print(f"\ndry run: {len(leads)} leads found, nothing written")
            return 0
        new, old = write_leads(con, leads)
        hyps = con.execute("SELECT COUNT(*) FROM hypothesis").fetchone()[0]
        holders = con.execute("SELECT COUNT(*) FROM hypothesis WHERE person_id LIKE ?",
                              (PLACEHOLDER_PREFIX + "%",)).fetchone()[0]
        print(f"\nwrote {new} new evidence rows ({old} already present); {hyps} hypotheses in the database, "
              f"{holders} on '{PLACEHOLDER_PREFIX}<name>' placeholders (counterparty leads, never accusable)")
        ranked = evidence.rank(con)
        print(f"\ntop {min(args.top, len(ranked))} hypotheses by priority score (free and document evidence):")
        print(evidence.format_ranked(con, ranked, args.top))
        return 0
    except ValueError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
