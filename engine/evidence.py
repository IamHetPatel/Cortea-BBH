"""Evidence store and replay: priority score (decibans) and proof slots S1..S5.

Implements docs/33_engine_confidence.md sections 3 to 6. Scores and slots are never
stored: `replay` recomputes them from the append-only `evidence` table.

What one evidence row is (detectors must follow this, the caps depend on it):
- A free-data PATTERN (for example ten wires to one payee) is ONE evidence row whose
  group_key names the pattern (for example "free:wires:<payee>"), never one row per entry.
  Written this way it counts its weight once, as in docs/33 section 7. If a detector does
  write one row per entry, the repeat cap still limits the kind to repeat_cap_factor x its
  single weight, which is twice the section 7 figure.
- A per-entry document fact (one field of one held document) is its own row. Facts that
  are the same event seen twice share a group_key and count once per sign: the largest
  incriminating and the most exculpating fact of a group both count.
- A slot claim (S1..S3, S5) only holds when its document is in the `document` table; S5
  also needs source='doc' and its (entry_number, document_id) pair in `entry_document`.
  An ignored claim is kept as a row, shown with its reason, and counted in the CLI summary.
Standard library only, no network. Run: python3 -m engine.evidence <dataset> [--explain ID]
"""
from __future__ import annotations

import argparse
import math
import pathlib
import sqlite3
import sys
from dataclasses import dataclass, field
from typing import Dict, FrozenSet, Iterable, List, NamedTuple, Optional, Sequence, Tuple

from engine import db

# =====================================================================================
# CONFIG: every tunable lives here. Nothing below this block names a company, a person,
# a supplier, an amount or an entry number.
# =====================================================================================
CONFIG: Dict[str, object] = {
    "default_culprits": 6,                               # used when the dataset is not listed below
    "culprits_by_dataset": {"practice": 6, "final": 20},  # expected culprit count per dataset folder
    "repeat_cap_factor": 2.0,     # one kind across many groups counts at most this x its single weight
    "role_bound_cap_db": 3.0,     # total positive free-data evidence of role-bound kinds per hypothesis
    "slots_need_document": True,  # S1..S3 need source='doc' and a document_id held in the document table
    "s5_implicit": False,         # True: any doc row whose (entry, document) pair is held also fills S5
}

# Fixed weight per evidence kind, in decibans. Weak +3, medium +5, strong +7, exculpating -3..-8.
# Detectors may use these names or pass weight_db explicitly; an unknown kind with no weight raises.
WEIGHTS: Dict[str, float] = {
    # generic tiers
    "weak": 3, "medium": 5, "strong": 7,
    "exculpating_weak": -3, "exculpating_medium": -5, "exculpating_strong": -8,
    # S1 actor: a document names the person doing a non-routine act
    "dup_check_override": 7, "approval_override_self": 7, "billing_release_override": 7,
    "change_history_actor": 7, "beneficiary_keyed_manually": 5, "payment_account_entered_by": 5,
    "accepted_without_stores_log": 5, "supplier_onboarded_by": 3, "rare_actor": 5,
    # S2 benefit or control
    "account_holder_match": 7, "address_match": 7, "registry_owner_match": 7, "incentive_payout_link": 5,
    # S3 contradiction or bypassed control
    "stores_log_empty": 5, "receipt_total_mismatch": 5, "shipped_after_invoiced": 5,
    "paid_account_not_master": 7, "missing_third_party_doc": 3,
    # free-data patterns
    "self_approved_non_supplier_wire": 7, "double_paid_invoice": 5, "expense_pattern": 3,
    "manual_sales_invoice": 3, "preparer_on_entries": 3, "approver_on_entries": 3,
    "keyed_duplicate_invoice": 3,
    # exculpating facts that are not vetoes
    "delegation_exists": -3, "within_approval_limit": -3, "peer_pattern_common": -5,
    # bookkeeping rows: no weight, they only fill slots
    "innocence_checked": 0, "citation": 0,
    # vetoes block, they do not subtract
    "veto_interest_declared": 0, "veto_duplicate_reversed": 0, "veto_delegation_covers": 0,
    "veto_flag_not_shown": 0, "veto_documented_bank_change": 0, "veto_paid_supplier_own_account": 0,
}

