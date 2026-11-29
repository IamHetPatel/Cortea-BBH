"""Request planner and investigation loop (docs/33_engine_confidence.md section 8).

What it does, in order:
1. COVERAGE MAP, learned: for each entry type (memo_kind), which document kinds a request
   returned and how often. Recomputed on every run from entry_document + document + entry.
2. NEED: each open hypothesis (evidence.rank order) names its first empty proof slot; the slot
   maps to label keywords (CONFIG), and the keywords to document kinds through doc_field.
3. CANDIDATES: unheld entries linked to the hypothesis (its evidence entries, the person's own
   records, the same party, entries the person prepared or approved; per entry type and link only
   the largest `candidates_per_type` amounts are scored).
   score = 1/rank of the hypothesis x wanted kinds the entry type returns x novelty x link fit.
   Only hypotheses whose person is in the person table are planned (party leads cannot be accused).
4. EXPLORATION: an entry type never requested has unknown coverage. The top hypotheses' own lead
   entries (cited by their evidence) explore it first, one per type, scored above the default
   floor; types no lead points to get one low-scored row.
5. REFUSALS, each with a printed reason: already requested or held; covered by a sibling entry
   (learned from invoice_payment and shared references plus the coverage map); the person's own
   records already held; one own-record request per person per plan; unit cap per hypothesis and
   per person; total budget.
6. EXECUTION: only `--execute N --live` calls the network, one entry at a time, re-planning
   after every request. After each request, `record_misses` writes one request_found_nothing row
   (-3 dB) for every logged request whose documents arrived but left its expected slot empty.

The planner writes request_log (only under --live) and, through record_misses (after a live
request, or with --record-misses), request_found_nothing evidence. Plan-only runs write nothing.
Standard library only.

Run:  python3 -m engine.planner <dataset> --top 10            plan only, writes nothing
      python3 -m engine.planner <dataset> --execute 3          refuses, prints what it would request
      python3 -m engine.planner <dataset> --execute 3 --live   spends up to 3 units
      python3 -m engine.planner <dataset> --record-misses      writes the decay rows, then plans
"""
from __future__ import annotations

import argparse
import importlib
import math
import sqlite3
import sys
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Dict, FrozenSet, Iterable, List, Optional, Sequence, Set, Tuple

from engine import acts, db, evidence

# =====================================================================================
# CONFIG: every tunable lives here. Nothing below this block names a company, a person,
# a supplier, an amount, an entry number or a document kind.
# =====================================================================================
CONFIG: Dict[str, object] = {
    "max_units_per_hypothesis": 4,   # requests logged against one hypothesis before the planner refuses more
    "max_units_per_person": 6,       # requests logged against all hypotheses of one person, plus this plan's rows
    "plan_rows_per_hypothesis": 2,   # at most this many rows of one plan come from one hypothesis
    "own_record_rows_per_person": 1,  # own-record rows per person in one plan: they return the same personal file
    "max_hypotheses": 50,            # only the top N open hypotheses are planned (the rest are counted, printed)
    "max_hypotheses_per_person": 6,  # of which at most this many per person, so one person cannot fill the window
    "max_placeholder_hypotheses": 5,  # leads with no person yet (counterparty, employee record): the best few are
                                      # planned to find out who acted; the rest are refused
    "placeholder_units": 1,          # units per such lead: one request shows who requested, keyed or changed it
    "placeholders_per_expected_culprit": 1.0,  # the window grows with the expected culprit count (evidence.CONFIG
                                      # culprits_by_dataset: 6 practice, 20 final): max_placeholder_hypotheses is the
                                      # floor, 0 turns discovery off. Practice found 3 of 6 culprits this way.
    "min_share": 0.5,                # an entry type "returns" a kind when at least this share of its requests did
    "explore_score": 0.05,           # one exploratory request per never-requested entry type: low but non-zero
    "explore_linked_score": 0.10,    # same, when the exploratory entry is also linked to an open hypothesis
    "explore_lead_score": 1.0,       # same, on an entry cited by a top hypothesis' evidence: this x 1/rank ...
    "explore_lead_min_score": 0.25,  # ... and never below this, so the loop takes it at the default floor
    "explore_lead_max_rank": 10,     # only hypotheses ranked this high name lead explorations
    "explore_per_type": 1,           # lead explorations per never-requested entry type in one plan
    "default_min_score": 0.2,        # stop rule: the loop ends when the best candidate scores below this
    "max_siblings": 8,               # a shared (party, reference) group larger than this is not a sibling group
    "candidates_per_type": 25,       # per hypothesis, entry type and link (own, role, party): largest amounts scored
    "novelty_new": 1.0,              # the entry names a party or employee whose records we do not hold
    "novelty_own_paper": 0.6,        # the entry names neither: it brings only its own paperwork
    "novelty_held": 0.4,             # we already hold records of every party and employee it names
    "miss_kind": "request_found_nothing",   # evidence kind written when a request left its slot empty
    "miss_weight_db": -3.0,          # its weight (passed explicitly; the evidence repeat cap still applies)
    "subject_labels_fallback": ["person id"],   # used only when engine.detect_docs cannot be imported
}

# Slot -> keywords looked for in document field LABELS (case ignored, whole words or phrases;
# "*" = any document). A document kind is wanted for a slot when one of its labels in doc_field
# matches. Edit the lists, not the code. Keywords that match no label are printed on every run.
SLOT_LABEL_HINTS: Dict[str, List[str]] = {
    # S1 actor: a field that names who did something
    "S1": ["by", "override", "overridden", "keyed", "entered"],
    # S2 benefit or control: who holds, owns or lives at the other side; what the person is paid
    "S2": ["holder", "owner", "shareholder", "director", "holding", "address", "contact", "relationship",
           "beneficiary", "payout", "paid to account", "reimbursed to account", "payroll account",
           "remittance account", "bank account"],
    # S3 contradiction or bypassed control: fields two records must agree on, and control logs
    "S3": ["stores log", "duplicate check", "shown to", "later adjustment", "later adjustments", "variance",
           "old account", "new account", "old value", "new value", "shipped on", "accepted on", "total",
           "total due", "total claimed", "approval route"],
    # S4 innocence tested: fields an innocent explanation would show up in
    "S4": ["shown to the approver", "adjustment type", "later adjustment", "request", "reason given",
           "credited on", "clawback due", "reverses entry", "disclosure", "delegation", "refund"],
    # S5 citable: any document covering a cited entry
    "S5": ["*"],
}

# How well each way an entry is linked to a hypothesis serves each slot (0 = not a candidate).
#   evidence          the entry is cited by one of the hypothesis' evidence rows
#   own_record        the entry is about the person as an employee (it returns their own records)
#   person_and_party  the person prepared or approved it AND it names the hypothesis' party
#   party             it names the hypothesis' party
#   role_same_act     the person prepared or approved it, same act family as the hypothesis
#   role              the person prepared or approved it, another act family
LINK_FIT: Dict[str, Dict[str, float]] = {
    "S1": {"evidence": 1.0, "person_and_party": 0.8, "role_same_act": 0.3, "party": 0.3, "own_record": 0.2, "role": 0.1},
    "S2": {"evidence": 1.0, "own_record": 1.0, "person_and_party": 0.8, "party": 0.8, "role_same_act": 0.1, "role": 0.05},
    "S3": {"evidence": 1.0, "person_and_party": 0.8, "party": 0.4, "role_same_act": 0.3, "own_record": 0.2, "role": 0.1},
    "S4": {"evidence": 1.0, "person_and_party": 0.6},
    "S5": {"evidence": 1.0},
}

