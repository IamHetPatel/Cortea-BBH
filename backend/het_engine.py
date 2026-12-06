"""In-process library bridge connecting Dominik's FastAPI backend to Het's deterministic engine (`engine/`).

Follows docs/engine.md Option B (single-process library integration):
- Zero modifications to `engine/` (keeps `engine/` stdlib-only and 100% overfitting-guarded).
- Thread-safe per-dataset caching + read-only SQLite reads (`?mode=ro`) for concurrent FastAPI traffic.
- Supports automatic rebuild on dataset sync and incremental refresh after PBC fetches (`docparse` + Gemini for PDFs/images + `detect_docs` + `kg`).
- Exposes 5-slot proof verdicts (S1..S5 + vetoes), Knowledge Graph collisions with field provenance,
  deterministic request planner, citation-verified accusation drafting, and cross-checks for preflight safety.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote

from backend.config import settings
from engine import (
    api as engine_api,
    db as engine_db,
    detect_docs as engine_detect_docs,
    detect_free as engine_detect_free,
    docparse as engine_docparse,
    evidence as engine_ev,
    kg as engine_kg,
    llm as engine_llm,
    load as engine_load,
    planner as engine_planner,
)

log = logging.getLogger(__name__)

_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()
_CACHE: dict[str, dict[str, Any]] = {}
_BUILD_LOCKS: dict[str, threading.Lock] = {}

SLOT_LABELS: dict[str, dict[str, str]] = {
    "S1": {"name": "Acted", "desc": "Documented non-routine action by this person"},
    "S2": {"name": "Benefit / Control", "desc": "Shared bank account, home address, ownership, or payout link"},
    "S3": {"name": "Contradiction", "desc": "Document contradicts the ledger or control was bypassed"},
    "S4": {"name": "Innocents Tested", "desc": "Declared interests, delegations, and benign explanations checked"},
    "S5": {"name": "Citable Proof", "desc": "Exact held (entry, document, field) citation ready for filing"},
}

FINAL_ONLY_DETECTORS: list[dict[str, str]] = [
    {"name": "splits", "label": "Threshold Splits", "desc": "Purchases split under an approval limit across 0–7d windows"},
    {"name": "price_drift", "label": "Price Drift", "desc": "Single counterparty's amounts trend up against peers under one approver"},
    {"name": "costs_as_assets", "label": "Costs Booked as Assets", "desc": "Expense items capitalized into asset accounts against supplier habit"},
    {"name": "asset_relief", "label": "Asset & Stock Write-offs", "desc": "Unexplained inventory/asset reliefs outside sales or normal counts"},
    {"name": "round_trip", "label": "Round-Trip Payments", "desc": "Customer receipt matching a recent outgoing payment to the same party"},
    {"name": "purchase_cutoff", "label": "Purchase Cut-Off", "desc": "Year-end supplier invoices deferred into the new year with no accrual"},
    {"name": "reciprocal", "label": "Reciprocal Approvals", "desc": "Two staff mutually approving each other far above approval share"},
    {"name": "delegation_scope", "label": "Delegation Out-of-Scope", "desc": "Approvals covered only by a delegation whose scope excludes that family"},
]


def _build_lock(dataset: str) -> threading.Lock:
    """One snapshot build per dataset at a time: concurrent requests wait for it instead of each starting a copy."""
    with _LOCKS_GUARD:
        if dataset not in _BUILD_LOCKS:
            _BUILD_LOCKS[dataset] = threading.Lock()
        return _BUILD_LOCKS[dataset]


def _lock(dataset: str) -> threading.RLock:
    with _LOCKS_GUARD:
        if dataset not in _LOCKS:
            _LOCKS[dataset] = threading.RLock()
        return _LOCKS[dataset]


def _db_path(dataset: str) -> Path:
    return settings.data_dir / dataset / "engine.sqlite"


def _pbc_dir(dataset: str) -> Path:
    return settings.data_dir / dataset / "pbc"


def _api_settings(dataset: str) -> engine_api.Settings:
    p = _db_path(dataset)
    return engine_api.Settings(dataset=dataset, db_path=p, docs_dir=p.parent / "pbc" / "docs")


def _connect_ro(dataset: str) -> sqlite3.Connection:
    p = _db_path(dataset)
    con = sqlite3.connect(f"file:{quote(str(p))}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _connect_rw(dataset: str) -> sqlite3.Connection:
    p = _db_path(dataset)
    p.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(str(p))
    con.row_factory = sqlite3.Row
    con.executescript(engine_db.SCHEMA)
    engine_db.migrate(con)
    return con


def invalidate_cache(dataset: str) -> None:
    with _lock(dataset):
        _CACHE.pop(dataset, None)


def is_ready(dataset: str) -> bool:
    p = _db_path(dataset)
    if not p.exists():
        return False
    try:
        con = _connect_ro(dataset)
        try:
            row = con.execute("SELECT COUNT(*) FROM entry").fetchone()
            return bool(row and row[0] > 0)
        finally:
            con.close()
    except sqlite3.Error:
        return False


def _extract_pending(con: sqlite3.Connection, dataset: str) -> dict[str, Any]:
    """Transcribe PDFs and images still at parsed=0 with Gemini (engine.llm: two readings, digits must agree).

    Without this step the proof engine never sees receipts, payslips or scanned forms, so contradictions that live
    only in those files stay invisible. Each file is cached under data/<dataset>/llm_cache, so a rerun costs nothing.
    A missing key or a model error is reported, never raised: the refresh must still finish on the HTML and CSV.
    """
    pending = con.execute("SELECT COUNT(*) FROM document WHERE parsed = 0").fetchone()[0]
    if not pending:
        return {"pending": 0}
    try:
        engine_llm.api_key()
    except engine_llm.LLMError as exc:
        log.warning("engine: %d document(s) left unread: %s", pending, exc)
        return {"pending": pending, "skipped": str(exc)}
    try:
        stats = engine_llm.extract(con, settings.data_dir / dataset / str(engine_llm.CONFIG["cache_dir"]))
    except Exception as exc:  # network, quota or model errors must not break the refresh
        log.exception("engine: model extraction failed")
        return {"pending": pending, "error": str(exc)[:300]}
    return {"pending": pending, "extracted": len(stats.get("done", [])), "calls": stats.get("calls", 0),
            "from_cache": stats.get("from_cache", 0), "failed": len(stats.get("failed", [])),
            "summary": engine_llm.extract_summary(con, stats)}


def ensure_engine_db(dataset: str, *, rebuild: bool = False) -> bool:
    """Build `data/<dataset>/engine.sqlite` if missing (or when rebuild=True). Zero API calls."""
    ds_dir = settings.data_dir / dataset
    ledger_csv = ds_dir / "ledger.csv"
    records_dir = ds_dir / "records"

    with _lock(dataset):
        if not rebuild and is_ready(dataset):
            return True
        if not ledger_csv.exists() or not records_dir.exists():
            return False

        con = _connect_rw(dataset)
        try:
            engine_load.load(dataset, con=con, data_dir=ds_dir)   # load() wants the dataset folder itself
            if rebuild:
                con.execute("DELETE FROM evidence")
                con.execute("DELETE FROM role_record")
                con.execute("DELETE FROM hypothesis")
                con.commit()
            pbc = _pbc_dir(dataset)
            if pbc.exists():
                engine_docparse.load(con, pbc)
                _extract_pending(con, dataset)
            results, _warnings = engine_detect_free.run_detectors(con, strict=False)
            leads = [l for v in results.values() for l in v]
            engine_detect_free.write_leads(con, leads)
            engine_detect_docs.run(con)
            engine_kg.build(con)
            con.commit()
        finally:
            con.close()
        _CACHE.pop(dataset, None)
        return True


def refresh_after_pbc(dataset: str) -> dict[str, Any]:
    """Incremental refresh after new PBC documents arrive (docparse -> Gemini for PDFs/images -> detect_docs -> kg).

    Zero Audit Clue calls; Gemini is called only for files not yet in the llm_cache."""
    with _lock(dataset):
        if not is_ready(dataset):
            if not ensure_engine_db(dataset):
                return {"ready": False, "dataset": dataset}

        t0 = time.perf_counter()
        con = _connect_rw(dataset)
        try:
            pbc = _pbc_dir(dataset)
            parsed_stats = engine_docparse.load(con, pbc) if pbc.exists() else {}
            extraction = _extract_pending(con, dataset)
            engine_detect_docs.run(con)
            g = engine_kg.build(con)
            con.commit()
            elapsed_ms = round((time.perf_counter() - t0) * 1000.0, 1)
            counts = g.counts()
        finally:
            con.close()
        _CACHE.pop(dataset, None)
        summary = get_engine_summary(dataset)
        return {
            "ready": True,
            "dataset": dataset,
            "elapsed_ms": elapsed_ms,
            "docparse": engine_api.jsonable(parsed_stats),
            "extraction": extraction,
            "kg_counts": counts,
            "summary": summary,
        }


def _snapshot(dataset: str) -> dict[str, Any] | None:
    """Cached read-only snapshot of ranked hypotheses, people, entries, and KG collisions."""
    p = _db_path(dataset)
    if not p.exists():
        return None
    mtime = p.stat().st_mtime
    with _lock(dataset):
        cached = _CACHE.get(dataset)
        if cached and cached.get("mtime") == mtime:
            return cached

    with _build_lock(dataset):
        with _lock(dataset):   # another request may have finished the build while this one waited
            cached = _CACHE.get(dataset)
            if cached and cached.get("mtime") == mtime:
                return cached
        return _build_snapshot(dataset, mtime)


def _build_snapshot(dataset: str, mtime: float) -> dict[str, Any] | None:
    con = _connect_ro(dataset)
    try:
        entry_count = int(con.execute("SELECT COUNT(*) FROM entry").fetchone()[0])
        if entry_count == 0:
            return None
        s = _api_settings(dataset)
        summary = engine_api.summary(s, con, {})
        people = engine_api._people(con)
        ranked = engine_ev.rank(con) if summary["hypotheses"]["total"] > 0 else []

        # Collect cited entries and documents per hypothesis in one fast query
        ev_by_hyp: dict[int, list[dict[str, Any]]] = {}
        for row in con.execute(
            "SELECT id, hypothesis_id, kind, slot, entry_number, document_id, field_label, field_value, source, note "
            "FROM evidence ORDER BY id"
        ):
            ev_by_hyp.setdefault(int(row["hypothesis_id"]), []).append(dict(row))

        role_by_hyp: dict[int, list[dict[str, Any]]] = {}
        for row in con.execute(
            "SELECT hypothesis_id, person_id, role_on_case, verdict, reason FROM role_record ORDER BY person_id, role_on_case"
        ):
            role_by_hyp.setdefault(int(row["hypothesis_id"]), []).append(
                {
                    "person": engine_api._person_ref(people, row["person_id"]),
                    "role_on_case": row["role_on_case"],
                    "verdict": row["verdict"],
                    "reason": row["reason"],
                }
            )

        hypotheses_list: list[dict[str, Any]] = []
        by_id: dict[int, dict[str, Any]] = {}
        by_entry: dict[str, list[dict[str, Any]]] = {}
        by_person: dict[str, list[dict[str, Any]]] = {}
        by_party: dict[str, list[dict[str, Any]]] = {}

        for rank_idx, r in enumerate(ranked, start=1):
            base = engine_api._hypothesis_summary(r, people, rank_idx)
            raw_rows = ev_by_hyp.get(r.hypothesis_id, [])
            by_eid = {row["id"]: row for row in raw_rows}
            slot_of = {eid: slot for slot in engine_ev.SLOTS for eid in r.slots[slot].evidence_ids}

            slot_details: dict[str, dict[str, Any]] = {}
            for slot in engine_ev.SLOTS:
                eids = r.slots[slot].evidence_ids
                items = [
                    {
                        "id": eid,
                        "kind": by_eid[eid]["kind"],
                        "entry_number": by_eid[eid]["entry_number"],
                        "document_id": by_eid[eid]["document_id"],
                        "field_label": by_eid[eid]["field_label"],
                        "field_value": by_eid[eid]["field_value"],
                        "note": by_eid[eid]["note"],
                    }
                    for eid in eids
                    if eid in by_eid
                ]
                slot_details[slot] = {
                    "filled": r.slots[slot].filled,
                    "label": SLOT_LABELS[slot]["name"],
                    "desc": SLOT_LABELS[slot]["desc"],
                    "count": len(items),
                    "items": items[:6],
                }

            veto_details = [
                {
                    "id": eid,
                    "kind": by_eid[eid]["kind"],
                    "entry_number": by_eid[eid]["entry_number"],
                    "document_id": by_eid[eid]["document_id"],
                    "note": by_eid[eid]["note"],
                }
                for eid in r.vetoes
                if eid in by_eid
            ]

            entry_numbers = list(dict.fromkeys(row["entry_number"] for row in raw_rows if row.get("entry_number")))
            document_ids = list(dict.fromkeys(row["document_id"] for row in raw_rows if row.get("document_id")))
            slots_filled = sum(1 for slot in engine_ev.SLOTS if r.slots[slot].filled)

            breakdown_rows = []
            for b in r.breakdown:
                d = by_eid.get(b.evidence_id)
                if not d:
                    continue
                breakdown_rows.append(
                    {
                        "id": b.evidence_id,
                        "kind": b.kind,
                        "weight_db": b.weight_db,
                        "counted_db": b.counted_db,
                        "cap_reason": b.reason,
                        "slot": b.slot,
                        "fills_slot": slot_of.get(b.evidence_id),
                        "entry_number": d["entry_number"],
                        "document_id": d["document_id"],
                        "field_label": d["field_label"],
                        "field_value": d["field_value"],
                        "source": d["source"],
                        "note": d["note"],
                    }
                )

            item = {
                **base,
                "slots_filled": slots_filled,
                "slot_details": slot_details,
                "veto_details": veto_details,
                "entry_numbers": entry_numbers,
                "document_ids": document_ids,
                "role_records": role_by_hyp.get(r.hypothesis_id, []),
                "evidence": breakdown_rows,
            }
            hypotheses_list.append(item)
            by_id[r.hypothesis_id] = item
            for eid in entry_numbers:
                by_entry.setdefault(eid, []).append(item)
            if r.person_id and not r.person_id.startswith("party:"):
                by_person.setdefault(r.person_id, []).append(item)
            if r.party:
                by_party.setdefault(r.party.strip().lower(), []).append(item)

        # Build Knowledge Graph & collisions
        g = engine_kg.graph(con)
        kg_counts = g.counts()
        raw_collisions = engine_kg.collisions(g, limit=25, include_inferred=True)

        snap = {
            "mtime": mtime,
            "dataset": dataset,
            "summary": summary,
            "hypotheses": hypotheses_list,
            "by_id": by_id,
            "by_entry": by_entry,
            "by_person": by_person,
            "by_party": by_party,
            "kg_counts": kg_counts,
            "kg_collisions": raw_collisions,
            "plan": None,   # computed on first use by _plan_rows: only the plan views need it
        }
    finally:
        con.close()

    with _lock(dataset):
        _CACHE[dataset] = snap
    return snap


def _plan_rows(dataset: str, snap: dict[str, Any]) -> list[dict[str, Any]]:
    """The planner's top requests for this snapshot, computed once on first use (about 1-2 s on a large company)."""
    if snap.get("plan") is not None:
        return snap["plan"]
    with _build_lock(dataset):
        if snap.get("plan") is not None:
            return snap["plan"]
        rows: list[dict[str, Any]] = []
        con = _connect_ro(dataset)
        try:
            # Only rows the engine's own loop would take (score >= its stop rule); blind one-per-type explorations
            # score below it and would read as recommendations to spend units on opening balances and the like.
            raw_plan = engine_planner.plan(con, 20, min_score=float(engine_planner.CONFIG["default_min_score"]))
            for row in raw_plan:
                pd = engine_api.jsonable(row)
                hid = pd.get("hypothesis_id")   # None on rows that test a whole entry rather than one case
                hyp = snap["by_id"].get(int(hid)) if hid is not None else None
                pd["person"] = hyp["person"] if hyp else None
                pd["act"] = hyp["act"] if hyp else None
                pd["party"] = hyp["party"] if hyp else None
                pd["hypothesis_status"] = hyp["status"] if hyp else None
                pd["slots_filled"] = hyp["slots_filled"] if hyp else 0
                rows.append(pd)
        except Exception as exc:  # noqa: BLE001
            log.warning("engine.planner.plan failed on %s: %s", dataset, exc)
        finally:
            con.close()
        snap["plan"] = rows
        return rows