# Free-data kinds a person collects simply by doing their job (keying every invoice, approving every payment).
ROLE_BOUND_KINDS = frozenset({"preparer_on_entries", "approver_on_entries", "keyed_duplicate_invoice"})

INNOCENCE_KIND = "innocence_checked"   # the only kind that fills S4
PENDING_KIND = "innocence_pending"     # a veto check is waiting for a document: an older S4 no longer holds
CITATION_KIND = "citation"             # default kind of an explicit S5 row
SLOTS: Sequence[str] = ("S1", "S2", "S3", "S4", "S5")
VALID_SLOTS = frozenset(SLOTS) | {"veto", "none"}
VALID_SOURCES = frozenset({"free", "doc"})
VALID_VERDICTS = frozenset({"did_their_job", "cleared", "open"})
FINAL_STATUSES = frozenset({"accused", "dropped"})   # stored statuses a replay never overwrites
# =====================================================================================


class BreakdownRow(NamedTuple):
    """One evidence row as counted by the replay."""
    evidence_id: int
    kind: str
    counted_db: float
    reason: Optional[str]   # why counted_db differs from weight_db, or why a slot claim was ignored
    weight_db: float
    slot: str


@dataclass
class SlotState:
    """One proof slot: filled or not, and the evidence ids that fill it."""
    filled: bool = False
    evidence_ids: List[int] = field(default_factory=list)


@dataclass
class Replay:
    """Result of replaying one hypothesis' evidence."""
    hypothesis_id: int
    person_id: str
    act: str
    party: str
    prior_db: float
    score_db: float
    probability: float
    slots: Dict[str, SlotState]
    vetoes: List[int]
    status: str                      # vetoed | accusable | open (computed, not stored)
    next_empty_slot: Optional[str]
    breakdown: List[BreakdownRow]
    stored_status: str = "open"      # hypothesis.status as stored (may be accused / dropped)


# ---------------------------------------------------------------------------- writes
def get_or_create_hypothesis(con: sqlite3.Connection, person_id: str, act: str, party: str = "") -> int:
    """Return the id of the (person, act, party) hypothesis, creating it if needed."""
    party = party or ""
    con.execute("INSERT OR IGNORE INTO hypothesis (person_id, act, party) VALUES (?, ?, ?)",
                (person_id, act, party))
    row = con.execute("SELECT id FROM hypothesis WHERE person_id = ? AND act = ? AND party = ?",
                      (person_id, act, party)).fetchone()
    con.commit()
    return int(row[0])


def _resolve_weight(kind: str, weight_db: Optional[float]) -> float:
    """Explicit weight, else the configured weight for the kind, else raise."""
    if weight_db is not None:
        return float(weight_db)
    if kind not in WEIGHTS:
        raise ValueError(f"unknown evidence kind {kind!r}: add it to WEIGHTS or pass weight_db")
    return float(WEIGHTS[kind])


def add_evidence(con: sqlite3.Connection, hypothesis_id: int, kind: str, group_key: str, *,
                 slot: str = "none", weight_db: Optional[float] = None,
                 entry_number: Optional[str] = None, document_id: Optional[str] = None,
                 field_label: Optional[str] = None, field_value: Optional[str] = None,
                 source: str = "doc", note: Optional[str] = None) -> bool:
    """Append one evidence row; False when (hypothesis, kind, group_key) already exists."""
    if slot not in VALID_SLOTS:
        raise ValueError(f"invalid slot {slot!r}")
    if source not in VALID_SOURCES:
        raise ValueError(f"invalid source {source!r}")
    if not group_key:
        raise ValueError("group_key is required")
    weight = 0.0 if slot == "veto" else _resolve_weight(kind, weight_db)   # a veto blocks, it never adds
    cur = con.execute(
        "INSERT OR IGNORE INTO evidence (hypothesis_id, kind, slot, weight_db, group_key, entry_number,"
        " document_id, field_label, field_value, source, note) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (hypothesis_id, kind, slot, weight, group_key, entry_number, document_id,
         field_label, field_value, source, note))
    con.commit()
    return cur.rowcount == 1


