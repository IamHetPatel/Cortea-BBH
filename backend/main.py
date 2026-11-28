"""ForensicPulse FastAPI Backend — Interactive Audit Investigation Workbench API."""
from __future__ import annotations

import mimetypes
import time
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from backend.auth import auth_router, require_auditor
from backend.config import settings
from backend.dataset_loader import DatasetStore
from backend.evidence_analyzer import EvidenceAnalyzer
from backend.forensic_engine import ForensicEngine
from backend.pbc_client import AuditClueClient, PBCClientError
from backend.voi_ranker import apply_adaptive_voi_ranking

app = FastAPI(
    title="ForensicPulse — Audit Clue Investigation Workbench",
    version="1.0.0",
    description="High-precision forensic audit workbench for Cortea Audit Clue (scales to 1M+ ledger rows).",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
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
    transaction_ids: list[str] = Field(..., min_length=1, max_length=25)
    download_docs: bool = True


class AccuseRequestBody(BaseModel):
    name: str = Field(..., min_length=2)
    employee_id: str | None = None
    transaction_ids: list[str] = Field(..., min_length=1)
    document_ids: list[str] = Field(..., min_length=1)
    reasoning: str = Field(..., min_length=10)


class DraftReasoningBody(BaseModel):
    person_id: str = Field(..., min_length=2)
    transaction_ids: list[str] = Field(default_factory=list)
    document_ids: list[str] = Field(default_factory=list)


# ------------------------------------------------------------------
# Core Status & Dataset Sync
# ------------------------------------------------------------------
@app.get("/api/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "service": "ForensicPulse", "version": "1.0.0"}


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
        "team": "ForensicPulse",
        "api_base": settings.audit_clue_base_url,
        "token_configured": bool(settings.audit_clue_token),
        "datasets": datasets,
    }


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
    overview = store.get_company_overview()
    return {
        "sync": dl,
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
        "overview": overview,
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

        enriched.append(
            {
                **lead,
                "cached_rec_count": len(cached_rec),
                "uncached_rec_cost": len(uncached_rec),
                "cached_total_count": len(cached_any),
                "smoking_guns": lead_sgs,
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
    try:
        accs = (client.list_accusations() or {}).get("accusations", [])
        for a in accs:
            if a.get("correct") is True or (ds == "final" and not a.get("withdrawn")):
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
    try:
        res = client.request_pbc(body.transaction_ids, download_docs=body.download_docs)
    except PBCClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.payload) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    analyzer = EvidenceAnalyzer(store, client)
    graph = analyzer.build_evidence_graph(tx_filter=res["requested_ids"])
    return {
        **res,
        "smoking_guns": graph["smoking_guns"],
        "shared_accounts": graph["shared_accounts"],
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
    p = Path(doc["local_path"])
    if not p.exists():
        raise HTTPException(status_code=404, detail="Local cached file missing on disk")
    ctype = doc.get("content_type") or mimetypes.guess_type(p.name)[0] or "application/octet-stream"
    return FileResponse(p, media_type=ctype, filename=doc["filename"], content_disposition_type="inline")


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

    # 1. Expense structuring cliff ($450-$499.99 non-round vs $500-$599.99)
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
                SUM(CASE WHEN amt >= 450 AND amt < 500 AND (amt - FLOOR(amt)) > 0.001 THEN 1 ELSE 0 END) AS u500,
                SUM(CASE WHEN amt >= 500 AND amt < 600 THEN 1 ELSE 0 END) AS o500,
                COUNT(*) AS tot_cnt,
                ROUND(SUM(amt), 2) AS tot_amt,
                MIN(CASE WHEN amt >= 450 AND amt < 500 AND (amt - FLOOR(amt)) > 0.001 THEN entry_id END) AS sample_eid
            FROM ec
            GROUP BY preparer, preparer_id
            HAVING SUM(CASE WHEN amt >= 450 AND amt < 500 AND (amt - FLOOR(amt)) > 0.001 THEN 1 ELSE 0 END) >= 3
            ORDER BY u500 DESC, tot_amt DESC
            LIMIT 10
            """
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

    # 3. Goods 3-way match failures (<$25k manually approved) payment lag vs count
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
                  AND total_debit < 25000 AND approver != ''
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
            """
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


@protected.post("/api/datasets/{dataset}/accusations")
def submit_accusation(dataset: str, body: AccuseRequestBody) -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    client = _get_client(ds)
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


@protected.delete("/api/datasets/{dataset}/accusations/{accusation_id}")
def withdraw_accusation(dataset: str, accusation_id: str) -> dict[str, Any]:
    ds = _validate_dataset(dataset)
    client = _get_client(ds)
    try:
        return client.withdraw_accusation(accusation_id)
    except PBCClientError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.payload) from exc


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
