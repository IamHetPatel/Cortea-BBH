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

os.environ.setdefault("AUTH_SANDBOX_MODE", "true")

import httpx  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from backend import main  # noqa: E402
from backend.api import autopilot  # noqa: E402
from backend.pbc_client import AuditClueClient  # noqa: E402
from backend.config import settings  # noqa: E402

OUTBOUND: list[str] = []
_SAVED: dict = {}


def _trap_httpx(self, request, *args, **kwargs):  # type: ignore[no-untyped-def]
    OUTBOUND.append(str(request.url))
    raise RuntimeError(f"test trap: outbound call to {request.url}")


def _trap_urllib(*args, **kwargs):  # type: ignore[no-untyped-def]
    OUTBOUND.append("urllib")
    raise RuntimeError("test trap: outbound urllib call")


def setUpModule() -> None:
    """Block every outbound transport and turn the kill switch on, for this module only."""
    _SAVED.update(
        handle_request=httpx.HTTPTransport.handle_request,
        urlopen=urllib.request.urlopen,
        env=os.environ.get("BLOCK_API_REQUESTS"),
        blocked=settings.block_api_requests,
        forced=settings.block_api_forced_by_env,
    )
    httpx.HTTPTransport.handle_request = _trap_httpx  # TestClient uses its own transport, so it still works
    urllib.request.urlopen = _trap_urllib
    os.environ["BLOCK_API_REQUESTS"] = "true"
    settings.block_api_requests = True
    settings.block_api_forced_by_env = True


def tearDownModule() -> None:
    httpx.HTTPTransport.handle_request = _SAVED["handle_request"]
    urllib.request.urlopen = _SAVED["urlopen"]
    if _SAVED["env"] is None:
        os.environ.pop("BLOCK_API_REQUESTS", None)
    else:
        os.environ["BLOCK_API_REQUESTS"] = _SAVED["env"]
    settings.block_api_requests = _SAVED["blocked"]
    settings.block_api_forced_by_env = _SAVED["forced"]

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
        with mock.patch.object(AuditClueClient, "prior_accusations", return_value=prior):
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

        every, standing, txs = autopilot._accused_index(Client())
        self.assertIn("p-1", every)                  # never proposed for a second accusation
        self.assertNotIn("p-1", standing)
        self.assertEqual(txs, {"T2"})
        self.assertNotIn("p-3", every)
        # The real culprit behind the wrong guess's entries is still investigated...
        self.assertFalse(autopilot._lead_targets_accused({"involved_entities": {"person_id": "p-9"},
                                                      "all_transaction_ids": ["T1"]}, standing, txs))
        # ...while a lead about a standing accusation is skipped.
        self.assertTrue(autopilot._lead_targets_accused({"involved_entities": {"name": "Right Call"}}, standing, txs))

    def test_a_proven_case_needs_no_more_units_but_a_second_person_stays_open(self) -> None:
        from backend.voi_ranker import _proof_complete

        proof = {"status": "accusable", "person": {"id": "p-7", "name": "Proven Person"}}
        self.assertTrue(_proof_complete({"engine_proof": proof, "involved_entities": {"person_id": "p-7"}}))
        self.assertTrue(_proof_complete({"engine_proof": proof, "involved_entities": {"supplier": "Acme Ltd"}}))
        # another staff member on the same entries may be a second culprit (collusion): keep investigating them
        self.assertFalse(_proof_complete({"engine_proof": proof, "involved_entities": {"person_id": "p-8"}}))
        self.assertFalse(_proof_complete({"engine_proof": {**proof, "status": "open"},
                                          "involved_entities": {"person_id": "p-7"}}))
        self.assertFalse(_proof_complete({"engine_proof": {**proof, "person": {"id": "party:Acme Ltd"}},
                                          "involved_entities": {}}))
        # a manual-journal lead names its person as preparer: the preparer's proven case closes it, a clerk's does not
        self.assertTrue(_proof_complete({"engine_proof": proof, "involved_entities": {"preparer_id": "p-7"}}))
        self.assertFalse(_proof_complete({"engine_proof": proof, "involved_entities": {"preparer_id": "p-9"}}))

    def test_one_probe_per_person_and_pattern(self) -> None:
        from backend.voi_ranker import apply_adaptive_voi_ranking

        def lead(i, pid, cat="unusual_journal"):
            return {"lead_id": f"L{i}", "title": f"T{i}", "category": cat, "score": 84 - i, "materiality": 1000.0 - i,
                    "involved_entities": {"preparer_id": pid}, "recommended_pbc_ids": [f"E{i}"],
                    "all_transaction_ids": [f"E{i}"], "smoking_guns": []}
        leads = [lead(0, "p-1"), lead(1, "p-1"), lead(2, "p-1"), lead(3, "p-2"), lead(4, "p-1", cat="split_purchase")]
        apply_adaptive_voi_ranking(leads, verdict_by_tx={}, confirmed_tx_ids=set(), confirmed_person_ids=set(),
                                   accusations=[])
        score = {l["lead_id"]: l["voi_score"] for l in leads}
        self.assertGreater(score["L3"], score["L1"])          # another person's lead now ranks above p-1's second
        self.assertAlmostEqual(score["L1"] / score["L0"], 0.6 * (83 / 84), places=2)
        self.assertGreater(score["L4"], score["L1"])          # same person, different pattern: its own question
        self.assertTrue(all(l["resolution_status"] == "pending" for l in leads))   # ranking only, nobody cleared


