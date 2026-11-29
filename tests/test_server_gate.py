"""Server-side safety rules: the accusation gate, the 3-entry request cap, the persistent kill switch.

Every test traps real network transports (httpx and urllib), so nothing can reach Cortea even if a rule broke.
Run: PYTHONPATH=. .venv/bin/python -m unittest -q tests.test_server_gate
"""
from __future__ import annotations

import os
import tempfile
import unittest
import urllib.request
from pathlib import Path
from unittest import mock

os.environ["BLOCK_API_REQUESTS"] = "true"
os.environ.setdefault("AUTH_SANDBOX_MODE", "true")

import httpx  # noqa: E402

OUTBOUND: list[str] = []


def _trap_httpx(self, request, *args, **kwargs):  # type: ignore[no-untyped-def]
    OUTBOUND.append(str(request.url))
    raise RuntimeError(f"test trap: outbound call to {request.url}")


def _trap_urllib(*args, **kwargs):  # type: ignore[no-untyped-def]
    OUTBOUND.append("urllib")
    raise RuntimeError("test trap: outbound urllib call")


httpx.HTTPTransport.handle_request = _trap_httpx  # TestClient uses its own transport, so it still works
urllib.request.urlopen = _trap_urllib

from fastapi.testclient import TestClient  # noqa: E402

from backend import main  # noqa: E402
from backend.config import settings  # noqa: E402

PRACTICE_READY = (settings.data_dir / "practice" / "engine.sqlite").exists() and (
    settings.data_dir / "practice" / "ledger.duckdb").exists()


class ServerGateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.http = TestClient(main.app)
        assert cls.http.post("/api/auth/dev-skip").status_code == 200

    def tearDown(self) -> None:
        self.assertEqual(OUTBOUND, [], "a request tried to leave the machine")

    def accuse(self, **body):  # type: ignore[no-untyped-def]
        body.setdefault("reasoning", "x" * 60)
        return self.http.post("/api/datasets/practice/accusations", json=body)

    def test_more_than_three_entries_per_request_is_refused(self) -> None:
        r = self.http.post("/api/datasets/practice/pbc", json={"transaction_ids": ["A", "B", "C", "D"]})
        self.assertEqual(r.status_code, 422)

    def test_duplicate_accusation_is_refused_without_override(self) -> None:
        prior = [{"accusation_id": "acc-1", "name": "Any Body", "employee_id": "p-1", "created_at": "2026-11-29T08"}]
        with mock.patch.object(main.AuditClueClient, "prior_accusations", return_value=prior):
            r = self.accuse(name="Any Body", employee_id="p-1", transaction_ids=["T"], document_ids=["d"])
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["detail"]["code"], "already_accused")

    def test_unknown_person_is_refused(self) -> None:
        r = self.accuse(name="Nobody At All", employee_id="none-0", transaction_ids=["T"], document_ids=["d"])
        self.assertEqual(r.status_code, 409)
        self.assertEqual(r.json()["detail"]["code"], "accusation_gate_blocked")

    def test_short_override_reason_does_not_open_the_gate(self) -> None:
        r = self.accuse(name="Nobody At All", employee_id="none-0", transaction_ids=["T"], document_ids=["d"],
                        override_reason="too short")
        self.assertEqual(r.status_code, 409)

    @unittest.skipUnless(PRACTICE_READY, "practice data not loaded")
    def test_decoy_with_open_engine_case_is_refused(self) -> None:
        # An innocent look-alike on practice (decoy list in eval/practice_answers.json): the engine case is open.
        r = self.accuse(name="Mei P. Hartson", employee_id="p-00169", transaction_ids=["GJ-2025-0020823"],
                        document_ids=["doc-x"])
        self.assertEqual(r.status_code, 409)
        detail = r.json()["detail"]
        self.assertNotEqual(detail["engine_status"], "accusable")
        self.assertTrue(any("5-slot" in b for b in detail["blockers"]))

    @unittest.skipUnless(PRACTICE_READY, "practice data not loaded")
    def test_override_passes_the_gate_and_then_stops_at_the_kill_switch(self) -> None:
        r = self.accuse(name="Mei P. Hartson", employee_id="p-00169", transaction_ids=["GJ-2025-0020823"],
                        document_ids=["doc-x"], override_reason="Reviewed by hand; documents show X and Y")
        self.assertEqual(r.status_code, 423)   # gate passed, then the kill switch refused to send

    def test_engine_verdict_must_come_from_the_cited_entries(self) -> None:
        from backend import het_engine

        snap = {"by_person": {"p-9": [{"id": 1, "status": "accusable", "entry_numbers": ["E1"], "slots_filled": 5,
                                        "score_db": 9.0}]}}
        with mock.patch.object(het_engine, "_snapshot", return_value=snap):
            res = het_engine.verify_accusation_with_engine("practice", "p-9", ["E2"])
        self.assertEqual(res["status"], "no_overlap")
        self.assertEqual(res["suggested_entry_numbers"], ["E1"])



class AutopilotAccusedFilterTest(unittest.TestCase):
    def test_wrong_accusation_blocks_the_person_but_keeps_its_entries_open(self) -> None:
        class Client:
            def list_accusations(self):  # type: ignore[no-untyped-def]
                return {"accusations": [
                    {"name": "Wrong Guess", "employee_id": "p-1", "transaction_ids": ["T1"], "correct": False},
                    {"name": "Right Call", "employee_id": "p-2", "transaction_ids": ["T2"], "correct": True},
                    {"name": "Taken Back", "employee_id": "p-3", "transaction_ids": ["T3"], "withdrawn": True},
                ]}

        every, standing, txs = main._accused_index(Client())
        self.assertIn("p-1", every)                  # never proposed for a second accusation
        self.assertNotIn("p-1", standing)
        self.assertEqual(txs, {"T2"})
        self.assertNotIn("p-3", every)
        # The real culprit behind the wrong guess's entries is still investigated...
        self.assertFalse(main._lead_targets_accused({"involved_entities": {"person_id": "p-9"},
                                                      "all_transaction_ids": ["T1"]}, standing, txs))
        # ...while a lead about a standing accusation is skipped.
        self.assertTrue(main._lead_targets_accused({"involved_entities": {"name": "Right Call"}}, standing, txs))

class KillSwitchTest(unittest.TestCase):
    def test_ui_value_is_kept_across_restarts_and_env_forces_it_on(self) -> None:
        from backend.config import Settings

        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"BLOCK_API_REQUESTS": "false"}):
            s = Settings(data_dir=Path(tmp))
            self.assertFalse(s.block_api_requests)
            s.set_block_api(True)
            self.assertTrue(Settings(data_dir=Path(tmp)).block_api_requests)      # survives a restart
            s.set_block_api(False)
            self.assertFalse(Settings(data_dir=Path(tmp)).block_api_requests)
            with mock.patch.dict(os.environ, {"BLOCK_API_REQUESTS": "true"}):
                forced = Settings(data_dir=Path(tmp))
                self.assertTrue(forced.set_block_api(False))                       # env keeps it on

    def test_engine_client_refuses_to_call_out_when_blocked(self) -> None:
        from engine import cortea_client

        with mock.patch.dict(os.environ, {"BLOCK_API_REQUESTS": "true"}):
            with self.assertRaises(SystemExit) as ctx:
                cortea_client._call("GET", "/api/practice/usage")
        self.assertIn("blocked", str(ctx.exception))


if __name__ == "__main__":
    unittest.main()
