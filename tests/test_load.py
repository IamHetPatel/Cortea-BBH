"""Tests for engine.load against the practice dataset. Run: python3 -m unittest tests.test_load"""
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path

from engine import db, load


def fresh_db(path: Path) -> sqlite3.Connection:
    """Open a scratch database with the engine schema (the real one is left alone)."""
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(db.SCHEMA)
    return con


class PracticeLoadTest(unittest.TestCase):
    """Loads practice once into a temporary database."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.con = fresh_db(Path(cls.tmp.name) / "engine.sqlite")
        started = time.time()
        cls.summary = load.load("practice", con=cls.con)
        cls.seconds = time.time() - started

    @classmethod
    def tearDownClass(cls) -> None:
        cls.con.close()
        cls.tmp.cleanup()

    def one(self, sql: str, *args: object) -> sqlite3.Row:
        """Fetch a single row."""
        return self.con.execute(sql, args).fetchone()

    def count(self, table: str) -> int:
        """Row count of a table."""
        return self.one(f"SELECT COUNT(*) FROM {table}")[0]

    def test_row_counts(self) -> None:
        self.assertEqual(self.count("line"), 107930)
        self.assertEqual(self.count("entry"), 45165)
        self.assertEqual(self.count("person"), 350)
        self.assertEqual(self.count("supplier"), 250)
        self.assertEqual(self.count("customer"), 666)
        for table in ("role_limit", "access_right", "delegation", "disclosure", "invoice_payment"):
            self.assertGreater(self.count(table), 0, table)

    def test_memo_kind_stored(self) -> None:
        con = self.con
        kinds = dict(con.execute("SELECT memo_kind, COUNT(*) FROM entry GROUP BY 1").fetchall())
        self.assertNotIn(None, kinds)
        for kind in ("ap_invoice", "ap_adjustment", "ap_payment", "wire"):
            self.assertGreater(kinds.get(kind, 0), 0, kind)
        pairs = con.execute("SELECT COUNT(*) FROM invoice_payment p JOIN entry i ON i.entry_number=p.invoice_entry "
                            "JOIN entry y ON y.entry_number=p.payment_entry "
                            "WHERE i.memo_kind='ap_invoice' AND y.memo_kind='ap_payment'").fetchone()[0]
        self.assertEqual(pairs, con.execute("SELECT COUNT(*) FROM invoice_payment").fetchone()[0])

    def test_under_twenty_seconds(self) -> None:
        self.assertLess(self.seconds, 20)

    def test_idempotent(self) -> None:
        before = load.table_counts(self.con)
        load.load("practice", con=self.con)
        self.assertEqual(load.table_counts(self.con), before)

    def test_entry_level_values(self) -> None:
        e = self.one("SELECT * FROM entry WHERE entry_number='GJ-2025-0000004'")
        self.assertEqual(e["posting_date"], "2025-01-02")
        self.assertEqual(e["source"], "Expense Claims")
        self.assertAlmostEqual(e["amount"], 94.80, places=2)
        self.assertEqual((e["preparer_id"], e["approver_id"]), ("p-00340", "p-00339"))
        opening = self.one("SELECT preparer_id, approver_id FROM entry WHERE entry_number='GJ-2025-0000001'")
        self.assertIsNone(opening["preparer_id"])      # SYSTEM
        self.assertEqual(opening["approver_id"], "p-00262")

    def test_account_prefix_removed(self) -> None:
        self.assertEqual(self.one("SELECT COUNT(*) FROM line WHERE account LIKE 'Source account%'")[0], 0)
        self.assertEqual(self.one("SELECT account FROM line WHERE line_id='JEL-00000321'")[0], "CASH 001 Cash")

    def test_entries_balance(self) -> None:
        dr, cr = self.one("SELECT SUM(debit), SUM(credit) FROM line")
        self.assertAlmostEqual(dr, cr, places=1)
        self.assertAlmostEqual(self.one("SELECT SUM(amount) FROM entry")[0], dr, places=1)

    def test_known_invoice_payment_pair(self) -> None:
        rows = self.con.execute(
            "SELECT payment_entry, lag_days FROM invoice_payment WHERE invoice_entry='GJ-2025-0000006'").fetchall()
        self.assertEqual([r["payment_entry"] for r in rows], ["GJ-2025-0003247"])
        inv = self.one("SELECT * FROM entry WHERE entry_number='GJ-2025-0000006'")
        pay = self.one("SELECT * FROM entry WHERE entry_number='GJ-2025-0003247'")
        self.assertEqual(inv["source"], "Accounts Payable")
        self.assertEqual(pay["source"], "Cash Disbursements")
        self.assertEqual((inv["party_name"], inv["ref"]), (pay["party_name"], pay["ref"]))
        self.assertEqual(inv["party_kind"], "supplier")
        self.assertTrue(inv["party_id"].startswith("supplier-"))
        lag = self.one("SELECT julianday(?) - julianday(?)", pay["posting_date"], inv["posting_date"])[0]
        self.assertEqual(rows[0]["lag_days"], int(lag))

    def test_adjustments_keep_party_and_ref_but_are_not_invoices(self) -> None:
        e = self.one("SELECT * FROM entry WHERE entry_number='GJ-2025-0001981'")
        self.assertEqual((e["party_name"], e["ref"]), ("Grenway Alloys Ltd", "INV-658329"))
        self.assertEqual(e["party_kind"], "supplier")
        self.assertIsNone(self.one("SELECT 1 FROM invoice_payment WHERE invoice_entry='GJ-2025-0001981'"))

    def test_expense_claim_employee_resolved(self) -> None:
        e = self.one("SELECT * FROM entry WHERE entry_number='GJ-2025-0000004'")
        self.assertEqual((e["ref"], e["employee_no"]), ("EC-5196", "770089"))
        person = self.one("SELECT person_id FROM person WHERE employee_no='770089'")
        self.assertEqual(e["employee_id"], person["person_id"])
        unresolved = self.one("SELECT COUNT(*) FROM entry WHERE employee_no IS NOT NULL AND employee_id IS NULL")[0]
        self.assertEqual(unresolved, 0)

    def test_sales_and_deposit_customers(self) -> None:
        e = self.one("SELECT * FROM entry WHERE memo='Quorridge Mining Consortium Inc inv INV-33783 SR 541303'")
        self.assertEqual((e["party_kind"], e["ref"], e["employee_no"]), ("customer", "INV-33783", "541303"))
        self.assertTrue(e["party_id"].startswith("customer-"))
        self.assertIsNotNone(e["employee_id"])
        d = self.one("SELECT * FROM entry WHERE entry_number='GJ-2025-0000092'")
        self.assertEqual((d["party_kind"], d["party_name"]), ("customer", "Kelstone Prospecting LLC"))

    def test_wire_payee(self) -> None:
        e = self.one("SELECT * FROM entry WHERE entry_number='GJ-2025-0000017'")
        self.assertEqual((e["party_kind"], e["party_name"]), ("other", "Braxington Properties LLC"))
        self.assertIsNone(e["party_id"])

    def test_records(self) -> None:
        self.assertIsNone(self.one("SELECT approval_limit FROM role_limit WHERE role='ceo'")[0])
        self.assertEqual(self.one("SELECT approval_limit FROM role_limit WHERE role='ap_sup'")[0], 10000.0)
        self.assertEqual(self.one("SELECT role FROM person WHERE lower(title)='accounts payable supervisor'")[0],
                         "ap_sup")
        d = self.one("SELECT * FROM delegation LIMIT 1")
        self.assertRegex(d["from_id"], r"^p-\d+$")
        self.assertRegex(d["to_id"], r"^p-\d+$")
        self.assertRegex(d["valid_from"], r"^\d{4}-\d{2}-\d{2}$")
        self.assertEqual(self.one("SELECT COUNT(*) FROM disclosure WHERE person_id NOT LIKE 'p-%'")[0], 0)
        self.assertEqual(self.one("SELECT COUNT(*) FROM disclosure WHERE supplier_id='-'")[0], 0)

    def test_every_practice_memo_matches_a_pattern(self) -> None:
        self.assertEqual(sum(self.summary["stats"]["unmatched"].values()), 0)


class MemoKindTest(unittest.TestCase):
    """The additive entry.memo_kind column is added to databases created before it existed."""

    def test_migrate_adds_column_to_old_database(self) -> None:
        con = sqlite3.connect(":memory:")
        self.addCleanup(con.close)
        con.executescript(db.SCHEMA.replace(",                  -- p-xxxxx resolved from employee_no\n"
                                            "    memo_kind       TEXT", "\n    --"))
        cols = lambda: [r[1] for r in con.execute("PRAGMA table_info(entry)")]
        self.assertNotIn("memo_kind", cols())
        db.migrate(con)
        db.migrate(con)
        self.assertEqual(cols()[-1], "memo_kind")


class UnitTest(unittest.TestCase):
    """Pure functions, no data files."""

    def setUp(self) -> None:
        self.lk = load.Lookups({"Acme - West Ltd": "supplier-1", "Bolt Co": "supplier-2"},
                               {"Cust Inc": "customer-1"}, {"123": "p-00001"}, {"Ann B. Lee": ("p-00001", "123")})
        self.parser = load.MemoParser(self.lk)

    def test_dates_and_ids(self) -> None:
        self.assertEqual(load.to_iso("01/27/2025"), "2025-01-27")
        self.assertEqual(load.to_iso("2025-01-27"), "2025-01-27")
        self.assertEqual(load.person_id_in("Kofi D. Mercombe (p-00197)"), "p-00197")
        self.assertIsNone(load.person_id_in("SYSTEM"))
        self.assertEqual(load.memo_shape("X inv INV-12/3"), "X inv INV-##/#")

    def test_supplier_name_containing_dash(self) -> None:
        p = self.parser.parse("Accounts Payable", "Acme - West Ltd inv SI-9/2")
        self.assertEqual((p.pattern, p.party_name, p.party_id, p.ref),
                         ("ap_invoice", "Acme - West Ltd", "supplier-1", "SI-9/2"))

    def test_unknown_supplier_is_other(self) -> None:
        p = self.parser.parse("Accounts Payable", "Void duplicate entry - Ghost Ltd inv 77-A")
        self.assertEqual((p.pattern, p.party_kind, p.party_name, p.party_id, p.ref),
                         ("ap_adjustment", "other", "Ghost Ltd", None, "77-A"))

    def test_wire_payee_split(self) -> None:
        self.assertEqual(load.split_payee("Bolt Co settlement of account", self.lk), "Bolt Co")
        self.assertEqual(load.split_payee("State Department of Revenue sales tax", self.lk),
                         "State Department of Revenue")
        self.assertEqual(load.split_payee("Ann B. Lee relocation allowance", self.lk), "Ann B. Lee")

    def test_unknown_source_falls_back_to_all_patterns(self) -> None:
        p = self.parser.parse("Some New Source", "AP pymt - Bolt Co inv 55")
        self.assertEqual((p.pattern, p.party_id, p.ref), ("ap_payment", "supplier-2", "55"))
        self.assertIsNone(self.parser.parse("Some New Source", "totally new memo 123").pattern)


if __name__ == "__main__":
    unittest.main()
