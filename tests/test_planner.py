"""Tests for engine.planner: coverage map, slot needs, candidates, refusals, stop rules, execution.

All rows are synthetic; nothing here touches the network or a dataset on disk.
"""
import contextlib
import io
import sqlite3
import unittest
from unittest import mock

from engine import db, evidence as ev, planner

P, CLERK, PAYER = "p-00001", "p-00002", "p-00003"
PARTY = "Acme Supplies"


def make_db() -> sqlite3.Connection:
    """In-memory database: 40 staff, a small ledger, three held entries with parsed documents."""
    con = sqlite3.connect(":memory:")
    con.executescript(db.SCHEMA)
    con.executemany("INSERT INTO person (person_id, name) VALUES (?, ?)",
                    [(f"p-{i:05d}", f"Person {i}") for i in range(1, 41)])
    return con


def entry(con, number, kind, *, party=None, ref=None, employee=None, preparer=CLERK, approver=PAYER,
          source="Src", amount=100.0):
    con.execute("INSERT INTO entry (entry_number, posting_date, source, amount, preparer_id, approver_id, "
                "party_name, ref, employee_id, memo_kind) VALUES (?,?,?,?,?,?,?,?,?,?)",
                (number, "2025-01-01", source, amount, preparer, approver, party, ref, employee, kind))


def hold(con, number, docs):
    """Hold `docs` ({kind: [labels]}) for an entry, as docparse would store them."""
    for kind, labels in docs.items():
        doc = f"doc-{number}-{kind}"
        con.execute("INSERT INTO document (document_id, kind, filename, parsed) VALUES (?,?,?,1)", (doc, kind, doc))
        con.execute("INSERT INTO entry_document VALUES (?,?)", (number, doc))
        con.executemany("INSERT INTO doc_field (document_id, section, label, value) VALUES (?, '', ?, 'x')",
                        [(doc, label) for label in labels])


INVOICE_DOCS = {"voucher": ["Check overridden by"], "holder_card": ["Account holder"], "pay_slip": ["Amount"]}
PAYMENT_DOCS = {"holder_card": ["Account holder"], "pay_slip": ["Amount"]}
PAYROLL_DOCS = {"staff_file": ["Home address", "Contact"], "holder_card": ["Account holder"]}


def base(con) -> None:
    """Held: one invoice, one payment (other party), one payroll entry (another employee)."""
    entry(con, "E-INV-0", "invoice", party="Other Co", ref="R0")
    entry(con, "E-PAY-0", "payment", party="Other Co", ref="R0")
    entry(con, "E-ROLL-0", "payroll", employee="p-00009")
    hold(con, "E-INV-0", INVOICE_DOCS)
    hold(con, "E-PAY-0", PAYMENT_DOCS)
    hold(con, "E-ROLL-0", PAYROLL_DOCS)
    con.execute("INSERT INTO invoice_payment VALUES ('E-INV-0', 'E-PAY-0', 3)")


def hypothesis(con, filled=()) -> int:
    """Open hypothesis on P x payables x PARTY with one free lead and the given slots filled."""
    h = ev.get_or_create_hypothesis(con, P, "payables", PARTY)
    ev.add_evidence(con, h, "medium", "free:pattern", source="free", weight_db=5)
    for slot in filled:
        ev.add_evidence(con, h, "medium", f"doc:{slot}", slot=slot, weight_db=5, document_id="doc-E-INV-0-voucher",
                        entry_number="E-INV-0")
    return h


class CoverageTest(unittest.TestCase):
    def setUp(self):
        self.con = make_db()
        self.addCleanup(self.con.close)
        base(self.con)

    def test_coverage_is_learned_from_held_documents(self):
        entry(self.con, "E-INV-1", "invoice", party="Other Co", ref="R1")
        hold(self.con, "E-INV-1", {"voucher": ["Check overridden by"]})
        cov = planner.coverage_map(self.con)
        self.assertEqual(cov["invoice"].requested, 2)
        self.assertEqual(cov["invoice"].kinds, {"voucher": 2, "holder_card": 1, "pay_slip": 1})
        self.assertEqual(cov["payment"].returns(), {"holder_card", "pay_slip"})

    def test_request_that_returned_nothing_is_known_not_unknown(self):
        entry(self.con, "E-ODD-1", "oddity")
        self.con.execute("INSERT INTO request_log (entry_number) VALUES ('E-ODD-1')")
        cov = planner.coverage_map(self.con)
        self.assertEqual((cov["oddity"].requested, cov["oddity"].kinds), (1, {}))

    def test_never_requested_type_gets_one_low_exploratory_row(self):
        entry(self.con, "E-NEW-2", "novel_kind")
        entry(self.con, "E-NEW-1", "novel_kind")
        p = planner.build(self.con)
        self.assertEqual(p.unknown_types, {"novel_kind": 2})
        rows = [r for r in p.rows if r.slot == planner.EXPLORE]
        self.assertEqual([r.entry_number for r in rows], ["E-NEW-1"])
        self.assertTrue(0 < rows[0].score < planner.CONFIG["default_min_score"])
        self.assertIn("UNKNOWN", planner.format_plan(p, 5))
        self.assertTrue(any("no hypotheses yet" in n for n in p.notes))

    def test_entry_without_memo_kind_is_typed_by_source(self):
        entry(self.con, "E-X-1", None, source="Odd Source")
        self.assertIn("source:Odd Source", planner.build(self.con).unknown_types)


