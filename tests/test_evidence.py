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


def hold(con: sqlite3.Connection, document_id: str, entry_number: str = "") -> None:
    """Mark a document as held, and as covering `entry_number` when one is given."""
    con.execute("INSERT OR IGNORE INTO document (document_id, kind, filename) VALUES (?, 'test', ?)",
                (document_id, document_id + ".html"))
    if entry_number:
        con.execute("INSERT OR IGNORE INTO entry_document (entry_number, document_id) VALUES (?, ?)",
                    (entry_number, document_id))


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
        for document_id in (voucher, "doc-hist1", "doc-payee1"):
            hold(self.con, document_id, entry)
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


class ReviewRegressionTest(unittest.TestCase):
    """Triggering inputs of the correctness review, findings 1 to 6."""

    def setUp(self) -> None:
        self.con = make_db(350)
        self.addCleanup(self.con.close)
        self.h = ev.get_or_create_hypothesis(self.con, "p-00001", "act")

    def add(self, kind: str, group: str, **kw) -> bool:
        return ev.add_evidence(self.con, self.h, kind, group, **kw)

    def reasons(self, result: ev.Replay) -> dict:
        return {b.kind + ":" + b.slot: b.reason or "" for b in result.breakdown}

    # 1. documents and entries that do not exist
    def test_gate_rejects_documents_not_held(self) -> None:
        for slot, kind in (("S1", "dup_check_override"), ("S2", "account_holder_match"), ("S3", "stores_log_empty")):
            self.add(kind, slot, slot=slot, document_id="nonexistent-doc")
        ev.add_innocence_checked(self.con, self.h)
        self.add("citation", "c", slot="S5", source="free", entry_number="NOPE", document_id="nonexistent-doc")
        result = ev.replay(self.con, self.h)
        self.assertEqual([s for s in ev.SLOTS if result.slots[s].filled], ["S4"])
        self.assertEqual(result.status, "open")
        self.assertEqual(ev.sync_status(self.con, self.h), "open")
        self.assertEqual(sum(1 for b in result.breakdown if b.reason and ev.SLOT_IGNORED in b.reason), 4)
        self.assertIn("not held", self.reasons(result)["dup_check_override:S1"])
        self.assertEqual(ev.rank(self.con)[0].status, "open")   # rank uses the same check

    def test_s5_needs_doc_source_and_entry_document_pair(self) -> None:
        hold(self.con, "doc-1", "E-1")
        hold(self.con, "doc-2")
        self.add("citation", "free", slot="S5", source="free", entry_number="E-1", document_id="doc-1")
        self.add("citation", "other_entry", slot="S5", entry_number="E-2", document_id="doc-1")
        self.add("citation", "unlinked_doc", slot="S5", entry_number="E-1", document_id="doc-2")
        result = ev.replay(self.con, self.h)
        self.assertFalse(result.slots["S5"].filled)
        self.assertIn("not linked", result.breakdown[1].reason)
        ev.add_citation(self.con, self.h, "E-1", "doc-1")
        self.assertTrue(ev.replay(self.con, self.h).slots["S5"].filled)

    def test_implicit_s5_also_needs_a_held_pair(self) -> None:
        hold(self.con, "doc-1", "E-1")
        self.addCleanup(ev.CONFIG.__setitem__, "s5_implicit", ev.CONFIG["s5_implicit"])
        ev.CONFIG["s5_implicit"] = True
        self.add("strong", "g1", entry_number="NOPE", document_id="nonexistent-doc")
        self.assertFalse(ev.replay(self.con, self.h).slots["S5"].filled)
        self.add("strong", "g2", entry_number="E-1", document_id="doc-1")
        self.assertTrue(ev.replay(self.con, self.h).slots["S5"].filled)

    # 2. kinds that can never fill a slot
    def test_role_bound_kind_never_fills_s1(self) -> None:
        hold(self.con, "d")
        for kind in sorted(ev.ROLE_BOUND_KINDS):
            self.add(kind, kind, slot="S1", document_id="d")
        result = ev.replay(self.con, self.h)
        self.assertFalse(result.slots["S1"].filled)
        self.assertIn("never fills S1", result.breakdown[0].reason)

    def test_innocence_checked_needs_slot_s4(self) -> None:
        self.add("innocence_checked", "a", slot="S1")
        self.add("innocence_checked", "b", slot="none")
        result = ev.replay(self.con, self.h)
        self.assertFalse(result.slots["S4"].filled)
        self.assertFalse(result.slots["S1"].filled)
        self.assertTrue(all(ev.SLOT_IGNORED in b.reason for b in result.breakdown))
        self.add("innocence_checked", "c", slot="S4")
        self.assertTrue(ev.replay(self.con, self.h).slots["S4"].filled)

    # 3. mixed signs in one group
    def test_group_keeps_one_winner_per_sign(self) -> None:
        self.add("approval_override_self", "GJ-1")
        self.add("delegation_exists", "GJ-1")
        self.assertAlmostEqual(sum_counted(ev.replay(self.con, self.h)), 7 - 3)
        self.add("exculpating_strong", "GJ-1")
        result = ev.replay(self.con, self.h)
        self.assertEqual([b.counted_db for b in result.breakdown], [7, 0, -8])
        self.assertIn("same event as evidence 3", result.breakdown[1].reason)

    # 4. group rule and repeat cap together
    def test_capped_group_winner_lets_the_next_row_count(self) -> None:
        self.add("dup_check_override", "x1")
        self.add("dup_check_override", "x2")
        self.add("dup_check_override", "ev3")
        self.add("beneficiary_keyed_manually", "ev3")
        result = ev.replay(self.con, self.h)
        self.assertEqual([b.counted_db for b in result.breakdown], [7, 7, 0, 5])
        self.assertAlmostEqual(sum_counted(result), 19)

    def test_group_loser_does_not_use_up_the_repeat_cap(self) -> None:
        self.add("weak", "g1")
        self.add("strong", "g1")
        self.add("weak", "g2")
        self.add("weak", "g3")
        self.assertAlmostEqual(sum_counted(ev.replay(self.con, self.h)), 7 + 3 + 3)

    # 5. a single row is never clipped
    def test_single_row_with_explicit_weight_is_not_clipped(self) -> None:
        self.add("weak", "g1", weight_db=7)
        result = ev.replay(self.con, self.h)
        self.assertEqual(result.breakdown[0].counted_db, 7)
        self.assertIsNone(result.breakdown[0].reason)
        self.add("weak", "g2", weight_db=7)
        self.add("weak", "g3", weight_db=7)
        self.assertAlmostEqual(sum_counted(ev.replay(self.con, self.h)), 14)   # cap is 2 x the largest seen

    # 6. veto rows carry no weight
    def test_veto_row_carries_no_weight(self) -> None:
        self.add("strong", "v", slot="veto")
        self.add("strong", "v2", slot="veto", weight_db=9)
        self.assertEqual([r[0] for r in self.con.execute("SELECT weight_db FROM evidence")], [0.0, 0.0])
        self.con.execute("INSERT INTO evidence (hypothesis_id, kind, slot, weight_db, group_key, source)"
                         " VALUES (?, 'strong', 'veto', 7, 'raw', 'doc')", (self.h,))   # written past add_evidence
        result = ev.replay(self.con, self.h)
        self.assertEqual(result.status, "vetoed")
        self.assertAlmostEqual(sum_counted(result), 0)
        self.assertIn("no weight", result.breakdown[2].reason)

    def test_cli_summary_counts_ignored_slot_claims(self) -> None:
        self.add("dup_check_override", "g", slot="S1", document_id="nonexistent-doc")
        real = (db.db_path, db.connect)
        self.addCleanup(lambda: setattr(db, "db_path", real[0]) or setattr(db, "connect", real[1]))

        class _Exists:
            def exists(self) -> bool:
                return True

        class _KeepOpen:   # main() closes its connection; the test database must survive that
            def __init__(self, con: sqlite3.Connection) -> None:
                self._con = con

            def __getattr__(self, name: str):
                return getattr(self._con, name)

            def close(self) -> None:
                pass

        db.db_path = lambda dataset: _Exists()
        db.connect = lambda dataset: _KeepOpen(self.con)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(ev.main(["any_dataset"]), 0)
        self.assertIn("WARNING: 1 slot claims ignored", out.getvalue())