# Benefit probes: a case with the act (S1) and the contradiction (S3) on file but no proof that the money reached
# the person (S2) is usually one request away from accusable: the person's own record (personnel file: home address,
# payroll account, household) is what the payee's account, address or owner is compared with. Only for acts where
# the benefit is money paid somewhere; accounting acts (capitalisation, cut-off) benefit through a bonus instead.
BENEFIT_PROBE_ACTS = ("wire", "payroll", "payables", "expenses")
OWN_RECORD_KIND = "personnel_file"                 # document kind that holds a person's own address and accounts
OWN_RECORD_FALLBACK_TYPES = ("payroll", "expense_claim")  # entry types to request it from before any was learned


def _own_record_types(con: sqlite3.Connection) -> list[str]:
    """Entry types (memo_kind) whose requests returned the person's own record, most reliable first."""
    rows = con.execute(
        "SELECT e.memo_kind, COUNT(DISTINCT e.entry_number) n FROM entry e"
        " JOIN entry_document ed ON ed.entry_number = e.entry_number"
        " JOIN document d ON d.document_id = ed.document_id"
        " WHERE d.kind = ? AND e.memo_kind IS NOT NULL GROUP BY 1 ORDER BY n DESC",
        (OWN_RECORD_KIND,),
    ).fetchall()
    learned = [r[0] for r in rows]
    return learned + [t for t in OWN_RECORD_FALLBACK_TYPES if t not in learned]


