"""Vouch FastAPI Backend — Interactive Audit Investigation Workbench API."""
from __future__ import annotations

# Bootstrap Aikido Zen BEFORE importing HTTP/SQL/FastAPI modules so runtime protection covers every sink.
from backend import security_zen

security_zen.bootstrap_zen()

import gzip
import logging
import mimetypes
import re
import shutil
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend import clickhouse_analytics, file_search, het_engine
from backend.auth import auth_router, require_auditor
from backend.config import settings
from backend.dataset_loader import DatasetStore
from backend.evidence_analyzer import EvidenceAnalyzer
from backend.forensic_engine import ForensicEngine
from backend.pbc_client import AuditClueClient, PBCClientError
from backend.voi_ranker import apply_adaptive_voi_ranking

log = logging.getLogger("vouch")

SERVER_BOOT_ID: str = uuid.uuid4().hex


def reset_practice_clean_slate() -> dict[str, Any]:
    """Wipe all API-fetched PBC files, caches, accusations, and derived doc state for Practice ONLY.

    Keeps only the free base files (`ledger.csv.gz`, `ledger.csv`, `records.zip`, `records/`, `ledger.duckdb`)
    and rebuilds a clean base-files-only `engine.sqlite`. Never touches `final`.
    """
    ds = "practice"
    ds_dir = settings.data_dir / ds
    removed: list[str] = []

    _LEADS_CACHE.pop(ds, None)
    _CLIENTS.pop(ds, None)
    het_engine.invalidate_cache(ds)

    if ds_dir.exists():
        for fname in (
            "pbc_cache.db",
            "pbc_cache.db-wal",
            "pbc_cache.db-shm",
            "engine.sqlite",
            "engine.sqlite-wal",
            "engine.sqlite-shm",
        ):
            p = ds_dir / fname
            if p.exists():
                try:
                    p.unlink()
                    removed.append(fname)
                except OSError as exc:
                    log.warning("practice clean-slate: could not remove %s: %s", p, exc)

        for dname in ("pbc_docs", "pbc", "llm_cache"):
            d = ds_dir / dname
            if d.exists():
                try:
                    shutil.rmtree(d)
                    removed.append(f"{dname}/")
                except OSError as exc:
                    log.warning("practice clean-slate: could not remove %s: %s", d, exc)

        # Rebuild base-files-only engine.sqlite if the free base files are already present
        records_idx = ds_dir / "records" / "index.csv"
        plain_csv = ds_dir / "ledger.csv"
        gz_csv = ds_dir / "ledger.csv.gz"
        if records_idx.exists() and (plain_csv.exists() or gz_csv.exists()):
            if not plain_csv.exists() and gz_csv.exists():
                try:
                    with gzip.open(gz_csv, "rb") as src, plain_csv.open("wb") as dst:
                        shutil.copyfileobj(src, dst)
                except OSError as exc:
                    log.warning("practice clean-slate: could not decompress ledger.csv.gz: %s", exc)
            if plain_csv.exists():
                try:
                    het_engine.ensure_engine_db(ds, rebuild=True)
                except Exception as exc:  # noqa: BLE001
                    log.warning("practice clean-slate: could not rebuild base engine.sqlite: %s", exc)

    log.info("practice clean-slate reset complete (removed=%s)", removed)
    return {"dataset": ds, "removed": removed}


@asynccontextmanager
async def _lifespan(_app: FastAPI):  # type: ignore[no-untyped-def]
    global SERVER_BOOT_ID
    SERVER_BOOT_ID = uuid.uuid4().hex
    if settings.practice_clean_slate:
        reset_practice_clean_slate()
    yield


app = FastAPI(
    title="Vouch — Audit Clue Investigation Workbench",
    version="1.2.0",
    description="High-precision forensic audit workbench combining DuckDB VoI triage, deterministic 5-slot proof engine, ClickHouse chDB OLAP, Vonage OAuth 2.0, and Aikido Zen firewall.",
    lifespan=_lifespan,
)

security_zen.attach_fastapi_middleware(app)


@app.middleware("http")
async def _zen_identity(request, call_next):  # type: ignore[no-untyped-def]
    """Tell Aikido Zen who is calling. Added after the Zen middleware, so it runs first (outer layer) and Zen's
    per-user attack reports and rate limits see the signed-in auditor."""
    if security_zen.is_active():
        from backend.auth import auth_service, extract_token_from_request

        token = extract_token_from_request(request)
        if token:
            try:
                user = auth_service.verify_access_token(token)
                security_zen.bind_auditor_identity(user.sub, user.name)
            except Exception:  # noqa: BLE001 - an invalid token is handled by require_auditor
                pass
    return await call_next(request)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)

# Every platform API route below requires an authenticated Auditor session
protected = APIRouter(dependencies=[Depends(require_auditor)])

# Per-dataset in-memory caches for fast interactive UX
_LEADS_CACHE: dict[str, tuple[float, list[dict[str, Any]]]] = {}
_CLIENTS: dict[str, AuditClueClient] = {}
VALID_DATASETS = {"practice", "final"}


def _validate_dataset(dataset: str) -> str:
    ds = dataset.lower().strip()
    if ds not in VALID_DATASETS:
        raise HTTPException(status_code=400, detail=f"Invalid dataset '{dataset}'. Must be 'practice' or 'final'.")
    return ds


def _get_store(dataset: str) -> DatasetStore:
    ds = _validate_dataset(dataset)
    return DatasetStore.get(ds)


def _get_client(dataset: str) -> AuditClueClient:
    ds = _validate_dataset(dataset)
    if ds not in _CLIENTS:
        _CLIENTS[ds] = AuditClueClient(ds)
    return _CLIENTS[ds]


def _get_leads(dataset: str, refresh: bool = False) -> list[dict[str, Any]]:
    ds = _validate_dataset(dataset)
    cached = _LEADS_CACHE.get(ds)
    if cached and not refresh and (time.time() - cached[0]) < 600:
        return cached[1]
    store = _get_store(ds)
    engine = ForensicEngine(store)
    leads = engine.run_all()
    _LEADS_CACHE[ds] = (time.time(), leads)
    return leads


# ------------------------------------------------------------------
# Request Models
# ------------------------------------------------------------------
class PBCRequestBody(BaseModel):
    # Team rule: at most 3 entries per request (each entry is 1 unit; the client sends them one per POST).
    transaction_ids: list[str] = Field(..., min_length=1, max_length=3)
    download_docs: bool = True


class FileSearchBody(BaseModel):
    q: str = Field("", max_length=200)
    limit: int = Field(8, ge=1, le=50)
    # None searches every retrieved document; a list limits documents to those entries ([] = none).
    tx_ids: list[str] | None = None


class AccuseRequestBody(BaseModel):
    name: str = Field(..., min_length=2)
    employee_id: str | None = None
    transaction_ids: list[str] = Field(..., min_length=1)
    document_ids: list[str] = Field(..., min_length=1)
    reasoning: str = Field(..., min_length=10)
    # A human may file past the server gate only by typing why (logged with the accusation).
    override_reason: str | None = Field(None, max_length=2000)


class DraftReasoningBody(BaseModel):
    person_id: str = Field(..., min_length=2)
    transaction_ids: list[str] = Field(default_factory=list)
    document_ids: list[str] = Field(default_factory=list)


# Team decision (29 Nov): a person clicks to file every accusation, on practice and on the Final. Autopilot may fetch
# documents and clear look-alikes on its own, then stops at "ready for your approval". If this is ever switched on,
# automatic filing still goes through _accusation_gate, the same check as a manual filing.
AUTOPILOT_MAY_FILE = False


class AutopilotStepBody(BaseModel):
    mode: str = Field("manual", description="manual | assisted | autonomous")
    lead_id: str | None = None
    entry_id: str | None = None
    auto_submit_accusation: bool = False
    require_multi_doc: bool = True
    exclude_lead_ids: list[str] = Field(default_factory=list)


class ClickHouseQueryBody(BaseModel):
    sql: str = Field(..., min_length=6, max_length=4000)


class BlockApiBody(BaseModel):
    blocked: bool


# ------------------------------------------------------------------
# Core Status & Dataset Sync
# ------------------------------------------------------------------
@app.get("/api/health")
def health() -> dict[str, Any]:
    return {
        "status": "ok",
        "service": "Vouch",
        "version": "1.2.0",
        "server_boot_id": SERVER_BOOT_ID,
        "practice_clean_slate": bool(settings.practice_clean_slate),
        "partners": {
            "clickhouse": clickhouse_analytics.get_clickhouse_status(),
            "aikido_zen": security_zen.get_zen_status(),
        },
    }


@protected.get("/api/status")
def get_status() -> dict[str, Any]:
    datasets: dict[str, Any] = {}
    for ds in ("practice", "final"):
        store = DatasetStore.get(ds)
        client = _get_client(ds)
        ready = store.is_ready()
        usage: dict[str, Any] | None = None
        acc_summary: dict[str, Any] | None = None
        try:
            usage = client.get_usage()
        except Exception:
            usage = None
        try:
            acc_data = client.list_accusations()
            accs = acc_data.get("accusations", [])
            acc_summary = {
                "total": len(accs),
                "confirmed": sum(1 for a in accs if a.get("correct") is True),
                "wrong": sum(1 for a in accs if a.get("correct") is False),
                "standing": sum(1 for a in accs if not a.get("withdrawn")),
            }
        except Exception:
            acc_summary = None

        cached_tx = client.get_cached_tx_ids()
        cached_docs = client.get_all_cached_documents()
        datasets[ds] = {
            "ready": ready,
            "cached_transactions": len(cached_tx),
            "cached_documents": len(cached_docs),
            "usage": usage,
            "accusations": acc_summary,
        }
    return {
        "team": "Vouch",
        "api_base": settings.audit_clue_base_url,
        "token_configured": bool(settings.audit_clue_token),
        "block_api_requests": bool(settings.block_api_requests),
        "server_boot_id": SERVER_BOOT_ID,
        "practice_clean_slate": bool(settings.practice_clean_slate),
        "datasets": datasets,
    }


@protected.post("/api/dev/block-api")
def set_block_api_requests(body: BlockApiBody) -> dict[str, Any]:
    """Toggle the outbound Audit Clue kill switch; the value is kept in data/.block_api_requests across restarts."""
    blocked = settings.set_block_api(bool(body.blocked))
    out: dict[str, Any] = {"block_api_requests": blocked}
    if blocked and not body.blocked:
        out["note"] = "Still blocked: BLOCK_API_REQUESTS=true in the environment or .env forces the switch on."
    return out


@protected.post("/api/datasets/{dataset}/sync")
def sync_dataset(dataset: str, rebuild: bool = False) -> dict[str, Any]:
    """Download free ledger.csv.gz + records.zip and build DuckDB index (works live when Final releases!)."""
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    t0 = time.perf_counter()
    try:
        dl = store.ensure_downloaded()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to download dataset '{ds}': {exc}") from exc
    if rebuild:
        store.rebuild()
    else:
        store.connect()
    _LEADS_CACHE.pop(ds, None)
    engine_ready = False
    try:
        engine_ready = het_engine.ensure_engine_db(ds, rebuild=rebuild)
    except Exception:
        engine_ready = False
    overview = store.get_company_overview()
    return {
        "sync": dl,
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "overview": overview,
        "engine_ready": engine_ready,
    }


