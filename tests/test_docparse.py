"""Tests for engine.docparse. Run: python3 -m unittest tests.test_docparse (from the repo root)."""
import pathlib
import sqlite3
import unittest

from engine import db, docparse

PBC = db.ROOT / "data" / "practice" / "pbc"
HAVE_CACHE = (PBC / "docs").is_dir()


def memory_db() -> sqlite3.Connection:
    """Return an empty in-memory database with the engine schema."""
    con = sqlite3.connect(":memory:")
    con.row_factory = sqlite3.Row
    con.executescript(db.SCHEMA)
    return con


class UnitTests(unittest.TestCase):
    """Parser behaviour on small synthetic inputs."""

    def test_kind(self) -> None:
        cases = {
            "purchase_order-6.html": "purchase_order",
            "payee_setup-ACCT-559360840395.html": "payee_setup",
            "bank_statement-2025-01-01..2026-01-31_entry_3247.csv": "bank_statement",
            "expense_receipt-31150.1.pdf": "expense_receipt",
            "brand_new_kind-X-1.html": "brand_new_kind",
            "nodash.csv": "nodash",
        }
        for filename, kind in cases.items():
            self.assertEqual(docparse.kind_of(filename), kind)

    def test_person_ids(self) -> None:
        self.assertEqual(docparse.person_ids("Mei P. Hartson (p-00169)"), ["p-00169"])
        self.assertEqual(docparse.person_ids("A (p-00001), B (p-00002), A (p-00001)"), ["p-00001", "p-00002"])
        self.assertEqual(docparse.person_ids("signed by p-00192"), ["p-00192"])
        self.assertEqual(docparse.person_ids("P-05 Thruster, supplier-00040, None recorded"), [])

    def test_several_ids_give_one_row_each(self) -> None:
        rows = docparse.expand("doc-x", [("", None, "To", "A (p-00001); B (p-00002)")])
        self.assertEqual([r[5] for r in rows], ["p-00001", "p-00002"])
        self.assertEqual({r[3] for r in rows}, {"To"})
        self.assertEqual({r[4] for r in rows}, {"A (p-00001); B (p-00002)"})

    def test_html_label_value_forms(self) -> None:
        html = """<html><head><title>x</title><style>.lb{color:red}</style></head><body>
        <div class="rh">Running header 123</div>
        <h1>Some record</h1>
        <div class="cell"><div class="lb">Overridden by</div><div class="vl">None recorded</div></div>
        <table><tr><th>Manager</th><td><div>Ann B. Cee (p-00019)</div></td></tr>
               <tr><th>Address</th><td><div>1 High St</div><div>Townville</div></td></tr></table>
        <dl><dt>Colour</dt><dd>blue</dd></dl>
        <p>Reference: AB-1</p>
        <div>Wire reference <b>WIRE-1</b> &nbsp;·&nbsp; Value date <b>2025-01-02</b></div>
        <div><span class="k">Accepted by <span class="dots">....</span>:</span><b><div>Dee E. Eff (p-00192)</div></b></div>
        <div class="big">USD 5.00</div><div class="biglb">Amount debited</div>
        <div>Party ID supplier-00001</div>
        <section><h3>Owners</h3>
          <table><thead><tr><th>Name</th><th>Holding</th></tr></thead>
          <tbody><tr><td>Gee H. Eye</td><td>60 percent</td></tr><tr><td>Jay K. Ell</td><td>40 percent</td></tr></tbody></table>
        </section>
        </body></html>"""
        fields = docparse.parse_html(html)
        pairs = {(s, r, l): v for s, r, l, v in fields}
        self.assertEqual(pairs[("", None, "Document title")], "Some record")
        self.assertEqual(pairs[("", None, "Overridden by")], "None recorded")
        self.assertEqual(pairs[("", None, "Manager")], "Ann B. Cee (p-00019)")
        self.assertEqual(pairs[("", None, "Address")], "1 High St; Townville")
        self.assertEqual(pairs[("", None, "Colour")], "blue")
        self.assertEqual(pairs[("", None, "Reference")], "AB-1")
        self.assertEqual(pairs[("", None, "Wire reference")], "WIRE-1")
        self.assertEqual(pairs[("", None, "Value date")], "2025-01-02")
        self.assertEqual(pairs[("", None, "Accepted by")], "Dee E. Eff (p-00192)")
        self.assertEqual(pairs[("", None, "Amount debited")], "USD 5.00")
        self.assertEqual(pairs[("", None, "Party ID")], "supplier-00001")
        self.assertEqual(pairs[("Owners", 0, "Name")], "Gee H. Eye")
        self.assertEqual(pairs[("Owners", 1, "Holding")], "40 percent")
        self.assertFalse(any("Running header" in v or "color" in v for _, _, _, v in fields))

    def test_html_messages(self) -> None:
        html = """<body><div class="msg"><div class="mh"><span class="f">A (p-00001)</span>
        <span class="d">2025-02-20 09:24</span></div><div class="to">To: B (p-00002)</div>
        <div class="subj">Hello</div><div class="b"><p>Line one.</p><p>Line two.</p></div></div>
        <div class="msg"><div class="mh"><span class="f">B (p-00002)</span></div><div class="b"><p>Ok</p></div></div></body>"""
        fields = docparse.parse_html(html)
        first = {l: v for s, r, l, v in fields if r == 0}
        self.assertEqual(first, {"From": "A (p-00001)", "Sent": "2025-02-20 09:24", "To": "B (p-00002)",
                                 "Subject": "Hello", "Body": "Line one.\nLine two."})
        self.assertEqual({l: v for s, r, l, v in fields if r == 1}, {"From": "B (p-00002)", "Body": "Ok"})

    def test_csv_preamble_and_tables(self) -> None:
        text = ("Record,Some statement\r\nSource,\"Acme, Inc.\"\r\nApproved by,None recorded\r\n\r\n"
                "Account,Debit,Credit\r\nCASH 001 Cash,10.00,\r\nTotal,10.00,10.00\r\n\r\n"
                "Later credits\r\nPeriod,Invoice\r\nNone recorded,-\r\n")
        fields = docparse.parse_csv(text)
        self.assertIn(("", None, "Source", "Acme, Inc."), fields)
        self.assertIn(("", None, "Approved by", "None recorded"), fields)
        self.assertIn(("", 0, "Account", "CASH 001 Cash"), fields)
        self.assertIn(("", 0, "Credit", ""), fields)
        self.assertIn(("", 1, "Debit", "10.00"), fields)
        self.assertIn(("Later credits", 0, "Period", "None recorded"), fields)
        self.assertEqual(docparse.parse_csv(text.replace("\r\n", "\n")), fields)

    def test_csv_without_preamble(self) -> None:
        fields = docparse.parse_csv("path,kind,title\r\na.csv,list,Staff\r\n")
        self.assertEqual(fields, [("", 0, "path", "a.csv"), ("", 0, "kind", "list"), ("", 0, "title", "Staff")])

    def test_binary_yields_nothing(self) -> None:
        self.assertEqual(docparse.parse_bytes(b"%PDF-1.7 Approved by: X (p-00001)"), [])
        self.assertEqual(docparse.parse_bytes(b"\xff\xd8\xff\xe0\x00\x10JFIF"), [])