class NeedTest(unittest.TestCase):
    def setUp(self):
        self.con = make_db()
        self.addCleanup(self.con.close)
        base(self.con)

    def test_slot_kinds_come_from_labels_not_kind_names(self):
        kinds, notes = planner.slot_kinds(self.con)
        self.assertEqual(set(kinds["S1"]), {"voucher"})
        self.assertEqual(set(kinds["S2"]), {"holder_card", "staff_file"})
        self.assertEqual(set(kinds["S5"]), {"voucher", "holder_card", "pay_slip", "staff_file"})
        self.assertTrue(any(n.startswith("S2:") and "match no held document field" in n for n in notes))

    def test_absent_labels_degrade_loudly(self):
        self.con.execute("DELETE FROM doc_field")
        hypothesis(self.con)
        p = planner.build(self.con)
        self.assertEqual([r for r in p.rows if r.slot != planner.EXPLORE], [])
        text = " ".join(p.notes)
        self.assertIn("S1: NO document kind carries its labels", text)
        self.assertIn("1 open hypotheses want S1", text)

    def test_keyword_matches_whole_words_only(self):
        self.assertTrue(planner._matches("by", "Approved  By"))
        self.assertFalse(planner._matches("by", "Bypass lobby"))


class CandidateTest(unittest.TestCase):
    def setUp(self):
        self.con = make_db()
        self.addCleanup(self.con.close)
        base(self.con)

    def test_s1_prefers_the_entry_the_person_keyed_for_the_party(self):
        entry(self.con, "E-INV-5", "invoice", party=PARTY, ref="R5", preparer=P)
        entry(self.con, "E-INV-6", "invoice", party="Third Co", ref="R6", preparer=P)
        h = hypothesis(self.con)
        rows = planner.plan(self.con, 5)
        self.assertEqual([r.entry_number for r in rows], ["E-INV-5", "E-INV-6"])
        self.assertGreater(rows[0].score, 5 * rows[1].score)   # the other party's invoice is a weak link
        top = rows[0]
        self.assertEqual((top.hypothesis_id, top.person, top.party, top.slot), (h, P, PARTY, "S1"))
        self.assertEqual(top.kinds_expected, ("voucher",))
        self.assertEqual(top.link, "person_and_party")
        self.assertIn("fills S1", top.reason)
        self.assertIn("Person 1", top.reason)

    def test_s2_on_a_person_wants_their_own_record_entry(self):
        entry(self.con, "E-INV-5", "invoice", party=PARTY, ref="R5", preparer=P)
        entry(self.con, "E-ROLL-5", "payroll", employee=P)
        hypothesis(self.con, filled=("S1",))
        top = planner.plan(self.con, 1)[0]
        self.assertEqual((top.entry_number, top.slot, top.link), ("E-ROLL-5", "S2", "own_record"))
        self.assertEqual(set(top.kinds_expected), {"staff_file", "holder_card"})
        self.assertIn("own records", top.reason)

    def test_novelty_drops_once_the_persons_records_are_held(self):
        entry(self.con, "E-ROLL-5", "payroll", employee=P)
        entry(self.con, "E-ROLL-6", "payroll", employee=P)
        hypothesis(self.con, filled=("S1",))
        before = planner.plan(self.con, 2)
        self.assertEqual(len(before), 1)   # one own-record row per person per plan: the second payslip waits
        hold(self.con, "E-ROLL-5", PAYROLL_DOCS)   # no field names P, so nothing marks these as P's own records
        after = planner.plan(self.con, 1)[0]
        self.assertEqual(after.entry_number, "E-ROLL-6")
        self.assertLess(after.score, before[0].score)

    def test_higher_ranked_hypothesis_scores_higher(self):
        entry(self.con, "E-INV-5", "invoice", party=PARTY, ref="R5", preparer=P)
        entry(self.con, "E-INV-7", "invoice", party="Beta Co", ref="R7", preparer="p-00007")
        hypothesis(self.con)
        weak = ev.get_or_create_hypothesis(self.con, "p-00007", "payables", "Beta Co")
        ev.add_evidence(self.con, weak, "weak", "free:pattern", source="free", weight_db=3)
        rows = {r.entry_number: r.score for r in planner.plan(self.con, 5)}
        self.assertAlmostEqual(rows["E-INV-5"], 2 * rows["E-INV-7"])

    def test_plan_only_writes_nothing(self):
        entry(self.con, "E-INV-5", "invoice", party=PARTY, ref="R5", preparer=P)
        hypothesis(self.con)
        self.con.commit()
        before = self.con.total_changes
        planner.build(self.con)
        self.assertEqual(self.con.total_changes, before)