@protected.get("/api/datasets/{dataset}/overview")
def get_overview(dataset: str) -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' is not downloaded yet. Click Sync to download.")
    client = _get_client(ds)
    overview = store.get_company_overview()
    cached_tx = client.get_cached_tx_ids()
    cached_docs = client.get_all_cached_documents()
    analyzer = EvidenceAnalyzer(store, client)
    graph = analyzer.build_evidence_graph()

    usage = None
    accusations = None
    try:
        usage = client.get_usage()
    except Exception:
        pass
    try:
        accusations = client.list_accusations()
    except Exception:
        pass

    return {
        **overview,
        "cached_transactions": len(cached_tx),
        "cached_documents": len(cached_docs),
        "smoking_gun_count": len(graph["smoking_guns"]),
        "smoking_guns": graph["smoking_guns"],
        "shared_account_count": len(graph["shared_accounts"]),
        "usage": usage,
        "accusations_summary": {
            "total": len((accusations or {}).get("accusations", [])),
            "confirmed": sum(1 for a in (accusations or {}).get("accusations", []) if a.get("correct") is True),
            "wrong": sum(1 for a in (accusations or {}).get("accusations", []) if a.get("correct") is False),
        },
    }


@protected.get("/api/datasets/{dataset}/statistics")
def get_ledger_statistics(dataset: str) -> dict[str, Any]:
    """Comprehensive zero-cost statistics computed directly over the initial CSV ledger."""
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' is not downloaded yet.")
    return store.get_ledger_statistics()


@protected.get("/api/datasets/{dataset}/pipeline")
def get_pipeline_trace(dataset: str) -> dict[str, Any]:
    """Live per-detector telemetry showing how raw ledger lines reduce down to prioritized leads."""
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' is not downloaded yet.")

    engine = ForensicEngine(store)
    trace = engine.run_with_trace()

    # Also compute live Empirical-Bayes category posteriors (0 API calls)
    client = _get_client(ds)
    cached_tx = client.get_cached_tx_ids()
    analyzer = EvidenceAnalyzer(store, client)
    graph = analyzer.build_evidence_graph()
    sg_by_tx: dict[str, list[dict[str, Any]]] = {}
    for sg in graph["smoking_guns"]:
        for tx in sg.get("transaction_ids", []):
            sg_by_tx.setdefault(tx, []).append(sg)

    verdict_by_tx: dict[str, dict[str, Any]] = {}
    all_cached = client.get_all_cached_documents()
    home_idx = analyzer._extract_personnel_home_addresses(all_cached)
    for tx_id in cached_tx:
        det = store.get_entry_detail(tx_id)
        if not det:
            continue
        tx_docs = client.get_documents_for_transactions([tx_id])
        tx_sgs = list(sg_by_tx.get(tx_id, []))
        tx_sgs.extend(analyzer._check_expense_receipt_delta(tx_id, tx_docs))
        tx_sgs.extend(analyzer._check_payee_address_mismatch(tx_id, tx_docs, home_idx))
        tx_traps = analyzer.evaluate_transaction_traps(tx_id, tx_docs)
        tx_attrs = analyzer.compute_person_attribution(det, tx_docs, tx_sgs)
        verdict_by_tx[tx_id] = analyzer.evaluate_evidence_verdict(det, tx_docs, tx_sgs, tx_traps, tx_attrs)

    confirmed_tx_ids: set[str] = set()
    confirmed_person_ids: set[str] = set()
    accs: list[dict[str, Any]] = []
    try:
        accs = (client.list_accusations() or {}).get("accusations", [])
        for a in accs:
            if a.get("correct") is True and not a.get("withdrawn"):
                for tx in a.get("transaction_ids") or []:
                    confirmed_tx_ids.add(tx)
                if a.get("employee_id"):
                    confirmed_person_ids.add(str(a["employee_id"]).strip().lower())
    except Exception:
        pass

    voi_meta = apply_adaptive_voi_ranking(
        trace["leads"],
        verdict_by_tx=verdict_by_tx,
        confirmed_tx_ids=confirmed_tx_ids,
        confirmed_person_ids=confirmed_person_ids,
        accusations=accs,
    )

    return {
        "dataset": ds,
        "funnel": trace["funnel"],
        "source_counts": trace["source_counts"],
        "policy_thresholds": trace["policy_thresholds"],
        "detectors": trace["detectors"],
        "category_posteriors": voi_meta["category_posteriors"],
        "next_recommended_pull": voi_meta["next_recommended_pull"],
        "pending_leads_count": voi_meta["pending_leads_count"],
        "het_engine": het_engine.get_engine_summary(ds),
    }


# ------------------------------------------------------------------
# Forensic Leads Triage
# ------------------------------------------------------------------
@protected.get("/api/datasets/{dataset}/leads")
def list_leads(
    dataset: str,
    category: str = Query("", description="Filter by category"),
    severity: str = Query("", description="Filter by severity"),
    q: str = Query("", description="Search text"),
    refresh: bool = False,
) -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' not downloaded yet.")

    leads = _get_leads(ds, refresh=refresh)
    client = _get_client(ds)
    cached_tx = client.get_cached_tx_ids()
    analyzer = EvidenceAnalyzer(store, client)
    graph = analyzer.build_evidence_graph()

    sg_by_tx: dict[str, list[dict[str, Any]]] = {}
    for sg in graph["smoking_guns"]:
        for tx in sg.get("transaction_ids", []):
            sg_by_tx.setdefault(tx, []).append(sg)

    enriched = []
    categories: dict[str, int] = {}
    for lead in leads:
        cat = lead["category"]
        categories[cat] = categories.get(cat, 0) + 1
        if category and cat != category:
            continue
        if severity and lead["severity"] != severity:
            continue
        if q and q.lower() not in (lead["title"] + " " + lead["description"]).lower():
            continue

        rec_ids = lead.get("recommended_pbc_ids", [])
        all_ids = lead.get("all_transaction_ids", [])
        cached_rec = [tx for tx in rec_ids if tx in cached_tx]
        uncached_rec = [tx for tx in rec_ids if tx not in cached_tx]
        cached_any = [tx for tx in all_ids if tx in cached_tx]
        lead_sgs = []
        seen = set()
        for tx in set(rec_ids + all_ids):
            for sg in sg_by_tx.get(tx, []):
                if sg["label"] not in seen:
                    seen.add(sg["label"])
                    lead_sgs.append({"code": sg["code"], "label": sg["label"]})

        proof = het_engine.match_lead_proof(ds, lead)
        enriched.append(
            {
                **lead,
                "cached_rec_count": len(cached_rec),
                "uncached_rec_cost": len(uncached_rec),
                "cached_total_count": len(cached_any),
                "cached_entry_ids": list(dict.fromkeys(cached_rec + cached_any)),
                "smoking_guns": lead_sgs,
                "engine_proof": proof,
                # proof entries whose documents are held: "Inspect proof" opens one of these, 0 units
                "proof_entries_held": [e for e in (proof or {}).get("entry_numbers", []) if e in cached_tx],
            }
        )

    # Adaptive Active-Feature-Acquisition (Empirical-Bayes VoI) enrichment over already-cached bundles (0 API calls!)
    verdict_by_tx: dict[str, dict[str, Any]] = {}
    all_cached = client.get_all_cached_documents()
    home_idx = analyzer._extract_personnel_home_addresses(all_cached)
    for tx_id in cached_tx:
        det = store.get_entry_detail(tx_id)
        if not det:
            continue
        tx_docs = client.get_documents_for_transactions([tx_id])
        tx_sgs = list(sg_by_tx.get(tx_id, []))
        tx_sgs.extend(analyzer._check_expense_receipt_delta(tx_id, tx_docs))
        tx_sgs.extend(analyzer._check_payee_address_mismatch(tx_id, tx_docs, home_idx))
        tx_traps = analyzer.evaluate_transaction_traps(tx_id, tx_docs)
        tx_attrs = analyzer.compute_person_attribution(det, tx_docs, tx_sgs)
        verdict_by_tx[tx_id] = analyzer.evaluate_evidence_verdict(det, tx_docs, tx_sgs, tx_traps, tx_attrs)

    confirmed_tx_ids: set[str] = set()
    confirmed_person_ids: set[str] = set()
    accs: list[dict[str, Any]] = []
    try:
        accs = (client.list_accusations() or {}).get("accusations", [])
        for a in accs:
            if a.get("correct") is True and not a.get("withdrawn"):
                for tx in a.get("transaction_ids") or []:
                    confirmed_tx_ids.add(tx)
                if a.get("employee_id"):
                    confirmed_person_ids.add(str(a["employee_id"]).strip().lower())
    except Exception:
        pass

    voi_meta = apply_adaptive_voi_ranking(
        enriched,
        verdict_by_tx=verdict_by_tx,
        confirmed_tx_ids=confirmed_tx_ids,
        confirmed_person_ids=confirmed_person_ids,
        accusations=accs,
    )

    return {
        "dataset": ds,
        "total": len(enriched),
        "categories": categories,
        "leads": enriched,
        **voi_meta,
    }


