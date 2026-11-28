"""Read-mostly JSON HTTP API over the engine database, for the UI.

Standard library only (http.server). One SQLite connection per request; GET requests use
a read-only connection, so the UI cannot change engine state by reading. Scores, slots and
statuses are never stored: every response recomputes them with engine.evidence (replay, rank).
No endpoint calls the Cortea API or spends a unit, and this module never imports the client.

Run:   python3 -m engine.api <dataset> [--port 8800] [--host 127.0.0.1] [--check]
Docs:  docs/45_engine_api.md
"""
from __future__ import annotations

import argparse
import collections
import dataclasses
import importlib
import inspect
import json
import mimetypes
import pathlib
import re
import sqlite3
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Deque, Dict, List, Optional, Sequence, Tuple
from urllib.parse import parse_qs, quote, unquote, urlsplit

from engine import db, evidence as ev

# =====================================================================================
# CONFIG: every tunable lives here. Nothing below names a company, person or entry.
# =====================================================================================
DEFAULT_PORT = 8800
DEFAULT_HOST = "127.0.0.1"                 # local only; the UI runs on the same machine
PREFIX = "/api"
CORS_HOSTS = ("localhost", "127.0.0.1", "::1")   # browser origins allowed to read the API
DOCS_SUBDIR = ("pbc", "docs")              # raw files are served only from data/<dataset>/pbc/docs
DEFAULT_LIMIT = 50                         # /hypotheses and /plan when the query gives none
MAX_LIMIT = 1000
STATUSES = frozenset({"open", "accusable", "vetoed"}) | ev.FINAL_STATUSES   # values /hypotheses?status= accepts
MAX_BODY = 1_000_000                       # bytes read from a POST body
MAX_PAGE_LIMIT = 200                       # max ledger rows per page (never ship ~1M lines)
PLAN_MODULE, PLAN_FUNCTION = "engine.planner", "plan"
LLM_MODULE, LLM_FUNCTION = "engine.llm", "write_reasoning"
LIVE_MODULE = "engine.live_actions"
PLAN_COUNT_ARGS = ("n", "limit", "top", "count")   # the first name plan() accepts receives ?n=
# =====================================================================================


class ApiError(Exception):
    """An error with an HTTP status; the body is {"error": message}."""

    def __init__(self, status: int, message: str) -> None:
        super().__init__(message)
        self.status, self.message = status, message


@dataclasses.dataclass
class Raw:
    """A non-JSON response body (a document file)."""
    body: bytes
    content_type: str


@dataclasses.dataclass
class Settings:
    """Where the server reads from. Built from the dataset name, or from explicit paths in tests."""
    dataset: str
    db_path: pathlib.Path
    docs_dir: pathlib.Path
    live: bool = False

    @classmethod
    def for_dataset(cls, dataset: str, live: bool = False) -> "Settings":
        path = db.db_path(dataset)
        return cls(dataset, path, path.parent.joinpath(*DOCS_SUBDIR), live=live)

    def connect(self, write: bool = False) -> sqlite3.Connection:
        """A fresh connection for one request; read-only unless `write`."""
        if write:
            con = sqlite3.connect(self.db_path)
        else:
            con = sqlite3.connect(f"file:{quote(str(self.db_path))}?mode=ro", uri=True)
        con.row_factory = sqlite3.Row
        return con


def prepare(settings: Settings) -> None:
    """Apply the schema once at start, so every table exists before the first request."""
    if not settings.db_path.exists():
        raise FileNotFoundError(f"no database at {settings.db_path}: run the loader first")
    con = sqlite3.connect(settings.db_path)
    try:
        con.executescript(db.SCHEMA)
        db.migrate(con)
        con.commit()
    finally:
        con.close()


# ---------------------------------------------------------------------------- helpers
def _rows(con: sqlite3.Connection, sql: str, args: Sequence[object] = ()) -> List[Dict[str, Any]]:
    return [dict(r) for r in con.execute(sql, tuple(args))]


def _one(con: sqlite3.Connection, sql: str, args: Sequence[object] = ()) -> Optional[Dict[str, Any]]:
    row = con.execute(sql, tuple(args)).fetchone()
    return dict(row) if row is not None else None


def _int_param(query: Dict[str, List[str]], name: str, default: int) -> int:
    """A positive integer query parameter, capped at MAX_LIMIT; 400 when it is not a number."""
    text = (query.get(name) or [""])[0].strip()
    if not text:
        return default
    try:
        value = int(text)
    except ValueError:
        raise ApiError(400, f"query parameter {name} must be an integer, got {text!r}") from None
    if value < 1:
        raise ApiError(400, f"query parameter {name} must be 1 or more")
    return min(value, MAX_LIMIT)


def _path_int(text: str, what: str) -> int:
    try:
        return int(text)
    except ValueError:
        raise ApiError(400, f"{what} id must be an integer, got {text!r}") from None


