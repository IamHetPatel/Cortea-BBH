"""Request planner and investigation loop (docs/33_engine_confidence.md section 8).

What it does, in order:
1. COVERAGE MAP, learned: for each entry type (memo_kind), which document kinds a request
   returned and how often. Recomputed on every run from entry_document + document + entry.
2. NEED: each open hypothesis (evidence.rank order) names its first empty proof slot; the slot
   maps to label keywords (CONFIG), and the keywords to document kinds through doc_field.
3. CANDIDATES: unheld entries linked to the hypothesis (its evidence entries, the person's own
   records, the same party, entries the person prepared or approved).
   score = 1/rank of the hypothesis x wanted kinds the entry type returns x novelty x link fit.
4. REFUSALS, each with a printed reason: already requested or held; covered by a sibling entry
   (learned from invoice_payment and shared references plus the coverage map); unit cap per
   hypothesis; total budget.
5. EXECUTION: only `--execute N --live` calls the network, one entry at a time, re-planning
   after every request.

The planner never writes evidence. It writes request_log, and only under --live.
Standard library only.

Run:  python3 -m engine.planner <dataset> --top 10            plan only, writes nothing
      python3 -m engine.planner <dataset> --execute 3          refuses, prints what it would request
      python3 -m engine.planner <dataset> --execute 3 --live   spends up to 3 units
"""
from __future__ import annotations

import argparse
import importlib
import sqlite3
import sys
from collections import Counter
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Set, Tuple

from engine import acts, db, evidence

# =====================================================================================
# CONFIG: every tunable lives here. Nothing below this block names a company, a person,
# a supplier, an amount, an entry number or a document kind.
# =====================================================================================
CONFIG: Dict[str, object] = {
    "max_units_per_hypothesis": 4,   # requests logged against one hypothesis before the planner refuses more
    "plan_rows_per_hypothesis": 2,   # at most this many rows of one plan come from one hypothesis
    "max_hypotheses": 50,            # only the top N open hypotheses are planned (the rest are counted, printed)
    "min_share": 0.5,                # an entry type "returns" a kind when at least this share of its requests did
    "explore_score": 0.05,           # one exploratory request per never-requested entry type: low but non-zero
    "explore_linked_score": 0.10,    # same, when the exploratory entry is also linked to an open hypothesis
    "default_min_score": 0.2,        # stop rule: the loop ends when the best candidate scores below this
    "max_siblings": 8,               # a shared (party, reference) group larger than this is not a sibling group
    "novelty_new": 1.0,              # the entry names a party or employee whose records we do not hold
    "novelty_own_paper": 0.6,        # the entry names neither: it brings only its own paperwork
    "novelty_held": 0.4,             # we already hold records of every party and employee it names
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
}
NO_PARTY = "the other side of the entries"   # used in a reason when the hypothesis has no party
EXPLORE = "explore"                          # slot name of an exploratory row
STOPPED = frozenset({"accusable", "vetoed", "accused", "dropped"})   # stop rule: no more requests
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
@dataclass
class _World:
    """Everything a plan reads once."""
    coverage: Dict[str, Coverage]
    kinds_for: Dict[str, Dict[str, List[str]]]
    held: Set[str]                  # entries already requested or held
    held_parties: Set[str]
    held_people: Set[str]
    siblings: Dict[str, Dict[str, str]]   # entry -> {entry paired with it in invoice_payment: that entry's type}


_ENTRY_COLS = "entry_number, memo_kind, source, party_name, ref, employee_id, preparer_id, approver_id, amount"


def _world(con: sqlite3.Connection, coverage: Dict[str, Coverage], kinds_for: Dict[str, Dict[str, List[str]]]) -> _World:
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
    return _World(coverage, kinds_for, held, parties, people, siblings)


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
    """(expected number of wanted kinds, their names) for a slot and an entry type with known coverage."""
    cov = w.coverage[entry_type]
    kinds = sorted((k for k in cov.returns() if k in w.kinds_for.get(slot, {})), key=lambda k: (-cov.share(k), k))
    return sum(cov.share(k) for k in kinds), tuple(kinds)


def _covering_sibling(con: sqlite3.Connection, w: _World, row: tuple, deep: bool) -> Optional[Tuple[str, str]]:
    """(sibling entry, its type) when the sibling's type returns every kind this entry's type does, and more.

    Siblings are entries paired in invoice_payment; with deep=True also entries of another type
    sharing party and reference (one indexed query, so only done for the best candidates).
    """
    mine_type = type_key(row[1], row[2])
    mine = w.coverage.get(mine_type)
    if mine is None or not mine.kinds:
        return None
    found = dict(w.siblings.get(row[0], {}))
    if deep and row[3] and row[4]:
        limit = int(CONFIG["max_siblings"])  # type: ignore[arg-type]
        same_ref = con.execute("SELECT entry_number, memo_kind, source FROM entry WHERE party_name = ? AND ref = ? LIMIT ?",
                               (row[3], row[4], limit + 2)).fetchall()
        if len(same_ref) <= limit + 1:
            found.update({r[0]: type_key(r[1], r[2]) for r in same_ref})
    found.pop(row[0], None)
    for sibling in sorted(found, key=lambda e: (e not in w.held, e)):   # a held sibling first
        theirs = w.coverage.get(found[sibling])
        if found[sibling] != mine_type and theirs is not None and set(mine.kinds) < theirs.returns():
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