def benefit_probe_candidates(
    dataset: str,
    skip_people: set[str] | None = None,
    cached_tx: set[str] | None = None,
    limit: int = 5,
) -> list[dict[str, Any]]:
    """Open cases (best first) missing only the benefit link, with the person's own entry to request (0 API calls)."""
    snap = _snapshot(dataset)
    if not snap:
        return []
    skip = {str(x).strip().lower() for x in (skip_people or set()) if x}
    cached = cached_tx or set()
    con = _connect_ro(dataset)
    try:
        held = {
            r[0]
            for r in con.execute(
                "SELECT DISTINCT f.value FROM document d JOIN doc_field f ON f.document_id = d.document_id"
                " WHERE d.kind = ? AND lower(f.label) = 'person id'",
                (OWN_RECORD_KIND,),
            )
        }
        types = _own_record_types(con)
        out: list[dict[str, Any]] = []
        seen: set[str] = set()
        for h in snap["hypotheses"]:  # ranked best first
            person = h.get("person") or {}
            pid = str(person.get("id") or "")
            name = str(person.get("name") or "")
            slots = h.get("slots") or {}
            if not pid.startswith("p-") or pid in seen or pid in held:
                continue
            if h.get("act") not in BENEFIT_PROBE_ACTS or h.get("status") != "open" or h.get("vetoes"):
                continue
            if not (slots.get("S1") and slots.get("S3")) or slots.get("S2"):
                continue
            if pid.lower() in skip or name.lower() in skip:
                continue
            entry = None
            for t in types:
                for r in con.execute(
                    "SELECT entry_number FROM entry WHERE employee_id = ? AND memo_kind = ?"
                    " ORDER BY posting_date DESC LIMIT 40",
                    (pid, t),
                ):
                    if r[0] not in cached:
                        entry = (r[0], t)
                        break
                if entry:
                    break
            if not entry:
                continue
            seen.add(pid)
            party = h.get("party") or ""
            out.append(
                {
                    "hypothesis_id": h["id"],
                    "person_id": pid,
                    "person_name": name,
                    "act": h.get("act"),
                    "party": party,
                    "probability": h.get("probability"),
                    "score_db": h.get("score_db"),
                    "entry_id": entry[0],
                    "entry_type": entry[1],
                    "reason": (
                        f"{name}'s case{(' on ' + party) if party else ''} has the act and the contradiction on file "
                        f"but no proof the money reached them. Their own {entry[1].replace('_', ' ')} entry returns "
                        f"their personnel file (home address, payroll account, household) to compare with where "
                        f"the money went: a match completes the case, no match keeps it open."
                    ),
                }
            )
            if len(out) >= limit:
                break
        return out
    finally:
        con.close()