class RefusalTest(unittest.TestCase):
    def setUp(self):
        self.con = make_db()
        self.addCleanup(self.con.close)
        base(self.con)

    def test_held_or_logged_entries_are_refused(self):
        entry(self.con, "E-INV-5", "invoice", party=PARTY, ref="R5", preparer=P)
        entry(self.con, "E-INV-8", "invoice", party=PARTY, ref="R8", preparer=P)
        hold(self.con, "E-INV-5", INVOICE_DOCS)
        self.con.execute("INSERT INTO request_log (entry_number) VALUES ('E-INV-8')")
        hypothesis(self.con)
        p = planner.build(self.con)
        self.assertEqual([r for r in p.rows if r.slot != planner.EXPLORE], [])
        self.assertEqual(p.refusals["already requested or held"], 2)

    def test_payment_is_refused_for_its_invoice_learned_from_coverage(self):
        entry(self.con, "E-INV-5", "invoice", party=PARTY, ref="R5")
        entry(self.con, "E-PAY-5", "payment", party=PARTY, ref="R5", preparer=P)
        self.con.execute("INSERT INTO invoice_payment VALUES ('E-INV-5', 'E-PAY-5', 3)")
        h = hypothesis(self.con, filled=("S1",))
        ev.add_evidence(self.con, h, "weak", "free:cited", source="free", weight_db=3, entry_number="E-PAY-5")
        rows = planner.plan(self.con, 5, min_score=0.2)
        self.assertEqual([r.entry_number for r in rows], ["E-INV-5"])
        self.assertIn("instead of E-PAY-5", rows[0].reason)
        p = planner.build(self.con)
        self.assertIn("covered by its sibling entry, which is requested instead", p.refusals)

    def test_payment_is_refused_when_its_invoice_is_held(self):
        entry(self.con, "E-INV-5", "invoice", party=PARTY, ref="R5")
        entry(self.con, "E-PAY-5", "payment", party=PARTY, ref="R5", preparer=P)
        self.con.execute("INSERT INTO invoice_payment VALUES ('E-INV-5', 'E-PAY-5', 3)")
        hold(self.con, "E-INV-5", INVOICE_DOCS)
        hypothesis(self.con, filled=("S1",))
        p = planner.build(self.con)
        self.assertEqual([r for r in p.rows if r.slot != planner.EXPLORE], [])
        self.assertEqual(p.refusals["covered by a sibling entry we already hold"], 1)

    def test_sibling_by_shared_reference_without_invoice_payment_row(self):
        entry(self.con, "E-INV-5", "invoice", party=PARTY, ref="R5")
        entry(self.con, "E-PAY-5", "payment", party=PARTY, ref="R5", preparer=P)
        hypothesis(self.con, filled=("S1",))
        self.assertEqual([r.entry_number for r in planner.plan(self.con, 5, min_score=0.2)], ["E-INV-5"])

    def test_same_type_sibling_is_not_a_cover(self):
        entry(self.con, "E-INV-5", "invoice", party=PARTY, ref="R5", preparer=P)
        entry(self.con, "E-INV-6", "invoice", party=PARTY, ref="R5", preparer=P)   # a duplicate copy
        hypothesis(self.con)
        self.assertEqual({r.entry_number for r in planner.plan(self.con, 5, min_score=0.2)}, {"E-INV-5", "E-INV-6"})

    def test_unit_cap_per_hypothesis(self):
        entry(self.con, "E-INV-5", "invoice", party=PARTY, ref="R5", preparer=P)
        h = hypothesis(self.con)
        for i in range(4):
            self.con.execute("INSERT INTO request_log (entry_number, hypothesis_id) VALUES (?, ?)", (f"E-GONE-{i}", h))
        p = planner.build(self.con)
        self.assertEqual(p.rows, [])
        self.assertEqual(p.refusals["unit cap reached for the hypothesis"], 1)
        self.assertEqual(len(planner.plan(self.con, 5, max_units_per_hypothesis=5)), 1)   # human override

    def test_total_budget(self):
        entry(self.con, "E-INV-5", "invoice", party=PARTY, ref="R5", preparer=P)
        entry(self.con, "E-INV-6", "invoice", party=PARTY, ref="R6", preparer=P)
        hypothesis(self.con)
        self.assertEqual(len(planner.plan(self.con, 5)), 2)
        self.assertEqual(len(planner.plan(self.con, 5, budget=4)), 1)   # 3 entries are already held
        p = planner.build(self.con, budget=3)
        self.assertEqual(p.rows, [])
        self.assertTrue(any(r.startswith("total budget exceeded") for r in p.refusals))


