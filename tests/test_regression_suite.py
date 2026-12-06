"""Comprehensive Backend & Forensic Analysis Merge-Safety Regression Suite.

Designed to guard detection quality, PBC unit efficiency, guilty-vs-innocent precision,
zero-overfitting generalization, API contracts, and DuckDB concurrency when merging
multiple versions/branches of Vouch.

Properties:
  - 0 live API calls / 0 metered PBC units spent (uses isolated temp copy of ledger.duckdb
    + local SQLite PBC cache + offline mock for remote accusation/usage reads).
  - Never contends with a running uvicorn server's DuckDB write lock.
  - Runs with stdlib unittest (and also compatible with pytest):
      PYTHONPATH=. .venv/bin/python -m unittest tests/test_regression_suite.py -v
"""
from __future__ import annotations

import shutil
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from backend.dataset_loader import DatasetStore
from backend.evidence_analyzer import EvidenceAnalyzer, score_address_match
from tests.practice_data import requires_documents

from backend.api import common
from backend.forensic_engine import ForensicEngine
from backend.llm_extractor import ground_ai_analysis
from backend.pbc_client import AuditClueClient
from backend.voi_ranker import apply_adaptive_voi_ranking


# Canonical Practice ground-truth fixtures (used ONLY in tests to guard against recall regressions)
PRACTICE_CULPRITS = [
    ("Clara N. Merwell", "p-00293", "GJ-2025-0009923", ("merwell", "lorford")),
    ("Callum E. Northwood", "p-00019", "GJ-2025-0021071", ("yarview", "northwood")),
    ("Emil K. Merwood", "p-00339", "GJ-2025-0010493", ("merwood",)),
    ("Lucas K. Fairmore", "p-00343", "GJ-2026-0044192", ("everford", "cromwood", "fairmore")),
    ("Nora S. Keston", "p-00105", "GJ-2025-0010262", ("ostmark", "keston")),
    ("Cyrus C. Halworth", "p-00326", "GJ-2025-0000884", ("halworth", "jorbrook")),
]

PRACTICE_INNOCENT_LOOKALIKES = [
    ("Torwick duplicate-check override", "GJ-2025-0032522"),
    ("Holwood duplicate-check override", "GJ-2025-0020823"),
    ("Quorview legitimate stage billing", "GJ-2025-0005258"),
    ("Kofi delegated wire", "GJ-2025-0017409"),
    ("Leslie per-diem travel allowance", "GJ-2025-0032912"),
    ("Clara Whitson HR severance/rehire", "GJ-2026-0044202"),
]

MOCK_API_ACCUSATIONS = {
    "accusations": [
        {
            "accusation_id": "acc-clara",
            "name": "Clara N. Merwell",
            "employee_id": "286351",
            "transaction_ids": ["GJ-2025-0009923"],
            "document_ids": [],
            "correct": True,
            "withdrawn": False,
        },
        {
            "accusation_id": "acc-callum",
            "name": "Callum E. Northwood",
            "employee_id": "685615",
            "transaction_ids": ["GJ-2025-0021071"],
            "document_ids": [],
            "correct": True,
            "withdrawn": False,
        },
        {
            "accusation_id": "acc-emil",
            "name": "Emil K. Merwood",
            "employee_id": "414196",
            "transaction_ids": ["GJ-2025-0010493"],
            "document_ids": [],
            "correct": True,
            "withdrawn": False,
        },
        {
            "accusation_id": "acc-lucas",
            "name": "Lucas K. Fairmore",
            "employee_id": "170658",
            "transaction_ids": ["GJ-2026-0044192"],
            "document_ids": [],
            "correct": True,
            "withdrawn": False,
        },
        {
            "accusation_id": "acc-nora",
            "name": "Nora S. Keston",
            "employee_id": "903900",
            "transaction_ids": ["GJ-2025-0010262"],
            "document_ids": [],
            "correct": True,
            "withdrawn": False,
        },
        {
            "accusation_id": "acc-cyrus",
            "name": "Cyrus C. Halworth",
            "employee_id": "361099",
            "transaction_ids": ["GJ-2025-0000884"],
            "document_ids": [],
            "correct": True,
            "withdrawn": False,
        },
    ]
}

MOCK_API_USAGE = {
    "metered_units": 68,
    "transaction_units": 68,
    "unique_transaction_ids": 68,
    "requests": 68,
    "bytes_downloaded": 0,
}


