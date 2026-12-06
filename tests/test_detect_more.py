"""Tests for engine.detect_more on small in-memory databases: per detector a planted case is flagged, its decoy
is not, and a clerk who processes that entry type only ever gets a role-bound (capped) kind."""
import random
import sqlite3
import unittest

from engine import db, detect_free as df, detect_more as dm, evidence

_OPEN = []

INV, FA, CASH, AR, AP = "INVENTORY 001 Inventory", "FIXED ASSET 001 Equipment", "CASH 001 Cash", "AR 001 Receivables", "AP 001 Payables"
REP, RENT, ADJ, COGS, ACC, DEP = ("REPAIRS 001 Repairs", "RENT 001 Rent", "ADJ 001 Stock variance", "COGS 001 Cost of sales",
                                  "ACCRUED 001 Accrued", "ACCUM 001 Accumulated depreciation")
ROLE_BOUND = {df.ROLE_BOUND_PREPARER, df.ROLE_BOUND_APPROVER}


def tearDownModule():
    for con in _OPEN:
        con.close()


class Builder:
    """In-memory database with an opening-balances entry, so account types are known without records files."""

    def __init__(self, people: int = 40) -> None:
        self.con = sqlite3.connect(":memory:")
        _OPEN.append(self.con)
        self.con.row_factory = sqlite3.Row
        self.con.executescript(db.SCHEMA)
        self.n = 0
        for i in range(1, people + 1):
            self.person(f"u-{i:03d}")
        self.entry("opening_balances", 1.0, day="2025-01-01", lines=[
            (INV, 100.0, 0), (FA, 100.0, 0), (CASH, 100.0, 0), (AR, 100.0, 0), (AP, 0, 200.0), (ACC, 0, 100.0),
            (DEP, 0, 100.0)])

    def person(self, pid, title="Staff", role=None):
        self.con.execute("INSERT OR REPLACE INTO person (person_id, employee_no, name, title, role) VALUES (?,?,?,?,?)",
                         (pid, pid[2:], f"Person {pid}", title, role))

    def entry(self, kind, amount, day="2025-03-10", prep=None, appr=None, party=None, party_id=None, ref=None,
              emp=None, memo="", source="Src", lines=None):
        self.n += 1
        number = f"E{self.n:05d}"
        self.con.execute(
            "INSERT INTO entry (entry_number, posting_date, source, memo, amount, preparer_id, approver_id,"
            " party_name, party_id, ref, employee_id, memo_kind) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
            (number, day, source, memo, amount, prep, appr, party, party_id, ref, emp, kind))
        for i, (account, debit, credit) in enumerate(lines or []):
            self.con.execute("INSERT INTO line VALUES (?,?,?,?,?)", (f"{number}-{i}", number, account, debit, credit))
        return number

    def invoice(self, party, amount, day, account=REP, prep="u-001", appr=None, sid=None):
        return self.entry("ap_invoice", amount, day, prep=prep, appr=appr, party=party, party_id=sid,
                          ref=f"R{self.n}", source="Accounts Payable", lines=[(account, amount, 0), (AP, 0, amount)])

    def supplier(self, name, category="services"):
        sid = f"s-{name}"
        self.con.execute("INSERT OR REPLACE INTO supplier VALUES (?,?,?,?)", (sid, name, category, None))
        return sid

    def customer(self, name):
        self.con.execute("INSERT OR REPLACE INTO customer VALUES (?,?,?)", (f"c-{name}", name, None))

    def limit(self, role, value):
        self.con.execute("INSERT OR REPLACE INTO role_limit VALUES (?,?,?,?)", (role, role, value, "own function"))

    def payment(self, amount=10.0, day="2025-02-01"):
        return self.entry("ap_payment", amount, day, prep="u-001", appr="u-002", party="Bank Co",
                          lines=[(AP, amount, 0), (CASH, 0, amount)])

    def run(self, name):
        leads, warnings = df.run_detectors(self.con, [name])
        return leads[name], warnings


def kinds(leads, person=None):
    return {l.kind for l in leads if person is None or l.person_id == person}


