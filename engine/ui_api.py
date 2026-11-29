"""The UI contract (/engine/{dataset}/...) for the web frontend, served by engine.api.

Maps the engine model onto the TypeScript types in web/src/api/types.ts (docs/ui_contract.md):
suspects and their cases come from evidence.rank / evidence.replay, the request plan from
planner.plan, the accusation text from llm.write_reasoning (offline template, no model call).
Scores, slots and statuses are recomputed on every request, never stored.

GET endpoints read through the read-only connection engine.api opens. The two POSTs are the only
code in the API that can reach Cortea:
  POST /engine/{dataset}/pbc     at most 3 transaction ids, cached ids dropped, Idempotency-Key required
  POST /engine/{dataset}/accuse  only for a hypothesis whose replayed status is accusable, with confirm=true
Both answer 403 unless the server was started with `python3 -m engine.api <dataset> --live`.
engine.cortea_client is imported inside the live functions only, so a server without --live never
loads it. Tests replace _live_pbc, _live_accuse, _live_usage and _refresh with fakes.
Standard library only.
"""
from __future__ import annotations

import contextlib
import csv
import hashlib
import importlib
import io
import json
import pathlib
import re
import sqlite3
import sys
import threading
import time
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Deque, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple
from urllib.parse import parse_qs, quote, unquote, urlsplit

from engine import api, evidence as ev

# =====================================================================================
# CONFIG: every tunable lives here. Nothing below names a company, person or entry.
# =====================================================================================
UI_PREFIX = "/engine"
MAX_PBC_IDS = 3                       # team rule: at most 3 transaction ids per document request
MAX_ACCUSE_ENTRIES = 100              # Cortea accuse limits (docs/15 section 3)
MAX_ACCUSE_DOCUMENTS = 20
REASONING_CHARS = (50, 4000)
# Severity of a case from its exposure (sum of cited entry amounts): first threshold met wins, else "low".
SEVERITY_BY_EXPOSURE: Sequence[Tuple[str, float]] = (("high", 50_000.0), ("medium", 10_000.0))
LEDGER_DEFAULT_LIMIT = 500            # rows per /ledger page
LEDGER_MAX_LIMIT = 5000
LEDGER_FILTERS = ("all", "post-2025", "self-approved", "no-approver", "general-journal")   # ids the UI sends
POST_PERIOD_AFTER = "2025-12-31"      # the UI's "post-2025" filter: posting date after this
GENERAL_JOURNAL_SOURCE = "General"    # the UI's "general-journal" filter: ledger source
PLAN_ROWS = 25                        # planner rows fetched for the request plan
SAMPLE_ENTRIES = 5                    # sample entries per person in the directory
CO_ACTORS = 6                         # ledger co-actors per person
OTHER_CASE_SIGNALS = 12               # signals shown per non-lead case of a person
FACTS_CONTEXT_LIMIT = 150             # parsed fields per document shown beyond the cited ones
CSV_PREVIEW_ROWS, CSV_PREVIEW_COLS = 60, 20
ACTIVITY_LIMIT = 25
USAGE_CACHE_S = 30.0                  # Cortea GET /usage is free but counts toward 60 requests/minute
RATE_WINDOW_S = 60.0
RATE_GUARD = 50                       # refuse a live batch once this server made this many Cortea calls in a minute
MAX_REQUESTS_PER_MINUTE, MAX_IN_FLIGHT = 60, 4
MAX_BODY = 100_000
ACCUSE_LOG = "ui_accusation_log"      # table written by POST /accuse, one row per accusation sent
MISS_KIND = "request_found_nothing"   # planner bookkeeping rows: never exposure, never cited in an accusation
PLANNER_MODULE, LLM_MODULE = "engine.planner", "engine.llm"
SLOT_LABELS: Dict[str, str] = {        # docs/33 section 4
    "S1": "Who acted (non-routine act)",
    "S2": "Benefit or control",
    "S3": "Contradiction or bypassed control",
    "S4": "Innocent explanations tested",
    "S5": "Citable document held",
}
SLOT_ORDER = ("S1", "S2", "S3", "S5", "S4")   # order in which cited entries and documents are listed
NOTE_ENTRIES = re.compile(r"\|\s*entries:\s*(.*)$", re.S)
TESTED_EVIDENCE = re.compile(r"tested against evidence\s+([\d,\s]+)")
IDEMPOTENCY_KEY = re.compile(r"^[\x21-\x7e]{1,128}$")
ABBREVIATIONS = {"sod": "SoD", "ap": "AP", "ar": "AR"}   # display only
# =====================================================================================

ApiError = api.ApiError
VIEWABLE_UNSANDBOXED = ("application/pdf", "image/")   # browser viewers refuse PDFs under CSP sandbox; images are inert


@dataclass
class RawFile:
    """A document file for /engine/{dataset}/documents/{id}/raw."""
    body: bytes
    content_type: str
    sandbox: bool
_LIVE_LOCK = threading.Lock()          # one live Cortea operation at a time (well under 4 in flight)
_STATE_LOCK = threading.Lock()
_BATCHES: Dict[str, Tuple[Tuple[str, ...], Dict[str, Any]]] = {}   # Idempotency-Key -> (ids, result)
_USAGE_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_STATS_CACHE: Dict[Tuple[str, int], "LedgerStats"] = {}
_PLAN_CACHE: Dict[Tuple[Any, ...], List[Dict[str, Any]]] = {}


class _Rate:
    """Cortea calls this process made in the last minute, and how many are in flight."""

    def __init__(self) -> None:
        self.calls: Deque[float] = deque()
        self.in_flight = 0
        self.lock = threading.Lock()

    def add(self, n: int = 1) -> None:
        with self.lock:
            self.calls.extend([time.monotonic()] * max(0, n))

    def count(self) -> int:
        with self.lock:
            cut = time.monotonic() - RATE_WINDOW_S
            while self.calls and self.calls[0] < cut:
                self.calls.popleft()
            return len(self.calls)


RATE = _Rate()


# ---------------------------------------------------------------------------- live calls (patched in tests)
def _live_pbc(dataset: str, entry: str) -> Tuple[dict, bool]:
    """One entry's documents through the cached client (its Idempotency-Key is sha256(dataset|entry))."""
    from engine import cortea_client   # imported here only: a server without --live never loads the client
    return cortea_client.pbc(dataset, entry)


def _live_accuse(dataset: str, payload: Dict[str, Any], key: str) -> Tuple[int, Any]:
    from engine import cortea_client
    status, body, _ = cortea_client._call("POST", f"/api/{dataset}/accuse", payload, {"Idempotency-Key": key})
    return status, body


def _live_usage(dataset: str) -> Dict[str, Any]:
    from engine import cortea_client
    return cortea_client.usage(dataset)


def _refresh(con: sqlite3.Connection, dataset: str) -> Dict[str, Any]:
    """Parse new documents, run the document detectors and decay misses, as planner.execute does."""
    planner = importlib.import_module(PLANNER_MODULE)
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        planner._refresh(con, dataset)
        misses = planner.record_misses(con)
    return {"misses": misses, "log": [line for line in out.getvalue().splitlines() if line.strip()]}


# ---------------------------------------------------------------------------- small helpers
def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _iso(ts: Optional[str]) -> str:
    """SQLite datetime('now') text (UTC) as ISO 8601."""
    if not ts:
        return _now()
    text = str(ts).replace(" ", "T")
    return text + "Z" if len(text) == 19 else text


def _norm(value: Any) -> str:
    return " ".join(str(value or "").casefold().split())


def _human(kind: str) -> str:
    words = [ABBREVIATIONS.get(w, w) for w in str(kind or "").replace("_", " ").split()]
    text = " ".join(words)
    return text[:1].upper() + text[1:]


def _param(query: Mapping[str, List[str]], name: str, default: str = "") -> str:
    return (query.get(name) or [default])[0]


def _int(query: Mapping[str, List[str]], name: str, default: int, low: int, high: int) -> int:
    text = _param(query, name).strip()
    if not text:
        return default
    try:
        value = int(text)
    except ValueError:
        raise ApiError(400, f"query parameter {name} must be an integer, got {text!r}") from None
    if value < low:
        raise ApiError(400, f"query parameter {name} must be {low} or more")
    return min(value, high)


def _chunks(items: Sequence[str], size: int = 900) -> Iterable[Sequence[str]]:
    for i in range(0, len(items), size):
        yield items[i:i + size]


def _table_exists(con: sqlite3.Connection, name: str) -> bool:
    return con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (name,)).fetchone() is not None


def note_entries(note: Optional[str]) -> List[str]:
    """Entry numbers a free-lead note lists after ' | entries: '."""
    match = NOTE_ENTRIES.search(note or "")
    if not match:
        return []
    return [t.strip() for t in match.group(1).split(",") if t.strip()]


def _note_text(note: Optional[str]) -> str:
    """The note without its ' | entries: ...' tail (those entries are cited separately)."""
    return NOTE_ENTRIES.sub("", note or "").strip()


