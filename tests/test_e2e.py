"""End-to-end verification suite and 1M-row DuckDB scale benchmark for Vouch."""
from __future__ import annotations

import time
import duckdb
from fastapi.testclient import TestClient

from backend.dataset_loader import DatasetStore
from backend.main import app
from tests.practice_data import requires_documents, requires_ledger_db

client = TestClient(app)


def _authenticate_auditor() -> None:
    # Unauthenticated access to protected endpoints must be blocked
    unauth = TestClient(app, client=("203.0.113.7", 50000))   # a visitor from another machine
    assert unauth.get("/api/status").status_code == 401
    # Authenticate test client as an Auditor
    r = client.post("/api/auth/dev-skip", json={"name": "E2E Test Auditor"})
    assert r.status_code == 200
    assert r.json()["user"]["role"] == "auditor"


_authenticate_auditor()


@requires_ledger_db
def test_health_and_status() -> None:
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    st = client.get("/api/status")
    assert st.status_code == 200
    data = st.json()
    assert data["team"] == "Vouch"
    assert data["datasets"]["practice"]["ready"] is True


@requires_documents
def test_overview_and_leads_rank_all_confirmed_culprits() -> None:
    ov = client.get("/api/datasets/practice/overview")
    assert ov.status_code == 200
    ov_data = ov.json()
    assert ov_data["total_lines"] > 100_000
    assert ov_data["smoking_gun_count"] >= 5

    ld = client.get("/api/datasets/practice/leads")
    assert ld.status_code == 200
    leads = ld.json()["leads"]
    assert len(leads) >= 20

    # Verify top 15 leads surface all 5 confirmed Practice fraud schemes at ZERO PBC cost
    top15_text = " ".join(l["title"] + " " + l["description"] for l in leads[:15])
    for marker in [
        "Wei T. Cromwood",       # Lucas K. Fairmore ghost payroll
        "Kenji W. Everford",     # Lucas K. Fairmore ghost payroll
        "Yarview Consulting",    # Callum E. Northwood bank diversion
        "Clara N. Merwell",      # Clara N. Merwell unauthorized self-approved wires
        "Ostmark Actuators",     # Nora S. Keston 3-way match bypass + hijacked address
        "Emil K. Merwood",       # Emil K. Merwood expense structuring
    ]:
        assert marker in top15_text, f"Expected '{marker}' in top 15 zero-cost leads!"


@requires_documents
def test_pbc_cache_deduplication_zero_extra_units() -> None:
    # Preview cost: GJ-2025-0010262 is cached (0u), GJ-2025-0000001 is uncached (1u)
    prev = client.post(
        "/api/datasets/practice/pbc/preview",
        json={"transaction_ids": ["GJ-2025-0010262", "GJ-2025-0000001"]},
    )
    assert prev.status_code == 200
    pdata = prev.json()
    assert pdata["units_saved_by_cache"] == 1
    assert pdata["estimated_metered_units"] == 1

    # Requesting an already-cached tx MUST spend 0 metered units!
    res = client.post(
        "/api/datasets/practice/pbc",
        json={"transaction_ids": ["GJ-2025-0010262"], "download_docs": True},
    )
    assert res.status_code == 200
    body = res.json()
    assert body["metered_units_spent_now"] == 0
    assert body["served_from_cache"] == ["GJ-2025-0010262"]
    assert len(body["documents"]) >= 8
    assert any(sg["code"] == "employee_home_address_match" for sg in body["smoking_guns"])


@requires_documents
def test_workbench_ledger_records_graph_documents_accusations() -> None:
    # Ledger search
    led = client.get("/api/datasets/practice/ledger?q=Ostmark&limit=10")
    assert led.status_code == 200
    assert led.json()["total"] >= 3

    # Entry detail with DOA & smoking guns
    ent = client.get("/api/datasets/practice/entries/GJ-2025-0010262")
    assert ent.status_code == 200
    edata = ent.json()
    assert edata["pbc_cached"] is True
    assert len(edata["lines"]) >= 2
    assert any(sg["code"] == "employee_home_address_match" for sg in edata["smoking_guns"])

    # Raw document streaming
    doc_id = edata["documents"][0]["document_id"]
    raw = client.get(f"/api/datasets/practice/documents/{doc_id}/raw")
    assert raw.status_code == 200
    assert len(raw.content) > 50

    # Company records
    recs = client.get("/api/datasets/practice/records")
    assert recs.status_code == 200
    assert recs.json()["total"] >= 50
    first_path = recs.json()["records"][0]["path"]
    rf = client.get(f"/api/datasets/practice/records/file?path={first_path}")
    assert rf.status_code == 200
    assert len(rf.json()["text"]) > 20

    # Graph
    gr = client.get("/api/datasets/practice/graph?tx_ids=GJ-2025-0010262")
    assert gr.status_code == 200
    assert gr.json()["node_count"] >= 5

    # Staff directory & Auto-draft reasoning
    st = client.get("/api/datasets/practice/staff?q=Nora")
    assert st.status_code == 200
    assert any(s["person_id"] == "p-00105" for s in st.json()["staff"])

    draft = client.post(
        "/api/datasets/practice/accusations/draft",
        json={
            "person_id": "p-00105",
            "transaction_ids": ["GJ-2025-0010262"],
            "document_ids": [doc_id],
        },
    )
    assert draft.status_code == 200
    assert "Nora S. Keston" in draft.json()["reasoning"]

    # Accusations list
    acc = client.get("/api/datasets/practice/accusations")
    assert acc.status_code == 200
    # How many are filed depends on which machine filed them (the list is local while the kill switch is on),
    # so check the shape, not a count.
    accs = acc.json()["accusations"]
    assert isinstance(accs, list)
    assert all("correct" in a and "name" in a for a in accs)