def add_veto(con: sqlite3.Connection, hypothesis_id: int, kind: str, group_key: str, *,
             entry_number: Optional[str] = None, document_id: Optional[str] = None,
             field_label: Optional[str] = None, field_value: Optional[str] = None,
             source: str = "doc", note: Optional[str] = None) -> bool:
    """Append a veto (an innocent explanation that blocks); it carries no weight."""
    return add_evidence(con, hypothesis_id, kind, group_key, slot="veto", weight_db=0.0,
                        entry_number=entry_number, document_id=document_id, field_label=field_label,
                        field_value=field_value, source=source, note=note)


def add_innocence_checked(con: sqlite3.Connection, hypothesis_id: int, group_key: str = "all_vetoes", *,
                          source: str = "doc", note: Optional[str] = None) -> bool:
    """Record that every veto was tested and none applies (the only way to fill S4)."""
    return add_evidence(con, hypothesis_id, INNOCENCE_KIND, group_key, slot="S4", weight_db=0.0,
                        source=source, note=note)


def add_citation(con: sqlite3.Connection, hypothesis_id: int, entry_number: str, document_id: str, *,
                 note: Optional[str] = None) -> bool:
    """Record that a cited entry is covered by a document we hold (fills S5)."""
    return add_evidence(con, hypothesis_id, CITATION_KIND, f"cite:{entry_number}:{document_id}",
                        slot="S5", weight_db=0.0, entry_number=entry_number, document_id=document_id,
                        source="doc", note=note)


def set_role_record(con: sqlite3.Connection, hypothesis_id: int, person_id: str, role_on_case: str,
                    verdict: str, reason: Optional[str] = None) -> None:
    """Insert or replace the verdict for another person who appears on the case."""
    if verdict not in VALID_VERDICTS:
        raise ValueError(f"invalid verdict {verdict!r}")
    con.execute("INSERT OR REPLACE INTO role_record (hypothesis_id, person_id, role_on_case, verdict, reason)"
                " VALUES (?,?,?,?,?)", (hypothesis_id, person_id, role_on_case, verdict, reason))
    con.commit()


def role_records(con: sqlite3.Connection, hypothesis_id: int) -> List[tuple]:
    """Return (person_id, role_on_case, verdict, reason) rows for a hypothesis."""
    return [tuple(r) for r in con.execute(
        "SELECT person_id, role_on_case, verdict, reason FROM role_record WHERE hypothesis_id = ?"
        " ORDER BY person_id, role_on_case", (hypothesis_id,))]


# ---------------------------------------------------------------------------- prior
def _dataset_of(con: sqlite3.Connection) -> Optional[str]:
    """Dataset name from the database file path (data/<dataset>/engine.sqlite), or None."""
    for row in con.execute("PRAGMA database_list"):
        if row[1] == "main" and row[2]:
            return pathlib.Path(row[2]).parent.name
    return None


def expected_culprits(con: sqlite3.Connection) -> int:
    """Configured expected culprit count for this connection's dataset."""
    by_dataset: Dict[str, int] = CONFIG["culprits_by_dataset"]  # type: ignore[assignment]
    return int(by_dataset.get(_dataset_of(con) or "", CONFIG["default_culprits"]))


def to_probability(score_db: float) -> float:
    """P = 1 / (1 + 10^(-dB/10))."""
    return 1.0 / (1.0 + 10.0 ** (-score_db / 10.0))


def prior_db(con: sqlite3.Connection, culprits: Optional[int] = None) -> float:
    """Prior log-odds in decibans from expected culprits / number of persons."""
    n_culprits = expected_culprits(con) if culprits is None else int(culprits)
    n_persons = int(con.execute("SELECT COUNT(*) FROM person").fetchone()[0])
    if n_persons <= 0:
        raise ValueError("person table is empty: load the company records before replaying")
    if not 0 < n_culprits < n_persons:
        raise ValueError(f"expected culprits {n_culprits} must be between 1 and {n_persons - 1}")
    return 10.0 * math.log10(n_culprits / (n_persons - n_culprits))