# ------------------------------------------------------------------
# 1M-Row Ledger Explorer & Entry Detail
# ------------------------------------------------------------------
@protected.get("/api/datasets/{dataset}/ledger")
def search_ledger(
    dataset: str,
    q: str = "",
    source: str = "",
    account: str = "",
    preparer: str = "",
    approver: str = "",
    date_from: str = "",
    date_to: str = "",
    min_amount: float | None = None,
    max_amount: float | None = None,
    sort: str = "date_desc",
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' not downloaded yet.")
    client = _get_client(ds)
    cached_tx = client.get_cached_tx_ids()
    res = store.search_ledger(
        q=q,
        source=source,
        account=account,
        preparer=preparer,
        approver=approver,
        date_from=date_from,
        date_to=date_to,
        min_amount=min_amount,
        max_amount=max_amount,
        sort=sort,
        limit=limit,
        offset=offset,
    )
    for item in res["items"]:
        item["pbc_cached"] = item["entry_id"] in cached_tx
    return res


@protected.get("/api/datasets/{dataset}/entries/{entry_id}")
def get_entry_detail(dataset: str, entry_id: str) -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    detail = store.get_entry_detail(entry_id)
    if not detail:
        raise HTTPException(status_code=404, detail=f"Entry '{entry_id}' not found")
    client = _get_client(ds)
    cached_tx = client.get_cached_tx_ids()
    pbc_cached = entry_id in cached_tx
    docs = client.get_documents_for_transactions([entry_id]) if pbc_cached else []
    unavailable = client.get_unavailable_for_transactions([entry_id]) if pbc_cached else []

    analyzer = EvidenceAnalyzer(store, client)
    all_cached = client.get_all_cached_documents()
    home_idx = analyzer._extract_personnel_home_addresses(all_cached)

    analyzed_docs = []
    smoking_guns = []
    for d in docs:
        info = analyzer.analyze_document(d)
        analyzed_docs.append(
            {
                "document_id": d["document_id"],
                "filename": d["filename"],
                "content_type": d["content_type"],
                "bytes": d.get("bytes"),
                "transaction_ids": d.get("transaction_ids", []),
                "red_flags": info["red_flags"],
                "accounts": info["accounts"],
                "person_ids": info["person_ids"],
                "entry_ids": info["entry_ids"],
                "parsed": d.get("parsed"),
            }
        )
        for fl in info["red_flags"]:
            if fl.get("severity") == "smoking_gun":
                smoking_guns.append({"document_id": d["document_id"], "filename": d["filename"], **fl})

    if docs:
        smoking_guns.extend(analyzer._check_expense_receipt_delta(entry_id, docs))
        smoking_guns.extend(analyzer._check_payee_address_mismatch(entry_id, docs, home_idx))

    traps = analyzer.evaluate_transaction_traps(entry_id, docs)
    person_attributions = analyzer.compute_person_attribution(detail, docs, smoking_guns)
    evidence_verdict = analyzer.evaluate_evidence_verdict(detail, docs, smoking_guns, traps, person_attributions)

    for rel in detail["related_entries"]:
        rel["pbc_cached"] = rel["entry_id"] in cached_tx

    entry_pids = list(
        dict.fromkeys(
            pid
            for pid in (
                [detail["entry"].get("preparer_id"), detail["entry"].get("approver_id")]
                + [a.get("person_id") for a in person_attributions]
                + [p for d in analyzed_docs for p in (d.get("person_ids") or [])]
            )
            if isinstance(pid, str) and pid.startswith("p-")
        )
    )
    engine_context = het_engine.get_engine_for_entry(
        ds,
        entry_id,
        person_ids=entry_pids,
        memo=detail["entry"].get("memo", ""),
    )

    # Pull in any cross-referenced cached documents mentioned by smoking guns, verdict checks, or the 5-slot engine
    # (e.g., the personnel file whose home address matches a payee bank account's address) so the auditor can open them directly.
    cached_by_id = {d["document_id"]: d for d in all_cached}
    existing_doc_ids = {ad["document_id"] for ad in analyzed_docs}
    cross_refs: dict[str, str] = {}

    def _note_ref(did: str | None, reason: str) -> None:
        if did and did in cached_by_id and did not in existing_doc_ids and did not in cross_refs:
            cross_refs[did] = reason

    for sg in smoking_guns:
        _note_ref(sg.get("document_id"), sg.get("label") or "Referenced by smoking gun")
        lp = sg.get("linked_person")
        if isinstance(lp, dict):
            _note_ref(lp.get("source_doc"), f"Linked personnel record ({lp.get('name') or lp.get('person_id')})")
            lp_pid = lp.get("person_id")
            if lp_pid:
                for cd in all_cached:
                    if cd["filename"].startswith(f"personnel_file-{lp_pid}"):
                        _note_ref(cd["document_id"], f"Personnel file for {lp.get('name') or lp_pid}")

    for chk in (evidence_verdict or {}).get("checks") or []:
        _note_ref(chk.get("document_id"), chk.get("label") or "Referenced by verdict check")

    if engine_context and engine_context.get("ready"):
        for hyp in engine_context.get("hypotheses") or []:
            if hyp.get("status") == "dropped":
                continue
            for slot_key, sdet in (hyp.get("slot_details") or {}).items():
                for item in sdet.get("items") or []:
                    _note_ref(item.get("document_id"), f"Proof {slot_key}: {sdet.get('label') or item.get('kind')}")
            for veto in hyp.get("veto_details") or []:
                _note_ref(veto.get("document_id"), f"Exculpatory veto: {veto.get('kind')}")
        for col in engine_context.get("kg_collisions") or []:
            for did in col.get("documents") or []:
                _note_ref(did, f"Shared entity collision ({(col.get('key') or {}).get('label') or col.get('kind')})")

    for ref_did, ref_reason in cross_refs.items():
        cd = cached_by_id[ref_did]
        info = analyzer.analyze_document(cd)
        analyzed_docs.append(
            {
                "document_id": cd["document_id"],
                "filename": cd["filename"],
                "content_type": cd["content_type"],
                "bytes": cd.get("bytes"),
                "transaction_ids": cd.get("transaction_ids", []),
                "red_flags": info["red_flags"],
                "accounts": info["accounts"],
                "person_ids": info["person_ids"],
                "entry_ids": info["entry_ids"],
                "parsed": cd.get("parsed"),
                "cross_referenced": True,
                "cross_ref_reason": ref_reason,
            }
        )
        existing_doc_ids.add(ref_did)

    highlights_by_doc = analyzer.compute_document_highlights(
        detail,
        analyzed_docs,
        smoking_guns,
        traps,
        evidence_verdict,
        engine_context,
    )
    for ad in analyzed_docs:
        ad["highlights"] = highlights_by_doc.get(ad["document_id"], [])

    return {
        **detail,
        "pbc_cached": pbc_cached,
        "pbc_cost_if_fetched": 0 if pbc_cached else 1,
        "documents": analyzed_docs,
        "unavailable": unavailable,
        "smoking_guns": smoking_guns,
        "trap_warnings": traps,
        "person_attributions": person_attributions,
        "evidence_verdict": evidence_verdict,
        "engine_context": engine_context,
    }


# ------------------------------------------------------------------
# Free Company Records Browser
# ------------------------------------------------------------------
@protected.get("/api/datasets/{dataset}/records")
def list_records(dataset: str, q: str = "") -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    files = store.list_record_files()
    if q:
        ql = q.lower()
        files = [f for f in files if any(ql in str(v).lower() for v in f.values())]
    return {"dataset": ds, "total": len(files), "records": files}


@protected.get("/api/datasets/{dataset}/records/file")
def read_record_file(dataset: str, path: str = Query(..., description="Relative path inside records/")) -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    try:
        return store.read_record_file(path)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@protected.post("/api/datasets/{dataset}/search")
def search_files(dataset: str, body: FileSearchBody) -> dict[str, Any]:
    """Full-text search by file name and content over retrieved documents and records (0 metered units)."""
    ds = _validate_dataset(dataset)
    res = file_search.search_files(
        store=_get_store(ds),
        client=_get_client(ds),
        q=body.q,
        limit=body.limit,
        tx_ids=body.tx_ids,
    )
    return {"dataset": ds, **res}


# ------------------------------------------------------------------
# Metered PBC Cache-First Endpoints (Cost Preview + Fetch)
# ------------------------------------------------------------------
@protected.post("/api/datasets/{dataset}/pbc/preview")
def preview_pbc_cost(dataset: str, body: PBCRequestBody) -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    client = _get_client(ds)
    cleaned = list(dict.fromkeys(tx.strip() for tx in body.transaction_ids if tx.strip()))
    cached = client.get_cached_tx_ids()
    already_cached = [tx for tx in cleaned if tx in cached]
    new_to_bill = [tx for tx in cleaned if tx not in cached]
    return {
        "dataset": ds,
        "requested": cleaned,
        "already_cached": already_cached,
        "new_to_bill": new_to_bill,
        "estimated_metered_units": len(new_to_bill),
        "units_saved_by_cache": len(already_cached),
    }


@protected.post("/api/datasets/{dataset}/pbc")
def fetch_pbc(dataset: str, body: PBCRequestBody) -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    client = _get_client(ds)
    t0 = time.perf_counter()
    try:
        res = client.request_pbc(body.transaction_ids, download_docs=body.download_docs)
    except PBCClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.payload) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    clickhouse_analytics.log_telemetry_event(
        dataset=ds,
        event_type="pbc_fetch",
        elapsed_ms=(time.perf_counter() - t0) * 1000.0,
        units_delta=int(res.get("metered_units_spent_now") or 0),
        cache_hit=len(res.get("fetched_from_api") or []) == 0,
        detail=f"requested={len(res.get('requested_ids') or [])}, cached={len(res.get('served_from_cache') or [])}",
    )

    engine_refresh = None
    if res.get("fetched_from_api"):
        try:
            engine_refresh = het_engine.refresh_after_pbc(ds)
        except Exception:
            engine_refresh = None

    analyzer = EvidenceAnalyzer(store, client)
    graph = analyzer.build_evidence_graph(tx_filter=res["requested_ids"])
    return {
        **res,
        "smoking_guns": graph["smoking_guns"],
        "shared_accounts": graph["shared_accounts"],
        "engine_refresh": engine_refresh,
    }


# ------------------------------------------------------------------
# Evidence Locker (Cached PBC Documents + Raw Preview Streaming)
# ------------------------------------------------------------------
@protected.get("/api/datasets/{dataset}/documents")
def list_documents(dataset: str, q: str = "", flagged_only: bool = False) -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    client = _get_client(ds)
    docs = client.get_all_cached_documents()
    analyzer = EvidenceAnalyzer(store, client)

    items = []
    ql = q.lower().strip()
    for d in docs:
        info = analyzer.analyze_document(d)
        if flagged_only and not info["red_flags"]:
            continue
        if ql:
            hay = f"{d['filename']} {d['document_id']} {' '.join(d.get('transaction_ids', []))} {info['text_preview']}".lower()
            if ql not in hay:
                continue
        items.append(
            {
                "document_id": d["document_id"],
                "filename": d["filename"],
                "content_type": d["content_type"],
                "bytes": d.get("bytes"),
                "transaction_ids": d.get("transaction_ids", []),
                "accounts": info["accounts"],
                "person_ids": info["person_ids"],
                "red_flags": info["red_flags"],
                "text_preview": info["text_preview"],
            }
        )
    return {"dataset": ds, "total": len(items), "documents": items}


@protected.get("/api/datasets/{dataset}/documents/{document_id}")
def get_document_detail(dataset: str, document_id: str) -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    client = _get_client(ds)
    doc = client.get_document_by_id(document_id)
    if not doc:
        raise HTTPException(status_code=404, detail=f"Document '{document_id}' not found in local cache")
    analyzer = EvidenceAnalyzer(store, client)
    info = analyzer.analyze_document(doc)
    return {
        **doc,
        "red_flags": info["red_flags"],
        "accounts": info["accounts"],
        "person_ids": info["person_ids"],
        "entry_ids": info["entry_ids"],
    }


@protected.post("/api/datasets/{dataset}/documents/{document_id}/analyze")
def analyze_document_ai(dataset: str, document_id: str, force: bool = False) -> dict[str, Any]:
    """Invoke Gemini Vision (for scans/images) or semantic email/contract analysis on demand and cache in SQLite."""
    ds = _validate_dataset(dataset)
    client = _get_client(ds)
    try:
        doc = client.analyze_document_with_ai(document_id, force=force)
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"AI analysis failed: {exc}") from exc
    return {
        "document_id": doc["document_id"],
        "filename": doc["filename"],
        "parsed": doc.get("parsed"),
    }


@protected.get("/api/datasets/{dataset}/documents/{document_id}/raw")
def stream_document_raw(dataset: str, document_id: str) -> Any:
    ds = _validate_dataset(dataset)
    client = _get_client(ds)
    doc = client.get_document_by_id(document_id)
    if not doc or not doc.get("local_path"):
        raise HTTPException(status_code=404, detail=f"Raw file for '{document_id}' not found")
    p = Path(doc["local_path"]).resolve()
    ds_root = client.ds_dir.resolve()
    if ds_root not in p.parents:
        raise HTTPException(status_code=403, detail="Refused: document path escapes dataset directory")
    if not p.exists():
        raise HTTPException(status_code=404, detail="Local cached file missing on disk")
    ctype = doc.get("content_type") or mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    return FileResponse(
        p,
        media_type=ctype,
        filename=doc["filename"],
        content_disposition_type="inline",
        headers={"Content-Security-Policy": "sandbox"},
    )


# ------------------------------------------------------------------
# Interactive Entity Link Graph & Staff Directory
# ------------------------------------------------------------------
@protected.get("/api/datasets/{dataset}/graph")
def get_evidence_graph(
    dataset: str,
    tx_ids: str = Query("", description="Optional comma-separated transaction IDs to scope graph"),
    person_id: str = Query("", description="Optional person_id to filter connected component"),
) -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    client = _get_client(ds)
    analyzer = EvidenceAnalyzer(store, client)
    tx_list = [t.strip() for t in tx_ids.split(",") if t.strip()] if tx_ids else None
    graph = analyzer.build_evidence_graph(tx_filter=tx_list)

    if person_id:
        # Return 2-hop neighborhood around person:{person_id}
        seed = f"person:{person_id.strip()}"
        keep = {seed}
        for _ in range(2):
            next_keep = set(keep)
            for e in graph["edges"]:
                if e["source"] in keep:
                    next_keep.add(e["target"])
                if e["target"] in keep:
                    next_keep.add(e["source"])
            keep = next_keep
        graph["nodes"] = [n for n in graph["nodes"] if n["id"] in keep]
        graph["edges"] = [e for e in graph["edges"] if e["source"] in keep and e["target"] in keep]

    return {
        "dataset": ds,
        "node_count": len(graph["nodes"]),
        "edge_count": len(graph["edges"]),
        "nodes": graph["nodes"],
        "edges": graph["edges"],
        "shared_accounts": graph["shared_accounts"],
        "smoking_guns": graph["smoking_guns"],
    }