# One-sentence reason per slot. {person} and {party} come from the hypothesis at run time.
REASONS: Dict[str, str] = {
    "S1": "If its paperwork names {person} doing a non-routine act (an override, a manual entry, approving "
          "their own entry) this fills S1; if it names someone else or the routine route, the lead weakens.",
    "S1_discover": "No responsible person is known yet for this lead ({party}): its paperwork names who requested, "
                   "accepted, keyed, approved or changed it, which turns the lead into that person's hypothesis.",
    "S2": "If the account holder, owner or address behind {party} is {person} or their household this fills S2; "
          "if it is {party} itself, the hypothesis drops.",
    "S2_own": "It returns {person}'s own records (address, contacts, accounts) to compare with {party}: a match "
              "fills S2, no match leaves the benefit link unproven.",
    "S3": "If its records disagree with each other or show a bypassed control this fills S3; if they agree, "
          "the entries look regular and the hypothesis weakens.",
    "S4": "It tests the innocent explanations (declared interest, correction, delegation, flag not shown): "
          "if one applies the hypothesis is vetoed, if none does S4 can be filled.",
    "S5": "Holding a document for this cited entry fills S5, so an accusation can cite it.",
    "explore": "No entry of type {type} was ever requested, so what it returns is unknown: one exploratory "
               "request teaches the coverage map.",
    "explore_lead": "No entry of type {type} was ever requested, so what it returns is unknown. This entry is "
                    "one of {person}'s own lead entries: one request teaches the coverage map and tests the lead.",
    "miss": "Request for {entry} returned documents but left {slot} empty.",
}
NO_PARTY = "the other side of the entries"   # used in a reason when the hypothesis has no party
EXPLORE = "explore"                          # slot name of an exploratory row
STOPPED = frozenset({"accusable", "vetoed", "accused", "dropped"})   # stop rule: no more requests
# Refusal reasons a test or a caller may look up.
REFUSE_PLACEHOLDER = ("lead with no person yet, beyond the placeholder window or at its unit"
                      " (it can never be accused itself)")
REFUSE_OWN_HELD = "the person's own records of the kinds it returns are already held"
REFUSE_OWN_ONCE = "one own-record request per person per plan"
REFUSE_HYP_CAP = "unit cap reached for the hypothesis"
REFUSE_PERSON_CAP = "unit cap reached for the person"
REFUSE_PERSON_PLAN = "unit cap for the person reached counting rows already in this plan"
REFUSE_HYP_ROWS = "plan already holds the most rows allowed for the hypothesis"
# =====================================================================================


@dataclass(frozen=True)
class PlanRow:
    """One planned request."""
    entry_number: str
    hypothesis_id: Optional[int]
    person: str                       # person id of the hypothesis, '' for an exploratory row
    party: str
    slot: str                         # S1..S5, or 'explore'
    kinds_expected: Tuple[str, ...]   # wanted document kinds this entry type is known to return
    score: float
    reason: str
    entry_type: str = ""
    link: str = ""


@dataclass
class Coverage:
    """What requests of one entry type returned."""
    requested: int = 0
    kinds: Dict[str, int] = field(default_factory=dict)   # document kind -> requests that returned it

    def share(self, kind: str) -> float:
        return self.kinds.get(kind, 0) / self.requested if self.requested else 0.0

    def returns(self) -> Set[str]:
        """Kinds this type is known to return (share >= min_share)."""
        return {k for k in self.kinds if self.share(k) >= float(CONFIG["min_share"])}  # type: ignore[arg-type]


@dataclass
class Plan:
    """A full plan: ranked rows, what was refused and why, and loud notes."""
    rows: List[PlanRow] = field(default_factory=list)
    refusals: Counter = field(default_factory=Counter)             # reason -> count
    examples: Dict[str, List[str]] = field(default_factory=dict)   # reason -> up to 3 examples
    notes: List[str] = field(default_factory=list)
    coverage: Dict[str, Coverage] = field(default_factory=dict)
    unknown_types: Dict[str, int] = field(default_factory=dict)    # never-requested type -> entries
    slot_kinds: Dict[str, Dict[str, List[str]]] = field(default_factory=dict)
    spent: int = 0
    names: Dict[str, str] = field(default_factory=dict)

    def refuse(self, reason: str, example: str = "", count: int = 1) -> None:
        self.refusals[reason] += count
        shown = self.examples.setdefault(reason, [])
        if example and len(shown) < 3:
            shown.append(example)


# ---------------------------------------------------------------------------- 1. coverage map
def type_key(memo_kind: Optional[str], source: Optional[str]) -> str:
    """Entry type used by the coverage map: the memo kind, else the ledger source."""
    return memo_kind or f"source:{source or '?'}"


def coverage_map(con: sqlite3.Connection) -> Dict[str, Coverage]:
    """Entry type -> what its requests returned. A request that returned nothing still counts."""
    types: Dict[str, str] = {}
    out: Dict[str, Coverage] = {}
    for entry, memo_kind, source in con.execute(
            "SELECT entry_number, memo_kind, source FROM entry WHERE entry_number IN "
            "(SELECT entry_number FROM entry_document UNION SELECT entry_number FROM request_log)"):
        types[entry] = type_key(memo_kind, source)
        out.setdefault(types[entry], Coverage()).requested += 1
    for entry, kind in con.execute("SELECT DISTINCT ed.entry_number, d.kind FROM entry_document ed "
                                   "JOIN document d USING (document_id)"):
        if entry in types:
            kinds = out[types[entry]].kinds
            kinds[kind] = kinds.get(kind, 0) + 1
    return out


def entry_types(con: sqlite3.Connection) -> Dict[str, Tuple[int, str]]:
    """Every entry type in the ledger -> (entries, lowest entry number)."""
    out: Dict[str, Tuple[int, str]] = {}
    for memo_kind, source, n, first in con.execute(
            "SELECT memo_kind, source, COUNT(*), MIN(entry_number) FROM entry GROUP BY memo_kind, source"):
        key = type_key(memo_kind, source)
        old = out.get(key)
        out[key] = (n + old[0], min(first, old[1])) if old else (n, first)
    return out