def engine_cases_on_entry(dataset: str, entry_id: str, person_id: str | None = None) -> list[dict[str, Any]]:
    """Engine cases whose evidence cites this entry (optionally only one person's), from the cached snapshot."""
    snap = _snapshot(dataset)
    if not snap:
        return []
    cases = snap["by_entry"].get(entry_id, [])
    if person_id:
        cases = [h for h in cases if (h.get("person") or {}).get("id") == person_id]
    return cases


def reconcile_verdict(dataset: str, entry_id: str, verdict: dict[str, Any]) -> dict[str, Any]:
    """The proof engine outranks the document heuristics: an entry that carries a complete engine case is never
    shown as cleared. (The heuristics look for a personal gain on this entry's own documents; the engine also links
    documents across entries, for example a ghost employee paid at the address of the person who created the record.)"""
    if not verdict or verdict.get("status") == "fraud_indicated":
        return verdict
    proven = [h for h in engine_cases_on_entry(dataset, entry_id) if h.get("status") in ("accusable", "accused")]
    if not proven:
        return verdict
    case = proven[0]
    person = case.get("person") or {}
    who = f"{person.get('name') or person.get('id')} ({person.get('id')})"
    scheme = (case.get("act") or "") + (f" with {case['party']}" if case.get("party") else "")
    checks = [
        {**c, "status": "caution", "label": f"{c.get('label', '')} (this entry's documents only)"}
        if c.get("status") == "pass" else c
        for c in verdict.get("checks") or []
    ]
    return {
        **verdict,
        "checks": checks,
        "status": "fraud_indicated",
        "headline": "Fraud indicated: the proof engine has a complete case",
        "summary": f"All five proof slots are filled for {who}, {scheme}. The checks below look only at this entry's "
        "own documents; the proof panel shows the documents behind each slot.",
        "engine_case_id": case.get("id"),
    }