def _amounts(con: sqlite3.Connection, entries: Iterable[str]) -> Dict[str, float]:
    """entry_number -> amount, for the entries that exist in the ledger."""
    wanted = sorted({e for e in entries if e})
    out: Dict[str, float] = {}
    for chunk in _chunks(wanted):
        for number, amount in con.execute(
                f"SELECT entry_number, amount FROM entry WHERE entry_number IN ({','.join('?' * len(chunk))})", chunk):
            out[number] = float(amount or 0.0)
    return out


def severity(exposure: float) -> str:
    for level, threshold in SEVERITY_BY_EXPOSURE:
        if exposure >= threshold:
            return level
    return "low"


def _ui_kind(content_type: Optional[str], filename: Optional[str]) -> str:
    """DocKind of the UI: pdf | image | html | csv."""
    ct, name = (content_type or "").lower(), (filename or "").lower()
    if "pdf" in ct or name.endswith(".pdf"):
        return "pdf"
    if ct.startswith("image/") or name.endswith((".jpg", ".jpeg", ".png", ".webp")):
        return "image"
    if "html" in ct or name.endswith((".html", ".htm")):
        return "html"
    if "csv" in ct or name.endswith(".csv"):
        return "csv"
    return "pdf"   # unknown binary: the UI offers the original file instead of rendering it


def _doc_path(settings: Any, stored: Optional[str]) -> Optional[pathlib.Path]:
    """The document's local file when it lies inside the documents folder (same rule as /api/.../raw)."""
    if not stored:
        return None
    docs_dir = pathlib.Path(settings.docs_dir).resolve()
    path = pathlib.Path(stored)
    path = (path if path.is_absolute() else docs_dir / path).resolve()
    return path if docs_dir in path.parents and path.is_file() else None


def _csv_rows(path: Optional[pathlib.Path]) -> Optional[List[List[str]]]:
    if path is None:
        return None
    try:
        text = path.read_text(encoding="utf-8-sig", errors="replace")
    except OSError:
        return None
    rows = []
    for row in csv.reader(io.StringIO(text)):
        if any(cell.strip() for cell in row):
            rows.append([cell[:200] for cell in row[:CSV_PREVIEW_COLS]])
        if len(rows) >= CSV_PREVIEW_ROWS:
            break
    return rows


def _pbc_dir(settings: Any) -> pathlib.Path:
    """data/<dataset>/pbc: the client's response cache (docs_dir is its docs/ subfolder)."""
    return pathlib.Path(settings.docs_dir).parent


# ---------------------------------------------------------------------------- ledger statistics (cached)
@dataclass
class LedgerStats:
    """Facts about the ledger that never change while the server runs."""
    total: int
    lines: int
    summary: Dict[str, Any]
    sources: List[str]
    prepared: Dict[str, int]
    approved: Dict[str, int]
    samples: Dict[str, List[str]]
    pairs: Dict[str, List[Tuple[str, int, str]]]    # person -> [(other, shared entries, sample entry)] best first
    ledger_only: List[str]                          # preparer / approver ids not in the person table


def ledger_stats(settings: Any, con: sqlite3.Connection) -> LedgerStats:
    total = int(con.execute("SELECT COUNT(*) FROM entry").fetchone()[0])
    key = (str(settings.db_path), total)
    with _STATE_LOCK:
        if key in _STATS_CACHE:
            return _STATS_CACHE[key]
    persons = {r[0] for r in con.execute("SELECT person_id FROM person")}
    prepared = {r[0]: int(r[1]) for r in con.execute(
        "SELECT preparer_id, COUNT(*) FROM entry WHERE preparer_id IS NOT NULL AND preparer_id != '' GROUP BY 1")}
    approved = {r[0]: int(r[1]) for r in con.execute(
        "SELECT approver_id, COUNT(*) FROM entry WHERE approver_id IS NOT NULL AND approver_id != '' GROUP BY 1")}
    samples: Dict[str, List[str]] = defaultdict(list)
    for column in ("preparer_id", "approver_id"):
        for pid, number in con.execute(
                f"SELECT pid, entry_number FROM (SELECT {column} AS pid, entry_number, ROW_NUMBER() OVER "
                f"(PARTITION BY {column} ORDER BY entry_number) AS rn FROM entry WHERE {column} IS NOT NULL "
                f"AND {column} != '') WHERE rn <= ?", (SAMPLE_ENTRIES,)):
            samples[pid].append(number)
    samples = {pid: sorted(set(v))[:SAMPLE_ENTRIES] for pid, v in samples.items()}
    shared: Dict[Tuple[str, str], List[Any]] = {}
    for prep, appr, n, first in con.execute(
            "SELECT preparer_id, approver_id, COUNT(*), MIN(entry_number) FROM entry WHERE preparer_id IS NOT NULL "
            "AND approver_id IS NOT NULL AND preparer_id != '' AND approver_id != '' AND preparer_id != approver_id "
            "GROUP BY 1, 2"):
        a, b = sorted((prep, appr))
        slot = shared.setdefault((a, b), [0, first])
        slot[0] += int(n)
        slot[1] = min(slot[1], first)
    pairs: Dict[str, List[Tuple[str, int, str]]] = defaultdict(list)
    for (a, b), (n, first) in shared.items():
        pairs[a].append((b, n, first))
        pairs[b].append((a, n, first))
    pairs = {pid: sorted(v, key=lambda x: (-x[1], x[0]))[:CO_ACTORS] for pid, v in pairs.items()}
    lines, first_date, last_date = con.execute(
        "SELECT (SELECT COUNT(*) FROM line), MIN(posting_date), MAX(posting_date) FROM entry").fetchone()
    monthly = [{"month": m, "count": int(n), "volume": round(float(v or 0))} for m, n, v in con.execute(
        "SELECT substr(posting_date, 1, 7), COUNT(*), SUM(amount) FROM entry GROUP BY 1 ORDER BY 1")]
    in_ledger = set(prepared) | set(approved)
    stats = LedgerStats(
        total=total, lines=int(lines or 0),
        summary={
            "dataset": settings.dataset,
            "companyName": "",                    # not in the engine database
            "sourceFile": f"data/{settings.dataset}/engine.sqlite (entry, line)",
            "recordsStaffFile": None,
            "preambleLines": 0,                   # the loader strips the preamble; its length is not stored
            "entryCount": total,
            "lineCount": int(lines or 0),
            "dateRange": {"start": first_date or "", "end": last_date or ""},
            "distinctPreparers": len(prepared),
            "distinctApprovers": len(approved),
            "staffDirectoryCount": len(persons),
            "ledgerOnlyIdCount": len(in_ledger - persons),
            "monthlyEntries": monthly,
            "descriptiveFacts": [],
            "generatedAt": _now(),               # when this server derived the figures (cached until restart)
        },
        sources=[r[0] for r in con.execute("SELECT DISTINCT source FROM entry WHERE source IS NOT NULL ORDER BY 1")],
        prepared=prepared, approved=approved, samples=samples, pairs=pairs,
        ledger_only=sorted(in_ledger - persons))
    with _STATE_LOCK:
        _STATS_CACHE[key] = stats
    return stats


