"""Integration tests verifying Het's deterministic engine (`engine/`) wired into Dominik's FastAPI `backend/`.

Properties:
  - 0 live API calls / 0 metered PBC units spent.
  - Verifies library bridge (`backend/het_engine.py`), bidirectional PBC cache mirroring/hydration,
    all `/api/datasets/{ds}/engine/*` routes, lead proof badges, entry 5-slot context,
    KG collisions with provenance, preflight safety cross-checking, and concurrent safety.
"""
from __future__ import annotations

import shutil
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from tests.practice_data import HAS_DOCUMENTS

from backend import het_engine
from backend.dataset_loader import DatasetStore
from backend.pbc_client import AuditClueClient


MOCK_ACCUSATIONS = {"accusations": []}
MOCK_USAGE = {
    "metered_units": 29,
    "transaction_units": 29,
    "unique_transaction_ids": 29,
    "requests": 29,
    "bytes_downloaded": 0,
}


class TestHetEngineFastAPIIntegration(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not HAS_DOCUMENTS:
            raise unittest.SkipTest("practice documents not cached (downloaded with an Audit Clue team token)")

        cls.tmp_dir = Path(tempfile.mkdtemp(prefix="het_fp_int_"))
        snap = cls.tmp_dir / "ledger.duckdb"
        shutil.copy2("data/practice/ledger.duckdb", snap)
        cls.store = DatasetStore("practice")
        cls.store.db_path = snap

        import backend.main as main_mod
        from backend.api import common

        cls.main_mod = main_mod
        cls._prev_store = DatasetStore._instances.get("practice")
        DatasetStore._instances["practice"] = cls.store
        common.LEADS_CACHE.pop("practice", None)

        cls._p_acc = patch.object(AuditClueClient, "list_accusations", return_value=MOCK_ACCUSATIONS)
        cls._p_use = patch.object(AuditClueClient, "get_usage", return_value=MOCK_USAGE)
        cls._p_acc.start()
        cls._p_use.start()
        cls.http = TestClient(main_mod.app)
        auth_resp = cls.http.post("/api/auth/dev-skip", json={"name": "Integration Test Auditor"})
        assert auth_resp.status_code == 200, auth_resp.text

    @classmethod
    def tearDownClass(cls) -> None:
        cls._p_acc.stop()
        cls._p_use.stop()
        if cls._prev_store is not None:
            DatasetStore._instances["practice"] = cls._prev_store
        else:
            DatasetStore._instances.pop("practice", None)
        if cls.store._con is not None:
            cls.store._con.close()
        shutil.rmtree(cls.tmp_dir, ignore_errors=True)

    def test_engine_summary_and_6_accusable_culprits(self) -> None:
        res = self.http.get("/api/datasets/practice/engine/summary")
        self.assertEqual(res.status_code, 200)
        body = res.json()
        self.assertTrue(body["ready"])
        self.assertEqual(body["accusable_count"], 6)
        self.assertEqual(len(body["final_only_detectors"]), 8)
        self.assertGreaterEqual(body["kg_collisions_count"], 1)

        hyps = self.http.get("/api/datasets/practice/engine/hypotheses?status=accusable")
        self.assertEqual(hyps.status_code, 200)
        items = hyps.json()["hypotheses"]
        self.assertEqual(len(items), 6)
        for h in items:
            self.assertEqual(h["status"], "accusable")
            self.assertEqual(h["slots_filled"], 5)
            self.assertEqual(h["vetoes"], 0)
            self.assertTrue(all(h["slots"][s] for s in ("S1", "S2", "S3", "S4", "S5")))

    def test_engine_hypothesis_detail_reasoning_plan_and_kg(self) -> None:
        hyps = self.http.get("/api/datasets/practice/engine/hypotheses?status=accusable").json()["hypotheses"]
        hid = hyps[0]["id"]

        detail = self.http.get(f"/api/datasets/practice/engine/hypotheses/{hid}")
        self.assertEqual(detail.status_code, 200)
        dj = detail.json()
        self.assertEqual(dj["slots_filled"], 5)
        self.assertIn("slot_details", dj)
        self.assertIn("evidence", dj)

        reasoning = self.http.post(f"/api/datasets/practice/engine/hypotheses/{hid}/reasoning")
        self.assertEqual(reasoning.status_code, 200)
        self.assertGreater(len(reasoning.json()["reasoning"]), 80)

        plan = self.http.get("/api/datasets/practice/engine/plan?n=10")
        self.assertEqual(plan.status_code, 200)
        self.assertTrue(plan.json()["ready"])

        kg = self.http.get("/api/datasets/practice/engine/kg/collisions?limit=15")
        self.assertEqual(kg.status_code, 200)
        kj = kg.json()
        self.assertTrue(kj["ready"])
        self.assertGreaterEqual(kj["count"], 1)

    def test_cross_engine_enrichment_on_leads_entry_pipeline_and_preflight(self) -> None:
        # Leads carry optional engine_proof without altering Dominik's ranking schema
        leads = self.http.get("/api/datasets/practice/leads").json()["leads"]
        accusable_leads = [l for l in leads if (l.get("engine_proof") or {}).get("status") == "accusable"]
        self.assertGreaterEqual(len(accusable_leads), 5)

        # Entry detail includes 5-slot engine_context & KG collisions
        entry = self.http.get("/api/datasets/practice/entries/GJ-2025-0000884").json()
        self.assertTrue(entry["engine_context"]["ready"])
        self.assertTrue(any(h["status"] == "accusable" for h in entry["engine_context"]["hypotheses"]))

        # Pipeline inspector includes het_engine telemetry
        pipe = self.http.get("/api/datasets/practice/pipeline").json()
        self.assertIn("het_engine", pipe)
        self.assertEqual(pipe["het_engine"]["accusable_count"], 6)

        # Preflight cross-check verifies Cyrus as accusable (5/5)
        pf = self.http.post(
            "/api/datasets/practice/accusations/preflight",
            json={"person_id": "p-00326", "transaction_ids": ["GJ-2025-0000884"], "document_ids": []},
        ).json()
        self.assertEqual(pf["engine_verification"]["status"], "accusable")
        self.assertEqual(pf["engine_verification"]["slots_filled"], 5)

    def test_preflight_blocks_when_het_engine_reports_veto(self) -> None:
        vetoed_mock = {
            "available": True,
            "matched_hypothesis_id": 999,
            "status": "vetoed",
            "slots_filled": 2,
            "slots": {"S1": True, "S2": True, "S3": False, "S4": False, "S5": False},
            "vetoes": [{"id": 1, "kind": "veto_interest_declared", "note": "Declared interest on file"}],
            "summary": "Vetoed by declared interest",
        }
        with patch.object(het_engine, "verify_accusation_with_engine", return_value=vetoed_mock):
            pf = self.http.post(
                "/api/datasets/practice/accusations/preflight",
                json={"person_id": "p-00326", "transaction_ids": ["GJ-2025-0000884"], "document_ids": []},
            ).json()
        self.assertEqual(pf["verdict"], "high_false_accusation_risk")
        self.assertFalse(pf["can_auto_accuse"])
        self.assertTrue(any("vetoed" in b.lower() for b in pf["blockers"]))

    def test_pbc_mirroring_and_hydration_roundtrip(self) -> None:
        tmp = Path(tempfile.mkdtemp(prefix="pbc_sync_"))
        try:
            with patch.object(AuditClueClient, "__init__", lambda self, ds: None):
                c = AuditClueClient("practice")
                c.dataset = "practice"
                c.base_url = "https://audit-clue.exe.xyz"
                c.token = "test"
                c.ds_dir = tmp
                c.docs_dir = tmp / "pbc_docs"
                c.docs_dir.mkdir(parents=True, exist_ok=True)
                c.engine_pbc_dir = tmp / "pbc"
                c.engine_docs_dir = c.engine_pbc_dir / "docs"
                c.db_path = tmp / "pbc_cache.db"
                c._init_db()

                # Mirror from Dominik -> docs/engine.md layout
                sample_resp = {
                    "request_id": "req-1",
                    "documents": [
                        {
                            "document_id": "doc-abc123",
                            "filename": "memo-1.html",
                            "content_type": "text/html",
                            "download_path": "/api/practice/documents/doc-abc123",
                        }
                    ],
                }
                c._mirror_response_to_engine(["GJ-2025-9990001"], sample_resp)
                c._mirror_doc_to_engine("doc-abc123__memo-1.html", b"<html><body><p>Hello audit</p></body></html>")
                self.assertTrue((c.engine_pbc_dir / "GJ-2025-9990001.json").exists())
                self.assertTrue((c.engine_docs_dir / "doc-abc123__memo-1.html").exists())

                # Hydrate back from docs/engine.md layout -> pbc_cache.db (0 API calls)
                imported = c.hydrate_from_engine_pbc()
                self.assertEqual(imported, 1)
                self.assertIn("GJ-2025-9990001", c.get_cached_tx_ids())
                docs = c.get_documents_for_transactions(["GJ-2025-9990001"])
                self.assertEqual(len(docs), 1)
                self.assertIn("Hello audit", docs[0]["parsed"]["text"])
                # Second call is idempotent
                self.assertEqual(c.hydrate_from_engine_pbc(), 0)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_concurrent_engine_and_duckdb_requests(self) -> None:
        urls = [
            "/api/datasets/practice/engine/summary",
            "/api/datasets/practice/engine/hypotheses?status=accusable",
            "/api/datasets/practice/engine/plan?n=10",
            "/api/datasets/practice/engine/kg/collisions",
            "/api/datasets/practice/leads",
            "/api/datasets/practice/entries/GJ-2025-0000884",
        ]
        with ThreadPoolExecutor(max_workers=6) as pool:
            statuses = list(pool.map(lambda u: (u, self.http.get(u).status_code), urls))
        self.assertEqual([s for s in statuses if s[1] != 200], [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