def format_coverage(cov: Dict[str, Coverage], unknown: Dict[str, int]) -> str:
    """The coverage map as text."""
    lines = ["COVERAGE MAP (learned from held documents; n/m = returned by n of m requests)"]
    for key in sorted(cov):
        c = cov[key]
        kinds = ", ".join(k if c.kinds[k] == c.requested else f"{k} ({c.kinds[k]}/{c.requested})"
                          for k in sorted(c.kinds)) or "NOTHING RETURNED"
        lines.append(f"  {key:<20} requested {c.requested:>2}, {len(c.kinds):>2} kinds: {kinds}")
    if unknown:
        lines.append(f"  coverage UNKNOWN for {len(unknown)} entry types never requested: "
                     + ", ".join(f"{k} ({n} entries)" for k, n in sorted(unknown.items())))
    return "\n".join(lines)


# ---------------------------------------------------------------------------- 2. need
def _matches(keyword: str, label: str) -> bool:
    """Whole-word, case-insensitive match of a keyword (word or phrase) in a field label."""
    return f" {keyword.casefold().strip()} " in f" {' '.join(label.casefold().split())} "


def slot_kinds(con: sqlite3.Connection) -> Tuple[Dict[str, Dict[str, List[str]]], List[str]]:
    """(slot -> document kind -> labels that matched, notes about what could not be evaluated)."""
    labels: Dict[str, Set[str]] = {}
    for kind, label in con.execute("SELECT DISTINCT d.kind, f.label FROM doc_field f JOIN document d USING (document_id)"):
        labels.setdefault(kind, set()).add(label)
    all_kinds = [r[0] for r in con.execute("SELECT DISTINCT kind FROM document ORDER BY kind")]
    out: Dict[str, Dict[str, List[str]]] = {}
    notes: List[str] = []
    blind = [k for k in all_kinds if k not in labels]
    if blind:
        notes.append(f"{len(blind)} document kinds have no parsed fields, so they can be wanted for no slot "
                     f"except S5: {', '.join(blind)}")
    for slot, keywords in SLOT_LABEL_HINTS.items():
        if "*" in keywords:
            out[slot] = {k: ["*"] for k in all_kinds}
            continue
        found: Dict[str, List[str]] = {}
        unmatched = []
        for kw in keywords:
            hit = False
            for kind, kind_labels in labels.items():
                for label in sorted(kind_labels):
                    if _matches(kw, label):
                        hit = True
                        if label not in found.setdefault(kind, []):
                            found[kind].append(label)
            if not hit:
                unmatched.append(kw)
        out[slot] = found
        if unmatched:
            notes.append(f"{slot}: {len(unmatched)} of {len(keywords)} label keywords match no held document "
                         f"field ({', '.join(unmatched)})")
        if not found:
            notes.append(f"{slot}: NO document kind carries its labels, requests for {slot} cannot be planned "
                         f"(edit SLOT_LABEL_HINTS)")
    return out, notes


# ---------------------------------------------------------------------------- 3. candidates
def _norm_label(label: Optional[str]) -> str:
    """Lower-case with whitespace collapsed, as engine.detect_docs compares labels."""
    return " ".join((label or "").casefold().split())


def subject_labels(notes: Optional[List[str]] = None) -> List[str]:
    """Labels of a top-level field naming the person a document is about (engine.detect_docs CONFIG)."""
    try:
        labels = importlib.import_module("engine.detect_docs").CONFIG["subject_labels"]
    except Exception as exc:   # an unimportable or reshaped module must not stop planning
        if notes is not None:
            notes.append(f"engine.detect_docs subject labels unavailable ({exc}): using subject_labels_fallback")
        labels = CONFIG["subject_labels_fallback"]
    return [_norm_label(x) for x in labels]  # type: ignore[union-attr]


def own_documents(con: sqlite3.Connection, labels: Sequence[str]) -> Tuple[Set[str], Dict[str, Set[str]]]:
    """(document kinds known to be about one person, person -> kinds of held documents that are their own).

    A held document is a person's own when one of its top-level fields with a person id has a subject
    label, or when the same document id covers several entries of that person (employee_id).
    """
    wanted = set(labels)
    kinds: Set[str] = set()
    own: Dict[str, Set[str]] = {}
    for kind, label, person in con.execute(
            "SELECT DISTINCT d.kind, f.label, f.person_id FROM doc_field f JOIN document d USING (document_id) "
            "WHERE f.person_id IS NOT NULL AND f.row_index IS NULL"):
        if _norm_label(label) in wanted:
            kinds.add(kind)
            own.setdefault(person, set()).add(kind)
    for kind, person in con.execute(
            "SELECT d.kind, e.employee_id FROM entry_document ed JOIN entry e USING (entry_number) "
            "JOIN document d USING (document_id) WHERE e.employee_id IS NOT NULL "
            "GROUP BY ed.document_id, e.employee_id HAVING COUNT(DISTINCT ed.entry_number) > 1"):
        kinds.add(kind)
        own.setdefault(person, set()).add(kind)
    return kinds, own


@dataclass
class _World:
    """Everything a plan reads once, and the lookups memoized during one build."""
    coverage: Dict[str, Coverage]
    kinds_for: Dict[str, Dict[str, List[str]]]
    held: Set[str]                  # entries already requested or held
    held_parties: Set[str]
    held_people: Set[str]
    siblings: Dict[str, Dict[str, str]]   # entry -> {entry paired with it in invoice_payment: that entry's type}
    person_kinds: Set[str] = field(default_factory=set)          # document kinds known to be about one person
    own_kinds: Dict[str, Set[str]] = field(default_factory=dict)  # person -> kinds of their own documents held
    returns: Dict[str, FrozenSet[str]] = field(default_factory=dict)   # entry type -> kinds it returns
    coverable: Set[str] = field(default_factory=set)   # types whose kinds another type returns, and more
    wanted_memo: Dict[Tuple[str, str], Tuple[float, Tuple[str, ...]]] = field(default_factory=dict)
    keep_memo: Dict[str, FrozenSet[str]] = field(default_factory=dict)
    person_rows: Dict[str, List[tuple]] = field(default_factory=dict)
    party_rows: Dict[str, List[tuple]] = field(default_factory=dict)


_ENTRY_COLS = "entry_number, memo_kind, source, party_name, ref, employee_id, preparer_id, approver_id, amount"


def _world(con: sqlite3.Connection, coverage: Dict[str, Coverage], kinds_for: Dict[str, Dict[str, List[str]]],
           notes: Optional[List[str]] = None) -> _World:
    held = {r[0] for r in con.execute("SELECT entry_number FROM entry_document UNION SELECT entry_number FROM request_log")}
    parties: Set[str] = set()
    people: Set[str] = set()
    for party, employee in con.execute(
            "SELECT party_name, employee_id FROM entry WHERE entry_number IN (SELECT entry_number FROM entry_document)"):
        if party:
            parties.add(party.casefold())
        if employee:
            people.add(employee)
    siblings: Dict[str, Dict[str, str]] = {}
    for invoice, payment, ik, isrc, pk, psrc in con.execute(
            "SELECT ip.invoice_entry, ip.payment_entry, a.memo_kind, a.source, b.memo_kind, b.source "
            "FROM invoice_payment ip JOIN entry a ON a.entry_number = ip.invoice_entry "
            "JOIN entry b ON b.entry_number = ip.payment_entry"):
        siblings.setdefault(invoice, {})[payment] = type_key(pk, psrc)
        siblings.setdefault(payment, {})[invoice] = type_key(ik, isrc)
    w = _World(coverage, kinds_for, held, parties, people, siblings)
    w.person_kinds, w.own_kinds = own_documents(con, subject_labels(notes))
    w.returns = {t: frozenset(c.returns()) for t, c in coverage.items()}
    w.coverable = {t for t, c in coverage.items() if c.kinds and any(
        g != t and set(c.kinds) < r for g, r in w.returns.items())}
    return w


