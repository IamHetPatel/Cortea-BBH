"""Tests for engine.kg: graph building, collisions and neighbourhoods on small in-memory databases."""
import contextlib
import hashlib
import io
import pathlib
import sqlite3
import tempfile
import unittest

from engine import api, db, evidence as ev, kg

NORA, OWEN, PIA, QUIN = "p-00001", "p-00002", "p-00003", "p-00004"
PAY1, PAY2, WIRE1, SALE1, JV1 = "GJ-0001", "GJ-0002", "GJ-0003", "GJ-0004", "GJ-0005"
PAYEE = "Vantor Holdings LLC"


class Base(unittest.TestCase):
    """Staff, a payee paid by wire, a payroll entry and helpers to add documents."""

    def setUp(self) -> None:
        self.con = sqlite3.connect(":memory:")
        self.con.executescript(db.SCHEMA)
        self.addCleanup(self.con.close)
        names = {NORA: "Nora T. Quill", OWEN: "Owen R. Pike", PIA: "Pia L. Rook", QUIN: "Quin S. Moss"}
        self.con.executemany("INSERT INTO person (person_id, employee_no, name, title, manager_id) VALUES (?,?,?,?,?)",
                             [(p, str(100 + i), n, "Clerk", QUIN if p != QUIN else None)
                              for i, (p, n) in enumerate(names.items())])
        self.con.execute("INSERT INTO supplier (supplier_id, name) VALUES ('supplier-00001', 'Brindle Works Ltd')")
        self.con.execute("INSERT INTO customer (customer_id, name) VALUES ('customer-000001', 'Calder Mills Co')")
        self.entry(PAY1, "payroll", employee=NORA)
        self.entry(PAY2, "payroll", employee=OWEN)
        self.entry(WIRE1, "wire", party=PAYEE, kind="other", preparer=PIA, approver=OWEN, amount=9000.0)
        self.entry(SALE1, "sales_invoice", party="Calder Mills Co", kind="customer", party_id="customer-000001",
                   employee=NORA)
        self.entry(JV1, "accrual", preparer=PIA, approver=PIA)
        self.con.execute("INSERT INTO line (line_id, entry_number, account, debit) VALUES"
                         " ('L1', ?, 'EXPENSE 001 Travel 123456', 5)", (JV1,))
        self.n = 0

    def entry(self, number: str, memo_kind: str, party: str = None, kind: str = None, party_id: str = None,
              employee: str = None, preparer: str = None, approver: str = None, amount: float = 100.0) -> None:
        self.con.execute(
            "INSERT INTO entry (entry_number, posting_date, source, amount, preparer_id, approver_id, party_kind,"
            " party_name, party_id, employee_id, memo_kind) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (number, "2025-03-01", "Any", amount, preparer, approver, kind, party, party_id, employee, memo_kind))

    def doc(self, kind: str, fields, entries=()) -> str:
        """fields: (label, value[, row_index[, section]]); 'Name (p-xxxxx)' values get person_id."""
        self.n += 1
        doc_id = f"doc-{self.n:03d}"
        self.con.execute("INSERT INTO document (document_id, kind, filename, parsed) VALUES (?,?,?,1)",
                         (doc_id, kind, doc_id + ".html"))
        for number in entries:
            self.con.execute("INSERT INTO entry_document VALUES (?, ?)", (number, doc_id))
        for f in fields:
            label, value = f[0], f[1]
            row = f[2] if len(f) > 2 else None
            section = f[3] if len(f) > 3 else ""
            pid = value.split("(")[-1].rstrip(")") if "(p-" in value else None
            self.con.execute("INSERT INTO doc_field (document_id, section, row_index, label, value, person_id)"
                             " VALUES (?,?,?,?,?,?)", (doc_id, section, row, label, value, pid))
        return doc_id

    def payee_setup(self) -> str:
        return self.doc("payee_setup", [
            ("Account", "BK-11112222"), ("Payee name as keyed", PAYEE), ("Address as keyed", "12 Elm Street; Hilltown"),
            ("First payment", PAY1), ("Account entered on that payment by", f"Pia L. Rook ({PIA})")], [WIRE1])

    def wire(self) -> str:
        return self.doc("wire_instruction", [
            ("Journal entry", WIRE1), ("Beneficiary name", PAYEE), ("Beneficiary account", "BK-1111 2222"),
            ("Debit account", "BK-00000001"), ("Prepared by", f"Pia L. Rook ({PIA})")], [WIRE1])

    def personnel(self, pid: str, name: str, home: str, entry: str, contact=None, account="BK-99990000") -> str:
        fields = [("Person ID", f"{name} ({pid})"), ("Home address", home), ("Payroll account", account),
                  ("Manager", f"Quin S. Moss ({QUIN})")]
        if contact:
            fields += [("Contact", contact[0], 0, "Emergency contacts and household"),
                       ("Address", contact[1], 0, "Emergency contacts and household")]
        return self.doc("personnel_file", fields, [entry])

    def registry(self, address: str, owners=(), directors=()) -> str:
        fields = [("Registration number", "REG-555"), ("Entity", PAYEE), ("Registered address", address)]
        fields += [("Name", n, i, "Shareholders") for i, n in enumerate(owners)]
        fields += [("Name", n, i, "Directors and officers") for i, n in enumerate(directors)]
        return self.doc("registry_extract", fields, [WIRE1])

    def graph(self) -> kg.Graph:
        return kg.compute(self.con)

    def edges(self, g: kg.Graph, etype: str):
        return [e for e in g.edges if e.type == etype]


class BuildTest(Base):
    def test_build_is_idempotent_and_writes_only_kg_tables(self) -> None:
        self.payee_setup()
        self.wire()
        self.personnel(OWEN, "Owen R. Pike", "45 Birch Rd; Lowfield", PAY2)

        def snapshot(only_kg: bool) -> str:
            h = hashlib.sha1()
            tables = [r[0] for r in self.con.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY 1")]
            for t in tables:
                if t.startswith("kg_") == only_kg and t != "sqlite_sequence":
                    h.update(t.encode())
                    for r in self.con.execute(f"SELECT * FROM {t} ORDER BY rowid"):
                        h.update(repr(tuple(r)).encode())
            return h.hexdigest()

        before = snapshot(only_kg=False)
        g = kg.build(self.con)
        first = snapshot(only_kg=True)
        kg.build(self.con)
        self.assertEqual(first, snapshot(only_kg=True))
        self.assertEqual(before, snapshot(only_kg=False))
        self.assertEqual(self.con.execute("SELECT count(*) FROM kg_edge").fetchone()[0], len(g.edges))
        stored = kg.stored(self.con)
        self.assertEqual(set(stored.edges), set(g.edges))
        self.assertEqual(set(stored.nodes), set(g.nodes))

    def test_every_edge_has_provenance(self) -> None:
        self.payee_setup()
        self.wire()
        self.personnel(OWEN, "Owen R. Pike", "45 Birch Rd; Lowfield", PAY2, contact=("Mara Z. Pike", "7 Ash Lane; Lowfield"))
        self.registry("45 Birch Road, Lowfield", owners=["Mara Z. Pike"])
        self.con.execute("INSERT INTO disclosure VALUES ('2024-01-01', ?, 'Brindle Works Ltd', 'supplier-00001', 'x')",
                         (NORA,))
        self.con.execute("INSERT INTO delegation VALUES (?, ?, '2025-01-01', NULL, 'journals')", (QUIN, OWEN))
        g = self.graph()
        self.assertTrue(g.edges)
        for e in g.edges:
            self.assertIn(e.source, ("free", "doc", "inferred"), e)
            if e.source == "doc":
                self.assertTrue(e.document_id, e)
            elif e.source == "free":
                self.assertTrue(e.entry_number or (e.field_label and "." in e.field_label), e)
        self.assertEqual(len(self.edges(g, "declared_interest")), 1)
        self.assertEqual(len(self.edges(g, "delegated_to")), 1)
        self.assertTrue(any(e.dst == QUIN for e in self.edges(g, "reports_to")))

    def test_contract_edges_from_documents(self) -> None:
        setup = self.payee_setup()
        wire = self.wire()
        g = self.graph()
        acct = "BK-11112222"
        self.assertIn(acct, g.nodes)
        self.assertNotIn("BK-1111 2222", g.nodes)          # one account written two ways is one node
        held = self.edges(g, "held_by")
        self.assertEqual([(e.src, e.dst, e.document_id) for e in held], [(acct, "payee:vantor holdings", setup)])
        paid = {(e.src, e.document_id, e.field_label) for e in self.edges(g, "paid_to")}
        self.assertEqual(paid, {(PAY1, setup, "First payment"), (WIRE1, wire, "Beneficiary account")})
        keyed = self.edges(g, "keyed_account")
        self.assertEqual([(e.src, e.dst) for e in keyed], [(PIA, PAY1)])   # "that payment" is the first payment
        self.assertTrue(any(e.src == PIA and e.dst == WIRE1 and e.source == "doc" for e in self.edges(g, "prepared")))
        self.assertTrue(any(e.src == PIA and e.dst == WIRE1 and e.source == "free" for e in self.edges(g, "prepared")))
        self.assertNotIn("BK-00000001", g.nodes)            # the company's own debit account is not a party account
        self.assertEqual([e.dst for e in self.edges(g, "paid_employee")], [NORA])

    def test_gl_accounts_and_sales_reps_are_not_payment_links(self) -> None:
        self.doc("journal_voucher", [("Journal entry", JV1), ("Account", "EXPENSE 001 Travel 123456", 0)], [JV1])
        self.doc("receipt_advice", [("Payer", "Calder Mills Co (customer-000001)"), ("Payer account", "BK-77776666")],
                 [SALE1])
        self.doc("bank_statement", [("Account", "BK-00000001"), ("Journal entry", SALE1, 0),
                                    ("Account", "BK-77776666", 0)], [SALE1])
        g = self.graph()
        self.assertFalse(any(n["label"].startswith("EXPENSE") for n in g.nodes.values()))
        self.assertEqual([e.dst for e in self.edges(g, "employee_on_entry")], [NORA])
        self.assertFalse(self.edges(g, "paid_employee"))
        self.assertEqual(kg.collisions(g), [])
        self.assertNotIn("BK-00000001", g.nodes)            # statement header: the company's own account
        self.assertTrue(any(e.src == SALE1 and e.dst == "BK-77776666" for e in self.edges(g, "paid_to")))


class CollisionTest(Base):
    def test_account_first_paid_to_an_employee_and_paid_to_a_payee(self) -> None:
        setup = self.payee_setup()
        wire = self.wire()
        found = kg.collisions(self.graph())
        accounts = [c for c in found if c["key"]["type"] == "account"]
        self.assertEqual(len(accounts), 1)
        c = accounts[0]
        self.assertEqual((c["key"]["id"], c["kind"], c["strength"]), ("BK-11112222", "staff_counterparty", "doc"))
        self.assertEqual(c["staff_ids"], [NORA])
        self.assertEqual({x["node"]["id"] for x in c["counterparties"]}, {"payee:vantor holdings"})
        self.assertEqual(c["documents"], sorted([setup, wire]))
        self.assertEqual(c["entries"], [PAY1, WIRE1])
        staff_path = c["staff"][0]["via"]
        self.assertEqual([e["type"] for e in staff_path], ["paid_to", "paid_employee"])
        self.assertEqual(staff_path[0]["field_label"], "First payment")
        self.assertIn("Nora T. Quill", c["summary"])
        self.assertEqual(kg.collisions(self.graph(), person=OWEN), [])

    def test_staff_home_is_the_registered_address_and_household_contact_owns_the_payee(self) -> None:
        pf = self.personnel(OWEN, "Owen R. Pike", "45 Birch Rd; Lowfield", PAY2, contact=("Mara Z. Pike", "7 Ash Lane"))
        reg = self.registry("45 Birch Road, Lowfield", owners=["Mara Z. Pike"])
        g = self.graph()
        found = kg.collisions(g, person=OWEN)
        by_type = {c["key"]["type"]: c for c in found}
        addr = by_type["address"]
        self.assertEqual(addr["key"]["id"], "address:45 birch road lowfield")
        self.assertEqual(addr["strength"], "doc")
        self.assertEqual(addr["documents"], sorted([pf, reg]))
        self.assertIn("REG-555", {x["node"]["id"] for x in addr["counterparties"]})
        name = by_type["person"]
        self.assertEqual(name["key"]["id"], "name:mara z pike")
        self.assertTrue(any("name match only" in f for f in name["flags"]))
        self.assertGreater(addr["score"], name["score"])
        self.assertEqual([e.type for e in self.edges(g, "owns")], ["owns"])
        self.assertFalse(self.edges(g, "directs"))

    def test_registry_name_equal_to_staff_is_an_inferred_lead_only(self) -> None:
        self.registry("9 Quay Road; Elsewhere", directors=["Nora T. Quill"])
        g = self.graph()
        same = self.edges(g, "same_name_as")
        self.assertEqual([(e.src, e.dst, e.source) for e in same], [("name:nora t quill", NORA, "inferred")])
        self.assertNotIn(("name:nora t quill", "REG-555"), {(e.src, e.dst) for e in self.edges(g, "owns")})
        found = kg.collisions(g, person=NORA)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["strength"], "inferred")
        self.assertEqual(kg.collisions(g, person=NORA, include_inferred=False), [])

    def test_shared_office_address_is_flagged_and_ranked_below(self) -> None:
        office = "1 Office Park; Lowfield"
        for pid, name, entry in ((NORA, "Nora T. Quill", PAY1), (OWEN, "Owen R. Pike", PAY2),
                                 (PIA, "Pia L. Rook", WIRE1)):
            self.personnel(pid, name, office, entry, account=f"BK-1000000{pid[-1]}")
        self.doc("vendor_master", [("Number", "supplier-00001"), ("Supplier ID", "supplier-00001", 0),
                                   ("Name", "Brindle Works Ltd", 0), ("Registered address", office, 0),
                                   ("Remittance account", "BK-55554444", 0), ("Registry no", "REG-777", 0)])
        self.payee_setup()
        self.wire()
        g = self.graph()
        found = kg.collisions(g)
        office_c = next(c for c in found if c["key"]["id"] == "address:1 office park lowfield")
        self.assertTrue(any("3 staff" in f for f in office_c["flags"]))
        self.assertEqual(found[0]["key"]["id"], "BK-11112222")
        self.assertTrue(any(e.src == "supplier-00001" and e.dst == "REG-777" for e in self.edges(g, "registered_as")))
        self.assertTrue(any(e.src == "supplier-00001" and e.dst == "BK-55554444"
                            for e in self.edges(g, "remittance_account")))

    def test_near_identical_addresses_give_an_inferred_edge(self) -> None:
        self.personnel(OWEN, "Owen R. Pike", "88 Stat1on Street; Pinebury", PAY2)
        self.registry("88 Station St; Pinebury")
        g = self.graph()
        sim = self.edges(g, "similar_address")
        self.assertEqual(len(sim), 1)
        self.assertEqual(sim[0].source, "inferred")
        found = kg.collisions(g, person=OWEN)
        self.assertEqual([c["strength"] for c in found], ["inferred"])
        self.assertFalse(kg.address_match("88 Station Street; Pinebury", "14 Station Street; Pinebury")["is_match"])

    def test_placeholder_holder_text_is_not_a_counterparty(self) -> None:
        self.personnel(OWEN, "Owen R. Pike", "45 Birch Rd; Lowfield", PAY2, account="BK-31313131")
        self.doc("account_holder", [("Account", "BK-31313131"), ("Account holder", "name as keyed on the payment"),
                                    ("Holder address", "None recorded")], [PAY2])
        g = self.graph()
        self.assertFalse(self.edges(g, "held_by"))
        self.assertEqual(kg.collisions(g), [])

    def test_two_staff_paid_to_one_account(self) -> None:
        self.personnel(OWEN, "Owen R. Pike", "45 Birch Rd; Lowfield", PAY2, account="BK-24242424")
        self.doc("payslip", [("Person ID", f"Nora T. Quill ({NORA})"), ("Paid to account", "BK-24242424")], [PAY1])
        found = kg.collisions(self.graph())
        self.assertEqual([(c["key"]["id"], c["kind"], c["staff_ids"]) for c in found],
                         [("BK-24242424", "staff_staff", [NORA, OWEN])])


class QueryTest(Base):
    def test_neighbourhood_hops_and_cap(self) -> None:
        self.payee_setup()
        self.wire()
        g = self.graph()
        only = kg.neighbourhood(g, [NORA], hops=0)
        self.assertEqual([n["id"] for n in only["nodes"]], [NORA])
        one = kg.neighbourhood(g, [NORA], hops=1)
        self.assertIn(PAY1, {n["id"] for n in one["nodes"]})
        self.assertNotIn("BK-11112222", {n["id"] for n in one["nodes"]})
        two = kg.neighbourhood(g, [NORA], hops=2)
        ids = {n["id"] for n in two["nodes"]}
        self.assertIn("BK-11112222", ids)
        self.assertTrue(all(e["src"] in ids and e["dst"] in ids for e in two["edges"]))
        self.assertTrue(any(e["collision"] for e in two["edges"]))
        capped = kg.neighbourhood(g, [NORA], hops=4, max_nodes=3)
        self.assertEqual(len(capped["nodes"]), 3)
        self.assertTrue(capped["truncated"])
        self.assertEqual(kg.neighbourhood(g, [NORA], hops=99)["hops"], kg.CONFIG["max_hops"])

    def test_hypothesis_neighbourhood_marks_evidence_and_role_records(self) -> None:
        setup = self.payee_setup()
        self.wire()
        h = ev.get_or_create_hypothesis(self.con, PIA, "wire", PAYEE)
        ev.add_evidence(self.con, h, "rare_actor", "g1", slot="S1", entry_number=PAY1, document_id=setup,
                        field_label="Account entered on that payment by", field_value=f"Pia L. Rook ({PIA})")
        ev.set_role_record(self.con, h, OWEN, "approver", "did_their_job", "within limit")
        sub = kg.hypothesis_neighbourhood(self.con, self.graph(), h, hops=1)
        nodes = {n["id"]: n for n in sub["nodes"]}
        self.assertTrue(nodes[PIA]["suspect"])
        self.assertEqual(nodes[OWEN]["verdict"]["verdict"], "did_their_job")
        self.assertEqual(nodes[setup]["slots"], ["S1"])
        self.assertEqual(sub["hypothesis"]["party_node"], "payee:vantor holdings")
        marked = [e for e in sub["edges"] if e["evidence"]]
        self.assertEqual([(e["src"], e["type"], e["dst"]) for e in marked], [(PIA, "keyed_account", PAY1)])
        with self.assertRaises(LookupError):
            kg.hypothesis_neighbourhood(self.con, self.graph(), 999)


class ApiAndCliTest(Base):
    def setUp(self) -> None:
        super().setUp()
        self.payee_setup()
        self.wire()
        h = ev.get_or_create_hypothesis(self.con, PIA, "wire", PAYEE)
        ev.add_evidence(self.con, h, "rare_actor", "g1", slot="S1", entry_number=PAY1, document_id="doc-001",
                        field_label="Account entered on that payment by", field_value=f"Pia L. Rook ({PIA})")
        self.con.commit()
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        path = pathlib.Path(self.tmp.name) / "engine.sqlite"
        with sqlite3.connect(path) as disk:
            self.con.backup(disk)
        disk.close()
        self.path = path
        self.settings = api.Settings("temp", path, pathlib.Path(self.tmp.name) / "docs")
        self.hid = h

    def get(self, target: str):
        try:
            return 200, api.dispatch(self.settings, "GET", target)
        except api.ApiError as exc:
            return exc.status, exc.message

    def test_endpoints(self) -> None:
        status, data = self.get(f"/api/kg?person={NORA}&hops=2")
        self.assertEqual(status, 200)
        self.assertEqual(data["seeds"], [NORA])
        self.assertTrue({"id", "type", "label", "attrs"} <= set(data["nodes"][0]))
        self.assertTrue({"src", "dst", "type", "source", "entry_number", "document_id", "field_label",
                         "field_value", "collision"} <= set(data["edges"][0]))
        self.assertEqual([c["key"]["id"] for c in data["collisions"]], ["BK-11112222"])
        status, data = self.get("/api/kg/collisions")
        self.assertEqual((status, data["count"]), (200, 1))
        self.assertTrue(all(e["collision"] for e in data["edges"]))
        self.assertIn("BK-11112222", {n["id"] for n in data["nodes"]})
        status, data = self.get(f"/api/kg?hypothesis={self.hid}&hops=1")
        self.assertEqual(status, 200)
        self.assertTrue(any(e["evidence"] for e in data["edges"]))
        status, data = self.get("/api/kg")
        self.assertEqual(status, 200)
        self.assertIn("counts", data)
        self.assertEqual(self.get("/api/kg?person=p-99999")[0], 404)
        self.assertEqual(self.get("/api/kg?hypothesis=999")[0], 404)
        self.assertEqual(self.get("/api/kg?person=p-00001&hops=x")[0], 400)
        self.assertEqual(self.get(f"/api/graph?hypothesis={self.hid}")[0], 200)
        with sqlite3.connect(self.path) as con:   # reads never create the kg tables
            self.assertIsNone(con.execute("SELECT 1 FROM sqlite_master WHERE name = 'kg_edge'").fetchone())

    def test_cli_dry_run_writes_nothing_and_build_writes_kg(self) -> None:
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(kg.main(["temp", "--db", str(self.path), "--dry-run"]), 0)
        self.assertIn("collisions: 1", out.getvalue())
        with sqlite3.connect(self.path) as con:
            self.assertIsNone(con.execute("SELECT 1 FROM sqlite_master WHERE name = 'kg_edge'").fetchone())
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(kg.main(["temp", "--db", str(self.path)]), 0)
        with sqlite3.connect(self.path) as con:
            self.assertGreater(con.execute("SELECT count(*) FROM kg_edge").fetchone()[0], 0)


if __name__ == "__main__":
    unittest.main()
