"""Tests for engine.api: a real server on a free port against a temporary database."""
import json
import pathlib
import sqlite3
import sys
import tempfile
import threading
import types
import unittest
import urllib.error
import urllib.request
from typing import Any, Dict, Optional, Tuple
from unittest import mock

from engine import api, db, evidence as ev

SUSPECT, CLERK, BOSS = "p-00002", "p-00001", "p-00003"
ENTRY, PAYMENT, DOC, PDF = "E-0001", "E-0002", "doc-aaa", "doc-outside"


def build(folder: pathlib.Path) -> api.Settings:
    """A small dataset: 30 staff, an invoice and its payment, one held document, one hypothesis."""
    docs = folder / "pbc" / "docs"
    docs.mkdir(parents=True)
    (docs / "doc-aaa__voucher.html").write_text("<html><body>voucher</body></html>", encoding="utf-8")
    (folder / "secret.txt").write_text("not a document", encoding="utf-8")
    con = sqlite3.connect(folder / "engine.sqlite")
    con.executescript(db.SCHEMA)
    con.executemany("INSERT INTO person (person_id, name, title, manager_id, role) VALUES (?,?,?,?,?)",
                    [(f"p-{i:05d}", f"Person {i}", "Clerk", BOSS, "clerk") for i in range(1, 31)])
    con.execute("INSERT INTO role_limit (role, title, approval_limit, scope) VALUES ('clerk', 'Clerk', 500, 'all')")
    con.executemany(
        "INSERT INTO entry (entry_number, posting_date, source, memo, amount, preparer_id, approver_id,"
        " party_kind, party_name, memo_kind) VALUES (?,?,?,?,?,?,?,?,?,?)",
        [(ENTRY, "2025-01-05", "Accounts Payable", "invoice", 100.0, CLERK, SUSPECT, "supplier", "Acme Ltd", "ap_invoice"),
         (PAYMENT, "2025-02-04", "Cash Disbursements", "payment", 100.0, CLERK, SUSPECT, "supplier", "Acme Ltd", "ap_payment")])
    con.executemany("INSERT INTO line (line_id, entry_number, account, debit, credit) VALUES (?,?,?,?,?)",
                    [("L1", ENTRY, "EXP 001", 100.0, None), ("L2", ENTRY, "AP 001", None, 100.0)])
    con.execute("INSERT INTO invoice_payment VALUES (?, ?, 30)", (ENTRY, PAYMENT))
    con.execute("INSERT INTO document (document_id, kind, filename, content_type, path, parsed) VALUES (?,?,?,?,?,1)",
                (DOC, "ap_voucher", "voucher.html", "text/html", str(docs / "doc-aaa__voucher.html")))
    con.execute("INSERT INTO document (document_id, kind, filename, content_type, path, parsed) VALUES (?,?,?,?,?,0)",
                (PDF, "contract_file", "secret.txt", "text/plain", str(folder / "secret.txt")))
    con.execute("INSERT INTO entry_document VALUES (?, ?)", (ENTRY, DOC))
    con.execute("INSERT INTO doc_field (document_id, section, label, value, person_id) VALUES (?, '', ?, ?, ?)",
                (DOC, "Approval recorded by", f"Person 2 ({SUSPECT})", SUSPECT))
    h = ev.get_or_create_hypothesis(con, SUSPECT, "payables", "Acme Ltd")
    ev.add_evidence(con, h, "strong", "free:pattern", source="free", note="pattern over 2 entries")
    ev.add_evidence(con, h, "approval_override_self", f"doc:{ENTRY}:override", slot="S1", entry_number=ENTRY,
                    document_id=DOC, field_label="Approval recorded by", field_value=f"Person 2 ({SUSPECT})")
    ev.add_evidence(con, h, "change_history_actor", f"doc:{ENTRY}:override", slot="S1", weight_db=5,
                    entry_number=ENTRY, document_id=DOC, field_label="Changed by", field_value=SUSPECT)
    ev.add_citation(con, h, ENTRY, DOC)
    ev.set_role_record(con, h, CLERK, "preparer", "did_their_job", "keys every invoice")
    ev.get_or_create_hypothesis(con, "p-00009", "wire", "")
    con.execute("INSERT INTO request_log (entry_number, hypothesis_id, reason) VALUES (?, ?, 'test')", (ENTRY, h))
    con.commit()
    con.close()
    return api.Settings("temp", folder / "engine.sqlite", docs)


class ApiTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.tmp = tempfile.TemporaryDirectory()
        cls.settings = build(pathlib.Path(cls.tmp.name))
        cls.server = api.make_server(cls.settings, port=0)
        cls.base = f"http://127.0.0.1:{cls.server.server_address[1]}"
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls) -> None:
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def call(self, path: str, method: str = "GET", headers: Optional[Dict[str, str]] = None
             ) -> Tuple[int, Any, Any]:
        """(status, parsed JSON or bytes, response headers)."""
        req = urllib.request.Request(self.base + path, method=method, headers=headers or {},
                                     data=b"{}" if method == "POST" else None)
        try:
            with urllib.request.urlopen(req, timeout=10) as resp:
                status, body, head = resp.status, resp.read(), resp.headers
        except urllib.error.HTTPError as exc:
            status, body, head = exc.code, exc.read(), exc.headers
            exc.close()
        if head.get_content_type() == "application/json":
            return status, json.loads(body), head
        return status, body, head

    def test_health_and_summary(self) -> None:
        self.assertEqual(self.call("/api/health")[:2], (200, {"ok": True, "dataset": "temp"}))
        status, data, _ = self.call("/api/summary")
        self.assertEqual(status, 200)
        self.assertEqual((data["entries"], data["persons"], data["documents_held"], data["units_spent"]),
                         (2, 30, 2, 1))
        self.assertEqual(data["hypotheses"], {"total": 2, "by_status": {"open": 2}})

    def test_hypotheses_ranked_filtered_limited(self) -> None:
        _, data, _ = self.call("/api/hypotheses")
        first, second = data["hypotheses"]
        self.assertGreater(first["score_db"], second["score_db"])
        self.assertEqual(first["person"], {"id": SUSPECT, "name": "Person 2", "title": "Clerk"})
        self.assertEqual((first["act"], first["party"], first["rank"]), ("payables", "Acme Ltd", 1))
        self.assertEqual(first["slots"], {"S1": True, "S2": False, "S3": False, "S4": False, "S5": True})
        self.assertEqual((first["status"], first["next_empty_slot"], first["vetoes"]), ("open", "S2", 0))
        self.assertEqual(len(self.call("/api/hypotheses?limit=1")[1]["hypotheses"]), 1)
        self.assertEqual(self.call("/api/hypotheses?status=accusable")[1]["matched"], 0)
        self.assertEqual(self.call("/api/hypotheses?status=open,vetoed")[1]["matched"], 2)
        self.assertEqual(self.call("/api/hypotheses?limit=abc")[0], 400)

    def test_hypothesis_detail_matches_replay(self) -> None:
        status, data, _ = self.call("/api/hypotheses/1")
        self.assertEqual(status, 200)
        con = self.settings.connect()
        self.addCleanup(con.close)
        expected = ev.replay(con, 1)
        self.assertAlmostEqual(data["score_db"], expected.score_db, places=2)
        self.assertAlmostEqual(data["prior_db"] + sum(e["counted_db"] for e in data["evidence"]),
                               expected.score_db, places=2)
        by_kind = [(e["kind"], e["counted_db"], e["fills_slot"]) for e in data["evidence"]]
        self.assertEqual(by_kind, [("strong", 7.0, None), ("approval_override_self", 7.0, "S1"),
                                   ("change_history_actor", 0.0, "S1"), ("citation", 0.0, "S5")])
        self.assertIn("same event", data["evidence"][2]["cap_reason"])
        self.assertEqual(data["evidence"][1]["field_label"], "Approval recorded by")
        self.assertEqual(data["slot_evidence"]["S1"], [2, 3])
        self.assertEqual(data["role_records"], [{"person": {"id": CLERK, "name": "Person 1", "title": "Clerk"},
                                                 "role_on_case": "preparer", "verdict": "did_their_job",
                                                 "reason": "keys every invoice"}])
        self.assertEqual(self.call("/api/hypotheses/99")[0], 404)
        self.assertEqual(self.call("/api/hypotheses/x")[0], 400)

    def test_veto_and_final_status(self) -> None:
        con = self.settings.connect(write=True)
        h = ev.get_or_create_hypothesis(con, "p-00020", "expenses", "")
        ev.add_veto(con, h, "veto_interest_declared", "veto:1", source="free")
        g = ev.get_or_create_hypothesis(con, "p-00021", "expenses", "")
        con.execute("UPDATE hypothesis SET status = 'accused' WHERE id = ?", (g,))
        con.commit()
        try:
            got = {x["id"]: x for x in self.call("/api/hypotheses")[1]["hypotheses"]}
            self.assertEqual((got[h]["status"], got[h]["vetoes"]), ("vetoed", 1))
            self.assertEqual((got[g]["status"], got[g]["computed_status"]), ("accused", "open"))
            self.assertEqual(self.call("/api/hypotheses?status=accused")[1]["matched"], 1)
        finally:
            con.execute("DELETE FROM evidence WHERE hypothesis_id = ?", (h,))
            con.execute("DELETE FROM hypothesis WHERE id IN (?, ?)", (h, g))
            con.commit()
            con.close()

    def test_person(self) -> None:
        status, data, _ = self.call(f"/api/persons/{SUSPECT}")
        self.assertEqual(status, 200)
        self.assertEqual(data["person"]["name"], "Person 2")
        self.assertEqual(data["manager"]["id"], BOSS)
        self.assertEqual(data["role"]["approval_limit"], 500)
        self.assertEqual([h["id"] for h in data["hypotheses"]], [1])
        self.assertEqual(data["entries"]["prepared"], [])
        self.assertEqual({r["memo_kind"]: r["entries"] for r in data["entries"]["approved"]},
                         {"ap_invoice": 1, "ap_payment": 1})
        self.assertEqual(self.call(f"/api/persons/{CLERK}")[1]["role_records"][0]["verdict"], "did_their_job")
        self.assertEqual(self.call("/api/persons/p-99999")[0], 404)

    def test_entry(self) -> None:
        status, data, _ = self.call(f"/api/entries/{ENTRY}")
        self.assertEqual(status, 200)
        self.assertEqual(data["entry"]["amount"], 100.0)
        self.assertEqual(len(data["lines"]), 2)
        self.assertEqual([d["document_id"] for d in data["documents"]], [DOC])
        self.assertEqual([(p["entry_number"], p["lag_days"]) for p in data["payments"]], [(PAYMENT, 30)])
        self.assertEqual(data["invoices"], [])
        self.assertEqual(data["preparer"]["name"], "Person 1")
        self.assertEqual(data["requested"]["reason"], "test")
        self.assertEqual([i["entry_number"] for i in self.call(f"/api/entries/{PAYMENT}")[1]["invoices"]], [ENTRY])
        self.assertEqual(self.call("/api/entries/nope")[0], 404)

    def test_document_and_raw(self) -> None:
        status, data, _ = self.call(f"/api/documents/{DOC}")
        self.assertEqual(status, 200)
        self.assertNotIn("path", data["document"])
        self.assertEqual(data["entries"], [ENTRY])
        self.assertEqual(data["fields"][0]["person_id"], SUSPECT)
        status, body, head = self.call(data["document"]["raw_url"])
        self.assertEqual((status, head.get_content_type()), (200, "text/html"))
        self.assertIn(b"voucher", body)
        self.assertEqual(head["Content-Security-Policy"], "sandbox")
        self.assertEqual(self.call("/api/documents/doc-zzz")[0], 404)

    def test_raw_refuses_files_outside_docs_folder(self) -> None:
        status, data, _ = self.call(f"/api/documents/{PDF}/raw")
        self.assertEqual(status, 403)
        self.assertNotIn("not a document", json.dumps(data))
        self.assertEqual(self.call("/api/documents/..%2F..%2Fsecret.txt/raw")[0], 404)
        con = self.settings.connect(write=True)
        con.execute("UPDATE document SET path = ? WHERE document_id = ?", ("../../secret.txt", PDF))
        con.commit()
        con.close()
        self.assertEqual(self.call(f"/api/documents/{PDF}/raw")[0], 403)

    def test_graph(self) -> None:
        status, data, _ = self.call("/api/graph?hypothesis=1")
        self.assertEqual(status, 200)
        nodes = {n["id"]: n for n in data["nodes"]}
        self.assertEqual({n["type"] for n in nodes.values()}, {"person", "party", "entry", "document"})
        self.assertEqual(set(nodes), {f"person:{SUSPECT}", f"person:{CLERK}", "party:Acme Ltd",
                                      f"entry:{ENTRY}", f"document:{DOC}"})
        self.assertEqual(nodes[f"person:{SUSPECT}"]["label"], "Person 2")
        edges = {(e["from"], e["to"], e["label"]) for e in data["edges"]}
        self.assertIn((f"person:{SUSPECT}", "party:Acme Ltd", "payables"), edges)
        self.assertIn((f"person:{CLERK}", f"entry:{ENTRY}", "prepared"), edges)
        self.assertIn((f"entry:{ENTRY}", f"document:{DOC}", "document"), edges)
        self.assertIn((f"person:{CLERK}", f"person:{SUSPECT}", "preparer: did_their_job"), edges)
        for a, b, _label in edges:
            self.assertIn(a, nodes)
            self.assertIn(b, nodes)
        self.assertEqual(self.call("/api/graph")[0], 400)
        self.assertEqual(self.call("/api/graph?hypothesis=99")[0], 404)

    def test_plan_and_reasoning_answer_501_without_their_modules(self) -> None:
        with mock.patch.dict(sys.modules, {api.PLAN_MODULE: None, api.LLM_MODULE: None}):
            status, data, _ = self.call("/api/plan?n=3")
            self.assertEqual(status, 501)
            self.assertIn("engine.planner", data["error"])
            status, data, _ = self.call("/api/hypotheses/1/reasoning", method="POST")
            self.assertEqual(status, 501)
            self.assertIn("engine.llm", data["error"])

    def test_plan_and_reasoning_call_their_modules(self) -> None:
        planner = types.ModuleType(api.PLAN_MODULE)
        planner.plan = lambda con, n=5: [{"entry_number": f"E-{i}", "persons": con.execute(
            "SELECT COUNT(*) FROM person").fetchone()[0]} for i in range(n)]
        llm = types.ModuleType(api.LLM_MODULE)
        llm.write_reasoning = lambda con, hypothesis_id: f"text for {hypothesis_id}"
        with mock.patch.dict(sys.modules, {api.PLAN_MODULE: planner, api.LLM_MODULE: llm}):
            status, data, _ = self.call("/api/plan?n=3")
            self.assertEqual((status, len(data["plan"]), data["plan"][0]["persons"]), (200, 3, 30))
            self.assertEqual(self.call("/api/hypotheses/1/reasoning", method="POST")[:2],
                             (200, {"hypothesis_id": 1, "draft": False, "reasoning": "text for 1"}))
            self.assertEqual(self.call("/api/hypotheses/99/reasoning", method="POST")[0], 404)

    def test_reasoning_refusal_is_409_and_draft_passes_the_flag(self) -> None:
        llm = types.ModuleType(api.LLM_MODULE)

        def write(con, hypothesis_id, require_accusable=True):
            if require_accusable:
                raise ValueError(f"hypothesis {hypothesis_id} is open, not accusable")
            return "draft text"
        llm.write_reasoning = write
        with mock.patch.dict(sys.modules, {api.LLM_MODULE: llm}):
            status, data, _ = self.call("/api/hypotheses/1/reasoning", method="POST")
            self.assertEqual(status, 409)
            self.assertIn("not accusable", data["error"])
            self.assertEqual(self.call("/api/hypotheses/1/reasoning?draft=1", method="POST")[:2],
                             (200, {"hypothesis_id": 1, "draft": True, "reasoning": "draft text"}))

    def test_unknown_status_filter_is_400(self) -> None:
        status, data, _ = self.call("/api/hypotheses?status=open,bogus")
        self.assertEqual(status, 400)
        self.assertIn("bogus", data["error"])
        self.assertEqual(self.call("/api/hypotheses?status=open,accused")[0], 200)

    def test_methods_unknown_paths_and_cors(self) -> None:
        self.assertEqual(self.call("/api/hypotheses/1/reasoning")[0], 405)
        self.assertEqual(self.call("/api/summary", method="POST")[0], 405)
        self.assertEqual(self.call("/api/nothing")[0], 404)
        self.assertEqual(self.call("/elsewhere")[0], 404)
        head = self.call("/api/health", headers={"Origin": "http://localhost:5173"})[2]
        self.assertEqual(head["Access-Control-Allow-Origin"], "http://localhost:5173")
        self.assertIsNone(self.call("/api/health", headers={"Origin": "https://evil.example"})[2]
                          ["Access-Control-Allow-Origin"])
        status, _, head = self.call("/api/hypotheses/1/reasoning", method="OPTIONS",
                                    headers={"Origin": "http://127.0.0.1:3000"})
        self.assertEqual((status, head["Access-Control-Allow-Origin"]), (204, "http://127.0.0.1:3000"))
        self.assertIsNone(api.cors_origin("http://localhost.evil.example"))

    def test_get_cannot_write(self) -> None:
        con = self.settings.connect()
        self.addCleanup(con.close)
        with self.assertRaises(sqlite3.OperationalError):
            con.execute("DELETE FROM person")

    def test_never_touches_the_cortea_client(self) -> None:
        source = pathlib.Path(api.__file__).read_text(encoding="utf-8")
        self.assertNotIn("import cortea_client", source)
        self.assertNotIn("engine.cortea_client", source)


class CliTest(unittest.TestCase):
    def test_missing_database_is_reported(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            settings = api.Settings("none", pathlib.Path(tmp) / "engine.sqlite", pathlib.Path(tmp))
            with self.assertRaises(FileNotFoundError):
                api.make_server(settings, port=0)
            self.assertFalse((pathlib.Path(tmp) / "engine.sqlite").exists())

    def test_empty_database_serves_empty_lists(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = pathlib.Path(tmp) / "engine.sqlite"
            sqlite3.connect(path).close()
            settings = api.Settings("empty", path, pathlib.Path(tmp))
            api.prepare(settings)
            self.assertEqual(api.dispatch(settings, "GET", "/api/hypotheses")["hypotheses"], [])
            self.assertEqual(api.dispatch(settings, "GET", "/api/summary")["hypotheses"]["total"], 0)
            self.assertIn("0 hypotheses", api.describe(settings))


if __name__ == "__main__":
    unittest.main()