@protected.get("/api/datasets/{dataset}/staff")
def list_staff(dataset: str, q: str = "") -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' not downloaded yet.")
    staff = store.get_staff_directory()
    if q:
        ql = q.lower()
        staff = [
            s
            for s in staff
            if ql in s["name"].lower()
            or ql in s["person_id"].lower()
            or ql in s["employee_no"].lower()
            or ql in s["title"].lower()
            or ql in s["department"].lower()
        ]
    return {"dataset": ds, "total": len(staff), "staff": staff}


@protected.get("/api/datasets/{dataset}/staff/{person_id}")
def get_person_profile(dataset: str, person_id: str) -> dict[str, Any]:
    """Return a complete zero-unit forensic profile for a single person across ledger, records, and cached PBC docs."""
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' not downloaded yet.")

    directory = store.get_staff_directory()
    by_pid = {s["person_id"]: s for s in directory}
    person = by_pid.get(person_id)
    if not person:
        raise HTTPException(status_code=404, detail=f"Person '{person_id}' not found in staff directory.")

    manager = by_pid.get(person.get("manager_id") or "")
    direct_reports = [
        {
            "person_id": s["person_id"],
            "name": s["name"],
            "title": s["title"],
            "department": s["department"],
        }
        for s in directory
        if s.get("manager_id") == person_id
    ]

    # Delegations involving this person (either as delegator or delegatee)
    deleg_rows = store.fetchall(
        """
        SELECT from_raw, from_id, to_raw, to_id, valid_from, valid_to, scope
        FROM delegations
        WHERE from_id = ? OR to_id = ?
        ORDER BY valid_from DESC
        """,
        [person_id, person_id],
    )
    delegations = [
        {
            "direction": "received" if r[3] == person_id else "granted",
            "from": r[0],
            "from_id": r[1],
            "to": r[2],
            "to_id": r[3],
            "valid_from": r[4],
            "valid_to": r[5],
            "scope": r[6],
        }
        for r in deleg_rows
    ]

    # Ledger entries prepared, approved, or mentioning this person's employee_no / name
    client = _get_client(ds)
    cached_tx = client.get_cached_tx_ids()
    emp_no = person.get("employee_no") or ""
    emp_like = f"%{emp_no}%" if emp_no else "__NO_MATCH__"
    name_like = f"%{person['name']}%"
    entry_rows = store.fetchall(
        """
        SELECT entry_id, posting_date::VARCHAR, source, doc_num, memo,
               ROUND(total_debit, 2), preparer, preparer_id, approver, approver_id
        FROM entries
        WHERE preparer_id = ?
           OR approver_id = ?
           OR memo ILIKE ?
           OR memo ILIKE ?
        ORDER BY total_debit DESC, posting_date DESC
        LIMIT 60
        """,
        [person_id, person_id, emp_like, name_like],
    )
    entries = []
    for r in entry_rows:
        roles = []
        if r[7] == person_id:
            roles.append("Preparer")
        if r[9] == person_id:
            roles.append("Approver")
        if r[7] == person_id and r[9] == person_id:
            roles = ["Self-approved"]
        if not roles:
            roles.append("Mentioned")
        entries.append(
            {
                "entry_id": r[0],
                "posting_date": r[1],
                "source": r[2],
                "doc_num": r[3],
                "memo": r[4],
                "total_debit": r[5],
                "preparer": r[6],
                "approver": r[8],
                "roles": roles,
                "pbc_cached": r[0] in cached_tx,
            }
        )

    # All cached PBC documents referencing this person (personnel file, person_id, name, or attached to their entries)
    analyzer = EvidenceAnalyzer(store, client)
    all_cached = client.get_all_cached_documents()
    person_entry_set = {e["entry_id"] for e in entries}
    name_low = person["name"].lower()

    extracted_profile: dict[str, Any] = {
        "home_address": None,
        "payroll_accounts": [],
        "personnel_doc_id": None,
        "personnel_filename": None,
    }
    linked_docs: list[dict[str, Any]] = []
    linked_accounts: set[str] = set()

    for d in all_cached:
        fn = d.get("filename", "")
        txt = (d.get("parsed") or {}).get("text", "") or ""
        txs = d.get("transaction_ids") or []
        is_personnel = fn.startswith(f"personnel_file-{person_id}")
        mentions_person = (
            is_personnel
            or person_id in txt
            or (len(name_low) >= 5 and name_low in txt.lower())
            or any(tx in person_entry_set for tx in txs)
        )
        if not mentions_person:
            continue

        info = analyzer.analyze_document(d)
        for acct in info["accounts"]:
            linked_accounts.add(acct)

        if is_personnel:
            extracted_profile["personnel_doc_id"] = d["document_id"]
            extracted_profile["personnel_filename"] = fn
            m_addr = re.search(r"Home address\s*(?:\|\s*|\n\s*)([^\n|]+)", txt)
            if m_addr:
                extracted_profile["home_address"] = m_addr.group(1).strip()
            if info["accounts"]:
                extracted_profile["payroll_accounts"] = sorted(set(extracted_profile["payroll_accounts"] + info["accounts"]))

        linked_docs.append(
            {
                "document_id": d["document_id"],
                "filename": fn,
                "content_type": d.get("content_type", ""),
                "transaction_ids": txs,
                "red_flags": info["red_flags"],
                "accounts": info["accounts"],
                "is_personnel_file": is_personnel,
                "text_preview": info["text_preview"],
            }
        )

    linked_docs.sort(
        key=lambda x: (
            0 if x["is_personnel_file"] else 1,
            -len(x["red_flags"]),
            x["filename"],
        )
    )

    # 5-Slot Proof Engine hypotheses & KG collisions involving this person
    engine_ctx = het_engine.get_engine_for_entry(ds, "", person_ids=[person_id], memo=person["name"])

    return {
        "dataset": ds,
        "staff": {
            **person,
            "manager_name": manager["name"] if manager else None,
            "manager_title": manager["title"] if manager else None,
            "direct_reports": direct_reports,
        },
        "extracted_profile": extracted_profile,
        "delegations": delegations,
        "accounts": sorted(linked_accounts),
        "entries": entries,
        "documents": linked_docs,
        "engine_context": engine_ctx,
    }