def days(year=2025):
    return [f"{year}-{m:02d}-{d:02d}" for m in range(1, 13) for d in (3, 10, 17, 24)]


# ------------------------------------------------------------------------------------- helpers
class HelperTests(unittest.TestCase):
    def test_stats(self):
        self.assertAlmostEqual(dm.binom_tail(0, 5, 0.3), 1.0)
        self.assertAlmostEqual(dm.binom_tail(5, 5, 0.5), 1 / 32)
        self.assertEqual(dm.binom_tail(6, 5, 0.5), 0.0)
        self.assertAlmostEqual(dm.poisson_cdf(0, 2.0), 0.1353352832, places=8)
        self.assertGreater(dm.mann_kendall_z(list(range(12))), 4)
        self.assertLess(abs(dm.mann_kendall_z([1, 3, 2, 3, 1, 2, 3, 1, 2, 1, 3, 2])), 1.5)
        self.assertAlmostEqual(dm.theil_sen([0, 1, 2, 3], [0, 2, 4, 6]), 2.0)
        self.assertGreater(dm.z_crit(100), dm.z_crit(1))

    def test_account_types_from_opening_entry_and_usage(self):
        b = Builder()
        b.payment()
        b.invoice("A Co", 10.0, "2025-02-01")
        b.entry("reclass", 900.0, "2025-02-02", prep="u-002", lines=[(FA, 900.0, 0), (REP, 0, 900.0)])   # net credit
        b.entry("sales_invoice", 5.0, "2025-02-03", party="C", lines=[(AR, 5.0, 0), ("SALES 001 Sales", 0, 5.0)])
        led = dm.Ledger(df.Ctx(b.con))
        self.assertEqual(led.types[INV], "asset")
        self.assertEqual(led.types[AP], "liability")
        self.assertEqual(led.types[REP], "expense")          # typed by use: purchases debit it
        self.assertEqual(led.types["SALES 001 Sales"], "revenue")
        self.assertIn(CASH, led.cash_like)
        self.assertEqual(led.receivable_like, {AR})
        self.assertEqual(led.capitalisable, {INV, FA})
        self.assertEqual(str(led.fy_start), "2025-01-01")

    def test_empty_ledger_degrades_loudly(self):
        con = sqlite3.connect(":memory:")
        _OPEN.append(con)
        con.row_factory = sqlite3.Row
        con.executescript(db.SCHEMA)
        results, warnings = df.run_detectors(con, [n for n, _ in dm.DETECTORS])
        self.assertTrue(all(v == [] for v in results.values()))
        for name, _ in dm.DETECTORS:
            self.assertTrue(any(w.startswith(name + ":") and "NOT EVALUATED" in w for w in warnings), name)

    def test_registered_in_detect_free(self):
        df.register_more()
        names = [n for n, _ in df.DETECTORS]
        for name, _ in dm.DETECTORS:
            self.assertEqual(names.count(name), 1)