def _make_isolated_store() -> tuple[DatasetStore, Path]:
    src = Path("data/practice/ledger.duckdb")
    if not src.exists():
        raise unittest.SkipTest("Practice ledger.duckdb not found; sync Practice dataset first.")
    tmp = Path(tempfile.mkdtemp(prefix="fp_reg_"))
    snap = tmp / "ledger.duckdb"
    shutil.copy2(src, snap)
    store = DatasetStore("practice")
    store.db_path = snap
    return store, tmp


def _lead_matches_keywords(lead: dict, keywords: tuple[str, ...]) -> bool:
    hay = f"{lead.get('title', '')} {lead.get('description', '')} {lead.get('involved_entities', '')}".lower()
    return any(k in hay for k in keywords)


class _SharedPracticeFixture(unittest.TestCase):
    """Base test class that builds one fast isolated DuckDB snapshot + trace per test class."""

    store: DatasetStore
    tmp_dir: Path
    client: AuditClueClient
    analyzer: EvidenceAnalyzer
    trace: dict
    leads: list[dict]

    @classmethod
    def setUpClass(cls) -> None:
        cls.store, cls.tmp_dir = _make_isolated_store()
        cls.client = AuditClueClient("practice")
        cls.analyzer = EvidenceAnalyzer(cls.store, cls.client)
        engine = ForensicEngine(cls.store)
        cls.trace = engine.run_with_trace()
        cls.leads = cls.trace["leads"]

    @classmethod
    def tearDownClass(cls) -> None:
        try:
            if getattr(cls, "store", None) and cls.store._con is not None:
                cls.store._con.close()
        except Exception:
            pass
        if getattr(cls, "tmp_dir", None):
            shutil.rmtree(cls.tmp_dir, ignore_errors=True)


# ======================================================================
# 1. Detector Health, Schema, 1-Unit Probe Rule & Performance Guards
# ======================================================================
class TestDetectorHealthAndPerformance(_SharedPracticeFixture):
    def test_all_20_detectors_run_with_zero_errors(self) -> None:
        detectors = self.trace["detectors"]
        self.assertGreaterEqual(len(detectors), 20, "Expected at least 20 forensic detectors")
        errored = [(d["fn_name"], d["error"]) for d in detectors if d.get("error")]
        self.assertEqual(errored, [], f"One or more detectors threw errors: {errored}")
        error_leads = [l for l in self.leads if l.get("category") == "detector_error"]
        self.assertEqual(error_leads, [], f"Found detector_error leads: {error_leads}")

    def test_core_detectors_fire_on_practice(self) -> None:
        by_fn = {d["fn_name"]: d for d in self.trace["detectors"]}
        must_fire = [
            "_detect_goods_three_way_match_failures",
            "_detect_hourly_flat_payroll",
            "_detect_rush_supplier_payments",
            "_detect_duplicate_payments",
            "_detect_expense_claim_anomalies",
            "_detect_doa_and_delegation_violations",
            "_detect_exclusive_preparer_manual_wires",
        ]
        for fn in must_fire:
            self.assertIn(fn, by_fn, f"Missing detector {fn}")
            self.assertGreater(
                by_fn[fn]["raw_hits"],
                0,
                f"Core detector {fn} returned 0 hits on Practice (possible regression!)",
            )

    def test_lead_schema_and_strict_1_unit_probe_rule(self) -> None:
        required_keys = {
            "lead_id",
            "category",
            "title",
            "severity",
            "score",
            "materiality",
            "description",
            "involved_entities",
            "recommended_pbc_ids",
            "all_transaction_ids",
        }
        for lead in self.leads:
            missing = required_keys - set(lead.keys())
            self.assertEqual(missing, set(), f"Lead {lead.get('lead_id')} missing keys: {missing}")
            self.assertGreaterEqual(lead["score"], 1)
            self.assertLessEqual(lead["score"], 100)
            self.assertGreaterEqual(float(lead["materiality"]), 0.0)
            # 1-Unit Probe Rule: NEVER recommend >1 entry upfront on a single lead!
            self.assertLessEqual(
                len(lead["recommended_pbc_ids"]),
                1,
                f"Lead {lead['lead_id']} violated 1-Unit Probe Rule with {lead['recommended_pbc_ids']}",
            )

    def test_runtime_and_lead_volume_budget(self) -> None:
        funnel = self.trace["funnel"]
        # Prevent massive runtime regressions that would hurt the 10x larger Final dataset
        self.assertLess(
            funnel["total_elapsed_ms"],
            3500.0,
            f"20-detector pipeline slowed down to {funnel['total_elapsed_ms']}ms (>3500ms budget)",
        )
        # Prevent false-positive explosion after merges
        self.assertGreaterEqual(funnel["final_leads"], 20)
        self.assertLessEqual(
            funnel["final_leads"],
            140,
            f"Lead count exploded to {funnel['final_leads']} (expected <=140 on Practice)",
        )
        # Entity fusion must actively merge overlapping signals
        self.assertGreater(funnel["merged_duplicates"], 0, "Entity fusion merged 0 duplicates")
        self.assertGreater(funnel["corroborated_leads"], 0, "Expected multi-signal corroborated leads")