def _people(con: sqlite3.Connection) -> Dict[str, Dict[str, Any]]:
    """person_id -> {id, name, title}."""
    return {r["person_id"]: {"id": r["person_id"], "name": r["name"], "title": r["title"]}
            for r in con.execute("SELECT person_id, name, title FROM person")}


def _person_ref(people: Dict[str, Dict[str, Any]], person_id: Optional[str]) -> Optional[Dict[str, Any]]:
    """{id, name, title} for display; name is null when the id is not in the directory."""
    if not person_id:
        return None
    return people.get(person_id) or {"id": person_id, "name": None, "title": None}


def effective_status(result: ev.Replay) -> str:
    """Stored status when it is final (accused, dropped), else the status computed by the replay."""
    return result.stored_status if result.stored_status in ev.FINAL_STATUSES else result.status


def _hypothesis_summary(result: ev.Replay, people: Dict[str, Dict[str, Any]], rank: Optional[int] = None
                        ) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "id": result.hypothesis_id,
        "person": _person_ref(people, result.person_id),
        "act": result.act,
        "party": result.party,
        "score_db": round(result.score_db, 2),
        "probability": round(result.probability, 4),
        "slots": {s: result.slots[s].filled for s in ev.SLOTS},
        "vetoes": len(result.vetoes),
        "status": effective_status(result),
        "computed_status": result.status,
        "stored_status": result.stored_status,
        "next_empty_slot": result.next_empty_slot,
    }
    if rank is not None:
        out["rank"] = rank
    return out


def _rank(con: sqlite3.Connection) -> List[ev.Replay]:
    try:
        return ev.rank(con)
    except ValueError as exc:      # e.g. the person table is empty, so there is no prior
        raise ApiError(409, f"cannot score hypotheses: {exc}") from None


def _replay(con: sqlite3.Connection, hypothesis_id: int) -> ev.Replay:
    try:
        return ev.replay(con, hypothesis_id)
    except KeyError:
        raise ApiError(404, f"no hypothesis {hypothesis_id}") from None
    except ValueError as exc:
        raise ApiError(409, f"cannot score hypothesis {hypothesis_id}: {exc}") from None


