"""Tests for engine.detect_docs: each document rule on small in-memory databases."""
import datetime
import sqlite3
import unittest

from engine import db, detect_docs as dd, evidence as ev

A, B, C, D = "p-00001", "p-00002", "p-00003", "p-00004"
E1, E2 = "GJ-1", "GJ-2"


class Case(unittest.TestCase):
    """Builds a database with staff, entries and documents, then runs the rules."""

    def setUp(self) -> None:
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row
        self.con.executescript(db.SCHEMA)
        self.addCleanup(self.con.close)
        names = {A: "Ann A. Alpha", B: "Bob B. Beta", C: "Cy C. Gamma", D: "Di D. Delta"}
        self.con.executemany("INSERT INTO person (person_id, name, role) VALUES (?, ?, ?)",
                             [(p, n, "clerk") for p, n in names.items()] +
                             [(f"p-{i:05d}", f"Filler {i}", None) for i in range(5, 60)])
        self.n = 0

    def entry(self, number: str = E1, kind: str = "ap_invoice", party: str = "Acme Ltd", date: str = "2025-03-10",
              amount: float = 100.0, preparer: str = None, approver: str = None, employee: str = None,
              ref: str = "INV-1") -> str:
        self.con.execute(
            "INSERT INTO entry (entry_number, posting_date, source, amount, preparer_id, approver_id, party_name,"
            " ref, employee_id, memo_kind) VALUES (?,?,?,?,?,?,?,?,?,?)",
            (number, date, "Any", amount, preparer, approver, party, ref, employee, kind))
        return number

    def doc(self, kind: str, fields, entries=(E1,), parsed: int = 1) -> str:
        """fields: (label, value) or (label, value, row_index) or (label, value, row_index, section)."""
        self.n += 1
        doc_id = f"doc-{self.n:03d}"
        self.con.execute("INSERT INTO document (document_id, kind, filename, parsed) VALUES (?,?,?,?)",
                         (doc_id, kind, doc_id + ".html", parsed))
        for number in entries:
            self.con.execute("INSERT INTO entry_document VALUES (?, ?)", (number, doc_id))
        pattern = dd.load.PERSON_ID_RE
        for f in fields:
            label, value = f[0], f[1]
            row = f[2] if len(f) > 2 else None
            section = f[3] if len(f) > 3 else ""
            found = pattern.search(value or "")
            self.con.execute("INSERT INTO doc_field (document_id, section, row_index, label, value, person_id)"
                             " VALUES (?,?,?,?,?,?)", (doc_id, section, row, label, value,
                                                       found.group(0) if found else None))
        return doc_id

    def run_rules(self) -> dd.Engine:
        return dd.run(self.con)

    def rows(self, **where) -> list:
        sql = "SELECT e.*, h.person_id, h.act, h.party FROM evidence e JOIN hypothesis h ON h.id = e.hypothesis_id"
        out = [r for r in self.con.execute(sql)]
        return [r for r in out if all(r[k] == v for k, v in where.items())]

    def replay(self, person: str) -> ev.Replay:
        hid = self.con.execute("SELECT id FROM hypothesis WHERE person_id = ?", (person,)).fetchone()[0]
        return ev.replay(self.con, hid, culprits=6)

    def blanks(self, kind: str, label: str, count: int = 5) -> None:
        """Peer documents on other entries where `label` is blank."""
        for _i in range(count):
            self.doc(kind, [(label, "None recorded")], entries=())


class Helpers(unittest.TestCase):
    def test_money(self) -> None:
        self.assertEqual(dd.to_money("USD 18,369.73"), 18369.73)
        self.assertEqual(dd.to_money("USD -3,407.13"), -3407.13)
        self.assertEqual(dd.to_money("(12.50)"), -12.5)
        self.assertEqual(dd.to_money("268 kg"), 268.0)
        self.assertEqual(dd.to_money("1.234,56"), 1234.56)
        self.assertIsNone(dd.to_money("None recorded"))
        self.assertIsNone(dd.to_money("-"))

    def test_date(self) -> None:
        day = datetime.date(2025, 1, 28)
        for text in ("2025-01-28", "28 Jan 2025", "January 28, 2025", "2025-01-28 09:20"):
            self.assertEqual(dd.to_date(text), day)
        self.assertIsNone(dd.to_date("soon"))

    def test_normalise(self) -> None:
        self.assertEqual(dd.norm_address("12 Mill St.; Tolland"), dd.norm_address("12 mill street, TOLLAND"))
        self.assertEqual(dd.norm_account("acct-12 34"), "ACCT1234")
        self.assertEqual(dd.norm_name("Ann A. Alpha"), "ann a alpha")
        self.assertEqual(dd.has_word("check overridden by", ["overridden"]), "overridden")
        self.assertIsNone(dd.has_word("manual_journals", ["manual"]))


class RareActor(Case):
    def test_usually_blank_field_naming_a_person_fills_s1(self) -> None:
        self.entry()
        self.blanks("voucher", "Recorded by")
        doc = self.doc("voucher", [("Journal entry", E1), ("Recorded by", f"Ann A. Alpha ({A})")])
        self.run_rules()
        [row] = self.rows(kind="rare_actor")
        self.assertEqual((row["person_id"], row["act"], row["party"], row["slot"]), (A, "payables", "Acme Ltd", "S1"))
        self.assertEqual((row["document_id"], row["field_label"], row["weight_db"]), (doc, "Recorded by", 5))
        result = self.replay(A)
        self.assertTrue(result.slots["S1"].filled and result.slots["S5"].filled)
        self.assertFalse(result.slots["S2"].filled or result.slots["S3"].filled)

    def test_too_few_documents_is_reported_not_guessed(self) -> None:
        self.entry()
        self.blanks("voucher", "Recorded by", 1)
        self.doc("voucher", [("Recorded by", f"Ann A. Alpha ({A})")])
        engine = self.run_rules()
        self.assertEqual(self.rows(), [])
        self.assertTrue(any("not enough documents" in k for k in engine.skipped))

    def test_routine_field_never_fires(self) -> None:
        self.entry()
        for i in range(6):
            self.doc("voucher", [("Prepared by", f"Ann A. Alpha ({A})")], entries=(E1,) if i == 0 else ())
        self.run_rules()
        self.assertEqual(self.rows(slot="S1"), [])

    def test_bypass_label_fires_even_when_every_held_document_has_it(self) -> None:
        self.entry()
        self.entry(E2, party="Other Co")
        for number in (E1, E2):      # we only request suspicious entries, so the field is never blank
            self.doc("voucher", [("Journal entry", number), ("Check overridden by", f"Ann A. Alpha ({A})")], (number,))
        self.run_rules()
        self.assertEqual(len(self.rows(kind="control_bypass", slot="S1")), 2)

    def test_bypass_value_names_actor_through_shared_label_word(self) -> None:
        self.entry()
        self.doc("voucher", [("Journal entry", E1), ("Approval route", "override"),
                             ("Approval recorded by", f"Ann A. Alpha ({A})"), ("Checked by", f"Bob B. Beta ({B})")])
        self.run_rules()
        [row] = self.rows(slot="S1")
        self.assertEqual((row["kind"], row["person_id"], row["weight_db"]), ("control_bypass", A, 7))

    def test_bypass_value_without_actor_is_counted(self) -> None:
        self.entry()
        self.doc("voucher", [("Approval route", "override"), ("Amount", "10.00")])
        engine = self.run_rules()
        self.assertEqual(self.rows(), [])
        self.assertTrue(any("no named actor" in k for k in engine.skipped))

    def test_log_row_joins_the_group_of_the_same_act(self) -> None:
        self.entry()
        self.doc("voucher", [("Journal entry", E1), ("Check overridden by", f"Ann A. Alpha ({A})")])
        self.doc("history", [("Changed by", f"Ann A. Alpha ({A})", 0), ("Record", E1, 0),
                             ("New value", "overridden", 0)])
        self.run_rules()
        top, = self.rows(kind="control_bypass")
        log, = self.rows(kind="logged_bypass")
        self.assertEqual(top["group_key"], log["group_key"])
        counted = [b.counted_db for b in self.replay(A).breakdown if b.kind in ("control_bypass", "logged_bypass")]
        self.assertEqual(sorted(counted), [0.0, 7.0])

    def test_changing_your_own_record_is_not_s1(self) -> None:
        self.entry(kind="expense_claim", party="", employee=A)
        self.doc("history", [("Changed by", f"Ann A. Alpha ({A})", 0), ("Record", A, 0), ("New value", "overridden", 0)])
        self.run_rules()
        [row] = self.rows(person_id=A)
        self.assertEqual((row["kind"], row["slot"]), ("logged_self_service", "none"))