# ------------------------------------------------------------------------------------- (1) splits
class SplitTests(unittest.TestCase):
    def build(self, split_approver="u-012"):
        b = Builder()
        b.limit("ap_sup", 10000.0)
        b.person("u-012", "AP supervisor", "ap_sup")
        rng = random.Random(3)
        for s in range(30):                                   # background: clerk u-001 keys everything
            name = f"Bg {s}"
            for d in rng.sample(days(), 20):
                b.invoice(name, round(rng.uniform(100, 30000), 2), d, appr=rng.choice(["u-003", "u-004", "u-005"]))
        for d in rng.sample(days(), 10):
            b.invoice("Split Co", round(rng.uniform(100, 3000), 2), d, appr="u-003")
        self.pieces = [b.invoice("Split Co", amt, day, appr=split_approver)
                       for day, amt in [("2025-08-12", 9710.0), ("2025-08-12", 9820.5), ("2025-08-12", 9655.2),
                                        ("2025-08-13", 9930.0)]]
        for day in ("2025-03-03", "2025-04-02", "2025-05-02"):          # decoy: milestone billing, weeks apart
            b.invoice("Milestone Co", 9800.0, day, appr="u-003")
        for i, d in enumerate(days()[::2]):                              # decoy: normal invoices sit in the band
            b.invoice("Steady Co", 9600.0 + i * 15, d, appr="u-003")
            b.invoice("Steady Co", 9610.0 + i * 15, d.replace("-03", "-05").replace("-17", "-19"), appr="u-003")
        return b

    def test_planted_split_flagged_with_own_limit_approver_and_capped_clerk(self):
        leads, _ = self.build().run("splits")
        party = [l for l in leads if l.person_id == "party:Split Co"]
        self.assertEqual(kinds(party), {"split_under_limit"})
        self.assertEqual(set(party[0].entries), set(self.pieces))
        self.assertEqual(kinds(leads, "u-012"), {"split_within_own_limit"})
        self.assertEqual(kinds(leads, "u-001"), {df.ROLE_BOUND_PREPARER})

    def test_decoys_not_flagged(self):
        leads, _ = self.build().run("splits")
        self.assertFalse([l for l in leads if "Milestone" in l.party or "Steady" in l.party])

    def test_processing_approver_is_role_bound(self):
        leads, _ = self.build(split_approver="u-003").run("splits")
        self.assertEqual(kinds(leads, "u-003"), {df.ROLE_BOUND_APPROVER})

    def test_pair_is_not_enough(self):
        b = self.build()
        b.con.execute("DELETE FROM entry WHERE entry_number IN (?, ?)", self.pieces[2:])
        leads, warnings = b.run("splits")
        self.assertEqual(leads, [])
        self.assertTrue(any("unlikely enough" in w for w in warnings))


# --------------------------------------------------------------------------------- (2) price drift
class DriftTests(unittest.TestCase):
    def build(self, drift_approver="u-012", everyone_rises=False):
        b = Builder()
        rng = random.Random(5)
        for s in range(40):
            name = f"Svc {s}"
            sid = b.supplier(name)
            base = rng.uniform(1000, 20000)
            for m in range(1, 13):
                amount = base * (1.04 ** m if everyone_rises else rng.lognormvariate(0, 0.5))
                b.invoice(name, round(amount, 2), f"2025-{m:02d}-15", sid=sid, appr=("u-003", "u-004")[m % 2])
        sid = b.supplier("Drift Co")
        for m in range(1, 13):
            b.invoice("Drift Co", round(5000 * 1.04 ** m * rng.uniform(0.99, 1.01), 2), f"2025-{m:02d}-14", sid=sid,
                      appr=drift_approver)
        sid = b.supplier("Step Co")                         # decoy: one contract indexation step
        for m in range(1, 13):
            b.invoice("Step Co", round((5000 if m <= 6 else 5600) * rng.uniform(0.99, 1.01), 2), f"2025-{m:02d}-13",
                      sid=sid, appr="u-012")
        return b

    def test_drift_flagged_on_party_and_approver(self):
        leads, _ = self.build().run("price_drift")
        self.assertEqual(kinds([l for l in leads if l.person_id == "party:Drift Co"]), {"price_drift"})
        self.assertEqual(kinds(leads, "u-012"), {"price_drift_same_approver"})
        self.assertFalse([l for l in leads if l.party == "Step Co"])

    def test_category_wide_rise_is_not_a_lead(self):
        leads, _ = self.build(everyone_rises=True).run("price_drift")
        self.assertFalse([l for l in leads if l.party.startswith("Svc") or l.party == "Drift Co"])

    def test_processing_approver_is_role_bound(self):
        leads, _ = self.build(drift_approver="u-003").run("price_drift")
        self.assertEqual(kinds(leads, "u-003"), {df.ROLE_BOUND_APPROVER})


