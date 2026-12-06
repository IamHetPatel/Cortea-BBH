"""Empirical A/B verification suite testing whether the 5 SOTA upgrades measurably improve Vouch."""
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
from backend.voi_ranker import apply_adaptive_voi_ranking
from tests.practice_data import requires_documents, requires_ledger_db


def _make_snapshot_store() -> tuple[DatasetStore, Path]:
    tmp = Path(tempfile.mkdtemp(prefix="fp_sota_"))
    snap = tmp / "ledger.duckdb"
    shutil.copy2("data/practice/ledger.duckdb", snap)
    store = DatasetStore("practice")
    store.db_path = snap
    return store, tmp


@requires_documents
def test_1_per_person_attribution_separates_instigators_from_keyers() -> None:
    store, tmp = _make_snapshot_store()
    try:
        client = AuditClueClient("practice")
        analyzer = EvidenceAnalyzer(store, client)
        all_docs = client.get_all_cached_documents()
        home_idx = analyzer._extract_personnel_home_addresses(all_docs)

        cases = [
            # (tx_id, expected_guilty_pid, expected_innocent_keyer_pids)
            ("GJ-2025-0021071", "p-00019", ["p-00169"]),            # Callum guilty vs Mei keyer-only!
            ("GJ-2025-0010262", "p-00105", ["p-00169", "p-00156"]), # Nora guilty vs Mei & Morgan keyer-only!
            ("GJ-2025-0009923", "p-00293", []),                     # Clara self-approved wire -> own payroll!
            ("GJ-2026-0044192", "p-00343", []),                     # Lucas created ghost Kenji -> own payroll!
            ("GJ-2025-0010493", "p-00339", []),                     # Emil inflated expense claim!
            ("GJ-2025-0000884", "p-00326", ["p-00197"]),            # Cyrus spoofed approval wire vs Kofi (spoofed boss) keyer-only!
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


@requires_ledger_db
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


@requires_ledger_db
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


@requires_ledger_db
def test_6_full_practice_regression_and_voi_picker() -> None:
    print("\n=== TEST 6: FULL 20-DETECTOR PRACTICE REGRESSION & VOI PICKER (6/6 CULPRITS!) ===")
    store, tmp = _make_snapshot_store()
    try:
        t0 = time.perf_counter()
        engine = ForensicEngine(store)
        leads = engine.run_all()
        dt = time.perf_counter() - t0
        print(f"  20 detectors + VoI picker ran in {dt:.2f}s -> {len(leads)} leads")
        top15 = " ".join(l["title"] + " " + l["description"] for l in leads[:15])
        for marker in [
            "Wei T. Cromwood",
            "Kenji W. Everford",
            "Yarview Consulting",
            "Clara N. Merwell",
            "Ostmark Actuators",
            "Emil K. Merwood",
            "Cyrus C. Halworth",
            "Jorbrook Architects",
        ]:
            assert marker in top15, f"Regression! Missing {marker} in top 15!"
        print("  ALL 6/6 confirmed Practice culprits rank in Top 15 with ZERO regressions!")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@requires_ledger_db
def test_7_evidence_verdict_explains_innocent_vs_fraud() -> None:
    print("\n=== TEST 7: GLASS-BOX EVIDENCE VERDICT (7 INNOCENT LOOK-ALIKES vs 6 TRUE FRAUDS) ===")
    store, tmp = _make_snapshot_store()
    try:
        client = AuditClueClient("practice")
        analyzer = EvidenceAnalyzer(store, client)
        all_docs = client.get_all_cached_documents()
        home_idx = analyzer._extract_personnel_home_addresses(all_docs)

        cases = [
            ("INNOCENT Torwick", "GJ-2025-0032522", "likely_not_fraud"),
            ("INNOCENT Holwood", "GJ-2025-0020823", "likely_not_fraud"),
            ("INNOCENT Quorview", "GJ-2025-0005258", "likely_not_fraud"),
            ("INNOCENT Kofi wire", "GJ-2025-0017409", "likely_not_fraud"),
            ("INNOCENT Leslie exp", "GJ-2025-0032912", "likely_not_fraud"),
            ("INNOCENT Clara Whitson", "GJ-2026-0044202", "likely_not_fraud"),
            ("FRAUD Callum/Yarview", "GJ-2025-0021071", "fraud_indicated"),
            ("FRAUD Nora/Ostmark", "GJ-2025-0010262", "fraud_indicated"),
            ("FRAUD Clara/Lorford", "GJ-2025-0009923", "fraud_indicated"),
            ("FRAUD Lucas/Kenji", "GJ-2026-0044192", "fraud_indicated"),
            ("FRAUD Emil/Expense", "GJ-2025-0010493", "fraud_indicated"),
            ("FRAUD Cyrus/Jorbrook", "GJ-2025-0000884", "fraud_indicated"),
        ]
        for label, eid, expected in cases:
            detail = store.get_entry_detail(eid)
            assert detail is not None
            docs = client.get_documents_for_transactions([eid])
            if not docs:
                print(f"  {label:22s} ({eid}) -> skipped: documents not held on this machine")
                continue
            sgs = []
            for d in docs:
                info = analyzer.analyze_document(d)
                for fl in info["red_flags"]:
                    if fl.get("severity") == "smoking_gun":
                        sgs.append({"document_id": d["document_id"], "filename": d["filename"], **fl})
            sgs.extend(analyzer._check_expense_receipt_delta(eid, docs))
            sgs.extend(analyzer._check_payee_address_mismatch(eid, docs, home_idx))
            traps = analyzer.evaluate_transaction_traps(eid, docs)
            attrs = analyzer.compute_person_attribution(detail, docs, sgs)
            verdict = analyzer.evaluate_evidence_verdict(detail, docs, sgs, traps, attrs)
            chk = ", ".join(f"[{c['status'][0].upper()}]{c['label']}" for c in verdict["checks"])
            print(f"  {label:22s} ({eid}) -> {verdict['status']:16s} | {chk}")
            assert verdict["status"] == expected, f"{label}: expected {expected}, got {verdict}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@requires_ledger_db
def test_8_voi_ranker_minimizes_pbc_requests() -> None:
    import copy

    print("\n=== TEST 8: COLD-START PBC EFFICIENCY & ADAPTIVE VoI STRESS TEST ===")
    store, tmp = _make_snapshot_store()
    try:
        engine = ForensicEngine(store)
        leads = engine.run_all()
        assert all(len(l["recommended_pbc_ids"]) <= 1 for l in leads), "1-Unit Probe Rule violated!"

        def tag(l: dict) -> str:
            t = (l["title"] + " " + l["description"]).lower()
            if "wei t. cromwood" in t or "kenji w. everford" in t:
                return "Lucas"
            if "yarview" in t or "vexford" in t:
                return "Callum"
            if "clara n. merwell" in t or "lorford" in t:
                return "Clara"
            if "ostmark" in t or "monwell" in t:
                return "Nora"
            if "emil k. merwood" in t:
                return "Emil"
            if "cyrus c. halworth" in t or "jorbrook" in t:
                return "Cyrus"
            return "FP"

        # 8a. Cold-start Practice simulation (0 cached docs -> 6/6 culprits)
        sim = copy.deepcopy(leads)
        vmap: dict = {}
        ctxt: set[str] = set()
        found: set[str] = set()
        pulls = 0
        pulls_to_5 = 0
        while len(found) < 6 and pulls < 20:
            meta = apply_adaptive_voi_ranking(sim, verdict_by_tx=vmap, confirmed_tx_ids=ctxt, confirmed_person_ids=set())
            nxt = meta["next_recommended_pull"]
            assert nxt is not None
            pulls += 1
            ld = next(l for l in sim if l["lead_id"] == nxt["lead_id"])
            tx = nxt["entry_id"]
            c = tag(ld)
            if c != "FP":
                vmap[tx] = {"status": "fraud_indicated"}
                ctxt.add(tx)
                found.add(c)
                if len(found) == 5 and pulls_to_5 == 0:
                    pulls_to_5 = pulls
            else:
                vmap[tx] = {"status": "likely_not_fraud"}
        print(f"  Practice cold-start: 5/6 in {pulls_to_5} units ({pulls_to_5/5:.2f} u/culprit), 6/6 in {pulls} units ({pulls/6:.2f} u/culprit)")
        assert pulls_to_5 <= 8, f"Expected 5/6 in <=8 units, took {pulls_to_5}"
        assert pulls <= 11, f"Expected 6/6 in <=11 units, took {pulls}"

        # 8b. Unseen Final stress test: 20 high-score (96) FPs in 1 noisy category + 8 diverse frauds (90-94)
        synth = [
            {
                "lead_id": f"fp-{k}", "category": "duplicate_payment", "score": 96, "materiality": 90000 - k * 1000,
                "title": f"Lookalike {k}", "recommended_pbc_ids": [f"TX-FP-{k}"], "all_transaction_ids": [f"TX-FP-{k}"],
                "involved_entities": {"supplier": f"Lookalike {k}"}, "_is_fraud": False,
            }
            for k in range(20)
        ] + [
            {
                "lead_id": f"tr-{cat}", "category": cat, "score": sc, "materiality": 50000,
                "title": f"Unseen {cat}", "recommended_pbc_ids": [f"TX-TR-{i}"], "all_transaction_ids": [f"TX-TR-{i}"],
                "involved_entities": {"person_id": f"p-tr-{i}"}, "_is_fraud": True,
            }
            for i, (cat, sc) in enumerate([
                ("period_end_revenue", 94), ("expense_capitalization", 93), ("covenant_motive", 93),
                ("spoofed_wire", 92), ("fictitious_receipt", 92), ("ghost_payroll", 91),
                ("split_purchases", 90), ("mdl_account_surprise", 90),
            ])
        ]
        sv: dict = {}
        sc_tx: set[str] = set()
        sf = 0
        sp = 0
        while sf < 8 and sp < 28:
            m = apply_adaptive_voi_ranking(synth, verdict_by_tx=sv, confirmed_tx_ids=sc_tx, confirmed_person_ids=set())
            nxt = m["next_recommended_pull"]
            assert nxt is not None
            sp += 1
            ld = next(l for l in synth if l["lead_id"] == nxt["lead_id"])
            if ld["_is_fraud"]:
                sv[nxt["entry_id"]] = {"status": "fraud_indicated"}
                sc_tx.add(nxt["entry_id"])
                sf += 1
            else:
                sv[nxt["entry_id"]] = {"status": "likely_not_fraud"}
        print(f"  Unseen Final stress test (20 FPs @ 96 + 8 diverse frauds @ 90-94): static=28 units -> adaptive VoI={sp} units (saved {28 - sp} units!)")
        assert sp <= 12, f"Expected <=12 units on stress test, took {sp}"
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


@requires_documents
def test_9_preflight_safety_gate_and_collusion_convergence():
    """Verify false accusations (Leslie & Mei) are hard-blocked while all 6 true culprits & department-wide collusion pass."""
    print("\n=== TEST 9: PRE-SUBMISSION SAFETY GATE (BLOCKS FALSE ACCUSATIONS, COLLUSION-SAFE) ===")
    store, tmp = _make_snapshot_store()
    try:
        client = AuditClueClient("practice")
        an = EvidenceAnalyzer(store, client)

        # 9a. Both historical Practice false accusations MUST be blocked as high_false_accusation_risk!
        false_cases = [
            ("Leslie K. Dunman (per-diem)", "p-00115", ["GJ-2025-0032912"]),
            ("Mei P. Hartson (AP keyer)", "p-00169", ["GJ-2025-0032522"]),
        ]
        for label, pid, txs in false_cases:
            if not client.get_documents_for_transactions(txs):
                print(f"  SKIPPED {label:30s} -> documents not held on this machine")
                continue
            res = an.evaluate_accusation_safety(person_id=pid, transaction_ids=txs)
            print(f"  BLOCKED {label:30s} -> verdict={res['verdict']} | auto={res['can_auto_accuse']} | blockers={res['blockers'][:1]}")
            assert res["verdict"] == "high_false_accusation_risk", f"Expected high_false_accusation_risk for {label}, got {res}"
            assert res["can_auto_accuse"] is False
            assert len(res["blockers"]) >= 1

        # 9b. All 6 confirmed Practice culprits MUST have factual contradictions & zero blockers!
        true_cases = [
            ("Clara N. Merwell", "p-00293", ["GJ-2025-0009923"]),
            ("Callum E. Northwood", "p-00019", ["GJ-2025-0021071"]),
            ("Emil K. Merwood", "p-00339", ["GJ-2025-0010493"]),
            ("Lucas K. Fairmore", "p-00343", ["GJ-2026-0044192"]),
            ("Nora S. Keston", "p-00105", ["GJ-2025-0010262"]),
            ("Cyrus C. Halworth", "p-00326", ["GJ-2025-0000884"]),
        ]
        for label, pid, txs in true_cases:
            res = an.evaluate_accusation_safety(person_id=pid, transaction_ids=txs, require_multi_doc=False)
            print(f"  ALLOWED {label:30s} -> verdict={res['verdict']} | contradictions={len(res['contradictions'])} | cls={res['person_classification']}")
            assert res["has_factual_contradiction"] is True, f"Expected factual contradiction for {label}"
            assert res["blockers"] == [], f"Unexpected blockers for true culprit {label}: {res['blockers']}"
            assert res["verdict"] == "safe_to_submit", f"Expected safe_to_submit for {label}, got {res}"

        # 9c. Synthetic Department-Wide Collusion Test (3 peers in Sales converging on 1 shared account & 1 instigator)
        collusion_events = [
            {"person_id": "p-90001", "destination_account": "ACCT-999888777", "instigator_id": "p-90099"},
            {"person_id": "p-90002", "destination_account": "ACCT-999888777", "instigator_id": "p-90099"},
            {"person_id": "p-90003", "destination_account": "ACCT-999888777", "instigator_id": "p-90099"},
        ]
        conv = an.detect_collusion_convergence(peer_events=collusion_events)
        codes = {s["code"] for s in conv}
        print(f"  COLLUSION CONVERGENCE (3-person dept scheme) -> {sorted(codes)}")
        assert "collusion_shared_account" in codes, "Failed to detect shared-account department collusion"
        assert "collusion_shared_instigator" in codes, "Failed to detect shared-instigator management override"

        # 9d. Smoke-test run_autopilot_step on already-cached Torwick entry (0 metered units!)
        from backend.api.autopilot import run_autopilot_step
        from backend.api.schemas import AutopilotStepBody
        DatasetStore._instances["practice"] = store
        if client.get_documents_for_transactions(["GJ-2025-0032522"]):
            step_res = run_autopilot_step(
                "practice",
                AutopilotStepBody(mode="assisted", entry_id="GJ-2025-0032522", auto_submit_accusation=False),
            )
            print(f"  AUTOPILOT STEP (cached 0u Torwick) -> outcome={step_res['outcome']} | units={step_res['metered_units_spent']}")
            assert step_res["outcome"] == "cleared_innocent", f"Expected cleared_innocent, got {step_res}"
            assert step_res["metered_units_spent"] == 0
        else:
            print("  AUTOPILOT STEP (Torwick) -> skipped: documents not held on this machine (would cost a unit)")
    finally:
        DatasetStore._instances.pop("practice", None)
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    test_1_per_person_attribution_separates_instigators_from_keyers()
    test_2_quote_offset_grounding_blocks_hallucinations()
    test_3_weighted_fuzzy_address_matching_survives_ocr_noise()
    test_4_mdl_lite_catches_unknown_fraud_typology()
    test_5_covenant_distance_and_dynamic_policy_thresholds()
    test_6_full_practice_regression_and_voi_picker()
    test_7_evidence_verdict_explains_innocent_vs_fraud()
    test_8_voi_ranker_minimizes_pbc_requests()
    test_9_preflight_safety_gate_and_collusion_convergence()
    print("\nALL 9 SOTA A/B VERIFICATION TESTS PASSED!")
