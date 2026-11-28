"""Tests for engine.evidence: worked example of docs/33 section 7, caps, vetoes, gate."""
import contextlib
import io
import sqlite3
import unittest

from engine import db, evidence as ev


def make_db(persons: int = 350) -> sqlite3.Connection:
    """In-memory database with the schema and `persons` staff rows."""
    con = sqlite3.connect(":memory:")
    con.executescript(db.SCHEMA)
    con.executemany("INSERT INTO person (person_id, name) VALUES (?, ?)",
                    [(f"p-{i:05d}", f"Person {i}") for i in range(1, persons + 1)])
    return con


def sum_counted(result: ev.Replay) -> float:
    """Total counted evidence weight of a replay."""
    return sum(b.counted_db for b in result.breakdown)


class WorkedExampleTest(unittest.TestCase):
    """Mercombe x Lormont Planning, docs/33 section 7."""

    def setUp(self) -> None:
        self.con = make_db(350)
        self.addCleanup(self.con.close)
        self.h = ev.get_or_create_hypothesis(self.con, "p-00197", "self_approved_wire", "Lormont Planning")
        entry, voucher = "GJ-2025-0001475", "doc-voucher1"
        add = lambda kind, group, **kw: ev.add_evidence(self.con, self.h, kind, group, **kw)
        add("self_approved_non_supplier_wire", "free:wires:Lormont Planning", source="free",
            note="10 self-approved wires to a payee not in the supplier list, ~106k")
        add("approval_override_self", f"override:{entry}", slot="S1", entry_number=entry, document_id=voucher,
            field_label="Approval recorded by", field_value="Mercombe (p-00197)")
        add("change_history_actor", f"override:{entry}", slot="S1", entry_number=entry, document_id="doc-hist1",
            field_label="Changed by", field_value="approved as p-00197")
        add("beneficiary_keyed_manually", f"payee_setup:{entry}", slot="S1", entry_number=entry,
            document_id="doc-payee1", field_label="Beneficiary account keyed manually by")
        add("missing_third_party_doc", f"no_invoice:{entry}", slot="S3", entry_number=entry, document_id=voucher,
            field_label="Memo", field_value="per agreement")
        add("delegation_exists", "delegation:journal_approvals", source="free")
        ev.add_citation(self.con, self.h, entry, voucher)
        self.result = ev.replay(self.con, self.h, culprits=6)

    def test_prior(self) -> None:
        self.assertAlmostEqual(ev.prior_db(self.con, 6), -17.6, places=1)
        self.assertAlmostEqual(ev.prior_db(self.con), -17.6, places=1)   # default culprit count from CONFIG

    def test_total_and_probability(self) -> None:
        self.assertAlmostEqual(sum_counted(self.result), 19.0)
        self.assertAlmostEqual(self.result.score_db, 1.4, places=1)
        self.assertAlmostEqual(self.result.probability, 0.58, places=2)

    def test_group_counts_voucher_and_history_once(self) -> None:
        by_kind = {b.kind: b for b in self.result.breakdown}
        self.assertEqual(by_kind["approval_override_self"].counted_db, 7)
        self.assertEqual(by_kind["change_history_actor"].counted_db, 0)
        self.assertIn("same event", by_kind["change_history_actor"].reason)

    def test_slots_status_next(self) -> None:
        slots = self.result.slots
        self.assertTrue(slots["S1"].filled and slots["S3"].filled and slots["S5"].filled)
        self.assertFalse(slots["S2"].filled)
        self.assertEqual(len(slots["S1"].evidence_ids), 3)
        self.assertEqual(self.result.vetoes, [])
        self.assertEqual(self.result.status, "open")
        self.assertEqual(self.result.next_empty_slot, "S2")

    def test_rank_and_cli_text(self) -> None:
        other = ev.get_or_create_hypothesis(self.con, "p-00002", "expense_pattern")
        ev.add_evidence(self.con, other, "expense_pattern", "g1", source="free")
        ranked = ev.rank(self.con)
        self.assertEqual([r.hypothesis_id for r in ranked], [self.h, other])
        self.assertIn("S1+ S2- S3+ S4- S5+", ev.format_ranked(self.con, ranked))
        text = ev.format_explain(self.con, self.result)
        self.assertIn("+1.4 dB", text)
        self.assertIn("S2: EMPTY", text)