class SelfDealing(Case):
    def test_prepared_and_approved_by_one_person(self) -> None:
        self.entry(kind="wire")
        self.doc("wire_form", [("Journal entry", E1), ("Prepared by", f"Ann A. Alpha ({A})"),
                               ("Approved by", f"Ann A. Alpha ({A})")])
        self.run_rules()
        [row] = self.rows(kind="sod_prepared_and_approved")
        self.assertEqual((row["slot"], row["person_id"], row["act"]), ("S3", A, "wire"))
        self.assertEqual(self.rows(slot="S1"), [])       # preparing and approving alone never fills S1

    def test_different_people_do_not_fire(self) -> None:
        self.entry()
        self.doc("wire_form", [("Prepared by", f"Ann A. Alpha ({A})"), ("Approved by", f"Bob B. Beta ({B})")])
        self.run_rules()
        self.assertEqual(self.rows(), [])

    def test_requested_and_accepted_with_empty_log(self) -> None:
        self.entry()
        self.con.execute("INSERT INTO disclosure VALUES ('2020-01-01', ?, 'Someone Else', NULL, 'x')", (D,))
        self.doc("order", [("Journal entry", E1), ("Requested by", f"Ann A. Alpha ({A})")])
        self.doc("receipt", [("Journal entry", E1), ("Accepted by", f"Ann A. Alpha ({A})"),
                             ("Stores log entry", "None recorded", 0), ("Logged by", "-", 0)])
        self.run_rules()
        kinds = {r["kind"]: r["slot"] for r in self.rows(person_id=A)}
        self.assertEqual(kinds["sod_requested_and_accepted"], "S3")
        self.assertEqual(kinds["accepted_without_log"], "S1")
        self.assertEqual(kinds["stores_log_empty"], "S3")
        result = self.replay(A)
        self.assertTrue(result.slots["S1"].filled and result.slots["S3"].filled and result.slots["S4"].filled)
        self.assertEqual(result.status, "open")          # S2 is empty: never accusable on this alone

    def test_independent_logger_cancels(self) -> None:
        self.entry()
        self.doc("order", [("Requested by", f"Ann A. Alpha ({A})")])
        self.doc("receipt", [("Accepted by", f"Ann A. Alpha ({A})"), ("Stores log entry", "2025-03-09", 0),
                             ("Logged by", f"Bob B. Beta ({B})", 0)])
        engine = self.run_rules()
        self.assertEqual(self.rows(), [])
        self.assertTrue(any("cancelled by an independent person" in k for k in engine.skipped))

    def test_services_need_no_log(self) -> None:
        self.entry()
        self.doc("order", [("Requested by", f"Ann A. Alpha ({A})")])
        self.doc("receipt", [("Category", "services"), ("Accepted by", f"Ann A. Alpha ({A})"),
                             ("Stores log entry", "None recorded", 0)])
        self.run_rules()
        self.assertEqual({r["slot"] for r in self.rows()}, {"none"})


class Collisions(Case):
    def personnel(self, person: str = B, account: str = "ACCT-900", home: str = "9 Elm Road; Tolland",
                  entries=()) -> str:
        name = self.con.execute("SELECT name FROM person WHERE person_id = ?", (person,)).fetchone()[0]
        return self.doc("personnel_file", [("Person ID", person), ("Employee", name), ("Home address", home),
                                           ("Payroll account", account),
                                           ("Contact", "Rex R. Relative", 0, "Emergency contacts"),
                                           ("Address", "4 Oak Lane; Dunmore", 0, "Emergency contacts")], entries)

    def test_supplier_paid_into_an_employee_account(self) -> None:
        self.entry()
        self.personnel()
        doc = self.doc("payment", [("Journal entry", E1), ("Beneficiary name", "Acme Ltd"),
                                   ("Beneficiary account", "ACCT-900")])
        self.run_rules()
        [row] = self.rows(kind="shared_account")
        self.assertEqual((row["person_id"], row["slot"], row["document_id"], row["party"]), (B, "S2", doc, "Acme Ltd"))
        self.assertTrue(self.replay(B).slots["S2"].filled)

    def test_actor_and_beneficiary_are_linked_both_ways(self) -> None:
        self.entry()
        self.personnel()
        self.doc("payment", [("Journal entry", E1), ("Beneficiary name", "Acme Ltd"),
                             ("Beneficiary account", "ACCT-900"),
                             ("Beneficiary account keyed manually by", f"Ann A. Alpha ({A})")])
        self.run_rules()
        self.assertEqual(len(self.rows(kind="benefit_link", person_id=A)), 1)
        self.assertEqual(len(self.rows(kind="actor_link", person_id=B)), 1)
        self.assertIn(B, self.rows(kind="benefit_link")[0]["note"])

    def test_account_holder_and_address_of_a_counterparty_account(self) -> None:
        self.entry()
        self.personnel(account="ACCT-111")
        self.doc("payment", [("Beneficiary name", "Acme Ltd"), ("Beneficiary account", "ACCT-555")])
        self.doc("account_holder", [("Account", "ACCT-555"), ("Account holder", "Bob B. Beta"),
                                    ("Holder address", "9 Elm Rd, Tolland")])
        self.run_rules()
        kinds = {r["kind"] for r in self.rows(person_id=B, slot="S2")}
        self.assertEqual(kinds, {"account_holder_is_staff", "address_is_staff"})

    def test_employee_own_account_at_own_address_is_nothing(self) -> None:
        self.entry(kind="payroll", party="", employee=B)
        self.personnel(account="ACCT-111", entries=(E1,))
        self.doc("account_holder", [("Account", "ACCT-111"), ("Account holder", "Bob B. Beta"),
                                    ("Holder address", "9 Elm Road; Tolland"), ("First payment", E1)])
        self.run_rules()
        self.assertEqual(self.rows(slot="S2"), [])

    def test_payroll_account_held_by_another_staff_member(self) -> None:
        self.entry(kind="payroll", party="", employee=B)
        self.personnel(account="ACCT-111", entries=(E1,))
        self.personnel(person=C, account="ACCT-333", home="1 Far Street; Away")
        self.doc("account_holder", [("Account", "ACCT-111"), ("Account holder", "Cy C. Gamma"),
                                    ("Holder address", "1 Far Street; Away")])
        self.run_rules()
        [row] = self.rows(slot="S2", kind="account_holder_is_staff")
        self.assertEqual((row["person_id"], row["act"]), (C, "payroll"))
        [row] = self.rows(slot="S2", kind="address_is_staff")
        self.assertIn("used to pay Bob B. Beta", row["note"])

    def test_holder_name_without_a_matching_address_is_only_a_lead(self) -> None:
        # review C2: an exact-name namesake at another address must not fill S2
        self.entry(kind="payroll", party="", employee=B)
        self.personnel(account="ACCT-111", entries=(E1,))
        self.personnel(person=C, account="ACCT-333", home="5 Near Road; Here")
        self.doc("account_holder", [("Account", "ACCT-111"), ("Account holder", "Cy C. Gamma"),
                                    ("Holder address", "1 Far Street; Away")])
        self.run_rules()
        self.assertEqual(self.rows(slot="S2"), [])
        [row] = self.rows(person_id=C, kind="owner_name_only")
        self.assertIn("not on their personnel file", row["note"])

    def test_registry_owner_needs_an_address_to_fill_s2(self) -> None:
        self.entry()
        self.personnel()
        self.doc("registry", [("Entity", "Acme Ltd"), ("Registered address", "77 Other Way; Elsewhere"),
                              ("Name", "Bob B. Beta", 0, "Members"), ("Name", "Zed Beta", 1, "Members")])
        self.run_rules()
        [row] = self.rows(person_id=B)
        self.assertEqual((row["kind"], row["slot"]), ("owner_name_only", "none"))
        self.assertIn("needs corroboration", row["note"])

    def test_registry_owner_with_matching_address_fills_s2(self) -> None:
        self.entry()
        self.personnel()
        self.doc("registry", [("Entity", "Acme Ltd"), ("Registered address", "9 Elm Road, Tolland"),
                              ("Name", "Bob B. Beta", 0, "Directors and officers")])
        self.run_rules()
        kinds = {r["kind"]: r["slot"] for r in self.rows(person_id=B) if r["slot"] == "S2"}
        self.assertEqual(kinds, {"owner_is_staff": "S2", "address_is_staff": "S2"})

    def test_registry_owner_who_is_a_staff_contact_is_only_a_lead(self) -> None:
        self.entry()
        self.personnel()
        self.doc("registry", [("Entity", "Acme Ltd"), ("Name", "Rex R. Relative", 0, "Shareholders")])
        self.run_rules()
        [row] = self.rows()
        self.assertEqual((row["person_id"], row["kind"], row["slot"]), (B, "owner_is_staff_contact", "none"))

    def test_registered_address_equal_to_emergency_contact_address(self) -> None:
        self.entry()
        self.personnel()
        self.doc("vendor_master", [("Name", "Acme Ltd", 0), ("Registered address", "4 Oak Ln; Dunmore", 0)])
        self.run_rules()
        [row] = self.rows(slot="S2")
        self.assertEqual((row["person_id"], row["kind"]), (B, "address_is_staff"))
        self.assertIn("emergency-contact", row["note"])

    def test_paid_account_differs_from_master(self) -> None:
        self.entry()
        self.doc("vendor_master", [("Name", "Acme Ltd", 0), ("Remittance account", "ACCT-1", 0)])
        self.doc("payment", [("Journal entry", E1), ("Supplier", "Acme Ltd (supplier-1)"),
                             ("Beneficiary account", "ACCT-2"),
                             ("Beneficiary account keyed manually by", f"Ann A. Alpha ({A})")])
        self.run_rules()
        [row] = self.rows(kind="paid_account_not_master")
        self.assertEqual((row["person_id"], row["slot"], row["field_value"]), (A, "S3", "ACCT-2"))

    def test_paid_account_without_master_is_counted(self) -> None:
        self.entry()
        self.doc("payment", [("Beneficiary name", "Acme Ltd"), ("Beneficiary account", "ACCT-2")])
        engine = self.run_rules()
        self.assertTrue(any("no master record" in k for k in engine.skipped))