# ---------------------------------------------------------------------------- (3) costs as assets
class CostsAsAssetsTests(unittest.TestCase):
    def build(self, reclass_by="u-023"):
        b = Builder()
        b.payment()
        fix = b.supplier("Fix Co", "services")
        for i in range(10):
            b.invoice("Fix Co", 1000.0 + i, f"2025-0{1 + i % 9}-05", REP, sid=fix)
        self.capitalised = [b.invoice("Fix Co", amt, "2025-12-29", FA, sid=fix) for amt in (18000.0, 24000.0, 21000.0)]
        for s in range(4):                                  # other services suppliers, all expensed
            sid = b.supplier(f"Svc {s}", "services")
            for i in range(5):
                b.invoice(f"Svc {s}", 500.0 + i, f"2025-0{1 + i}-07", RENT, sid=sid)
        new = b.supplier("New Fix Co", "services")
        self.new_fix = b.invoice("New Fix Co", 7000.0, "2025-11-03", FA, sid=new)
        mach = b.supplier("Machine Co", "equipment")        # decoy: real capex, always to assets
        for amt in (30000.0, 45000.0, 480000.0):
            b.invoice("Machine Co", amt, "2025-12-20", FA, sid=mach)
        for i in range(30):                                 # ordinary reclasses between expense accounts
            b.entry("reclass", 100.0 + i, f"2025-0{1 + i % 9}-20", prep=f"u-02{i % 3}", appr="u-030",
                    lines=[(RENT, 100.0 + i, 0), (REP, 0, 100.0 + i)])
        self.moved = b.entry("reclass", 85000.0, "2025-12-30", prep=reclass_by, appr="u-030",
                             lines=[(FA, 85000.0, 0), (REP, 0, 85000.0)])
        for i in range(10):                                 # decoy: stock count gains and losses
            gain = i % 2 == 0
            b.entry("stock_count", 300.0 + i, f"2025-0{1 + i % 9}-28", prep="u-020", appr="u-030",
                    lines=[(INV, 300.0 + i, 0), (ADJ, 0, 300.0 + i)] if gain else [(ADJ, 300.0 + i, 0), (INV, 0, 300.0 + i)])
        return b

    def test_supplier_and_journal_flagged(self):
        leads, _ = self.build().run("costs_as_assets")
        fix = [l for l in leads if l.person_id == "party:Fix Co"]
        self.assertEqual(kinds(fix), {"asset_booking_unusual"})
        self.assertEqual(set(fix[0].entries), set(self.capitalised))
        self.assertEqual(kinds([l for l in leads if l.person_id == "party:New Fix Co"]), {"asset_booking_unusual_category"})
        self.assertEqual(kinds(leads, "u-023"), {"cost_moved_to_asset"})

    def test_capex_and_stock_counts_not_flagged_clerk_never_discretionary(self):
        leads, _ = self.build().run("costs_as_assets")
        self.assertFalse([l for l in leads if l.party == "Machine Co"])
        self.assertFalse([l for l in leads if l.entries and l.entries[0].startswith("E") and "stock" in l.group_key])
        self.assertFalse(kinds(leads, "u-001") - ROLE_BOUND)

    def test_processing_preparer_is_role_bound(self):
        leads, _ = self.build(reclass_by="u-020").run("costs_as_assets")
        self.assertEqual(kinds(leads, "u-020"), {df.ROLE_BOUND_PREPARER})