class StopRuleTest(unittest.TestCase):
    def setUp(self):
        self.con = make_db()
        self.addCleanup(self.con.close)
        base(self.con)
        entry(self.con, "E-INV-5", "invoice", party=PARTY, ref="R5", preparer=P)

    def test_vetoed_hypothesis_gets_no_request(self):
        h = hypothesis(self.con)
        ev.add_veto(self.con, h, "veto_interest_declared", "veto:1", source="free")
        p = planner.build(self.con)
        self.assertEqual(p.rows, [])
        self.assertTrue(any("1 vetoed" in n for n in p.notes))

    def test_accusable_hypothesis_gets_no_request(self):
        h = hypothesis(self.con, filled=("S1", "S2", "S3"))
        ev.add_innocence_checked(self.con, h)
        ev.add_citation(self.con, h, "E-INV-0", "doc-E-INV-0-voucher")
        self.assertEqual(ev.replay(self.con, h).status, "accusable")
        self.assertEqual(planner.build(self.con).rows, [])

    def test_dropped_hypothesis_gets_no_request(self):
        h = hypothesis(self.con)
        self.con.execute("UPDATE hypothesis SET status = 'dropped' WHERE id = ?", (h,))
        self.assertEqual(planner.build(self.con).rows, [])

    def test_min_score(self):
        hypothesis(self.con)
        self.assertEqual(len(planner.plan(self.con, 5)), 1)
        self.assertEqual(planner.plan(self.con, 5, min_score=99), [])


class ExecuteTest(unittest.TestCase):
    def setUp(self):
        self.con = make_db()
        self.addCleanup(self.con.close)
        base(self.con)
        entry(self.con, "E-INV-5", "invoice", party=PARTY, ref="R5", preparer=P)
        entry(self.con, "E-INV-6", "invoice", party=PARTY, ref="R6", preparer=P)
        self.h = hypothesis(self.con)
        self.calls = []

    def request(self, dataset, number):
        self.calls.append(number)
        return {"_http_status": 200, "documents": [{}]}, True

    def run_quiet(self, *args, **kwargs):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            done = planner.execute(self.con, "synthetic", *args, **kwargs)
        return done, out.getvalue()

    def test_without_live_it_refuses_and_requests_nothing(self):
        with mock.patch.object(planner, "_live_request", side_effect=AssertionError("network")):
            done, text = self.run_quiet(2, request_fn=self.request)
        self.assertEqual((done, self.calls), ([], []))
        self.assertIn("REFUSED: --execute needs --live", text)
        self.assertIn("E-INV-5", text)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM request_log").fetchone()[0], 0)

    def test_live_requests_one_at_a_time_logs_and_replans(self):
        seen = []
        done, _ = self.run_quiet(5, live=True, request_fn=self.request,
                                 refresh_fn=lambda con, ds: seen.append(ds))
        self.assertEqual(self.calls, ["E-INV-5", "E-INV-6"])            # never the same entry twice
        self.assertEqual(seen, ["synthetic", "synthetic"])
        log = self.con.execute("SELECT entry_number, hypothesis_id, expected_slot FROM request_log ORDER BY 1").fetchall()
        self.assertEqual([tuple(r) for r in log], [("E-INV-5", self.h, "S1"), ("E-INV-6", self.h, "S1")])
        self.assertEqual([r.entry_number for r in done], self.calls)

    def test_live_stops_when_the_hypothesis_becomes_vetoed(self):
        def refresh(con, dataset):
            ev.add_veto(con, self.h, "veto_duplicate_reversed", "veto:1", source="free")
        self.run_quiet(5, live=True, request_fn=self.request, refresh_fn=refresh)
        self.assertEqual(self.calls, ["E-INV-5"])

    def test_live_respects_budget_and_min_score(self):
        _, text = self.run_quiet(5, live=True, budget=4, request_fn=self.request, refresh_fn=lambda c, d: None)
        self.assertEqual(self.calls, ["E-INV-5"])
        self.assertIn("STOP: total budget exceeded", text)
        _, text = self.run_quiet(5, live=True, min_score=99, request_fn=self.request, refresh_fn=lambda c, d: None)
        self.assertEqual(self.calls, ["E-INV-5"])
        self.assertIn("below --min-score", text)

    def test_failed_request_is_not_logged(self):
        def boom(dataset, number):
            raise SystemExit("CORTEA_TOKEN missing")
        done, text = self.run_quiet(2, live=True, request_fn=boom, refresh_fn=lambda c, d: None)
        self.assertEqual(done, [])
        self.assertIn("request failed", text)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM request_log").fetchone()[0], 0)

    def test_error_response_is_logged_so_it_is_never_asked_again(self):
        def unknown(dataset, number):
            self.calls.append(number)
            return {"_http_status": 422, "code": "UNKNOWN_TRANSACTION"}, True
        self.run_quiet(1, live=True, request_fn=unknown, refresh_fn=lambda c, d: None)
        reason = self.con.execute("SELECT reason FROM request_log WHERE entry_number = 'E-INV-5'").fetchone()[0]
        self.assertIn("HTTP 422 UNKNOWN_TRANSACTION", reason)
        self.assertNotIn("E-INV-5", [r.entry_number for r in planner.plan(self.con, 5)])