def _links(row: tuple, person: str, act: str, party: str, cited: Set[str]) -> Set[str]:
    """Ways this entry is linked to the hypothesis (names of LINK_FIT)."""
    links: Set[str] = set()
    if row[0] in cited:
        links.add("evidence")
    if row[5] == person:
        links.add("own_record")
    same_party = bool(party) and (row[3] or "").casefold() == party.casefold()
    by_person = person in (row[6], row[7])
    if same_party:
        links.add("person_and_party" if by_person else "party")
    if by_person:
        links.add("role_same_act" if acts.act_for_kind(row[1], row[2]) == act else "role")
    return links


def _best_link(slot: str, links: Set[str]) -> Tuple[float, str]:
    fit = LINK_FIT.get(slot, {})
    return max(((fit.get(name, 0.0), name) for name in links), default=(0.0, ""))


def _novelty(w: _World, row: tuple, planned: Sequence[str] = ()) -> float:
    """Does the entry name a party or employee whose records we do not hold yet?

    `planned` lists parties and employees an earlier row of the same hypothesis already brings.
    """
    subjects = []
    if row[3]:
        subjects.append(row[3].casefold() in w.held_parties or row[3].casefold() in planned)
    if row[5]:
        subjects.append(row[5] in w.held_people or row[5] in planned)
    if not subjects:
        return float(CONFIG["novelty_own_paper"])  # type: ignore[arg-type]
    return float(CONFIG["novelty_held" if all(subjects) else "novelty_new"])  # type: ignore[arg-type]


def _wanted(w: _World, slot: str, entry_type: str) -> Tuple[float, Tuple[str, ...]]:
    """(expected number of wanted kinds, their names) for a slot and an entry type with known coverage. Memoized."""
    key = (slot, entry_type)
    if key not in w.wanted_memo:
        cov = w.coverage[entry_type]
        kinds = sorted((k for k in w.returns[entry_type] if k in w.kinds_for.get(slot, {})),
                       key=lambda k: (-cov.share(k), k))
        w.wanted_memo[key] = (sum(cov.share(k) for k in kinds), tuple(kinds))
    return w.wanted_memo[key]


def _keep_types(w: _World, slot: str) -> FrozenSet[str]:
    """Known entry types worth resolving for a slot. Memoized.

    A type is kept when it returns a wanted kind or, outside S5, when another type that returns a wanted
    kind also returns everything it does, and more (a sibling of that type may stand in for it).
    """
    if slot not in w.keep_memo:
        good = {t for t in w.coverage if _wanted(w, slot, t)[0] > 0}
        keep = set(good)
        if slot != "S5":
            keep |= {t for t in w.coverable if any(g != t and set(w.coverage[t].kinds) < w.returns[g] for g in good)}
        w.keep_memo[slot] = frozenset(keep)
    return w.keep_memo[slot]


def _own_records_held(w: _World, person: str, slot: str, entry_type: str) -> bool:
    """True when every person-level kind this entry type returns for the slot is already held as the person's own."""
    personal = [k for k in _wanted(w, slot, entry_type)[1] if k in w.person_kinds]
    have = w.own_kinds.get(person, set())
    return bool(personal) and all(k in have for k in personal)


def _top_per_type(rows: Iterable[tuple], flag: Callable[[tuple], object]) -> List[tuple]:
    """At most candidates_per_type rows per (entry type, flag), largest amounts first."""
    limit = int(CONFIG["candidates_per_type"])  # type: ignore[arg-type]
    taken: Counter = Counter()
    out = []
    for row in sorted(rows, key=lambda r: (-float(r[8] or 0), r[0])):
        key = (row[1], row[2], bool(flag(row)))
        if taken[key] < limit:
            taken[key] += 1
            out.append(row)
    return out


def _candidates(con: sqlite3.Connection, w: _World, hyp: evidence.Replay, cited: Set[str]) -> Dict[str, tuple]:
    """Entries linked to the hypothesis: every cited entry, and per entry type the largest amounts of the
    person's own and role entries and of the party's entries (split by whether the person is on them)."""
    person = hyp.person_id
    if person not in w.person_rows:
        w.person_rows[person] = _top_per_type(
            (tuple(r) for r in con.execute(f"SELECT {_ENTRY_COLS} FROM entry WHERE preparer_id = ? OR "
                                           f"approver_id = ? OR employee_id = ?", (person, person, person))),
            lambda r: r[5] == person)
    rows = {r[0]: r for r in w.person_rows[person]}
    if hyp.party:
        if hyp.party not in w.party_rows:
            w.party_rows[hyp.party] = [tuple(r) for r in con.execute(
                f"SELECT {_ENTRY_COLS} FROM entry WHERE party_name = ?", (hyp.party,))]
        rows.update((r[0], r) for r in _top_per_type(w.party_rows[hyp.party], lambda r: person in (r[5], r[6], r[7])))
    for entry in sorted(cited - set(rows)):
        r = con.execute(f"SELECT {_ENTRY_COLS} FROM entry WHERE entry_number = ?", (entry,)).fetchone()
        if r is not None:
            rows[entry] = tuple(r)
    return rows


def _covering_sibling(con: sqlite3.Connection, w: _World, row: tuple, deep: bool) -> Optional[Tuple[str, str]]:
    """(sibling entry, its type) when the sibling's type returns every kind this entry's type does, and more.

    Siblings are entries paired in invoice_payment; with deep=True also entries of another type
    sharing party and reference (one indexed query, so only done for the best candidates).
    """
    mine_type = type_key(row[1], row[2])
    if mine_type not in w.coverable:   # no type returns everything this one does, and more
        return None
    mine = set(w.coverage[mine_type].kinds)
    found = dict(w.siblings.get(row[0], {}))
    if deep and row[3] and row[4]:
        limit = int(CONFIG["max_siblings"])  # type: ignore[arg-type]
        same_ref = con.execute("SELECT entry_number, memo_kind, source FROM entry WHERE party_name = ? AND ref = ? LIMIT ?",
                               (row[3], row[4], limit + 2)).fetchall()
        if len(same_ref) <= limit + 1:
            found.update({r[0]: type_key(r[1], r[2]) for r in same_ref})
    found.pop(row[0], None)
    for sibling in sorted(found, key=lambda e: (e not in w.held, e)):   # a held sibling first
        theirs = w.returns.get(found[sibling])
        if found[sibling] != mine_type and theirs is not None and mine < theirs:
            return sibling, found[sibling]
    return None