# ------------------------------------------------------------------------------- (4) asset relief
class AssetReliefTests(unittest.TestCase):
    def build(self, outlier=True):
        b = Builder()
        b.payment()
        b.invoice("Goods Co", 5000.0, "2025-02-02", INV)
        b.entry("sales_invoice", 900.0, "2025-02-03", party="Cust", lines=[(AR, 900.0, 0), ("SALES 001 Sales", 0, 900.0)])
        for i in range(50):                                 # routine system relief on shipment
            b.entry("cogs_relief", 200.0 + i, f"2025-0{1 + i % 9}-11", lines=[(COGS, 200.0 + i, 0), (INV, 0, 200.0 + i)],
                    source="Inventory")
        rng = random.Random(9)
        for q in ("03-31", "06-30", "09-30", "12-31"):      # quarterly counts at five sites, keyed by u-020
            for _site in range(5):
                v = round(rng.lognormvariate(7, 0.6), 2)
                b.entry("stock_count", v, f"2025-{q}", prep="u-020", appr="u-030", source="Inventory",
                        lines=[(ADJ, v, 0), (INV, 0, v)])
        if outlier:
            self.outlier = b.entry("stock_count", 400000.0, "2025-12-31", prep="u-020", appr="u-030", source="Inventory",
                                   lines=[(ADJ, 400000.0, 0), (INV, 0, 400000.0)])
        self.writeoff = [b.entry(None, amt, day, prep="u-031", appr="u-030", source="Inventory",
                                 lines=[(ADJ, amt, 0), (INV, 0, amt)])
                         for day, amt in (("2025-11-14", 38200.0), ("2025-11-28", 41750.0))]
        b.entry(None, 111600.0, "2025-12-15", prep="u-032", appr="u-030", source="General",   # decoy: scrapping
                lines=[(DEP, 60000.0, 0), (CASH, 1200.0, 0), ("LOSS 001 Disposal loss", 50400.0, 0), (FA, 0, 111600.0)])
        self.sold = b.entry(None, 90000.0, "2025-12-16", prep="u-032", appr="u-030", party="Buyer Ltd", source="General",
                            lines=[(DEP, 30000.0, 0), (CASH, 5000.0, 0), ("LOSS 001 Disposal loss", 55000.0, 0),
                                   (FA, 0, 90000.0)])
        return b

    def test_writeoff_disposal_and_outlier(self):
        leads, warnings = self.build().run("asset_relief")
        self.assertEqual(kinds(leads, "u-031"), {"asset_relief_unexplained"})
        self.assertEqual(set(next(l for l in leads if l.person_id == "u-031").entries), set(self.writeoff))
        sold = [l for l in leads if l.person_id == "party:Buyer Ltd"]
        self.assertEqual(kinds(sold), {"disposal_below_book"})
        self.assertTrue(any("scrapping" in w for w in warnings))
        out = [l for l in leads if self.outlier in l.entries]
        self.assertEqual([l.kind for l in out], [df.ROLE_BOUND_PREPARER])    # u-020 keys every count

    def test_no_outlier_no_count_lead_and_cogs_ignored(self):
        leads, _ = self.build(outlier=False).run("asset_relief")
        self.assertFalse([l for l in leads if "outlier" in l.group_key])
        self.assertFalse([l for l in leads if "cogs" in l.group_key])


# ---------------------------------------------------------------------------------- (5) round trip
class RoundTripTests(unittest.TestCase):
    def build(self, payer="u-040"):
        b = Builder()
        b.customer("Loop Ltd")
        b.customer("Net Co")
        b.supplier("Net Co")
        b.customer("Odd Co")
        b.supplier("Odd Co")
        for i in range(30):                                 # wires keyed by u-001 mostly
            b.entry("wire", 1000.0 + i, f"2025-0{1 + i % 9}-08", prep="u-001", appr="u-002", party=f"Payee {i}",
                    lines=[(REP, 1000.0 + i, 0), (CASH, 0, 1000.0 + i)])
        for day, back, amt in (("2025-12-18", "2025-12-27", 150000.0), ("2025-09-20", "2025-09-29", 88000.0)):
            b.entry("wire", amt, day, prep=payer, appr="u-002", party="Loop Ltd", lines=[(REP, amt, 0), (CASH, 0, amt)])
            b.entry("customer_deposit", amt, back, party="Loop Ltd", lines=[(CASH, amt, 0), (AR, 0, amt)])
        for m in range(1, 7):
            b.entry("sales_invoice", 5000.0 + m, f"2025-{m:02d}-02", party="Loop Ltd", emp="u-041",
                    lines=[(AR, 5000.0 + m, 0), ("SALES 001 Sales", 0, 5000.0 + m)])
        for m in range(1, 13):                              # decoy: two-way trade every month (netting shape)
            b.entry("ap_payment", 700.0 + m, f"2025-{m:02d}-05", prep="u-001", appr="u-002", party="Net Co",
                    lines=[(AP, 700.0 + m, 0), (CASH, 0, 700.0 + m)])
            b.entry("sales_invoice", 900.0 + m, f"2025-{m:02d}-06", party="Net Co", emp="u-042",
                    lines=[(AR, 900.0 + m, 0), ("SALES 001 Sales", 0, 900.0 + m)])
        b.entry("ap_payment", 4000.0, "2025-02-05", prep="u-001", appr="u-002", party="Odd Co",
                lines=[(AP, 4000.0, 0), (CASH, 0, 4000.0)])
        b.entry("sales_invoice", 2500.0, "2025-10-06", party="Odd Co", emp="u-042",
                lines=[(AR, 2500.0, 0), ("SALES 001 Sales", 0, 2500.0)])
        b.entry("ap_payment", 3000.0, "2025-04-01", prep="u-001", appr="u-002", party="Dup Supplier",   # decoy
                lines=[(AP, 3000.0, 0), (CASH, 0, 3000.0)])
        b.entry("supplier_refund", 3000.0, "2025-04-20", party="Dup Supplier", lines=[(CASH, 3000.0, 0), (REP, 0, 3000.0)])
        return b

    def test_round_trip_flagged_with_payer_and_rep(self):
        leads, warnings = self.build().run("round_trip")
        loop = [l for l in leads if l.person_id == "party:Loop Ltd"]
        self.assertEqual(kinds(loop), {"round_trip_payment"})
        self.assertEqual(len(loop[0].covers), 4)
        self.assertEqual(kinds(leads, "u-040"), {"round_trip_payer"})
        self.assertEqual(kinds(leads, "u-041"), {"round_trip_rep"})
        self.assertEqual(kinds([l for l in leads if l.person_id == "party:Odd Co"]), {"customer_is_supplier"})
        self.assertTrue(any("netting shape" in w for w in warnings))

    def test_netting_partner_and_refund_not_flagged(self):
        leads, _ = self.build().run("round_trip")
        self.assertFalse([l for l in leads if l.party in ("Net Co", "Dup Supplier")])

    def test_processing_payer_is_role_bound(self):
        leads, _ = self.build(payer="u-001").run("round_trip")
        self.assertEqual(kinds(leads, "u-001"), {df.ROLE_BOUND_PREPARER})