def hold_own(con, number, person, docs, doc_ids=None):
    """Hold `docs` ({kind: [labels]}) for an entry; a 'Person ID' label names `person` with its person id.

    `doc_ids` ({kind: id}) reuses a document id, as the API does for person-level documents.
    """
    for kind, labels in docs.items():
        doc = (doc_ids or {}).get(kind, f"doc-{number}-{kind}")
        con.execute("INSERT OR IGNORE INTO document (document_id, kind, filename, parsed) VALUES (?,?,?,1)",
                    (doc, kind, doc))
        con.execute("INSERT INTO entry_document VALUES (?,?)", (number, doc))
        if con.execute("SELECT COUNT(*) FROM doc_field WHERE document_id = ?", (doc,)).fetchone()[0]:
            continue
        con.executemany("INSERT INTO doc_field (document_id, section, label, value, person_id) VALUES (?, '', ?, ?, ?)",
                        [(doc, label, f"Someone ({person})" if label == "Person ID" else "x",
                          person if label == "Person ID" else None) for label in labels])


class PlaceholderTest(unittest.TestCase):
    """Finding 1: a hypothesis whose person is not staff can never be accused, so it is never planned."""

    def setUp(self):
        self.con = make_db()
        self.addCleanup(self.con.close)
        base(self.con)
        entry(self.con, "E-INV-5", "invoice", party=PARTY, ref="R5")
        self.lead = ev.get_or_create_hypothesis(self.con, f"party:{PARTY}", "payables", PARTY)
        ev.add_evidence(self.con, self.lead, "strong", "free:dup", source="free", weight_db=7, entry_number="E-INV-5")

    def test_placeholder_window_grows_with_the_expected_culprit_count(self):
        with mock.patch.object(ev, "expected_culprits", return_value=20):
            self.assertEqual(planner.placeholder_window(self.con), 20)            # the Final: 20 culprits
        with mock.patch.object(ev, "expected_culprits", return_value=2):
            self.assertEqual(planner.placeholder_window(self.con), 5)             # never below the floor
        with mock.patch.dict(planner.CONFIG, {"max_placeholder_hypotheses": 0}), \
                mock.patch.object(ev, "expected_culprits", return_value=20):
            self.assertEqual(planner.placeholder_window(self.con), 0)             # 0 turns discovery off

    def test_best_placeholders_are_planned_once_to_discover_who_acted(self):
        rows = [r for r in planner.plan(self.con, 5) if r.hypothesis_id == self.lead]
        self.assertEqual(len(rows), 1)
        self.assertIn("No responsible person is known yet", rows[0].reason)
        with mock.patch.dict(planner.CONFIG, {"max_placeholder_hypotheses": 0}):
            p = planner.build(self.con)
            self.assertEqual([r for r in p.rows if r.hypothesis_id == self.lead], [])
            self.assertEqual(p.refusals[planner.REFUSE_PLACEHOLDER], 1)

    def test_placeholder_gets_one_unit_only(self):
        self.con.execute("INSERT INTO request_log (entry_number, hypothesis_id, expected_slot) VALUES ('E-X', ?, 'S1')",
                         (self.lead,))
        p = planner.build(self.con)
        self.assertEqual([r for r in p.rows if r.hypothesis_id == self.lead], [])
        self.assertEqual(p.refusals[planner.REFUSE_PLACEHOLDER], 1)

    def test_placeholders_do_not_crowd_the_window(self):
        entry(self.con, "E-INV-6", "invoice", party=PARTY, ref="R6", preparer=P)
        h = hypothesis(self.con)   # ranks below the placeholder lead
        with mock.patch.dict(planner.CONFIG, {"max_hypotheses": 1, "max_placeholder_hypotheses": 0}):
            rows = planner.plan(self.con, 5)
        self.assertEqual({r.hypothesis_id for r in rows if r.slot != planner.EXPLORE}, {h})