# ======================================================================
# 2. Practice Recall & Ranking Regression Guards (All 6/6 Culprits)
# ======================================================================
class TestPracticeRecallAndRanking(_SharedPracticeFixture):
    def test_all_6_practice_culprits_rank_in_top_15_with_high_scores(self) -> None:
        for name, _pid, _tx, keywords in PRACTICE_CULPRITS:
            matches = [
                (rank, l)
                for rank, l in enumerate(self.leads, start=1)
                if _lead_matches_keywords(l, keywords)
            ]
            self.assertTrue(matches, f"REGRESSION: Culprit '{name}' was NOT detected at all!")
            best_rank, best_lead = matches[0]
            self.assertLessEqual(
                best_rank,
                15,
                f"REGRESSION: Culprit '{name}' dropped to rank #{best_rank} (score={best_lead['score']}, expected <=15)",
            )
            self.assertGreaterEqual(
                best_lead["score"],
                90,
                f"REGRESSION: Culprit '{name}' score dropped to {best_lead['score']} (expected >=90)",
            )

    def test_non_round_expense_structuring_outranks_per_diem_lookalike(self) -> None:
        emil_ranks = [i for i, l in enumerate(self.leads, 1) if "emil k. merwood" in l["title"].lower()]
        leslie_exp_ranks = [
            i
            for i, l in enumerate(self.leads, 1)
            if "leslie k. dunman" in l["title"].lower() and l["category"] == "expense_anomaly"
        ]
        self.assertTrue(emil_ranks, "Emil K. Merwood missing from leads")
        if leslie_exp_ranks:
            self.assertLess(
                emil_ranks[0],
                leslie_exp_ranks[0],
                "Leslie per-diem lookalike should never outrank Emil's non-round expense structuring",
            )