# ---------------------------------------------------------------------------- replay
_EVIDENCE_COLS = ("id, hypothesis_id, kind, slot, weight_db, group_key, entry_number, document_id,"
                  " field_label, field_value, source, note")


def _single_weight(kind: str, rows: Iterable[tuple]) -> float:
    """Abs single weight of a kind: the larger of the configured one and the largest seen."""
    configured = abs(float(WEIGHTS.get(kind) or 0.0))
    return max(configured, max((abs(r[4]) for r in rows), default=0.0))


def _take(amount: float, room: float) -> float:
    """Part of `amount` that still fits in the remaining `room` (both magnitudes)."""
    return max(0.0, min(amount, room))


def _apply_group_and_repeat_cap(rows: Sequence[tuple], counted: Dict[int, float], reason: Dict[int, str]) -> None:
    """Rules 1 and 2 together, so a row capped to 0 cannot also silence its group.

    Rule 1: rows sharing a group_key are one event; one row counts per (group_key, sign).
    Rule 2: one kind across many groups counts at most repeat_cap_factor x its single weight.
    Groups are taken in order of their first row; in each, the row that still counts most wins.
    """
    factor = float(CONFIG["repeat_cap_factor"])  # type: ignore[arg-type]
    by_kind: Dict[str, List[tuple]] = {}
    events: Dict[Tuple[str, int], List[tuple]] = {}
    for r in rows:
        by_kind.setdefault(r[2], []).append(r)
        if counted[r[0]]:
            events.setdefault((r[5], 1 if counted[r[0]] > 0 else -1), []).append(r)
    cap = {kind: factor * _single_weight(kind, kind_rows) for kind, kind_rows in by_kind.items()}
    used: Dict[Tuple[str, int], float] = {}
    for (group, sign), members in events.items():
        kept = {r[0]: _take(abs(counted[r[0]]), cap[r[2]] - used.get((r[2], sign), 0.0)) for r in members}
        best = max(members, key=lambda r: (kept[r[0]], abs(counted[r[0]]), -r[0]))
        for r in members:
            if r[0] == best[0]:
                continue
            counted[r[0]] = 0.0
            reason[r[0]] = f"same event as evidence {best[0]} (group {group})"
        used[(best[2], sign)] = used.get((best[2], sign), 0.0) + kept[best[0]]
        if kept[best[0]] < abs(counted[best[0]]):
            counted[best[0]] = sign * kept[best[0]]
            reason[best[0]] = f"repeat cap: {best[2]} counts at most {sign * cap[best[2]]:+g} dB in total"


def _apply_role_bound_cap(rows: Sequence[tuple], counted: Dict[int, float], reason: Dict[int, str]) -> None:
    """Rule 3: positive free-data evidence of role-bound kinds sums to at most the cap."""
    cap = float(CONFIG["role_bound_cap_db"])  # type: ignore[arg-type]
    used = 0.0
    for r in rows:
        value = counted[r[0]]
        if r[10] != "free" or r[2] not in ROLE_BOUND_KINDS or value <= 0:
            continue
        kept = _take(value, cap - used)
        used += kept
        if kept < value:
            counted[r[0]] = kept
            reason[r[0]] = f"role-bound cap: free evidence from the person's routine role is capped at +{cap:g} dB"


Held = Tuple[FrozenSet[str], FrozenSet[Tuple[str, str]]]   # (document ids held, (entry_number, document_id) links)
SLOT_IGNORED = "claim ignored"   # marker in a breakdown reason; the CLI counts it


def _held(con: sqlite3.Connection) -> Held:
    """Documents we hold and the entries they cover, from `document` and `entry_document`."""
    docs = frozenset(r[0] for r in con.execute("SELECT document_id FROM document"))
    pairs = frozenset((r[0], r[1]) for r in con.execute("SELECT entry_number, document_id FROM entry_document"))
    return docs, pairs