class OwnRecordTest(unittest.TestCase):
    """Finding 2: person-level documents already held are not requested again."""

    def setUp(self):
        self.con = make_db()
        self.addCleanup(self.con.close)
        base(self.con)
        for n in (5, 6, 7):
            entry(self.con, f"E-ROLL-{n}", "payroll", employee=P)

    def test_own_records_held_refuse_more_own_record_requests(self):
        hold_own(self.con, "E-ROLL-5", P, {"staff_file": ["Person ID", "Home address"], "holder_card": ["Account holder"]})
        hypothesis(self.con, filled=("S1",))   # wants S2
        p = planner.build(self.con)
        self.assertEqual([r.entry_number for r in p.rows if r.slot != planner.EXPLORE], [])
        self.assertEqual(p.refusals[planner.REFUSE_OWN_HELD], 2)   # E-ROLL-6 and E-ROLL-7

    def test_same_document_on_two_entries_of_the_person_makes_it_their_own(self):
        shared = {"holder_card": "doc-holder-of-P"}
        hold_own(self.con, "E-ROLL-5", P, {"holder_card": ["Account holder"]}, shared)
        hold_own(self.con, "E-ROLL-7", P, {"holder_card": ["Account holder"]}, shared)
        hypothesis(self.con, filled=("S1",))
        kinds, own = planner.own_documents(self.con, ["person id"])
        self.assertEqual((kinds, own), ({"holder_card"}, {P: {"holder_card"}}))
        p = planner.build(self.con)
        self.assertNotIn("E-ROLL-6", [r.entry_number for r in p.rows])
        self.assertEqual(p.refusals[planner.REFUSE_OWN_HELD], 1)

    def test_another_persons_records_do_not_refuse(self):
        hold_own(self.con, "E-ROLL-5", "p-00009", {"staff_file": ["Person ID", "Home address"]})
        hypothesis(self.con, filled=("S1",))
        self.assertEqual(planner.plan(self.con, 1)[0].link, "own_record")

    def test_one_own_record_row_per_person_per_plan(self):
        hypothesis(self.con, filled=("S1",))                        # P x payables x PARTY wants S2
        second = ev.get_or_create_hypothesis(self.con, P, "payroll", "")
        ev.add_evidence(self.con, second, "weak", "free:payroll", source="free", weight_db=3)
        ev.add_evidence(self.con, second, "medium", "doc:S1", slot="S1", weight_db=5,
                        document_id="doc-E-INV-0-voucher", entry_number="E-INV-0")
        p = planner.build(self.con)
        own = [r for r in p.rows if r.link == "own_record"]
        self.assertEqual(len(own), 1)
        self.assertGreaterEqual(p.refusals[planner.REFUSE_OWN_ONCE], 2)

    def test_plan_wide_selection_keeps_one_own_record_row_per_person(self):
        def row(number, h, person, link, score):
            return planner.PlanRow(number, h, person, "", "S2", ("staff_file",), score, "r", "payroll", link)
        p = planner.Plan()
        rows = [row("E-1", 1, P, "own_record", 1.0), row("E-2", 2, P, "own_record", 0.9),
                row("E-3", 2, P, "party", 0.8), row("E-4", 3, "p-00009", "own_record", 0.7)]
        kept = planner._select(p, rows, {1: 2, 2: 2, 3: 2}, {P: 6, "p-00009": 6})
        self.assertEqual([r.entry_number for r in kept], ["E-1", "E-3", "E-4"])
        self.assertEqual(p.refusals[planner.REFUSE_OWN_ONCE], 1)


class PersonCapTest(unittest.TestCase):
    """Finding 3: the unit cap also holds per person, across all their hypotheses."""

    def setUp(self):
        self.con = make_db()
        self.addCleanup(self.con.close)
        base(self.con)
        for n, party in ((5, PARTY), (6, PARTY), (7, "Beta Co"), (8, "Beta Co")):
            entry(self.con, f"E-INV-{n}", "invoice", party=party, ref=f"R{n}", preparer=P)
        self.h1 = hypothesis(self.con)
        self.h2 = ev.get_or_create_hypothesis(self.con, P, "payables", "Beta Co")
        ev.add_evidence(self.con, self.h2, "medium", "free:pattern", source="free", weight_db=5)

    def log(self, hypothesis_id, n, start=0):
        for i in range(start, start + n):
            self.con.execute("INSERT INTO request_log (entry_number, hypothesis_id) VALUES (?, ?)",
                             (f"E-GONE-{hypothesis_id}-{i}", hypothesis_id))

    def test_person_cap_counts_requests_logged_on_all_their_hypotheses(self):
        self.log(self.h1, 3)
        self.log(self.h2, 3)   # each hypothesis is under its own cap of 4; the person is at 6
        p = planner.build(self.con)
        self.assertEqual([r for r in p.rows if r.person == P], [])
        self.assertEqual(p.refusals[planner.REFUSE_PERSON_CAP], 2)
        with mock.patch.dict(planner.CONFIG, {"max_units_per_person": 7}):
            self.assertEqual(len([r for r in planner.plan(self.con, 9) if r.person == P]), 1)

    def test_person_cap_counts_rows_already_in_the_plan(self):
        self.log(self.h1, 2)
        self.log(self.h2, 3)
        p = planner.build(self.con)
        self.assertEqual(len([r for r in p.rows if r.person == P]), 1)   # 5 logged + 1 planned = 6
        self.assertGreaterEqual(p.refusals[planner.REFUSE_PERSON_PLAN], 1)


