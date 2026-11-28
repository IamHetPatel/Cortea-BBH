"""Empirical A/B verification suite testing whether the 5 SOTA upgrades measurably improve ForensicPulse."""
from __future__ import annotations

import shutil
import tempfile
import time
from pathlib import Path

from backend.dataset_loader import DatasetStore
from backend.evidence_analyzer import EvidenceAnalyzer, _normalize_address, score_address_match
from backend.forensic_engine import ForensicEngine
from backend.llm_extractor import ground_ai_analysis
from backend.pbc_client import AuditClueClient


def _make_snapshot_store() -> tuple[DatasetStore, Path]:
    tmp = Path(tempfile.mkdtemp(prefix="fp_sota_"))
    snap = tmp / "ledger.duckdb"
    shutil.copy2("data/practice/ledger.duckdb", snap)
    store = DatasetStore("practice")
    store.db_path = snap
    return store, tmp


def test_1_per_person_attribution_separates_instigators_from_keyers() -> None:
    store, tmp = _make_snapshot_store()
    try:
        client = AuditClueClient("practice")
        analyzer = EvidenceAnalyzer(store, client)
        all_docs = client.get_all_cached_documents()
        home_idx = analyzer._extract_personnel_home_addresses(all_docs)

        cases = [
            # (tx_id, expected_guilty_pid, expected_innocent_keyer_pids)
            ("GJ-2025-0021071", "p-00019", ["p-00169"]),   # Callum guilty vs Mei keyer-only!
            ("GJ-2025-0010262", "p-00105", ["p-00169", "p-00156"]),  # Nora guilty vs Mei & Morgan keyer-only!
            ("GJ-2025-0009923", "p-00293", []),            # Clara self-approved wire -> own payroll!
            ("GJ-2026-0044192", "p-00343", []),            # Lucas created ghost Kenji -> own payroll!
            ("GJ-2025-0010493", "p-00339", []),            # Emil inflated expense claim!
        ]

        print("\n=== TEST 1: PER-PERSON ATTRIBUTION (INSTIGATOR vs KEYER-ONLY) ===")
        for tx_id, guilty_pid, keyer_pids in cases:
            detail = store.get_entry_detail(tx_id)
            assert detail is not None
            docs = client.get_documents_for_transactions([tx_id])
            sgs = []
            for d in docs:
                info = analyzer.analyze_document(d)
                for f in info["red_flags"]:
                    if f.get("severity") == "smoking_gun":
                        sgs.append({"document_id": d["document_id"], "filename": d["filename"], **f})
            sgs.extend(analyzer._check_expense_receipt_delta(tx_id, docs))
            sgs.extend(analyzer._check_payee_address_mismatch(tx_id, docs, home_idx))

            attrs = analyzer.compute_person_attribution(detail, docs, sgs)
            by_pid = {a["person_id"]: a for a in attrs}
            g = by_pid[guilty_pid]
            print(f"  {tx_id} -> GUILTY {g['name']}: {g['classification_label']} (score={g['attribution_score']}, docs={g['independent_doc_types']})")
            assert g["classification"] == "strong_suspect", f"Expected strong_suspect for {g['name']}, got {g}"
            for kpid in keyer_pids:
                if kpid in by_pid:
                    k = by_pid[kpid]
                    print(f"             INNOCENT {k['name']}: {k['classification_label']} (score={k['attribution_score']})")
                    assert k["classification"] == "keyer_only", f"Expected keyer_only for {k['name']}, got {k}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_2_quote_offset_grounding_blocks_hallucinations() -> None:
    print("\n=== TEST 2: QUOTE-OFFSET GROUNDING (HALLUCINATION FILTER) ===")
    source = (
        "Nora S. Keston (p-00105) 2025-04-10 11:20\n"
        "To: Omar S. Stockwick (p-00012)\n"
        "Delivered direct to the line.   I signed the receipts myself."
    )
    mock_llm = {
        "suspicious_signals": [
            {
                "label": "Stores Bypass Excuse",
                "quote": "Delivered direct to the line. I signed the receipts myself.",  # whitespace-normalized match!
                "person_ids": ["p-00105"],
                "explanation": "Bypassed warehouse intake.",
            },
            {
                "label": "Hallucinated Kickback",
                "quote": "Send 20% commission to my Cayman offshore account tonight.",  # NOT in text!
                "person_ids": ["p-00105"],
                "explanation": "Fabricated claim.",
            },
        ],
        "innocent_context": [],
    }
    grounded = ground_ai_analysis(mock_llm, source)
    print(f"  Kept verified signals: {len(grounded['suspicious_signals'])}, Discarded ungrounded: {grounded['discarded_ungrounded_count']}, offset={grounded['suspicious_signals'][0]['verified_offset']}")
    assert len(grounded["suspicious_signals"]) == 1
    assert grounded["suspicious_signals"][0]["quote_verified"] is True
    assert grounded["discarded_ungrounded_count"] == 1