class StoreTest(unittest.TestCase):
    def setUp(self) -> None:
        self.con = make_db(100)
        self.addCleanup(self.con.close)
        self.h = ev.get_or_create_hypothesis(self.con, "p-00001", "act")

    def test_hypothesis_is_unique(self) -> None:
        self.assertEqual(self.h, ev.get_or_create_hypothesis(self.con, "p-00001", "act", ""))
        self.assertNotEqual(self.h, ev.get_or_create_hypothesis(self.con, "p-00001", "act", "Some Party"))

    def test_append_only_insert_or_ignore(self) -> None:
        self.assertTrue(ev.add_evidence(self.con, self.h, "strong", "g1"))
        self.assertFalse(ev.add_evidence(self.con, self.h, "strong", "g1", weight_db=99))
        rows = self.con.execute("SELECT weight_db FROM evidence").fetchall()
        self.assertEqual([r[0] for r in rows], [7.0])

    def test_unknown_kind_needs_weight(self) -> None:
        with self.assertRaises(ValueError):
            ev.add_evidence(self.con, self.h, "never_heard_of_it", "g1")
        self.assertTrue(ev.add_evidence(self.con, self.h, "never_heard_of_it", "g1", weight_db=4))

    def test_invalid_slot_and_source(self) -> None:
        with self.assertRaises(ValueError):
            ev.add_evidence(self.con, self.h, "weak", "g1", slot="S9")
        with self.assertRaises(ValueError):
            ev.add_evidence(self.con, self.h, "weak", "g1", source="rumour")

    def test_role_record_replace(self) -> None:
        ev.set_role_record(self.con, self.h, "p-00002", "approver", "open")
        ev.set_role_record(self.con, self.h, "p-00002", "approver", "did_their_job", "flag not shown")
        self.assertEqual(ev.role_records(self.con, self.h), [("p-00002", "approver", "did_their_job", "flag not shown")])
        with self.assertRaises(ValueError):
            ev.set_role_record(self.con, self.h, "p-00002", "approver", "guilty")

    def test_prior_uses_person_count_and_config(self) -> None:
        self.assertAlmostEqual(ev.prior_db(self.con, 20), -6.02, places=2)   # 20 of 100
        with self.assertRaises(ValueError):
            empty = make_db(0)
            self.addCleanup(empty.close)
            ev.prior_db(empty)

    def test_probability_formula(self) -> None:
        self.assertAlmostEqual(ev.to_probability(0), 0.5)
        self.assertAlmostEqual(ev.to_probability(10), 10 / 11)


class CapTest(unittest.TestCase):
    def setUp(self) -> None:
        self.con = make_db(350)
        self.addCleanup(self.con.close)
        self.h = ev.get_or_create_hypothesis(self.con, "p-00001", "act")

    def test_group_takes_max_abs_weight(self) -> None:
        ev.add_evidence(self.con, self.h, "weak", "same", weight_db=3)
        ev.add_evidence(self.con, self.h, "strong", "same", weight_db=7)
        ev.add_evidence(self.con, self.h, "medium", "same", weight_db=5)
        self.assertAlmostEqual(sum_counted(ev.replay(self.con, self.h)), 7)

    def test_repeat_cap_twice_single_weight(self) -> None:
        for i in range(10):
            ev.add_evidence(self.con, self.h, "double_paid_invoice", f"entry{i}", source="free")
        result = ev.replay(self.con, self.h)
        self.assertAlmostEqual(sum_counted(result), 10)   # 2 x 5, not 50
        self.assertEqual([b.counted_db for b in result.breakdown[:3]], [5, 5, 0])
        self.assertIn("repeat cap", result.breakdown[2].reason)
        self.assertIsNone(result.breakdown[0].reason)

    def test_repeat_cap_applies_to_exculpating(self) -> None:
        for i in range(5):
            ev.add_evidence(self.con, self.h, "delegation_exists", f"d{i}", source="free")
        self.assertAlmostEqual(sum_counted(ev.replay(self.con, self.h)), -6)

    def test_role_bound_cap_three_db(self) -> None:
        for i in range(4):
            ev.add_evidence(self.con, self.h, "preparer_on_entries", f"p{i}", source="free")
            ev.add_evidence(self.con, self.h, "keyed_duplicate_invoice", f"k{i}", source="free")
        result = ev.replay(self.con, self.h)
        self.assertAlmostEqual(sum_counted(result), 3)   # repeat caps alone would give 12
        self.assertTrue(any(b.reason and "role-bound" in b.reason for b in result.breakdown))

    def test_role_bound_cap_spares_documents_and_other_kinds(self) -> None:
        ev.add_evidence(self.con, self.h, "preparer_on_entries", "p", source="free", weight_db=6)
        ev.add_evidence(self.con, self.h, "keyed_duplicate_invoice", "k", source="doc")
        ev.add_evidence(self.con, self.h, "double_paid_invoice", "d", source="free")
        self.assertAlmostEqual(sum_counted(ev.replay(self.con, self.h)), 3 + 3 + 5)

    def test_repetition_never_fills_a_slot(self) -> None:
        for i in range(30):
            ev.add_evidence(self.con, self.h, "strong", f"g{i}", source="free", slot="S1")
        result = ev.replay(self.con, self.h)
        self.assertFalse(result.slots["S1"].filled)
        self.assertAlmostEqual(sum_counted(result), 14)
        self.assertIn("claim ignored", result.breakdown[0].reason)


class GateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.con = make_db(350)
        self.addCleanup(self.con.close)
        self.h = ev.get_or_create_hypothesis(self.con, "p-00001", "act", "Party")
        for slot, kind in (("S1", "dup_check_override"), ("S2", "account_holder_match"), ("S3", "stores_log_empty")):
            ev.add_evidence(self.con, self.h, kind, slot, slot=slot, entry_number="E-1", document_id="doc-1")

    def test_accusable_when_all_five_filled(self) -> None:
        self.assertEqual(ev.replay(self.con, self.h).next_empty_slot, "S4")
        ev.add_innocence_checked(self.con, self.h)
        mid = ev.replay(self.con, self.h)
        self.assertEqual((mid.status, mid.next_empty_slot), ("open", "S5"))
        ev.add_citation(self.con, self.h, "E-1", "doc-1")
        result = ev.replay(self.con, self.h)
        self.assertEqual(result.status, "accusable")
        self.assertIsNone(result.next_empty_slot)
        self.assertTrue(all(s.filled and s.evidence_ids for s in result.slots.values()))
        self.assertEqual(ev.sync_status(self.con, self.h), "accusable")

    def test_s4_only_from_innocence_checked(self) -> None:
        ev.add_evidence(self.con, self.h, "weak", "fake_s4", slot="S4", document_id="doc-1")
        self.assertFalse(ev.replay(self.con, self.h).slots["S4"].filled)

    def test_s5_needs_document_and_entry(self) -> None:
        ev.add_evidence(self.con, self.h, "citation", "c1", slot="S5", document_id="doc-1")
        ev.add_evidence(self.con, self.h, "citation", "c2", slot="S5", entry_number="E-1")
        self.assertFalse(ev.replay(self.con, self.h).slots["S5"].filled)

    def test_veto_forces_vetoed(self) -> None:
        ev.add_innocence_checked(self.con, self.h)
        ev.add_citation(self.con, self.h, "E-1", "doc-1")
        before = ev.replay(self.con, self.h)
        self.assertTrue(ev.add_veto(self.con, self.h, "veto_interest_declared", "disclosure:Party",
                                    document_id="doc-9", field_label="Filed on", field_value="2024-01-02"))
        result = ev.replay(self.con, self.h)
        self.assertEqual(result.status, "vetoed")
        self.assertEqual(len(result.vetoes), 1)
        self.assertFalse(result.slots["S4"].filled)
        self.assertAlmostEqual(result.score_db, before.score_db)   # vetoes block, they do not subtract
        self.assertEqual(ev.sync_status(self.con, self.h), "vetoed")

    def test_unknown_veto_kind_is_allowed(self) -> None:
        self.assertTrue(ev.add_veto(self.con, self.h, "veto_something_new", "g"))
        self.assertEqual(ev.replay(self.con, self.h).status, "vetoed")

    def test_sync_keeps_accused(self) -> None:
        self.con.execute("UPDATE hypothesis SET status = 'accused' WHERE id = ?", (self.h,))
        self.assertEqual(ev.sync_status(self.con, self.h), "accused")

    def test_cli_on_missing_dataset(self) -> None:
        with contextlib.redirect_stderr(io.StringIO()):
            self.assertEqual(ev.main(["no_such_dataset_for_tests"]), 1)


if __name__ == "__main__":
    unittest.main()
