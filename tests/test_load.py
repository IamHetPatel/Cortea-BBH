"""Tests for engine.load against the practice dataset. Run: python3 -m unittest tests.test_load"""
import collections
import contextlib
import io
import re
import sqlite3
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from tests.practice_data import requires_ledger

from engine import db, load


def fresh_db(path: Path) -> sqlite3.Connection:
    """Open a scratch database with the engine schema (the real one is left alone)."""
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    con.executescript(db.SCHEMA)
    return con


@requires_ledger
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

    def test_new_summary_lines_report_nothing_unexplained(self) -> None:
        text = printed(self.summary)
        stats = self.summary["stats"]
        self.assertFalse(stats["ledger"])
        self.assertFalse(stats["fallback"])
        self.assertFalse(stats["person_unresolved"])
        self.assertFalse(stats["bad_dates"])
        self.assertFalse(stats["role_limit_skipped"])
        self.assertIn("date order, ledger: mdy (detected)", text)
        self.assertIn("decimal separator, ledger: dot, detected", text)
        self.assertIn("persons with role resolved: 60 / 350", text)
        self.assertIn("Production technician (87)", text)
        self.assertIn("person id cells that failed to resolve: 0", text)
        self.assertIn("ledger rows read: 107,930; stored in line: 107,930", text)
        self.assertIn("most payments on one invoice: 1", text)
        self.assertRegex(text, r"Accounts Payable\s+ap_invoice 7,306, ap_adjustment 30; by fallback 0")
        self.assertEqual(load.person_id_pattern(self.con).findall("Kofi D. Mercombe (p-00197)"), ["p-00197"])
        self.assertEqual(self.one("SELECT COUNT(*) FROM entry WHERE preparer_id = 'SYSTEM'")[0], 0)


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


LEDGER_HEADER = "Entry number,Line ID,Posting date,Source,Document number,Memo,Account,Debit,Credit,Preparer ID,Approver ID"


def make_dataset(root: Path, ledger_rows: list, records: dict) -> Path:
    """Write a small dataset folder: ledger.csv plus records/<name> files. Returns the folder."""
    (root / "records").mkdir(parents=True, exist_ok=True)
    (root / "ledger.csv").write_text("\n".join([LEDGER_HEADER, *ledger_rows]) + "\n", encoding="utf-8")
    for name, text in records.items():
        (root / "records" / name).write_text(text, encoding="utf-8", newline="")
    return root


def printed(summary: dict) -> str:
    """The text print_summary writes."""
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        load.print_summary(summary, 0.0)
    return out.getvalue()