# ---------------------------------------------------------------------------- the engine model, per request
class Model:
    """One replay of every hypothesis, mapped to UI cases. Built once per request."""

    def __init__(self, con: sqlite3.Connection, dataset: str = "") -> None:
        self.con = con
        self.dataset = dataset
        self.persons: Dict[str, Dict[str, Any]] = {r["person_id"]: dict(r) for r in con.execute("SELECT * FROM person")}
        has_hyp = con.execute("SELECT 1 FROM hypothesis LIMIT 1").fetchone() is not None
        self.ranked: List[ev.Replay] = api._rank(con) if has_hyp else []
        self.rows: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
        for r in con.execute("SELECT * FROM evidence ORDER BY id"):
            self.rows[r["hypothesis_id"]].append(dict(r))
        self.docs: Dict[str, Dict[str, Any]] = {r["document_id"]: dict(r) for r in con.execute(
            "SELECT document_id, kind, filename, content_type, content_sha, path, parsed FROM document")}
        self.doc_entries: Dict[str, List[str]] = defaultdict(list)
        for number, doc in con.execute("SELECT entry_number, document_id FROM entry_document ORDER BY entry_number"):
            self.doc_entries[doc].append(number)
        wanted: Set[str] = set()
        for rows in self.rows.values():
            for r in rows:
                wanted.add(r["entry_number"] or "")
                wanted.update(note_entries(r["note"]))
        self.amounts = _amounts(con, wanted)
        self.roles_by_hyp: Dict[int, List[Tuple[str, str, str, Optional[str]]]] = defaultdict(list)
        self.roles_by_person: Dict[str, List[Tuple[int, str, str, Optional[str]]]] = defaultdict(list)
        for hid, pid, role, verdict, reason in con.execute(
                "SELECT hypothesis_id, person_id, role_on_case, verdict, reason FROM role_record ORDER BY hypothesis_id"):
            self.roles_by_hyp[hid].append((pid, role, verdict, reason))
            self.roles_by_person[pid].append((hid, role, verdict, reason))
        self.cases: Dict[int, Dict[str, Any]] = {}
        self.replays: Dict[int, ev.Replay] = {}
        self.cases_by_person: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        for rank, result in enumerate(self.ranked, start=1):
            self.replays[result.hypothesis_id] = result
            self.cases[result.hypothesis_id] = self._case(result, rank)
            self.cases_by_person[result.person_id].append(self.cases[result.hypothesis_id])

    # -- names
    def name(self, pid: Optional[str]) -> Optional[str]:
        return (self.persons.get(pid or "") or {}).get("name")

    def who(self, pid: Optional[str]) -> str:
        name = self.name(pid)
        return f"{name} ({pid})" if name else str(pid or "")

    # -- one case
    def _cited(self, result: ev.Replay) -> Tuple[List[str], List[str]]:
        """(entry numbers, held document ids) the evidence cites, slot-filling rows first.

        Veto rows and planner miss rows are left out: they cite entries that speak for innocence or found nothing.
        """
        rows = {r["id"]: r for r in self.rows.get(result.hypothesis_id, [])}
        counted = {b.evidence_id: b.counted_db for b in result.breakdown}
        usable = [r for r in rows.values() if r["slot"] != "veto" and r["kind"] != MISS_KIND]
        order: List[Dict[str, Any]] = []
        for slot in SLOT_ORDER:
            order += [rows[i] for i in result.slots[slot].evidence_ids if i in rows]
        order += sorted(usable, key=lambda r: (-abs(counted.get(r["id"], 0.0)), r["id"]))
        order = [r for r in order if r["slot"] != "veto" and r["kind"] != MISS_KIND]
        entries = [r["entry_number"] for r in order if r["entry_number"]]
        entries += [e for r in order for e in note_entries(r["note"])]
        documents = [r["document_id"] for r in order if r["document_id"] in self.docs]
        return ([e for e in dict.fromkeys(entries) if e in self.amounts], list(dict.fromkeys(documents)))

    def _case(self, result: ev.Replay, rank: int) -> Dict[str, Any]:
        rows = {r["id"]: r for r in self.rows.get(result.hypothesis_id, [])}
        entries, documents = self._cited(result)
        amount = round(sum(self.amounts[e] for e in entries), 2)
        status = api.effective_status(result)
        vetoes = []
        for i in result.vetoes:
            r = rows.get(i, {})
            vetoes.append({"evidenceId": i, "kind": r.get("kind"), "note": r.get("note"),
                           "entryNumber": r.get("entry_number"), "documentId": r.get("document_id"),
                           "fieldLabel": r.get("field_label"), "fieldValue": r.get("field_value")})
        filled = sum(1 for s in ev.SLOTS if result.slots[s].filled)
        return {
            "hypothesisId": result.hypothesis_id,
            "rank": rank,
            "personId": result.person_id,
            "personName": self.name(result.person_id),
            "isPerson": result.person_id in self.persons,
            "act": result.act,
            "party": result.party,
            "status": status,
            "computedStatus": result.status,
            "storedStatus": result.stored_status,
            "accusable": status == "accusable",
            "scoreDb": round(result.score_db, 2),
            "priorDb": round(result.prior_db, 2),
            "probability": round(result.probability, 4),
            "slots": [{"slot": s, "label": SLOT_LABELS[s], "filled": result.slots[s].filled,
                       "evidenceIds": list(result.slots[s].evidence_ids)} for s in ev.SLOTS],
            "proofSlotsFilled": filled,
            "nextEmptySlot": result.next_empty_slot,
            "nextEmptySlotLabel": SLOT_LABELS.get(result.next_empty_slot or "", None),
            "vetoes": vetoes,
            "citedEntries": entries,
            "citedDocuments": documents,
            "exposure": {"amount": amount, "entryCount": len(entries),
                         "basis": "sum of entry amounts over the distinct entries the evidence cites"},
            "severity": severity(amount),
            "hasProvenance": bool(entries or documents),
            "roleRecords": [{"personId": pid, "personName": self.name(pid), "roleOnCase": role, "verdict": verdict,
                             "reason": reason} for pid, role, verdict, reason in self.roles_by_hyp.get(result.hypothesis_id, [])],
        }

    def person_cases(self, pid: str) -> List[Dict[str, Any]]:
        """A person's cases with provenance, the lead first: accusable, accused, open by score, then vetoed/dropped."""
        cases = [c for c in self.cases_by_person.get(pid, []) if c["hasProvenance"]]
        weight = {"accusable": 0, "accused": 1, "open": 2}
        return sorted(cases, key=lambda c: (weight.get(c["status"], 3), c["rank"]))

    # -- signals and documents
    def signals(self, case: Dict[str, Any], limit: Optional[int] = None) -> List[Dict[str, Any]]:
        """Evidence rows of a case as UI signals, each with entry numbers or document ids (rows without are dropped)."""
        hid = case["hypothesisId"]
        result = self.replays[hid]
        rows = {r["id"]: r for r in self.rows.get(hid, [])}
        fills = {i: s for s in ev.SLOTS for i in result.slots[s].evidence_ids}
        s1 = [rows[i] for i in result.slots["S1"].evidence_ids if i in rows]
        out = []
        breakdown = sorted(result.breakdown, key=lambda b: (b.evidence_id not in fills and b.slot != "veto",
                                                            -abs(b.counted_db), b.evidence_id))
        for b in breakdown:
            r = rows[b.evidence_id]
            entries = [e for e in [r["entry_number"], *note_entries(r["note"])] if e]
            docs = [r["document_id"]] if r["document_id"] else []
            if not entries and not docs:   # e.g. innocence_checked: cite the rows it tested
                tested = TESTED_EVIDENCE.search(r["note"] or "")
                ids = [int(x) for x in re.findall(r"\d+", tested.group(1))] if tested else []
                basis = [rows[i] for i in ids if i in rows] or s1
                entries = [x["entry_number"] for x in basis if x["entry_number"]]
                docs = [x["document_id"] for x in basis if x["document_id"]]
            entries, docs = list(dict.fromkeys(entries)), list(dict.fromkeys(docs))
            if not entries and not docs:
                continue
            slot = fills.get(b.evidence_id)
            if slot:
                tag = f" (fills {slot})"
            elif r["slot"] == "veto":
                tag = " (veto)"
            elif r["slot"] in ev.SLOTS:
                tag = f" (claims {r['slot']}, not counted)"
            else:
                tag = ""
            parts = []
            if _note_text(r["note"]):
                parts.append(_note_text(r["note"]).rstrip(".") + ".")
            if r["field_label"]:
                parts.append(f"Document {r['document_id']} field \"{r['field_label']}\": {r['field_value'] or ''}.")
            elif r["document_id"]:
                parts.append(f"Document {r['document_id']} covers entry {r['entry_number']}.")
            if r["entry_number"]:
                parts.append(f"Entry {r['entry_number']}.")
            parts.append(f"Counted {b.counted_db:+.1f} dB of a {b.weight_db:+.1f} dB row"
                         + (f" ({b.reason})" if b.reason else "") + ".")
            out.append({
                "id": f"ev-{b.evidence_id}",
                "personId": case["personId"],
                "label": _human(b.kind) + tag,
                "weight": round(10 ** (b.counted_db / 10.0), 2),   # decibans -> likelihood ratio
                "entryNumbers": entries,
                "documentIds": docs,
                "explanation": " ".join(parts),
                "isFixture": False,
                "hypothesisId": hid,
                "kind": b.kind,
                "slot": r["slot"],
                "fillsSlot": slot,
                "weightDb": b.weight_db,
                "countedDb": round(b.counted_db, 2),
                "capReason": b.reason,
                "fieldLabel": r["field_label"],
                "fieldValue": r["field_value"],
                "note": r["note"],
                "source": r["source"],
            })
            if limit is not None and len(out) >= limit:
                break
        return out

    def evidence_fact(self, r: Mapping[str, Any]) -> Dict[str, Any]:
        """One cited document field as an ExtractedFact."""
        result = self.replays.get(r["hypothesis_id"])
        counted = next((b.counted_db for b in result.breakdown if b.evidence_id == r["id"]), 0.0) if result else 0.0
        fills = next((s for s in ev.SLOTS if result and r["id"] in result.slots[s].evidence_ids), None)
        if r["slot"] == "veto" or counted < 0:
            relation = "match"
        elif fills in ("S1", "S2", "S3") or counted > 0:
            relation = "contradiction"
        else:
            relation = "context"
        return {"id": f"ev-{r['id']}", "label": r["field_label"], "value": r["field_value"] or "",
                "relation": relation, "evidenceId": r["id"], "hypothesisId": r["hypothesis_id"],
                "evidenceKind": r["kind"], "slot": fills or r["slot"], "note": _note_text(r["note"]) or None,
                "countedDb": round(counted, 2)}

    def doc_view(self, settings: Any, doc_id: str, entry_hint: Optional[str], facts: List[Dict[str, Any]],
                 csv_preview: bool = False) -> Dict[str, Any]:
        d = self.docs[doc_id]
        linked = self.doc_entries.get(doc_id, [])
        entry = entry_hint if entry_hint in linked else (linked[0] if linked else entry_hint or "")
        kind = _ui_kind(d["content_type"], d["filename"])
        out = {
            "id": doc_id,
            "entryNumber": entry,
            "kind": kind,
            "downloadPath": f"{api.PREFIX}/documents/{quote(doc_id)}/raw",
            "viewPath": (f"{UI_PREFIX}/{quote(self.dataset)}/documents/{quote(doc_id)}/raw"
                         if kind in ("pdf", "image") else f"{api.PREFIX}/documents/{quote(doc_id)}/raw"),
            "sha256": d["content_sha"] or "",
            "title": f"{_human(d['kind'])} ({d['filename']})",
            "facts": facts,
            "isFixture": False,
            "docKind": d["kind"],
            "filename": d["filename"],
            "contentType": d["content_type"],
            "entries": linked,
            "parsed": d["parsed"],
        }
        if csv_preview and kind == "csv":
            rows = _csv_rows(_doc_path(settings, d["path"]))
            if rows:
                out["csvRows"] = rows
        return out

    def case_documents(self, settings: Any, case: Dict[str, Any]) -> List[Dict[str, Any]]:
        rows = [r for r in self.rows.get(case["hypothesisId"], []) if r["document_id"] in self.docs]
        out = []
        for doc_id in case["citedDocuments"]:
            mine = [r for r in rows if r["document_id"] == doc_id]
            facts = [self.evidence_fact(r) for r in mine if r["field_label"]]
            hint = next((r["entry_number"] for r in mine if r["entry_number"]), None)
            out.append(self.doc_view(settings, doc_id, hint, facts))
        return out