def _s5_covered(r: tuple, held: Held) -> Optional[str]:
    """None when the row cites an entry covered by a held document, else why not."""
    if r[10] != "doc" or not r[7] or not r[6]:
        return "needs source='doc', a document_id and an entry_number"
    if r[7] not in held[0]:
        return f"document {r[7]} is not held (no row in document)"
    if (r[6], r[7]) not in held[1]:
        return f"entry {r[6]} is not linked to document {r[7]} in entry_document"
    return None


def _slot_claim(r: tuple, held: Held) -> Tuple[Optional[str], Optional[str]]:
    """(slot this row validly fills or None, why a claim was ignored or None)."""
    kind, slot = r[2], r[3]
    if kind == INNOCENCE_KIND and slot != "S4":
        return None, f"kind {INNOCENCE_KIND} fills S4 only when its slot is 'S4'"
    if slot not in SLOTS:
        return None, None
    if slot == "S4":
        return ("S4", None) if kind == INNOCENCE_KIND else (None, f"only kind {INNOCENCE_KIND} fills S4")
    if slot == "S5":
        why = _s5_covered(r, held)
        return (None, why) if why else ("S5", None)
    if slot == "S1" and kind in ROLE_BOUND_KINDS:
        return None, "a role-bound kind (ledger preparer or approver) never fills S1"
    if CONFIG["slots_need_document"]:
        if r[10] != "doc" or not r[7]:
            return None, "needs source='doc' and a document_id"
        if r[7] not in held[0]:
            return None, f"document {r[7]} is not held (no row in document)"
    return slot, None


def _implicit_s5(r: tuple, held: Held) -> bool:
    """Optional rule: a doc row citing an entry covered by a held document also fills S5."""
    return bool(CONFIG["s5_implicit"]) and r[3] != "veto" and _s5_covered(r, held) is None


def _fill_slots(rows: Sequence[tuple], reason: Dict[int, str], held: Held) -> Dict[str, SlotState]:
    """Fill S1..S5 from valid slot claims; repetition and weight play no part."""
    slots = {s: SlotState() for s in SLOTS}
    for r in rows:
        claim, why = _slot_claim(r, held)
        if claim:
            slots[claim].evidence_ids.append(r[0])
        elif why:
            text = f"slot {r[3]} {SLOT_IGNORED}: {why}"
            reason[r[0]] = f"{reason[r[0]]}; {text}" if r[0] in reason else text
        if _implicit_s5(r, held) and r[0] not in slots["S5"].evidence_ids:
            slots["S5"].evidence_ids.append(r[0])
    for state in slots.values():
        state.filled = bool(state.evidence_ids)
    return slots


def _status(slots: Dict[str, SlotState], vetoes: Sequence[int], is_person: bool = True) -> str:
    """vetoed if any veto, accusable only with all five slots filled and a real person, else open."""
    if vetoes:
        return "vetoed"
    return "accusable" if is_person and all(slots[s].filled for s in SLOTS) else "open"


def _ignore(slots: Dict[str, SlotState], slot: str, keep: Sequence[int], reason: Dict[int, str], why: str) -> None:
    """Keep only `keep` of a slot's evidence ids; the others get `why` as an ignored-claim reason."""
    for eid in slots[slot].evidence_ids:
        if eid not in keep:
            text = f"slot {slot} {SLOT_IGNORED}: {why}"
            reason[eid] = f"{reason[eid]}; {text}" if eid in reason else text
    slots[slot] = SlotState(bool(keep), list(keep))


def _connect_benefit(hyp: tuple, rows: Sequence[tuple], slots: Dict[str, SlotState], reason: Dict[int, str],
                     held: Held) -> None:
    """With no counterparty, S2 counts only on an entry that also carries an S1 act (or a document of it).

    A hypothesis with a counterparty is tied together by that party. Without one (payroll, expenses), facts from
    three different employees' entries would otherwise add up to one accusable case.
    """
    if hyp[3] or not slots["S2"].filled:
        return
    by_id = {r[0]: r for r in rows}
    acts = {by_id[i][6] for i in slots["S1"].evidence_ids if by_id[i][6]}
    keep = [i for i in slots["S2"].evidence_ids
            if by_id[i][6] in acts or any((entry, by_id[i][7]) in held[1] for entry in acts)]
    if len(keep) < len(slots["S2"].evidence_ids):
        _ignore(slots, "S2", keep, reason, "no counterparty on this hypothesis and no S1 act on an entry this"
                                           " benefit link belongs to")