class TempCase(unittest.TestCase):
    """Gives each test a scratch folder and an in-memory database."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.con = sqlite3.connect(":memory:")
        self.con.row_factory = sqlite3.Row
        self.con.executescript(db.SCHEMA)
        self.addCleanup(self.con.close)

    def write(self, name: str, text: str) -> Path:
        path = self.dir / name
        path.write_text(text, encoding="utf-8", newline="")
        return path


class RecordHeaderTest(TempCase):
    """Review finding 7 / B6: header detection in records CSVs."""

    def test_no_preamble_with_trailing_blank_line(self) -> None:
        header, body = load.read_record_csv(self.write("a.csv", "Person ID,Employee no,Name,Title\r\np-00001,100,Ann,Clerk\r\n\r\n"))
        self.assertEqual(header, ["person id", "employee no", "name", "title"])
        self.assertEqual([r["person id"] for r in body], ["p-00001"])

    def test_no_preamble_with_blank_line_between_data_rows(self) -> None:
        header, body = load.read_record_csv(self.write(
            "a.csv", "Person ID,Employee no,Name,Title\r\np-00001,100,Ann,Clerk\r\n\r\np-00002,101,Bob,Clerk\r\n"))
        self.assertEqual(header, ["person id", "employee no", "name", "title"])
        self.assertEqual([r["name"] for r in body], ["Ann", "Bob"])

    def test_preamble_in_two_blocks(self) -> None:
        header, body = load.read_record_csv(self.write(
            "a.csv", "Record,Staff directory\r\n\r\nPage,1\r\nFurther pages,no\r\n\r\n"
                     "Person ID,Employee no,Name,Title\r\np-00001,100,Ann,Clerk\r\n"))
        self.assertEqual(header, ["person id", "employee no", "name", "title"])
        self.assertEqual(len(body), 1)

    def test_repeated_header_row_is_not_a_person(self) -> None:
        _, body = load.read_record_csv(self.write(
            "a.csv", "Person ID,Employee no,Name,Title\r\np-00001,100,Ann,Clerk\r\n"
                     "Person ID,Employee no,Name,Title\r\np-00002,101,Bob,Clerk\r\n"))
        self.assertEqual([r["person id"] for r in body], ["p-00001", "p-00002"])

    def test_unknown_file_keeps_the_old_rule_and_is_reported(self) -> None:
        (self.dir / "records").mkdir()
        self.write("records/odd.csv", "Record,Bank accounts\r\n\r\nIBAN,Holder\r\nX1,Ann\r\n")
        self.write("records/staff.csv", "Person ID,Employee no,Name,Title\r\np-00001,100,Ann,Clerk\r\n")
        header, body = load.read_record_csv(self.dir / "records" / "odd.csv")
        self.assertEqual((header, len(body)), (["iban", "holder"], 1))
        report: dict = {}
        found = load.find_records(self.dir / "records", report)
        self.assertEqual(len(found["person"]), 1)
        self.assertEqual(report["unmatched"], [("odd.csv", ("iban", "holder"))])
        self.assertEqual(report["files"], [("person", "staff.csv", 1)])


class MemoFallbackTest(unittest.TestCase):
    """Review findings 8, 9 / A4: only anchored patterns match across Sources."""

    def setUp(self) -> None:
        self.lk = load.Lookups({"Acme Ltd": "supplier-1"}, {"Cust Co": "customer-1"}, {}, {})
        self.parser = load.MemoParser(self.lk)

    def test_open_patterns_do_not_match_a_renamed_source(self) -> None:
        for source, memo in (("Purchases", "Invoice INV-123 Acme Ltd"), ("Purchases", "Payment PO-123 Acme Ltd"),
                             ("Expenses", "Refund CN-22 Cust Co"), ("Sales", "Cust Co inv S-1"),
                             ("Purchases", "Acme Ltd inv 5"), ("Purchases", "Void duplicate entry - Acme Ltd inv 5")):
            self.assertIsNone(self.parser.parse(source, memo).pattern, (source, memo))

    def test_anchored_pattern_matches_another_source_and_is_flagged(self) -> None:
        p = self.parser.parse("Purchases", "AP pymt - Acme Ltd inv 5")
        self.assertEqual((p.pattern, p.party_id, p.fallback), ("ap_payment", "supplier-1", True))
        self.assertFalse(self.parser.parse("Cash Disbursements", "AP pymt - Acme Ltd inv 5").fallback)

    def test_payment_wording_under_ap_source_is_not_an_adjustment(self) -> None:
        for memo in ("AP pymt - Acme Ltd inv 5", "AP pymt - Ghost Ltd inv 5"):
            p = self.parser.parse("Accounts Payable", memo)
            self.assertEqual((p.pattern, p.fallback), ("ap_payment", True), memo)

    def test_unlisted_supplier_with_dash_is_an_invoice_and_pairs(self) -> None:
        for memo, party, ref in (("Alpha - Beta Ltd inv INV-5", "Alpha - Beta Ltd", "INV-5"),
                                 ("Newco - West Ltd inv 7", "Newco - West Ltd", "7")):
            inv = self.parser.parse("Accounts Payable", memo)
            self.assertEqual((inv.pattern, inv.party_kind, inv.party_name, inv.ref), ("ap_invoice", "other", party, ref))
            pay = self.parser.parse("Cash Disbursements", "AP pymt - " + memo)
            self.assertEqual((pay.pattern, pay.party_name, pay.ref), ("ap_payment", party, ref))

    def test_adjustment_prefixes_come_from_config(self) -> None:
        self.assertEqual({p.name: p.anchored for p in load.MEMO_PATTERNS if not p.anchored},
                         {"ap_adjustment": False, "ap_invoice": False, "loan_movement": False})
        adj = next(p for p in load.MEMO_PATTERNS if p.name == "ap_adjustment")
        for prefix in load.AP_ADJUSTMENT_PREFIXES:
            self.assertIn(re.escape(prefix), adj.regex.pattern)
            p = self.parser.parse("Accounts Payable", f"{prefix} - Ghost Ltd inv 9")
            self.assertEqual((p.pattern, p.party_name), ("ap_adjustment", "Ghost Ltd"))

    def test_pairing_needs_ap_invoice_source_and_payment_source(self) -> None:
        def entry(number: str, source: str, kind: str) -> list:
            return [number, "2025-01-0" + number[-1], source, None, "", 1.0, None, None, "other", "X Ltd", None,
                    "R1", None, None, kind]
        entries = {"E1": entry("E1", "Sales", "ap_invoice"), "E2": entry("E2", "Accounts Payable", "ap_invoice"),
                   "E3": entry("E3", "Cash Disbursements", "ap_payment"), "E4": entry("E4", "Bank", "ap_payment")}
        stats = collections.defaultdict(collections.Counter)
        pairs = load.pair_invoices(entries, {n: e[load.E_MEMO_KIND] for n, e in entries.items()}, stats)
        self.assertEqual(pairs, [("E2", "E3", 1)])
        self.assertEqual(sorted(stats["pairing"].values()), [1, 1])
        self.assertEqual(stats["pairing_info"]["max_payments_per_invoice"], 1)

    def test_pairing_reports_fan_out(self) -> None:
        def entry(number: str, source: str, kind: str) -> list:
            return [number, "2025-01-01", source, None, "", 1.0, None, None, "other", "X Ltd", None, "RENT", None, None, kind]
        entries = {"I1": entry("I1", "Accounts Payable", "ap_invoice"), "I2": entry("I2", "Accounts Payable", "ap_invoice"),
                   "P1": entry("P1", "Cash Disbursements", "ap_payment"), "P2": entry("P2", "Cash Disbursements", "ap_payment")}
        stats = collections.defaultdict(collections.Counter)
        self.assertEqual(len(load.pair_invoices(entries, {n: e[load.E_MEMO_KIND] for n, e in entries.items()}, stats)), 4)
        self.assertEqual(stats["pairing_info"]["max_payments_per_invoice"], 2)


class AmountTest(unittest.TestCase):
    """Review findings 10 / A1: money cells."""

    def test_reviewer_inputs(self) -> None:
        for raw, want in (("1.234,56", 1234.56), ("1234,56", 1234.56), ("(500.00)", -500.0), ("(1,234.50)", -1234.5),
                          ("$1,200.00", 1200.0), ("1 200.00", 1200.0), ("EUR 50,000", 50000.0), ("1,234.50", 1234.5),
                          ("56377012.32", 56377012.32), ("-12.5", -12.5), ("12.50-", -12.5), ("1,234,567", 1234567.0)):
            self.assertEqual(load.to_amount(raw), want, raw)
        for raw in ("50k", "abc", "1.2.3,4,5", "12/05"):
            self.assertIsNone(load.to_amount(raw), raw)
        self.assertIsNone(load.to_amount(""))

    def test_file_level_decimal_comma(self) -> None:
        self.assertEqual(load.to_amount("1,234"), 1234.0)              # default: comma groups thousands
        self.assertEqual(load.to_amount("1,234", True), 1.234)
        self.assertEqual(load.to_amount("1.234", True), 1234.0)
        self.assertIsNone(load.to_amount("1234,56", False))            # not a valid grouping: counted, not guessed
        self.assertEqual(load.choose_decimal_comma(collections.Counter(comma=3))[0], True)
        self.assertEqual(load.choose_decimal_comma(collections.Counter(dot=3))[0], False)
        flag, how = load.choose_decimal_comma(collections.Counter(dot=3, comma=1))
        self.assertIsNone(flag)
        self.assertIn("MIXED", how)

    def test_unparseable_limit_is_skipped_not_unlimited(self) -> None:
        stats = collections.defaultdict(collections.Counter)
        rows = [{"role": "clerk", "title": "Clerk", "approval limit": "50k"},
                {"role": "mgr", "title": "Manager", "approval limit": "EUR 50,000"},
                {"role": "ceo", "title": "Chief", "approval limit": "Unlimited"},
                {"role": "temp", "title": "Temp", "approval limit": ""}]
        out = {r[0]: r[2] for r in load.build_role_limits(rows, stats)}
        self.assertEqual(out, {"mgr": 50000.0, "ceo": None})
        self.assertEqual(len(stats["role_limit_skipped"]), 2)
        self.assertTrue(any("'50k'" in k for k in stats["role_limit_skipped"]))

    def test_role_limit_collisions_are_counted(self) -> None:
        stats = collections.defaultdict(collections.Counter)
        rows = [{"role": "buyer", "title": "Buyer", "approval limit": "5000", "scope": "goods"},
                {"role": "buyer", "title": "Buyer", "approval limit": "500", "scope": "services"},
                {"role": "buyer", "title": "Buyer", "approval limit": "5000", "scope": "goods"}]
        self.assertEqual(load.build_role_limits(rows, stats), [("buyer", "Buyer", 5000.0, "goods")])
        self.assertEqual(sum(stats["records"].values()), 1)


class DateTest(unittest.TestCase):
    """Review findings 10 / A2: dates."""

    def test_invalid_dates_are_none(self) -> None:
        self.assertIsNone(load.to_iso("13/02/2025"))                   # month 13 under month-first
        self.assertIsNone(load.to_iso("31/01/2025"))
        for raw in ("1/5/25", "Jan 5, 2025", "2025-02-30", "soon"):
            self.assertIsNone(load.to_iso(raw), raw)

    def test_day_first_and_other_shapes(self) -> None:
        self.assertEqual(load.to_iso("13/02/2025", "dmy"), "2025-02-13")
        self.assertEqual(load.to_iso("05/03/2025", "dmy"), "2025-03-05")
        self.assertEqual(load.to_iso("05/03/2025"), "2025-05-03")
        self.assertEqual(load.to_iso("31.01.2025", "dmy"), "2025-01-31")
        self.assertEqual(load.to_iso("2025-01-31 10:22"), "2025-01-31")
        self.assertEqual(load.to_iso("1/5/2025"), "2025-01-05")

    def test_order_detection(self) -> None:
        self.assertEqual(load.detect_date_order(["05/03/2025", "31/01/2025"]), "dmy")
        self.assertEqual(load.detect_date_order(["05/03/2025", "01/31/2025"]), "mdy")
        self.assertEqual(load.detect_date_order(["31/01/2025", "01/31/2025"]), "mixed")
        self.assertIsNone(load.detect_date_order(["05/03/2025", "2025-01-31"]))
        self.assertEqual(load.choose_date_order(["31/01/2025"])[0], "dmy")
        order, how = load.choose_date_order(["05/03/2025"], inherit="dmy")
        self.assertEqual(order, "dmy")
        self.assertIn("ASSUMED", how)
        with mock.patch.object(load, "DATE_ORDER", "dmy"):
            self.assertEqual(load.choose_date_order(["01/31/2025"]), ("dmy", "configured in DATE_ORDER"))

    def test_bad_record_dates_are_counted_per_table(self) -> None:
        stats = collections.defaultdict(collections.Counter)
        rows = [{"from": "p-1", "to": "p-2", "valid from": "31.01.2025", "valid to": "Jan 5, 2025"}]
        out = load.build_delegations(rows, load.PersonIndex(["p-1", "p-2"]), stats, "dmy")
        self.assertEqual(out[0][2:4], ("2025-01-31", None))
        self.assertEqual(dict(stats["bad_dates"]), {"delegation": 1})
        load.build_disclosures([{"filed on": "99/99/2025", "employee": "p-1"}], load.PersonIndex(["p-1"]), stats)
        self.assertEqual(stats["bad_dates"]["disclosure"], 1)


class PersonIdTest(unittest.TestCase):
    """Review finding A3: the person-id pattern comes from the staff directory."""

    def test_pattern_derived_from_directory_ids(self) -> None:
        for ids, cell, want in ((["P-00123", "P-00124"], "Jane Doe (P-00123)", "P-00123"),
                                (["E-00123", "E-7"], "Jane Doe (E-00123)", "E-00123"),
                                (["EMP00123", "EMP00200"], "(EMP00123)", "EMP00123"),
                                (["p-00001", "p-00350"], "Kofi D. Mercombe (p-00197)", "p-00197"),
                                (["p-00001"], "p-12", "p-12"),
                                (["1001", "1002"], "Ann (1002)", "1002")):
            self.assertEqual(load.person_id_in(cell, load.derive_person_id_regex(ids)), want, cell)
        regex = load.derive_person_id_regex(["p-00001"])
        for cell in ("supp-00123", "xp-00123", "p-00123x", "(E-00123)", "100234"):
            self.assertIsNone(regex.search(cell), cell)
        self.assertIsNone(load.derive_person_id_regex(["1001", "1002"]).search("amount 1003"))
        self.assertIs(load.derive_person_id_regex([]), load.PERSON_ID_RE)

    def test_many_shapes_fall_back_to_literal_ids(self) -> None:
        ids = [f"{chr(97 + i)}x{i}y{chr(98 + i)}" for i in range(load.MAX_ID_SHAPES + 1)]
        regex = load.derive_person_id_regex(ids)
        self.assertTrue(regex.search(f"Jo ({ids[3]})"))
        self.assertIsNone(regex.search("ax99yb"))

    def test_person_id_pattern_reads_the_person_table(self) -> None:
        con = sqlite3.connect(":memory:")
        self.addCleanup(con.close)
        con.executescript(db.SCHEMA)
        self.assertIs(load.person_id_pattern(con), load.PERSON_ID_RE)
        con.execute("INSERT INTO person (person_id, name) VALUES ('EMP00123', 'Jane Doe')")
        regex = load.person_id_pattern(con)
        self.assertEqual(regex.findall("Approved by Jane Doe (emp00123), not p-00123"), ["emp00123"])

    def test_index_canonical_id_and_unique_name_fallback(self) -> None:
        rows = [{"person id": "E-1", "name": "Jane Doe"}, {"person id": "E-2", "name": "Sam Poe"},
                {"person id": "E-3", "name": "Sam Poe"}]
        pidx = load.PersonIndex.from_rows(rows)
        self.assertEqual(pidx.find("Jane Doe (e-1)"), "E-1")
        self.assertEqual(pidx.find("Jane Doe (p-00123)"), "E-1")       # id of another format: unique full name
        self.assertEqual(pidx.find("JANE  DOE"), "E-1")
        self.assertIsNone(pidx.find("Sam Poe (p-00124)"))              # name is not unique
        self.assertIsNone(pidx.find("Nobody Known (X9)"))

    def test_unresolved_id_cells_are_counted(self) -> None:
        stats = collections.defaultdict(collections.Counter)
        rows = [{"person id": "E-1", "employee no": "1", "name": "Jane Doe", "title": "Clerk", "manager": "E-2"},
                {"person id": "E-2", "employee no": "2", "name": "Sam Poe", "title": "Boss", "manager": "Old Boss (p-9)"},
                {"person id": "E-3", "employee no": "3", "name": "Top Dog", "title": "Chief", "manager": "-"}]
        pidx = load.PersonIndex.from_rows(rows)
        persons = {p[0]: p[6] for p in load.build_persons(rows, {}, pidx, stats)}
        self.assertEqual(persons, {"E-1": "E-2", "E-2": None, "E-3": None})
        load.build_delegations([{"from": "Jane Doe (p-00123)", "to": "Ghost (p-00999)"}], pidx, stats)
        load.build_disclosures([{"employee": "Ghost (G1)"}, {"employee": "Sam Poe (E-2)"}], pidx, stats)
        self.assertEqual(dict(stats["person_unresolved"]),
                         {"person.manager": 1, "delegation.to": 1, "disclosure.employee": 1})


class RoleTest(unittest.TestCase):
    """Review finding A6: role coverage is counted."""

    def test_roles_resolved_and_unresolved_titles(self) -> None:
        stats = collections.defaultdict(collections.Counter)
        rows = [{"person id": "p-1", "name": "A", "title": "Buyer"}, {"person id": "p-2", "name": "B", "title": "Machine operator"},
                {"person id": "p-3", "name": "C", "title": "Machine operator"}, {"person id": "p-4", "name": "D", "title": "Planner"},
                {"person id": "p-5", "name": "E", "title": "Planner", "role": "buyer"},
                {"person id": "p-6", "name": "F", "title": "Buyer", "role": "not a role"}]
        persons = {p[0]: p[7] for p in load.build_persons(rows, {"buyer": "buyer"}, None, stats)}
        self.assertEqual(persons, {"p-1": "buyer", "p-2": None, "p-3": None, "p-4": None, "p-5": "buyer", "p-6": "buyer"})
        self.assertEqual((stats["role"]["resolved"], stats["role"]["total"]), (3, 6))
        self.assertEqual(stats["role_unresolved_titles"].most_common(), [("Machine operator", 2), ("Planner", 1)])


class SmallItemsTest(TempCase):
    """Review findings 11, 12, B1, B2."""

    def setUp(self) -> None:
        super().setUp()
        self.lk = load.Lookups({"Acme Ltd": "supplier-1"}, {"Cust Co": "customer-1"}, {}, {})

    def test_split_payee_off_list(self) -> None:
        for tail, want in (("eBay Inc per agreement", "eBay Inc"), ("3M Company per agreement", "3M Company"),
                           ("McDonald de la Cruz per agreement", "McDonald de la Cruz"),
                           ("Lormont Planning Q3 fee", "Lormont Planning"),
                           ("Lormont Planning INV-9 settlement", "Lormont Planning"),
                           ("State Department of Revenue sales tax", "State Department of Revenue"),
                           ("Lormont Planning Per Agreement Q1", "Lormont Planning Per Agreement"),   # merged later
                           ("Acme Ltd rent 2025-01", "Acme Ltd")):
            self.assertEqual(load.split_payee(tail, self.lk), want, tail)

    def test_split_payees_are_merged_into_the_shorter_name(self) -> None:
        def wire(number: str, name: str) -> list:
            return [number, "2025-01-01", "General", None, "", 1.0, None, None, "other", name, None, None, None, None, "wire"]
        entries = {"E1": wire("E1", "Lormont Planning"), "E2": wire("E2", "Lormont Planning"),
                   "E3": wire("E3", "Lormont Planning Per Agreement"), "E4": wire("E4", "Lormont Estates")}
        stats = collections.defaultdict(collections.Counter)
        load.merge_split_payees(entries, list(entries), stats)
        self.assertEqual([e[load.E_PARTY] for e in entries.values()],
                         ["Lormont Planning", "Lormont Planning", "Lormont Planning", "Lormont Estates"])
        self.assertEqual(dict(stats["wire"]), {"entries_merged_into_shorter_payee_name": 1, "distinct_unlisted_payees": 2})

    def test_names_match_ignoring_case_and_trailing_punctuation(self) -> None:
        lk = load.build_lookups([], [("supplier-1", "Acme Ltd", None, None), ("supplier-2", "Twin Co", None, None),
                                     ("supplier-3", "TWIN CO", None, None)], [])
        parser = load.MemoParser(lk)
        for memo in ("ACME LTD inv 5", "Acme Ltd. inv 5", "acme  ltd inv 5"):
            p = parser.parse("Accounts Payable", memo)
            self.assertEqual((p.party_kind, p.party_id, p.party_name, p.normalised), ("supplier", "supplier-1", "Acme Ltd", True), memo)
        self.assertFalse(parser.parse("Accounts Payable", "Acme Ltd inv 5").normalised)
        self.assertEqual(parser.parse("Accounts Payable", "twin co inv 5").party_kind, "other")   # ambiguous after normalising
        self.assertEqual(load.split_payee("ACME LTD settlement of account", lk), "ACME LTD")

    def test_employee_number_with_leading_zeros(self) -> None:
        lk = load.build_lookups([("p-1", "100", "Ann", None, None, None, None, None),
                                 ("p-2", "0200", "Bob", None, None, None, None, None),
                                 ("p-3", "7", "Cy", None, None, None, None, None),
                                 ("p-4", "007", "Di", None, None, None, None, None)], [], [])
        self.assertEqual(load.employee_id_for("0100", lk), "p-1")
        self.assertEqual(load.employee_id_for("200", lk), "p-2")
        self.assertEqual(load.employee_id_for("7", lk), "p-3")
        self.assertEqual(load.employee_id_for("007", lk), "p-4")
        self.assertIsNone(load.employee_id_for("0007", lk))             # 7 and 007 are two people

    def test_load_refuses_an_open_transaction_and_keeps_the_callers_row(self) -> None:
        make_dataset(self.dir, ["E1,L1,01/02/2025,General,,Reclass x,A,1.00,,,", "E1,L2,01/02/2025,General,,Reclass x,B,,1.00,,"], {})
        self.con.execute("INSERT INTO hypothesis (person_id, act) VALUES ('p-1', 'x')")
        self.assertTrue(self.con.in_transaction)
        with self.assertRaisesRegex(RuntimeError, "open transaction"):
            load.load("tiny", con=self.con, data_dir=self.dir)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM hypothesis").fetchone()[0], 1)
        self.con.commit()
        load.load("tiny", con=self.con, data_dir=self.dir)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM hypothesis").fetchone()[0], 1)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM line").fetchone()[0], 2)


class SmallDatasetTest(TempCase):
    """End to end on a made-up company whose formats differ from practice in every reviewed way."""

    def setUp(self) -> None:
        super().setUp()
        ledger = [
            'J1,L1,31/01/2025,Accounts Payable,D1,Newco - West Ltd inv 7,Source account EXP,"1.234,50",,SYSTEM,E-0002',
            'J1,L2,31/01/2025,Accounts Payable,D1,Newco - West Ltd inv 7,Source account AP,,"1.234,50",SYSTEM,E-0002',
            'J2,L3,05/02/2025,Cash Disbursements,D2,AP pymt - Newco - West Ltd inv 7,AP,"1.234,50",,Ann Lee (e-0001),E-0002',
            'J2,L4,05/02/2025,Cash Disbursements,D2,AP pymt - Newco - West Ltd inv 7,CASH,,"1.234,50",Ann Lee (e-0001),E-0002',
            'J3,L5,06/02/2025,Sales,D3,Cust Co inv S-1,AR,"(10,00)",,ROBOT-7,',
            'J3,L5,06/02/2025,Sales,D3,Cust Co inv S-1,REV,"99,00",,ROBOT-7,',
            'J3,L6,06/02/2025,Sales,D3,Cust Co inv S-1,REV,,abc,ROBOT-7,',
            'J4,L7,Feb 7 2025,Payroll,D4,Payroll 2025-02 employee 0100,PAY,"5,00",,,',
            'J5,L8,07/02/2025,Purchases,D5,AP pymt - ACME LTD. inv 9,AP,"7,00",,,',
        ]
        records = {
            "staff.csv": "Person ID,Employee no,Name,Title,Manager\r\nE-0001,100,Ann Lee,Clerk,Bo Chief (E-0002)\r\n\r\n"
                         "E-0002,200,Bo Chief,Chief,\r\nE-0003,300,Cy New,Machine operator,Old Boss (X-1)\r\n",
            "matrix.csv": "Role,Title,Approval limit,Scope\r\nchief,Chief,Unlimited,all\r\nclerk,Clerk,50k,own\r\n"
                          "chief,Chief,100,other\r\n",
            "suppliers.csv": "Supplier ID,Name,Category\r\nS1,Acme Ltd,goods\r\n",
            "delegations.csv": "Note,two block preamble\r\n\r\nPage,1\r\n\r\nFrom,To,Valid from,Valid to,Scope\r\n"
                               "Bo Chief (E-0002),Ann Lee (P-77),13/02/2025,28/02/2025,all\r\n"
                               "Bo Chief (E-0002),Ghost (P-99),01/02/2025,31/02/2025,all\r\n",
            "bank_accounts.csv": "IBAN,Holder\r\nX1,Ann\r\n",
        }
        make_dataset(self.dir, ledger, records)
        self.summary = load.load("tiny", con=self.con, data_dir=self.dir)
        self.text = printed(self.summary)

    def one(self, sql: str) -> sqlite3.Row:
        return self.con.execute(sql).fetchone()

    def test_day_first_dates_are_flipped_and_reported(self) -> None:
        self.assertEqual(self.one("SELECT posting_date FROM entry WHERE entry_number='J1'")[0], "2025-01-31")
        self.assertEqual(self.one("SELECT posting_date FROM entry WHERE entry_number='J2'")[0], "2025-02-05")
        self.assertEqual(self.one("SELECT lag_days FROM invoice_payment")[0], 5)
        self.assertIn("date order, ledger: dmy (detected, day-first)", self.text)
        self.assertIn("date order, delegation: dmy (detected, day-first)", self.text)
        self.assertEqual(self.one("SELECT posting_date FROM entry WHERE entry_number='J4'")[0], "Feb 7 2025")
        self.assertEqual(self.summary["stats"]["ledger"]["entry_dates_not_a_real_date_stored_as_written"], 1)
        self.assertEqual(tuple(self.one("SELECT valid_from, valid_to FROM delegation WHERE to_id IS NULL")), ("2025-02-01", None))
        self.assertEqual(dict(self.summary["stats"]["bad_dates"]), {"delegation": 1})
        self.assertIn("record dates that are not a real date (stored NULL): 1 ! delegation (1)", self.text)

    def test_decimal_comma_amounts_and_unparsed_cells(self) -> None:
        self.assertAlmostEqual(self.one("SELECT amount FROM entry WHERE entry_number='J1'")[0], 1234.50)
        self.assertAlmostEqual(self.one("SELECT debit FROM line WHERE line_id='L5'")[0], -10.0)
        self.assertIn("decimal separator, ledger: comma, detected", self.text)
        self.assertEqual(self.summary["stats"]["ledger"]["amount_cells_not_a_number_stored_as_NULL"], 1)
        self.assertIn("amount cells not understood, most common: abc (1)", self.text)

    def test_duplicate_line_id_is_dropped_counted_and_not_added_to_the_entry(self) -> None:
        self.assertEqual(self.summary["stats"]["ledger"]["rows_dropped_duplicate_line_id"], 1)
        self.assertEqual(self.one("SELECT COUNT(*) FROM line")[0], 8)
        self.assertIn("ledger rows read: 9; stored in line: 8", self.text)
        for number, amount, lines in self.con.execute(
                "SELECT e.entry_number, e.amount, (SELECT COALESCE(SUM(debit), 0) FROM line l "
                "WHERE l.entry_number = e.entry_number) FROM entry e"):
            self.assertAlmostEqual(amount, lines, places=2, msg=number)

    def test_person_ids_follow_the_directory_format(self) -> None:
        self.assertIn("person id pattern: ", self.text)
        self.assertIn("derived from 3 staff directory ids", self.text)
        j1 = self.one("SELECT preparer_id, approver_id FROM entry WHERE entry_number='J1'")
        self.assertEqual(tuple(j1), (None, "E-0002"))                  # SYSTEM is no person
        self.assertEqual(self.one("SELECT preparer_id FROM entry WHERE entry_number='J2'")[0], "E-0001")
        self.assertEqual(self.one("SELECT preparer_id FROM entry WHERE entry_number='J3'")[0], "ROBOT-7")
        self.assertEqual(self.summary["stats"]["ledger"]["preparer_or_approver_id_not_a_known_person_id_kept_as_written"], 1)
        self.assertEqual(self.one("SELECT manager_id FROM person WHERE person_id='E-0001'")[0], "E-0002")
        self.assertEqual(tuple(self.one("SELECT from_id, to_id FROM delegation WHERE valid_from='2025-02-13'")),
                         ("E-0002", "E-0001"))                         # 'Ann Lee (P-77)': unique full name
        self.assertEqual(dict(self.summary["stats"]["person_unresolved"]), {"person.manager": 1, "delegation.to": 1})
        self.assertIn("person id cells that failed to resolve: 2 !", self.text)
        self.assertEqual(load.person_id_pattern(self.con).findall("x (E-0003) y"), ["E-0003"])

    def test_limits_roles_and_collisions(self) -> None:
        self.assertEqual([tuple(r) for r in self.con.execute("SELECT role, approval_limit FROM role_limit")], [("chief", None)])
        self.assertIn("authority matrix row skipped, limit is neither a number nor unlimited: role 'clerk': approval limit '50k'",
                      self.text)
        self.assertIn("persons with role resolved: 1 / 3", self.text)
        self.assertIn("top titles with no role in the authority matrix: ", self.text)
        self.assertIn("Machine operator (1)", self.text)
        self.assertIn("role_limit rows dropped: a different row for the same role was already kept: 1", self.text)

    def test_memo_kinds_crosstab_and_fallback(self) -> None:
        kinds = dict(self.con.execute("SELECT entry_number, memo_kind FROM entry").fetchall())
        self.assertEqual(kinds, {"J1": "ap_invoice", "J2": "ap_payment", "J3": None, "J4": "payroll", "J5": "ap_payment"})
        self.assertEqual([tuple(r) for r in self.con.execute("SELECT * FROM invoice_payment")], [("J1", "J2", 5)])
        self.assertEqual(self.one("SELECT party_name FROM entry WHERE entry_number='J1'")[0], "Newco - West Ltd")
        self.assertEqual(dict(self.summary["stats"]["fallback"]), {"Purchases": 1})
        self.assertRegex(self.text, r"! Purchases\s+ap_payment 1; by fallback 1")
        self.assertRegex(self.text, r"! Sales\s+-, \(no pattern\) 1; by fallback 0")
        self.assertRegex(self.text, r"  Accounts Payable\s+ap_invoice 1; by fallback 0")
        self.assertIn("ap_payment entries outside the payment sources", self.text)
        self.assertIn("by text before the dash: Newco (1)", self.text)
        j5 = self.one("SELECT party_name, party_id FROM entry WHERE entry_number='J5'")
        self.assertEqual(tuple(j5), ("Acme Ltd", "S1"))                # matched after normalising
        self.assertEqual(self.one("SELECT employee_id FROM entry WHERE entry_number='J4'")[0], "E-0001")   # 0100 -> 100

    def test_records_report(self) -> None:
        self.assertEqual(self.one("SELECT COUNT(*) FROM person")[0], 3)    # no preamble, blank line inside
        self.assertEqual(self.one("SELECT COUNT(*) FROM delegation")[0], 2)  # preamble in two blocks
        self.assertIn("not loaded, header matches no table: bank_accounts.csv  columns: iban, holder", self.text)
        self.assertIn("person       <- staff.csv (3 rows)", self.text)
        self.assertIn("! optional columns of person: department COLUMN MISSING", self.text)
        self.assertEqual(sorted(self.summary["missing_records"]), ["access_right", "customer", "disclosure"])

    def test_no_pairs_warning(self) -> None:
        bare = make_dataset(self.dir / "bare", ["E1,L1,01/02/2025,General,,Reclass x,A,1.00,,,"], {})
        text = printed(load.load("bare", con=self.con, data_dir=bare))
        self.assertIn("no invoice-payment pair was made", text)
        self.assertIn("FALLBACK PERSON_ID_RE", text)


if __name__ == "__main__":
    unittest.main()