@requires_ledger_db
def test_one_million_row_duckdb_scale_benchmark() -> None:
    """Proves Final-dataset readiness (~1.08M ledger lines) runs fast in DuckDB."""
    store = DatasetStore.get("practice")
    with store.lock:
        src_path = store.ledger_path.as_posix()

    mem = duckdb.connect(":memory:")
    t0 = time.perf_counter()
    mem.execute(
        f"""
        CREATE TABLE base AS
        SELECT
            "Entry number" AS entry_id,
            COALESCE(TRY_STRPTIME("Posting date", '%m/%d/%Y')::DATE, TRY_CAST("Posting date" AS DATE)) AS posting_date,
            "Source" AS source,
            "Document number" AS doc_num,
            "Memo" AS memo,
            TRIM(REGEXP_REPLACE("Account", '^Source account\\s+', '')) AS account_clean,
            COALESCE(TRY_CAST("Debit" AS DOUBLE), 0.0) AS debit,
            COALESCE(TRY_CAST("Credit" AS DOUBLE), 0.0) AS credit,
            "Preparer" AS preparer,
            COALESCE("Approver", '') AS approver,
            COALESCE("Preparer ID", '') AS preparer_id,
            COALESCE("Approver ID", '') AS approver_id
        FROM read_csv_auto('{src_path}', all_varchar=true, header=true)
        """
    )
    # Replicate 10x -> ~1,079,300 ledger lines (matching Final dataset scale!)
    mem.execute(
        """
        CREATE TABLE ledger_1m AS
        SELECT b.entry_id || '-S' || r.i AS entry_id,
               b.posting_date, b.source, b.doc_num, b.memo, b.account_clean,
               b.debit, b.credit, b.preparer, b.approver, b.preparer_id, b.approver_id
        FROM base b CROSS JOIN range(10) r(i)
        """
    )
    n_rows = mem.execute("SELECT COUNT(*) FROM ledger_1m").fetchone()[0]
    t_build = time.perf_counter() - t0

    t1 = time.perf_counter()
    mem.execute(
        """
        CREATE TABLE entries_1m AS
        SELECT entry_id, MIN(posting_date) AS posting_date, ANY_VALUE(source) AS source,
               ANY_VALUE(doc_num) AS doc_num, ANY_VALUE(memo) AS memo,
               ANY_VALUE(preparer) AS preparer, ANY_VALUE(approver) AS approver,
               SUM(debit) AS total_debit, COUNT(*) AS line_count
        FROM ledger_1m GROUP BY entry_id
        """
    )
    t_rollup = time.perf_counter() - t1

    t2 = time.perf_counter()
    hits = mem.execute(
        """
        SELECT entry_id, posting_date, source, memo, total_debit
        FROM entries_1m
        WHERE source = 'Accounts Payable' AND total_debit >= 5000 AND memo ILIKE '%Ostmark%'
        ORDER BY total_debit DESC LIMIT 50
        """
    ).fetchall()
    t_query = time.perf_counter() - t2

    print(
        f"\n[1M-Row Benchmark] rows={n_rows:,} | load+10x={t_build:.2f}s | entry_rollup={t_rollup:.2f}s | filtered_search={t_query*1000:.1f}ms (hits={len(hits)})"
    )
    assert n_rows > 1_000_000
    assert t_rollup < 10.0
    assert t_query < 1.5


if __name__ == "__main__":
    for fn in [
        test_health_and_status,
        test_overview_and_leads_rank_all_confirmed_culprits,
        test_pbc_cache_deduplication_zero_extra_units,
        test_workbench_ledger_records_graph_documents_accusations,
        test_one_million_row_duckdb_scale_benchmark,
    ]:
        t = time.perf_counter()
        fn()
        print(f"PASS {fn.__name__} ({time.perf_counter() - t:.2f}s)")
    print("\nALL E2E TESTS & 1M-ROW SCALE BENCHMARK PASSED!")