class Contradictions(Case):
    def actor(self, number: str = E1) -> None:
        """Give `number` a hypothesis so entry-level facts have somewhere to attach."""
        kind = f"voucher_{number}"       # one kind per entry: the field stays non-routine
        self.doc(kind, [("Journal entry", number), ("Check overridden by", f"Ann A. Alpha ({A})")], (number,))

    def test_order_and_invoice_totals_disagree(self) -> None:
        self.entry()
        self.actor()
        self.doc("order", [("Order total", "USD 100.00")])
        self.doc("invoice", [("Total due", "USD 150.00")])
        self.run_rules()
        [row] = self.rows(kind="amount_mismatch")
        self.assertEqual((row["slot"], row["person_id"]), ("S3", A))

    def test_receipt_total_matches_no_claim_line(self) -> None:
        self.entry(kind="expense_claim", party="", employee=B)
        self.actor()
        self.doc("claim", [("Claimed", "50.00", 0), ("Claimed", "20.00", 1)])
        self.doc("receipt", [("Total", "USD 20.00")])
        self.doc("receipt", [("Total", "USD 35.00")])
        self.run_rules()
        [row] = self.rows(kind="receipt_total_mismatch")
        self.assertEqual(row["field_value"], "USD 35.00")

    def test_shipped_in_a_later_month_than_posted(self) -> None:
        self.entry(kind="sales_invoice", date="2025-03-31")
        self.entry(E2, kind="sales_invoice", date="2025-03-10", party="Other Co")
        self.actor()
        self.actor(E2)
        self.doc("dispatch", [("Shipped on", "2025-04-02", 0)])
        self.doc("dispatch", [("Shipped on", "2025-03-12", 0)], (E2,))
        self.run_rules()
        [row] = self.rows(kind="shipped_after_posting")
        self.assertEqual(row["entry_number"], E1)

    def test_counted_differs_from_book(self) -> None:
        self.entry(kind="stock_count", party="")
        self.actor()
        self.doc("count_sheet", [("Journal entry", E1), ("Book quantity", "10", 0), ("Counted quantity", "10", 0),
                                 ("Book quantity", "8", 1), ("Counted quantity", "5", 1)])
        self.run_rules()
        [row] = self.rows(kind="quantity_mismatch")
        self.assertIn("1 of 2", row["note"])

    def test_fact_without_hypothesis_is_reported(self) -> None:
        self.entry()
        self.doc("order", [("Order total", "100.00")])
        self.doc("invoice", [("Total due", "150.00")])
        engine = self.run_rules()
        self.assertEqual(self.rows(), [])
        self.assertTrue(any("no hypothesis has an act or benefit link" in k for k in engine.skipped))

    def test_rule_that_fires_almost_everywhere_is_suppressed(self) -> None:
        for i in range(5):
            number = self.entry(f"GJ-{i + 10}", party=f"Party {i}", amount=100.0)
            self.actor(number)
            self.doc("voucher2", [("Journal entry", number), ("Invoice amount", "107.00")], (number,))
        engine = self.run_rules()
        self.assertEqual(self.rows(kind="ledger_amount_mismatch"), [])
        self.assertTrue(any("SUPPRESSED" in k for k in engine.skipped))

    def test_missing_document_kind_among_peers(self) -> None:
        for i in range(6):
            number = self.entry(f"GJ-{i + 10}", kind="wire", party=f"Party {i}")
            self.actor(number)
            if i:
                self.doc("contract", [("Signed on", "2025-01-01")], (number,))
        self.run_rules()
        [row] = self.rows(kind="missing_peer_record")
        self.assertEqual((row["entry_number"], row["slot"]), ("GJ-10", "S3"))
        self.assertIn("contract", row["note"])