# ------------------------------------------------------------------
# Glass-Box Live Telemetry (Visualizes HOW the 17 Detectors & Smoking Guns Work!)
# ------------------------------------------------------------------
@protected.get("/api/datasets/{dataset}/glassbox")
def get_glassbox_telemetry(dataset: str) -> dict[str, Any]:
    """Returns live DuckDB chart datasets proving visually how leads & smoking guns separate from normal noise."""
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' not downloaded yet.")
    client = _get_client(ds)
    overview = store.get_company_overview()
    leads = _get_leads(ds)
    analyzer = EvidenceAnalyzer(store, client)
    graph = analyzer.build_evidence_graph()

    # Limits come from the company's own policy files (or are inferred from the ledger), never from practice.
    cliffs = store.policy_cliffs()
    exp_lim = float(cliffs["expense_second_approval"])
    goods_lim = float(cliffs["goods_auto_match_limit"])
    band_lo, band_hi = round(exp_lim * 0.9, 2), round(exp_lim * 1.2, 2)

    # 1. Expense structuring cliff (non-round claims in [0.9L, L) vs claims in [L, 1.2L), L = parsed limit)
    expense_cliff = [
        {
            "name": r[0],
            "person_id": r[1],
            "under_500_nonround": int(r[2]),
            "over_500": int(r[3]),
            "total_claims": int(r[4]),
            "total_amount": float(r[5]),
            "sample_entry": r[6],
        }
        for r in store.fetchall(
            """
            WITH ec AS (
                SELECT entry_id, preparer, preparer_id, total_debit AS amt
                FROM entries WHERE source = 'Expense Claims'
            )
            SELECT
                preparer,
                preparer_id,
                SUM(CASE WHEN amt >= ? AND amt < ? AND (amt - FLOOR(amt)) > 0.001 THEN 1 ELSE 0 END) AS u500,
                SUM(CASE WHEN amt >= ? AND amt < ? THEN 1 ELSE 0 END) AS o500,
                COUNT(*) AS tot_cnt,
                ROUND(SUM(amt), 2) AS tot_amt,
                MIN(CASE WHEN amt >= ? AND amt < ? AND (amt - FLOOR(amt)) > 0.001 THEN entry_id END) AS sample_eid
            FROM ec
            GROUP BY preparer, preparer_id
            HAVING SUM(CASE WHEN amt >= ? AND amt < ? AND (amt - FLOOR(amt)) > 0.001 THEN 1 ELSE 0 END) >= 3
            ORDER BY u500 DESC, tot_amt DESC
            LIMIT 10
            """,
            [band_lo, exp_lim, exp_lim, band_hi, band_lo, exp_lim, band_lo, exp_lim],
        )
    ]

    # 2. Ghost payroll scatter (salary z-score vs pay variability in hourly/variable roles)
    payroll_scatter = [
        {
            "employee_no": r[0],
            "person_id": r[1],
            "name": r[2],
            "title": r[3],
            "slips": int(r[4]),
            "variability_ratio": float(r[5]),
            "med_gross": float(r[6]),
            "z_score": float(r[7] or 0.0),
            "sample_entry": r[8],
            "is_flat_outlier": bool(float(r[5]) <= 0.25 and float(r[7] or 0.0) >= 2.5),
        }
        for r in store.fetchall(
            """
            WITH slips AS (
                SELECT entry_id, posting_date, REGEXP_EXTRACT(memo, 'employee\\s+(\\d+)', 1) AS emp_no,
                       ROUND(SUM(CASE WHEN account_clean LIKE 'WAGES%' THEN debit ELSE 0 END), 2) AS gross
                FROM ledger WHERE source = 'Payroll'
                GROUP BY 1, 2, 3
            ),
            emp AS (
                SELECT s.emp_no, st.person_id, st.name, st.title,
                       COUNT(*) AS n_slips,
                       ROUND(COUNT(DISTINCT s.gross) * 1.0 / COUNT(*), 3) AS var_ratio,
                       ROUND(MEDIAN(s.gross), 2) AS med_gross,
                       MAX(s.entry_id) AS sample_eid
                FROM slips s JOIN staff st ON s.emp_no = st.employee_no
                GROUP BY 1, 2, 3, 4
                HAVING COUNT(*) >= 3
            ),
            t_stats AS (
                SELECT title, AVG(med_gross) AS avg_g, STDDEV_POP(med_gross) AS sd_g,
                       AVG(CASE WHEN var_ratio >= 0.9 THEN 1.0 ELSE 0.0 END) AS pct_var, COUNT(*) AS n_t
                FROM emp GROUP BY title
            )
            SELECT e.emp_no, e.person_id, e.name, e.title, e.n_slips, e.var_ratio, e.med_gross,
                   ROUND((e.med_gross - t.avg_g) / NULLIF(t.sd_g, 0), 2) AS z_score,
                   e.sample_eid
            FROM emp e JOIN t_stats t ON e.title = t.title
            WHERE t.n_t >= 5 AND t.pct_var >= 0.7
            ORDER BY z_score DESC
            LIMIT 90
            """
        )
    ]

    # 3. Goods 3-way match failures (below the auto-match limit, manually approved) payment lag vs count
    three_way_match = [
        {
            "supplier": r[0],
            "manual_count": int(r[1]),
            "avg_days_to_pay": float(r[2]) if r[2] is not None else 30.0,
            "total_amount": float(r[3]),
            "sample_entry": r[4],
        }
        for r in store.fetchall(
            """
            WITH ap AS (
                SELECT entry_id, posting_date, doc_num,
                       TRIM(REGEXP_EXTRACT(memo, '^(.*?)\\s+inv\\s+', 1)) AS supp, total_debit AS amt
                FROM entries
                WHERE source = 'Accounts Payable' AND memo LIKE '% inv %'
                  AND total_debit < ? AND approver != ''
                  AND doc_num NOT LIKE '%R' AND doc_num NOT LIKE '%-1' AND doc_num NOT LIKE '%-A' AND doc_num NOT LIKE '%/2'
                  AND memo NOT LIKE 'Void duplicate%'
            ),
            pay AS (
                SELECT TRIM(REGEXP_EXTRACT(memo, '^AP pymt -\\s*(.*?)\\s+inv\\s+', 1)) AS supp,
                       TRIM(REGEXP_EXTRACT(memo, '\\sinv\\s+(\\S+)', 1)) AS inv_num,
                       MIN(posting_date) AS pay_dt
                FROM entries WHERE source = 'Cash Disbursements' AND memo LIKE 'AP pymt - % inv %'
                GROUP BY 1, 2
            )
            SELECT a.supp, COUNT(*) AS cnt,
                   ROUND(AVG(DATEDIFF('day', a.posting_date, p.pay_dt)), 1) AS avg_lag,
                   ROUND(SUM(a.amt), 2) AS tot,
                   MIN(a.entry_id) AS sample_eid
            FROM ap a
            JOIN suppliers s ON LOWER(a.supp) = LOWER(s.name)
            LEFT JOIN pay p ON a.supp = p.supp AND a.doc_num = p.inv_num
            WHERE LOWER(COALESCE(s.category, '')) = 'goods'
            GROUP BY a.supp
            ORDER BY avg_lag ASC NULLS LAST, cnt DESC
            LIMIT 16
            """,
            [goods_lim],
        )
    ]

    # 4. Self-approval split: Inside active delegation vs Outside active delegation
    self_approvals = [
        {
            "name": r[0],
            "person_id": r[1],
            "delegated_count": int(r[2]),
            "unauthorized_count": int(r[3]),
            "unauthorized_wires": int(r[4]),
            "unauthorized_amount": float(r[5]),
            "sample_unauthorized": r[6],
        }
        for r in store.fetchall(
            """
            WITH sa AS (
                SELECT e.entry_id, e.preparer, e.preparer_id, e.total_debit, e.memo,
                       EXISTS (
                           SELECT 1 FROM delegations d
                           WHERE d.to_id = e.approver_id
                             AND e.posting_date BETWEEN TRY_CAST(d.valid_from AS DATE) AND TRY_CAST(d.valid_to AS DATE)
                       ) AS in_deleg
                FROM entries e
                WHERE e.preparer_id != '' AND e.preparer_id = e.approver_id
            )
            SELECT
                preparer, preparer_id,
                SUM(CASE WHEN in_deleg THEN 1 ELSE 0 END) AS del_cnt,
                SUM(CASE WHEN NOT in_deleg THEN 1 ELSE 0 END) AS unauth_cnt,
                SUM(CASE WHEN NOT in_deleg AND memo LIKE 'Wire payment - %' THEN 1 ELSE 0 END) AS unauth_wires,
                ROUND(SUM(CASE WHEN NOT in_deleg THEN total_debit ELSE 0 END), 2) AS unauth_amt,
                MIN(CASE WHEN NOT in_deleg THEN entry_id END) AS sample_unauth
            FROM sa
            GROUP BY preparer, preparer_id
            ORDER BY unauth_cnt DESC, del_cnt DESC
            """
        )
    ]

    # 5. Tweaked-suffix duplicate AP invoices (unvoided)
    tweaked_duplicates = [
        {
            "supplier": l["involved_entities"].get("supplier", l["title"]),
            "score": l["score"],
            "materiality": l["materiality"],
            "title": l["title"],
            "sample_entry": (l["recommended_pbc_ids"] or l["all_transaction_ids"] or [""])[0],
            "has_smoking_gun": any(
                tx in {t for sg in graph["smoking_guns"] for t in sg.get("transaction_ids", [])}
                for tx in l.get("all_transaction_ids", [])
            ),
        }
        for l in leads
        if l["category"] == "duplicate_payment"
    ][:10]

    # Detector category breakdown
    cat_counts: dict[str, int] = {}
    for l in leads:
        cat_counts[l["category"]] = cat_counts.get(l["category"], 0) + 1

    cached_tx_cnt = len(client.get_cached_tx_ids())
    confirmed_cnt = 0
    try:
        accs = client.list_accusations().get("accusations", [])
        confirmed_cnt = sum(1 for a in accs if a.get("correct") is True)
    except Exception:
        pass

    return {
        "dataset": ds,
        "funnel": {
            "ledger_lines": overview["total_lines"],
            "ledger_entries": overview["total_entries"],
            "detectors_run": 17,
            "leads_flagged": len(leads),
            "critical_leads": sum(1 for l in leads if l["severity"] == "critical"),
            "pbc_tx_fetched": cached_tx_cnt,
            "pbc_pct_of_entries": round((cached_tx_cnt / max(overview["total_entries"], 1)) * 100, 3),
            "smoking_guns": len(graph["smoking_guns"]),
            "confirmed_cases": confirmed_cnt,
        },
        "detector_breakdown": [
            {"category": k, "count": v}
            for k, v in sorted(cat_counts.items(), key=lambda kv: -kv[1])
        ],
        "charts": {
            "expense_cliff": expense_cliff,
            "payroll_scatter": payroll_scatter,
            "three_way_match": three_way_match,
            "self_approvals": self_approvals,
            "tweaked_duplicates": tweaked_duplicates,
        },
        "smoking_guns": graph["smoking_guns"],
    }


# ------------------------------------------------------------------
# Accusations Lifecycle & Presentation Mode (Conclusion -> Source)
# ------------------------------------------------------------------
@protected.get("/api/datasets/{dataset}/accusations")
def list_accusations(dataset: str) -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    client = _get_client(ds)
    try:
        data = client.list_accusations()
    except PBCClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.payload) from exc

    # Enrich each accusation with ledger entry summaries & document previews for Presentation Mode (Conclusion -> Source!)
    analyzer = EvidenceAnalyzer(store, client) if store.is_ready() else None
    all_docs_map = {d["document_id"]: d for d in client.get_all_cached_documents()}

    for acc in data.get("accusations", []):
        tx_ids = acc.get("transaction_ids") or []
        doc_ids = acc.get("document_ids") or []
        entry_summaries = []
        total_amt = 0.0
        if store.is_ready() and tx_ids:
            placeholders = ",".join("?" for _ in tx_ids)
            rows = store.fetchall(
                f"SELECT entry_id, posting_date::VARCHAR, source, doc_num, memo, ROUND(total_debit, 2), preparer, approver FROM entries WHERE entry_id IN ({placeholders}) ORDER BY posting_date",
                tx_ids,
            )
            for r in rows:
                total_amt += r[5]
                entry_summaries.append(
                    {
                        "entry_id": r[0],
                        "posting_date": r[1],
                        "source": r[2],
                        "doc_num": r[3],
                        "memo": r[4],
                        "total_debit": r[5],
                        "preparer": r[6],
                        "approver": r[7],
                    }
                )
        acc["total_amount"] = round(total_amt, 2)
        acc["entry_summaries"] = entry_summaries
        acc["cited_documents"] = [
            {
                "document_id": did,
                "filename": all_docs_map[did]["filename"],
                "content_type": all_docs_map[did]["content_type"],
            }
            for did in doc_ids
            if did in all_docs_map
        ]
        if analyzer and tx_ids:
            g = analyzer.build_evidence_graph(tx_filter=tx_ids)
            acc["smoking_guns"] = g["smoking_guns"]
        else:
            acc["smoking_guns"] = []

    return data


@protected.post("/api/datasets/{dataset}/accusations/draft")
def draft_accusation(dataset: str, body: DraftReasoningBody) -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    client = _get_client(ds)
    analyzer = EvidenceAnalyzer(store, client)
    return analyzer.draft_accusation_reasoning(
        person_id=body.person_id,
        transaction_ids=body.transaction_ids,
        document_ids=body.document_ids,
    )


@protected.post("/api/datasets/{dataset}/accusations/preflight")
def preflight_accusation(dataset: str, body: DraftReasoningBody) -> dict[str, Any]:
    """Run the hard Factual-Contradiction + Keyer-Only + Collusion-Safe + 5-Slot Proof Engine safety check."""
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' not downloaded yet.")
    client = _get_client(ds)
    analyzer = EvidenceAnalyzer(store, client)
    res = analyzer.evaluate_accusation_safety(
        person_id=body.person_id,
        transaction_ids=body.transaction_ids,
        document_ids=body.document_ids,
    )
    engine_ver = het_engine.verify_accusation_with_engine(ds, body.person_id, body.transaction_ids)
    res["engine_verification"] = engine_ver
    if engine_ver.get("status") == "vetoed":
        veto_reasons = ", ".join(v.get("kind", "veto") for v in (engine_ver.get("vetoes") or [])) or "exculpatory veto"
        res.setdefault("blockers", []).append(
            f"5-Slot Proof Engine vetoed this case ({veto_reasons}): an exculpatory explanation blocks accusing."
        )
        res["can_auto_accuse"] = False
        res["verdict"] = "high_false_accusation_risk"
    return res


@protected.post("/api/datasets/{dataset}/accusations")
def submit_accusation(dataset: str, body: AccuseRequestBody) -> dict[str, Any]:
    """File an accusation, but only past the server-side gate (the UI's preflight is advice, this is the rule).

    The gate: the accused matches a staff record, the 5-slot proof engine has an `accusable` case on the cited
    entries, the evidence analyzer reports no blocker, and nobody with that id or name was already accused from
    this app. Failing any of these answers 409 with the reasons, unless `override_reason` (20+ characters) is given;
    an override is logged and recorded in ClickHouse telemetry.
    """
    ds = _validate_dataset(dataset)
    client = _get_client(ds)
    gate = _accusation_gate(ds, body.name, body.employee_id, body.transaction_ids, body.document_ids)
    override = (body.override_reason or "").strip()
    if not gate["allowed"]:
        if len(override) < 20:
            raise HTTPException(status_code=409, detail={
                "code": gate["code"],
                "message": gate["message"],
                "blockers": gate["blockers"],
                "engine_status": gate["engine_status"],
            })
        log.warning("accusation override on %s for %r: %s | blockers: %s", ds, body.name, override, gate["blockers"])
        try:
            clickhouse_analytics.log_telemetry_event(
                dataset=ds, event_type="accusation_override", actor="auditor", elapsed_ms=0.0,
                detail=f"{body.name}: {override}"[:160])
        except Exception:  # noqa: BLE001 - telemetry must never block a filing decision
            pass
    try:
        return client.accuse(
            name=body.name,
            employee_id=body.employee_id,
            transaction_ids=body.transaction_ids,
            document_ids=body.document_ids,
            reasoning=body.reasoning,
        )
    except PBCClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.payload) from exc