def _resolve(con: sqlite3.Connection, w: _World, plan: Plan, row: tuple, deep: bool) -> Optional[Tuple[tuple, str]]:
    """Apply the sibling refusal: None when refused outright, else (row to request, entry it replaces or '')."""
    sibling = _covering_sibling(con, w, row, deep)
    if sibling is None:
        return row, ""
    other, other_type = sibling
    etype = type_key(row[1], row[2])
    if other in w.held:
        plan.refuse("covered by a sibling entry we already hold", f"{row[0]} ({etype}) by held {other} ({other_type})")
        return None
    plan.refuse("covered by its sibling entry, which is requested instead", f"{row[0]} ({etype}) by {other} ({other_type})")
    new = con.execute(f"SELECT {_ENTRY_COLS} FROM entry WHERE entry_number = ?", (other,)).fetchone()
    return (tuple(new), row[0]) if new is not None else None


def _reason(slot: str, link: str, person: str, party: str, entry_type: str, instead_of: str = "",
            discover: bool = False) -> str:
    if discover and slot == "S1":
        template = REASONS["S1_discover"]
    elif slot == "S2" and link == "own_record":
        template = REASONS["S2_own"]
    elif slot == EXPLORE and link == "evidence":
        template = REASONS["explore_lead"]
    else:
        template = REASONS[slot]
    text = template.format(person=person, party=party or NO_PARTY, type=entry_type)
    return text + (f" Requested instead of {instead_of}, whose documents it also returns." if instead_of else "")


def _who(plan: Plan, person: str) -> str:
    return f"{plan.names.get(person, '?')} ({person})"


def _cited(con: sqlite3.Connection, hypothesis_id: int) -> Set[str]:
    return {r[0] for r in con.execute(
        "SELECT DISTINCT entry_number FROM evidence WHERE hypothesis_id = ? AND entry_number IS NOT NULL",
        (hypothesis_id,))}


def _plan_hypothesis(con: sqlite3.Connection, w: _World, plan: Plan, hyp: evidence.Replay, rank_factor: float,
                     room: int, explore: Dict[str, PlanRow]) -> List[PlanRow]:
    """Best rows for one open hypothesis; refusals are recorded on the plan."""
    slot = hyp.next_empty_slot or ""
    who = _who(plan, hyp.person_id)
    cited = _cited(con, hyp.hypothesis_id)
    keep = _keep_types(w, slot)

    scored: Dict[str, Tuple[float, float, str, tuple, str, float, str]] = {}   # entry -> (-score, -amount, entry, row, link, fit, replaces)
    unfit = 0
    for entry, row in _candidates(con, w, hyp, cited).items():
        links = _links(row, hyp.person_id, hyp.act, hyp.party, cited)
        fit, link = _best_link(slot, links)
        if fit <= 0:
            continue
        if entry in w.held:
            plan.refuse("already requested or held", entry)
            continue
        etype = type_key(row[1], row[2])
        if etype in w.coverage and etype not in keep:   # neither it nor a covering sibling returns a wanted kind
            unfit += 1
            continue
        if link == "own_record" and etype in w.coverage and _own_records_held(w, hyp.person_id, slot, etype):
            fit, link = _best_link(slot, links - {"own_record"})   # the entry may still serve another link
            if fit <= 0:
                plan.refuse(REFUSE_OWN_HELD, f"{entry} ({etype}) for {who}")
                continue
        instead = ""
        if slot != "S5":   # S5 needs the cited entry itself, so a sibling cannot stand in for it
            resolved = _resolve(con, w, plan, row, deep=False)
            if resolved is None:
                continue
            row, instead = resolved
            entry = row[0]
        etype = type_key(row[1], row[2])
        if etype not in w.coverage:
            if etype not in explore:   # the best-ranked hypothesis linked to an unknown type names its exploratory entry
                explore[etype] = PlanRow(entry, hyp.hypothesis_id, hyp.person_id, hyp.party, EXPLORE, (),
                                         float(CONFIG["explore_linked_score"]),  # type: ignore[arg-type]
                                         _reason(EXPLORE, link, who, hyp.party, etype), etype, link)
            continue
        expected, _ = _wanted(w, slot, etype)
        if expected <= 0:
            unfit += 1
            continue
        item = (-(rank_factor * expected * _novelty(w, row) * fit), -float(row[8] or 0), entry, row, link, fit, instead)
        if entry not in scored or item[:3] < scored[entry][:3]:
            scored[entry] = item
    if unfit:
        plan.refuse("entry type returns no document kind wanted for the slot",
                    f"{unfit} entries linked to hypothesis {hyp.hypothesis_id} ({slot})", unfit)

    out: Dict[str, PlanRow] = {}
    planned: List[str] = []   # parties and employees the rows accepted so far already bring
    own_taken = False         # a hypothesis is one person: one own-record row is enough
    for _, _, entry, row, link, fit, instead in sorted(scored.values(), key=lambda s: s[:3]):
        if len(out) >= room:
            break
        if link == "own_record" and own_taken:
            plan.refuse(REFUSE_OWN_ONCE, f"{entry} for {who}")
            continue
        if slot != "S5" and not instead:
            resolved = _resolve(con, w, plan, row, deep=True)
            if resolved is None:
                continue
            row, instead = resolved
            entry = row[0]
        if entry in out or entry in w.held:
            continue
        etype = type_key(row[1], row[2])
        if etype not in w.coverage:
            continue
        expected, kinds = _wanted(w, slot, etype)
        if expected <= 0:
            continue
        out[entry] = PlanRow(entry, hyp.hypothesis_id, hyp.person_id, hyp.party, slot, kinds,
                             round(rank_factor * expected * _novelty(w, row, planned) * fit, 3),
                             _reason(slot, link, who, hyp.party or hyp.person_id, etype, instead,
                                     discover=hyp.person_id not in plan.names), etype, link)
        own_taken = own_taken or link == "own_record"
        planned += [x.casefold() if i == 3 else x for i, x in ((3, row[3]), (5, row[5])) if x]
    return list(out.values())


def _lead_explorations(con: sqlite3.Connection, w: _World, plan: Plan, ranked: Sequence[Tuple[evidence.Replay, int]],
                       room: Dict[int, int]) -> Dict[str, List[PlanRow]]:
    """Never-requested entry type -> exploratory rows on the top hypotheses' own lead entries.

    A lead entry is one cited by the hypothesis' evidence. The highest-ranked hypothesis citing an entry
    of the type names it (largest amount first), within its room; at most explore_per_type rows per type.
    """
    max_rank = int(CONFIG["explore_lead_max_rank"])  # type: ignore[arg-type]
    per_type = int(CONFIG["explore_per_type"])  # type: ignore[arg-type]
    top, floor = float(CONFIG["explore_lead_score"]), float(CONFIG["explore_lead_min_score"])  # type: ignore[arg-type]
    out: Dict[str, List[PlanRow]] = {}
    taken: Set[str] = set()
    for hyp, position in ranked:
        if position > max_rank:
            break
        left = room.get(hyp.hypothesis_id, 0)
        for r in con.execute(f"SELECT DISTINCT {', '.join('e.' + c.strip() for c in _ENTRY_COLS.split(','))} "
                             "FROM evidence v JOIN entry e ON e.entry_number = v.entry_number "
                             "WHERE v.hypothesis_id = ? ORDER BY e.amount DESC, e.entry_number", (hyp.hypothesis_id,)):
            if left <= 0:
                break
            etype = type_key(r[1], r[2])
            if etype in w.coverage or r[0] in w.held or r[0] in taken or len(out.get(etype, [])) >= per_type:
                continue
            taken.add(r[0])
            left -= 1
            out.setdefault(etype, []).append(PlanRow(
                r[0], hyp.hypothesis_id, hyp.person_id, hyp.party, EXPLORE, (), round(max(floor, top / position), 3),
                _reason(EXPLORE, "evidence", _who(plan, hyp.person_id), hyp.party, etype), etype, "evidence"))
    return out