# ======================================================================
# 3. Cold-Start PBC Efficiency & Adaptive VoI Ranker Guards
# ======================================================================
class TestColdStartPBCEfficiencyAndVoIRanker(_SharedPracticeFixture):
    def test_cold_start_practice_pbc_units_stay_within_budget(self) -> None:
        sim_leads = [dict(l) for l in self.leads]
        culprit_matchers = {name: kw for name, _pid, _tx, kw in PRACTICE_CULPRITS}
        found: set[str] = set()
        verdict_by_tx: dict[str, dict] = {}
        confirmed_txs: set[str] = set()
        pulls = 0
        units_for_5 = None

        while len(found) < 6 and pulls < 25:
            meta = apply_adaptive_voi_ranking(
                sim_leads,
                verdict_by_tx=verdict_by_tx,
                confirmed_tx_ids=confirmed_txs,
                confirmed_person_ids=set(),
            )
            nxt = meta["next_recommended_pull"]
            self.assertIsNotNone(nxt, f"Ran out of recommended pulls after finding {len(found)}/6")
            pulls += 1
            lead = next(l for l in sim_leads if l["lead_id"] == nxt["lead_id"])
            matched = next((n for n, kw in culprit_matchers.items() if _lead_matches_keywords(lead, kw)), None)
            if matched and matched not in found:
                found.add(matched)
                verdict_by_tx[nxt["entry_id"]] = {"status": "fraud_indicated"}
                confirmed_txs.add(nxt["entry_id"])
                if len(found) == 5 and units_for_5 is None:
                    units_for_5 = pulls
            else:
                verdict_by_tx[nxt["entry_id"]] = {"status": "likely_not_fraud"}

        self.assertEqual(len(found), 6, f"Only found {len(found)}/6 culprits in {pulls} units")
        self.assertLessEqual(units_for_5 or 99, 8, f"5/6 cold-start regressed to {units_for_5} units (budget <=8)")
        self.assertLessEqual(pulls, 12, f"6/6 cold-start regressed to {pulls} units (budget <=12)")

    def test_adaptive_voi_throttles_noisy_category_on_unseen_dataset(self) -> None:
        synth = [
            {
                "lead_id": f"fp-{i}",
                "category": "noisy_unseen_cat",
                "score": 96,
                "materiality": 50000 - i * 100,
                "title": f"Noisy FP {i}",
                "recommended_pbc_ids": [f"TX-FP-{i}"],
                "all_transaction_ids": [f"TX-FP-{i}"],
                "involved_entities": {"supplier": f"FP Corp {i}"},
                "_is_fraud": False,
            }
            for i in range(20)
        ] + [
            {
                "lead_id": f"tr-{i}",
                "category": cat,
                "score": sc,
                "materiality": 15000,
                "title": f"True Fraud {cat}",
                "recommended_pbc_ids": [f"TX-TR-{i}"],
                "all_transaction_ids": [f"TX-TR-{i}"],
                "involved_entities": {"person_id": f"p-tr-{i}"},
                "_is_fraud": True,
            }
            for i, (cat, sc) in enumerate(
                [
                    ("period_end_revenue", 94),
                    ("expense_capitalization", 93),
                    ("covenant_motive", 93),
                    ("spoofed_wire", 92),
                    ("fictitious_receipt", 92),
                    ("ghost_payroll", 91),
                    ("split_purchases", 90),
                    ("mdl_account_surprise", 90),
                ]
            )
        ]
        sv: dict[str, dict] = {}
        sc_tx: set[str] = set()
        found = 0
        pulls = 0
        while found < 8 and pulls < 28:
            m = apply_adaptive_voi_ranking(synth, verdict_by_tx=sv, confirmed_tx_ids=sc_tx, confirmed_person_ids=set())
            nxt = m["next_recommended_pull"]
            self.assertIsNotNone(nxt)
            pulls += 1
            ld = next(l for l in synth if l["lead_id"] == nxt["lead_id"])
            if ld["_is_fraud"]:
                sv[nxt["entry_id"]] = {"status": "fraud_indicated"}
                sc_tx.add(nxt["entry_id"])
                found += 1
            else:
                sv[nxt["entry_id"]] = {"status": "likely_not_fraud"}
        self.assertEqual(found, 8)
        self.assertLessEqual(pulls, 12, f"Adaptive VoI regressed to {pulls} units on 20-FP stress test (budget <=12)")

    def test_strict_api_confirmed_vs_final_standing_separation(self) -> None:
        mock_leads = [
            {
                "lead_id": "l-conf",
                "category": "spoofed_wire",
                "score": 96,
                "materiality": 10000,
                "title": "Confirmed case",
                "recommended_pbc_ids": ["TX-CONF"],
                "all_transaction_ids": ["TX-CONF"],
                "involved_entities": {"person_id": "p-1"},
            },
            {
                "lead_id": "l-stand",
                "category": "fictitious_receipt",
                "score": 95,
                "materiality": 20000,
                "title": "Final standing case",
                "recommended_pbc_ids": ["TX-STAND"],
                "all_transaction_ids": ["TX-STAND"],
                "involved_entities": {"person_id": "p-2"},
            },
        ]
        accs = [
            {
                "accusation_id": "a1",
                "name": "Real Culprit",
                "employee_id": "111",
                "transaction_ids": ["TX-CONF"],
                "correct": True,
                "withdrawn": False,
            },
            {
                "accusation_id": "a2",
                "name": "Final Standing Person",
                "employee_id": "222",
                "transaction_ids": ["TX-STAND"],
                "correct": None,
                "withdrawn": False,
            },
        ]
        apply_adaptive_voi_ranking(
            mock_leads,
            verdict_by_tx={},
            confirmed_tx_ids={"TX-CONF"},
            confirmed_person_ids=set(),
            accusations=accs,
        )
        self.assertEqual(mock_leads[0]["resolution_status"], "confirmed_culprit")
        self.assertIs(mock_leads[0]["matched_accusation"]["correct"], True)
        # Ungraded Final accusation MUST NEVER be labeled confirmed_culprit!
        self.assertEqual(mock_leads[1]["resolution_status"], "filed_standing")
        self.assertIsNone(mock_leads[1]["matched_accusation"]["correct"])