class Vetoes(Case):
    def actor(self, person: str = A) -> None:
        name = self.con.execute("SELECT name FROM person WHERE person_id = ?", (person,)).fetchone()[0]
        self.doc("voucher", [("Journal entry", E1), ("Check overridden by", f"{name} ({person})")])

    def test_clear_checks_fill_s4(self) -> None:
        self.entry()
        self.con.execute("INSERT INTO disclosure VALUES ('2020-01-01', ?, 'Someone Else', NULL, 'x')", (D,))
        self.actor()
        self.run_rules()
        result = self.replay(A)
        self.assertTrue(result.slots["S4"].filled)
        note = self.rows(kind="innocence_checked")[0]["note"]
        for check in ("interest declared", "duplicate voided", "delegation", "red flag", "bank change"):
            self.assertIn(check, note)

    def test_missing_disclosure_register_blocks_s4(self) -> None:
        self.entry()
        self.actor()
        engine = self.run_rules()
        self.assertFalse(self.replay(A).slots["S4"].filled)
        self.assertIn("disclosures register", engine.pending[0][1])
        self.assertEqual(len(self.rows(kind="innocence_pending")), 1)

    def test_interest_declared_before_first_entry(self) -> None:
        self.entry()
        self.con.execute("INSERT INTO disclosure VALUES ('2024-01-01', ?, 'ACME LTD', NULL, 'owner')", (A,))
        self.actor()
        self.run_rules()
        result = self.replay(A)
        self.assertEqual(result.status, "vetoed")
        self.assertEqual(self.rows(slot="veto")[0]["kind"], "veto_interest_declared")

    def test_interest_declared_too_late_is_no_veto(self) -> None:
        self.entry()
        self.con.execute("INSERT INTO disclosure VALUES ('2025-06-01', ?, 'Acme Ltd', NULL, 'owner')", (A,))
        self.actor()
        self.run_rules()
        self.assertEqual(self.rows(slot="veto"), [])
        self.assertIn("not before the first entry", self.rows(kind="innocence_checked")[0]["note"])

    def test_duplicate_later_voided(self) -> None:
        self.entry()
        self.entry(E2, kind="ap_adjustment", date="2025-03-20")
        self.con.execute("INSERT INTO disclosure VALUES ('2020-01-01', ?, 'X', NULL, 'x')", (D,))
        self.actor()
        self.run_rules()
        self.assertEqual([r["kind"] for r in self.rows(slot="veto")], ["veto_duplicate_reversed"])

    def test_earlier_void_does_not_cover_a_later_copy(self) -> None:
        self.entry()
        self.entry(E2, kind="ap_adjustment", date="2025-02-01")
        self.con.execute("INSERT INTO disclosure VALUES ('2020-01-01', ?, 'X', NULL, 'x')", (D,))
        self.actor()
        self.run_rules()
        self.assertEqual(self.rows(slot="veto"), [])

    def delegation_case(self, preparer: str) -> None:
        self.entry(kind="wire", preparer=preparer, approver=A)
        self.con.execute("INSERT INTO disclosure VALUES ('2020-01-01', ?, 'X', NULL, 'x')", (D,))
        self.con.execute("INSERT INTO delegation VALUES (?, ?, '2025-01-01', '2025-12-31', 'journals')", (D, A))
        self.doc("voucher", [("Journal entry", E1), ("Approval route", "override"),
                             ("Approval recorded by", f"Ann A. Alpha ({A})")])

    def test_delegation_covers_an_approval_of_someone_elses_entry(self) -> None:
        self.delegation_case(preparer=B)
        self.run_rules()
        self.assertEqual([r["kind"] for r in self.rows(slot="veto")], ["veto_delegation_covers"])

    def test_delegation_never_covers_a_self_approved_entry(self) -> None:
        self.delegation_case(preparer=A)
        self.run_rules()
        self.assertEqual(self.rows(slot="veto"), [])
        self.assertIn("approved their own entry", self.rows(kind="innocence_checked")[0]["note"])

    def test_flag_not_shown_to_the_approver(self) -> None:
        self.entry(approver=B)
        self.con.execute("INSERT INTO disclosure VALUES ('2020-01-01', ?, 'X', NULL, 'x')", (D,))
        self.actor()
        ev.add_evidence(self.con, ev.get_or_create_hypothesis(self.con, B, "payables", "Acme Ltd"),
                        "approver_on_entries", "free:approver", source="free")
        engine = self.run_rules()
        self.assertIn("approval record", [t for h, t in engine.pending][0])     # no approval record held yet
        self.doc("approval_record", [("Journal entry", E1), ("Shown to the approver", "supplier invoice INV-1", 0),
                                     ("Shown to the approver", "purchase order PO-1", 1)])
        self.run_rules()
        self.assertEqual(self.replay(B).status, "vetoed")
        self.assertEqual(self.replay(A).status, "open")                         # the actor is not excused

    def test_bystander_approval_does_not_block_the_actors_own_case(self) -> None:
        # A overrode a check on E1 (their own case) and also approved E2, where B overrode a check. Whether B's flag
        # was shown to A on E2 says nothing about A's act on E1, so a missing approval record for E2 must not hold S4.
        self.entry()
        self.entry(E2, approver=A, ref="INV-2")
        self.con.execute("INSERT INTO disclosure VALUES ('2020-01-01', ?, 'X', NULL, 'x')", (D,))
        self.actor()
        name_b = self.con.execute("SELECT name FROM person WHERE person_id = ?", (B,)).fetchone()[0]
        self.doc("voucher", [("Journal entry", E2), ("Check overridden by", f"{name_b} ({B})")], entries=(E2,))
        self.run_rules()
        self.assertTrue(self.replay(A).slots["S4"].filled)
        self.assertEqual(self.rows(slot="veto"), [])

    def test_flag_that_was_shown_is_no_veto(self) -> None:
        self.entry(approver=B)
        self.con.execute("INSERT INTO disclosure VALUES ('2020-01-01', ?, 'X', NULL, 'x')", (D,))
        self.actor()
        ev.get_or_create_hypothesis(self.con, B, "payables", "Acme Ltd")
        self.doc("approval_record", [("Shown to the approver", "duplicate check overridden by the clerk", 0)])
        self.run_rules()
        self.assertEqual(self.rows(slot="veto"), [])

    def bank_change(self, with_request: bool, with_mail: bool) -> None:
        self.entry(kind="payroll", party="", employee=B)
        self.blanks("history", "Changed by")
        self.doc("history", [("Changed by", f"Ann A. Alpha ({A})", 0), ("Record", B, 0),
                             ("Old value", "ACCT-1", 0), ("New value", "ACCT-2", 0)])
        self.doc("payslip", [("Person ID", B), ("Paid to account", "ACCT-1")])
        self.doc("bank_change_register", [("Person ID", B), ("New account", "ACCT-2", 0),
                                          ("Request", "REQ-9" if with_request else "-", 0)])
        if with_mail:
            self.doc("mail", [("From", f"Bob B. Beta ({B})", 0), ("Body", "My bank details changed", 0)])

    def test_documented_bank_change_is_vetoed(self) -> None:
        self.bank_change(with_request=True, with_mail=True)
        self.run_rules()
        self.assertEqual(self.rows(kind="logged_act")[0]["slot"], "S1")
        self.assertEqual(self.replay(A).status, "vetoed")

    def test_bank_change_without_the_employees_message_is_not_vetoed(self) -> None:
        self.bank_change(with_request=True, with_mail=False)
        self.run_rules()
        self.assertEqual(self.rows(slot="veto"), [])
        self.assertEqual(self.replay(A).status, "open")


class RolesAndCitations(Case):
    def test_role_records_for_everyone_else(self) -> None:
        self.entry(preparer=B, approver=C)
        self.con.execute("INSERT INTO access_right VALUES ('clerk', 'Clerk', 'enter supplier invoices')")
        self.blanks("receipt", "Signed off by")
        self.doc("voucher", [("Journal entry", E1), ("Check overridden by", f"Ann A. Alpha ({A})")])
        self.doc("receipt", [("Signed off by", f"Di D. Delta ({D})"), ("Counterparty", f"Bob B. Beta ({B})")])
        self.run_rules()
        hid = self.con.execute("SELECT id FROM hypothesis WHERE person_id = ?", (A,)).fetchone()[0]
        records = {(p, role): verdict for p, role, verdict, _why in ev.role_records(self.con, hid)}
        self.assertEqual(records[(B, "ledger preparer")], "did_their_job")      # holds the right to enter invoices
        self.assertEqual(records[(B, "mentioned")], "did_their_job")
        self.assertEqual(records[(C, "ledger approver")], "open")               # no approval limit for the role
        self.assertEqual(records[(D, "signed off by")], "open")                 # has a non-routine act of their own
        self.assertNotIn(A, {p for p, _role in records})

    def test_citations_only_for_linked_pairs(self) -> None:
        self.entry()
        doc = self.doc("voucher", [("Journal entry", E1), ("Check overridden by", f"Ann A. Alpha ({A})")])
        self.run_rules()
        [row] = self.rows(kind="citation")
        self.assertEqual((row["entry_number"], row["document_id"], row["slot"]), (E1, doc, "S5"))

    def test_second_run_writes_nothing_new(self) -> None:
        self.entry(approver=B)
        self.con.execute("INSERT INTO disclosure VALUES ('2020-01-01', ?, 'X', NULL, 'x')", (D,))
        self.doc("voucher", [("Journal entry", E1), ("Check overridden by", f"Ann A. Alpha ({A})")])
        self.doc("order", [("Order total", "1.00")])
        self.doc("invoice", [("Total due", "2.00")])
        first = self.run_rules()
        count = self.con.execute("SELECT COUNT(*) FROM evidence").fetchone()[0]
        roles = self.con.execute("SELECT COUNT(*) FROM role_record").fetchone()[0]
        second = self.run_rules()
        self.assertGreater(first.new_rows, 0)
        self.assertEqual(second.new_rows, 0)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM evidence").fetchone()[0], count)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM role_record").fetchone()[0], roles)
        self.assertIn("claims that failed verification: 0", dd.summary(self.con, second))