# ---------------------------------------------------------------------------- person mapping
def _status(m: Model, pid: str, cases: List[Dict[str, Any]]) -> Tuple[str, Optional[str]]:
    """(UI status, clearance reason). Engine verdicts only; no case and no record means unproven."""
    if any(c["storedStatus"] == "accused" for c in cases):
        return "accused", None
    if any(c["status"] == "accusable" for c in cases):
        return "ready", None
    if cases and all(c["status"] in ("vetoed", "dropped") for c in cases):
        notes = []
        for c in cases:
            veto = c["vetoes"][0] if c["vetoes"] else None
            notes.append(f"hypothesis {c['hypothesisId']} {c['status']}"
                         + (f": {veto['kind']} ({veto['note']})" if veto else ""))
        return "cleared", "; ".join(notes)
    if cases:
        return "unproven", None
    records = m.roles_by_person.get(pid, [])
    if records and all(verdict in ("cleared", "did_their_job") for _, _, verdict, _ in records):
        reasons = []
        for hid, role, verdict, reason in records[:3]:
            case = m.cases.get(hid)
            on = f"{m.who(case['personId'])} x {case['party'] or case['act']}" if case else f"hypothesis {hid}"
            reasons.append(f"{role} on {on} (hypothesis {hid}): {verdict.replace('_', ' ')}"
                           + (f": {reason}" if reason else ""))
        return "cleared", "; ".join(reasons)
    return "unproven", None


def person_view(m: Model, stats: LedgerStats, pid: str) -> Dict[str, Any]:
    p = m.persons.get(pid)
    cases = m.person_cases(pid)
    lead = cases[0] if cases else None
    status, reason = _status(m, pid, cases)
    out: Dict[str, Any] = {
        "id": pid,
        "staffMatched": p is not None,
        "name": (p or {}).get("name") or "ID only",
        "employeeId": (p or {}).get("employee_no") or "",
        "role": (p or {}).get("title") or ("" if p else "ID only"),
        "department": (p or {}).get("department") or ("" if p else "ID only"),
        "site": (p or {}).get("site") or "",
        "managerId": (p or {}).get("manager_id") or "",
        "entriesPrepared": stats.prepared.get(pid, 0),
        "entriesApproved": stats.approved.get(pid, 0),
        "sampleEntries": stats.samples.get(pid, []),
        "coActors": [{"personId": other, "name": m.name(other) or "ID only",
                      "role": (m.persons.get(other) or {}).get("title") or "ID only",
                      "department": (m.persons.get(other) or {}).get("department") or "ID only",
                      "sharedEntries": n, "sampleEntry": first} for other, n, first in stats.pairs.get(pid, [])],
        "suspicion": lead["probability"] if lead else None,
        "severity": lead["severity"] if lead and lead["status"] not in ("vetoed", "dropped") else None,
        "status": status,
        "citedEntries": lead["citedEntries"][:MAX_ACCUSE_ENTRIES] if lead else [],
        "citedDocuments": lead["citedDocuments"][:MAX_ACCUSE_DOCUMENTS] if lead else [],
        "isFixture": False,
        "hypothesisId": lead["hypothesisId"] if lead else None,
        "caseCount": len(cases),
        "caseStatus": lead["status"] if lead else None,
        "exposure": lead["exposure"]["amount"] if lead else None,
        "proofSlotsFilled": lead["proofSlotsFilled"] if lead else None,
        "nextEmptySlot": lead["nextEmptySlot"] if lead else None,
    }
    if lead:
        missing = [s["slot"] for s in lead["slots"] if not s["filled"]]
        target = f"{lead['act']} x {lead['party']}" if lead["party"] else lead["act"]
        out["summary"] = (f"{_human(target)}: proof {lead['proofSlotsFilled']}/5"
                          + (f" ({', '.join(missing)} empty)" if missing else " (all slots filled)")
                          + f", exposure {lead['exposure']['amount']:,.2f} over {lead['exposure']['entryCount']} entries"
                          + (f", e.g. {lead['citedEntries'][0]}" if lead["citedEntries"] else ""))
    if reason:
        out["clearanceReason"] = reason
        if not lead:
            out["summary"] = reason
    return out


def _engine_people(m: Model, stats: LedgerStats) -> List[Dict[str, Any]]:
    """Persons the engine has an opinion on (a case with provenance, or a role-record clearance), lead first."""
    out = [person_view(m, stats, pid) for pid in m.persons]
    out = [p for p in out if p["caseCount"] or p["status"] != "unproven"]
    weight = {"ready": 0, "accused": 1, "unproven": 2, "cleared": 3}
    return sorted(out, key=lambda p: (weight[p["status"]], -(p["suspicion"] or 0.0), p["id"]))


def counterparty_leads(m: Model) -> List[Dict[str, Any]]:
    """Hypotheses whose person is not in the person table (party:* placeholders): leads, never accusable."""
    out = []
    for case in m.cases.values():
        if case["isPerson"] or not case["hasProvenance"]:
            continue
        out.append({k: case[k] for k in ("hypothesisId", "personId", "act", "party", "status", "probability",
                                         "proofSlotsFilled", "nextEmptySlot", "citedEntries", "citedDocuments",
                                         "exposure", "severity")})
    return sorted(out, key=lambda c: -c["probability"])


# ---------------------------------------------------------------------------- plan, usage, accusations
def _plan_rows(con: sqlite3.Connection, n: int = PLAN_ROWS) -> Tuple[List[Dict[str, Any]], Optional[str]]:
    """(planner rows as dicts, note when the planner could not run). Cached until evidence or requests change."""
    key = tuple(con.execute(
        "SELECT (SELECT COUNT(*) FROM evidence), (SELECT MAX(id) FROM evidence), (SELECT COUNT(*) FROM request_log),"
        " (SELECT COUNT(*) FROM document), (SELECT COUNT(*) FROM entry_document), (SELECT COUNT(*) FROM hypothesis),"
        " (SELECT COUNT(*) FROM hypothesis WHERE status IN ('accused', 'dropped'))").fetchone()) + (n,)
    with _STATE_LOCK:
        if key in _PLAN_CACHE:
            return _PLAN_CACHE[key], None
    try:
        planner = importlib.import_module(PLANNER_MODULE)
        rows = [api.jsonable(r) for r in planner.plan(con, n)]
    except Exception as exc:   # the planner is being edited or broken: show no plan, say why
        return [], f"planner unavailable: {type(exc).__name__}: {exc}"
    rows = [r for r in rows if isinstance(r, dict) and r.get("entry_number")]
    with _STATE_LOCK:
        _PLAN_CACHE.clear()
        _PLAN_CACHE[key] = rows
    return rows, None


def _queue_item(m: Model, row: Mapping[str, Any], top: float) -> Dict[str, Any]:
    person = row.get("person") or None
    hid = row.get("hypothesis_id")
    target = (f"hypothesis {hid}: {m.who(person)}" + (f" x {row.get('party')}" if row.get("party") else "")
              if hid is not None else "exploration (no hypothesis)")
    kinds = list(row.get("kinds_expected") or [])
    score = float(row.get("score") or 0.0)
    return {
        "id": f"plan-{row['entry_number']}",
        "entryNumber": row["entry_number"],
        "personId": person,
        "personName": m.name(person),
        "rationale": f"Wants {row.get('slot')} ({target}). {row.get('reason') or ''}"
                     + (f" Expects: {', '.join(kinds)}." if kinds else ""),
        "expectedGain": round(score / top, 3) if top > 0 else 0.0,   # planner score relative to the best row
        "status": "queued",
        "isFixture": False,
        "hypothesisId": hid,
        "slot": row.get("slot"),
        "score": score,
        "entryType": row.get("entry_type"),
        "link": row.get("link"),
        "kindsExpected": kinds,
    }


