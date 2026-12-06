"""Tests for engine.detect_free on small in-memory databases built from engine.db.SCHEMA."""
import io
import random
import sqlite3
import unittest
from contextlib import redirect_stdout
from unittest import mock

from engine import db, detect_free as d, evidence


_OPEN = []


def tearDownModule():
    for con in _OPEN:
        con.close()


class Builder:
    """In-memory database with helpers to add free-data rows."""

    def __init__(self, people: int = 12) -> None:
        self.con = sqlite3.connect(":memory:")
        _OPEN.append(self.con)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(db.SCHEMA)
        self.n = 0
        for i in range(1, people + 1):
            self.person(f"u-{i:03d}")

    def person(self, pid, title="Operator", role=None):
        self.con.execute("INSERT OR REPLACE INTO person (person_id, employee_no, name, title, role) VALUES (?,?,?,?,?)",
                         (pid, pid[2:], f"Person {pid}", title, role))

    def entry(self, kind, amount, day="2025-03-10", prep=None, appr=None, party=None, party_id=None,
              ref=None, emp=None, memo="", source="Src", lines=None):
        self.n += 1
        number = f"E{self.n:05d}"
        self.con.execute(
            "INSERT INTO entry (entry_number, posting_date, source, memo, amount, preparer_id, approver_id,"
            " party_name, party_id, ref, employee_id, memo_kind) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (number, day, source, memo, amount, prep, appr, party, party_id, ref, emp, kind))
        for i, (account, debit, credit) in enumerate(lines or []):
            self.con.execute("INSERT INTO line VALUES (?,?,?,?,?)", (f"{number}-{i}", number, account, debit, credit))
        return number

    def pay(self, invoice, lag=30):
        payment = self.entry("ap_payment", 1.0)
        self.con.execute("INSERT INTO invoice_payment VALUES (?,?,?)", (invoice, payment, lag))

    def supplier(self, name, category="goods"):
        sid = f"s-{name}"
        self.con.execute("INSERT INTO supplier VALUES (?,?,?,?)", (sid, name, category, None))
        return sid

    def run(self, only):
        return d.run_detectors(self.con, [only])


def by_kind(leads, kind):
    return [l for l in leads if l.kind == kind]


class HelperTests(unittest.TestCase):
    def test_ref_variant(self):
        for a, b in [("INV-1234", "INV-1234-A"), ("INV-1234", "R-INV-1234"), ("A620365", "A620365R"),
                     ("INV-670886", "INV-670886/2"), ("A697258", "CR-A697258"), ("ab1234", "AB1234-1"),
                     ("INV-1234", "INV-1234")]:
            self.assertTrue(d.ref_variant(a, b), (a, b))
            self.assertTrue(d.ref_variant(b, a), (a, b))
        for a, b in [("INV-1234", "INV-1235"), ("123456", "1234567"), ("INV-1234", "INV-1234-COPY2"),
                     ("12", "12-A"), ("INV-1234", None), ("A177361", "A198469")]:
            self.assertFalse(d.ref_variant(a, b), (a, b))

    def test_cliff_found_from_data_not_assumed(self):
        rng = random.Random(7)
        smooth = [rng.uniform(5, 2000) for _ in range(1500)]
        self.assertEqual(d.find_cliffs(smooth), [])
        piled = smooth + [rng.uniform(1160, 1199.99) for _ in range(150)]
        cliffs = d.find_cliffs(piled)
        self.assertTrue(cliffs)
        self.assertAlmostEqual(cliffs[0][0], 1200, delta=15)
        self.assertEqual(d.find_cliffs([10.0] * 50), [])   # too few claims

    def test_processing_bar_drops_when_work_is_spread(self):
        from collections import Counter
        self.assertAlmostEqual(d.Ctx.processing_bar(Counter()), d.CONFIG["processing_share"])
        self.assertAlmostEqual(d.Ctx.processing_bar(Counter(a=50, b=50)), d.CONFIG["processing_share"])
        twenty = Counter({f"c{i}": 10 for i in range(20)})          # twenty clerks, 5% each
        self.assertAlmostEqual(d.Ctx.processing_bar(twenty), 1 / 40)
        skewed = Counter(main=900, **{f"x{i}": 2 for i in range(50)})   # one processor, fifty occasional keyers
        bar = d.Ctx.processing_bar(skewed)
        self.assertGreater(900 / 1000, bar)
        self.assertLess(2 / 1000, bar)

    def test_excess_z(self):
        self.assertGreater(d.excess_z(20, 30, 40, 1000), 10)
        self.assertLess(d.excess_z(1, 30, 40, 1000), 1)
        self.assertEqual(d.excess_z(5, 5, 5, 5), 0.0)


class DoublePaidTests(unittest.TestCase):
    def build(self, clerk_entries=50):
        b = Builder()
        sid = b.supplier("Acme Co")
        for i in range(clerk_entries):        # the clerk keys every other invoice too
            b.entry("ap_invoice", 10 + i, prep="u-001", party="Other Co", ref=f"OT-{i:05d}")
        first = b.entry("ap_invoice", 500.0, prep="u-001", party="Acme Co", party_id=sid, ref="INV-7001")
        copy = b.entry("ap_invoice", 500.0, prep="u-001", appr="u-002", party="Acme Co", party_id=sid, ref="INV-7001-A")
        return b, first, copy

    def test_both_paid_gives_party_lead_and_role_bound_clerk(self):
        b, first, copy = self.build()
        b.pay(first), b.pay(copy)
        leads = b.run("double_paid")[0]["double_paid"]
        party = by_kind(leads, "double_paid_invoice")
        self.assertEqual([(l.person_id, l.act, l.party) for l in party], [("party:Acme Co", "payables", "Acme Co")])
        self.assertEqual(set(party[0].entries), {first, copy})
        clerk = [l for l in leads if l.person_id == "u-001"]
        self.assertEqual([l.kind for l in clerk], ["keyed_duplicate_invoice"])
        self.assertIn(clerk[0].kind, evidence.ROLE_BOUND_KINDS)

    def test_occasional_preparer_is_discretionary(self):
        b, first, copy = self.build()
        b.con.execute("UPDATE entry SET preparer_id = 'u-005' WHERE entry_number = ?", (copy,))
        b.pay(first), b.pay(copy)
        leads = b.run("double_paid")[0]["double_paid"]
        self.assertEqual([l.kind for l in leads if l.person_id == "u-005"], ["entered_altered_duplicate"])

    def test_unpaid_or_reversed_copy_is_not_a_lead(self):
        b, first, copy = self.build()
        b.pay(first)
        leads, warnings = b.run("double_paid")
        self.assertEqual(leads["double_paid"], [])
        self.assertTrue(any("one copy not paid" in w for w in warnings))
        b.pay(copy)
        b.entry("ap_adjustment", 500.0, party="Acme Co", ref="INV-7001-A")
        leads, warnings = b.run("double_paid")
        self.assertEqual(leads["double_paid"], [])
        self.assertTrue(any("reversed" in w for w in warnings))

    def test_small_correction_does_not_cancel(self):
        b, first, copy = self.build()
        b.pay(first), b.pay(copy)
        b.entry("ap_adjustment", 1.8, party="Acme Co", ref="INV-7001")
        self.assertTrue(by_kind(b.run("double_paid")[0]["double_paid"], "double_paid_invoice"))

    def test_same_amount_unrelated_refs_ignored(self):
        b = Builder()
        for ref in ("A177361", "A198469", "A210878"):
            b.pay(b.entry("ap_invoice", 519.9, prep="u-001", party="Flat Fee Co", ref=ref))
        self.assertEqual(b.run("double_paid")[0]["double_paid"], [])


class WireTests(unittest.TestCase):
    def build(self):
        b = Builder()
        sid = b.supplier("Listed Co")
        for i in range(10):     # two routine preparers share the listed and the shared payee
            b.entry("wire", 100, prep="u-001" if i % 2 else "u-002", appr="u-003", party="Listed Co", party_id=sid)
            b.entry("wire", 200, prep="u-001" if i % 2 else "u-002", appr="u-003", party="Shared Payee")
        return b

    def test_self_approved_repeats_are_strong_and_on_the_person(self):
        b = self.build()
        mine = [b.entry("wire", 900, prep="u-004", appr="u-004", party="Quiet Payee") for _ in range(3)]
        leads = b.run("unlisted_wires")[0]["unlisted_wires"]
        strong = by_kind(leads, "self_approved_non_supplier_wire")
        self.assertEqual([(l.person_id, l.act, l.party, l.weight) for l in strong], [("u-004", "wire", "Quiet Payee", 7.0)])
        self.assertEqual(set(strong[0].entries), set(mine))
        self.assertFalse([l for l in leads if l.person_id == "party:Quiet Payee"])

    def test_single_self_approved_wire_is_medium(self):
        b = self.build()
        b.entry("wire", 900, prep="u-004", appr="u-004", party="Once Payee")
        leads = b.run("unlisted_wires")[0]["unlisted_wires"]
        self.assertEqual([l.weight for l in by_kind(leads, "self_approved_non_supplier_wire_single")], [5.0])

    def test_shared_payee_is_a_placeholder_and_listed_payee_is_ignored(self):
        leads, warnings = self.build().run("unlisted_wires")
        self.assertEqual([(l.person_id, l.kind) for l in leads["unlisted_wires"]],
                         [("party:Shared Payee", "unlisted_payee_wires")])

    def test_sole_preparer_role_bound_only_when_processor(self):
        b = self.build()
        for _ in range(3):
            b.entry("wire", 300, prep="u-001", appr="u-003", party="Clerk Payee")     # u-001 keys ~half of all wires
            b.entry("wire", 300, prep="u-006", appr="u-003", party="Rare Payee")      # u-006 keys only these
        leads = {l.person_id: l for l in b.run("unlisted_wires")[0]["unlisted_wires"]}
        self.assertEqual(leads["u-001"].kind, "preparer_on_entries")
        self.assertEqual(leads["u-006"].kind, "sole_preparer_unlisted_payee")

    def test_one_off_payee_counted_not_written(self):
        b = self.build()
        b.entry("wire", 50, prep="u-001", appr="u-003", party="One Off")
        leads, warnings = b.run("unlisted_wires")
        self.assertFalse([l for l in leads["unlisted_wires"] if l.party == "One Off"])
        self.assertTrue(any("1 unlisted payees" in w for w in warnings))

    def test_no_lists_means_not_evaluated(self):
        b = Builder()
        b.entry("wire", 50, prep="u-001", appr="u-001", party="Anyone")
        leads, warnings = b.run("unlisted_wires")
        self.assertEqual(leads["unlisted_wires"], [])
        self.assertTrue(any("NOT EVALUATED" in w for w in warnings))


class ApprovalTests(unittest.TestCase):
    def build(self):
        b = Builder()
        b.person("u-001", role="clerk"), b.person("u-002", role="boss"), b.person("u-003", role="mid")
        b.con.executemany("INSERT INTO role_limit VALUES (?,?,?,?)",
                          [("clerk", "", 0.0, ""), ("boss", "", None, ""), ("mid", "", 1000.0, "")])
        for _i in range(20):
            b.entry("accrual", 100, prep="u-001", appr="u-002", source="General")
        return b

    def test_self_approval_with_delegation_row(self):
        b = self.build()
        b.con.execute("INSERT INTO delegation VALUES ('u-002','u-003','2025-03-01','2025-03-31','close')")
        inside = b.entry("accrual", 300, day="2025-03-15", prep="u-003", appr="u-003", source="General")
        outside = b.entry("accrual", 400, day="2025-05-15", prep="u-003", appr="u-003", source="General")
        leads = [l for l in b.run("approvals")[0]["approvals"] if l.person_id == "u-003"]
        self_rows = by_kind(leads, "self_approval")
        self.assertEqual([(l.act, l.party, l.weight) for l in self_rows], [("journal", "", 5.0)])
        self.assertEqual(self_rows[0].covers, frozenset({inside, outside}))
        deleg = by_kind(leads, "delegation_exists")
        self.assertEqual([(l.weight, l.entries) for l in deleg], [(-3.0, (inside,))])

    def test_claimant_approving_own_claim(self):
        b = self.build()
        b.entry("expense_claim", 80, prep="u-009", appr="u-002", emp="u-002")
        leads = by_kind(b.run("approvals")[0]["approvals"], "self_approval")
        self.assertEqual([(l.person_id, l.act) for l in leads], [("u-002", "expenses")])

    def test_over_limit_needs_no_covering_delegation(self):
        b = self.build()
        b.con.execute("INSERT INTO delegation VALUES ('u-002','u-003','2025-03-01','2025-03-31','close')")
        b.entry("wire", 5000, day="2025-03-15", prep="u-001", appr="u-003", party="P")      # covered
        bad = b.entry("wire", 5000, day="2025-06-15", prep="u-001", appr="u-003", party="P")  # not covered
        b.entry("wire", 900, day="2025-06-16", prep="u-001", appr="u-003", party="P")       # within limit
        leads, warnings = b.run("approvals")
        over = [l for l in leads["approvals"] if l.person_id == "u-003"]
        self.assertEqual([(l.kind, l.entries) for l in over], [("approver_on_entries", (bad,))])   # approves all wires
        self.assertTrue(any("1 approvals above" in w and "covered" in w for w in warnings))

    def test_over_limit_discretionary_when_not_the_usual_approver(self):
        b = self.build()
        for _ in range(10):
            b.entry("wire", 10, prep="u-001", appr="u-002", party="P")
        b.entry("wire", 5000, prep="u-001", appr="u-003", party="P")
        over = [l for l in b.run("approvals")[0]["approvals"] if l.person_id == "u-003"]
        self.assertEqual([(l.kind, l.weight, l.party) for l in over], [("approval_over_limit", 5.0, "P")])

    def test_unlimited_and_unknown_roles(self):
        b = self.build()
        b.entry("wire", 10 ** 9, prep="u-001", appr="u-002", party="P")     # unlimited role: never over
        b.entry("wire", 10 ** 9, prep="u-001", appr="u-007", party="P")     # no role: cannot evaluate
        leads, warnings = b.run("approvals")
        self.assertEqual(leads["approvals"], [])
        self.assertTrue(any("1 approvers (1 approvals) have no role limit" in w for w in warnings))


class ExpenseTests(unittest.TestCase):
    def test_odd_amounts_under_the_cliff_flag_and_whole_allowances_do_not(self):
        b = Builder(people=40)
        rng = random.Random(3)
        for i in range(1, 31):
            for _ in range(40):
                b.entry("expense_claim", round(rng.uniform(5, 300), 2), prep=f"u-{i:03d}", emp=f"u-{i:03d}")
            for _ in range(3):  # everyone piles a little just under 80, so the cliff is the population's
                b.entry("expense_claim", round(rng.uniform(76.05, 79.95), 2), prep=f"u-{i:03d}", emp=f"u-{i:03d}")
        for _ in range(30):     # one claimant sits just under 80 in odd amounts: structuring
            b.entry("expense_claim", round(rng.uniform(77.01, 79.99), 2) + 0.01 * (rng.random() < 0.5),
                    prep="u-031", emp="u-031")
        for _ in range(30):     # another sits just under 80 in whole amounts: a fixed allowance
            b.entry("expense_claim", float(rng.choice([77, 78, 79])), prep="u-032", emp="u-032")
        leads, warnings = b.run("expenses")
        mine = [l for l in leads["expenses"] if l.person_id == "u-031"]
        self.assertEqual([l.kind for l in mine], ["expense_under_cliff_extreme"])
        self.assertTrue(all((l.act, l.party) == ("expenses", "") for l in mine))
        self.assertIn("free:expense_cliff:80", [l.group_key for l in mine])
        self.assertIn("odd amounts", mine[0].note)
        self.assertEqual({l.person_id for l in leads["expenses"]}, {"u-031"})   # the allowance claimant is clear

    def test_claim_without_employee_is_not_pinned_on_the_clerk(self):
        b = Builder()
        for _ in range(40):
            b.entry("expense_claim", 79.0, prep="u-001", emp=None)
        leads, warnings = b.run("expenses")
        self.assertFalse([l for l in leads["expenses"] if l.person_id == "u-001"])
        self.assertTrue(any("name no claimant" in w for w in warnings))

    def test_no_cliff_is_reported(self):
        b = Builder()
        rng = random.Random(1)
        for i in range(3000):
            b.entry("expense_claim", round(rng.lognormvariate(5, 0.8), 2), prep="u-001", emp=f"u-{1 + i % 10:03d}")
        leads, warnings = b.run("expenses")
        self.assertEqual(leads["expenses"], [])
        self.assertTrue(any("no cliff found" in w for w in warnings))


class PayrollTests(unittest.TestCase):
    PERIODS = [f"2025-{m:02d}" for m in range(1, 11)]

    def build(self):
        b = Builder(people=0)
        rng = random.Random(5)
        for i in range(1, 21):
            pid = f"u-{i:03d}"
            b.person(pid, title="Operator")
            for p in self.PERIODS:
                b.entry("payroll", round(4000 + rng.uniform(-300, 300), 2), day=p + "-25", ref=p, emp=pid,
                        memo=f"Payroll {p}")
        return b

    def pay(self, b, pid, period, amount, memo=""):
        return b.entry("payroll", amount, day=period + "-25", ref=period, emp=pid, memo=f"Payroll {period} {memo}")

    def test_flat_late_start_shared_and_peer_outlier(self):
        b = self.build()
        for pid in ("u-101", "u-102"):
            b.person(pid, title="Operator")
            for p in self.PERIODS[4:]:
                self.pay(b, pid, p, 9000.0)
        leads = b.run("payroll")[0]["payroll"]
        self.assertEqual({l.person_id for l in leads}, {d.record_placeholder("u-101"), d.record_placeholder("u-102")})
        self.assertEqual(sorted(l.kind for l in leads if l.person_id == d.record_placeholder("u-101")),
                         ["payroll_flat_late_start_shared", "payroll_peer_outlier"])
        self.assertTrue(all((l.act, l.party) == ("payroll", "") for l in leads))

    def test_lone_flat_late_start_is_weak(self):
        b = self.build()
        b.person("u-101", title="Operator")
        for p in self.PERIODS[4:]:
            self.pay(b, "u-101", p, 4000.0)
        self.assertEqual([l.kind for l in b.run("payroll")[0]["payroll"]], ["payroll_flat_late_start"])

    def test_pay_resumes_after_gap_final_or_small_payment(self):
        b = self.build()
        for pid in ("u-201", "u-202", "u-203", "u-204"):
            b.person(pid, title="Operator")
        for i, p in enumerate(self.PERIODS):
            if i != 5:
                self.pay(b, "u-201", p, 4000 + i)                                  # gap in period 6
            self.pay(b, "u-202", p, 4000 + i, "final pay" if i == 3 else "")        # marked final, keeps going
            self.pay(b, "u-203", p, 900 if i == 4 else 4000 + i)                    # tiny payment, keeps going
            if i <= 6:                                                              # honest leaver with severance
                self.pay(b, "u-204", p, 1500 if i == 4 else 4000 + i,
                         "final pay" if i == 4 else "severance" if i > 4 else "")
        leads = by_kind(b.run("payroll")[0]["payroll"], "payroll_resumes")
        self.assertEqual({l.person_id for l in leads}, {d.record_placeholder(p) for p in ("u-201", "u-202", "u-203")})
        notes = {l.person_id.rsplit(" ", 1)[-1]: l.note for l in leads}
        self.assertIn("no pay for 1 period", notes["u-201"])
        self.assertIn("marked final pay", notes["u-202"])
        self.assertIn("followed by", notes["u-203"])

    def test_missing_markers_and_small_peer_groups_are_reported(self):
        b = self.build()
        b.person("u-300", title="Chief")
        self.pay(b, "u-300", "2025-01", 90000)
        leads, warnings = b.run("payroll")
        self.assertEqual(leads["payroll"], [])
        self.assertTrue(any("no payroll memo contains" in w for w in warnings))
        self.assertTrue(any("1 paid people have no title peer group" in w for w in warnings))


class FastPaymentTests(unittest.TestCase):
    def test_fast_against_own_usual_and_peers(self):
        b = Builder()
        for s in range(8):
            sid = b.supplier(f"Sup {s}")
            for i in range(12):
                lag = 30 + (i % 3)
                if s == 0 and i < 4:
                    lag = 2
                inv = b.entry("ap_invoice", 100 + i, prep="u-001", party=f"Sup {s}", party_id=sid, ref=f"R{s}-{i:04d}")
                b.pay(inv, lag)
        leads = b.run("fast_payment")[0]["fast_payment"]
        self.assertEqual([(l.person_id, l.kind, l.act, l.party) for l in leads],
                         [("party:Sup 0", "paid_faster_than_own_usual", "payables", "Sup 0")])
        self.assertEqual(len(leads[0].entries), 4)

    def test_always_fast_supplier_and_normal_terms_class(self):
        b = Builder()
        for s in range(20):
            sid = b.supplier(f"Sup {s}")
            for i in range(6):
                b.pay(b.entry("ap_invoice", 100, prep="u-001", party=f"Sup {s}", party_id=sid, ref=f"R{s}-{i:04d}"),
                      5 if s == 0 else 30)
        leads = b.run("fast_payment")[0]["fast_payment"]
        self.assertEqual([(l.person_id, l.kind) for l in leads], [("party:Sup 0", "paid_faster_than_peers")])
        b.con.execute("UPDATE invoice_payment SET lag_days = 5 WHERE invoice_entry IN"
                      " (SELECT entry_number FROM entry WHERE party_name IN ('Sup 1','Sup 2','Sup 3'))")
        leads, warnings = b.run("fast_payment")
        self.assertEqual(leads["fast_payment"], [])
        self.assertTrue(any("normal terms class" in w for w in warnings))


class SalesTests(unittest.TestCase):
    def build(self):
        b = Builder()
        for rep in ("u-001", "u-002", "u-003", "u-004"):
            for i in range(100):
                b.entry("sales_invoice", 100 + i, day=f"2025-03-{1 + i % 20:02d}", emp=rep, party=f"Cust {i % 7}",
                        lines=[("AR", 100 + i, None), ("REV", None, 100 + i)])
        return b

    def test_manual_entry_goes_to_the_rep_not_the_keyer(self):
        b = self.build()
        for i in range(8):
            b.entry("sales_invoice", 5000 + i, day="2025-03-12", prep="u-009", emp="u-004", party=f"Cust {i}")
        leads = b.run("sales")[0]["sales"]
        self.assertEqual([(l.person_id, l.kind, l.act, l.party) for l in leads],
                         [("u-004", "manual_sales_invoice", "sales", "")])

    def test_manual_rule_skipped_when_people_enter_most_sales(self):
        b = self.build()
        b.con.execute("UPDATE entry SET preparer_id = 'u-009'")
        leads, warnings = b.run("sales")
        self.assertEqual(leads["sales"], [])
        self.assertTrue(any("system-entered" in w for w in warnings))

    def test_period_end_sales_reversed_next_period(self):
        b = self.build()
        hits = []
        for i in range(4):
            amount = 7000.5 + i
            hits.append(b.entry("sales_invoice", amount, day="2025-03-30", emp="u-002", party="Big Cust",
                                lines=[("AR", amount, None), ("REV", None, amount)]))
            b.entry("sales_credit_note", amount + 50, day="2025-04-08", prep="u-009", appr="u-010", party="Big Cust",
                    lines=[("REV", amount, None), ("STOCK", 50, None), ("AR", None, amount)])
        for rep in ("u-001", "u-003", "u-004"):    # others also sell at period end, without reversals
            for i in range(10):
                b.entry("sales_invoice", 300 + i, day="2025-03-29", emp=rep, party="Cust 1",
                        lines=[("AR", 300 + i, None)])
        b.entry("sales_credit_note", 12.34, day="2025-04-09", party="Cust 1", lines=[("AR", None, 12.34)])
        leads, warnings = b.run("sales")
        got = by_kind(leads["sales"], "period_end_sales_reversed")
        self.assertEqual([(l.person_id, l.party, l.weight) for l in got], [("u-002", "Big Cust", 5.0)])
        self.assertTrue(set(hits) <= got[0].covers)
        self.assertTrue(any("1 of 5 credit notes match no earlier sale" in w for w in warnings))

    def test_same_month_reversal_is_not_period_end_abuse(self):
        b = self.build()
        for i in range(4):
            b.entry("sales_invoice", 7000.5 + i, day="2025-03-27", emp="u-002", party="Big Cust",
                    lines=[("AR", 7000.5 + i, None)])
            b.entry("sales_credit_note", 7000.5 + i, day="2025-03-30", party="Big Cust", lines=[("AR", None, 7000.5 + i)])
        self.assertEqual(by_kind(b.run("sales")[0]["sales"], "period_end_sales_reversed"), [])


class CrossAndWriteTests(unittest.TestCase):
    def lead(self, detector, person, kind, entries, act="x", party="", weight=None):
        return d.Lead(detector, person, act, party, kind, f"free:{detector}", weight or d.KIND_WEIGHTS[kind], "n",
                      tuple(entries), 1.0, frozenset(entries))

    def test_cross_needs_two_detectors_with_different_entries(self):
        ctx = d.Ctx(Builder().con)
        found = [self.lead("expenses", "u-001", "expense_under_cliff", ["E1"], act="expenses"),
                 self.lead("sales", "u-001", "manual_sales_invoice", ["E2"], act="sales"),
                 # same entries seen by two detectors: one pattern
                 self.lead("approvals", "u-002", "self_approval", ["E3", "E4"]),
                 self.lead("unlisted_wires", "u-002", "self_approved_non_supplier_wire", ["E3"]),
                 # role-bound, exculpating and placeholder leads never count
                 self.lead("double_paid", "u-003", "keyed_duplicate_invoice", ["E5"]),
                 self.lead("expenses", "u-003", "expense_under_cliff", ["E6"]),
                 self.lead("approvals", "u-004", "delegation_exists", ["E7"]),
                 self.lead("expenses", "u-004", "expense_under_cliff", ["E8"]),
                 self.lead("double_paid", "party:A", "double_paid_invoice", ["E9"]),
                 self.lead("fast_payment", "party:A", "paid_faster_than_peers", ["E10"])]
        cross = d.detect_cross(ctx, found)
        self.assertEqual(sorted((l.person_id, l.act) for l in cross), [("u-001", "expenses"), ("u-001", "sales")])
        self.assertTrue(all(l.kind == "cross_detector" and l.weight == 3.0 for l in cross))

    def test_weights_use_only_the_allowed_scale(self):
        self.assertTrue(set(d.KIND_WEIGHTS.values()) <= {3.0, 5.0, 7.0, -3.0})
        for kind in (d.ROLE_BOUND_PREPARER, d.ROLE_BOUND_APPROVER, d.ROLE_BOUND_DUPLICATE):
            self.assertIn(kind, evidence.ROLE_BOUND_KINDS)

    def test_write_is_idempotent_free_and_slotless(self):
        b = Builder()
        leads = [self.lead("unlisted_wires", "u-001", "self_approved_non_supplier_wire", ["E1", "E2"], "wire", "Payee"),
                 self.lead("approvals", "u-001", "delegation_exists", ["E1"], "wire", "Payee"),
                 self.lead("fast_payment", "party:Sup", "paid_faster_than_peers", ["E3"], "payables", "Sup")]
        self.assertEqual(d.write_leads(b.con, leads), (3, 0))
        self.assertEqual(d.write_leads(b.con, leads), (0, 3))
        rows = b.con.execute("SELECT source, slot, entry_number, note FROM evidence ORDER BY id").fetchall()
        self.assertEqual({(r[0], r[1]) for r in rows}, {("free", "none")})
        self.assertEqual(rows[0][2], "E1")
        self.assertTrue(rows[0][3].endswith("| entries: E1, E2"))
        ranked = evidence.rank(b.con)
        top = ranked[0]
        self.assertEqual((top.person_id, top.act, top.party), ("u-001", "wire", "Payee"))
        self.assertAlmostEqual(top.score_db - top.prior_db, 4.0)
        self.assertTrue(all(not s.filled for r in ranked for s in r.slots.values()))
        self.assertTrue(all(r.status == "open" for r in ranked))

    def test_role_bound_leads_are_capped_in_the_replay(self):
        b = Builder()
        leads = [self.lead("double_paid", "u-001", "keyed_duplicate_invoice", ["E1"], "payables", "S"),
                 self.lead("unlisted_wires", "u-001", "preparer_on_entries", ["E2"], "payables", "S"),
                 self.lead("approvals", "u-001", "approver_on_entries", ["E3"], "payables", "S")]
        d.write_leads(b.con, leads)
        r = evidence.rank(b.con)[0]
        self.assertAlmostEqual(r.score_db - r.prior_db, evidence.CONFIG["role_bound_cap_db"])


class RunTests(unittest.TestCase):
    def test_empty_ledger_degrades_loudly(self):
        b = Builder()
        results, warnings = d.run_detectors(b.con)
        self.assertEqual(set(results), {n for n, _ in d.DETECTORS} | {"cross_detector"})
        self.assertTrue(all(v == [] for v in results.values()))
        for name, _ in d.DETECTORS:
            self.assertTrue(any(w.startswith(name + ":") and "NOT EVALUATED" in w for w in warnings), name)

    def test_unknown_memo_kinds_are_ignored_not_fatal(self):
        b = Builder()
        b.entry("something_new", 10, prep="u-001", appr="u-002", party="X")
        results, _ = d.run_detectors(b.con)
        self.assertEqual(sum(len(v) for v in results.values()), 0)

    def test_failing_detector_does_not_stop_the_cli_run(self):
        b = Builder()

        def boom(ctx):
            raise RuntimeError("bad data")

        with mock.patch.object(d, "DETECTORS", [("boom", boom)] + d.DETECTORS[:1]):
            results, warnings = d.run_detectors(b.con, strict=False)
            self.assertEqual(results["boom"], [])
            self.assertTrue(any("DETECTOR FAILED" in w for w in warnings))
            with self.assertRaises(RuntimeError):
                d.run_detectors(b.con, strict=True)

    def test_cli_end_to_end_twice(self):
        b = Builder()
        b.supplier("Listed Co")
        for _ in range(3):
            b.entry("wire", 900, prep="u-004", appr="u-004", party="Quiet Payee", source="General")
        b.con.commit()

        class Keep:                      # main() closes its connection; keep the in-memory one alive
            def __init__(self, con): self.con = con
            def __getattr__(self, name): return getattr(self.con, name)
            def close(self): pass

        path = mock.Mock(exists=lambda: True)
        with mock.patch.object(db, "connect", lambda dataset: Keep(b.con)), \
                mock.patch.object(db, "db_path", lambda dataset: path):
            out = io.StringIO()
            with redirect_stdout(out):
                self.assertEqual(d.main(["unit"]), 0)
                self.assertEqual(d.main(["unit"]), 0)
                self.assertEqual(d.main(["unit", "--dry-run", "--only", "unlisted_wires"]), 0)
        text = out.getvalue()
        self.assertIn("wrote 2 new evidence rows (0 already present)", text)
        self.assertIn("wrote 0 new evidence rows (2 already present)", text)
        self.assertIn("nothing written", text)
        self.assertIn("Quiet Payee", text)
        self.assertEqual(b.con.execute("SELECT COUNT(*) FROM evidence").fetchone()[0], 2)


if __name__ == "__main__":
    unittest.main()


class RowsHelperIsInjectionSafeTest(unittest.TestCase):
    """Aikido SAST flagged the f-string in Ctx.rows(); only checked column names and fixed filters may reach SQL."""

    def setUp(self) -> None:
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row
        self.con.executescript(db.SCHEMA)
        self.con.execute("INSERT INTO entry (entry_number, posting_date, source, amount, memo_kind, party_name)"
                         " VALUES ('E1', '2025-01-01', 'Any', 10, 'wire', 'Acme')")
        self.ctx = d.Ctx(self.con)

    def test_known_columns_and_filters_work(self) -> None:
        rows = self.ctx.rows(["wire"], "entry_number, amount", "AND party_name IS NOT NULL")
        self.assertEqual([r["entry_number"] for r in rows], ["E1"])

    def test_injected_text_is_refused(self) -> None:
        with self.assertRaises(ValueError):
            self.ctx.rows(["wire"], "entry_number FROM entry; DROP TABLE entry; --")
        with self.assertRaises(ValueError):
            self.ctx.rows(["wire"], "entry_number", "OR 1=1")
        # a hostile memo_kind is a bound parameter: it matches nothing and changes no SQL
        self.assertEqual(self.ctx.rows(["wire') OR 1=1 --"], "entry_number"), [])
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM entry").fetchone()[0], 1)
