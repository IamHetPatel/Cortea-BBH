"""Integration tests for ClickHouse chDB OLAP, real-time MergeTree telemetry, and Aikido Zen security."""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from fastapi.testclient import TestClient

from backend import clickhouse_analytics, security_zen
from backend.auth import auth_service
from backend.dataset_loader import DatasetStore


class TestClickHouseAndAikidoIntegrations(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        if not Path("data/practice/ledger.duckdb").exists():
            raise unittest.SkipTest("Practice ledger.duckdb not present")

        cls.tmp_dir = Path(tempfile.mkdtemp(prefix="fp_ch_test_"))
        snap = cls.tmp_dir / "ledger.duckdb"
        shutil.copy2("data/practice/ledger.duckdb", snap)
        cls.store = DatasetStore("practice")
        cls.store.db_path = snap

        import backend.main as main_mod

        cls._prev_store = DatasetStore._instances.get("practice")
        DatasetStore._instances["practice"] = cls.store
        cls.http = TestClient(main_mod.app)
        auth_resp = cls.http.post("/api/auth/dev-skip", json={"name": "ClickHouse Test Auditor"})
        assert auth_resp.status_code == 200, auth_resp.text

    @classmethod
    def tearDownClass(cls) -> None:
        if cls._prev_store is not None:
            DatasetStore._instances["practice"] = cls._prev_store
        else:
            DatasetStore._instances.pop("practice", None)
        if cls.store._con is not None:
            cls.store._con.close()
        shutil.rmtree(cls.tmp_dir, ignore_errors=True)

    def test_health_and_partners_status(self) -> None:
        h = self.http.get("/api/health")
        self.assertEqual(h.status_code, 200)
        hj = h.json()
        self.assertIn("partners", hj)
        self.assertTrue(hj["partners"]["clickhouse"]["chdb_installed"])

        p = self.http.get("/api/partners/status")
        self.assertEqual(p.status_code, 200)
        pj = p.json()
        self.assertIn("clickhouse", pj)
        self.assertIn("aikido", pj)
        self.assertIn("vonage", pj)
        self.assertIn("gemini", pj)
        self.assertTrue(pj["clickhouse"]["available"])
        self.assertTrue(pj["vonage"]["oauth_enabled"])

    def test_clickhouse_olap_forensic_analytics_and_telemetry(self) -> None:
        r = self.http.get("/api/datasets/practice/clickhouse/analytics?refresh=true")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertTrue(body["available"])
        self.assertEqual(int(body["core"]["total_entries"]), 45165)
        self.assertGreater(len(body["sources"]), 3)
        self.assertEqual(len(body["benford"]["digits"]), 9)
        self.assertGreater(body["benford"]["sample_entries"], 10000)
        self.assertGreater(len(body["monthly"]), 6)
        self.assertTrue(body["telemetry"]["available"])
        self.assertGreaterEqual(body["telemetry"]["total_events"], 1)

    def test_clickhouse_readonly_sql_and_injection_guard(self) -> None:
        ok = self.http.post(
            "/api/datasets/practice/clickhouse/query",
            json={
                "sql": 'SELECT "Source" AS src, count() AS cnt FROM ledger GROUP BY src ORDER BY cnt DESC LIMIT 5'
            },
        )
        self.assertEqual(ok.status_code, 200, ok.text)
        oj = ok.json()
        self.assertEqual(oj["row_count"], 5)
        self.assertEqual(oj["columns"], ["src", "cnt"])
        self.assertGreater(oj["rows_read"], 100000)

        # Verify mutating / external-I/O SQL is strictly rejected (Aikido security hygiene)
        for bad_sql in [
            "DROP TABLE ledger",
            "SELECT * FROM url('http://169.254.169.254/latest/meta-data')",
            "SELECT * FROM file('/etc/passwd', LineAsString)",
            "SELECT 1; DROP TABLE foo",
            "INSERT INTO foo VALUES (1)",
        ]:
            bad = self.http.post("/api/datasets/practice/clickhouse/query", json={"sql": bad_sql})
            self.assertEqual(bad.status_code, 400, f"Expected 400 for disallowed SQL: {bad_sql}")

    def test_aikido_zen_status_structure(self) -> None:
        st = security_zen.get_zen_status()
        self.assertIn("installed", st)
        self.assertIn("active", st)
        self.assertIn("mode", st)


if __name__ == "__main__":
    unittest.main(verbosity=2)