def _resolve_person_id(store: DatasetStore, employee_id: str | None, name: str) -> str | None:
    """Map what the UI sends (person id, employee number or name) to the staff person id."""
    eid = (employee_id or "").strip()
    if eid.startswith("p-"):
        return eid
    wanted = " ".join((name or "").split()).casefold()
    by_name = None
    for s in store.get_staff_directory():
        if eid and str(s.get("employee_no") or "") == eid:
            return s.get("person_id")
        if wanted and " ".join(str(s.get("name") or "").split()).casefold() == wanted:
            by_name = by_name or s.get("person_id")
    return by_name


def _accusation_gate(
    ds: str, name: str, employee_id: str | None, transaction_ids: list[str], document_ids: list[str]
) -> dict[str, Any]:
    store = _get_store(ds)
    client = _get_client(ds)
    blockers: list[str] = []
    engine_status: str | None = None
    prior = client.prior_accusations(employee_id=employee_id, name=name)
    if not prior:
        # accusations filed from a teammate's machine are only in the team-wide list (the cache when the kill switch is on)
        wanted = " ".join((name or "").split()).casefold()
        try:
            for a in (client.list_accusations() or {}).get("accusations", []):
                if a.get("withdrawn"):
                    continue
                same_id = bool(employee_id) and str(a.get("employee_id") or "") == str(employee_id)
                same_name = bool(wanted) and " ".join(str(a.get("name") or "").split()).casefold() == wanted
                if same_id or same_name:
                    prior.append({"accusation_id": a.get("accusation_id"),
                                  "created_at": a.get("submitted_at") or a.get("created_at")})
        except Exception as exc:  # noqa: BLE001
            log.warning("accusation gate: team accusation list unavailable (%s); checked this machine only", exc)
    if prior:
        when = ", ".join(str(p.get("created_at") or "")[:16] for p in prior[:3])
        return {"allowed": False, "code": "already_accused", "engine_status": None,
                "message": f"{name} was already accused from this app ({when}). Withdraw that one first or override.",
                "blockers": [f"Earlier accusation {p.get('accusation_id')} is still standing." for p in prior[:3]]}
    person_id = _resolve_person_id(store, employee_id, name) if store.is_ready() else None
    if not person_id:
        blockers.append(f"No staff record matches {name!r} / {employee_id!r}, so nothing can verify this person.")
    else:
        analyzer = EvidenceAnalyzer(store, client)
        safety = analyzer.evaluate_accusation_safety(
            person_id=person_id, transaction_ids=transaction_ids, document_ids=document_ids, require_multi_doc=False)
        if safety.get("verdict") == "high_false_accusation_risk" or safety.get("blockers"):
            blockers.extend(safety.get("blockers") or [f"Safety check verdict: {safety.get('verdict')}"])
        engine_ver = het_engine.verify_accusation_with_engine(ds, person_id, transaction_ids)
        engine_status = engine_ver.get("status")
        if engine_status != "accusable":
            blockers.append(f"5-slot proof engine: {engine_ver.get('summary') or engine_status}")
    if not blockers:
        return {"allowed": True, "code": None, "message": "", "blockers": [], "engine_status": engine_status}
    return {"allowed": False, "code": "accusation_gate_blocked", "engine_status": engine_status,
            "message": "The server gate did not pass; the reasons are listed. File anyway only with a written reason.",
            "blockers": blockers}


@protected.delete("/api/datasets/{dataset}/accusations/{accusation_id}")
def withdraw_accusation(dataset: str, accusation_id: str) -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    client = _get_client(ds)
    try:
        return client.withdraw_accusation(accusation_id)
    except PBCClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.payload) from exc


# ------------------------------------------------------------------
# Autonomy / Human-in-the-Loop Autopilot Endpoints
# ------------------------------------------------------------------
def _extract_entity_label(lead: dict[str, Any]) -> str:
    ent = lead.get("involved_entities") or {}
    for key in ("name", "supplier", "payee", "doc_num", "preparer"):
        val = ent.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    if ent.get("employee_no"):
        return f"Employee #{ent['employee_no']}"
    title = str(lead.get("title") or "")
    return title.split(":", 1)[-1].split("(", 1)[0].strip() or "Unnamed Lead"


def _build_document_evidence_chain(
    store: DatasetStore,
    lead: dict[str, Any],
    entry_id: str,
    already_retrieved: bool,
) -> list[dict[str, str]]:
    ent_name = _extract_entity_label(lead)
    disc = lead.get("declared_disclosure") or []
    det_detail = store.get_entry_detail(entry_id) if entry_id else None
    doa = (det_detail or {}).get("doa_check") or {}

    policy_note = (
        f"Disclosure caution: {disc[0]['employee_raw']} declared {disc[0]['supplier_name']} ({disc[0]['nature']})."
        if disc
        else "No related-party disclosure on file in disclosures/all.csv."
    )
    if doa.get("self_approved"):
        if doa.get("active_delegations"):
            policy_note += " Self-approved during an active delegation window."
        else:
            policy_note += " Self-approved outside any active delegation window."

    return [
        {
            "step": "1. Ledger Signal",
            "detail": str(lead.get("description") or lead.get("title") or ""),
        },
        {
            "step": "2. Free Policy & Control Check (0 units)",
            "detail": policy_note,
        },
        {
            "step": "3. 1-Unit VoI Selection",
            "detail": (
                f"Selected {entry_id} for {ent_name} ({lead.get('voi_reason') or 'highest expected information gain'}). "
                + ("Documents are already retrieved (0 new units)." if already_retrieved else "Requesting 1 metered unit returns all linked entity/approval records.")
            ),
        },
    ]


def _build_accusation_proposal(
    store: DatasetStore,
    client: AuditClueClient,
    analyzer: EvidenceAnalyzer,
    lead: dict[str, Any] | None,
    entry_id: str,
    detail: dict[str, Any],
    tx_docs: list[dict[str, Any]],
    tx_sgs: list[dict[str, Any]],
    tx_attrs: list[dict[str, Any]],
    verdict: dict[str, Any],
    *,
    require_multi_doc: bool = True,
) -> dict[str, Any] | None:
    suspects = [a for a in tx_attrs if a.get("classification") in ("strong_suspect", "suspect")]
    if not suspects:
        return None
    suspect = suspects[0]
    innocent_staff = [a for a in tx_attrs if a.get("classification") == "keyer_only"]

    # Gather proving documents (smoking-gun docs + flagged docs + core entity docs, max 15)
    proving_doc_ids: list[str] = []
    seen_d: set[str] = set()
    for sg in tx_sgs:
        did = sg.get("document_id")
        if did and did not in seen_d:
            seen_d.add(did)
            proving_doc_ids.append(did)
    for d in tx_docs:
        if d.get("red_flags") and d["document_id"] not in seen_d:
            seen_d.add(d["document_id"])
            proving_doc_ids.append(d["document_id"])
    for d in tx_docs:
        if len(proving_doc_ids) >= 8:
            break
        if d["document_id"] not in seen_d:
            seen_d.add(d["document_id"])
            proving_doc_ids.append(d["document_id"])
    proving_doc_ids = proving_doc_ids[:15]

    doc_map = {d["document_id"]: d for d in tx_docs}
    cited_documents = [
        {
            "document_id": did,
            "filename": doc_map[did]["filename"],
            "content_type": doc_map[did].get("content_type", ""),
        }
        for did in proving_doc_ids
        if did in doc_map
    ]

    # Collect cluster transaction IDs (prioritizing the inspected entry + lead cluster)
    tx_ids = list(dict.fromkeys([entry_id] + ((lead or {}).get("all_transaction_ids") or [])))[:50]
    draft = analyzer.draft_accusation_reasoning(
        person_id=suspect["person_id"],
        transaction_ids=tx_ids,
        document_ids=proving_doc_ids,
    )
    reasoning = draft.get("reasoning", "")
    if innocent_staff:
        reasoning += (
            "\n\nOthers reviewed and ruled out as innocent:\n"
            + "\n".join(
                f"- {p['name']} ({p['person_id']}): Routine execution role with no personal financial benefit."
                for p in innocent_staff[:4]
            )
        )

    has_disclosure = bool((lead or {}).get("declared_disclosure"))
    safety = analyzer.evaluate_accusation_safety(
        person_id=suspect["person_id"],
        transaction_ids=tx_ids,
        document_ids=proving_doc_ids,
        require_multi_doc=require_multi_doc,
    )
    engine_ver = het_engine.verify_accusation_with_engine(store.dataset, suspect["person_id"], tx_ids)
    # Fail closed: an engine that is missing, has no case on these entries, or has not proven all five slots never
    # allows an automatic filing (before, "unavailable" counted as allowed, so a cold Final could auto-file blind).
    engine_allows_auto = engine_ver.get("status") == "accusable"
    if not engine_allows_auto:
        safety.setdefault("blockers", []).append(
            f"5-slot proof engine: {engine_ver.get('summary') or engine_ver.get('status') or 'not verified'}"
        )
    auto_ok = (
        safety["can_auto_accuse"]
        and engine_allows_auto
        and engine_ver.get("status") != "vetoed"
        and not has_disclosure
        and len(tx_ids) >= 1
        and len(proving_doc_ids) >= 1
        and len(reasoning.strip()) >= 50
    )

    fail_checks = [c for c in (verdict.get("checks") or []) if c.get("status") == "fail"]
    evidence_chain = [
        {
            "step": "1. Ledger Anomaly",
            "detail": (lead or {}).get("description") or f"Flagged entry {entry_id} ({detail['entry']['memo']}).",
        },
        {
            "step": "2. Cross-Document Proof",
            "detail": "; ".join(f"{c['label']}: {c['detail']}" for c in fail_checks[:3]) or verdict.get("summary", ""),
        },
        {
            "step": "3. Person Attribution (Benefit + Knowledge)",
            "detail": (
                f"{suspect['name']} ({suspect['person_id']}, {suspect['title']}) classified as {suspect['classification_label']} "
                f"across {suspect.get('independent_doc_types', 0)} independent document type(s)."
                + (
                    f" Ruled out as innocent keyer(s): {', '.join(p['name'] for p in innocent_staff[:3])}."
                    if innocent_staff
                    else ""
                )
            ),
        },
    ]

    return {
        "lead_id": (lead or {}).get("lead_id"),
        "entity_name": _extract_entity_label(lead) if lead else detail["entry"]["memo"],
        "category": (lead or {}).get("category", "manual"),
        "entry_id": entry_id,
        "suspect": {
            "person_id": suspect["person_id"],
            "employee_no": suspect.get("employee_no") or draft.get("employee_id") or "",
            "name": suspect["name"],
            "title": suspect.get("title", ""),
            "department": suspect.get("department", ""),
            "classification": suspect.get("classification"),
            "classification_label": suspect.get("classification_label"),
            "independent_doc_types": suspect.get("independent_doc_types", 0),
            "benefit": suspect.get("benefit", []),
            "knowledge": suspect.get("knowledge", []),
        },
        "innocent_staff": [
            {
                "person_id": p["person_id"],
                "name": p["name"],
                "title": p.get("title", ""),
                "classification_label": p.get("classification_label", "Keyer Only"),
            }
            for p in innocent_staff
        ],
        "transaction_ids": tx_ids,
        "document_ids": proving_doc_ids,
        "cited_documents": cited_documents,
        "total_amount": draft.get("total_amount", detail["entry"]["total_debit"]),
        "draft_reasoning": reasoning.strip(),
        "evidence_chain": evidence_chain,
        "checks": verdict.get("checks", []),
        "auto_accuse_eligible": auto_ok,
        "auto_accuse_reason": (
            "Passed Factual-Contradiction + Strong Suspect + multi-document safety gate."
            if auto_ok
            else "; ".join(safety["blockers"] or safety["warnings"])
            or "Requires human review before filing."
        ),
        "safety_check": safety,
    }