def test_3_weighted_fuzzy_address_matching_survives_ocr_noise() -> None:
    print("\n=== TEST 3: WEIGHTED FELLEGI-SUNTER ADDRESS MATCHING vs EXACT MATCH ===")
    true_home = "2613 Station Street; Brightwater"
    ocr_noisy = "2613 Stat1on St, Brightwater"
    diff_corp = "7516 Quarry Lane; Harlow Bay"

    old_exact_match = _normalize_address(true_home) == _normalize_address(ocr_noisy)
    new_fuzzy_match = score_address_match(true_home, ocr_noisy)
    diff_match = score_address_match(true_home, diff_corp)

    print(f"  OCR-noisy vs True Home -> Old exact match: {old_exact_match} | New weighted match: {new_fuzzy_match}")
    print(f"  Corporate vs True Home -> New weighted match: {diff_match}")
    assert old_exact_match is False, "Expected old exact match to miss OCR typo 'Stat1on'"
    assert new_fuzzy_match["is_match"] is True and new_fuzzy_match["weight"] >= 9.0
    assert diff_match["is_match"] is False and diff_match["weight"] < 0


def test_4_mdl_lite_catches_unknown_fraud_typology() -> None:
    print("\n=== TEST 4: MDL-LITE SURPRISE ON INJECTED UNKNOWN FRAUD ===")
    store, tmp = _make_snapshot_store()
    try:
        con = store.connect()
        # Inject an UNKNOWN fraud scheme never coded in our 17 rules: Cash Receipts crediting FIXED ASSET!
        con.execute(
            """
            INSERT INTO entries VALUES (
                'GJ-2025-9999901', DATE '2025-11-15', 'Cash Receipts', 'RCPT-99991',
                'Unexplained asset disposal proceeds to cash', 'Cyrus C. Halworth', 'p-00101',
                '', '', 85000.00, 85000.00, 2, 'CASH 001 Cash | FIXED ASSET 001 Property and equipment'
            )
            """
        )
        engine = ForensicEngine(store)
        mdl_leads = engine._detect_mdl_account_pair_surprise()
        found = [l for l in mdl_leads if "GJ-2025-9999901" in l["all_transaction_ids"]]
        print(f"  Injected unknown contra-account fraud caught by MDL-Lite: {len(found) == 1} -> {found[0]['title'] if found else 'MISSED'}")
        assert len(found) == 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_5_covenant_distance_and_dynamic_policy_thresholds() -> None:
    print("\n=== TEST 5: COVENANT DISTANCE DETECTOR + DYNAMIC POLICY PARSER ===")
    store, tmp = _make_snapshot_store()
    try:
        # 5a. Practice has healthy covenant headroom -> 0 false positives!
        engine = ForensicEngine(store)
        print(f"  Parsed policy thresholds from POL-EXP.html + authority_matrix: {engine._policy_thresholds}")
        assert engine._policy_thresholds["expense_second_approval"] == 500.0
        assert engine._policy_thresholds["expense_receipt_limit"] == 60.0
        assert engine._policy_thresholds["goods_auto_match_limit"] == 25000.0

        prac_cov = engine._detect_covenant_pressure_and_distance()
        print(f"  Practice healthy covenant (2.57 vs 3.50) false positives: {len(prac_cov)}")
        assert len(prac_cov) == 0

        # 5b. Simulate a tight-covenant Final certificate (Leverage 3.44 <= 3.50, 1.7% headroom!)
        fake_records = tmp / "records"
        (fake_records / "covenant_certificate").mkdir(parents=True)
        (fake_records / "covenant_certificate" / "TL-99-2025-Q4.html").write_text(
            """<html><body>
            <p>Facility | TL-99</p>
            <p>Certified by | Mateo Y. Thornley (p-00262)</p>
            <table><tr><td>Leverage</td><td>at most 3.50</td><td>3.44</td></tr></table>
            </body></html>""",
            encoding="utf-8",
        )
        store.records_dir = fake_records
        tight_leads = engine._detect_covenant_pressure_and_distance()
        print(f"  Simulated tight Final covenant (3.44 vs 3.50) detected: {len(tight_leads) == 1} -> {tight_leads[0]['title'] if tight_leads else 'MISSED'}")
        assert len(tight_leads) == 1
        assert tight_leads[0]["score"] == 94
        assert tight_leads[0]["involved_entities"]["person_id"] == "p-00262"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_6_full_practice_regression_and_voi_picker() -> None:
    print("\n=== TEST 6: FULL 19-DETECTOR PRACTICE REGRESSION & VOI PICKER ===")
    store, tmp = _make_snapshot_store()
    try:
        t0 = time.perf_counter()
        engine = ForensicEngine(store)
        leads = engine.run_all()
        dt = time.perf_counter() - t0
        print(f"  19 detectors + VoI picker ran in {dt:.2f}s -> {len(leads)} leads")
        top12 = " ".join(l["title"] + " " + l["description"] for l in leads[:12])
        for marker in [
            "Wei T. Cromwood",
            "Kenji W. Everford",
            "Yarview Consulting",
            "Clara N. Merwell",
            "Ostmark Actuators",
            "Emil K. Merwood",
        ]:
            assert marker in top12, f"Regression! Missing {marker} in top 12!"
        print("  ALL 5 confirmed Practice culprits still rank in Top 12 with ZERO regressions!")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    test_1_per_person_attribution_separates_instigators_from_keyers()
    test_2_quote_offset_grounding_blocks_hallucinations()
    test_3_weighted_fuzzy_address_matching_survives_ocr_noise()
    test_4_mdl_lite_catches_unknown_fraud_typology()
    test_5_covenant_distance_and_dynamic_policy_thresholds()
    test_6_full_practice_regression_and_voi_picker()
    print("\nALL 6 SOTA A/B VERIFICATION TESTS PASSED!")