def _reason(slot: str, link: str, person: str, party: str, entry_type: str, instead_of: str = "") -> str:
    template = REASONS["S2_own"] if slot == "S2" and link == "own_record" else REASONS[slot]
    text = template.format(person=person, party=party or NO_PARTY, type=entry_type)
    return text + (f" Requested instead of {instead_of}, whose documents it also returns." if instead_of else "")


def _plan_hypothesis(con: sqlite3.Connection, w: _World, plan: Plan, hyp: evidence.Replay, rank_factor: float,
                     room: int, explore: Dict[str, PlanRow]) -> List[PlanRow]:
    """Best rows for one open hypothesis; refusals are recorded on the plan."""
    slot = hyp.next_empty_slot or ""
    who = f"{plan.names.get(hyp.person_id, '?')} ({hyp.person_id})"
    cited = {r[0] for r in con.execute(
        "SELECT DISTINCT entry_number FROM evidence WHERE hypothesis_id = ? AND entry_number IS NOT NULL",
        (hyp.hypothesis_id,))}
    where = ["preparer_id = ?", "approver_id = ?", "employee_id = ?"]
    args: List[object] = [hyp.person_id] * 3
    if hyp.party:
        where.append("party_name = ?")
        args.append(hyp.party)
    rows = {r[0]: tuple(r) for r in con.execute(f"SELECT {_ENTRY_COLS} FROM entry WHERE " + " OR ".join(where), args)}
    for entry in cited - set(rows):
        r = con.execute(f"SELECT {_ENTRY_COLS} FROM entry WHERE entry_number = ?", (entry,)).fetchone()
        if r is not None:
            rows[entry] = tuple(r)

    scored: Dict[str, Tuple[float, float, str, tuple, str, float, str]] = {}   # entry -> (-score, -amount, entry, row, link, fit, replaces)
    unfit = 0
    for entry, row in rows.items():
        fit, link = _best_link(slot, _links(row, hyp.person_id, hyp.act, hyp.party, cited))
        if fit <= 0:
            continue
        if entry in w.held:
            plan.refuse("already requested or held", entry)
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
    for _, _, entry, row, link, fit, instead in sorted(scored.values(), key=lambda s: s[:3]):
        if len(out) >= room:
            break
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
                             _reason(slot, link, who, hyp.party, etype, instead), etype, link)
        planned += [x.casefold() if i == 3 else x for i, x in ((3, row[3]), (5, row[5])) if x]
    return list(out.values())


# ---------------------------------------------------------------------------- 4 and 5. the plan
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
    w = _world(con, plan.coverage, plan.slot_kinds)
    plan.spent = len(w.held)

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
    limit = int(CONFIG["max_hypotheses"])  # type: ignore[arg-type]
    if len(open_hyps) > limit:
        plan.notes.append(f"{len(open_hyps) - limit} lower-ranked open hypotheses were not planned "
                          f"(max_hypotheses = {limit})")
    units = dict(con.execute("SELECT hypothesis_id, COUNT(*) FROM request_log WHERE hypothesis_id IS NOT NULL GROUP BY 1"))
    per_plan = int(CONFIG["plan_rows_per_hypothesis"])  # type: ignore[arg-type]

    best: Dict[str, PlanRow] = {}
    explore: Dict[str, PlanRow] = {}
    no_kinds: Counter = Counter()
    position, last_score = 0, None
    for hyp in open_hyps[:limit]:
        if last_score is None or round(hyp.score_db, 1) != last_score:   # equal scores share a rank
            position, last_score = position + 1, round(hyp.score_db, 1)
        slot = hyp.next_empty_slot or ""
        if not plan.slot_kinds.get(slot):
            no_kinds[slot] += 1
            continue
        used = int(units.get(hyp.hypothesis_id, 0))
        if used >= cap:
            plan.refuse("unit cap reached for the hypothesis",
                        f"hypothesis {hyp.hypothesis_id} has {used} of {cap} units spent")
            continue
        for row in _plan_hypothesis(con, w, plan, hyp, 1.0 / position, min(per_plan, cap - used), explore):
            old = best.get(row.entry_number)
            if old is None or row.score > old.score:
                best[row.entry_number] = row
    for slot, n in sorted(no_kinds.items()):
        plan.notes.append(f"{n} open hypotheses want {slot} but no document kind is known to carry it: not planned")

    for etype in sorted(plan.unknown_types):   # one exploratory request per never-requested type
        row = explore.get(etype) or PlanRow(types[etype][1], None, "", "", EXPLORE, (),
                                            float(CONFIG["explore_score"]),  # type: ignore[arg-type]
                                            _reason(EXPLORE, "", "", "", etype), etype, "")
        if row.entry_number not in best and row.entry_number not in w.held:
            best[row.entry_number] = row

    plan.rows = sorted(best.values(), key=lambda r: (-r.score, r.entry_number))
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
        except Exception as exc:
            print(f"STOP: could not parse or detect after the request, so the next request would be blind: {exc}")
            break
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
    args = parser.parse_args(argv)
    if not db.db_path(args.dataset).exists():
        print(f"no database at {db.db_path(args.dataset)}: run the loader first", file=sys.stderr)
        return 1
    con = db.connect(args.dataset)
    try:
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