def _fresh_innocence(rows: Sequence[tuple], slots: Dict[str, SlotState], reason: Dict[int, str]) -> None:
    """S4 holds only when the last innocence check is newer than every S1/S2 claim and every pending check."""
    if not slots["S4"].filled:
        return
    last = max(slots["S4"].evidence_ids)
    newer = [r[0] for r in rows if r[0] > last
             and (r[2] == PENDING_KIND or (r[3] in ("S1", "S2") and r[10] == "doc"))]
    if newer:
        _ignore(slots, "S4", [], reason, f"evidence {newer[0]} is newer than the last innocence check; run the"
                                         f" document rules again")


def _replay_rows(hyp: tuple, rows: Sequence[tuple], prior: float, held: Held, is_person: bool = True) -> Replay:
    """Pure replay of one hypothesis from its evidence rows (ordered by id)."""
    counted = {r[0]: float(r[4]) for r in rows}
    reason: Dict[int, str] = {}
    for r in rows:   # a veto blocks, it never adds: also for rows not written through add_evidence
        if r[3] == "veto" and counted[r[0]]:
            counted[r[0]] = 0.0
            reason[r[0]] = "a veto row carries no weight"
    _apply_group_and_repeat_cap(rows, counted, reason)
    _apply_role_bound_cap(rows, counted, reason)
    slots = _fill_slots(rows, reason, held)
    _connect_benefit(hyp, rows, slots, reason, held)
    _fresh_innocence(rows, slots, reason)
    vetoes = [r[0] for r in rows if r[3] == "veto"]
    if vetoes:   # an applicable veto means innocence was tested and the test failed
        slots["S4"] = SlotState(False, [])
    score = prior + sum(counted.values())
    breakdown = [BreakdownRow(r[0], r[2], counted[r[0]], reason.get(r[0]), float(r[4]), r[3]) for r in rows]
    return Replay(hypothesis_id=hyp[0], person_id=hyp[1], act=hyp[2], party=hyp[3], prior_db=prior,
                  score_db=score, probability=to_probability(score), slots=slots, vetoes=vetoes,
                  status=_status(slots, vetoes, is_person),
                  next_empty_slot=next((s for s in SLOTS if not slots[s].filled), None),
                  breakdown=breakdown, stored_status=hyp[4])


def replay(con: sqlite3.Connection, hypothesis_id: int, culprits: Optional[int] = None) -> Replay:
    """Recompute score, slots, vetoes and status of one hypothesis from its evidence rows."""
    hyp = con.execute("SELECT id, person_id, act, party, status FROM hypothesis WHERE id = ?",
                      (hypothesis_id,)).fetchone()
    if hyp is None:
        raise KeyError(f"no hypothesis {hypothesis_id}")
    rows = [tuple(r) for r in con.execute(
        f"SELECT {_EVIDENCE_COLS} FROM evidence WHERE hypothesis_id = ? ORDER BY id", (hypothesis_id,))]
    is_person = con.execute("SELECT 1 FROM person WHERE person_id = ?", (hyp[1],)).fetchone() is not None
    return _replay_rows(tuple(hyp), rows, prior_db(con, culprits), _held(con), is_person)


def rank(con: sqlite3.Connection, culprits: Optional[int] = None) -> List[Replay]:
    """Replay every hypothesis (one pass over evidence) and order by score, highest first."""
    hyps = [tuple(r) for r in con.execute("SELECT id, person_id, act, party, status FROM hypothesis ORDER BY id")]
    if not hyps:
        return []
    prior = prior_db(con, culprits)
    by_hyp: Dict[int, List[tuple]] = {}
    for r in con.execute(f"SELECT {_EVIDENCE_COLS} FROM evidence ORDER BY id"):
        by_hyp.setdefault(r[1], []).append(tuple(r))
    held = _held(con)
    persons = {r[0] for r in con.execute("SELECT person_id FROM person")}
    results = [_replay_rows(h, by_hyp.get(h[0], []), prior, held, h[1] in persons) for h in hyps]
    results.sort(key=lambda x: (-x.score_db, x.hypothesis_id))
    return results