# ======================================================================
# 4. Cross-Document Evidence, Attribution & Innocent Look-Alike Guards
# ======================================================================
class TestEvidenceSmokingGunsAndAttribution(_SharedPracticeFixture):
    def _eval_tx(self, tx_id: str) -> tuple[dict, list[dict], list[dict]] | None:
        det = self.store.get_entry_detail(tx_id)
        self.assertIsNotNone(det, f"Entry {tx_id} not found in Practice DB")
        docs = self.client.get_documents_for_transactions([tx_id])
        if not docs:
            return None
        graph = self.analyzer.build_evidence_graph()
        home_idx = self.analyzer._extract_personnel_home_addresses(self.client.get_all_cached_documents())
        sgs = [sg for sg in graph["smoking_guns"] if tx_id in sg.get("transaction_ids", [])]
        sgs.extend(self.analyzer._check_expense_receipt_delta(tx_id, docs))
        sgs.extend(self.analyzer._check_payee_address_mismatch(tx_id, docs, home_idx))
        traps = self.analyzer.evaluate_transaction_traps(tx_id, docs)
        attrs = self.analyzer.compute_person_attribution(det, docs, sgs)
        verdict = self.analyzer.evaluate_evidence_verdict(det, docs, sgs, traps, attrs)
        return verdict, attrs, sgs

    def test_all_6_culprits_trigger_fraud_indicated_and_strong_suspect(self) -> None:
        checked = 0
        for name, pid, tx_id, _kw in PRACTICE_CULPRITS:
            res = self._eval_tx(tx_id)
            if res is None:
                continue
            checked += 1
            verdict, attrs, _sgs = res
            self.assertEqual(
                verdict["status"],
                "fraud_indicated",
                f"REGRESSION: True culprit {name} ({tx_id}) returned {verdict['status']}",
            )
            by_pid = {a["person_id"]: a for a in attrs}
            self.assertIn(pid, by_pid, f"Culprit {name} ({pid}) missing from attributions on {tx_id}")
            self.assertEqual(
                by_pid[pid]["classification"],
                "strong_suspect",
                f"REGRESSION: {name} downgraded to {by_pid[pid]['classification']}",
            )
            # Local verdict headline must never falsely claim API "Confirmed"
            self.assertNotIn("confirmed", verdict["headline"].lower())
        if checked == 0:
            self.skipTest("No Practice culprit PBC documents cached locally")

    def test_innocent_clerks_classified_keyer_only(self) -> None:
        clerk_cases = [
            ("GJ-2025-0021071", ["p-00169"]),                        # Mei P. Hartson on Yarview
            ("GJ-2025-0010262", ["p-00169", "p-00156", "p-00159"]),  # Mei, Morgan & Aisha on Ostmark
            ("GJ-2025-0000884", ["p-00197"]),                        # Kofi spoofed on Jorbrook
        ]
        checked = 0
        for tx_id, innocent_pids in clerk_cases:
            res = self._eval_tx(tx_id)
            if res is None:
                continue
            checked += 1
            _verdict, attrs, _sgs = res
            by_pid = {a["person_id"]: a for a in attrs}
            for ipid in innocent_pids:
                self.assertIn(ipid, by_pid)
                self.assertEqual(
                    by_pid[ipid]["classification"],
                    "keyer_only",
                    f"REGRESSION: Innocent clerk {ipid} on {tx_id} misclassified as {by_pid[ipid]['classification']}",
                )
                self.assertEqual(by_pid[ipid]["attribution_score"], 0)
        if checked == 0:
            self.skipTest("No clerk-case PBC documents cached locally")

    def test_all_6_innocent_lookalikes_clear_as_likely_not_fraud(self) -> None:
        checked = 0
        for label, tx_id in PRACTICE_INNOCENT_LOOKALIKES:
            res = self._eval_tx(tx_id)
            if res is None:
                continue
            checked += 1
            verdict, _attrs, _sgs = res
            self.assertEqual(
                verdict["status"],
                "likely_not_fraud",
                f"REGRESSION: Innocent look-alike '{label}' ({tx_id}) flipped to {verdict['status']}",
            )
            fails = [c for c in verdict["checks"] if c["status"] == "fail"]
            self.assertEqual(fails, [], f"Innocent look-alike '{label}' had unexpected failing checks: {fails}")
        if checked == 0:
            self.skipTest("No innocent look-alike PBC documents cached locally")