# ---------------------------------------------------------------------------- 4 and 5. the plan
def _units_spent(con: sqlite3.Connection) -> Tuple[Dict[int, int], Dict[str, int]]:
    """(hypothesis id -> requests logged against it, person id -> requests logged against any of their hypotheses)."""
    per_hyp = {int(r[0]): int(r[1]) for r in con.execute(
        "SELECT hypothesis_id, COUNT(*) FROM request_log WHERE hypothesis_id IS NOT NULL GROUP BY 1")}
    per_person = {r[0]: int(r[1]) for r in con.execute(
        "SELECT h.person_id, COUNT(*) FROM request_log r JOIN hypothesis h ON h.id = r.hypothesis_id GROUP BY 1")}
    return per_hyp, per_person


@dataclass
class _Window:
    """The open hypotheses one plan works on, and how many rows each may still get."""
    ranked: List[Tuple[evidence.Replay, int]] = field(default_factory=list)   # (hypothesis, rank position) best first
    room: Dict[int, int] = field(default_factory=dict)          # hypothesis id -> rows this plan may hold for it
    person_left: Dict[str, int] = field(default_factory=dict)   # person id -> units left under the person cap


def _open_hypotheses(con: sqlite3.Connection, plan: Plan, cap: int) -> _Window:
    """Open, plannable hypotheses best first (equal scores share a rank position), with their room.

    Refused before the max_hypotheses window is cut, so they never crowd it: hypotheses whose person
    is not in the person table, and hypotheses or persons at their unit cap. A person's hypotheses
    beyond max_hypotheses_per_person are left out of the window (counted in a note).
    """
    try:
        ranked = evidence.rank(con)
    except ValueError as exc:
        plan.notes.append(f"hypotheses could not be ranked ({exc})")
        ranked = []
    if not ranked:
        plan.notes.append("no hypotheses yet (run the detectors): only exploratory requests can be planned")
    stopped = Counter(r.stored_status if r.stored_status in evidence.FINAL_STATUSES else r.status
                      for r in ranked if r.status in STOPPED or r.stored_status in evidence.FINAL_STATUSES)
    if stopped:
        plan.notes.append("stop rule: no more requests for " + ", ".join(f"{n} {s}" for s, n in sorted(stopped.items()))
                          + " hypotheses")
    open_hyps = [r for r in ranked if r.status == "open" and r.stored_status not in evidence.FINAL_STATUSES]
    # Leads with no person yet (a counterparty or an employee record) can never be accused themselves, but one
    # request on the best few shows who acted: that is how a scheme hidden behind a clerk's keying is found.
    spent_hyp0, _ = _units_spent(con)
    ph_units = int(CONFIG["placeholder_units"])  # type: ignore[arg-type]
    unknown = [r for r in open_hyps if r.person_id not in plan.names]
    usable = [r for r in unknown if spent_hyp0.get(r.hypothesis_id, 0) < ph_units]
    keep_ph = {r.hypothesis_id for r in usable[:placeholder_window(con)]}
    if len(unknown) > len(keep_ph):
        first = next(r for r in unknown if r.hypothesis_id not in keep_ph)
        plan.refuse(REFUSE_PLACEHOLDER, f"hypothesis {first.hypothesis_id} ({first.person_id})",
                    len(unknown) - len(keep_ph))
    open_hyps = [r for r in open_hyps if r.person_id in plan.names or r.hypothesis_id in keep_ph]

    person_cap = int(CONFIG["max_units_per_person"])  # type: ignore[arg-type]
    per_plan = int(CONFIG["plan_rows_per_hypothesis"])  # type: ignore[arg-type]
    per_person = int(CONFIG["max_hypotheses_per_person"])  # type: ignore[arg-type]
    spent_hyp, spent_person = _units_spent(con)
    window = _Window()
    kept: List[evidence.Replay] = []
    seen: Counter = Counter()
    crowded = 0
    for hyp in open_hyps:
        used, used_person = spent_hyp.get(hyp.hypothesis_id, 0), spent_person.get(hyp.person_id, 0)
        if used >= cap:
            plan.refuse(REFUSE_HYP_CAP, f"hypothesis {hyp.hypothesis_id} has {used} of {cap} units spent")
        elif used_person >= person_cap:
            plan.refuse(REFUSE_PERSON_CAP, f"{_who(plan, hyp.person_id)} has {used_person} of {person_cap} units "
                                           f"spent (hypothesis {hyp.hypothesis_id})")
        elif seen[hyp.person_id] >= per_person:
            crowded += 1
        else:
            seen[hyp.person_id] += 1
            kept.append(hyp)
            room = min(per_plan, cap - used, person_cap - used_person)
            window.room[hyp.hypothesis_id] = room if hyp.person_id in plan.names else min(room, ph_units - used)
            window.person_left[hyp.person_id] = person_cap - used_person
    if crowded:
        plan.notes.append(f"{crowded} open hypotheses of persons who already have {per_person} better-ranked ones "
                          f"were not planned (max_hypotheses_per_person = {per_person})")
    limit = int(CONFIG["max_hypotheses"])  # type: ignore[arg-type]
    if len(kept) > limit:
        plan.notes.append(f"{len(kept) - limit} lower-ranked open hypotheses were not planned "
                          f"(max_hypotheses = {limit})")
    position, last_score = 0, None
    for hyp in kept[:limit]:
        if last_score is None or round(hyp.score_db, 1) != last_score:   # equal scores share a rank
            position, last_score = position + 1, round(hyp.score_db, 1)
        window.ranked.append((hyp, position))
    return window