def person_case_ready(dataset: str, person_id: str) -> dict[str, Any] | None:
    """The person's best accusable engine case, or None (read from the cached snapshot)."""
    snap = _snapshot(dataset)
    if not snap:
        return None
    for h in snap["by_person"].get(person_id, []):
        if h.get("status") == "accusable":
            return h
    return None


def get_engine_summary(dataset: str) -> dict[str, Any]:
    snap = _snapshot(dataset)
    if not snap:
        return {
            "ready": False,
            "dataset": dataset,
            "entries": 0,
            "persons": 0,
            "documents_held": 0,
            "documents_parsed": 0,
            "units_spent": 0,
            "hypotheses": {"total": 0, "by_status": {}},
            "accusable_count": 0,
            "vetoed_count": 0,
            "open_count": 0,
            "kg_counts": {"nodes": {}, "edges": {}, "edge_sources": {}},
            "kg_collisions_count": 0,
            "kg_doc_collisions_count": 0,
            "final_only_detectors": FINAL_ONLY_DETECTORS,
            "slot_labels": SLOT_LABELS,
        }
    s = snap["summary"]
    by_status = s.get("hypotheses", {}).get("by_status", {})
    colls = snap["kg_collisions"]
    return {
        "ready": True,
        **s,
        "accusable_count": int(by_status.get("accusable", 0)),
        "vetoed_count": int(by_status.get("vetoed", 0)),
        "open_count": int(by_status.get("open", 0)),
        "kg_counts": snap["kg_counts"],
        "kg_collisions_count": len(colls),
        "kg_doc_collisions_count": sum(1 for c in colls if c.get("strength") == "doc"),
        "plan_count": len(_plan_rows(dataset, snap)),
        "final_only_detectors": FINAL_ONLY_DETECTORS,
        "slot_labels": SLOT_LABELS,
    }