def _accusations(con: sqlite3.Connection) -> List[Dict[str, Any]]:
    if not _table_exists(con, ACCUSE_LOG):
        return []
    return [dict(r) for r in con.execute(f"SELECT * FROM {ACCUSE_LOG} ORDER BY id")]


def _accusation_view(m: Model, row: Mapping[str, Any]) -> Dict[str, Any]:
    payload = json.loads(row["payload"] or "{}")
    response = json.loads(row["response"] or "null") if row["response"] else None
    ok = row["http_status"] is not None and 200 <= int(row["http_status"]) < 300
    out: Dict[str, Any] = {
        "id": f"acc-{row['id']}",
        "personId": row["person_id"],
        "personName": payload.get("name") or m.name(row["person_id"]) or row["person_id"],
        "entryNumbers": payload.get("transaction_ids") or [],
        "documentIds": payload.get("document_ids") or [],
        "reasoning": payload.get("reasoning") or "",
        "status": "standing" if ok else "draft",
        "isFixture": False,
        "hypothesisId": row["hypothesis_id"],
        "httpStatus": row["http_status"],
        "sentAt": _iso(row["sent_at"]),
        "response": response,
    }
    if ok and isinstance(response, dict) and response.get("correct") is not None:
        out["practiceResult"] = {"correct": bool(response.get("correct")),
                                 "entriesMatched": int(response.get("entries_matched") or 0),
                                 "entriesCited": int(response.get("entries_cited") or len(out["entryNumbers"]))}
    return out


def _cortea_units(data: Any) -> Optional[int]:
    """metered_units from a Cortea usage body (top level or under 'usage')."""
    if not isinstance(data, dict):
        return None
    for holder in (data, data.get("usage") if isinstance(data.get("usage"), dict) else {}):
        value = holder.get("metered_units") if isinstance(holder, dict) else None
        if isinstance(value, (int, float)):
            return int(value)
    return None


def usage_view(settings: Any, con: sqlite3.Connection, live: bool, total_entries: int) -> Dict[str, Any]:
    # Entries asked for or held: requests made through cortea_client directly (outside the planner or
    # this API) cache documents but write no request_log row, so count both, as the planner does.
    local = int(con.execute("SELECT COUNT(*) FROM (SELECT entry_number FROM entry_document"
                            " UNION SELECT entry_number FROM request_log)").fetchone()[0])
    out: Dict[str, Any] = {
        "meteredUnits": local,
        "requestsThisMinute": RATE.count(),
        "maxRequestsPerMinute": MAX_REQUESTS_PER_MINUTE,
        "inFlight": RATE.in_flight,
        "maxInFlight": MAX_IN_FLIGHT,
        "naiveBaselineUnits": total_entries,
        "liveApi": live,
        "unitsSource": "request_log",
        "localUnits": local,
        "entriesWithDocuments": int(con.execute("SELECT COUNT(DISTINCT entry_number) FROM entry_document").fetchone()[0]),
        "documentsHeld": int(con.execute("SELECT COUNT(*) FROM document").fetchone()[0]),
    }
    if live:
        cached = _USAGE_CACHE.get(settings.dataset)
        if cached is None or time.monotonic() - cached[0] > USAGE_CACHE_S:
            try:
                RATE.add()
                data = _live_usage(settings.dataset)
                cached = (time.monotonic(), data if isinstance(data, dict) else {"raw": data})
            except (Exception, SystemExit) as exc:   # the client exits on a missing token
                cached = (time.monotonic(), {"error": f"{type(exc).__name__}: {exc}"})
            _USAGE_CACHE[settings.dataset] = cached
        units = _cortea_units(cached[1])
        out["corteaUsage"] = cached[1]
        if units is not None:
            out["meteredUnits"], out["unitsSource"] = units, "cortea"
    return out


# ---------------------------------------------------------------------------- ledger rows
_ENTRY_COLS = ("e.entry_number, e.posting_date, e.source, e.document_number, e.memo, e.amount, e.preparer_id,"
               " e.approver_id")


def ledger_rows(con: sqlite3.Connection, entry_rows: Sequence[sqlite3.Row]) -> List[Dict[str, Any]]:
    """LedgerRowSummary for each entry row; account and line id come from the entry's first line."""
    numbers = [r["entry_number"] for r in entry_rows]
    first: Dict[str, Tuple[str, str]] = {}
    count: Dict[str, int] = defaultdict(int)
    for chunk in _chunks(numbers):
        for number, line_id, account in con.execute(
                f"SELECT entry_number, line_id, account FROM line WHERE entry_number IN ({','.join('?' * len(chunk))})"
                f" ORDER BY entry_number, line_id", chunk):
            count[number] += 1
            first.setdefault(number, (line_id, account))
    out = []
    for r in entry_rows:
        line_id, account = first.get(r["entry_number"], ("", ""))
        prep, appr = r["preparer_id"] or "", r["approver_id"] or ""
        out.append({"entryNumber": r["entry_number"], "lineId": line_id, "date": r["posting_date"] or "",
                    "source": r["source"] or "", "documentNumber": r["document_number"] or "",
                    "account": account or "", "amount": float(r["amount"] or 0.0), "preparerId": prep,
                    "approverId": appr, "memo": r["memo"] or "", "lineCount": count.get(r["entry_number"], 0),
                    "selfApproved": bool(prep and prep == appr)})
    return out


# ---------------------------------------------------------------------------- endpoints
@dataclass
class Ctx:
    settings: Any
    con: sqlite3.Connection
    query: Dict[str, List[str]]
    body: bytes
    headers: Mapping[str, str]
    live: bool
    args: Tuple[str, ...] = field(default_factory=tuple)

    def json_body(self) -> Dict[str, Any]:
        if not self.body:
            raise ApiError(400, "a JSON body is required")
        try:
            data = json.loads(self.body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError):
            raise ApiError(400, "the body is not valid JSON") from None
        if not isinstance(data, dict):
            raise ApiError(400, "the body must be a JSON object")
        return data


def command_center(ctx: Ctx) -> Dict[str, Any]:
    m = Model(ctx.con, ctx.settings.dataset)
    stats = ledger_stats(ctx.settings, ctx.con)
    rows, plan_note = _plan_rows(ctx.con)
    top = rows[0] if rows else None
    next_best = None
    if top:
        next_best = {"id": f"plan-{top['entry_number']}", "personId": top.get("person") or None,
                     "personName": m.name(top.get("person")), "candidateEntryNumbers": [top["entry_number"]],
                     "cachedEntryNumbers": [], "rationale": top.get("reason") or "", "estimatedUnits": 1,
                     "expectedGain": 1.0, "isFixture": False, "hypothesisId": top.get("hypothesis_id"),
                     "slot": top.get("slot")}
    by_status: Dict[str, int] = defaultdict(int)
    for case in m.cases.values():
        by_status[case["status"]] += 1
    lead_cases = [c for c in sorted(m.cases.values(), key=lambda c: c["rank"]) if c["isPerson"] and c["hasProvenance"]]
    activity: List[Dict[str, Any]] = []
    if lead_cases:
        last = ctx.con.execute("SELECT MAX(created_at) FROM evidence").fetchone()[0]   # when the detectors last wrote
        activity.append({
            "id": "engine-sync", "timestamp": _iso(last), "kind": "engine_sync", "actor": "Engine",
            "summary": f"Replayed {len(m.cases)} hypotheses ("
                       + ", ".join(f"{n} {s}" for s, n in sorted(by_status.items())) + "); top lead "
                       + f"{m.who(lead_cases[0]['personId'])}, proof {lead_cases[0]['proofSlotsFilled']}/5.",
            "entryNumbers": lead_cases[0]["citedEntries"][:3], "documentIds": lead_cases[0]["citedDocuments"][:3],
            "unitsDelta": 0, "isFixture": False})
    for r in ctx.con.execute("SELECT entry_number, hypothesis_id, reason, expected_slot, requested_at FROM request_log"
                             " ORDER BY requested_at DESC, entry_number LIMIT ?", (ACTIVITY_LIMIT,)):
        activity.append({"id": f"req-{r['entry_number']}", "timestamp": _iso(r["requested_at"]), "kind": "pbc_requested",
                         "actor": "Request planner", "summary": f"Requested {r['entry_number']}"
                         + (f" for hypothesis {r['hypothesis_id']} ({r['expected_slot']})" if r["hypothesis_id"] else "")
                         + (f": {r['reason']}" if r["reason"] else ""),
                         "entryNumbers": [r["entry_number"]], "unitsDelta": 1, "isFixture": False})
    for row in _accusations(ctx.con)[-ACTIVITY_LIMIT:]:
        acc = _accusation_view(m, row)
        activity.append({"id": acc["id"], "timestamp": acc["sentAt"], "kind": "accusation_sent", "actor": "Auditor",
                         "summary": f"Accusation of {acc['personName']} (hypothesis {acc['hypothesisId']}): HTTP "
                                    f"{acc['httpStatus']}", "entryNumbers": acc["entryNumbers"][:5],
                         "documentIds": acc["documentIds"][:5], "unitsDelta": 0, "isFixture": False})
    out = {
        "engineConnected": True,
        "isFixtureData": False,
        "ledgerSummary": stats.summary,
        "usage": usage_view(ctx.settings, ctx.con, ctx.live, stats.total),
        "people": _engine_people(m, stats),
        "nextBestRequest": next_best,
        "activity": activity,
        "counterpartyLeads": counterparty_leads(m),
        "hypothesesByStatus": dict(by_status),
    }
    if plan_note:
        out["planNote"] = plan_note
    return out