def _select(plan: Plan, rows: Iterable[PlanRow], room: Dict[int, int], person_left: Dict[str, int]) -> List[PlanRow]:
    """Rows best first, keeping per-hypothesis room, the per-person unit cap and one own-record row per person."""
    own_cap = int(CONFIG["own_record_rows_per_person"])  # type: ignore[arg-type]
    per_hyp: Counter = Counter()
    per_person: Counter = Counter()
    own: Counter = Counter()
    out: List[PlanRow] = []
    for row in sorted(rows, key=lambda r: (-r.score, r.entry_number)):
        if row.hypothesis_id is not None and per_hyp[row.hypothesis_id] >= room.get(row.hypothesis_id, 0):
            plan.refuse(REFUSE_HYP_ROWS, f"{row.entry_number} for hypothesis {row.hypothesis_id}")
            continue
        if row.person and per_person[row.person] >= person_left.get(row.person, 0):
            plan.refuse(REFUSE_PERSON_PLAN, f"{row.entry_number} for {_who(plan, row.person)}")
            continue
        own_row = row.link == "own_record" and row.slot != EXPLORE
        if row.person and own_row and own[row.person] >= own_cap:
            plan.refuse(REFUSE_OWN_ONCE, f"{row.entry_number} for {_who(plan, row.person)}")
            continue
        out.append(row)
        if row.hypothesis_id is not None:
            per_hyp[row.hypothesis_id] += 1
        if row.person:
            per_person[row.person] += 1
            own[row.person] += own_row
    return out


def placeholder_window(con: sqlite3.Connection) -> int:
    """How many no-person leads get their discovery unit: max(floor, ratio x expected culprits); 0 stays 0."""
    floor = int(CONFIG["max_placeholder_hypotheses"])  # type: ignore[arg-type]
    if floor <= 0:
        return 0
    ratio = float(CONFIG["placeholders_per_expected_culprit"])  # type: ignore[arg-type]
    return max(floor, math.ceil(ratio * evidence.expected_culprits(con)))


def build(con: sqlite3.Connection, *, budget: Optional[int] = None,
          max_units_per_hypothesis: Optional[int] = None) -> Plan:
    """Compute the full plan. Reads only; nothing is persisted."""
    cap = int(CONFIG["max_units_per_hypothesis"] if max_units_per_hypothesis is None else max_units_per_hypothesis)  # type: ignore[arg-type]
    plan = Plan()
    plan.coverage = coverage_map(con)
    types = entry_types(con)
    plan.unknown_types = {k: v[0] for k, v in types.items() if k not in plan.coverage}
    plan.slot_kinds, plan.notes = slot_kinds(con)
    plan.names = {r[0]: r[1] for r in con.execute("SELECT person_id, name FROM person")}
    w = _world(con, plan.coverage, plan.slot_kinds, plan.notes)
    plan.spent = len(w.held)

    window = _open_hypotheses(con, plan, cap)
    best: Dict[str, PlanRow] = {}
    explore: Dict[str, PlanRow] = {}
    no_kinds: Counter = Counter()
    for hyp, position in window.ranked:
        slot = hyp.next_empty_slot or ""
        if not plan.slot_kinds.get(slot):
            no_kinds[slot] += 1
            continue
        for row in _plan_hypothesis(con, w, plan, hyp, 1.0 / position, window.room[hyp.hypothesis_id], explore):
            old = best.get(row.entry_number)
            if old is None or row.score > old.score:
                best[row.entry_number] = row
    for slot, n in sorted(no_kinds.items()):
        plan.notes.append(f"{n} open hypotheses want {slot} but no document kind is known to carry it: not planned")

    leads = _lead_explorations(con, w, plan, window.ranked, window.room)
    for etype in sorted(plan.unknown_types):   # exploration of never-requested types, bounded per type
        rows = leads.get(etype) or [explore.get(etype) or PlanRow(
            types[etype][1], None, "", "", EXPLORE, (), float(CONFIG["explore_score"]),  # type: ignore[arg-type]
            _reason(EXPLORE, "", "", "", etype), etype, "")]
        for row in rows:
            old = best.get(row.entry_number)
            if row.entry_number not in w.held and (old is None or row.score > old.score):
                best[row.entry_number] = row

    plan.rows = _select(plan, best.values(), window.room, window.person_left)
    if budget is not None:
        left = max(0, budget - plan.spent)
        for row in plan.rows[left:]:
            plan.refuse(f"total budget exceeded ({plan.spent} of {budget} units already spent)", row.entry_number)
        plan.rows = plan.rows[:left]
    return plan


def plan(con: sqlite3.Connection, n: int = 10, *, budget: Optional[int] = None, min_score: float = 0.0,
         max_units_per_hypothesis: Optional[int] = None) -> List[PlanRow]:
    """The top n planned requests, best first."""
    rows = build(con, budget=budget, max_units_per_hypothesis=max_units_per_hypothesis).rows
    return [r for r in rows if r.score >= min_score][:n]


def format_rows(p: Plan, rows: Sequence[PlanRow], min_score: float = 0.0) -> str:
    """Planned rows as text."""
    if not rows:
        return "  (nothing to request)"
    lines = []
    for i, r in enumerate(rows, 1):
        who = f"{p.names.get(r.person, '?')} ({r.person})" if r.person else "-"
        target = f"hypothesis {r.hypothesis_id}: {who}" + (f" x {r.party}" if r.party else "") if r.hypothesis_id else "no hypothesis"
        below = "   [below --min-score: the loop stops before this]" if r.score < min_score else ""
        lines.append(f"{i:>3}. {r.entry_number}  score {r.score:.2f}  wants {r.slot}  type {r.entry_type}"
                     + (f"  link {r.link}" if r.link else "") + below)
        lines.append(f"     {target}")
        if r.kinds_expected:
            lines.append(f"     expects: {', '.join(r.kinds_expected)}")
        lines.append(f"     {r.reason}")
    return "\n".join(lines)


def format_plan(p: Plan, n: int, min_score: float = 0.0) -> str:
    """Coverage map, plan, refusals and notes as text."""
    lines = [format_coverage(p.coverage, p.unknown_types), "",
             "WANTED KINDS PER SLOT (from label keywords in SLOT_LABEL_HINTS)"]
    for slot in SLOT_LABEL_HINTS:
        kinds = p.slot_kinds.get(slot, {})
        lines.append(f"  {slot}: " + ("any document" if SLOT_LABEL_HINTS[slot] == ["*"]
                                       else f"{len(kinds)} kinds: {', '.join(sorted(kinds)) or '-'}"))
    lines += ["", f"PLAN (top {n} of {len(p.rows)}; {p.spent} units already spent)", format_rows(p, p.rows[:n], min_score)]
    if p.refusals:
        lines += ["", "REFUSED"]
        for reason, count in sorted(p.refusals.items()):
            shown = p.examples.get(reason)
            lines.append(f"  {count:>5} x {reason}" + (f": e.g. {'; '.join(shown)}" if shown else ""))
    if p.notes:
        lines += ["", "NOTES"] + [f"  - {note}" for note in p.notes]
    return "\n".join(lines)


# ---------------------------------------------------------------------------- 6. execution
def _live_request(dataset: str, entry: str) -> Tuple[dict, bool]:
    """The single place that reaches the network. Imported here so plan-only runs cannot call it."""
    from engine import cortea_client
    return cortea_client.pbc(dataset, entry)