def get_engine_hypotheses(
    dataset: str,
    *,
    status: str = "",
    limit: int = 100,
    include_evidence: bool = False,
) -> dict[str, Any]:
    snap = _snapshot(dataset)
    if not snap:
        return {"ready": False, "dataset": dataset, "total": 0, "matched": 0, "hypotheses": []}

    wanted = {w.strip() for w in status.split(",") if w.strip()} if status else set()
    items = snap["hypotheses"]
    if wanted:
        items = [h for h in items if h["status"] in wanted]

    out = []
    for h in items[:limit]:
        if include_evidence:
            out.append(h)
        else:
            out.append({k: v for k, v in h.items() if k != "evidence"})
    return {
        "ready": True,
        "dataset": dataset,
        "total": len(snap["hypotheses"]),
        "matched": len(items),
        "hypotheses": out,
    }


def get_engine_hypothesis_detail(dataset: str, hypothesis_id: int) -> dict[str, Any] | None:
    snap = _snapshot(dataset)
    if not snap:
        return None
    hyp = snap["by_id"].get(hypothesis_id)
    if not hyp:
        return None
    next_steps = [p for p in _plan_rows(dataset, snap) if p.get("hypothesis_id") == hypothesis_id]
    person_id = (hyp.get("person") or {}).get("id")
    party = (hyp.get("party") or "").lower()
    related_collisions = [
        c
        for c in snap["kg_collisions"]
        if (person_id and person_id in (c.get("staff_ids") or []))
        or (party and party in str(c.get("summary", "")).lower())
    ]
    return {
        **hyp,
        "planned_requests": next_steps,
        "kg_collisions": related_collisions[:8],
    }


def get_engine_plan(dataset: str, n: int = 15, cached_tx: set[str] | None = None) -> dict[str, Any]:
    snap = _snapshot(dataset)
    if not snap:
        return {"ready": False, "dataset": dataset, "n": n, "plan": []}
    cached = cached_tx or set()
    rows = []
    for r in _plan_rows(dataset, snap)[:n]:
        rows.append({**r, "pbc_cached": r.get("entry_number") in cached})
    return {"ready": True, "dataset": dataset, "n": n, "plan": rows}