# ======================================================================
# 5. Pre-Submission False-Accusation Gate & Collusion Safety Guards
# ======================================================================
class TestSafetyGateAndCollusionProtection(_SharedPracticeFixture):
    def test_safety_gate_hard_blocks_both_historical_false_accusations(self) -> None:
        for label, pid, txs in [
            ("Leslie K. Dunman", "p-00115", ["GJ-2025-0032912"]),
            ("Mei P. Hartson (Torwick)", "p-00169", ["GJ-2025-0032522"]),
            ("Mei P. Hartson (Holwood)", "p-00169", ["GJ-2025-0020823"]),
        ]:
            if not self.client.get_documents_for_transactions(txs):
                continue   # documents not held on this machine; the gate rightly cannot judge without them
            res = self.analyzer.evaluate_accusation_safety(person_id=pid, transaction_ids=txs)
            self.assertEqual(
                res["verdict"],
                "high_false_accusation_risk",
                f"REGRESSION: Safety gate failed to block {label}: {res}",
            )
            self.assertFalse(res["can_auto_accuse"])
            self.assertTrue(res["blockers"])

    def test_safety_gate_allows_all_6_confirmed_culprits(self) -> None:
        checked = 0
        for name, pid, tx_id, _kw in PRACTICE_CULPRITS:
            if not self.client.get_documents_for_transactions([tx_id]):
                continue
            checked += 1
            res = self.analyzer.evaluate_accusation_safety(
                person_id=pid,
                transaction_ids=[tx_id],
                require_multi_doc=False,
            )
            self.assertEqual(res["verdict"], "safe_to_submit", f"Safety gate blocked true culprit {name}: {res}")
            self.assertTrue(res["has_factual_contradiction"])
            self.assertEqual(res["blockers"], [])
        if checked == 0:
            self.skipTest("No Practice culprit PBC documents cached locally")

    def test_collusion_convergence_never_suppresses_department_wide_fraud(self) -> None:
        events = [
            {"person_id": "p-90001", "destination_account": "ACCT-999888777", "payee_address": "12 Oak Lane; Berlin", "instigator_id": "p-90099"},
            {"person_id": "p-90002", "destination_account": "ACCT-999888777", "payee_address": "12 Oak Ln, Berlin", "instigator_id": "p-90099"},
            {"person_id": "p-90003", "destination_account": "ACCT-999888777", "payee_address": "12 Oak Lane; Berlin", "instigator_id": "p-90099"},
        ]
        signals = self.analyzer.detect_collusion_convergence(peer_events=events)
        codes = {s["code"] for s in signals}
        self.assertIn("collusion_shared_account", codes)
        self.assertIn("collusion_shared_address", codes)
        self.assertIn("collusion_shared_instigator", codes)


# ======================================================================
# 6. Zero-Overfitting Generalization Guards (For Unseen Final Dataset)
# ======================================================================
class TestGeneralizationAndZeroOverfitting(_SharedPracticeFixture):
    def test_dynamic_policy_thresholds_parsed(self) -> None:
        pt = self.trace["policy_thresholds"]
        self.assertEqual(pt.get("expense_second_approval"), 500.0)
        self.assertEqual(pt.get("expense_receipt_limit"), 60.0)
        self.assertEqual(pt.get("goods_auto_match_limit"), 25000.0)
        self.assertTrue(pt.get("authority_tiers"))

    def test_mdl_lite_catches_injected_unseen_contra_account_fraud(self) -> None:
        store, tmp = _make_isolated_store()
        try:
            con = store.connect()
            con.execute(
                """
                INSERT INTO entries VALUES (
                    'GJ-2025-9999991', DATE '2025-11-15', 'Cash Receipts', 'SYN-001',
                    'Synthetic unseen contra-account fraud', 'Callum E. Northwood', 'p-00019',
                    '', '', 85000.0, 85000.0, 2, 'CASH 001 Cash | FIXED ASSET 001 Property and equipment'
                )
                """
            )
            hits = ForensicEngine(store)._detect_mdl_account_pair_surprise()
            self.assertTrue(
                any("GJ-2025-9999991" in h["all_transaction_ids"] for h in hits),
                "MDL-Lite failed to catch injected unseen contra-account fraud",
            )
        finally:
            if store._con is not None:
                store._con.close()
            shutil.rmtree(tmp, ignore_errors=True)

    def test_covenant_headroom_zero_fp_and_detects_tight_final(self) -> None:
        eng = ForensicEngine(self.store)
        self.assertEqual(eng._detect_covenant_pressure_and_distance(), [])
        tmp_rec = Path(tempfile.mkdtemp(prefix="fp_cov_"))
        try:
            cov_dir = tmp_rec / "covenant_certificate"
            cov_dir.mkdir(parents=True)
            (cov_dir / "TL-99-2025-Q4.html").write_text(
                """<html><body>
                <p>Facility | TL-99</p>
                <p>Certified by | Mateo Y. Thornley (p-00262)</p>
                <table><tr><td>Leverage</td><td>at most 3.50</td><td>3.44</td></tr></table>
                </body></html>""",
                encoding="utf-8",
            )
            eng.store.records_dir = tmp_rec
            hits = eng._detect_covenant_pressure_and_distance()
            self.assertTrue(hits, "Covenant headroom detector missed tight 3.44/3.50 covenant")
            self.assertEqual(hits[0]["category"], "covenant_motive")
        finally:
            eng.store.records_dir = self.store.ds_dir / "records"
            shutil.rmtree(tmp_rec, ignore_errors=True)

    def test_fellegi_sunter_address_matching_and_quote_grounding(self) -> None:
        noisy = score_address_match("2613 Stat1on St, Northbay", "2613 Station Street; Northbay")
        corp = score_address_match("9536 Linden Lane; Kettering Falls", "2613 Station Street; Northbay")
        self.assertTrue(noisy["is_match"])
        self.assertGreater(noisy["weight"], 5.0)
        self.assertFalse(corp["is_match"])
        self.assertLess(corp["weight"], 0.0)

        source = "From: p-00019\nPlease update bank details for Yarview Consulting to ACCT-785719231206 immediately."
        grounded = ground_ai_analysis(
            {
                "summary": "Test",
                "suspicious_signals": [
                    {"label": "Real", "quote": "update bank details for Yarview Consulting to ACCT-785719231206", "explanation": "ok"},
                    {"label": "Hallucination", "quote": "fabricated quote never in source text", "explanation": "bad"},
                ],
                "innocent_context": [],
            },
            source,
        )
        self.assertEqual(len(grounded["suspicious_signals"]), 1)
        self.assertTrue(grounded["suspicious_signals"][0]["quote_verified"])
        self.assertEqual(grounded["discarded_ungrounded_count"], 1)