def jsonable(value: Any) -> Any:
    """Turn dataclasses, named tuples, rows, paths and sets into plain JSON values."""
    if dataclasses.is_dataclass(value) and not isinstance(value, type):
        return {f.name: jsonable(getattr(value, f.name)) for f in dataclasses.fields(value)}
    if isinstance(value, sqlite3.Row):
        return {k: jsonable(value[k]) for k in value.keys()}
    if isinstance(value, tuple) and hasattr(value, "_asdict"):
        return {k: jsonable(v) for k, v in value._asdict().items()}
    if isinstance(value, dict):
        return {str(k): jsonable(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [jsonable(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return sorted((jsonable(v) for v in value), key=str)
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _optional(module: str, function: str) -> Callable[..., Any]:
    """Import module.function at request time; 501 with a clear message when it is not there."""
    try:
        mod = importlib.import_module(module)
    except ImportError as exc:
        raise ApiError(501, f"{module} is not available on this server ({exc}); "
                            f"this endpoint works once {module}.{function} exists") from None
    fn = getattr(mod, function, None)
    if not callable(fn):
        raise ApiError(501, f"{module} has no function {function}")
    return fn


# ---------------------------------------------------------------------------- endpoints
def health(s: Settings, con: sqlite3.Connection, query: Dict[str, List[str]]) -> Dict[str, Any]:
    con.execute("SELECT 1").fetchone()
    return {"ok": True, "dataset": s.dataset}


def summary(s: Settings, con: sqlite3.Connection, query: Dict[str, List[str]]) -> Dict[str, Any]:
    def count(table: str) -> int:
        return int(con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0])

    by_status: Dict[str, int] = {}
    results = _rank(con) if count("hypothesis") else []
    for r in results:
        by_status[effective_status(r)] = by_status.get(effective_status(r), 0) + 1
    return {
        "dataset": s.dataset,
        "entries": count("entry"),
        "persons": count("person"),
        "documents_held": count("document"),
        "documents_parsed": int(con.execute("SELECT COUNT(*) FROM document WHERE parsed = 1").fetchone()[0]),
        "entries_with_documents": int(con.execute(
            "SELECT COUNT(DISTINCT entry_number) FROM entry_document").fetchone()[0]),
        "units_spent": count("request_log"),
        "hypotheses": {"total": len(results), "by_status": by_status},
        "prior_db": round(results[0].prior_db, 2) if results else None,
    }


def hypotheses(s: Settings, con: sqlite3.Connection, query: Dict[str, List[str]]) -> Dict[str, Any]:
    wanted = {w.strip() for text in query.get("status", []) for w in text.split(",") if w.strip()}
    unknown = sorted(wanted - STATUSES)
    if unknown:
        raise ApiError(400, f"unknown status {', '.join(unknown)}; use one or more of {', '.join(sorted(STATUSES))}")
    limit = _int_param(query, "limit", DEFAULT_LIMIT)
    people = _people(con)
    ranked = [_hypothesis_summary(r, people, i) for i, r in enumerate(_rank(con), start=1)]
    matched = [h for h in ranked if not wanted or h["status"] in wanted]
    return {"total": len(ranked), "matched": len(matched), "hypotheses": matched[:limit]}


def hypothesis(s: Settings, con: sqlite3.Connection, query: Dict[str, List[str]], hid: str) -> Dict[str, Any]:
    result = _replay(con, _path_int(hid, "hypothesis"))
    people = _people(con)
    detail = {r["id"]: r for r in _rows(con, "SELECT * FROM evidence WHERE hypothesis_id = ?",
                                        (result.hypothesis_id,))}
    slot_of = {eid: slot for slot in ev.SLOTS for eid in result.slots[slot].evidence_ids}
    rows = []
    for b in result.breakdown:
        d = detail[b.evidence_id]
        rows.append({
            "id": b.evidence_id, "kind": b.kind,
            "weight_db": b.weight_db, "counted_db": b.counted_db, "cap_reason": b.reason,
            "slot": b.slot,                      # the slot the row claims
            "fills_slot": slot_of.get(b.evidence_id),   # the slot it validly fills, or null
            "group_key": d["group_key"], "entry_number": d["entry_number"],
            "document_id": d["document_id"], "field_label": d["field_label"],
            "field_value": d["field_value"], "source": d["source"], "note": d["note"],
            "created_at": d["created_at"],
        })
    out = _hypothesis_summary(result, people)
    out.update({
        "prior_db": round(result.prior_db, 2),
        "evidence": rows,
        "slot_evidence": {slot: result.slots[slot].evidence_ids for slot in ev.SLOTS},
        "veto_evidence": result.vetoes,
        "role_records": [
            {"person": _person_ref(people, pid), "role_on_case": role, "verdict": verdict, "reason": reason}
            for pid, role, verdict, reason in ev.role_records(con, result.hypothesis_id)],
    })
    return out


def person(s: Settings, con: sqlite3.Connection, query: Dict[str, List[str]], pid: str) -> Dict[str, Any]:
    row = _one(con, "SELECT * FROM person WHERE person_id = ?", (pid,))
    if row is None:
        raise ApiError(404, f"no person {pid}")
    people = _people(con)

    def by_kind(column: str) -> List[Dict[str, Any]]:
        return _rows(con, f"SELECT memo_kind, COUNT(*) AS entries, ROUND(SUM(amount), 2) AS amount"
                          f" FROM entry WHERE {column} = ? GROUP BY memo_kind ORDER BY entries DESC", (pid,))

    ranked = _rank(con) if con.execute("SELECT 1 FROM hypothesis LIMIT 1").fetchone() else []
    return {
        "person": row,
        "manager": _person_ref(people, row.get("manager_id")),
        "role": _one(con, "SELECT * FROM role_limit WHERE role = ?", (row.get("role"),)) if row.get("role") else None,
        "hypotheses": [_hypothesis_summary(r, people, i) for i, r in enumerate(ranked, start=1)
                       if r.person_id == pid],
        "role_records": _rows(con, "SELECT hypothesis_id, role_on_case, verdict, reason FROM role_record"
                                   " WHERE person_id = ? ORDER BY hypothesis_id", (pid,)),
        "entries": {"prepared": by_kind("preparer_id"), "approved": by_kind("approver_id"),
                    "about": by_kind("employee_id")},
    }


_ENTRY_BRIEF = "entry_number, posting_date, source, memo_kind, amount, party_name, preparer_id, approver_id"


def entry(s: Settings, con: sqlite3.Connection, query: Dict[str, List[str]], number: str) -> Dict[str, Any]:
    row = _one(con, "SELECT * FROM entry WHERE entry_number = ?", (number,))
    if row is None:
        raise ApiError(404, f"no entry {number}")
    people = _people(con)

    def linked(mine: str, other: str) -> List[Dict[str, Any]]:
        return _rows(con, f"SELECT {', '.join('e.' + c.strip() for c in _ENTRY_BRIEF.split(','))}, ip.lag_days"
                          f" FROM invoice_payment ip JOIN entry e ON e.entry_number = ip.{other}"
                          f" WHERE ip.{mine} = ? ORDER BY e.posting_date", (number,))

    return {
        "entry": row,
        "preparer": _person_ref(people, row["preparer_id"]),
        "approver": _person_ref(people, row["approver_id"]),
        "employee": _person_ref(people, row["employee_id"]),
        "lines": _rows(con, "SELECT line_id, account, debit, credit FROM line WHERE entry_number = ?"
                            " ORDER BY line_id", (number,)),
        "documents": _rows(con, "SELECT d.document_id, d.kind, d.filename, d.content_type, d.parsed"
                                " FROM entry_document ed JOIN document d ON d.document_id = ed.document_id"
                                " WHERE ed.entry_number = ? ORDER BY d.kind, d.document_id", (number,)),
        "payments": linked("invoice_entry", "payment_entry"),   # when this entry is the invoice
        "invoices": linked("payment_entry", "invoice_entry"),   # when this entry is the payment
        "requested": _one(con, "SELECT hypothesis_id, reason, expected_slot, requested_at FROM request_log"
                               " WHERE entry_number = ?", (number,)),
        "evidence": _rows(con, "SELECT id, hypothesis_id, kind, slot, document_id FROM evidence"
                               " WHERE entry_number = ? ORDER BY id", (number,)),
    }


def _document_row(con: sqlite3.Connection, doc_id: str) -> Dict[str, Any]:
    row = _one(con, "SELECT * FROM document WHERE document_id = ?", (doc_id,))
    if row is None:
        raise ApiError(404, f"no document {doc_id}")
    return row


def document(s: Settings, con: sqlite3.Connection, query: Dict[str, List[str]], doc_id: str) -> Dict[str, Any]:
    row = _document_row(con, doc_id)
    row.pop("path", None)                        # a local path is of no use to the browser
    row["raw_url"] = f"{PREFIX}/documents/{quote(doc_id)}/raw"
    return {
        "document": row,
        "entries": [r["entry_number"] for r in _rows(
            con, "SELECT entry_number FROM entry_document WHERE document_id = ? ORDER BY entry_number", (doc_id,))],
        "fields": _rows(con, "SELECT id, section, row_index, label, value, person_id FROM doc_field"
                             " WHERE document_id = ? ORDER BY id", (doc_id,)),
    }


def document_raw(s: Settings, con: sqlite3.Connection, query: Dict[str, List[str]], doc_id: str) -> Raw:
    row = _document_row(con, doc_id)
    if not row.get("path"):
        raise ApiError(404, f"document {doc_id} has no local file")
    docs_dir = s.docs_dir.resolve()
    path = pathlib.Path(row["path"])
    path = (path if path.is_absolute() else docs_dir / path).resolve()
    if docs_dir not in path.parents:
        raise ApiError(403, f"document {doc_id} is stored outside the documents folder; refused")
    if not path.is_file():
        raise ApiError(404, f"file of document {doc_id} is missing on disk")
    content_type = row.get("content_type") or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return Raw(path.read_bytes(), content_type)


def plan(s: Settings, con: sqlite3.Connection, query: Dict[str, List[str]]) -> Dict[str, Any]:
    n = _int_param(query, "n", DEFAULT_LIMIT)
    fn = _optional(PLAN_MODULE, PLAN_FUNCTION)
    accepted = inspect.signature(fn).parameters
    name = next((a for a in PLAN_COUNT_ARGS if a in accepted), None)
    result = jsonable(fn(con, **({name: n} if name else {})))
    if isinstance(result, list):
        result = result[:n]
    return {"n": n, "plan": result}


def graph(s: Settings, con: sqlite3.Connection, query: Dict[str, List[str]]) -> Dict[str, Any]:
    text = (query.get("hypothesis") or [""])[0]
    if not text:
        raise ApiError(400, "query parameter hypothesis is required, e.g. /api/graph?hypothesis=1")
    hid = _path_int(text, "hypothesis")
    hyp = _one(con, "SELECT id, person_id, act, party FROM hypothesis WHERE id = ?", (hid,))
    if hyp is None:
        raise ApiError(404, f"no hypothesis {hid}")
    people = _people(con)
    nodes: Dict[str, Dict[str, Any]] = {}
    edges: List[Dict[str, Any]] = []
    seen_edges = set()

    def node(kind: str, ref: str, label: Optional[str], **extra: Any) -> str:
        key = f"{kind}:{ref}"
        nodes.setdefault(key, {"id": key, "type": kind, "label": label or ref, "ref": ref, **extra})
        return key

    def edge(a: str, b: str, label: str) -> None:
        if (a, b, label) not in seen_edges:
            seen_edges.add((a, b, label))
            edges.append({"from": a, "to": b, "label": label})

    def person_node(pid: str, **extra: Any) -> str:
        return node("person", pid, (people.get(pid) or {}).get("name"), **extra)

    suspect = person_node(hyp["person_id"], suspect=True)
    party = node("party", hyp["party"], hyp["party"]) if hyp["party"] else None
    if party:
        edge(suspect, party, hyp["act"])
    for r in con.execute("SELECT person_id, role_on_case, verdict FROM role_record WHERE hypothesis_id = ?"
                         " ORDER BY person_id, role_on_case", (hid,)):
        other = person_node(r["person_id"], verdict=r["verdict"])
        edge(other, suspect, f"{r['role_on_case']}: {r['verdict']}")
    in_graph = {n["ref"] for n in nodes.values() if n["type"] == "person"}

    evidence_rows = _rows(con, "SELECT kind, entry_number, document_id FROM evidence WHERE hypothesis_id = ?"
                               " ORDER BY id", (hid,))
    linked = {(r["entry_number"], r["document_id"]) for r in con.execute(
        "SELECT entry_number, document_id FROM entry_document")}
    for number in dict.fromkeys(r["entry_number"] for r in evidence_rows if r["entry_number"]):
        e = _one(con, f"SELECT {_ENTRY_BRIEF} FROM entry WHERE entry_number = ?", (number,))
        key = node("entry", number, number, **({"amount": e["amount"], "posting_date": e["posting_date"],
                                               "memo_kind": e["memo_kind"]} if e else {}))
        if e is None:
            continue
        for column, label in (("preparer_id", "prepared"), ("approver_id", "approved")):
            if e[column] in in_graph:
                edge(f"person:{e[column]}", key, label)
        if party and e["party_name"] == hyp["party"]:
            edge(key, party, "counterparty")
    for r in evidence_rows:
        if not r["document_id"]:
            continue
        d = _one(con, "SELECT kind, filename FROM document WHERE document_id = ?", (r["document_id"],))
        key = node("document", r["document_id"], d["kind"] if d else r["document_id"], held=d is not None)
        if r["entry_number"] and (r["entry_number"], r["document_id"]) in linked:
            edge(f"entry:{r['entry_number']}", key, "document")
        edge(key, suspect, r["kind"])
    for number, key in [(n["ref"], k) for k, n in nodes.items() if n["type"] == "entry"]:
        if not any(x["from"] == key or x["to"] == key for x in edges):
            edge(suspect, key, "cited")           # keep every cited entry attached to the case
    return {"hypothesis": hid, "nodes": list(nodes.values()), "edges": edges}


def reasoning(s: Settings, con: sqlite3.Connection, query: Dict[str, List[str]], hid: str) -> Dict[str, Any]:
    hypothesis_id = _path_int(hid, "hypothesis")
    if con.execute("SELECT 1 FROM hypothesis WHERE id = ?", (hypothesis_id,)).fetchone() is None:
        raise ApiError(404, f"no hypothesis {hypothesis_id}")
    fn = _optional(LLM_MODULE, LLM_FUNCTION)
    draft = (query.get("draft") or [""])[0].strip().lower() in ("1", "true", "yes")
    try:
        # Only pass the flag when asked, so a writer without the keyword still works for the default case.
        text = fn(con, hypothesis_id, require_accusable=False) if draft else fn(con, hypothesis_id)
    except ValueError as exc:     # the writer refuses a hypothesis that is not accusable
        raise ApiError(409, f"{exc}; add ?draft=1 for a draft that is not an accusation") from None
    return {"hypothesis_id": hypothesis_id, "draft": draft, "reasoning": jsonable(text)}


def monthly_volume(s: Settings, con: sqlite3.Connection, query: Dict[str, List[str]]) -> Dict[str, Any]:
    """Monthly posting counts, total debit volume, and real descriptive ledger facts."""
    months = _rows(
        con,
        "SELECT substr(posting_date, 1, 7) AS month, COUNT(*) AS count, ROUND(SUM(amount), 2) AS volume"
        " FROM entry WHERE posting_date IS NOT NULL AND length(posting_date) >= 7"
        " GROUP BY substr(posting_date, 1, 7) ORDER BY month",
    )
    post_2025 = _one(
        con,
        "SELECT COUNT(*) AS cnt, MIN(entry_number) AS sample FROM entry WHERE posting_date > '2025-12-31'",
    ) or {"cnt": 0, "sample": None}
    self_app = _one(
        con,
        "SELECT COUNT(*) AS cnt, MIN(entry_number) AS sample FROM entry"
        " WHERE preparer_id IS NOT NULL AND preparer_id != '' AND preparer_id = approver_id",
    ) or {"cnt": 0, "sample": None}
    prep_cnt = int(con.execute("SELECT COUNT(DISTINCT preparer_id) FROM entry WHERE preparer_id IS NOT NULL").fetchone()[0])
    appr_cnt = int(con.execute("SELECT COUNT(DISTINCT approver_id) FROM entry WHERE approver_id IS NOT NULL").fetchone()[0])
    date_bounds = _one(con, "SELECT MIN(posting_date) AS min_d, MAX(posting_date) AS max_d FROM entry") or {}
    line_cnt = int(con.execute("SELECT COUNT(*) FROM line").fetchone()[0])
    entry_cnt = int(con.execute("SELECT COUNT(*) FROM entry").fetchone()[0])
    return {
        "dataset": s.dataset,
        "entry_count": entry_cnt,
        "line_count": line_cnt,
        "date_range": {"min": date_bounds.get("min_d"), "max": date_bounds.get("max_d")},
        "preparer_count": prep_cnt,
        "approver_count": appr_cnt,
        "monthly": months,
        "descriptive_facts": [
            {
                "id": "post-2025",
                "label": "Entries posted after 2025-12-31",
                "value": f"{int(post_2025['cnt']):,} entries",
                "citation": post_2025["sample"] or "GJ-2025-0000001",
                "ledgerFilter": "post-2025",
            },
            {
                "id": "self-approved",
                "label": "Entries where preparer equals approver",
                "value": f"{int(self_app['cnt']):,} entries",
                "citation": self_app["sample"] or "GJ-2025-0000001",
                "ledgerFilter": "self-approved",
            },
            {
                "id": "preparers-vs-approvers",
                "label": "Preparers vs approvers",
                "value": f"{prep_cnt:,} preparers, {appr_cnt:,} approvers",
                "citation": "GJ-2025-0000002",
                "ledgerFilter": "top-preparers",
            },
        ],
    }


def entries_page(s: Settings, con: sqlite3.Connection, query: Dict[str, List[str]]) -> Dict[str, Any]:
    """Paged and filtered ledger entries (never returns the full ~1M-line table)."""
    page = _int_param(query, "page", 1)
    limit = min(_int_param(query, "limit", 100), MAX_PAGE_LIMIT)
    offset = (page - 1) * limit
    flt = (query.get("filter") or ["all"])[0].strip()
    source = (query.get("source") or ["all"])[0].strip()
    q = (query.get("q") or [""])[0].strip()

    where: List[str] = []
    args: List[Any] = []
    if flt == "post-2025":
        where.append("e.posting_date > '2025-12-31'")
    elif flt == "self-approved":
        where.append("e.preparer_id IS NOT NULL AND e.preparer_id != '' AND e.preparer_id = e.approver_id")
    elif flt == "no-approver":
        where.append("(e.approver_id IS NULL OR e.approver_id = '')")
    elif flt == "general-journal":
        where.append("e.source = 'General'")
    if source and source != "all":
        where.append("e.source = ?")
        args.append(source)
    if q:
        like = f"%{q}%"
        where.append(
            "(e.entry_number LIKE ? OR COALESCE(e.document_number, '') LIKE ?"
            " OR COALESCE(e.memo, '') LIKE ? OR COALESCE(e.party_name, '') LIKE ?"
            " OR COALESCE(e.preparer_id, '') LIKE ? OR COALESCE(e.approver_id, '') LIKE ?)"
        )
        args.extend([like] * 6)

    where_sql = f"WHERE {' AND '.join(where)}" if where else ""
    total = int(con.execute("SELECT COUNT(*) FROM entry").fetchone()[0])
    filtered = int(con.execute(f"SELECT COUNT(*) FROM entry e {where_sql}", tuple(args)).fetchone()[0])
    sources = [r["source"] for r in con.execute("SELECT DISTINCT source FROM entry ORDER BY source")]
    rows = _rows(
        con,
        f"SELECT e.entry_number, e.posting_date, e.source, e.document_number, e.memo, e.amount,"
        f" e.preparer_id, e.approver_id, e.party_name,"
        f" (SELECT COUNT(*) FROM line l WHERE l.entry_number = e.entry_number) AS line_count,"
        f" (SELECT l.account FROM line l WHERE l.entry_number = e.entry_number ORDER BY l.line_id LIMIT 1) AS account,"
        f" (SELECT l.line_id FROM line l WHERE l.entry_number = e.entry_number ORDER BY l.line_id LIMIT 1) AS line_id"
        f" FROM entry e {where_sql} ORDER BY e.entry_number LIMIT ? OFFSET ?",
        tuple(args) + (limit, offset),
    )
    return {
        "dataset": s.dataset,
        "total": total,
        "filtered": filtered,
        "page": page,
        "limit": limit,
        "sources": sources,
        "rows": rows,
    }


def persons_list(s: Settings, con: sqlite3.Connection, query: Dict[str, List[str]]) -> Dict[str, Any]:
    """Directory joined with entry counts and top hypothesis per person."""
    limit = _int_param(query, "limit", 500)
    prep = {
        r["pid"]: int(r["cnt"])
        for r in con.execute("SELECT preparer_id AS pid, COUNT(*) AS cnt FROM entry WHERE preparer_id IS NOT NULL GROUP BY preparer_id")
    }
    appr = {
        r["pid"]: int(r["cnt"])
        for r in con.execute("SELECT approver_id AS pid, COUNT(*) AS cnt FROM entry WHERE approver_id IS NOT NULL GROUP BY approver_id")
    }
    people_map = _people(con)
    ranked = _rank(con) if con.execute("SELECT 1 FROM hypothesis LIMIT 1").fetchone() else []
    top_hyp: Dict[str, Dict[str, Any]] = {}
    for idx, r in enumerate(ranked, start=1):
        if r.person_id not in top_hyp:
            top_hyp[r.person_id] = _hypothesis_summary(r, people_map, idx)
    rows = _rows(con, "SELECT * FROM person ORDER BY person_id LIMIT ?", (limit,))
    out = []
    for row in rows:
        pid = row["person_id"]
        out.append({
            **row,
            "entries_prepared": prep.get(pid, 0),
            "entries_approved": appr.get(pid, 0),
            "top_hypothesis": top_hyp.get(pid),
        })
    return {"dataset": s.dataset, "total": len(out), "persons": out}


def _parse_json_body(raw_body: bytes) -> Dict[str, Any]:
    if not raw_body:
        return {}
    try:
        parsed = json.loads(raw_body.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ApiError(400, f"invalid JSON body: {exc}") from None
    if not isinstance(parsed, dict):
        raise ApiError(400, "JSON body must be an object")
    return parsed


def _call_live(fn_name: str, *args: Any) -> Dict[str, Any]:
    fn = _optional(LIVE_MODULE, fn_name)
    try:
        return fn(*args)
    except Exception as exc:
        status = getattr(exc, "status", None)
        msg = getattr(exc, "message", None)
        if isinstance(status, int) and isinstance(msg, str):
            raise ApiError(status, msg) from None
        raise


def pbc_request(
    s: Settings,
    con: sqlite3.Connection,
    query: Dict[str, List[str]],
    body: bytes = b"",
    headers: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """Metered PBC document request delegated to engine.live_actions (--live guard)."""
    payload = _parse_json_body(body)
    tx_ids = payload.get("transaction_ids")
    if not isinstance(tx_ids, list) or not all(isinstance(x, str) for x in tx_ids):
        raise ApiError(400, "transaction_ids must be a list of entry numbers")
    return _call_live("execute_pbc", s.dataset, con, tx_ids, s.live)


def accusations_list(s: Settings, con: sqlite3.Connection, query: Dict[str, List[str]]) -> Dict[str, Any]:
    """List standing accusations (offline empty list unless --live)."""
    if not s.live:
        return {"dataset": s.dataset, "live": False, "accusations": []}
    return _call_live("list_accusations", s.dataset, s.live)


def accuse_submit(
    s: Settings,
    con: sqlite3.Connection,
    query: Dict[str, List[str]],
    body: bytes = b"",
    headers: Optional[Dict[str, str]] = None,
) -> Dict[str, Any]:
    """File an accusation delegated to engine.live_actions (--live guard)."""
    payload = _parse_json_body(body)
    return _call_live("submit_accusation", s.dataset, con, payload, s.live)


def accuse_withdraw(
    s: Settings,
    con: sqlite3.Connection,
    query: Dict[str, List[str]],
    accusation_id: str,
) -> Dict[str, Any]:
    """Withdraw a Final-case accusation delegated to engine.live_actions (--live guard)."""
    return _call_live("withdraw_accusation", s.dataset, accusation_id, s.live)


# (method, path pattern after /api, handler, needs a writable connection)
_SEG = r"([^/]+)"
ROUTES: Tuple[Tuple[str, "re.Pattern[str]", Callable[..., Any], bool], ...] = tuple(
    (method, re.compile(f"^{pattern}/?$"), handler, write) for method, pattern, handler, write in (
        ("GET", "/health", health, False),
        ("GET", "/summary", summary, False),
        ("GET", "/monthly-volume", monthly_volume, False),
        ("GET", "/hypotheses", hypotheses, False),
        ("GET", f"/hypotheses/{_SEG}", hypothesis, False),
        ("GET", "/persons", persons_list, False),
        ("GET", f"/persons/{_SEG}", person, False),
        ("GET", "/entries", entries_page, False),
        ("GET", f"/entries/{_SEG}", entry, False),
        ("GET", f"/documents/{_SEG}", document, False),
        ("GET", f"/documents/{_SEG}/raw", document_raw, False),
        ("GET", "/plan", plan, False),
        ("GET", "/graph", graph, False),
        ("GET", "/kg", lambda s, con, q: _optional("engine.kg", "api_graph")(s, con, q), False),
        ("GET", "/kg/collisions", lambda s, con, q: _optional("engine.kg", "api_collisions")(s, con, q), False),
        ("GET", "/accuse", accusations_list, False),
        ("POST", f"/hypotheses/{_SEG}/reasoning", reasoning, True),   # the writer may cache its text
        ("POST", "/pbc", pbc_request, True),
        ("POST", "/accuse", accuse_submit, True),
        ("DELETE", f"/accuse/{_SEG}", accuse_withdraw, True),
    ))


def dispatch(
    settings: Settings,
    method: str,
    target: str,
    body: bytes = b"",
    headers: Optional[Dict[str, str]] = None,
) -> Any:
    """Route one request and return a JSON-able value or Raw; raises ApiError."""
    parts = urlsplit(target)
    if not parts.path.startswith(PREFIX + "/"):
        raise ApiError(404, f"unknown path {parts.path}: every endpoint is under {PREFIX}/")
    path = parts.path[len(PREFIX):]
    path_known = False
    for route_method, pattern, handler, write in ROUTES:
        match = pattern.match(path)
        if not match:
            continue
        path_known = True
        if route_method != method:
            continue
        con = settings.connect(write)
        try:
            sig = inspect.signature(handler).parameters
            kwargs: Dict[str, Any] = {}
            if "body" in sig:
                kwargs["body"] = body
            if "headers" in sig:
                kwargs["headers"] = headers or {}
            return handler(settings, con, parse_qs(parts.query), *(unquote(g) for g in match.groups()), **kwargs)
        finally:
            con.close()
    if path_known:
        raise ApiError(405, f"{method} is not allowed on {parts.path}")
    raise ApiError(404, f"unknown endpoint {parts.path}")


# ---------------------------------------------------------------------------- HTTP
def cors_origin(origin: Optional[str]) -> Optional[str]:
    """The Origin to echo back when it is a localhost page, else None."""
    if not origin:
        return None
    try:
        host = urlsplit(origin).hostname or ""
    except ValueError:
        return None
    return origin if host.lower() in CORS_HOSTS else None


class Handler(BaseHTTPRequestHandler):
    """One request: dispatch, then write JSON (or the raw file) with CORS headers."""
    settings: Settings
    verbose = False
    server_version = "EngineAPI/1"
    protocol_version = "HTTP/1.1"

    def log_message(self, format: str, *args: Any) -> None:   # noqa: A002 (signature of the base class)
        if self.verbose:
            super().log_message(format, *args)

    def _send(self, status: int, body: bytes, content_type: str, raw: bool = False) -> None:
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Content-Type-Options", "nosniff")
        if raw:   # documents are untrusted content: never let them run script in the API's origin
            self.send_header("Content-Security-Policy", "sandbox")
        origin = cors_origin(self.headers.get("Origin"))
        if origin:
            self.send_header("Access-Control-Allow-Origin", origin)
            self.send_header("Vary", "Origin")
            self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
            self.send_header("Access-Control-Allow-Headers", "Content-Type, Idempotency-Key")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, status: int, value: Any) -> None:
        self._send(status, json.dumps(value, ensure_ascii=False).encode("utf-8"), "application/json; charset=utf-8")

    def _handle(self, method: str) -> None:
        try:
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                self.close_connection = True
                raise ApiError(413, "request body too large")
            raw_body = self.rfile.read(length) if length else b""
            hdrs = {k.lower(): v for k, v in self.headers.items()}
            result = dispatch(self.settings, method, self.path, body=raw_body, headers=hdrs)
            if isinstance(result, Raw):
                self._send(200, result.body, result.content_type, raw=True)
            else:
                self._json(200, result)
        except ApiError as exc:
            self._json(exc.status, {"error": exc.message})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as exc:                  # a bug or a locked database: report it, keep serving
            print(f"error on {method} {self.path}: {type(exc).__name__}: {exc}", file=sys.stderr)
            self._json(500, {"error": f"{type(exc).__name__}: {exc}"})

    def do_GET(self) -> None:      # noqa: N802
        self._handle("GET")

    def do_POST(self) -> None:     # noqa: N802
        self._handle("POST")

    def do_DELETE(self) -> None:   # noqa: N802
        self._handle("DELETE")

    def do_OPTIONS(self) -> None:  # noqa: N802
        self._send(204, b"", "text/plain")


def make_server(settings: Settings, host: str = DEFAULT_HOST, port: int = DEFAULT_PORT,
                verbose: bool = False) -> ThreadingHTTPServer:
    """Build the server (port 0 picks a free port); call serve_forever() on the result."""
    prepare(settings)
    handler = type("BoundHandler", (Handler,), {"settings": settings, "verbose": verbose})
    server = ThreadingHTTPServer((host, port), handler)
    server.daemon_threads = True
    return server


def describe(settings: Settings) -> str:
    """One-line summary of what the server will serve."""
    con = settings.connect()
    try:
        data = summary(settings, con, {})
    finally:
        con.close()
    statuses = ", ".join(f"{n} {k}" for k, n in sorted(data["hypotheses"]["by_status"].items())) or "none yet"
    return (f"dataset {data['dataset']}: {data['entries']} entries, {data['persons']} persons, "
            f"{data['documents_held']} documents held, {data['units_spent']} units spent, "
            f"{data['hypotheses']['total']} hypotheses ({statuses})")


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python3 -m engine.api", description=__doc__.split("\n\n")[0])
    parser.add_argument("dataset", help="folder under data/, e.g. practice")
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--check", action="store_true", help="print the summary and exit without serving")
    parser.add_argument("--verbose", action="store_true", help="log every request")
    parser.add_argument("--live", action="store_true", help="enable metered PBC and accusation endpoints")
    args = parser.parse_args(argv)
    settings = Settings.for_dataset(args.dataset, live=args.live)
    try:
        prepare(settings)
        print(describe(settings))
    except (FileNotFoundError, ApiError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    if not settings.docs_dir.is_dir():
        print(f"WARNING: no documents folder at {settings.docs_dir}: /documents/<id>/raw will answer 404")
    for module in (PLAN_MODULE, LLM_MODULE):
        try:
            importlib.import_module(module)
        except ImportError:
            print(f"WARNING: {module} is not importable: its endpoint will answer 501")
    if args.check:
        return 0
    try:
        server = make_server(settings, args.host, args.port, args.verbose)
    except OSError as exc:
        print(f"error: cannot listen on {args.host}:{args.port}: {exc}", file=sys.stderr)
        return 1
    print(f"serving http://{args.host}:{server.server_address[1]}{PREFIX}/health  (Ctrl-C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("stopped")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