def get_engine_kg_collisions(
    dataset: str,
    *,
    person_id: str | None = None,
    limit: int = 20,
    doc_only: bool = False,
) -> dict[str, Any]:
    snap = _snapshot(dataset)
    if not snap:
        return {"ready": False, "dataset": dataset, "count": 0, "collisions": [], "kg_counts": {}}
    colls = snap["kg_collisions"]
    if doc_only:
        colls = [c for c in colls if c.get("strength") == "doc"]
    if person_id:
        pid = person_id.strip()
        colls = [c for c in colls if pid in (c.get("staff_ids") or [])]
    return {
        "ready": True,
        "dataset": dataset,
        "count": len(colls[:limit]),
        "total": len(colls),
        "kg_counts": snap["kg_counts"],
        "collisions": colls[:limit],
    }


def write_engine_reasoning(dataset: str, hypothesis_id: int, *, draft: bool = False) -> dict[str, Any]:
    if not is_ready(dataset):
        raise FileNotFoundError(f"Engine database not ready for dataset '{dataset}'")
    con = _connect_ro(dataset)
    try:
        text = engine_llm.write_reasoning(con, hypothesis_id, require_accusable=not draft)
    finally:
        con.close()
    snap = _snapshot(dataset)
    hyp = snap["by_id"].get(hypothesis_id) if snap else None
    return {
        "dataset": dataset,
        "hypothesis_id": hypothesis_id,
        "status": hyp["status"] if hyp else None,
        "person": hyp["person"] if hyp else None,
        "entry_numbers": hyp["entry_numbers"] if hyp else [],
        "document_ids": hyp["document_ids"] if hyp else [],
        "reasoning": text,
    }


def match_lead_proof(dataset: str, lead: dict[str, Any]) -> dict[str, Any] | None:
    """Fast O(1) lookup attaching Het's 5-slot proof summary to a Dominik lead (does not alter lead ranking)."""
    snap = _snapshot(dataset)
    if not snap:
        return None
    candidates: list[dict[str, Any]] = []
    seen: set[int] = set()

    def _add(hyps: list[dict[str, Any]]) -> None:
        for h in hyps:
            if h["id"] not in seen:
                seen.add(h["id"])
                candidates.append(h)

    tx_ids = (lead.get("recommended_pbc_ids") or []) + (lead.get("all_transaction_ids") or [])[:12]
    for tx in tx_ids:
        _add(snap["by_entry"].get(tx, []))

    ent = lead.get("involved_entities") or {}
    pid = ent.get("person_id") or ent.get("preparer_id")   # manual-journal leads name their person as preparer
    if isinstance(pid, str) and pid.startswith("p-"):
        _add(snap["by_person"].get(pid, []))
    for key in ("supplier", "payee"):
        val = ent.get(key)
        if isinstance(val, str) and val.strip():
            _add(snap["by_party"].get(val.strip().lower(), []))

    if not candidates:
        return None

    # Prefer accusable > most slots filled > highest score_db (non-placeholder preferred on ties)
    def _rank_key(h: dict[str, Any]) -> tuple[int, int, int, float]:
        is_acc = 1 if h["status"] == "accusable" else 0
        is_vetoed = -1 if h["status"] == "vetoed" else 0
        is_real = 0 if str((h.get("person") or {}).get("id", "")).startswith("party:") else 1
        return (is_acc, is_vetoed, h["slots_filled"], is_real * 0.1 + float(h["score_db"]))

    best = max(candidates, key=_rank_key)
    return {
        "hypothesis_id": best["id"],
        "status": best["status"],
        "slots_filled": best["slots_filled"],
        "slots": best["slots"],
        "vetoes": best["vetoes"],
        "score_db": best["score_db"],
        "act": best["act"],
        "party": best["party"],
        "person": best["person"],
        "next_empty_slot": best["next_empty_slot"],
        "entry_numbers": list(best.get("entry_numbers") or [])[:20],
    }


