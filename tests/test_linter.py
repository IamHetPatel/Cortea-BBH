"""Gate 2A Pre-Accuse Linter Tests: blocks JEL-*, records.zip paths, unheld docs, & unresolved clerks."""

from __future__ import annotations

from pathlib import Path

from tickmark.agents.reasoning_builder import lint_accusation
from tickmark.storage.duckdb_store import DuckDBStore
from tickmark.storage.sqlite_store import SQLiteStore


def test_pre_accuse_linter_blocks_all_forbidden_patterns(tmp_path: Path) -> None:
    db = DuckDBStore(tmp_path / "analytics.duckdb", recreate=True)
    db.execute("CREATE TABLE staff_directory (person_id VARCHAR, employee_no VARCHAR, name VARCHAR, name_norm VARCHAR)")
    db.execute("INSERT INTO staff_directory VALUES ('p-00031', '100031', 'Zara K. Pemwood', 'zara k pemwood')")
    db.execute("CREATE TABLE ledger_entries (entry_number VARCHAR)")
    db.execute("INSERT INTO ledger_entries VALUES ('GJ-2025-0008743')")

    sqlite = SQLiteStore(tmp_path / "state.sqlite3")
    # Seed 1 held PBC doc and 1 case with a pending clerk disposition
    sqlite.record_pbc_result(
        dataset="practice",
        idempotency_key="k-1",
        tx_id="GJ-2025-0008743",
        state="ready",
        http_status=200,
        latency_ms=10,
        documents=[
            {
                "document_id": "d-held001",
                "filename": "po.html",
                "content_type": "text/html",
                "download_path": "/api/practice/documents/d-held001",
                "bytes": 100,
                "sha256": "abc",
            }
        ],
    )
    sqlite.upsert_case(
        {
            "case_id": "case-1",
            "dataset": "practice",
            "lead_id": "lead-1",
            "scheme_family": "D01_RELATED_SUPPLIER",
            "primary_entity_id": "supplier-00004",
            "status": "ready_for_review",
            "evidence_tier": "A",
            "posterior_prob": 0.98,
            "suspect_person_id": "p-00031",
            "suspect_name": "Zara K. Pemwood",
            "suspect_employee_no": "100031",
        }
    )
    sqlite.upsert_person_dispositions(
        "case-1",
        [
            {
                "person_id": "p-00014",
                "name": "Tariq S. Cromton",
                "role_on_ledger": "AP Preparer",
                "disposition": "pending",
                "notes": "Not yet cleared",
            }
        ],
    )

    good_reasoning = (
        "1. CONCLUSION: Zara K. Pemwood (p-00031) owns Dorway Bearings LLC. "
        "WHY ADJACENT PERSONNEL ARE NOT TO BLAME: AP clerk Tariq S. Cromton merely keyed approved invoices."
    )

    # 1. Fails on JEL-* line ID
    r_jel = lint_accusation(
        {
            "name": "Zara K. Pemwood",
            "employee_id": "100031",
            "transaction_ids": ["JEL-00000001"],
            "document_ids": ["d-held001"],
            "reasoning": good_reasoning,
        },
        dataset="practice",
        db=db,
        sqlite=sqlite,
    )
    assert not r_jel.passed and any("JEL" in e or "format" in e for e in r_jel.errors)

    # 2. Fails on records.zip path in document_ids
    r_rec = lint_accusation(
        {
            "name": "Zara K. Pemwood",
            "employee_id": "100031",
            "transaction_ids": ["GJ-2025-0008743"],
            "document_ids": ["disclosures/all.csv"],
            "reasoning": good_reasoning,
        },
        dataset="practice",
        db=db,
        sqlite=sqlite,
    )
    assert not r_rec.passed and any("not held" in e for e in r_rec.errors)

    # 3. Fails while co-touching clerk is still 'pending'
    r_clerk = lint_accusation(
        {
            "name": "Zara K. Pemwood",
            "employee_id": "100031",
            "transaction_ids": ["GJ-2025-0008743"],
            "document_ids": ["d-held001"],
            "reasoning": good_reasoning,
        },
        dataset="practice",
        db=db,
        sqlite=sqlite,
        case_id="case-1",
    )
    assert not r_clerk.passed and any("Clerk-Trap Guardrail LOCKED" in e for e in r_clerk.errors)

    # 4. Passes once clerk is explicitly cleared with evidence!
    sqlite.upsert_person_dispositions(
        "case-1",
        [
            {
                "person_id": "p-00014",
                "name": "Tariq S. Cromton",
                "role_on_ledger": "AP Preparer",
                "disposition": "cleared_with_evidence",
                "evidence_doc_id": "d-held001",
                "notes": "Routine AP keying",
            }
        ],
    )
    r_ok = lint_accusation(
        {
            "name": "Zara K. Pemwood",
            "employee_id": "100031",
            "transaction_ids": ["GJ-2025-0008743"],
            "document_ids": ["d-held001"],
            "reasoning": good_reasoning,
        },
        dataset="practice",
        db=db,
        sqlite=sqlite,
        case_id="case-1",
    )
    assert r_ok.passed, r_ok.errors
    db.close()
    sqlite.close()