def _refresh(con: sqlite3.Connection, dataset: str) -> None:
    """Parse new documents and run the document detectors, when those modules exist."""
    con.commit()
    try:
        docparse = importlib.import_module("engine.docparse")
    except ImportError as exc:
        print(f"  engine.docparse not importable ({exc}): new documents were NOT parsed")
    else:
        stats = docparse.load(con, db.ROOT / "data" / dataset / docparse.PBC_DIR)
        print(f"  docparse: {stats.get('documents')} documents, {stats.get('fields')} fields in the cache")
    try:
        detect = importlib.import_module("engine.detect_docs")
    except ImportError as exc:
        print(f"  engine.detect_docs not importable ({exc}): no document evidence was added")
        return
    for name, args in (("run", (con,)), ("detect", (con,)), ("main", ([dataset],))):
        fn = getattr(detect, name, None)
        if callable(fn):
            fn(*args)
            return
    print("  engine.detect_docs has no run(con), detect(con) or main(argv): no document evidence was added")


def record_misses(con: sqlite3.Connection) -> int:
    """Decay leads whose requests found nothing: returns the number of evidence rows written.

    For every logged request whose entry now has documents held and whose hypothesis still has its
    expected slot (S1..S5) empty, write one `miss_kind` row (weight `miss_weight_db`, slot none, source
    free, group miss:<entry>). Idempotent: the group key makes a repeat a no-op. Safe to run after
    manual requests; it never touches the network.
    """
    kind, weight = str(CONFIG["miss_kind"]), float(CONFIG["miss_weight_db"])  # type: ignore[arg-type]
    slots = tuple(evidence.SLOTS)
    rows = con.execute(
        f"SELECT r.entry_number, r.hypothesis_id, r.expected_slot FROM request_log r "
        f"WHERE r.hypothesis_id IS NOT NULL AND r.expected_slot IN ({','.join('?' * len(slots))}) "
        f"AND EXISTS (SELECT 1 FROM entry_document ed WHERE ed.entry_number = r.entry_number) "
        f"ORDER BY r.requested_at, r.entry_number", slots).fetchall()
    replays: Dict[int, evidence.Replay] = {}
    written = 0
    for entry, hid, slot in rows:
        if hid not in replays:
            try:
                replays[hid] = evidence.replay(con, hid)
            except KeyError:   # the hypothesis was deleted: nothing to decay
                continue
        if replays[hid].slots[slot].filled:
            continue
        written += evidence.add_evidence(con, hid, kind, f"miss:{entry}", slot="none", weight_db=weight,
                                         source="free", entry_number=entry,
                                         note=REASONS["miss"].format(entry=entry, slot=slot))
    return written


def execute(con: sqlite3.Connection, dataset: str, n: int, *, live: bool = False, budget: Optional[int] = None,
            min_score: Optional[float] = None, max_units_per_hypothesis: Optional[int] = None,
            request_fn: Optional[Callable[[str, str], Tuple[dict, bool]]] = None,
            refresh_fn: Optional[Callable[[sqlite3.Connection, str], None]] = None) -> List[PlanRow]:
    """Request the best planned entry, learn from it, re-plan; up to n times. Returns the rows requested.

    Without live=True nothing is requested or written: it prints what it would request.
    """
    floor = float(CONFIG["default_min_score"]) if min_score is None else min_score  # type: ignore[arg-type]
    done: List[PlanRow] = []
    if not live:
        p = build(con, budget=budget, max_units_per_hypothesis=max_units_per_hypothesis)
        rows = [r for r in p.rows if r.score >= floor][:n]
        print(f"REFUSED: --execute needs --live. Nothing was requested. It would request first "
              f"(then re-plan after each answer):")
        print(format_rows(p, rows[:1]))
        if len(rows) > 1:
            print(f"and, if nothing changed, next: {', '.join(r.entry_number for r in rows[1:])}")
        return done
    request = request_fn or _live_request
    refresh = refresh_fn or _refresh
    for step in range(1, n + 1):
        p = build(con, budget=budget, max_units_per_hypothesis=max_units_per_hypothesis)
        if not p.rows:
            why = [r for r in p.refusals if r.startswith("total budget")]
            print(f"STOP: {why[0] if why else 'nothing left to request'}")
            break
        row = p.rows[0]
        if row.score < floor:
            print(f"STOP: best candidate {row.entry_number} scores {row.score:.2f}, below --min-score {floor:g}")
            break
        print(f"REQUEST {step}/{n}:")
        print(format_rows(p, [row]))
        try:
            response, fresh = request(dataset, row.entry_number)
        except (Exception, SystemExit) as exc:   # the client exits on a missing token or exhausted retries
            print(f"STOP: request failed, nothing logged: {exc}")
            break
        status = response.get("_http_status", 200)
        note = "" if status == 200 else f" [HTTP {status} {response.get('code', '')} {response.get('reason', '')}]"
        con.execute("INSERT OR IGNORE INTO request_log (entry_number, hypothesis_id, reason, expected_slot) VALUES (?,?,?,?)",
                    (row.entry_number, row.hypothesis_id, row.reason + note, row.slot))
        con.commit()
        done.append(row)
        print(f"  {'requested' if fresh else 'served from the cache (no unit)'}: "
              f"{len(response.get('documents', []))} documents{note}")
        try:
            refresh(con, dataset)
            misses = record_misses(con)
        except Exception as exc:
            print(f"STOP: could not parse or detect after the request, so the next request would be blind: {exc}")
            break
        if misses:
            print(f"  {misses} logged requests left their expected slot empty: {CONFIG['miss_kind']} "
                  f"({CONFIG['miss_weight_db']:+g} dB each)")
    print(f"{len(done)} entries requested this run: {', '.join(r.entry_number for r in done) or '-'}")
    return done


# ---------------------------------------------------------------------------- CLI
def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m engine.planner", description=__doc__,
                                     formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("dataset", help="folder under data/, e.g. practice")
    parser.add_argument("--top", type=int, default=10, help="rows of the plan to print (default 10)")
    parser.add_argument("--execute", type=int, metavar="N", help="request the top N entries, one at a time")
    parser.add_argument("--live", action="store_true", help="required with --execute to really spend units")
    parser.add_argument("--budget", type=int, help="total units allowed, counting every entry already requested or held")
    parser.add_argument("--min-score", type=float, default=float(CONFIG["default_min_score"]),  # type: ignore[arg-type]
                        help="stop when the best candidate scores below this")
    parser.add_argument("--max-units", type=int, help="units per hypothesis (human override of the default 4)")
    parser.add_argument("--record-misses", action="store_true",
                        help="first write request_found_nothing rows for logged requests that left their slot empty")
    args = parser.parse_args(argv)
    if not db.db_path(args.dataset).exists():
        print(f"no database at {db.db_path(args.dataset)}: run the loader first", file=sys.stderr)
        return 1
    con = db.connect(args.dataset)
    try:
        if args.record_misses:
            print(f"record_misses: {record_misses(con)} new {CONFIG['miss_kind']} rows")
        if args.execute is not None:
            execute(con, args.dataset, args.execute, live=args.live, budget=args.budget, min_score=args.min_score,
                    max_units_per_hypothesis=args.max_units)
        else:
            p = build(con, budget=args.budget, max_units_per_hypothesis=args.max_units)
            print(format_plan(p, args.top, args.min_score))
        return 0
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