class VerifyClaim(Case):
    def setUp(self) -> None:
        super().setUp()
        self.entry()
        self.doc_id = self.doc("voucher", [("Journal entry", E1), ("Check overridden by", f"Ann A. Alpha ({A})")])
        self.hid = ev.get_or_create_hypothesis(self.con, A, "payables", "Acme Ltd")

    def claim(self, **changes) -> sqlite3.Row:
        values = dict(slot="S1", entry_number=E1, document_id=self.doc_id, field_label="Check overridden by",
                      field_value=f"Ann A. Alpha ({A})", source="doc")
        values.update(changes)
        self.n += 1
        ev.add_evidence(self.con, changes.get("hid", self.hid), "strong", f"g{self.n}",
                        **{k: v for k, v in values.items() if k != "hid"})
        return self.con.execute("SELECT * FROM evidence ORDER BY id DESC LIMIT 1").fetchone()

    def test_good_claim(self) -> None:
        self.assertEqual(dd.verify_claim(self.con, self.claim()), (True, "ok"))
        self.assertEqual(dd.failed_claims(self.con), [])

    def test_document_not_held(self) -> None:
        ok, why = dd.verify_claim(self.con, self.claim(document_id="doc-missing", entry_number=None))
        self.assertFalse(ok)
        self.assertIn("not held", why)

    def test_label_or_value_not_on_document(self) -> None:
        self.assertIn("is not on document", dd.verify_claim(self.con, self.claim(field_label="Invented by"))[1])
        self.assertIn("is not", dd.verify_claim(self.con, self.claim(field_value="Someone else"))[1])

    def test_person_not_on_the_field(self) -> None:
        other = ev.get_or_create_hypothesis(self.con, B, "payables", "Acme Ltd")
        ok, why = dd.verify_claim(self.con, self.claim(hid=other))
        self.assertFalse(ok)
        self.assertIn("is not named", why)
        self.assertEqual(len(dd.failed_claims(self.con)), 1)

    def test_s2_needs_no_person_id_but_needs_the_field(self) -> None:
        self.assertTrue(dd.verify_claim(self.con, self.claim(slot="S2", field_label="Journal entry",
                                                             field_value=E1))[0])
        self.assertFalse(dd.verify_claim(self.con, self.claim(slot="S3", entry_number="GJ-other"))[0])

    def test_rows_outside_s1_to_s3_pass(self) -> None:
        self.assertTrue(dd.verify_claim(self.con, self.claim(slot="none", document_id=None, field_label=None,
                                                             field_value=None, source="free"))[0])


class RecallRules(Case):
    """Step 3 (28 Nov night): the generic chains behind the six practice culprits, each with its innocent twin."""

    def personnel(self, person: str, home: str, account: str = "") -> str:
        name = self.con.execute("SELECT name FROM person WHERE person_id = ?", (person,)).fetchone()[0]
        fields = [("Person ID", person), ("Employee", name), ("Home address", home)]
        if account:
            fields.append(("Payroll account", account))
        return self.doc("personnel_file", fields, ())

    def register(self) -> None:
        self.con.execute("INSERT INTO disclosure VALUES ('2020-01-01', ?, 'Unrelated Co', NULL, 'x')", (D,))

    def test_payee_first_paid_to_an_employees_payroll_is_their_account(self):
        # Merwell: the wire payee's account was first used for her own payroll (free ledger lookup)
        self.entry("GJ-9", kind="payroll", party="", employee=A)
        self.entry(E1, kind="wire", party="Lorford Counsel", preparer=A, approver=A)
        self.doc("wire_instruction", [("Journal entry", E1), ("Beneficiary name", "Lorford Counsel"),
                                      ("Beneficiary account", "ACCT-1")])
        self.doc("payee_setup", [("Account", "ACCT-1"), ("Payee name as keyed", "Lorford Counsel"),
                                 ("First payment", "GJ-9")])
        self.run_rules()
        [row] = self.rows(person_id=A, kind="shared_account")
        self.assertEqual((row["slot"], row["party"]), ("S2", "Lorford Counsel"))
        self.assertIn("its first payment GJ-9 was their payroll", row["note"])

    def test_first_payment_to_a_counterparty_is_no_staff_link(self):
        self.entry("GJ-9", kind="wire", party="Lormont Planning")
        self.entry(E1, kind="wire", party="Lormont Planning", preparer=A, approver=A)
        self.doc("wire_instruction", [("Journal entry", E1), ("Beneficiary name", "Lormont Planning"),
                                      ("Beneficiary account", "ACCT-1")])
        self.doc("payee_setup", [("Account", "ACCT-1"), ("Payee name as keyed", "Lormont Planning"),
                                 ("First payment", "GJ-9")])
        self.run_rules()
        self.assertEqual(self.rows(slot="S2"), [])

    def ghost(self, ghost_home: str) -> None:
        # Fairmore: A created employee C's record; C's pay goes to an account first used for A's payroll
        self.entry("GJ-8", kind="payroll", party="", employee=A)
        self.entry(E1, kind="payroll", party="", employee=C)
        self.personnel(A, "9 Elm Road; Tolland")
        self.personnel(C, ghost_home)
        self.blanks("history", "Changed by")
        self.doc("history", [("Journal entry", E1), ("Changed by", f"Ann A. Alpha ({A})", 0), ("Record", C, 0),
                             ("Field", "record", 0), ("New value", "created", 0)])
        self.doc("payslip", [("Person ID", C), ("Paid to account", "ACCT-7")])
        self.doc("payee_setup", [("Account", "ACCT-7"), ("Payee name as keyed", "name as keyed on the payment"),
                                 ("First payment", "GJ-8")])

    def test_ghost_paid_into_the_creators_account(self):
        self.ghost("1 Nowhere Lane; Faketon")
        self.run_rules()
        kinds = {r["kind"]: r["slot"] for r in self.rows(person_id=A)}
        self.assertEqual(kinds.get("shared_account"), "S2")
        self.assertEqual(kinds.get("account_shared_between_staff"), "S3")
        self.assertEqual(kinds.get("logged_act"), "S1")
        self.assertEqual(self.replay(A).status, "accusable")
        self.assertNotIn("account_holder_differs", kinds)   # template text is not a holder name

    def test_two_staff_of_one_household_sharing_an_account_is_not_a_ghost(self):
        self.ghost("9 Elm Road; Tolland")
        self.run_rules()
        kinds = {r["kind"]: r["slot"] for r in self.rows(person_id=A)}
        self.assertEqual(kinds.get("shared_account_household"), "none")
        self.assertNotIn("account_shared_between_staff", kinds)
        self.assertNotEqual(self.replay(A).status, "accusable")

    def diverted(self, holder: str) -> None:
        # Northwood: B filed a bank notice switching the supplier's account to one held by someone else
        self.con.execute("INSERT INTO supplier VALUES ('supplier-1', 'Acme Ltd', 'services', NULL)")
        self.entry(preparer=C)
        self.register()
        self.blanks("history", "Changed by")
        self.doc("history", [("Journal entry", E1), ("Changed by", f"Bob B. Beta ({B})", 0), ("Record", "supplier-1", 0),
                             ("Field", "bank_notice", 0), ("New value", "ACCT-9", 0)])
        self.doc("payment_instruction", [("Journal entry", E1), ("Supplier", "Acme Ltd (supplier-1)"),
                                         ("Beneficiary account", "ACCT-9")])
        self.doc("account_holder", [("Account", "ACCT-9"), ("Account holder", holder)])

    def test_supplier_account_switched_to_an_individual(self):
        self.diverted("Maria A. Weswell")
        self.run_rules()
        kinds = {r["kind"]: r["slot"] for r in self.rows(person_id=B)}
        self.assertEqual(kinds.get("diverted_to_other_holder"), "S2")
        self.assertEqual(kinds.get("account_holder_not_counterparty"), "S3")
        self.assertEqual(self.rows(person_id=C, slot="S3"), [])           # the clerk who keyed it is a bystander

    def test_genuine_bank_change_to_the_suppliers_own_account(self):
        self.diverted("ACME Limited")
        self.run_rules()
        self.assertEqual(self.rows(kind="diverted_to_other_holder"), [])
        self.assertEqual(self.rows(kind="account_holder_not_counterparty"), [])

    def test_approval_recorded_under_someone_elses_identity(self):
        # Halworth: the change log shows A recorded the approval "as" B; B is cleared, A gets S1
        self.entry(kind="wire", preparer=A, approver=B)
        ev.get_or_create_hypothesis(self.con, B, "wire", "Acme Ltd")   # B's free lead as the ledger approver
        self.doc("history", [("Journal entry", E1), ("Changed by", f"Ann A. Alpha ({A})", 0), ("Field", "approval", 0),
                             ("New value", f"approved as {B}", 0)])
        self.doc("voucher", [("Journal entry", E1), ("Prepared by", f"Ann A. Alpha ({A})"),
                             ("Approved by", f"Bob B. Beta ({B})"), ("Approval route", "override"),
                             ("Approval recorded by", f"Ann A. Alpha ({A})")])
        self.run_rules()
        kinds = {r["kind"]: r["slot"] for r in self.rows(person_id=A)}
        self.assertEqual(kinds.get("impersonated_approval"), "S1")
        self.assertEqual(kinds.get("sod_prepared_and_recorded_approval"), "S3")
        [cleared] = self.rows(person_id=B, kind="impersonated_by_other")
        self.assertLess(cleared["weight_db"], 0)

    def test_self_recorded_approval_names_nobody_else(self):
        self.entry(kind="wire", preparer=A, approver=A)
        self.doc("history", [("Journal entry", E1), ("Changed by", f"Ann A. Alpha ({A})", 0), ("Field", "approval", 0),
                             ("New value", f"approved as {A}", 0)])
        self.run_rules()
        self.assertEqual(self.rows(kind="impersonated_approval"), [])

    def claim(self, lines, receipts) -> None:
        # Merwood: a claim whose receipted lines exceed the receipts
        self.entry(kind="expense_claim", party="", employee=A, amount=sum(a for a, _ in lines))
        self.register()
        cells = [("Person ID", A), ("Reimbursed to account", "ACCT-5")]
        for i, (amount, category) in enumerate(lines):
            cells += [("Category", category, i), ("Claimed", f"{amount:.2f}", i)]
        self.doc("claim_form", cells)
        for total in receipts:
            self.doc("expense_receipt", [("Receipt No.", "R1"), ("Total", total)])

    def test_claim_above_its_receipts(self):
        self.claim([(499.20, "Office and supplies")], ["USD 395.63"])
        self.run_rules()
        kinds = {r["kind"]: r["slot"] for r in self.rows(person_id=A)}
        self.assertEqual((kinds.get("claimed_above_receipts"), kinds.get("reimbursed_to_claimant"),
                          kinds.get("claim_exceeds_receipts")), ("S1", "S2", "S3"))
        self.assertEqual(self.replay(A).status, "accusable")

    def test_allowance_lines_need_no_receipt(self):
        # Dunman's look-alike: a per-diem line without a receipt next to a receipted line that matches
        self.claim([(60.00, "Daily travel allowance - no receipt required"), (35.50, "Taxi")], ["USD 35.50"])
        self.run_rules()
        self.assertEqual(self.rows(kind="claimed_above_receipts"), [])

    def test_unreadable_receipt_is_not_a_missing_one(self):
        # Winley's look-alike: a receipt whose total could not be read
        self.claim([(491.24, "Travel")], ["USD 300.00", "illegible"])
        engine = self.run_rules()
        self.assertEqual(self.rows(kind="claimed_above_receipts"), [])
        self.assertTrue(any("no readable total" in k for k in engine.skipped))