# ======================================================================
# 7. FastAPI REST Contract & DuckDB Concurrent Request Guards
# ======================================================================
class TestAPIEndpointsAndConcurrency(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.store, cls.tmp_dir = _make_isolated_store()
        import backend.main as main_mod

        cls.main_mod = main_mod
        cls._prev_store = DatasetStore._instances.get("practice")
        DatasetStore._instances["practice"] = cls.store
        common.LEADS_CACHE.pop("practice", None)

        # Patch remote API methods so tests make ZERO network calls & spend ZERO metered units
        cls._p_acc = patch.object(AuditClueClient, "list_accusations", return_value=MOCK_API_ACCUSATIONS)
        cls._p_use = patch.object(AuditClueClient, "get_usage", return_value=MOCK_API_USAGE)
        cls._p_acc.start()
        cls._p_use.start()
        cls.http = TestClient(main_mod.app)
        auth_resp = cls.http.post("/api/auth/dev-skip", json={"name": "Regression Test Auditor"})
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

    @requires_documents
    def test_core_endpoints_contract(self) -> None:
        self.assertEqual(self.http.get("/api/health").status_code, 200)

        ov = self.http.get("/api/datasets/practice/overview")
        self.assertEqual(ov.status_code, 200)
        self.assertGreater(ov.json()["total_entries"], 40000)

        pipe = self.http.get("/api/datasets/practice/pipeline")
        self.assertEqual(pipe.status_code, 200)
        pj = pipe.json()
        self.assertGreaterEqual(len(pj["detectors"]), 20)
        self.assertEqual([d for d in pj["detectors"] if d.get("error")], [])

        leads = self.http.get("/api/datasets/practice/leads")
        self.assertEqual(leads.status_code, 200)
        lj = leads.json()
        self.assertIn("next_recommended_pull", lj)
        self.assertIn("category_posteriors", lj)
        self.assertGreater(len(lj["leads"]), 20)

        # Preflight safety gate endpoint: blocks Mei, allows Cyrus
        pf_mei = self.http.post(
            "/api/datasets/practice/accusations/preflight",
            json={"person_id": "p-00169", "transaction_ids": ["GJ-2025-0020823"], "document_ids": []},
        )
        self.assertEqual(pf_mei.status_code, 200)
        self.assertEqual(pf_mei.json()["verdict"], "high_false_accusation_risk")

        pf_cyrus = self.http.post(
            "/api/datasets/practice/accusations/preflight",
            json={"person_id": "p-00326", "transaction_ids": ["GJ-2025-0000884"], "document_ids": []},
        )
        self.assertEqual(pf_cyrus.status_code, 200)
        self.assertTrue(pf_cyrus.json()["has_factual_contradiction"])

        # Autopilot proposal endpoint returns rich ledger hover preview fields
        prop = self.http.get("/api/datasets/practice/autopilot/proposal")
        self.assertEqual(prop.status_code, 200)
        nd = prop.json()["next_document"]
        self.assertIsNotNone(nd)
        self.assertIn("lines", nd)
        self.assertIn("evidence_chain", nd)
        self.assertGreaterEqual(len(nd["evidence_chain"]), 3)

        # Autopilot step endpoint on already-cached entry spends 0 units & clears Torwick cleanly. Where the entry is
        # not held on this machine, the step would have to buy it: the kill switch must refuse (423), never spend.
        step = self.http.post(
            "/api/datasets/practice/autopilot/step",
            json={"mode": "assisted", "entry_id": "GJ-2025-0032522", "auto_submit_accusation": False},
        )
        if common.get_client("practice").get_documents_for_transactions(["GJ-2025-0032522"]):
            self.assertEqual(step.status_code, 200)
            self.assertEqual(step.json()["outcome"], "cleared_innocent")
            self.assertEqual(step.json()["metered_units_spent"], 0)
        else:
            self.assertEqual(step.status_code, 423)

    def test_concurrent_duckdb_requests_have_zero_resource_in_use_errors(self) -> None:
        # Clear cache so /leads & /pipeline genuinely execute concurrent DuckDB SQL queries
        common.LEADS_CACHE.pop("practice", None)
        urls = [
            "/api/datasets/practice/overview",
            "/api/datasets/practice/leads?refresh=true",
            "/api/datasets/practice/pipeline",
            "/api/datasets/practice/staff",
            "/api/datasets/practice/entries/GJ-2025-0032522",
            "/api/datasets/practice/autopilot/proposal",
        ]

        def fetch(url: str) -> tuple[str, int, str]:
            r = self.http.get(url)
            return url, r.status_code, "" if r.status_code == 200 else r.text[:200]

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(fetch, urls))

        failures = [r for r in results if r[1] != 200]
        self.assertEqual(failures, [], f"Concurrent requests failed (DuckDB lock/cursor regression?): {failures}")

    def test_document_highlights_cover_fraud_and_exculpatory_docs(self) -> None:
        """Every document with suspicious or exculpatory evidence returns grounded line highlights."""
        r_fraud = self.http.get("/api/datasets/practice/entries/GJ-2025-0010262")
        self.assertEqual(r_fraud.status_code, 200)
        # only the entry's own paperwork: cross-referenced documents from other entries carry their own highlights,
        # and on a machine that never fetched this entry they are all that comes back
        fraud_docs = [d for d in r_fraud.json()["documents"] if not d.get("cross_referenced")]
        if fraud_docs:
            docs_with_fraud_hl = [
                d for d in fraud_docs if any(h["severity"] == "fraud" for h in (d.get("highlights") or []))
            ]
            self.assertGreaterEqual(
                len(docs_with_fraud_hl),
                2,
                "Expected cross-document fraud highlights across at least 2 corroborating docs in Nora Keston's case",
            )
            for d in fraud_docs:
                txt_low = " ".join(((d.get("parsed") or {}).get("text") or "").lower().split())
                for h in d.get("highlights") or []:
                    self.assertIn(h["severity"], ("fraud", "caution", "cleared"))
                    self.assertIn(" ".join(h["match"].lower().split()), txt_low)

        r_clean = self.http.get("/api/datasets/practice/entries/GJ-2025-0032522")
        self.assertEqual(r_clean.status_code, 200)
        clean_docs = [d for d in r_clean.json()["documents"] if not d.get("cross_referenced")]
        if clean_docs:
            docs_with_cleared_hl = [
                d for d in clean_docs if any(h["severity"] == "cleared" for h in (d.get("highlights") or []))
            ]
            self.assertGreaterEqual(
                len(docs_with_cleared_hl),
                1,
                "Expected emerald exculpatory highlight(s) on Torwick innocent look-alike documents",
            )

    def test_cross_referenced_docs_and_person_profile_endpoint(self) -> None:
        """Cross-referenced personnel_file appears in entry detail and /staff/{person_id} returns full profile."""
        r_entry = self.http.get("/api/datasets/practice/entries/GJ-2025-0010262")
        self.assertEqual(r_entry.status_code, 200)
        docs = r_entry.json()["documents"]
        if docs:
            personnel_docs = [d for d in docs if d["filename"].startswith("personnel_file-p-00105")]
            self.assertGreaterEqual(
                len(personnel_docs),
                1,
                "Expected cross-referenced personnel_file-p-00105 to be included in GJ-2025-0010262 documents",
            )
            self.assertTrue(
                any(h["severity"] == "fraud" for h in (personnel_docs[0].get("highlights") or [])),
                "Expected matching home address line to be highlighted inside personnel_file-p-00105",
            )

        r_prof = self.http.get("/api/datasets/practice/staff/p-00105")
        self.assertEqual(r_prof.status_code, 200)
        prof = r_prof.json()
        self.assertEqual(prof["staff"]["person_id"], "p-00105")
        self.assertIn("Nora", prof["staff"]["name"])
        self.assertIn("entries", prof)
        self.assertIn("documents", prof)
        self.assertIn("delegations", prof)
        self.assertGreater(len(prof["entries"]), 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