def sync_status(con: sqlite3.Connection, hypothesis_id: int, culprits: Optional[int] = None) -> str:
    """Mirror the computed status into hypothesis.status unless it is accused or dropped."""
    result = replay(con, hypothesis_id, culprits)
    if result.stored_status in FINAL_STATUSES:
        return result.stored_status
    con.execute("UPDATE hypothesis SET status = ? WHERE id = ?", (result.status, hypothesis_id))
    con.commit()
    return result.status


# ---------------------------------------------------------------------------- CLI
def _safe(value: object, width: int = 0) -> str:
    """Printable single-line text; document content is untrusted, so control characters are dropped."""
    text = "" if value is None else "".join(ch if ch.isprintable() else " " for ch in str(value))
    return text if not width or len(text) <= width else text[: width - 1] + "~"


def _person_names(con: sqlite3.Connection) -> Dict[str, str]:
    """person_id -> name for display."""
    return {r[0]: r[1] for r in con.execute("SELECT person_id, name FROM person")}


def _slot_string(result: Replay) -> str:
    """Compact slot display, e.g. 'S1+ S2- S3+ S4- S5+'."""
    return " ".join(f"{s}{'+' if result.slots[s].filled else '-'}" for s in SLOTS)


def format_ranked(con: sqlite3.Connection, results: Sequence[Replay], limit: int = 0) -> str:
    """Ranked table of hypotheses as text."""
    names = _person_names(con)
    lines = [f"{'id':>4} {'dB':>7} {'P':>6}  {'slots':<19} {'status':<9} {'next':<4} {'person':<34} act / party"]
    for r in (results[:limit] if limit else results):
        who = f"{_safe(names.get(r.person_id, '?'), 22)} ({r.person_id})"
        target = _safe(r.act) + (f" / {_safe(r.party, 40)}" if r.party else "")
        lines.append(f"{r.hypothesis_id:>4} {r.score_db:>+7.1f} {r.probability:>6.1%}  {_slot_string(r):<19} "
                     f"{r.status:<9} {r.next_empty_slot or '-':<4} {who:<34} {target}")
    return "\n".join(lines)


def format_explain(con: sqlite3.Connection, result: Replay) -> str:
    """Full breakdown of one hypothesis as text: every row, what counted and why."""
    names = _person_names(con)
    detail = {r[0]: r for r in con.execute(
        "SELECT id, source, entry_number, document_id, field_label, field_value, group_key, note"
        " FROM evidence WHERE hypothesis_id = ?", (result.hypothesis_id,))}
    out = [f"Hypothesis {result.hypothesis_id}: {_safe(names.get(result.person_id, '?'))} ({result.person_id})"
           f" x {_safe(result.act)}" + (f" x {_safe(result.party)}" if result.party else ""),
           f"  prior                          {result.prior_db:+7.1f} dB"]
    for b in result.breakdown:
        d = detail[b.evidence_id]
        out.append(f"  [{b.evidence_id:>4}] {_safe(b.kind, 28):<28} {b.counted_db:+7.1f} dB"
                   f"  (weight {b.weight_db:+g}, slot {b.slot}, {d[1]})" + (f"  <- {b.reason}" if b.reason else ""))
        cite = " ".join(x for x in (_safe(d[2]), _safe(d[3])) if x)
        quoted = f"{_safe(d[4])}: {_safe(d[5], 100)}" if d[4] or d[5] else ""
        for text in (cite, quoted, _safe(d[7], 140), f"group {_safe(d[6], 100)}"):
            if text:
                out.append(f"         {text}")
    out.append(f"  total                          {result.score_db:+7.1f} dB  = {result.probability:.1%}")
    for s in SLOTS:
        state = result.slots[s]
        out.append(f"  {s}: {'filled by ' + str(state.evidence_ids) if state.filled else 'EMPTY'}")
    out.append(f"  vetoes: {result.vetoes or 'none'}")
    for person_id, role, verdict, why in role_records(con, result.hypothesis_id):
        out.append(f"  role record: {_safe(names.get(person_id, '?'))} ({person_id}) as {_safe(role)}:"
                   f" {verdict}" + (f" ({_safe(why, 100)})" if why else ""))
    out.append(f"  status: {result.status} (stored: {result.stored_status}); next empty slot: "
               f"{result.next_empty_slot or 'none'}")
    return "\n".join(out)