def people(ctx: Ctx) -> Dict[str, Any]:
    m = Model(ctx.con, ctx.settings.dataset)
    stats = ledger_stats(ctx.settings, ctx.con)
    rows = [person_view(m, stats, pid) for pid in [*m.persons, *stats.ledger_only]]
    rows.sort(key=lambda p: (-(p["entriesPrepared"] + p["entriesApproved"]), p["id"]))   # as the fixture file
    return {"engineConnected": True, "isFixtureData": False, "sourceLedger": stats.summary["sourceFile"],
            "sourceStaff": f"data/{ctx.settings.dataset}/engine.sqlite (person)", "people": rows}


def _reasoning_draft(con: sqlite3.Connection, hid: int) -> Optional[str]:
    """Offline template text for a hypothesis (marked DRAFT, NOT ACCUSABLE when it is not). No model call."""
    try:
        llm = importlib.import_module(LLM_MODULE)
        return str(llm.write_reasoning(con, hid, require_accusable=False))
    except Exception:   # the writer is unavailable or refuses: the UI keeps its own draft
        return None


def person_dossier(ctx: Ctx) -> Dict[str, Any]:
    pid = ctx.args[0]
    m = Model(ctx.con, ctx.settings.dataset)
    stats = ledger_stats(ctx.settings, ctx.con)
    if pid not in m.persons and pid not in stats.ledger_only:
        raise ApiError(404, f"no person {pid}")
    person = person_view(m, stats, pid)
    cases = m.person_cases(pid)
    signals: List[Dict[str, Any]] = []
    documents: List[Dict[str, Any]] = []
    seen_docs: Set[str] = set()
    for i, case in enumerate(cases):
        signals += m.signals(case, None if i == 0 else OTHER_CASE_SIGNALS)
        for doc in m.case_documents(ctx.settings, case):
            if doc["id"] not in seen_docs:
                seen_docs.add(doc["id"])
                documents.append(doc)
    why: List[Dict[str, Any]] = []
    listed: Set[str] = {pid}
    for case in cases:
        cited = sorted(case["citedEntries"])[:900]   # SQLite parameter limit
        for rec in case["roleRecords"]:
            other = rec["personId"]
            if other in listed:
                continue
            listed.add(other)
            shared = [e for e, in ctx.con.execute(
                f"SELECT entry_number FROM entry WHERE (preparer_id = ? OR approver_id = ?) AND entry_number IN "
                f"({','.join('?' * len(cited))}) ORDER BY entry_number", (other, other, *cited))] if cited else []
            p = m.persons.get(other) or {}
            why.append({"personId": other, "name": p.get("name") or other, "role": p.get("title") or "ID only",
                        "department": p.get("department") or "ID only", "sharedEntries": len(shared),
                        "sampleEntry": shared[0] if shared else (case["citedEntries"][0] if case["citedEntries"] else ""),
                        "reasonNotBlamed": f"Engine verdict on hypothesis {case['hypothesisId']}: {rec['roleOnCase']}, "
                                           f"{rec['verdict'].replace('_', ' ')}" + (f": {rec['reason']}" if rec["reason"] else "."),
                        "isFixture": False, "verdict": rec["verdict"], "hypothesisId": case["hypothesisId"]})
    for co in person["coActors"]:
        if co["personId"] in listed:
            continue
        listed.add(co["personId"])
        own = m.person_cases(co["personId"])
        reason = (f"Shares {co['sharedEntries']} ledger entries with {pid} as preparer or approver. They have their own "
                  f"{own[0]['status']} lead (hypothesis {own[0]['hypothesisId']}, proof {own[0]['proofSlotsFilled']}/5): not cleared."
                  if own else
                  f"Shares {co['sharedEntries']} ledger entries with {pid} as preparer or approver; no evidence row or "
                  f"hypothesis names them (no engine verdict either way).")
        why.append({**co, "reasonNotBlamed": reason, "isFixture": False, "verdict": None})
    standing = None
    for row in reversed(_accusations(ctx.con)):
        if row["person_id"] == pid and row["http_status"] is not None and 200 <= int(row["http_status"]) < 300:
            standing = _accusation_view(m, row)
            break
    rows, plan_note = _plan_rows(ctx.con)
    plan_rows = [r for r in rows if r.get("person") == pid]
    top = float(rows[0].get("score") or 0.0) if rows else 0.0
    lead = cases[0] if cases else None
    out = {
        "engineConnected": True,
        "isFixtureData": False,
        "person": person,
        "signals": signals,
        "documents": documents,
        "whyNotThem": why,
        "standingAccusation": standing,
        "cases": cases,
        "accusableHypothesisId": next((c["hypothesisId"] for c in cases if c["status"] == "accusable"), None),
        "reasoningDraft": _reasoning_draft(ctx.con, lead["hypothesisId"]) if lead else None,
        "requestPlan": [_queue_item(m, r, top) for r in plan_rows],
    }
    if plan_note:
        out["planNote"] = plan_note
    return out


def ledger(ctx: Ctx) -> Dict[str, Any]:
    q = ctx.query
    flt = _param(q, "filter", "all") or "all"
    if flt not in LEDGER_FILTERS:
        raise ApiError(400, f"unknown filter {flt!r}; use one of {', '.join(LEDGER_FILTERS)}")
    source = _param(q, "source", "all") or "all"
    needle = _param(q, "q").strip()
    offset = _int(q, "offset", 0, 0, 10 ** 9)
    limit = _int(q, "limit", LEDGER_DEFAULT_LIMIT, 1, LEDGER_MAX_LIMIT)
    where: List[str] = []
    args: List[Any] = []
    if flt == "post-2025":
        where.append("e.posting_date > ?")
        args.append(POST_PERIOD_AFTER)
    elif flt == "self-approved":
        where.append("e.preparer_id IS NOT NULL AND e.preparer_id != '' AND e.preparer_id = e.approver_id")
    elif flt == "no-approver":
        where.append("(e.approver_id IS NULL OR e.approver_id = '')")
    elif flt == "general-journal":
        where.append("e.source = ?")
        args.append(GENERAL_JOURNAL_SOURCE)
    if source != "all":
        where.append("e.source = ?")
        args.append(source)
    if needle:
        like = "%" + needle.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        cols = ("e.entry_number", "e.memo", "e.document_number", "e.preparer_id", "e.approver_id", "e.posting_date",
                "e.party_name")
        where.append("(" + " OR ".join(f"{c} LIKE ? ESCAPE '\\'" for c in cols)
                     + " OR EXISTS (SELECT 1 FROM line l WHERE l.entry_number = e.entry_number AND l.account LIKE ?"
                       " ESCAPE '\\'))")
        args += [like] * (len(cols) + 1)
    clause = (" WHERE " + " AND ".join(where)) if where else ""
    stats = ledger_stats(ctx.settings, ctx.con)
    filtered = int(ctx.con.execute(f"SELECT COUNT(*) FROM entry e{clause}", args).fetchone()[0]) if where else stats.total
    entry_rows = ctx.con.execute(f"SELECT {_ENTRY_COLS} FROM entry e{clause} ORDER BY e.entry_number LIMIT ? OFFSET ?",
                                 [*args, limit, offset]).fetchall()
    rows = ledger_rows(ctx.con, entry_rows)
    return {"dataset": ctx.settings.dataset, "sourceFile": stats.summary["sourceFile"], "totalCount": stats.total,
            "filteredCount": filtered, "sources": stats.sources, "rows": rows, "offset": offset, "limit": limit,
            "truncated": offset + len(rows) < filtered}


def usage(ctx: Ctx) -> Dict[str, Any]:
    return usage_view(ctx.settings, ctx.con, ctx.live, ledger_stats(ctx.settings, ctx.con).total)


def request_plan(ctx: Ctx) -> Dict[str, Any]:
    n = _int(ctx.query, "n", PLAN_ROWS, 1, 200)
    m = Model(ctx.con, ctx.settings.dataset)
    rows, plan_note = _plan_rows(ctx.con, max(n, PLAN_ROWS))
    top = float(rows[0].get("score") or 0.0) if rows else 0.0
    out = {"engineConnected": True, "isFixtureData": False, "items": [_queue_item(m, r, top) for r in rows[:n]],
           "liveApi": ctx.live}
    if plan_note:
        out["planNote"] = plan_note
    return out