class LabelWording(Case):
    """Another document generator may word fields differently: rules see canonical labels, evidence the original."""

    def test_canonical_labels(self):
        cases = {"Change made by": "changed by", "Modified by": "changed by", "Goods accepted by": "accepted by",
                 "Approval keyed by": "approval recorded by", "Account name": "account holder",
                 "Holder's address": "holder address", "Address (home)": "home address", "Staff number": "person id",
                 "Initial payment": "first payment", "Refund account": "reimbursed to account",
                 "Line amount": "claimed", "Changed record": "record", "Approver": "approved by"}
        for label, canon in cases.items():
            self.assertEqual(dd.canonical_label(label), canon, label)
        for label in ("Recorded by", "Signed off by", "Record type", "Account entered on that payment by",
                      "Duplicate check overridden by", "Payer account", "Approval route", "First paid on"):
            self.assertEqual(dd.canonical_label(label), dd.norm(label), label)   # known or ambiguous: left alone

    def test_reworded_claim_still_proves_and_cites_the_original_label(self):
        self.entry(kind="expense_claim", party="", employee=A, amount=499.20)
        self.con.execute("INSERT INTO disclosure VALUES ('2020-01-01', ?, 'Unrelated Co', NULL, 'x')", (D,))
        self.doc("claim_form", [("Staff ID", A), ("Reimbursement account", "ACCT-5"), ("Category", "Office", 0),
                                ("Amount claimed", "499.20", 0)])
        self.doc("expense_receipt", [("Receipt number", "R1"), ("Grand total", "USD 395.63")])
        self.run_rules()
        [act] = self.rows(person_id=A, kind="claimed_above_receipts")
        self.assertEqual((act["slot"], act["field_label"]), ("S1", "Staff ID"))
        self.assertTrue(dd.verify_claim(self.con, act)[0])
        self.assertEqual(self.replay(A).status, "accusable")


class FinalFamilies(Case):
    """Rules for scheme families practice lacked: incentive-driven sales, reused receipts."""

    def statement(self, target: str, booked: str, payout: str, credited: str, clawback: str = "0.00") -> None:
        self.entry(kind="sales_invoice", party="Quarry Co", amount=40000.0)
        self.con.execute("INSERT INTO disclosure VALUES ('2020-01-01', ?, 'Unrelated Co', NULL, 'x')", (D,))
        self.doc("sales_order", [("Sales order", "SO-1"), ("Sales representative", f"Ann A. Alpha ({A})"),
                                 ("Billing release overridden by", f"Ann A. Alpha ({A})")])
        self.doc("incentive_statement", [("Person ID", A), ("Period", "2025-Q4", 0), ("Target", target, 0),
                                         ("Booked", booked, 0), ("Payout", payout, 0),
                                         ("Credited after the period", credited, 0), ("Clawback due", clawback, 0)])

    def test_payout_that_rests_on_sales_credited_later(self):
        self.statement(target="100000.00", booked="104000.00", payout="5000.00", credited="40000.00")
        self.run_rules()
        kinds = {r["kind"]: r["slot"] for r in self.rows(person_id=A)}
        self.assertEqual(kinds.get("incentive_payout_link"), "S2")
        self.assertEqual(kinds.get("credited_after_payout"), "S3")
        self.assertEqual(kinds.get("control_bypass"), "S1")
        self.assertEqual(self.replay(A).status, "accusable")

    def test_rep_far_above_target_is_cleared_by_the_arithmetic(self):
        self.statement(target="100000.00", booked="180000.00", payout="9000.00", credited="40000.00")
        engine = self.run_rules()
        self.assertEqual(self.rows(kind="incentive_payout_link"), [])
        self.assertTrue(any("cleared by the arithmetic" in k for k in engine.skipped))

    def test_nothing_credited_nothing_contested(self):
        self.statement(target="100000.00", booked="101000.00", payout="5000.00", credited="0.00")
        self.run_rules()
        self.assertEqual(self.rows(kind="incentive_payout_link"), [])
        self.assertEqual(self.rows(kind="credited_after_payout"), [])

    def test_one_receipt_behind_two_claims(self):
        for number in (E1, E2):
            self.entry(number, kind="expense_claim", party="", employee=A, amount=80.0)
            self.doc("claim_form", [("Person ID", A), ("Reimbursed to account", "ACCT-5"), ("Claimed", "80.00", 0)],
                     (number,))
            self.doc("expense_receipt", [("Receipt No.", "R-77"), ("Total", "USD 80.00")], (number,))
        self.run_rules()
        [fact] = self.rows(kind="receipt_reused")              # one receipt, one event on the claimant's case
        self.assertIn("also backs the claim on", fact["note"])
        acts = self.rows(person_id=A, kind="claimed_with_reused_receipt")
        self.assertEqual(({r["entry_number"] for r in acts}, {r["slot"] for r in acts}), ({E1, E2}, {"S1"}))

    def test_same_merchant_amount_with_distinct_receipts_is_fine(self):
        for number, receipt in ((E1, "R-1"), (E2, "R-2")):
            self.entry(number, kind="expense_claim", party="", employee=A, amount=80.0)
            self.doc("claim_form", [("Person ID", A), ("Claimed", "80.00", 0)], (number,))
            self.doc("expense_receipt", [("Receipt No.", receipt), ("Total", "USD 80.00")], (number,))
        self.run_rules()
        self.assertEqual(self.rows(kind="receipt_reused"), [])