# ---------------------------------------------------------------------------- (6) purchase cut-off
class CutoffTests(unittest.TestCase):
    def build(self):
        b = Builder()
        rng = random.Random(11)
        for s in range(20):
            for m in range(1, 14):
                y, mm = (2025, m) if m <= 12 else (2026, 1)
                for k in range(3):
                    b.invoice(f"Bg {s}", round(rng.uniform(100, 9000), 2), f"{y}-{mm:02d}-{4 + 8 * k:02d}")
        for name in ("Late Co", "Accrued Co"):
            for m in range(1, 12):
                for k in range(3):
                    b.invoice(name, 1000.0 + k, f"2025-{m:02d}-{5 + 7 * k:02d}")
            self.late = [b.invoice(name, 1000.0 + k, f"2026-01-{2 + k:02d}") for k in range(6)]
        b.entry("accrual", 3003.0, "2025-12-31", prep="u-020", appr="u-030", memo="Accrual - Accrued Co December",
                lines=[(REP, 3003.0, 0), (ACC, 0, 3003.0)])
        return b

    def test_unaccrued_shift_flagged_accrued_one_not(self):
        leads, warnings = self.build().run("purchase_cutoff")
        late = [l for l in leads if l.person_id == "party:Late Co"]
        self.assertEqual(kinds(late), {"purchase_cutoff"})
        self.assertFalse([l for l in leads if l.party == "Accrued Co"])
        self.assertTrue(any("covered by an accrual" in w for w in warnings))
        self.assertFalse([l for l in leads if not l.person_id.startswith(df.PLACEHOLDER_PREFIX)])   # clerk u-001: none

    def test_needs_a_financial_year(self):
        b = Builder()
        b.con.execute("UPDATE entry SET posting_date = '2025-01-07' WHERE memo_kind = 'opening_balances'")
        b.invoice("A Co", 10.0, "2025-01-09")
        leads, warnings = b.run("purchase_cutoff")
        self.assertEqual(leads, [])
        self.assertTrue(any("NOT EVALUATED" in w for w in warnings))


