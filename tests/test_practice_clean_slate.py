"""Tests for Practice-only clean-slate reset on every server restart.

Verifies that:
  - Restarting the FastAPI server (`with TestClient(app)`) wipes all API-fetched PBC files,
    SQLite caches, accusations, and doc-derived state in `practice` while keeping base files.
  - `final` is NEVER modified or cleared on server restart.
  - `practice` starts with 0 cached transactions, 0 cached documents, 0 accusations, and 0 metered units,
    and never leaks historical usage or accusations from the remote Cortea API.
  - If the shared API token already finished Practice (`409`), accusing in a fresh Practice session
    still grades cleanly and resets again on the next restart.
  - `server_boot_id` rotates on each restart so the frontend clears stale Practice browser state.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

os.environ.setdefault("AUTH_SANDBOX_MODE", "true")

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend import het_engine, main  # noqa: E402
from backend.api import common  # noqa: E402
from tests.practice_data import requires_ledger_db  # noqa: E402
from backend.config import settings  # noqa: E402
from backend.dataset_loader import DatasetStore  # noqa: E402
from backend.pbc_client import AuditClueClient  # noqa: E402


class PracticeCleanSlateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = Path(tempfile.mkdtemp(prefix="vouch_clean_slate_"))
        self.orig_data_dir = settings.data_dir
        self.orig_clean_slate = settings.practice_clean_slate
        self.orig_block_api = settings.block_api_requests
        self.orig_token = settings.audit_clue_token
        self._saved_stores = dict(DatasetStore._instances)
        self._saved_clients = dict(common.CLIENTS)
        self.addCleanup(self._restore_state)

        settings.data_dir = self.tmp
        settings.practice_clean_slate = True
        settings.block_api_requests = False
        settings.audit_clue_token = "test-token"

        # Seed Practice with base files AND simulated API-fetched artifacts
        p_dir = self.tmp / "practice"
        (p_dir / "records").mkdir(parents=True)
        (p_dir / "records" / "index.csv").write_text("path,kind\n", encoding="utf-8")
        (p_dir / "ledger.csv.gz").write_bytes(b"fake-base-gz")
        (p_dir / "records.zip").write_bytes(b"fake-base-zip")
        real_duckdb = self.orig_data_dir / "practice" / "ledger.duckdb"
        if real_duckdb.exists():
            shutil.copy2(real_duckdb, p_dir / "ledger.duckdb")
        else:
            (p_dir / "ledger.duckdb").write_bytes(b"fake-base-duckdb")

        (p_dir / "pbc_docs").mkdir(parents=True)
        (p_dir / "pbc_docs" / "doc-1__invoice.html").write_text("<html>old API doc</html>", encoding="utf-8")
        (p_dir / "pbc" / "docs").mkdir(parents=True)
        (p_dir / "pbc" / "GJ-2025-0000001.json").write_text('{"documents": []}', encoding="utf-8")
        (p_dir / "pbc" / "docs" / "doc-1__invoice.html").write_text("<html>old mirror</html>", encoding="utf-8")
        (p_dir / "llm_cache").mkdir(parents=True)
        (p_dir / "llm_cache" / "cached.json").write_text("{}", encoding="utf-8")
        (p_dir / "engine.sqlite").write_bytes(b"stale-engine-with-pbc-docs")

        # Seed a populated pbc_cache.db with old transactions, docs, and accusations
        prev_clean = settings.practice_clean_slate
        settings.practice_clean_slate = False
        old_client = AuditClueClient("practice", token="test-token")
        with old_client._conn() as c:
            c.execute(
                "INSERT INTO pbc_requests VALUES ('req-old', 'k', '[\"GJ-1\"]', '{}', 1, '2026-11-28T00:00:00Z')"
            )
            c.execute(
                "INSERT INTO tx_pbc_map VALUES ('GJ-1', 'req-old', 'ready', '[]', '2026-11-28T00:00:00Z')"
            )
            c.execute(
                "INSERT INTO documents VALUES ('doc-1', 'inv.html', 'text/html', 20, 'abc', '/api/practice/documents/doc-1', 'x', '{}', '2026-11-28T00:00:00Z')"
            )
            c.execute("INSERT INTO tx_documents VALUES ('GJ-1', 'doc-1')")
            c.execute(
                "INSERT INTO accusations VALUES ('acc-old', 'Clara N. Merwell', 'p-00293', '[\"GJ-1\"]', '[\"doc-1\"]', 'old reasoning', '{}', 1, 0, '2026-11-28T00:00:00Z')"
            )
        settings.practice_clean_slate = prev_clean

        # Seed Final with API-fetched artifacts that MUST NOT be touched!
        f_dir = self.tmp / "final"
        (f_dir / "pbc_docs").mkdir(parents=True)
        (f_dir / "pbc_docs" / "doc-final__voucher.html").write_text("<html>keep final doc</html>", encoding="utf-8")
        (f_dir / "pbc").mkdir(parents=True)
        (f_dir / "pbc" / "GJ-FINAL-1.json").write_text('{"documents": []}', encoding="utf-8")
        final_client = AuditClueClient("final", token="test-token")
        with final_client._conn() as c:
            c.execute(
                "INSERT OR REPLACE INTO tx_pbc_map VALUES ('GJ-FINAL-1', 'req-f', 'ready', '[]', '2026-11-29T00:00:00Z')"
            )
            c.execute(
                "INSERT OR REPLACE INTO accusations VALUES ('acc-f1', 'Final Suspect', 'p-999', '[\"GJ-FINAL-1\"]', '[\"doc-f\"]', 'final reasoning', '{}', NULL, 0, '2026-11-29T00:00:00Z')"
            )

        DatasetStore._instances.clear()
        common.CLIENTS.clear()
        common.LEADS_CACHE.clear()

    def _restore_state(self) -> None:
        for st in DatasetStore._instances.values():
            try:
                if st._con is not None:
                    st._con.close()
            except Exception:
                pass
        DatasetStore._instances.clear()
        DatasetStore._instances.update(self._saved_stores)
        common.CLIENTS.clear()
        common.CLIENTS.update(self._saved_clients)
        common.LEADS_CACHE.clear()
        het_engine.invalidate_cache("practice")
        het_engine.invalidate_cache("final")

        settings.data_dir = self.orig_data_dir
        settings.practice_clean_slate = self.orig_clean_slate
        settings.block_api_requests = self.orig_block_api
        settings.audit_clue_token = self.orig_token
        shutil.rmtree(self.tmp, ignore_errors=True)

    @requires_ledger_db
    def test_restart_wipes_practice_api_state_and_preserves_base_and_final(self) -> None:
        # Entering TestClient triggers FastAPI lifespan startup!
        with mock.patch.object(het_engine, "ensure_engine_db", return_value=True):
            with TestClient(main.app) as http:
                boot_1 = http.get("/api/health").json()["server_boot_id"]
                self.assertTrue(http.get("/api/health").json()["practice_clean_slate"])
                self.assertEqual(http.post("/api/auth/dev-skip").status_code, 200)

                p_dir = self.tmp / "practice"
                # Base files preserved
                self.assertTrue((p_dir / "ledger.csv.gz").exists())
                self.assertTrue((p_dir / "records.zip").exists())
                self.assertTrue((p_dir / "records" / "index.csv").exists())
                self.assertTrue((p_dir / "ledger.duckdb").exists())

                # API-fetched files & caches wiped
                self.assertFalse((p_dir / "pbc").exists())
                self.assertFalse((p_dir / "llm_cache").exists())
                self.assertFalse((p_dir / "pbc_docs" / "doc-1__invoice.html").exists())
                self.assertFalse((p_dir / "engine.sqlite").exists())

                # Final files & caches 100% untouched!
                f_dir = self.tmp / "final"
                self.assertTrue((f_dir / "pbc_docs" / "doc-final__voucher.html").exists())
                self.assertTrue((f_dir / "pbc" / "GJ-FINAL-1.json").exists())
                f_client = AuditClueClient("final", token="test-token")
                self.assertIn("GJ-FINAL-1", f_client.get_cached_tx_ids())
                self.assertEqual(len(f_client.prior_accusations(employee_id="p-999", name="Final Suspect")), 1)

                # Practice client reports clean slate with ZERO outbound calls to Cortea /usage or /accuse
                with mock.patch.object(
                    AuditClueClient,
                    "_request_with_retry",
                    side_effect=AssertionError("Practice clean-slate must not leak remote usage/accusations"),
                ):
                    p_client = common.get_client("practice")
                    self.assertEqual(p_client.get_cached_tx_ids(), set())
                    self.assertEqual(p_client.get_all_cached_documents(), [])
                    self.assertEqual(p_client.list_accusations(), {"accusations": []})
                    usage = p_client.get_usage()
                    self.assertEqual(usage["metered_units"], 0)
                    self.assertEqual(usage["transaction_units"], 0)
                    self.assertEqual(usage["requests"], 0)

                    docs_resp = http.get("/api/datasets/practice/documents")
                    self.assertEqual(docs_resp.status_code, 200)
                    self.assertEqual(docs_resp.json()["total"], 0)

                    acc_resp = http.get("/api/datasets/practice/accusations")
                    self.assertEqual(acc_resp.status_code, 200)
                    self.assertEqual(acc_resp.json()["accusations"], [])

        # Second restart rotates server_boot_id
        with mock.patch.object(het_engine, "ensure_engine_db", return_value=True):
            with TestClient(main.app) as http2:
                boot_2 = http2.get("/api/health").json()["server_boot_id"]
                self.assertNotEqual(boot_1, boot_2)

    def test_practice_accuse_falls_back_cleanly_on_remote_409_and_clears_on_restart(self) -> None:
        with mock.patch.object(het_engine, "ensure_engine_db", return_value=True):
            with TestClient(main.app):
                client = common.get_client("practice")
                resp_409 = httpx.Response(
                    409,
                    json={"error": "ALL_CULPRITS_FOUND", "message": "Practice: every culprit is already found"},
                )
                with mock.patch.object(AuditClueClient, "_request_with_retry", return_value=resp_409):
                    res = client.accuse(
                        name="Clara N. Merwell",
                        employee_id="p-00293",
                        transaction_ids=["GJ-2025-0009923"],
                        document_ids=["doc-1"],
                        reasoning="x" * 60,
                    )
                self.assertTrue(res["recorded"])
                self.assertTrue(res["correct"])
                self.assertEqual(res["found"], 1)
                self.assertEqual(res["wrong"], 0)
                self.assertEqual(len(client.list_accusations()["accusations"]), 1)

        # Next server restart wipes that accusation completely
        with mock.patch.object(het_engine, "ensure_engine_db", return_value=True):
            with TestClient(main.app):
                client2 = common.get_client("practice")
                self.assertEqual(client2.list_accusations(), {"accusations": []})


if __name__ == "__main__":
    unittest.main(verbosity=2)