def _accused_index(client: Any) -> tuple[set[str], set[str], set[str]]:
    """Who is already accused, for the assisted/autopilot pickers (prior API runs and local cache alike).

    Returns (every accused person, people whose accusation still stands, entries those standing accusations cite).
    Keys are lower-cased person ids, employee numbers and names. Withdrawn accusations are ignored. An accusation
    graded wrong (correct: false) blocks re-accusing that person, but its people and entries stay open for
    investigation: the real culprit is often on the same entries as the innocent who was named.
    """
    every: set[str] = set()
    standing: set[str] = set()
    standing_txs: set[str] = set()
    try:
        accs = (client.list_accusations() or {}).get("accusations", [])
    except Exception:
        accs = []
    for a in accs:
        if a.get("withdrawn"):
            continue
        keys = {str(a.get(k) or "").strip().lower() for k in ("person_id", "employee_id", "name")} - {""}
        every |= keys
        if a.get("correct") is False:
            continue
        standing |= keys
        standing_txs |= {str(tx).strip() for tx in a.get("transaction_ids") or []}
    return every, standing, standing_txs


def _lead_targets_accused(lead: dict[str, Any], people: set[str], txs: set[str]) -> bool:
    """True when the lead is about someone whose accusation stands, so spending another unit on it is wasted."""
    if lead.get("resolution_status") in ("confirmed_culprit", "filed_standing") or lead.get("matched_accusation"):
        return True
    ent = lead.get("involved_entities") or {}
    if any(str(ent.get(k) or "").strip().lower() in people for k in ("person_id", "employee_no", "name", "preparer") if ent.get(k)):
        return True
    pool_tx = (lead.get("recommended_pbc_ids") or []) + (lead.get("all_transaction_ids") or [])
    return any(str(tx).strip() in txs for tx in pool_tx)


def _probe_document(store: Any, probe: dict[str, Any]) -> dict[str, Any]:
    """A benefit probe in the shape of the next-document proposal (lead_id names the engine case, not a lead)."""
    eid = probe["entry_id"]
    det = store.get_entry_detail(eid) or {}
    entry = det.get("entry") or {}
    party = probe.get("party") or ""
    return {
        "lead_id": f"engine-case-{probe['hypothesis_id']}",
        "entity_name": f"Benefit check: {probe['person_name']}" + (f" x {party}" if party else ""),
        "category": "benefit_check",
        "score": round(100 * float(probe.get("probability") or 0), 1),
        "voi_score": 100.0,
        "voi_reason": "Closes an open case: only the proof that the money reached this person is missing.",
        "materiality": float(entry.get("total_debit") or 0),
        "entry_id": eid,
        "posting_date": entry.get("posting_date", ""),
        "source": entry.get("source", ""),
        "doc_num": entry.get("doc_num", ""),
        "memo": entry.get("memo", ""),
        "preparer": entry.get("preparer", ""),
        "approver": entry.get("approver", ""),
        "total_debit": float(entry.get("total_debit") or 0),
        "lines": [
            {
                "account": l.get("account_clean") or l.get("account") or "",
                "debit": round(float(l.get("debit") or 0), 2),
                "credit": round(float(l.get("credit") or 0), 2),
            }
            for l in (det.get("lines") or [])[:8]
        ],
        "already_retrieved": False,
        "cost_units": 1,
        "has_disclosure": False,
        "evidence_chain": [
            {"step": "1. Open case", "detail": f"{probe['person_name']} ({probe['person_id']}), "
                                               f"{probe.get('act')}{(' / ' + party) if party else ''}: act and "
                                               f"contradiction on file (engine case #{probe['hypothesis_id']})."},
            {"step": "2. Missing proof", "detail": "Nothing on file shows the money reached this person."},
            {"step": "3. This request (1 unit)", "detail": probe["reason"]},
        ],
    }


@protected.get("/api/datasets/{dataset}/autopilot/proposal")
def get_autopilot_proposal(
    dataset: str,
    exclude: str = Query("", description="Comma-separated lead_ids to skip (user-cleared)"),
) -> dict[str, Any]:
    """Return the next proposed 1-unit document request with its evidence chain + any ready accusation proposals (0 units)."""
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' not downloaded yet.")

    excluded = {x.strip() for x in exclude.split(",") if x.strip()}
    leads_resp = list_leads(ds, category="", severity="", q="", refresh=False)
    leads = leads_resp["leads"]
    client = _get_client(ds)
    analyzer = EvidenceAnalyzer(store, client)
    cached_tx = client.get_cached_tx_ids()
    graph = analyzer.build_evidence_graph()
    sg_by_tx: dict[str, list[dict[str, Any]]] = {}
    for sg in graph["smoking_guns"]:
        for tx in sg.get("transaction_ids", []):
            sg_by_tx.setdefault(tx, []).append(sg)
    home_idx = analyzer._extract_personnel_home_addresses(client.get_all_cached_documents())

    # Never propose another document or a duplicate accusation for someone whose accusation already stands.
    accused_keys, standing_keys, standing_txs = _accused_index(client)

    # 1. Build pending accusation proposals from smoking_gun_ready leads (0 extra units!)
    pending_accusations: list[dict[str, Any]] = []
    seen_suspects: set[str] = set()
    for lead in leads:
        if lead["lead_id"] in excluded or _lead_targets_accused(lead, standing_keys, standing_txs):
            continue
        if lead.get("declared_disclosure"):
            continue
        if lead.get("resolution_status") != "smoking_gun_ready":
            continue
        pool = list(dict.fromkeys((lead.get("recommended_pbc_ids") or []) + (lead.get("all_transaction_ids") or [])))
        pulled_tx = next((tx for tx in pool if tx in cached_tx), None)
        if not pulled_tx:
            continue
        det = store.get_entry_detail(pulled_tx)
        if not det:
            continue
        tx_docs = client.get_documents_for_transactions([pulled_tx])
        tx_sgs = list(sg_by_tx.get(pulled_tx, []))
        tx_sgs.extend(analyzer._check_expense_receipt_delta(pulled_tx, tx_docs))
        tx_sgs.extend(analyzer._check_payee_address_mismatch(pulled_tx, tx_docs, home_idx))
        tx_traps = analyzer.evaluate_transaction_traps(pulled_tx, tx_docs)
        tx_attrs = analyzer.compute_person_attribution(det, tx_docs, tx_sgs)
        verdict = analyzer.evaluate_evidence_verdict(det, tx_docs, tx_sgs, tx_traps, tx_attrs)
        prop = _build_accusation_proposal(
            store, client, analyzer, lead, pulled_tx, det, tx_docs, tx_sgs, tx_attrs, verdict
        )
        if prop:
            s_pid = str(prop["suspect"].get("person_id") or "").strip().lower()
            s_emp = str(prop["suspect"].get("employee_no") or "").strip().lower()
            s_name = str(prop["suspect"].get("name") or "").strip().lower()
            if (s_pid in accused_keys) or (s_emp in accused_keys) or (s_name in accused_keys):
                continue
            if prop["suspect"]["person_id"] not in seen_suspects:
                seen_suspects.add(prop["suspect"]["person_id"])
                pending_accusations.append(prop)
        if len(pending_accusations) >= 5:
            break

    # 2. Next recommended 1-unit document pull (excluding cleared AND already-accused people)
    pending_leads = [
        l
        for l in leads
        if l.get("resolution_status") == "pending"
        and l["lead_id"] not in excluded
        and not _lead_targets_accused(l, standing_keys, standing_txs)
        and not l.get("proof_complete")
        and (l.get("recommended_pbc_ids") or l.get("all_transaction_ids"))
    ]
    pending_leads.sort(
        key=lambda l: (-float(l.get("voi_score") or 0), -float(l.get("score") or 0), -float(l.get("materiality") or 0))
    )

    next_doc = None
    # A case one benefit proof short of accusable comes before any new lead (0 API calls to find it).
    try:
        probes = het_engine.benefit_probe_candidates(ds, skip_people=accused_keys, cached_tx=cached_tx, limit=1)
    except Exception:  # noqa: BLE001 - the engine is optional; the lead queue still works without it
        probes = []
    if probes:
        next_doc = _probe_document(store, probes[0])
    elif pending_leads:
        top = pending_leads[0]
        eid = (top.get("recommended_pbc_ids") or top.get("all_transaction_ids"))[0]
        already_retrieved = eid in cached_tx
        det = store.get_entry_detail(eid)
        entry = (det or {}).get("entry") or {}
        doa = (det or {}).get("doa_check") or {}
        raw_lines = (det or {}).get("lines") or []
        next_doc = {
            "lead_id": top["lead_id"],
            "entity_name": _extract_entity_label(top),
            "category": top["category"],
            "score": top["score"],
            "voi_score": top.get("voi_score", top["score"]),
            "voi_reason": top.get("voi_reason", ""),
            "materiality": top.get("materiality", 0),
            "entry_id": eid,
            "posting_date": entry.get("posting_date", ""),
            "source": entry.get("source", ""),
            "doc_num": entry.get("doc_num", ""),
            "memo": entry.get("memo", ""),
            "preparer": entry.get("preparer", ""),
            "approver": entry.get("approver", ""),
            "total_debit": entry.get("total_debit", top.get("materiality", 0)),
            "lines": [
                {
                    "account": l.get("account_clean") or l.get("account") or "",
                    "debit": round(float(l.get("debit") or 0), 2),
                    "credit": round(float(l.get("credit") or 0), 2),
                }
                for l in raw_lines[:8]
            ],
            "doa_check": {
                "self_approved": bool(doa.get("self_approved")),
                "over_limit": bool(doa.get("over_limit")),
                "approver_limit": doa.get("approver_limit"),
            },
            "already_retrieved": already_retrieved,
            "cost_units": 0 if already_retrieved else 1,
            "has_disclosure": bool(top.get("declared_disclosure")),
            "evidence_chain": _build_document_evidence_chain(store, top, eid, already_retrieved),
        }

    return {
        "dataset": ds,
        "pending_leads_count": len(pending_leads),
        "pending_accusations": pending_accusations,
        "next_document": next_doc,
    }