# --------------------------------------------------------------------------------- (7) reciprocal
class ReciprocalTests(unittest.TestCase):
    def build(self):
        b = Builder()
        rng = random.Random(13)
        for i in range(200):                                # u-050 approves most journals; team u-070/u-071 too
            prep = f"u-0{10 + i % 10}"
            b.entry("reclass", 100.0 + i, f"2025-0{1 + i % 9}-12", prep=prep, appr=rng.choice(["u-050", "u-070", "u-071"]),
                    lines=[(RENT, 1, 0), (REP, 0, 1)])
        for i in range(30):                                 # decoy team approves each other at their usual rate
            b.entry("reclass", 50.0 + i, "2025-04-04", prep="u-070" if i % 2 else "u-071",
                    appr="u-071" if i % 2 else "u-070", lines=[(RENT, 1, 0), (REP, 0, 1)])
        self.mutual = []
        for i in range(5):                                  # planted: two rare approvers approve each other
            self.mutual.append(b.entry("reclass", 700.0 + i, "2025-06-06", prep="u-060", appr="u-061",
                                       lines=[(RENT, 1, 0), (REP, 0, 1)]))
            self.mutual.append(b.entry("reclass", 800.0 + i, "2025-06-07", prep="u-061", appr="u-060",
                                       lines=[(RENT, 1, 0), (REP, 0, 1)]))
        return b

    def test_pair_flagged_team_not(self):
        leads, warnings = self.build().run("reciprocal")
        self.assertTrue(any("team workflow shape" in w for w in warnings))
        self.assertEqual({l.person_id for l in leads}, {"u-060", "u-061"})
        self.assertTrue(all(set(l.covers) == set(self.mutual) for l in leads))
        self.assertEqual(kinds(leads), {"reciprocal_approval"})


# --------------------------------------------------------------------------- (8) delegation scope
class DelegationScopeTests(unittest.TestCase):
    def build(self, scope="period-end close"):
        b = Builder()
        b.limit("gl", 0.0)
        b.limit("ap_sup", 10000.0)
        b.person("u-080", "Ledger accountant", "gl")
        b.person("u-081", "AP supervisor", "ap_sup")
        for m in range(1, 13):
            b.con.execute("INSERT INTO delegation VALUES ('u-090', 'u-080', ?, ?, ?)",
                          (f"2025-{m:02d}-25", f"2025-{m:02d}-28", scope))
            b.con.execute("INSERT INTO delegation VALUES ('u-090', 'u-081', ?, ?, ?)",
                          (f"2025-{m:02d}-25", f"2025-{m:02d}-28", scope))
            for k in range(6):                              # the close: journals above own limit, in scope by use
                b.entry("accrual", 500.0 + k, f"2025-{m:02d}-26", prep="u-020", appr="u-080",
                        lines=[(REP, 1, 0), (ACC, 0, 1)])
        for i in range(40):
            b.invoice(f"Bg {i}", 800.0 + i, f"2025-0{1 + i % 9}-09", appr="u-081")
        self.out = [b.invoice("Kil Co", 30000.0 + i, "2025-06-27", appr="u-080") for i in range(3)]
        b.invoice("Kil Co", 900.0, "2025-06-27", appr="u-081")          # within own limit: never judged
        return b

    def test_out_of_scope_flagged(self):
        leads, _ = self.build().run("delegation_scope")
        self.assertEqual(kinds(leads, "u-080"), {"delegation_out_of_scope"})
        self.assertEqual(set(leads[0].entries), set(self.out))
        self.assertFalse(kinds(leads, "u-081"))

    def test_scope_naming_the_family_covers_it(self):
        leads, _ = self.build(scope="supplier invoice approval").run("delegation_scope")
        self.assertEqual(leads, [])


class WriteTests(unittest.TestCase):
    def test_leads_store_as_free_rows_and_clerk_is_capped(self):
        b = SplitTests().build()
        leads, _ = b.run("splits")
        df.write_leads(b.con, leads)
        rows = list(b.con.execute("SELECT source, slot FROM evidence"))
        self.assertTrue(rows and all(r["source"] == "free" and r["slot"] == "none" for r in rows))
        ranked = {r.person_id: r for r in evidence.rank(b.con)}
        clerk = ranked["u-001"]
        self.assertLessEqual(clerk.score_db - clerk.prior_db, evidence.CONFIG["role_bound_cap_db"])


if __name__ == "__main__":
    unittest.main()
