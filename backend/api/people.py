"""Entity link graph, staff directory and the per-person profile."""
from __future__ import annotations

import re
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query

from backend import het_engine
from backend.api.common import get_client, get_store, validate_dataset
from backend.auth import require_auditor
from backend.evidence_analyzer import EvidenceAnalyzer

router = APIRouter(dependencies=[Depends(require_auditor)])


@router.get("/api/datasets/{dataset}/graph")
def get_evidence_graph(
    dataset: str,
    tx_ids: str = Query("", description="Optional comma-separated transaction IDs to scope graph"),
    person_id: str = Query("", description="Optional person_id to filter connected component"),
) -> dict[str, Any]:
    ds = validate_dataset(dataset)
    store = get_store(ds)
    client = get_client(ds)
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


@router.get("/api/datasets/{dataset}/staff")
def list_staff(dataset: str, q: str = "") -> dict[str, Any]:
    ds = validate_dataset(dataset)
    store = get_store(ds)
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


@router.get("/api/datasets/{dataset}/staff/{person_id}")
def get_person_profile(dataset: str, person_id: str) -> dict[str, Any]:
    """Return a complete zero-unit forensic profile for a single person across ledger, records, and cached PBC docs."""
    ds = validate_dataset(dataset)
    store = get_store(ds)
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
    client = get_client(ds)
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