class AutopilotNeverFilesTest(unittest.TestCase):
    """Team decision: a person clicks to file every accusation; autopilot stops at 'ready for your approval'."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.http = TestClient(main.app)
        assert cls.http.post("/api/auth/dev-skip").status_code == 200

    def tearDown(self) -> None:
        self.assertEqual(OUTBOUND, [], "a request tried to leave the machine")

    @unittest.skipUnless(PRACTICE_READY, "practice data not loaded")
    def test_full_autopilot_stops_before_filing(self) -> None:
        self.assertFalse(autopilot.AUTOPILOT_MAY_FILE)
        with mock.patch.object(AuditClueClient, "accuse", side_effect=AssertionError("autopilot tried to file")):
            # an entry of a proven practice culprit whose documents are held (cache only, no unit)
            r = self.http.post("/api/datasets/practice/autopilot/step",
                               json={"mode": "autonomous", "entry_id": "GJ-2025-0010262", "auto_submit_accusation": True})
        if r.status_code == 423:
            self.skipTest("documents for the entry are not held on this machine")
        self.assertEqual(r.status_code, 200, r.text[:300])
        body = r.json()
        self.assertNotEqual(body["outcome"], "auto_accused")
        self.assertIsNone(body["accusation_result"])
        if body["outcome"] == "proposal_ready" and body["proposal"].get("auto_accuse_eligible"):
            self.assertIn("approval", body["proposal"]["filing_note"])


class ReceiptSecondReadingTest(unittest.TestCase):
    """A scanned receipt's total counts only when the engine's double reading agrees (else: visual review)."""

    def analyzer(self, engine_totals):  # type: ignore[no-untyped-def]
        from backend.evidence_analyzer import EvidenceAnalyzer

        a = EvidenceAnalyzer.__new__(EvidenceAnalyzer)
        a._engine_double_read_totals = lambda _doc_id: engine_totals   # type: ignore[method-assign]
        return a

    def test_text_receipt_needs_no_second_reading(self) -> None:
        doc = {"document_id": "d1", "parsed": {"kind": "html", "text": "Total | USD 395.63"}}
        self.assertEqual(self.analyzer([])._receipt_total(doc, doc["parsed"]["text"]), 395.63)

    def test_scan_counts_only_when_both_readings_agree(self) -> None:
        doc = {"document_id": "d2", "parsed": {"kind": "image", "ocr_engine": "gemini-vision",
                                                "vision_extraction": {"total": 272.09}, "text": "TOTAL 272.09"}}
        self.assertEqual(self.analyzer([272.09])._receipt_total(doc, doc["parsed"]["text"]), 272.09)
        self.assertIsNone(self.analyzer([]).__class__._receipt_total(self.analyzer([]), doc, "TOTAL 272.09"))
        self.assertIsNone(self.analyzer([227.09])._receipt_total(doc, "TOTAL 272.09"))   # misread digit: not trusted


class CachePathTest(unittest.TestCase):
    """Aikido autofix (file inclusion), corrected: names are checked, the cache folder stays the caller's choice."""

    def test_engine_client_refuses_entry_numbers_that_are_paths(self) -> None:
        from engine import cortea_client

        for bad in ("../../etc/passwd", "GJ/../x", "", "a" * 80):
            with self.assertRaises(ValueError):
                cortea_client.pbc("practice", bad)

    def test_llm_cache_accepts_any_folder_but_no_path_in_the_name(self) -> None:
        from engine import llm

        with tempfile.TemporaryDirectory() as tmp:
            llm._cache_write(Path(tmp) / "ab12cd.json", {"ok": 1})            # a test's own folder works
            self.assertTrue((Path(tmp) / "ab12cd.json").exists())
            for bad in (".hidden", "a b.json"):
                with self.assertRaises(llm.LLMError):
                    llm._cache_write(Path(tmp) / bad, {"x": 1})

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