class CreativeSchemes(Case):
    """Schemes from Cortea's list and the brainstorm of 28 Nov: each with its decoy."""

    def actor(self, number: str = E1) -> None:
        self.doc(f"voucher_{number}", [("Journal entry", number), ("Check overridden by", f"Ann A. Alpha ({A})")],
                 (number,))

    def test_goods_delivered_to_an_employees_home(self):
        self.entry()
        self.doc("personnel_file", [("Person ID", B), ("Home address", "9 Elm Road; Tolland")], ())
        self.doc("purchase_order", [("Supplier", "Acme Ltd"), ("Delivery address", "9 Elm Road, Tolland")])
        self.run_rules()
        [row] = self.rows(person_id=B, kind="address_is_staff")
        self.assertEqual(row["slot"], "S2")

    def test_one_account_behind_two_vendor_names(self):
        self.entry()
        self.entry(E2, party="Other Co", ref="INV-2")
        self.actor()
        self.doc("payment", [("Journal entry", E1), ("Supplier", "Acme Ltd"), ("Beneficiary account", "ACCT-3")])
        self.doc("payment", [("Journal entry", E2), ("Supplier", "Other Co"), ("Beneficiary account", "ACCT-3")], (E2,))
        self.run_rules()
        [row] = self.rows(kind="account_shared_by_counterparties")
        self.assertEqual((row["person_id"], row["slot"]), (A, "S3"))

    def test_one_vendor_one_account_is_fine(self):
        self.entry()
        self.actor()
        self.doc("payment", [("Journal entry", E1), ("Supplier", "Acme Ltd"), ("Beneficiary account", "ACCT-3")])
        self.doc("vendor_master", [("Name", "Acme Ltd", 0), ("Remittance account", "ACCT-3", 0)])
        self.run_rules()
        self.assertEqual(self.rows(kind="account_shared_by_counterparties"), [])

    def test_account_switched_for_a_window_then_back(self):
        self.entry()
        self.actor()
        self.doc("payment", [("Journal entry", E1), ("Supplier", "Acme Ltd"), ("Beneficiary account", "ACCT-TEMP")])
        self.doc("vendor_change_history", [("Supplier", "Acme Ltd"),
                                           ("Effective on", "2025-01-01", 0), ("New remittance account", "ACCT-REAL", 0),
                                           ("Effective on", "2025-03-01", 1), ("New remittance account", "ACCT-TEMP", 1),
                                           ("Effective on", "2025-04-01", 2), ("New remittance account", "ACCT-REAL", 2)])
        self.run_rules()
        [row] = self.rows(kind="account_switched_and_restored")
        self.assertEqual((row["field_value"], row["slot"]), ("ACCT-TEMP", "S3"))

    def test_bank_statement_movements_are_not_switches(self):
        self.entry()
        self.actor()
        self.doc("payment", [("Journal entry", E1), ("Supplier", "Acme Ltd"), ("Beneficiary account", "ACCT-A")])
        self.doc("bank_statement", [("Date", "2025-01-01", 0), ("Account", "ACCT-A", 0), ("Date", "2025-02-01", 1),
                                    ("Account", "ACCT-B", 1), ("Date", "2025-03-01", 2), ("Account", "ACCT-A", 2)])
        self.run_rules()
        self.assertEqual(self.rows(kind="account_switched_and_restored"), [])

    def paid_after(self, hr_note: str) -> None:
        self.entry(kind="payroll", party="", employee=B, date="2025-06-26")
        self.blanks("history", "Changed by")
        self.doc("history", [("Journal entry", E1), ("Changed by", f"Ann A. Alpha ({A})", 0), ("Record", B, 0),
                             ("Field", "payroll_status", 0), ("New value", "active", 0)])
        self.doc("personnel_file", [("Person ID", B), ("Leave date", "2025-03-31"), ("HR action", hr_note, 0)])

    def test_pay_months_after_the_leave_date(self):
        self.paid_after("None recorded")
        self.run_rules()
        [row] = self.rows(kind="paid_after_leave")
        self.assertEqual((row["person_id"], row["slot"]), (A, "S3"))

    def test_documented_severance_is_not_late_pay(self):
        self.paid_after("Severance agreement HR-59353")
        engine = self.run_rules()
        self.assertEqual(self.rows(kind="paid_after_leave"), [])
        self.assertTrue(any("documented on the personnel file" in k for k in engine.skipped))

    def test_onboarded_the_supplier_and_accepted_its_goods(self):
        self.entry()
        self.doc("history", [("Journal entry", E1), ("Supplier onboarded by", f"Ann A. Alpha ({A})")])
        self.doc("goods_receipt", [("Journal entry", E1), ("Accepted by", f"Ann A. Alpha ({A})"),
                                   ("Stores log entry", "SL-1")])
        self.run_rules()
        self.assertEqual({r["slot"] for r in self.rows(person_id=A, kind="sod_onboarded_and_accepted")}, {"S3"})