@unittest.skipUnless(HAVE_CACHE, "practice PBC cache not present")
class CacheTests(unittest.TestCase):
    """The real cached practice documents, loaded into an in-memory database."""

    @classmethod
    def setUpClass(cls) -> None:
        cls.con = memory_db()
        cls.stats = docparse.load(cls.con, PBC)

    @classmethod
    def tearDownClass(cls) -> None:
        cls.con.close()

    def fields(self, kind: str, entry: str) -> list[sqlite3.Row]:
        """Return the fields of the documents of one kind linked to one entry."""
        return self.con.execute(
            "SELECT f.* FROM doc_field f JOIN document d USING (document_id) JOIN entry_document e USING (document_id) "
            "WHERE d.kind = ? AND e.entry_number = ?", (kind, entry)).fetchall()

    def test_every_text_document_has_fields(self) -> None:
        empty = self.con.execute(
            "SELECT filename FROM document d WHERE content_type IN ('text/html', 'text/csv') "
            "AND NOT EXISTS (SELECT 1 FROM doc_field f WHERE f.document_id = d.document_id)").fetchall()
        self.assertEqual([r[0] for r in empty], [])
        self.assertEqual(self.con.execute(
            "SELECT COUNT(*) FROM document WHERE content_type IN ('text/html','text/csv') AND parsed = 0").fetchone()[0], 0)
        self.assertEqual(self.stats["missing"], [])

    def test_binary_documents_unparsed(self) -> None:
        rows = self.con.execute(
            "SELECT d.parsed, (SELECT COUNT(*) FROM doc_field f WHERE f.document_id = d.document_id) "
            "FROM document d WHERE content_type NOT IN ('text/html', 'text/csv')").fetchall()
        self.assertTrue(rows)
        self.assertTrue(all(r[0] == 0 and r[1] == 0 for r in rows))

    def test_ap_voucher_override(self) -> None:
        hits = [f for f in self.fields("ap_voucher", "GJ-2025-0004550") if "Duplicate check overridden by" in f["label"]]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0]["person_id"], "p-00169")
        self.assertIsNone(hits[0]["row_index"])

    def test_journal_voucher_route(self) -> None:
        got = {f["label"]: f["value"] for f in self.fields("journal_voucher", "GJ-2025-0001475") if f["row_index"] is None}
        self.assertEqual(got["Approval route"], "override")
        self.assertIn("Approval recorded by", got)

    def test_payee_setup_fields(self) -> None:
        docs = self.con.execute("SELECT document_id FROM document WHERE kind = 'payee_setup'").fetchall()
        self.assertTrue(docs)
        for (doc,) in docs:
            labels = {r[0] for r in self.con.execute("SELECT label FROM doc_field WHERE document_id = ?", (doc,))}
            self.assertLessEqual({"Account", "Payee name as keyed", "First payment",
                                  "Account entered on that payment by"}, labels)

    def test_none_recorded_preserved(self) -> None:
        n = self.con.execute("SELECT COUNT(*) FROM doc_field WHERE value = 'None recorded' AND person_id IS NULL").fetchone()[0]
        self.assertGreater(n, 50)
        clean = self.con.execute(
            "SELECT COUNT(*) FROM doc_field f JOIN document d USING (document_id) WHERE d.kind = 'ap_voucher' "
            "AND f.label = 'Duplicate check overridden by' AND f.value = 'None recorded'").fetchone()[0]
        self.assertGreaterEqual(clean, 1)

    def test_tables_and_sections(self) -> None:
        row = self.con.execute(
            "SELECT COUNT(*) FROM doc_field f JOIN document d USING (document_id) WHERE d.kind = 'registry_extract' "
            "AND f.section <> '' AND f.row_index = 0 AND f.label = 'Name'").fetchone()[0]
        self.assertGreater(row, 0)
        change = self.fields("entry_change_history", "GJ-2025-0001475")
        self.assertTrue(any(f["label"] == "Changed by" and f["person_id"] == "p-00197" and f["row_index"] == 0 for f in change))

    def test_messages(self) -> None:
        labels = {r[0] for r in self.con.execute(
            "SELECT DISTINCT label FROM doc_field f JOIN document d USING (document_id) "
            "WHERE d.kind = 'entry_correspondence' AND f.row_index IS NOT NULL")}
        self.assertEqual(labels, {"From", "To", "Sent", "Subject", "Body"})

    def test_idempotent(self) -> None:
        before = self.con.execute("SELECT COUNT(*), COUNT(DISTINCT document_id) FROM doc_field").fetchone()
        docs = self.con.execute("SELECT COUNT(*) FROM document").fetchone()[0]
        links = self.con.execute("SELECT COUNT(*) FROM entry_document").fetchone()[0]
        docparse.load(self.con, PBC)
        self.assertEqual(tuple(self.con.execute("SELECT COUNT(*), COUNT(DISTINCT document_id) FROM doc_field").fetchone()), tuple(before))
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM document").fetchone()[0], docs)
        self.assertEqual(self.con.execute("SELECT COUNT(*) FROM entry_document").fetchone()[0], links)


if __name__ == "__main__":
    unittest.main()
