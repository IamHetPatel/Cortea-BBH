"""Tests for engine.docparse. Run: python3 -m unittest tests.test_docparse (from the repo root)."""
import json
import pathlib
import sqlite3
import tempfile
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


def make_cache(folder: str, responses: dict, files: dict) -> pathlib.Path:
    """Write a small PBC cache: responses {name: body or raw text}, files {(document_id, filename): bytes}."""
    pbc = pathlib.Path(folder)
    (pbc / "docs").mkdir()
    for name, body in responses.items():
        (pbc / name).write_text(body if isinstance(body, str) else json.dumps(body), encoding="utf-8")
    for (document_id, filename), data in files.items():
        (pbc / "docs" / f"{document_id}__{filename}").write_bytes(data)
    return pbc


def response(entries: list, docs: list) -> dict:
    """Return a response body listing (document_id, filename, content_type) documents."""
    return {"resolved_scope": {"transaction_ids": entries},
            "documents": [{"document_id": d, "filename": f, "content_type": t} for d, f, t in docs]}


class ReviewRegressionTests(unittest.TestCase):
    """One test per reviewed defect, on the reviewers' triggering inputs."""

    # ---- HTML structure

    def test_header_rows_above_the_column_header_are_kept(self) -> None:
        fields = docparse.parse_html(
            "<table><thead><tr><th colspan=2>Overridden by Jane Roe (p-00123)</th></tr>"
            "<tr><th>Item</th><th>Amount</th></tr></thead><tbody><tr><td>X1</td><td>10.00</td></tr></tbody></table>")
        self.assertIn(("", None, "Text", "Overridden by Jane Roe (p-00123)"), fields)
        self.assertIn(("", 0, "Item", "X1"), fields)
        self.assertEqual([r[5] for r in docparse.expand("d", fields)].count("p-00123"), 1)

    def test_unclosed_tags(self) -> None:
        table = docparse.parse_html("<table><tr><th>Item<th>Amount<tr><td>X1<td>10.00<tr><td>X2<td>20.00</table>")
        self.assertEqual(table, [("", 0, "Item", "X1"), ("", 0, "Amount", "10.00"),
                                 ("", 1, "Item", "X2"), ("", 1, "Amount", "20.00")])
        self.assertEqual(docparse.parse_html("<p class='lb'>Approved by<p>Jane Roe (p-00123)"),
                         [("", None, "Approved by", "Jane Roe (p-00123)")])
        self.assertEqual(docparse.parse_html("<p class='rh'>Header<p>Approved by: Jane (p-00123)"),
                         [("", None, "Approved by", "Jane (p-00123)")])
        nested = docparse.parse_html("<ul><li>One<ul><li>Inner</ul><li>Two</ul>")
        self.assertEqual([v for _, _, _, v in nested], ["One", "Inner", "Two"])

    def test_label_then_line_break_then_value(self) -> None:
        self.assertEqual(docparse.parse_html("<span class='lb'>Approved by</span><br>Jane Roe (p-00123)"),
                         [("", None, "Approved by", "Jane Roe (p-00123)")])

    def test_empty_bold_keeps_the_label_text(self) -> None:
        self.assertEqual(docparse.parse_html("<p>Stores log entry <b></b></p>"),
                         [("", None, "Text", "Stores log entry")])

    def test_header_only_tables_are_stored(self) -> None:
        self.assertEqual(docparse.parse_csv("Item,Qty,Price\r\n"),
                         [("", None, "Item", ""), ("", None, "Qty", ""), ("", None, "Price", "")])
        self.assertEqual(docparse.parse_html("<table><tr><th>Item</th><th>Amount</th></tr></table>"),
                         [("", None, "Text", "Item"), ("", None, "Text", "Amount")])

    def test_header_in_plain_cells(self) -> None:
        want = [("", 0, "Date", "2025-01-01"), ("", 0, "Who", "Jane (p-00123)"), ("", 0, "Amount", "500")]
        row = "<tr><td>2025-01-01</td><td>Jane (p-00123)</td><td>500</td></tr>"
        bold = "<table><tr><td><b>Date</b></td><td><b>Who</b></td><td><b>Amount</b></td></tr>" + row + "</table>"
        plain = "<table><tr><td>Date</td><td>Who</td><td>Amount</td></tr>" + row + "</table>"
        self.assertEqual(docparse.parse_html(bold), want)
        self.assertEqual(docparse.parse_html(plain), want)

    def test_headerless_wide_rows_keep_row_index_and_names(self) -> None:
        fields = docparse.parse_html("<table><tr><td>a</td><td>Jane (p-00123)</td><td>c</td></tr>"
                                     "<tr><td>d</td><td>e</td><td>f</td><td>g</td></tr></table>")
        self.assertIn(("", 0, "Text", "Jane (p-00123)"), fields)       # not label 'Jane', value '(p-00123)'
        self.assertEqual([r for _, r, _, _ in fields], [0, 0, 0, 1, 1, 1, 1])

    def test_skipped_element_naming_a_person_is_kept(self) -> None:
        info: dict = {}
        fields = docparse.parse_html("<div class='micro'>Approved by: Jane (p-00123)</div>"
                                     "<div class='rh'>Page 1 of 2</div><div class='rh'>Draft</div>", info=info)
        self.assertEqual(fields, [("", None, "Approved by", "Jane (p-00123)")])
        self.assertEqual(info, {"kept_person": 1, "skipped_digit": 1})

    # ---- delimited text

    def test_preamble_value_with_unquoted_comma(self) -> None:
        fields = docparse.parse_csv("Record,Vendor master\r\nAddress,5 Linden Ave,Ashby Cross\r\nOwner,Jane\r\n\r\n"
                                    "Item,Qty,Price\r\nA,1,2\r\n")
        self.assertIn(("", None, "Record", "Vendor master"), fields)
        self.assertIn(("", None, "Address", "5 Linden Ave,Ashby Cross"), fields)
        self.assertIn(("", 0, "Item", "A"), fields)

    def test_preamble_without_blank_line(self) -> None:
        fields = docparse.parse_csv("Record,Journal\r\nSource,Acme\r\nAccount,Debit,Credit\r\nCASH,10.00,\r\nAP,,10.00\r\n")
        self.assertEqual(fields[:2], [("", None, "Record", "Journal"), ("", None, "Source", "Acme")])
        self.assertIn(("", 0, "Account", "CASH"), fields)
        self.assertIn(("", 1, "Credit", "10.00"), fields)

    def test_other_delimiters(self) -> None:
        semi = docparse.parse_bytes(b"Record;Journal\r\nApproved by;Jane Doe (p-00123)\r\n\r\n"
                                    b"Account;Debit;Credit\r\nCASH;10,00;\r\n", "text/csv", "j.csv")
        self.assertIn(("", None, "Approved by", "Jane Doe (p-00123)"), semi)
        self.assertIn(("", 0, "Debit", "10,00"), semi)
        want = [("", 0, "Account", "CASH"), ("", 0, "Debit", "10.00"), ("", 0, "Credit", "")]
        self.assertEqual(docparse.parse_bytes(b"Account\tDebit\tCredit\nCASH\t10.00\t\n"), want)
        self.assertEqual(docparse.parse_bytes(b"Account|Debit|Credit\nCASH|10.00|\n"), want)
        self.assertEqual(docparse.parse_bytes(b"Account,Debit,Credit\nCASH,10.00,\n"), want)
        self.assertEqual(docparse.detect_delimiter('Source,"Acme; Inc."\nRecords,"a | b"\n'), ",")

    # ---- content sniffing

    def test_sniff_by_content_type_and_extension(self) -> None:
        self.assertEqual(docparse.sniff(b"<p>Approved by: <b>Jane</b></p>"), "html")
        self.assertEqual(docparse.sniff(b"<?xml version='1.0'?><a>x</a>"), "html")
        self.assertEqual(docparse.sniff(b"<section>x</section>"), "html")
        self.assertEqual(docparse.sniff(b"\xef\xbb\xbf<h1>T</h1>", "text/csv", "x.csv"), "html")
        self.assertEqual(docparse.sniff(b"Dear Sir", "text/html"), "html")
        self.assertEqual(docparse.sniff(b"one line", None, "x.CSV"), "csv")
        self.assertEqual(docparse.sniff(b"a\tb\n1\t2\n", "text/tab-separated-values"), "csv")
        self.assertEqual(docparse.sniff(b"Note <div> in a cell,1\n", "text/csv"), "csv")
        self.assertEqual(docparse.sniff(b"Dear Sir,\nRegards,\n", "text/plain", "letter.txt"), "text")
        self.assertEqual(docparse.sniff(b"%PDF-1.7", "text/html", "x.html"), "binary")
        self.assertEqual(docparse.sniff(b"  \n"), "binary")

    def test_html_fragment_is_not_read_as_csv(self) -> None:
        fields = docparse.parse_bytes(b"<p>Approved by: <b>Jane Doe (p-00123)</b></p><p>Other</p>")
        self.assertEqual(fields, [("", None, "Approved by", "Jane Doe (p-00123)"), ("", None, "Text", "Other")])

    def test_unknown_text_is_one_text_field_per_line(self) -> None:
        js = docparse.parse_bytes(b'{"approved_by": "Jane Doe (p-00123)",\n "amount": 5}', "application/json", "a.json")
        self.assertEqual(js, [("", None, "Text", '{"approved_by": "Jane Doe (p-00123)",'), ("", None, "Text", '"amount": 5}')])
        self.assertEqual([r[5] for r in docparse.expand("d", js)], ["p-00123", None])
        letter = b"Dear Sir,\nWe write about invoice 5, which is overdue, again.\n\nRegards,\nJane Doe (p-00123)\n"
        for content_type in ("text/plain", None):
            got = docparse.parse_bytes(letter, content_type)
            self.assertEqual({l for _, _, l, _ in got}, {"Text"})
            self.assertEqual([v for _, _, _, v in got][-1], "Jane Doe (p-00123)")
            self.assertEqual(len(got), 4)

    # ---- person ids

    def test_person_id_pattern_from_ids(self) -> None:
        upper = docparse.person_id_pattern(["P-00123", "P-00456"])
        self.assertEqual(docparse.person_ids("Jane Doe (P-00123), item P-05, P-001234", upper), ["P-00123"])
        self.assertEqual(docparse.person_ids("X (E-00123)", docparse.person_id_pattern(["E-00001"])), ["E-00123"])
        self.assertEqual(docparse.person_ids("X (EMP00123) EMP1", docparse.person_id_pattern(["EMP00001"])), ["EMP00123"])
        short = docparse.person_id_pattern(["p-12", "p-7"])
        self.assertEqual(docparse.person_ids("a p-12 b p-7 c p-123", short), ["p-12", "p-7"])
        mixed = docparse.person_id_pattern(["p-00001", "c-00002"])
        self.assertEqual(docparse.person_ids("p-00009 c-00008 x-00007", mixed), ["p-00009", "c-00008"])
        for unusable in ([], ["00123"], ["abc"], ["p-1", "nodigits"]):
            self.assertIsNone(docparse.person_id_pattern(unusable))
        # a document spelling resolves to the spelling of the person table
        self.assertEqual(docparse.person_ids("Jane (p-00123), Bob (P-00999)", upper, {"p-00123": "P-00123"}),
                         ["P-00123", "P-00999"])

    def test_person_ids_read_from_labels(self) -> None:
        rows = docparse.expand("d", [("", None, "Jane Doe (p-00123)", ""),
                                     ("", None, "Signed by p-00001", "Ann (p-00002), Bob (p-00001)")])
        self.assertEqual([r[5] for r in rows], ["p-00123", "p-00002", "p-00001"])

    def test_kind_strips_trailing_id(self) -> None:
        cases = {"purchase_order_PO-123.html": "purchase_order", "PO123.pdf": "PO",
                 "2025-01-invoice.pdf": "invoice", "7.pdf": "7"}
        for filename, kind in cases.items():
            self.assertEqual(docparse.kind_of(filename), kind)

    # ---- load

    def test_load_takes_the_id_pattern_from_the_person_table(self) -> None:
        html = b"<p>Approved by: Jane Doe (EMP00123)</p><p>Old style: p-00123</p>"
        with tempfile.TemporaryDirectory() as folder:
            pbc = make_cache(folder, {"E1.json": response(["E1"], [("doc-1", "note-1.html", "text/html")])},
                             {("doc-1", "note-1.html"): html})
            con = memory_db()
            empty = docparse.load(con, pbc)
            self.assertIn("default", empty["person_id_pattern"])
            self.assertEqual([r[0] for r in con.execute("SELECT person_id FROM doc_field WHERE person_id IS NOT NULL")], ["p-00123"])
            con.executemany("INSERT INTO person (person_id, name) VALUES (?, ?)", [("EMP00123", "Jane Doe"), ("EMP00200", "Bob")])
            stats = docparse.load(con, pbc)
            self.assertIn("from 2 person ids", stats["person_id_pattern"])
            self.assertEqual([r[0] for r in con.execute("SELECT person_id FROM doc_field WHERE person_id IS NOT NULL")], ["EMP00123"])
            self.assertIn("person id pattern", docparse.summary(con, stats))
            con.execute("DELETE FROM person")
            con.execute("INSERT INTO person (person_id, name) VALUES ('no digits', 'X')")
            self.assertIn("WARNING", docparse.load(con, pbc)["person_id_pattern"])
            con.close()

    def test_garbage_parse_is_marked_unparsed_and_listed(self) -> None:
        long_label = b"This sentence has no delimiter at all and goes on well past sixty characters in length\n"
        docs = [("doc-1", "empty-1.csv", "text/csv"), ("doc-2", "long-2.csv", "text/csv"), ("doc-3", "good-3.csv", "text/csv")]
        with tempfile.TemporaryDirectory() as folder:
            pbc = make_cache(folder, {"E1.json": response(["E1"], docs)}, {
                ("doc-1", "empty-1.csv"): b"Item,Qty,Price\r\n",
                ("doc-2", "long-2.csv"): long_label,
                ("doc-3", "good-3.csv"): b"Item,Qty\r\nA,1\r\n"})
            con = memory_db()
            stats = docparse.load(con, pbc)
            self.assertEqual(sorted(stats["suspect"]), ["empty-1.csv", "long-2.csv"])
            parsed = dict(con.execute("SELECT filename, parsed FROM document").fetchall())
            self.assertEqual(parsed, {"empty-1.csv": 0, "long-2.csv": 0, "good-3.csv": 1})
            text = docparse.summary(con, stats)
            self.assertIn("only empty values or over-long labels", text)
            self.assertIn("unparsed (awaiting extraction): empty-1.csv, long-2.csv", text)
            con.close()

    def test_rerun_keeps_fields_another_step_stored(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            pbc = make_cache(folder, {"E1.json": response(["E1"], [("doc-1", "scan-1.pdf", "application/pdf")])},
                             {("doc-1", "scan-1.pdf"): b"%PDF-1.7 one"})
            con = memory_db()
            docparse.load(con, pbc)
            con.execute("INSERT INTO doc_field (document_id, section, label, value) VALUES ('doc-1', '', 'Approved by', 'X')")
            con.execute("UPDATE document SET parsed = 1 WHERE document_id = 'doc-1'")
            con.commit()
            stats = docparse.load(con, pbc)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM doc_field").fetchone()[0], 1)
            self.assertEqual(con.execute("SELECT parsed FROM document").fetchone()[0], 1)
            self.assertEqual(stats["kept"], ["scan-1.pdf"])
            (pbc / "docs" / "doc-1__scan-1.pdf").write_bytes(b"%PDF-1.7 two")     # the file changed: start over
            docparse.load(con, pbc)
            self.assertEqual(con.execute("SELECT COUNT(*) FROM doc_field").fetchone()[0], 0)
            self.assertEqual(con.execute("SELECT parsed FROM document").fetchone()[0], 0)
            con.close()

    def test_removed_document_and_unreadable_response_are_reported(self) -> None:
        with tempfile.TemporaryDirectory() as folder:
            pbc = make_cache(folder, {"E1.json": response(["E1"], [("doc-1", "note-1.csv", "text/csv")])},
                             {("doc-1", "note-1.csv"): b"Item,Qty\r\nA,1\r\n"})
            con = memory_db()
            self.assertEqual(docparse.load(con, pbc)["stale"], [])
            (pbc / "E1.json").write_text(json.dumps(response(["E1"], [])), encoding="utf-8")
            (pbc / "E2.json").write_text("{not json", encoding="utf-8")
            (pbc / "E3.json").write_text("[1, 2]", encoding="utf-8")
            stats = docparse.load(con, pbc)
            self.assertEqual(stats["stale"], ["note-1.csv"])
            self.assertEqual(stats["unreadable"], ["E2.json", "E3.json"])
            text = docparse.summary(con, stats)
            self.assertIn("in no cached response", text)
            self.assertIn("could not be read", text)
            con.close()

    def test_response_naming_several_entries_does_not_cross_link(self) -> None:
        docs = [("doc-1", "voucher-1.csv", "text/csv"), ("doc-2", "voucher-2.csv", "text/csv"),
                ("doc-3", "scan-3.pdf", "application/pdf")]
        with tempfile.TemporaryDirectory() as folder:
            pbc = make_cache(folder, {"batch.json": response(["GJ-1", "GJ-2", "GJ-3"], docs),
                                      "GJ-9.json": response(["GJ-9"], [("doc-9", "voucher-9.csv", "text/csv")])}, {
                ("doc-1", "voucher-1.csv"): b"Journal entry,GJ-1\r\nAmount,5\r\n",
                ("doc-2", "voucher-2.csv"): b"Journal entry,none\r\nAmount,5\r\n",
                ("doc-3", "scan-3.pdf"): b"%PDF-1.7 GJ-3",
                ("doc-9", "voucher-9.csv"): b"Amount,5\r\nNote,x\r\n"})
            con = memory_db()
            stats = docparse.load(con, pbc)
            links = [tuple(r) for r in con.execute("SELECT entry_number, document_id FROM entry_document ORDER BY 1")]
            self.assertEqual(links, [("GJ-1", "doc-1"), ("GJ-9", "doc-9")])
            self.assertEqual(stats["multi_responses"], ["batch.json"])
            self.assertEqual(stats["ambiguous"], ["voucher-2.csv (batch.json)", "scan-3.pdf (batch.json)"])
            self.assertIn("NOT linked to an entry", docparse.summary(con, stats))
            con.close()

    def test_summary_warns_when_kinds_are_not_read(self) -> None:
        docs = [(f"doc-{n}", name, "text/csv") for n, name in enumerate(["alpha.csv", "beta.csv", "gamma.csv"])]
        with tempfile.TemporaryDirectory() as folder:
            pbc = make_cache(folder, {"E1.json": response(["E1"], docs)},
                             {(d, f): b"Item,Qty\r\nA,1\r\n" for d, f, _ in docs})
            con = memory_db()
            text = docparse.summary(con, docparse.load(con, pbc))
            self.assertIn("WARNING: 3 kinds for 3 documents", text)
            self.assertIn("WARNING: no field holds a person id", text)
            con.close()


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

    def test_practice_totals(self) -> None:
        held = {d["document_id"] for f in PBC.glob("*.json") for d in json.loads(f.read_text()).get("documents", [])}
        self.assertEqual(self.stats["documents"], len(held))    # every cached document, whatever the cache holds today
        self.assertGreater(self.stats["fields"], 20 * len(held))
        for key in ("suspect", "unreadable", "ambiguous", "multi_responses", "stale", "kept"):
            self.assertEqual(self.stats[key], [], key)
        self.assertEqual(self.stats["kept_person"], 0)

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