@protected.post("/api/datasets/{dataset}/autopilot/step")
def run_autopilot_step(dataset: str, body: AutopilotStepBody) -> dict[str, Any]:
    """Execute one surgical 1-unit PBC step: load documents, evaluate verdict, and optionally auto-file accusation."""
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' not downloaded yet.")

    client = _get_client(ds)
    leads_resp = list_leads(ds, category="", severity="", q="", refresh=False)
    leads = leads_resp["leads"]
    excluded = set(body.exclude_lead_ids or [])

    target_lead: dict[str, Any] | None = None
    target_entry_id = body.entry_id

    # Never pick a lead about someone whose accusation already stands.
    every_keys_step, standing_keys_step, standing_txs_step = _accused_index(client)

    if body.lead_id:
        target_lead = next((l for l in leads if l["lead_id"] == body.lead_id), None)

    # Benefit probe first: a case missing only "the money reached them" is closed by the person's own record.
    probe: dict[str, Any] | None = None
    if not target_lead:
        try:
            probes = het_engine.benefit_probe_candidates(
                ds, skip_people=every_keys_step, cached_tx=client.get_cached_tx_ids(), limit=10
            )
        except Exception:  # noqa: BLE001
            probes = []
        if target_entry_id:
            probe = next((p for p in probes if p["entry_id"] == target_entry_id), None)
        elif probes:
            probe = probes[0]
            target_entry_id = probe["entry_id"]

    if not target_lead and not target_entry_id:
        pending = [
            l
            for l in leads
            if l.get("resolution_status") == "pending"
            and l["lead_id"] not in excluded
            and not _lead_targets_accused(l, standing_keys_step, standing_txs_step)
            and not l.get("proof_complete")
            and (l.get("recommended_pbc_ids") or l.get("all_transaction_ids"))
        ]
        pending.sort(
            key=lambda l: (
                -float(l.get("voi_score") or 0),
                -float(l.get("score") or 0),
                -float(l.get("materiality") or 0),
            )
        )
        if not pending:
            return {
                "done": True,
                "outcome": "no_more_leads",
                "metered_units_spent": 0,
                "message": "No pending leads remain to request.",
            }
        target_lead = pending[0]

    if not target_entry_id and target_lead:
        pool = (target_lead.get("recommended_pbc_ids") or []) + (target_lead.get("all_transaction_ids") or [])
        if not pool:
            raise HTTPException(status_code=400, detail="Selected lead has no ledger entries to request.")
        target_entry_id = pool[0]

    if target_entry_id is None:
        raise AssertionError

    # 1. Fetch 1-unit PBC bundle (cache-first)
    try:
        pbc_res = client.request_pbc([target_entry_id], download_docs=True)
    except PBCClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.payload) from exc

    if pbc_res.get("fetched_from_api"):
        try:
            het_engine.refresh_after_pbc(ds)
        except Exception:
            pass

    # 2. Analyze the newly retrieved documents
    analyzer = EvidenceAnalyzer(store, client)
    det = store.get_entry_detail(target_entry_id)
    if not det:
        raise HTTPException(status_code=404, detail=f"Entry '{target_entry_id}' not found in ledger.")

    graph = analyzer.build_evidence_graph()
    tx_docs = client.get_documents_for_transactions([target_entry_id])
    tx_sgs = [sg for sg in graph["smoking_guns"] if target_entry_id in sg.get("transaction_ids", [])]
    home_idx = analyzer._extract_personnel_home_addresses(client.get_all_cached_documents())
    tx_sgs.extend(analyzer._check_expense_receipt_delta(target_entry_id, tx_docs))
    tx_sgs.extend(analyzer._check_payee_address_mismatch(target_entry_id, tx_docs, home_idx))
    tx_traps = analyzer.evaluate_transaction_traps(target_entry_id, tx_docs)
    tx_attrs = analyzer.compute_person_attribution(det, tx_docs, tx_sgs)
    verdict = analyzer.evaluate_evidence_verdict(det, tx_docs, tx_sgs, tx_traps, tx_attrs)

    entity_name = _extract_entity_label(target_lead) if target_lead else det["entry"]["memo"]
    units_spent = int(pbc_res.get("metered_units_spent_now") or 0)

    # 3. Determine outcome based on evidence verdict + autonomy mode
    proposal = None
    accusation_result = None
    outcome = "needs_review"

    if probe:
        # The person's own payroll or claim is not the suspicious entry: its verdict says nothing about the case.
        ready = None
        try:
            ready = het_engine.person_case_ready(ds, probe["person_id"])
        except Exception:  # noqa: BLE001
            ready = None
        party = probe.get("party") or ""
        msg = (
            f"Benefit check on {probe['person_name']}: "
            + (
                f"case #{ready['id']} is now complete in the engine (all five proof boxes). Review it and file."
                if ready
                else "no link found between their own record and where the money went; the case stays open."
            )
        )
        return {
            "done": False,
            "outcome": "needs_review",
            "lead_id": None,
            "entity_name": f"Benefit check: {probe['person_name']}" + (f" x {party}" if party else ""),
            "category": "benefit_check",
            "entry_id": target_entry_id,
            "metered_units_spent": units_spent,
            "documents_count": len(tx_docs),
            "message": msg,
            "verdict": verdict,
            "proposal": None,
            "accusation_result": None,
            "engine_case_ready": bool(ready),
            "benefit_probe": {**probe, "case_ready_id": ready["id"] if ready else None},
        }

    if verdict.get("status") == "likely_not_fraud":
        outcome = "cleared_innocent"
    elif verdict.get("status") == "fraud_indicated":
        proposal = _build_accusation_proposal(
            store,
            client,
            analyzer,
            target_lead,
            target_entry_id,
            det,
            tx_docs,
            tx_sgs,
            tx_attrs,
            verdict,
            require_multi_doc=body.require_multi_doc,
        )
        outcome = "proposal_ready" if proposal else "needs_review"

        # Autopilot never sends an accusation by itself (AUTOPILOT_MAY_FILE): the proposal waits for a person's click.
        # If filing is ever switched on, it must pass the same server gate as a manual filing.
        if body.mode == "autonomous" and body.auto_submit_accusation and proposal and proposal.get("auto_accuse_eligible"):
            if not AUTOPILOT_MAY_FILE:
                proposal["filing_note"] = "Ready for your approval: autopilot never files an accusation by itself."
            else:
                gate = _accusation_gate(
                    ds,
                    proposal["suspect"]["name"],
                    proposal["suspect"].get("employee_no") or proposal["suspect"]["person_id"],
                    proposal["transaction_ids"],
                    proposal["document_ids"],
                )
                if not gate["allowed"]:
                    accusation_result = {"error": "server gate: " + ("; ".join(gate["blockers"][:3]) or gate["message"])}
                else:
                    try:
                        accusation_result = client.accuse(
                            name=proposal["suspect"]["name"],
                            employee_id=proposal["suspect"].get("employee_no") or proposal["suspect"]["person_id"],
                            transaction_ids=proposal["transaction_ids"],
                            document_ids=proposal["document_ids"],
                            reasoning=proposal["draft_reasoning"],
                        )
                        outcome = "auto_accused"
                    except PBCClientError as exc:
                        accusation_result = {"error": str(exc.payload)}

    return {
        "done": False,
        "outcome": outcome,
        "lead_id": target_lead["lead_id"] if target_lead else None,
        "entity_name": entity_name,
        "category": target_lead["category"] if target_lead else det["entry"]["source"],
        "entry_id": target_entry_id,
        "metered_units_spent": units_spent,
        "documents_count": len(tx_docs),
        "verdict": verdict,
        "proposal": proposal,
        "accusation_result": accusation_result,
    }


# ------------------------------------------------------------------
# Deterministic 5-Slot Proof Engine & Knowledge Graph (`engine/`)
# ------------------------------------------------------------------
@protected.get("/api/datasets/{dataset}/engine/summary")
def engine_summary(dataset: str) -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    return het_engine.get_engine_summary(ds)


@protected.get("/api/datasets/{dataset}/engine/hypotheses")
def engine_hypotheses(
    dataset: str,
    status: str = Query("", description="Comma-separated statuses: accusable, open, vetoed"),
    limit: int = Query(100, ge=1, le=500),
    include_evidence: bool = False,
) -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    return het_engine.get_engine_hypotheses(ds, status=status, limit=limit, include_evidence=include_evidence)


@protected.get("/api/datasets/{dataset}/engine/hypotheses/{hypothesis_id}")
def engine_hypothesis_detail(dataset: str, hypothesis_id: int) -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    detail = het_engine.get_engine_hypothesis_detail(ds, hypothesis_id)
    if not detail:
        raise HTTPException(status_code=404, detail=f"Engine hypothesis {hypothesis_id} not found for '{ds}'")
    return detail


@protected.post("/api/datasets/{dataset}/engine/hypotheses/{hypothesis_id}/reasoning")
def engine_hypothesis_reasoning(
    dataset: str,
    hypothesis_id: int,
    draft: bool = Query(False, description="Allow drafting even before all 5 proof slots are filled"),
) -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    try:
        return het_engine.write_engine_reasoning(ds, hypothesis_id, draft=draft)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except KeyError as exc:
        raise HTTPException(status_code=404, detail=f"Engine hypothesis {hypothesis_id} not found") from exc
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@protected.get("/api/datasets/{dataset}/engine/plan")
def engine_plan(dataset: str, n: int = Query(15, ge=1, le=100)) -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    client = _get_client(ds)
    return het_engine.get_engine_plan(ds, n=n, cached_tx=client.get_cached_tx_ids())


@protected.get("/api/datasets/{dataset}/engine/kg/collisions")
def engine_kg_collisions(
    dataset: str,
    person_id: str = Query("", description="Optional staff person_id filter"),
    limit: int = Query(20, ge=1, le=100),
    doc_only: bool = False,
) -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    return het_engine.get_engine_kg_collisions(
        ds,
        person_id=person_id or None,
        limit=limit,
        doc_only=doc_only,
    )


@protected.post("/api/datasets/{dataset}/engine/refresh")
def engine_refresh(dataset: str, rebuild: bool = False) -> dict[str, Any]:
    """Refresh (or rebuild) Het's deterministic SQLite proof engine & Knowledge Graph locally (0 API units)."""
    ds = _validate_dataset(dataset)
    if rebuild:
        ok = het_engine.ensure_engine_db(ds, rebuild=True)
        return {"ready": ok, "dataset": ds, "summary": het_engine.get_engine_summary(ds)}
    return het_engine.refresh_after_pbc(ds)


# ------------------------------------------------------------------
# ClickHouse Real-Time OLAP & Partner Stack Telemetry
# ------------------------------------------------------------------
@protected.get("/api/partners/status")
def partners_status() -> dict[str, Any]:
    """Live integration status for all 4 partner technologies (ClickHouse, Aikido, Vonage, Gemini)."""
    from backend.auth import auth_service
    from backend.llm_extractor import is_llm_configured

    auth_cfg = auth_service.get_public_config()
    return {
        "clickhouse": clickhouse_analytics.get_clickhouse_status(),
        "aikido": security_zen.get_zen_status(),
        "vonage": {
            "configured": bool(auth_cfg.get("vonage_configured")),
            "sandbox_mode": bool(auth_cfg.get("sandbox_mode")),
            "oauth_enabled": True,
            "channels": auth_cfg.get("channels", []),
        },
        "gemini": {
            "configured": bool(is_llm_configured()),
            "model": settings.gemini_model,
        },
    }


@protected.get("/api/datasets/{dataset}/clickhouse/analytics")
def clickhouse_olap_analytics(dataset: str, refresh: bool = False) -> dict[str, Any]:
    """Run real ClickHouse SQL OLAP analytics & agent telemetry via embedded chDB / ClickHouse Cloud."""
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' not downloaded yet.")
    return clickhouse_analytics.get_forensic_olap(ds, refresh=refresh)


@protected.post("/api/datasets/{dataset}/clickhouse/query")
def clickhouse_readonly_query(dataset: str, body: ClickHouseQueryBody) -> dict[str, Any]:
    """Execute a sanitized read-only ClickHouse SELECT/WITH SQL query over the dataset ledger."""
    ds = _validate_dataset(dataset)
    store = _get_store(ds)
    if not store.is_ready():
        raise HTTPException(status_code=404, detail=f"Dataset '{ds}' not downloaded yet.")
    try:
        return clickhouse_analytics.run_readonly_sql(ds, body.sql)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=422, detail=f"ClickHouse SQL error: {exc}") from exc


app.include_router(protected)

# ------------------------------------------------------------------
# Serve Built Frontend SPA (if frontend/dist exists)
# ------------------------------------------------------------------
FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str) -> Any:
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found")
        target = (FRONTEND_DIST / full_path).resolve()
        if target.is_file() and str(target).startswith(str(FRONTEND_DIST.resolve())):
            return FileResponse(target)
        index_html = FRONTEND_DIST / "index.html"
        if index_html.exists():
            return HTMLResponse(index_html.read_text(encoding="utf-8"))
        raise HTTPException(status_code=404, detail="Frontend not built")