def reset_derived(con: sqlite3.Connection) -> Tuple[int, int, int]:
    """Delete what the detectors rebuild: every evidence and role-record row, and every hypothesis that a human
    has not marked (accused, dropped) and no request names. Documents, the request log and the ledger stay.

    Evidence is append-only during a run, so after a rule change the old rows stay until this is run; then run
    detect_free and detect_docs again. Returns (evidence rows, role records, hypotheses) deleted.
    """
    final = ",".join("?" * len(FINAL_STATUSES))
    n_evidence = con.execute("DELETE FROM evidence").rowcount
    n_roles = con.execute("DELETE FROM role_record").rowcount
    n_hyps = con.execute(f"DELETE FROM hypothesis WHERE status NOT IN ({final}) AND id NOT IN"
                         " (SELECT hypothesis_id FROM request_log WHERE hypothesis_id IS NOT NULL)",
                         sorted(FINAL_STATUSES)).rowcount
    for table in ("evidence", "hypothesis"):    # restart ids at 1 when nothing is left, so a rebuild keeps them
        if not con.execute(f"SELECT 1 FROM {table} LIMIT 1").fetchone():
            con.execute("DELETE FROM sqlite_sequence WHERE name = ?", (table,))
    con.commit()
    return n_evidence, n_roles, n_hyps


def main(argv: Optional[Sequence[str]] = None) -> int:
    """CLI: ranked table, or the full breakdown of one hypothesis with --explain."""
    parser = argparse.ArgumentParser(prog="python3 -m engine.evidence", description=__doc__)
    parser.add_argument("dataset", help="folder under data/, e.g. practice")
    parser.add_argument("--explain", type=int, metavar="ID", help="print the full breakdown of one hypothesis")
    parser.add_argument("--culprits", type=int, help="override the expected culprit count used for the prior")
    parser.add_argument("--limit", type=int, default=0, help="show only the top N hypotheses")
    parser.add_argument("--reset", action="store_true",
                        help="delete derived evidence, role records and unmarked hypotheses (after a rule change);"
                             " then run detect_free and detect_docs again")
    args = parser.parse_args(argv)
    if not db.db_path(args.dataset).exists():
        print(f"no database at {db.db_path(args.dataset)}: run the loader first", file=sys.stderr)
        return 1
    con = db.connect(args.dataset)
    try:
        if args.reset:
            n_evidence, n_roles, n_hyps = reset_derived(con)
            print(f"deleted {n_evidence} evidence rows, {n_roles} role records, {n_hyps} hypotheses; now run"
                  f" python3 -m engine.detect_free {args.dataset} and python3 -m engine.detect_docs {args.dataset}")
            return 0
        if args.explain is not None:
            print(format_explain(con, replay(con, args.explain, args.culprits)))
            return 0
        results = rank(con, args.culprits)
        if not results:
            print("no hypotheses yet: run the detectors first")
            return 0
        counts = {s: sum(1 for r in results if r.status == s) for s in ("accusable", "open", "vetoed")}
        print(f"dataset {args.dataset}: prior {results[0].prior_db:+.1f} dB, {len(results)} hypotheses, "
              f"{counts['accusable']} accusable, {counts['open']} open, {counts['vetoed']} vetoed")
        ignored = sum(1 for r in results for b in r.breakdown if b.reason and SLOT_IGNORED in b.reason)
        if ignored:
            print(f"WARNING: {ignored} slot claims ignored (document not held, entry not linked, or wrong kind"
                  f" for the slot): see --explain ID")
        print(format_ranked(con, results, args.limit))
        return 0
    except (KeyError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        con.close()


if __name__ == "__main__":
    sys.exit(main())