class MissTest(unittest.TestCase):
    """Finding 4: a request whose documents arrived but left its slot empty decays the lead."""

    def setUp(self):
        self.con = make_db()
        self.addCleanup(self.con.close)
        base(self.con)
        entry(self.con, "E-INV-5", "invoice", party=PARTY, ref="R5", preparer=P)
        entry(self.con, "E-INV-6", "invoice", party=PARTY, ref="R6", preparer=P)

    def log(self, number, h, slot):
        self.con.execute("INSERT INTO request_log (entry_number, hypothesis_id, expected_slot) VALUES (?,?,?)",
                         (number, h, slot))

    def test_documents_without_the_expected_slot_write_one_negative_row(self):
        h = hypothesis(self.con)
        self.log("E-INV-5", h, "S1")
        hold(self.con, "E-INV-5", INVOICE_DOCS)
        before = ev.replay(self.con, h).score_db
        self.assertEqual(planner.record_misses(self.con), 1)
        self.assertEqual(planner.record_misses(self.con), 0)   # idempotent
        row = self.con.execute("SELECT kind, slot, weight_db, group_key, source, entry_number, note FROM evidence "
                               "WHERE kind = 'request_found_nothing'").fetchall()
        self.assertEqual(len(row), 1)
        self.assertEqual(tuple(row[0])[:6], ("request_found_nothing", "none", -3.0, "miss:E-INV-5", "free", "E-INV-5"))
        self.assertIn("E-INV-5", row[0][6])
        self.assertIn("S1", row[0][6])
        self.assertAlmostEqual(ev.replay(self.con, h).score_db, before - 3)

    def test_no_row_without_documents_or_when_the_slot_was_filled(self):
        h = hypothesis(self.con, filled=("S1",))
        self.log("E-INV-6", h, "S2")   # requested, nothing arrived (an error answer)
        self.log("E-INV-5", h, "S1")
        hold(self.con, "E-INV-5", INVOICE_DOCS)
        self.con.execute("INSERT INTO request_log (entry_number, hypothesis_id, expected_slot) "
                         "VALUES ('E-PAY-0', NULL, 'explore')")
        self.assertEqual(planner.record_misses(self.con), 0)

    def test_execute_records_misses_after_each_request(self):
        h = hypothesis(self.con)

        def request(dataset, number):
            return {"_http_status": 200, "documents": [{}]}, True

        def refresh(con, dataset):   # the documents arrive, but no detector fills S1
            for number in [r[0] for r in con.execute("SELECT entry_number FROM request_log")]:
                if not con.execute("SELECT 1 FROM entry_document WHERE entry_number = ?", (number,)).fetchone():
                    hold(con, number, INVOICE_DOCS)

        with contextlib.redirect_stdout(io.StringIO()) as out:
            planner.execute(self.con, "synthetic", 1, live=True, request_fn=request, refresh_fn=refresh)
        self.assertIn("left their expected slot empty", out.getvalue())
        kinds = [r.kind for r in ev.replay(self.con, h).breakdown]
        self.assertEqual(kinds.count("request_found_nothing"), 1)


class ColdStartTest(unittest.TestCase):
    """Finding 5: with no documents held, the first units explore the strongest leads' own entries."""

    def setUp(self):
        self.con = make_db()   # no document held at all
        self.addCleanup(self.con.close)
        entry(self.con, "E-WIRE-1", "wire", party=PARTY, preparer=P, approver=P)
        entry(self.con, "E-INV-1", "invoice", party="Beta Co", ref="R1", amount=500.0)
        entry(self.con, "E-INV-2", "invoice", party="Gamma Co", ref="R2", amount=900.0)
        entry(self.con, "E-INV-3", "invoice", party="Beta Co", ref="R3", amount=50.0)
        entry(self.con, "E-ROLL-1", "payroll", employee="p-00012")
        for person, act, party, weight, cited in ((P, "wire", PARTY, 9, "E-WIRE-1"),
                                                  ("p-00007", "payables", "Beta Co", 6, "E-INV-1"),
                                                  ("p-00008", "payables", "Gamma Co", 3, "E-INV-2")):
            h = ev.get_or_create_hypothesis(self.con, person, act, party)
            ev.add_evidence(self.con, h, "lead", f"free:{act}", source="free", weight_db=weight, entry_number=cited)
        lead = ev.get_or_create_hypothesis(self.con, "party:Delta Co", "payables", "Delta Co")
        ev.add_evidence(self.con, lead, "lead", "free:dup", source="free", weight_db=12, entry_number="E-INV-3")
        # these tests are about staff leads; placeholder discovery is covered in PlaceholderTest
        patcher = mock.patch.dict(planner.CONFIG, {"max_placeholder_hypotheses": 0})
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_a_placeholder_lead_explores_its_own_entry_when_allowed(self):
        with mock.patch.dict(planner.CONFIG, {"max_placeholder_hypotheses": 5}):
            rows = planner.build(self.con).rows
        self.assertIn("E-INV-3", {r.entry_number for r in rows})

    def test_leads_explore_one_entry_per_unknown_type_above_the_floor(self):
        p = planner.build(self.con)
        by_type = {r.entry_type: r for r in p.rows}
        self.assertEqual(by_type["wire"].entry_number, "E-WIRE-1")
        self.assertEqual(by_type["invoice"].entry_number, "E-INV-1")   # the higher-ranked staff lead, one per type
        self.assertEqual(sum(r.entry_type == "invoice" for r in p.rows), 1)
        floor = planner.CONFIG["default_min_score"]
        self.assertTrue(by_type["wire"].score > by_type["invoice"].score >= floor)
        self.assertEqual(by_type["wire"].slot, planner.EXPLORE)
        self.assertIn("own lead entries", by_type["wire"].reason)
        self.assertLess(by_type["payroll"].score, floor)   # no lead points at payroll: low, not executed

    def test_execute_at_the_default_floor_starts_with_the_best_lead(self):
        calls = []

        def request(dataset, number):
            calls.append(number)
            return {"_http_status": 200, "documents": []}, True

        with contextlib.redirect_stdout(io.StringIO()):
            planner.execute(self.con, "synthetic", 1, live=True, request_fn=request, refresh_fn=lambda c, d: None)
        self.assertEqual(calls, ["E-WIRE-1"])

    def test_lead_exploration_is_bounded_by_rank(self):
        with mock.patch.dict(planner.CONFIG, {"explore_lead_max_rank": 1}):
            rows = {r.entry_type: r for r in planner.build(self.con).rows}
        self.assertEqual(rows["wire"].entry_number, "E-WIRE-1")
        self.assertLess(rows["invoice"].score, planner.CONFIG["default_min_score"])