def entry_evidence(ctx: Ctx) -> Dict[str, Any]:
    """One entry, every held document for it with its parsed fields, and the evidence rows that cite it."""
    number = ctx.args[0]
    row = ctx.con.execute(f"SELECT {_ENTRY_COLS} FROM entry e WHERE e.entry_number = ?", (number,)).fetchone()
    if row is None:
        raise ApiError(404, f"no entry {number}")
    m = Model(ctx.con, ctx.settings.dataset)
    cited = [r for rows in m.rows.values() for r in rows if r["entry_number"] == number or number in note_entries(r["note"])]
    doc_ids = [d for d, in ctx.con.execute(
        "SELECT ed.document_id FROM entry_document ed JOIN document d USING (document_id) WHERE ed.entry_number = ?"
        " ORDER BY d.kind, ed.document_id", (number,))]
    by_doc: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for rows in m.rows.values():
        for r in rows:
            if r["document_id"] in doc_ids and r["field_label"]:
                by_doc[r["document_id"]].append(r)
    documents = []
    for doc_id in doc_ids:
        facts: List[Dict[str, Any]] = []
        matched: Set[int] = set()
        context: List[Dict[str, Any]] = []
        extra = 0
        for f in ctx.con.execute("SELECT id, section, row_index, label, value FROM doc_field WHERE document_id = ?"
                                 " ORDER BY id", (doc_id,)):
            hits = [r for r in by_doc.get(doc_id, []) if _norm(r["field_label"]) == _norm(f["label"])
                    and _norm(r["field_value"]) == _norm(f["value"])]
            label = (f"{f['section']} / " if f["section"] else "") + f["label"] \
                + (f" (row {f['row_index'] + 1})" if f["row_index"] is not None else "")
            if hits:
                fact = m.evidence_fact(hits[0])
                fact.update({"id": f"f-{f['id']}", "label": label, "value": f["value"] or "",
                             "evidenceIds": [h["id"] for h in hits]})
                matched.update(h["id"] for h in hits)
                facts.append(fact)
            elif len(context) < FACTS_CONTEXT_LIMIT:
                context.append({"id": f"f-{f['id']}", "label": label, "value": f["value"] or "", "relation": "context"})
            else:
                extra += 1
        facts = [m.evidence_fact(r) for r in by_doc.get(doc_id, []) if r["id"] not in matched] + facts
        view = m.doc_view(ctx.settings, doc_id, number, facts + context, csv_preview=True)
        view["factsTruncated"] = extra
        documents.append(view)
    plan_rows, _ = _plan_rows(ctx.con)
    top = float(plan_rows[0].get("score") or 0.0) if plan_rows else 0.0
    planned = next((_queue_item(m, r, top) for r in plan_rows if r["entry_number"] == number), None)
    requested = ctx.con.execute("SELECT hypothesis_id, reason, expected_slot, requested_at FROM request_log"
                                " WHERE entry_number = ?", (number,)).fetchone()
    return {
        "engineConnected": True,
        "isFixtureData": False,
        "entry": ledger_rows(ctx.con, [row])[0],
        "lines": [dict(r) for r in ctx.con.execute(
            "SELECT line_id AS lineId, account, debit, credit FROM line WHERE entry_number = ? ORDER BY line_id", (number,))],
        "documents": documents,
        "held": bool(doc_ids),
        "cached": _is_cached(ctx.settings, ctx.con, number),
        "requested": ({"hypothesisId": requested["hypothesis_id"], "reason": requested["reason"],
                       "expectedSlot": requested["expected_slot"], "requestedAt": _iso(requested["requested_at"])}
                      if requested else None),
        "evidence": [{"id": r["id"], "hypothesisId": r["hypothesis_id"],
                      "personId": m.cases.get(r["hypothesis_id"], {}).get("personId"),
                      "personName": m.cases.get(r["hypothesis_id"], {}).get("personName"),
                      "kind": r["kind"], "slot": r["slot"], "documentId": r["document_id"],
                      "fieldLabel": r["field_label"], "fieldValue": r["field_value"],
                      "note": _note_text(r["note"]) or None} for r in cited],
        "plannedRequest": planned,
    }


def document_view_raw(ctx: Ctx) -> RawFile:
    """A held PDF or image for the browser's viewer; anything else is sent with CSP sandbox like /api/.../raw."""
    doc_id = ctx.args[0]
    row = ctx.con.execute("SELECT content_type, filename, path FROM document WHERE document_id = ?", (doc_id,)).fetchone()
    if row is None:
        raise ApiError(404, f"no document {doc_id}")
    path = _doc_path(ctx.settings, row["path"])
    if path is None:
        raise ApiError(404, f"document {doc_id} has no file inside the documents folder")
    ctype = row["content_type"] or "application/octet-stream"
    return RawFile(path.read_bytes(), ctype, sandbox=not ctype.lower().startswith(VIEWABLE_UNSANDBOXED))


# -- the two live POSTs
def _require_live(ctx: Ctx, what: str) -> None:
    if not ctx.live:
        raise ApiError(403, f"{what} refused: this server was not started with --live, so it never contacts "
                            f"Cortea. Restart with: python3 -m engine.api {ctx.settings.dataset} --live")


def _is_cached(settings: Any, con: sqlite3.Connection, entry: str) -> bool:
    """True when we already asked for or hold this entry: request_log, entry_document or the client's cache file."""
    if con.execute("SELECT 1 FROM request_log WHERE entry_number = ? UNION ALL SELECT 1 FROM entry_document"
                   " WHERE entry_number = ? LIMIT 1", (entry, entry)).fetchone():
        return True
    return (_pbc_dir(settings) / f"{entry}.json").is_file()


def pbc(ctx: Ctx) -> Dict[str, Any]:
    _require_live(ctx, "Document request")
    key = (ctx.headers.get("Idempotency-Key") or "").strip()
    if not IDEMPOTENCY_KEY.match(key):
        raise ApiError(400, "header Idempotency-Key is required (1 to 128 printable ASCII characters)")
    body = ctx.json_body()
    ids = body.get("transaction_ids")
    if not isinstance(ids, list) or not ids or not all(isinstance(i, str) and i.strip() for i in ids):
        raise ApiError(400, "transaction_ids must be a non-empty list of entry numbers")
    ids = list(dict.fromkeys(i.strip() for i in ids))
    if len(ids) > MAX_PBC_IDS:
        raise ApiError(400, f"at most {MAX_PBC_IDS} transaction ids per request (team rule); got {len(ids)}")
    with _STATE_LOCK:
        seen = _BATCHES.get(key)
    if seen is not None:
        if seen[0] != tuple(ids):
            raise ApiError(409, "this Idempotency-Key was already used for other transaction ids")
        return {**seen[1], "replayed": True}
    unknown = [i for i in ids if not ctx.con.execute("SELECT 1 FROM entry WHERE entry_number = ?", (i,)).fetchone()]
    if unknown:
        raise ApiError(400, f"not in the ledger, nothing requested: {', '.join(unknown)}")
    if not _LIVE_LOCK.acquire(timeout=1):
        raise ApiError(429, "another live request is running; try again in a moment")
    try:
        cached = [i for i in ids if _is_cached(ctx.settings, ctx.con, i)]
        todo = [i for i in ids if i not in cached]
        if todo and RATE.count() + len(todo) * 4 > RATE_GUARD:
            raise ApiError(429, f"rate guard: this server made {RATE.count()} Cortea calls in the last minute")
        plan_rows, _ = _plan_rows(ctx.con)
        planned = {r["entry_number"]: r for r in plan_rows}
        results = []
        for entry in todo:
            RATE.in_flight += 1
            try:
                response, fresh = _live_pbc(ctx.settings.dataset, entry)
            except (Exception, SystemExit) as exc:   # the client exits on a missing token or exhausted retries
                results.append({"entryNumber": entry, "error": f"{type(exc).__name__}: {exc}", "fresh": False})
                break
            finally:
                RATE.in_flight -= 1
            docs = [d.get("document_id") for d in response.get("documents", []) if isinstance(d, dict)]
            RATE.add(1 + len(docs))
            status = response.get("_http_status", 200)
            note = "" if status == 200 else f" [HTTP {status} {response.get('code', '')} {response.get('reason', '')}]"
            row = planned.get(entry, {})
            reason = (row.get("reason") or "requested from the UI") + note + f" [UI batch {key}]"
            ctx.con.execute("INSERT OR IGNORE INTO request_log (entry_number, hypothesis_id, reason, expected_slot)"
                            " VALUES (?,?,?,?)", (entry, row.get("hypothesis_id"), reason, row.get("slot")))
            ctx.con.commit()
            results.append({"entryNumber": entry, "httpStatus": status, "fresh": bool(fresh), "documents": docs,
                            "unavailable": len(response.get("unavailable", []) or []),
                            "code": response.get("code"), "reason": response.get("reason")})
        refreshed: Dict[str, Any] = {}
        if any(r.get("fresh") or r.get("documents") for r in results):
            try:
                refreshed = _refresh(ctx.con, ctx.settings.dataset) or {}
            except Exception as exc:   # documents arrived but could not be parsed: say so, the request stands
                refreshed = {"error": f"{type(exc).__name__}: {exc}"}
            with _STATE_LOCK:
                _PLAN_CACHE.clear()
    finally:
        _LIVE_LOCK.release()
    _USAGE_CACHE.pop(ctx.settings.dataset, None)
    result = {"requested": [r["entryNumber"] for r in results if "error" not in r], "skippedCached": cached,
              "unitsSpent": sum(1 for r in results if r.get("fresh") and r.get("documents")),
              "dryRun": False, "idempotencyKey": key, "results": results, "refresh": refreshed}
    with _STATE_LOCK:
        _BATCHES[key] = (tuple(ids), result)
    return result