class GateTest(unittest.TestCase):
    def setUp(self) -> None:
        self.con = make_db(350)
        self.addCleanup(self.con.close)
        self.h = ev.get_or_create_hypothesis(self.con, "p-00001", "act", "Party")
        hold(self.con, "doc-1", "E-1")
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

    def test_reset_keeps_marked_and_requested_hypotheses(self) -> None:
        marked = ev.get_or_create_hypothesis(self.con, "p-00002", "act", "")
        asked = ev.get_or_create_hypothesis(self.con, "p-00003", "act", "")
        self.con.execute("UPDATE hypothesis SET status = 'dropped' WHERE id = ?", (marked,))
        self.con.execute("INSERT INTO request_log (entry_number, hypothesis_id) VALUES ('E-9', ?)", (asked,))
        ev.set_role_record(self.con, self.h, "p-00009", "ledger preparer", "did_their_job")
        self.assertEqual(ev.reset_derived(self.con), (3, 1, 1))
        left = {r[0] for r in self.con.execute("SELECT id FROM hypothesis")}
        self.assertEqual(left, {marked, asked})
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM document").fetchone()[0], 1)

    def fill_rest(self, hid: int, entry: str = "E-1", doc: str = "doc-1") -> None:
        ev.add_innocence_checked(self.con, hid)
        ev.add_citation(self.con, hid, entry, doc)

    def test_placeholder_person_is_never_accusable(self) -> None:
        h = ev.get_or_create_hypothesis(self.con, "party:Acme", "act", "Acme")
        for slot, kind in (("S1", "dup_check_override"), ("S2", "account_holder_match"), ("S3", "stores_log_empty")):
            ev.add_evidence(self.con, h, kind, slot, slot=slot, entry_number="E-1", document_id="doc-1")
        self.fill_rest(h)
        result = ev.replay(self.con, h)
        self.assertTrue(all(s.filled for s in result.slots.values()))
        self.assertEqual(result.status, "open")
        self.assertEqual([r.status for r in ev.rank(self.con) if r.hypothesis_id == h], ["open"])

    def test_no_counterparty_needs_benefit_on_the_act_entry(self) -> None:
        # review C1: S1 on one employee's entry, S2 on another's, S3 on a third must not add up
        h = ev.get_or_create_hypothesis(self.con, "p-00002", "payroll", "")
        for entry, doc in (("E-A", "doc-a"), ("E-B", "doc-b"), ("E-D", "doc-d")):
            hold(self.con, doc, entry)
        ev.add_evidence(self.con, h, "rare_actor", "s1", slot="S1", entry_number="E-A", document_id="doc-a")
        ev.add_evidence(self.con, h, "address_match", "s2", slot="S2", entry_number="E-B", document_id="doc-b")
        ev.add_evidence(self.con, h, "stores_log_empty", "s3", slot="S3", entry_number="E-D", document_id="doc-d")
        self.fill_rest(h, "E-A", "doc-a")
        result = ev.replay(self.con, h)
        self.assertFalse(result.slots["S2"].filled)
        self.assertEqual(result.status, "open")
        self.assertTrue(any(b.reason and "no S1 act on an entry" in b.reason for b in result.breakdown))
        hold(self.con, "doc-b", "E-A")      # the benefit document also belongs to the act's entry: connected
        self.assertTrue(ev.replay(self.con, h).slots["S2"].filled)

    def test_s4_older_than_a_claim_or_a_pending_check_does_not_hold(self) -> None:
        # review H3: a stale S4 from an earlier run must not survive a new claim or a waiting check
        self.fill_rest(self.h)
        self.assertEqual(ev.replay(self.con, self.h).status, "accusable")
        ev.add_evidence(self.con, self.h, "innocence_pending", "pending:x", slot="none", weight_db=0, source="free")
        result = ev.replay(self.con, self.h)
        self.assertEqual((result.slots["S4"].filled, result.status), (False, "open"))
        ev.add_innocence_checked(self.con, self.h, "checked:again")
        self.assertEqual(ev.replay(self.con, self.h).status, "accusable")
        ev.add_evidence(self.con, self.h, "rare_actor", "s1-new", slot="S1", entry_number="E-1", document_id="doc-1")
        self.assertFalse(ev.replay(self.con, self.h).slots["S4"].filled)


if __name__ == "__main__":
    unittest.main()