class ScaleTest(unittest.TestCase):
    """Finding 6: lookups are memoized and role-link candidates are capped per entry type."""

    def setUp(self):
        self.con = make_db()
        self.addCleanup(self.con.close)
        base(self.con)
        for i in range(300):   # an AP clerk keys hundreds of invoices for other parties
            entry(self.con, f"E-BULK-{i:03d}", "invoice", party=f"Bulk {i}", ref=f"B{i}", preparer=P, amount=1000.0 + i)
        self.h = hypothesis(self.con)

    def test_coverage_lookups_do_not_grow_with_candidates(self):
        calls = []
        share = planner.Coverage.share

        def counting(cov, kind):
            calls.append(kind)
            return share(cov, kind)

        with mock.patch.object(planner.Coverage, "share", counting):
            planner.build(self.con)
        self.assertLess(len(calls), 100)

    def test_role_candidates_are_capped_per_type_largest_amounts_first(self):
        with mock.patch.dict(planner.CONFIG, {"candidates_per_type": 5}):
            w = planner._world(self.con, planner.coverage_map(self.con), planner.slot_kinds(self.con)[0])
            rows = planner._candidates(self.con, w, ev.replay(self.con, self.h), set())
            top = planner.plan(self.con, 5)
        self.assertEqual(sorted(e for e in rows if e.startswith("E-BULK")),
                         [f"E-BULK-{i}" for i in range(295, 300)])
        self.assertEqual({r.entry_number for r in top}, {"E-BULK-298", "E-BULK-299"})   # room 2, largest amounts


class CliTest(unittest.TestCase):
    def test_missing_database(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            self.assertEqual(planner.main(["no-such-dataset-xyz"]), 1)
        self.assertIn("run the loader first", err.getvalue())

    def test_plan_and_execute_without_live_never_touch_the_network(self):
        con = make_db()
        base(con)
        entry(con, "E-INV-5", "invoice", party=PARTY, ref="R5", preparer=P)
        hypothesis(con)
        con.commit()
        keep = mock.Mock(wraps=con)
        keep.close = lambda: None
        with mock.patch.object(planner.db, "connect", return_value=keep), \
                mock.patch.object(planner.db, "db_path") as path, \
                mock.patch.object(planner, "_live_request", side_effect=AssertionError("network")):
            path.return_value.exists.return_value = True
            for argv in (["x", "--top", "3"], ["x", "--execute", "2"]):
                out = io.StringIO()
                with contextlib.redirect_stdout(out):
                    self.assertEqual(planner.main(argv), 0)
                self.assertIn("E-INV-5", out.getvalue())
        self.assertEqual(con.execute("SELECT COUNT(*) FROM request_log").fetchone()[0], 0)
        con.close()

    def test_record_misses_flag_writes_decay_rows_without_requesting(self):
        con = make_db()
        base(con)
        entry(con, "E-INV-5", "invoice", party=PARTY, ref="R5", preparer=P)
        h = hypothesis(con)
        con.execute("INSERT INTO request_log (entry_number, hypothesis_id, expected_slot) VALUES ('E-INV-5', ?, 'S1')", (h,))
        hold(con, "E-INV-5", INVOICE_DOCS)
        con.commit()
        keep = mock.Mock(wraps=con)
        keep.close = lambda: None
        with mock.patch.object(planner.db, "connect", return_value=keep), \
                mock.patch.object(planner.db, "db_path") as path, \
                mock.patch.object(planner, "_live_request", side_effect=AssertionError("network")):
            path.return_value.exists.return_value = True
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                self.assertEqual(planner.main(["x", "--record-misses", "--top", "1"]), 0)
        self.assertIn("record_misses: 1 new request_found_nothing rows", out.getvalue())
        self.assertEqual(con.execute("SELECT COUNT(*) FROM evidence WHERE kind = 'request_found_nothing'").fetchone()[0], 1)
        con.close()


if __name__ == "__main__":
    unittest.main()