def _ensure_accuse_log(con: sqlite3.Connection) -> None:
    con.execute(f"CREATE TABLE IF NOT EXISTS {ACCUSE_LOG} ("
                "id INTEGER PRIMARY KEY AUTOINCREMENT, dataset TEXT NOT NULL, hypothesis_id INTEGER NOT NULL,"
                " person_id TEXT NOT NULL, idempotency_key TEXT NOT NULL, payload TEXT NOT NULL,"
                " http_status INTEGER, response TEXT, sent_at TEXT NOT NULL DEFAULT (datetime('now')))")
    con.commit()


def build_accusation(con: sqlite3.Connection, hid: int) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    """(Cortea payload, case) for an accusable hypothesis; ApiError when it is not accusable or incomplete."""
    m = Model(con)
    case = m.cases.get(hid)
    if case is None:
        raise ApiError(404, f"no hypothesis {hid}")
    if case["storedStatus"] == "accused":
        raise ApiError(409, f"hypothesis {hid} is already accused")
    if case["status"] != "accusable" or not case["isPerson"]:
        empty = [s["slot"] for s in case["slots"] if not s["filled"]]
        raise ApiError(409, f"hypothesis {hid} is {case['status']}, not accusable"
                            + (f" (empty slots: {', '.join(empty)})" if empty else "")
                            + (f" ({len(case['vetoes'])} veto)" if case["vetoes"] else "")
                            + ": no accusation is sent")
    person = m.persons[case["personId"]]
    entries = case["citedEntries"][:MAX_ACCUSE_ENTRIES]
    documents = case["citedDocuments"][:MAX_ACCUSE_DOCUMENTS]
    if not entries or not documents:
        raise ApiError(409, f"hypothesis {hid} cites {len(entries)} entries and {len(documents)} held documents;"
                            f" an accusation needs at least one of each")
    llm = importlib.import_module(LLM_MODULE)
    try:
        text = str(llm.write_reasoning(con, hid))
    except ValueError as exc:
        raise ApiError(409, f"reasoning refused: {exc}") from None
    low, high = REASONING_CHARS
    if not low <= len(text) <= high:
        raise ApiError(409, f"reasoning is {len(text)} characters, outside {low}..{high}")
    payload = {"name": person["name"], "employee_id": person.get("employee_no") or person["person_id"],
               "transaction_ids": entries, "document_ids": documents, "reasoning": text}
    return payload, case


def accuse(ctx: Ctx) -> Dict[str, Any]:
    _require_live(ctx, "Accusation")
    body = ctx.json_body()
    if body.get("confirm") is not True:
        raise ApiError(400, "an accusation needs \"confirm\": true in the body")
    raw = body.get("hypothesis_id", body.get("hypothesisId"))
    if isinstance(raw, bool) or not isinstance(raw, (int, str)) or not str(raw).strip().isdigit():
        raise ApiError(400, "hypothesis_id (an integer) is required: accusations are built from one hypothesis")
    hid = int(str(raw).strip())
    if not _LIVE_LOCK.acquire(timeout=1):
        raise ApiError(429, "another live request is running; try again in a moment")
    try:
        _ensure_accuse_log(ctx.con)
        sent = ctx.con.execute(f"SELECT id FROM {ACCUSE_LOG} WHERE hypothesis_id = ? AND http_status BETWEEN 200 AND 299",
                               (hid,)).fetchone()
        if sent:
            raise ApiError(409, f"hypothesis {hid} was already accused (log row {sent[0]})")
        payload, case = build_accusation(ctx.con, hid)
        key = hashlib.sha256(json.dumps({"dataset": ctx.settings.dataset, **payload}, sort_keys=True).encode()).hexdigest()
        cur = ctx.con.execute(f"INSERT INTO {ACCUSE_LOG} (dataset, hypothesis_id, person_id, idempotency_key, payload)"
                              " VALUES (?,?,?,?,?)", (ctx.settings.dataset, hid, case["personId"], key,
                                                      json.dumps(payload, ensure_ascii=False)))
        ctx.con.commit()
        log_id = cur.lastrowid
        RATE.in_flight += 1
        try:
            RATE.add()
            status, response = _live_accuse(ctx.settings.dataset, payload, key)
        except (Exception, SystemExit) as exc:
            status, response = None, {"error": f"{type(exc).__name__}: {exc}"}
        finally:
            RATE.in_flight -= 1
        ctx.con.execute(f"UPDATE {ACCUSE_LOG} SET http_status = ?, response = ? WHERE id = ?",
                        (status, json.dumps(response, ensure_ascii=False), log_id))
        if status is not None and 200 <= status < 300:
            ctx.con.execute("UPDATE hypothesis SET status = 'accused' WHERE id = ?", (hid,))
        ctx.con.commit()
        row = ctx.con.execute(f"SELECT * FROM {ACCUSE_LOG} WHERE id = ?", (log_id,)).fetchone()
    finally:
        _LIVE_LOCK.release()
    view = _accusation_view(Model(ctx.con, ctx.settings.dataset), dict(row))
    if status is None or not 200 <= status < 300:
        detail = response.get("code") or response.get("error") or response.get("detail") if isinstance(response, dict) else response
        raise ApiError(502, f"Cortea did not accept the accusation (HTTP {status}): {detail}; logged as row {log_id}")
    return view


# ---------------------------------------------------------------------------- routing
_SEG = r"([^/]+)"
ROUTES: Tuple[Tuple[str, "re.Pattern[str]", Callable[[Ctx], Any], bool], ...] = tuple(
    (method, re.compile(f"^{pattern}/?$"), handler, write) for method, pattern, handler, write in (
        ("GET", "command-center", command_center, False),
        ("GET", "people", people, False),
        ("GET", f"people/{_SEG}", person_dossier, False),
        ("GET", "ledger", ledger, False),
        ("GET", "usage", usage, False),
        ("GET", "request-plan", request_plan, False),
        ("GET", f"entries/{_SEG}", entry_evidence, False),
        ("GET", f"documents/{_SEG}/raw", document_view_raw, False),
        ("POST", "pbc", pbc, True),
        ("POST", "accuse", accuse, True),
    ))


def dispatch(settings: Any, method: str, target: str, body: bytes = b"", headers: Optional[Mapping[str, str]] = None,
             live: bool = False) -> Any:
    """Route one /engine request and return a JSON-able value; raises ApiError."""
    parts = urlsplit(target)
    path = parts.path
    if not path.startswith(UI_PREFIX + "/"):
        raise ApiError(404, f"unknown path {path}: the UI contract is under {UI_PREFIX}/")
    dataset, _, rest = path[len(UI_PREFIX) + 1:].partition("/")
    dataset = unquote(dataset)
    if dataset != settings.dataset:
        raise ApiError(404, f"this server serves dataset {settings.dataset!r}, not {dataset!r}: start "
                            f"python3 -m engine.api {dataset} for that one")
    known = False
    for route_method, pattern, handler, write in ROUTES:
        match = pattern.match(rest)
        if not match:
            continue
        known = True
        if route_method != method:
            continue
        con = settings.connect(write)
        try:
            ctx = Ctx(settings, con, parse_qs(parts.query), body, headers or {}, live,
                      tuple(unquote(g) for g in match.groups()))
            return handler(ctx)
        finally:
            con.close()
    if known:
        raise ApiError(405, f"{method} is not allowed on {path}")
    raise ApiError(404, f"unknown endpoint {path}")


def handle(handler: Any, method: str) -> None:
    """Serve one /engine request on an engine.api Handler (reads the body, writes JSON)."""
    try:
        length = int(handler.headers.get("Content-Length") or 0)
        if length > MAX_BODY:
            handler.close_connection = True
            raise ApiError(413, "request body too large")
        body = handler.rfile.read(length) if length else b""
        result = dispatch(handler.settings, method, handler.path, body, handler.headers,
                          live=bool(getattr(handler, "live", False)))
        if isinstance(result, RawFile):
            handler._send(200, result.body, result.content_type, raw=result.sandbox)
        else:
            handler._json(200, result)
    except ApiError as exc:
        handler._json(exc.status, {"error": exc.message})
    except (BrokenPipeError, ConnectionResetError):
        pass
    except Exception as exc:   # a bug or a locked database: report it, keep serving
        print(f"error on {method} {handler.path}: {type(exc).__name__}: {exc}", file=sys.stderr)
        handler._json(500, {"error": f"{type(exc).__name__}: {exc}"})