class FalseAccusationReview(Case):
    """Regressions from the adversarial review of 28 Nov: planted-innocent patterns that must stay innocent."""

    def personnel(self, person: str, home: str, account: str = "", section_address: tuple = ()) -> str:
        name = self.con.execute("SELECT name FROM person WHERE person_id = ?", (person,)).fetchone()[0]
        fields = [("Person ID", person), ("Employee", name), ("Home address", home)]
        if account:
            fields.append(("Payroll account", account))
        if section_address:
            fields.append(("Address", section_address[1], 0, section_address[0]))
        return self.doc("personnel_file", fields, ())

    def register(self) -> None:
        self.con.execute("INSERT INTO disclosure VALUES ('2020-01-01', ?, 'Unrelated Co', NULL, 'x')", (D,))

    def override(self, person: str = A, number: str = E1) -> None:
        name = self.con.execute("SELECT name FROM person WHERE person_id = ?", (person,)).fetchone()[0]
        self.doc("voucher", [("Journal entry", number), ("Check overridden by", f"{name} ({person})")], (number,))

    def s2_people(self) -> set:
        return {r["person_id"] for r in self.rows(slot="S2")}

    # C1: household member of the paid employee
    def test_household_member_gets_no_s2_from_the_employees_own_account(self) -> None:
        self.entry(kind="payroll", party="", employee=B)
        self.personnel(B, "9 Elm Road; Tolland", "ACCT-111")
        self.personnel(C, "9 Elm Road; Tolland", "ACCT-333")
        self.doc("account_holder", [("Account", "ACCT-111"), ("Account holder", "Bob B. Beta"),
                                    ("Holder address", "9 Elm Road, Tolland")])
        self.run_rules()
        self.assertNotIn(C, self.s2_people())

    # C4: an address on the files of several staff (office, staff housing)
    def test_address_on_many_staff_files_is_only_a_lead(self) -> None:
        self.entry(preparer=A)
        for p in (B, C, D):
            self.personnel(p, "Staff Housing Block A; Wexcombe")
        self.doc("vendor_master", [("Name", "Acme Ltd", 0), ("Registered address", "Staff Housing Block A, Wexcombe", 0)])
        self.run_rules()
        self.assertEqual(self.s2_people(), set())
        self.assertEqual({r["slot"] for r in self.rows(kind="address_shared_by_staff")}, {"none"})

    def test_work_location_is_not_a_household_address(self) -> None:
        self.entry()
        self.personnel(B, "9 Elm Road; Tolland", section_address=("Work location", "1 Office Park; Town"))
        self.doc("supplier_invoice", [("Supplier", "Acme Ltd"), ("Billing address", "1 Office Park, Town")])
        self.run_rules()
        self.assertEqual(self.s2_people(), set())

    # C3: the register spells the supplier differently from the ledger
    def test_interest_declared_under_another_spelling_is_vetoed(self) -> None:
        self.entry()
        self.con.execute("INSERT INTO supplier VALUES ('s-1', 'Acme Limited', 'goods', NULL)")
        self.con.execute("INSERT INTO disclosure VALUES ('2020-01-01', ?, 'Acme Limited', 's-1', 'owner')", (A,))
        self.override()
        self.run_rules()
        self.assertEqual(self.replay(A).status, "vetoed")

    def test_unreadable_filing_date_blocks_s4_without_crashing(self) -> None:
        self.entry()
        self.con.execute("INSERT INTO disclosure VALUES (NULL, ?, 'Acme Ltd', NULL, 'owner')", (A,))
        self.override()
        engine = self.run_rules()
        self.assertFalse(self.replay(A).slots["S4"].filled)
        self.assertTrue(any("no readable filing date" in text for _h, text in engine.pending))

    # H1: delegation veto with the practice layout, an empty register, open-ended dates
    def delegated(self, valid=("2025-01-01", "2025-12-31"), delegation: bool = True) -> None:
        self.entry(kind="wire", preparer=B, approver=A)
        self.register()
        if delegation:
            self.con.execute("INSERT INTO delegation VALUES (?, ?, ?, ?, 'journals')", (D, A, *valid))
        self.doc("voucher", [("Journal entry", E1), ("Approval route", "override"),
                             ("Approval recorded by", f"Ann A. Alpha ({A})")])
        self.blanks("history", "Changed by")
        self.doc("history", [("Changed by", f"Ann A. Alpha ({A})", 0), ("Field", "Approval", 0),
                             ("New value", "approved", 0)])

    def test_delegation_covers_when_the_approval_is_also_in_the_change_log(self) -> None:
        self.delegated()
        self.run_rules()
        self.assertEqual([r["kind"] for r in self.rows(slot="veto")], ["veto_delegation_covers"])

    def test_open_ended_delegation_covers(self) -> None:
        self.delegated(valid=(None, None))
        self.run_rules()
        self.assertEqual([r["kind"] for r in self.rows(slot="veto")], ["veto_delegation_covers"])

    def test_empty_delegation_register_blocks_s4(self) -> None:
        self.delegated(delegation=False)
        engine = self.run_rules()
        self.assertFalse(self.replay(A).slots["S4"].filled)
        self.assertTrue(any("delegation register" in text for _h, text in engine.pending))

    # H2: the adjustment entry itself is held
    def test_held_adjustment_is_the_cover_not_a_gap(self) -> None:
        self.entry(preparer=A)
        self.entry(E2, kind="ap_adjustment", date="2025-03-20", preparer=A)
        self.register()
        self.override()
        self.doc("adjustment_note", [("Journal entry", E2), ("Prepared by", f"Ann A. Alpha ({A})")], (E2,))
        self.run_rules()
        self.assertEqual([r["kind"] for r in self.rows(slot="veto")], ["veto_duplicate_reversed"])

    # H4: an approver whose only own act is the logged approval still needs the approval record
    def test_logged_approval_is_not_the_approvers_own_red_flag(self) -> None:
        self.entry(approver=B)
        self.register()
        self.override(A)
        self.blanks("history", "Changed by")
        self.doc("history", [("Changed by", f"Bob B. Beta ({B})", 0), ("Field", "Approval", 0),
                             ("New value", "approved", 0)])
        engine = self.run_rules()
        self.assertFalse(self.replay(B).slots["S4"].filled)
        self.assertTrue(any("approval record" in text for _h, text in engine.pending))
        self.doc("approval_record", [("Journal entry", E1), ("Shown to the approver", "supplier invoice INV-1", 0)])
        self.run_rules()
        self.assertEqual(self.replay(B).status, "vetoed")

    # H5: the employee's own message is held on another entry
    def test_employee_message_held_on_another_entry_still_counts(self) -> None:
        self.entry(kind="payroll", party="", employee=B)
        self.entry(E2, kind="expense_claim", party="", employee=B)
        self.blanks("history", "Changed by")
        self.doc("history", [("Changed by", f"Ann A. Alpha ({A})", 0), ("Record", B, 0),
                             ("Old value", "ACCT-1", 0), ("New value", "ACCT-2", 0)])
        self.doc("payslip", [("Person ID", B), ("Paid to account", "ACCT-1")])
        self.doc("bank_change_register", [("Person ID", B), ("New account", "ACCT-2", 0), ("Request", "REQ-9", 0)])
        self.doc("mail", [("From", f"Bob B. Beta ({B})", 0), ("Body", "Please use my new account, REQ-9", 0)], (E2,))
        self.run_rules()
        self.assertEqual(self.replay(A).status, "vetoed")

    # H6: one registry extract linked to entries of two suppliers
    def test_registry_counts_only_on_its_own_supplier(self) -> None:
        self.entry(preparer=B)
        self.entry(E2, party="Other Co", preparer=B, ref="INV-2")
        self.personnel(B, "9 Elm Road; Tolland")
        self.doc("registry", [("Entity", "Acme Ltd"), ("Registered address", "9 Elm Road, Tolland"),
                              ("Name", "Bob B. Beta", 0, "Members")], (E1, E2))
        self.run_rules()
        self.assertEqual({r["party"] for r in self.rows(slot="S2")}, {"Acme Ltd"})

    # M1: names that are not acts
    def test_name_in_a_cc_field_is_not_an_act(self) -> None:
        self.entry()
        self.blanks("mail", "Cc")
        self.doc("mail", [("From", f"Bob B. Beta ({B})"), ("Cc", f"Ann A. Alpha ({A})")])
        self.run_rules()
        self.assertEqual(self.rows(person_id=A, slot="S1"), [])

    def test_manual_payment_method_is_not_a_bypass(self) -> None:
        self.entry(kind="ap_payment")
        self.doc("payment_record", [("Journal entry", E1), ("Payment method", "manual cheque"),
                                    ("Payment entered by", f"Ann A. Alpha ({A})")])
        self.run_rules()
        self.assertEqual(self.rows(person_id=A, slot="S1"), [])

    # M3: a contradiction belongs to whoever acted, not to the ledger preparer
    def test_contradiction_does_not_attach_to_a_bystander(self) -> None:
        self.entry(preparer=B)
        self.override(A)
        ev.add_evidence(self.con, ev.get_or_create_hypothesis(self.con, B, "payables", "Acme Ltd"),
                        "preparer_on_entries", "free:prep", source="free")   # B has a lead of their own
        self.doc("order", [("Order total", "USD 100.00")])
        self.doc("invoice", [("Total due", "USD 150.00")])
        self.run_rules()
        self.assertEqual({r["person_id"] for r in self.rows(kind="amount_mismatch")}, {A})

    def test_blank_wordings_beyond_the_configured_list(self) -> None:
        for value in ("—", "nil", "Not logged", "No entry", "None logged"):
            self.assertTrue(dd.is_blank(value), value)
        for value in ("Ann A. Alpha (p-00001)", "manual cheque", "No", "approved"):
            self.assertFalse(dd.is_blank(value), value)
        self.assertEqual(dd.norm_company("ACME Limited."), dd.norm_company("Acme Ltd"))
        self.assertEqual(dd.norm_company("Co"), "co")


if __name__ == "__main__":
    unittest.main()