def get_engine_for_entry(
    dataset: str,
    entry_id: str,
    *,
    person_ids: list[str] | None = None,
    memo: str = "",
) -> dict[str, Any]:
    """Return Het 5-slot hypotheses & KG collisions relevant to an inspected ledger entry."""
    snap = _snapshot(dataset)
    if not snap:
        return {"ready": False, "hypotheses": [], "kg_collisions": []}

    found: list[dict[str, Any]] = []
    seen: set[int] = set()

    def _add(h: dict[str, Any]) -> None:
        if h["id"] not in seen:
            seen.add(h["id"])
            found.append(h)

    for h in snap["by_entry"].get(entry_id, []):
        _add(h)

    memo_l = (memo or "").lower()
    for pid in person_ids or []:
        for h in snap["by_person"].get(pid, []):
            # Only add person hypotheses whose party appears in the memo or that have no party or are accusable/vetoed
            party_l = (h.get("party") or "").lower()
            if not party_l or party_l in memo_l or entry_id in h["entry_numbers"]:
                _add(h)

    # Sort: accusable first, then vetoed, then highest slots_filled & score
    found.sort(
        key=lambda h: (
            0 if h["status"] == "accusable" else (1 if h["status"] == "vetoed" else 2),
            -h["slots_filled"],
            -float(h["score_db"]),
        )
    )

    pids = set(person_ids or [])
    for h in found:
        pid = (h.get("person") or {}).get("id")
        if pid and pid.startswith("p-"):
            pids.add(pid)

    colls = [
        c
        for c in snap["kg_collisions"]
        if entry_id in (c.get("entries") or [])
        or bool(pids.intersection(c.get("staff_ids") or []))
    ]

    return {
        "ready": True,
        "hypotheses": found[:6],
        "kg_collisions": colls[:8],
    }


def verify_accusation_with_engine(
    dataset: str,
    person_id: str,
    transaction_ids: list[str],
) -> dict[str, Any]:
    """Cross-check a proposed accusation against Het's deterministic 5-slot proof gate & vetoes."""
    snap = _snapshot(dataset)
    if not snap:
        return {
            "available": False,
            "status": "unavailable",
            "slots_filled": 0,
            "slots": {s: False for s in engine_ev.SLOTS},
            "vetoes": [],
            "summary": "Deterministic 5-slot engine database not built for this dataset yet.",
        }

    tx_set = set(transaction_ids)
    person_hyps = list(snap["by_person"].get(person_id, []))
    if not person_hyps:
        return {
            "available": True,
            "matched_hypothesis_id": None,
            "status": "no_hypothesis",
            "slots_filled": 0,
            "slots": {s: False for s in engine_ev.SLOTS},
            "vetoes": [],
            "summary": f"No hypothesis recorded for {person_id} in the deterministic 5-slot proof engine.",
        }

    # Only a case built on the cited entries can vouch for this accusation: a proven case on other entries says
    # nothing about these. Among overlapping cases a veto wins, so one excuse on these entries blocks the filing.
    overlapping = [h for h in person_hyps if tx_set.intersection(h["entry_numbers"])]
    if not overlapping:
        proven = [h for h in person_hyps if h["status"] == "accusable"]
        hint = (f" The engine has a proven case for this person on {', '.join(proven[0]['entry_numbers'][:6])}:"
                f" cite those entries instead." if proven else "")
        return {
            "available": True,
            "matched_hypothesis_id": None,
            "status": "no_overlap",
            "slots_filled": 0,
            "slots": {s: False for s in engine_ev.SLOTS},
            "vetoes": [],
            "suggested_entry_numbers": proven[0]["entry_numbers"] if proven else [],
            "summary": f"None of the cited entries belongs to a 5-slot case for {person_id}.{hint}",
        }
    overlapping.sort(
        key=lambda h: (
            0 if h["status"] == "vetoed" else (1 if h["status"] == "accusable" else 2),
            -h["slots_filled"],
            -float(h["score_db"]),
        )
    )
    best = overlapping[0]

    if best["status"] == "accusable":
        summary = (
            f"5-Slot Proof Engine VERIFIED ACCUSABLE: all 5/5 proof slots (S1–S5) filled with 0 vetoes "
            f"(score {best['score_db']:+.1f} dB, act '{best['act']}')."
        )
    elif best["status"] == "vetoed":
        veto_names = ", ".join(v["kind"] for v in best["veto_details"]) or "veto"
        summary = (
            f"5-Slot Proof Engine VETOED ({veto_names}): exculpatory control/explanation blocks filing "
            f"({best['slots_filled']}/5 slots filled)."
        )
    else:
        missing = [s for s in engine_ev.SLOTS if not best["slots"][s]]
        summary = (
            f"5-Slot Proof Engine OPEN ({best['slots_filled']}/5 slots filled; missing {', '.join(missing)}). "
            f"Verify remaining slots before accusing."
        )

    return {
        "available": True,
        "matched_hypothesis_id": best["id"],
        "status": best["status"],
        "slots_filled": best["slots_filled"],
        "slots": best["slots"],
        "slot_details": best["slot_details"],
        "vetoes": best["veto_details"],
        "score_db": best["score_db"],
        "probability": best["probability"],
        "act": best["act"],
        "party": best["party"],
        "next_empty_slot": best["next_empty_slot"],
        "entry_numbers": best["entry_numbers"],
        "document_ids": best["document_ids"],
        "summary": summary,
    }
