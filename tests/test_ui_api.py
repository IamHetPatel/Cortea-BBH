"""Tests for engine.ui_api (the /engine UI contract): real servers on free ports against a temporary database.

No test reaches Cortea: the live hooks (_live_pbc, _live_accuse, _live_usage, _refresh) are replaced with
fakes, and engine.cortea_client is replaced in sys.modules by a module that fails the test if touched.
"""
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
from typing import Any, Dict, List, Optional, Tuple
from unittest import mock

from engine import api, db, evidence as ev, ui_api

SUSPECT, CLERK, BOSS, OTHER = "p-00002", "p-00001", "p-00003", "p-00009"
INVOICE, PAYMENT, WIRE2, NEW1, NEW2, NEW3, NEW4, FILED = (
    "E-0001", "E-0002", "E-0003", "E-0010", "E-0011", "E-0012", "E-0013", "E-0020")
DOC_ACT, DOC_OWNER, DOC_LOG = "doc-act", "doc-owner", "doc-log"


def build(folder: pathlib.Path) -> api.Settings:
    """30 staff; an accusable hypothesis (all five slots), an open one, a party placeholder and a vetoed one."""
    docs = folder / "pbc" / "docs"
    docs.mkdir(parents=True)
    for doc in (DOC_ACT, DOC_OWNER):
        (docs / f"{doc}__file.html").write_text(f"<html><body>{doc}</body></html>", encoding="utf-8")
    (docs / f"{DOC_LOG}__log.csv").write_text("Changed by,Field\nPerson 2 (p-00002),Bank account\n", encoding="utf-8")
    (folder / "pbc" / f"{FILED}.json").write_text("{}", encoding="utf-8")   # the client's cache already has it
    con = sqlite3.connect(folder / "engine.sqlite")
    con.executescript(db.SCHEMA)
    con.executemany("INSERT INTO person (person_id, employee_no, name, title, department, manager_id) VALUES (?,?,?,?,?,?)",
                    [(f"p-{i:05d}", f"EMP-{i:04d}", f"Person {i}", "Clerk", "Finance", BOSS) for i in range(1, 31)])
    entries = [
        (INVOICE, "2025-01-05", "Accounts Payable", 100.0, CLERK, SUSPECT, "Acme Ltd"),
        (PAYMENT, "2025-02-04", "Cash Disbursements", 100.0, CLERK, SUSPECT, "Acme Ltd"),
        (WIRE2, "2026-01-10", "Cash Disbursements", 250.0, SUSPECT, SUSPECT, "Acme Ltd"),
        (NEW1, "2025-03-01", "General", 10.0, CLERK, None, None),
        (NEW2, "2025-03-02", "General", 20.0, CLERK, None, None),
        (NEW3, "2025-03-03", "General", 30.0, CLERK, None, None),
        (NEW4, "2025-03-04", "General", 40.0, CLERK, None, None),
        (FILED, "2025-03-05", "General", 50.0, CLERK, None, None),
    ]
    con.executemany("INSERT INTO entry (entry_number, posting_date, source, memo, amount, preparer_id, approver_id,"
                    " party_name) VALUES (?,?,?,?,?,?,?,?)",
                    [(n, d, s, f"memo {n}", a, p, ap, party) for n, d, s, a, p, ap, party in entries])
    con.executemany("INSERT INTO line (line_id, entry_number, account, debit, credit) VALUES (?,?,?,?,?)",
                    [(f"L{i}a", n, "EXP 001 Expenses", a, None) for i, (n, _, _, a, *_rest) in enumerate(entries)]
                    + [(f"L{i}b", n, "AP 001 Accounts payable", None, a) for i, (n, _, _, a, *_rest) in enumerate(entries)])
    for doc, kind, ctype, name in ((DOC_ACT, "approval_record", "text/html", "file.html"),
                                   (DOC_OWNER, "registry_extract", "text/html", "file.html"),
                                   (DOC_LOG, "entry_change_history", "text/csv", "log.csv")):
        con.execute("INSERT INTO document (document_id, kind, filename, content_type, path, content_sha, parsed)"
                    " VALUES (?,?,?,?,?,?,1)", (doc, kind, name, ctype, str(docs / f"{doc}__{name}"), f"sha-{doc}"))
        con.execute("INSERT INTO entry_document VALUES (?, ?)", (INVOICE, doc))
    con.executemany("INSERT INTO doc_field (document_id, section, label, value, person_id) VALUES (?, '', ?, ?, ?)",
                    [(DOC_ACT, "Approval recorded by", f"Person 2 ({SUSPECT})", SUSPECT),
                     (DOC_ACT, "Approval route", "override", None),
                     (DOC_OWNER, "Registered owner", "Person 2", None),
                     (DOC_LOG, "Changed by", f"Person 2 ({SUSPECT})", SUSPECT)])
    h = ev.get_or_create_hypothesis(con, SUSPECT, "payables", "Acme Ltd")
    ev.add_evidence(con, h, "double_paid_invoice", "free:acme", source="free", entry_number=INVOICE,
                    note=f"invoice paid twice | entries: {PAYMENT}, {WIRE2}")
    ev.add_evidence(con, h, "approval_override_self", f"act:{INVOICE}", slot="S1", entry_number=INVOICE,
                    document_id=DOC_ACT, field_label="Approval recorded by", field_value=f"Person 2 ({SUSPECT})")
    ev.add_evidence(con, h, "registry_owner_match", f"owner:{INVOICE}", slot="S2", entry_number=INVOICE,
                    document_id=DOC_OWNER, field_label="Registered owner", field_value="Person 2")
    ev.add_evidence(con, h, "change_history_actor", f"log:{INVOICE}", slot="S3", entry_number=INVOICE,
                    document_id=DOC_LOG, field_label="Changed by", field_value=f"Person 2 ({SUSPECT})")
    ev.add_citation(con, h, INVOICE, DOC_ACT)
    ev.add_innocence_checked(con, h, note="tested against evidence 2,3. no veto applies")
    ev.set_role_record(con, h, CLERK, "preparer", "did_their_job", "keys every invoice")
    o = ev.get_or_create_hypothesis(con, OTHER, "wire", "")
    ev.add_evidence(con, o, "weak", "free:other", source="free", entry_number=NEW1, note="one odd wire")
    p = ev.get_or_create_hypothesis(con, "party:Acme Ltd", "payables", "Acme Ltd")
    ev.add_evidence(con, p, "weak", "free:party", source="free", entry_number=PAYMENT, note="party lead")
    v = ev.get_or_create_hypothesis(con, "p-00020", "expenses", "")
    ev.add_evidence(con, v, "weak", "free:veto", source="free", entry_number=NEW2, note="claims")
    ev.add_veto(con, v, "veto_interest_declared", "veto:1", source="free", entry_number=NEW2, note="declared in time")
    ev.get_or_create_hypothesis(con, "p-00021", "wire", "")   # no evidence: no provenance, never a lead
    con.execute("INSERT INTO request_log (entry_number, hypothesis_id, reason) VALUES (?, NULL, 'earlier')", (NEW4,))
    con.commit()
    con.close()
    return api.Settings("temp", folder / "engine.sqlite", docs)


def _forbidden_client() -> types.ModuleType:
    """A stand-in for engine.cortea_client that fails loudly if any test reaches it."""
    mod = types.ModuleType("engine.cortea_client")

    def boom(*_a: Any, **_k: Any) -> None:
        raise AssertionError("a test reached engine.cortea_client")
    mod.pbc = mod.usage = mod._call = boom   # type: ignore[attr-defined]
    return mod


class _Server:
    def __init__(self, settings: api.Settings, live: bool) -> None:
        self.server = api.make_server(settings, port=0, live=live)
        self.base = f"http://127.0.0.1:{self.server.server_address[1]}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self) -> None:
        self.server.shutdown()
        self.server.server_close()

    def call(self, path: str, method: str = "GET", body: Optional[Any] = None,
             headers: Optional[Dict[str, str]] = None) -> Tuple[int, Any]:
        data = json.dumps(body).encode() if body is not None else None
        req = urllib.request.Request(self.base + path, method=method, data=data,
                                     headers={"Content-Type": "application/json", **(headers or {})})
        try:
            with urllib.request.urlopen(req, timeout=20) as resp:
                return resp.status, json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            status, raw = exc.code, exc.read()
            exc.close()
            return status, json.loads(raw)


class UiApiTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.settings = build(pathlib.Path(self.tmp.name))
        self.client_patch = mock.patch.dict(sys.modules, {"engine.cortea_client": _forbidden_client()})
        self.client_patch.start()
        ui_api._BATCHES.clear()
        ui_api._PLAN_CACHE.clear()
        ui_api._USAGE_CACHE.clear()
        self.requested: List[str] = []
        self.accused: List[Dict[str, Any]] = []
        self.refreshed = 0

        def fake_pbc(dataset: str, entry: str) -> Tuple[dict, bool]:
            self.requested.append(entry)
            return {"_http_status": 200, "documents": [{"document_id": f"doc-{entry}"}], "unavailable": []}, True

        def fake_accuse(dataset: str, payload: Dict[str, Any], key: str) -> Tuple[int, Any]:
            self.accused.append({"payload": payload, "key": key})
            return 200, {"correct": True, "entries_matched": 1, "entries_cited": len(payload["transaction_ids"])}

        def fake_refresh(con: sqlite3.Connection, dataset: str) -> Dict[str, Any]:
            self.refreshed += 1
            return {"misses": 0, "log": []}
        self.hooks = [mock.patch.object(ui_api, "_live_pbc", fake_pbc),
                      mock.patch.object(ui_api, "_live_accuse", fake_accuse),
                      mock.patch.object(ui_api, "_live_usage", lambda dataset: {"metered_units": 7}),
                      mock.patch.object(ui_api, "_refresh", fake_refresh)]
        for h in self.hooks:
            h.start()
        self.ro = _Server(self.settings, live=False)
        self.live = _Server(self.settings, live=True)

    def tearDown(self) -> None:
        self.ro.close()
        self.live.close()
        for h in self.hooks:
            h.stop()
        self.client_patch.stop()
        self.tmp.cleanup()

    def hid(self, person: str) -> int:
        con = self.settings.connect()
        try:
            return int(con.execute("SELECT id FROM hypothesis WHERE person_id = ? ORDER BY id LIMIT 1", (person,)).fetchone()[0])
        finally:
            con.close()

    # ---------------------------------------------------------------- read endpoints
    def test_command_center_maps_suspects_from_the_person_table(self) -> None:
        status, data = self.ro.call("/engine/temp/command-center")
        self.assertEqual(status, 200)
        self.assertTrue(data["engineConnected"])
        self.assertFalse(data["isFixtureData"])
        people = {p["id"]: p for p in data["people"]}
        self.assertNotIn("party:Acme Ltd", people)
        self.assertEqual([c["personId"] for c in data["counterpartyLeads"]], ["party:Acme Ltd"])
        self.assertEqual(people[SUSPECT]["status"], "ready")
        self.assertEqual(people[OTHER]["status"], "unproven")
        self.assertEqual(people["p-00020"]["status"], "cleared")
        self.assertIn("veto_interest_declared", people["p-00020"]["clearanceReason"])
        self.assertEqual(people[CLERK]["status"], "cleared")          # role record: did their job
        self.assertNotIn("p-00021", people)                           # a hypothesis without provenance is no lead
        self.assertEqual(data["people"][0]["id"], SUSPECT)
        summary = data["ledgerSummary"]
        self.assertEqual((summary["entryCount"], summary["lineCount"], summary["staffDirectoryCount"]), (8, 16, 30))
        self.assertEqual(data["usage"]["meteredUnits"], 2)            # held + requested entries, not live
        self.assertFalse(data["usage"]["liveApi"])
        for event in data["activity"]:
            self.assertTrue(event.get("entryNumbers") or event.get("documentIds"), event)

    def test_exposure_is_the_sum_of_cited_entries_including_note_entries(self) -> None:
        _, data = self.ro.call(f"/engine/temp/people/{SUSPECT}")
        case = data["cases"][0]
        self.assertEqual(set(case["citedEntries"]), {INVOICE, PAYMENT, WIRE2})
        self.assertEqual(case["exposure"]["amount"], 450.0)
        self.assertEqual(case["exposure"]["entryCount"], 3)
        self.assertEqual(data["person"]["exposure"], 450.0)
        self.assertEqual(data["person"]["severity"], ui_api.severity(450.0))
        self.assertEqual(case["citedEntries"][0], INVOICE)             # slot-filling rows first
        self.assertEqual(data["accusableHypothesisId"], case["hypothesisId"])
        self.assertTrue(data["reasoningDraft"])

    def test_every_signal_and_document_carries_provenance(self) -> None:
        for pid in (SUSPECT, OTHER, "p-00020"):
            status, data = self.ro.call(f"/engine/temp/people/{pid}")
            self.assertEqual(status, 200)
            self.assertTrue(data["signals"], pid)
            for sig in data["signals"]:
                self.assertTrue(sig["entryNumbers"] or sig["documentIds"], sig)
                self.assertIn("weightDb", sig)
                self.assertIn("hypothesisId", sig)
        _, data = self.ro.call(f"/engine/temp/people/{SUSPECT}")
        s1 = next(s for s in data["signals"] if s["kind"] == "approval_override_self")
        self.assertEqual((s1["fillsSlot"], s1["entryNumbers"], s1["documentIds"]), ("S1", [INVOICE], [DOC_ACT]))
        self.assertEqual(s1["fieldLabel"], "Approval recorded by")
        innocence = next(s for s in data["signals"] if s["kind"] == "innocence_checked")
        self.assertTrue(innocence["entryNumbers"])                    # borrowed from the rows it tested
        docs = {d["id"]: d for d in data["documents"]}
        self.assertEqual(set(docs), {DOC_ACT, DOC_OWNER, DOC_LOG})
        self.assertEqual(docs[DOC_ACT]["downloadPath"], f"/api/documents/{DOC_ACT}/raw")
        self.assertEqual(docs[DOC_LOG]["kind"], "csv")
        self.assertTrue(any(f["relation"] == "contradiction" for f in docs[DOC_ACT]["facts"]))
        why = {w["personId"]: w for w in data["whyNotThem"]}
        self.assertIn("did their job", why[CLERK]["reasonNotBlamed"])

    def test_people_directory_and_unknown_person(self) -> None:
        status, data = self.ro.call("/engine/temp/people")
        self.assertEqual(status, 200)
        self.assertEqual(len(data["people"]), 30)
        clerk = next(p for p in data["people"] if p["id"] == CLERK)
        self.assertEqual((clerk["entriesPrepared"], clerk["employeeId"]), (7, "EMP-0001"))
        self.assertEqual(clerk["coActors"][0]["personId"], SUSPECT)
        self.assertEqual(self.ro.call("/engine/temp/people/p-99999")[0], 404)
        self.assertEqual(self.ro.call("/engine/final/people")[0], 404)   # this server serves one dataset

    def test_ledger_filters_search_and_paging(self) -> None:
        _, data = self.ro.call("/engine/temp/ledger")
        self.assertEqual((data["totalCount"], data["filteredCount"], len(data["rows"])), (8, 8, 8))
        row = data["rows"][0]
        self.assertEqual((row["entryNumber"], row["lineCount"], row["account"]), (INVOICE, 2, "EXP 001 Expenses"))
        self.assertEqual(self.ro.call("/engine/temp/ledger?filter=self-approved")[1]["filteredCount"], 1)
        self.assertEqual(self.ro.call("/engine/temp/ledger?filter=post-2025")[1]["filteredCount"], 1)
        self.assertEqual(self.ro.call("/engine/temp/ledger?filter=no-approver")[1]["filteredCount"], 5)
        self.assertEqual(self.ro.call("/engine/temp/ledger?filter=general-journal")[1]["filteredCount"], 5)
        self.assertEqual(self.ro.call("/engine/temp/ledger?q=accounts%20payable")[1]["filteredCount"], 8)
        self.assertEqual(self.ro.call(f"/engine/temp/ledger?q={WIRE2}")[1]["rows"][0]["entryNumber"], WIRE2)
        page = self.ro.call("/engine/temp/ledger?limit=3&offset=3")[1]
        self.assertEqual(([r["entryNumber"] for r in page["rows"]], page["truncated"]), ([NEW1, NEW2, NEW3], True))
        self.assertEqual(self.ro.call("/engine/temp/ledger?filter=bogus")[0], 400)

    def test_entry_evidence_shows_documents_and_flags_cited_fields(self) -> None:
        status, data = self.ro.call(f"/engine/temp/entries/{INVOICE}")
        self.assertEqual(status, 200)
        self.assertTrue(data["held"])
        docs = {d["id"]: d for d in data["documents"]}
        act = docs[DOC_ACT]
        flagged = [f for f in act["facts"] if f["relation"] == "contradiction"]
        self.assertEqual([f["label"] for f in flagged], ["Approval recorded by"])
        self.assertIn("Approval route", [f["label"] for f in act["facts"] if f["relation"] == "context"])
        self.assertEqual(docs[DOC_LOG]["csvRows"][0], ["Changed by", "Field"])
        self.assertTrue(data["evidence"])
        self.assertEqual(self.ro.call("/engine/temp/entries/E-9999")[0], 404)

    def test_request_plan_and_usage(self) -> None:
        status, data = self.ro.call("/engine/temp/request-plan")
        self.assertEqual(status, 200)
        for item in data["items"]:
            self.assertNotIn(item["entryNumber"], {INVOICE, NEW4})     # held or already requested
            self.assertLessEqual(item["expectedGain"], 1.0)
        status, use = self.live.call("/engine/temp/usage")
        self.assertEqual((use["meteredUnits"], use["unitsSource"], use["localUnits"]), (7, "cortea", 2))

    # ---------------------------------------------------------------- the live gate
    def test_posts_answer_403_without_live_and_touch_nothing(self) -> None:
        status, data = self.ro.call("/engine/temp/pbc", "POST", {"transaction_ids": [NEW1]}, {"Idempotency-Key": "k1"})
        self.assertEqual(status, 403)
        self.assertIn("--live", data["error"])
        status, data = self.ro.call("/engine/temp/accuse", "POST", {"hypothesis_id": self.hid(SUSPECT), "confirm": True})
        self.assertEqual(status, 403)
        self.assertEqual((self.requested, self.accused, self.refreshed), ([], [], 0))
        con = self.settings.connect()
        self.addCleanup(con.close)
        self.assertEqual(con.execute("SELECT COUNT(*) FROM request_log").fetchone()[0], 1)

    def test_pbc_never_sends_more_than_three_ids(self) -> None:
        status, data = self.live.call("/engine/temp/pbc", "POST", {"transaction_ids": [NEW1, NEW2, NEW3, "E-0099"]},
                                      {"Idempotency-Key": "k-four"})
        self.assertEqual(status, 400)
        self.assertIn("at most 3", data["error"])
        self.assertEqual(self.live.call("/engine/temp/pbc", "POST", {"transaction_ids": [NEW1]})[0], 400)  # no key
        self.assertEqual(self.live.call("/engine/temp/pbc", "POST", {"transaction_ids": ["E-0099"]},
                                        {"Idempotency-Key": "k-unknown"})[0], 400)
        self.assertEqual(self.requested, [])

    def test_pbc_skips_cached_ids_logs_and_refreshes(self) -> None:
        status, data = self.live.call("/engine/temp/pbc", "POST", {"transaction_ids": [INVOICE, NEW1, FILED]},
                                      {"Idempotency-Key": "k-mixed"})
        self.assertEqual(status, 200, data)
        self.assertEqual(self.requested, [NEW1])                       # held (INVOICE) and cache file (FILED) skipped
        self.assertEqual(sorted(data["skippedCached"]), sorted([INVOICE, FILED]))
        self.assertEqual((data["requested"], data["unitsSpent"], self.refreshed), ([NEW1], 1, 1))
        status, again = self.live.call("/engine/temp/pbc", "POST", {"transaction_ids": [INVOICE, NEW1, FILED]},
                                       {"Idempotency-Key": "k-mixed"})
        self.assertEqual((status, again["replayed"], self.requested), (200, True, [NEW1]))
        status, _ = self.live.call("/engine/temp/pbc", "POST", {"transaction_ids": [NEW1, NEW4]},
                                   {"Idempotency-Key": "k-second"})
        self.assertEqual((status, self.requested), (200, [NEW1]))     # NEW1 now logged, NEW4 logged before
        con = self.settings.connect()
        self.addCleanup(con.close)
        self.assertIn("k-mixed", con.execute("SELECT reason FROM request_log WHERE entry_number = ?", (NEW1,)).fetchone()[0])

    def test_accuse_refuses_a_hypothesis_that_is_not_accusable(self) -> None:
        status, data = self.live.call("/engine/temp/accuse", "POST", {"hypothesis_id": self.hid(OTHER), "confirm": True})
        self.assertEqual(status, 409)
        self.assertIn("not accusable", data["error"])
        status, data = self.live.call("/engine/temp/accuse", "POST", {"hypothesis_id": self.hid("p-00020"), "confirm": True})
        self.assertEqual(status, 409)                                  # vetoed
        status, _ = self.live.call("/engine/temp/accuse", "POST", {"hypothesis_id": self.hid("party:Acme Ltd"),
                                                                    "confirm": True})
        self.assertEqual(status, 409)                                  # a party placeholder can never be accused
        self.assertEqual(self.live.call("/engine/temp/accuse", "POST", {"hypothesis_id": self.hid(SUSPECT)})[0], 400)
        self.assertEqual(self.live.call("/engine/temp/accuse", "POST", {"confirm": True})[0], 400)
        self.assertEqual(self.accused, [])

    def test_accuse_builds_the_payload_from_evidence_and_logs_it(self) -> None:
        hid = self.hid(SUSPECT)
        status, data = self.live.call("/engine/temp/accuse", "POST", {"hypothesis_id": hid, "confirm": True,
                                                                     "transaction_ids": ["E-0005"], "reasoning": "x"})
        self.assertEqual(status, 200, data)
        sent = self.accused[0]["payload"]
        self.assertEqual((sent["name"], sent["employee_id"]), ("Person 2", "EMP-0002"))
        self.assertEqual(set(sent["transaction_ids"]), {INVOICE, PAYMENT, WIRE2})   # the client's ids are ignored
        self.assertEqual(set(sent["document_ids"]), {DOC_ACT, DOC_OWNER, DOC_LOG})
        self.assertIn(SUSPECT, sent["reasoning"])
        self.assertTrue(50 <= len(sent["reasoning"]) <= 4000)
        self.assertTrue(self.accused[0]["key"])
        self.assertEqual((data["status"], data["practiceResult"]["correct"]), ("standing", True))
        con = self.settings.connect()
        self.addCleanup(con.close)
        row = con.execute(f"SELECT http_status, payload, response FROM {ui_api.ACCUSE_LOG}").fetchone()
        self.assertEqual(row[0], 200)
        self.assertEqual(json.loads(row[1])["transaction_ids"], sent["transaction_ids"])
        self.assertTrue(json.loads(row[2])["correct"])
        self.assertEqual(con.execute("SELECT status FROM hypothesis WHERE id = ?", (hid,)).fetchone()[0], "accused")
        status, _ = self.live.call("/engine/temp/accuse", "POST", {"hypothesis_id": hid, "confirm": True})
        self.assertEqual((status, len(self.accused)), (409, 1))        # never sent twice
        _, dossier = self.ro.call(f"/engine/temp/people/{SUSPECT}")
        self.assertEqual(dossier["person"]["status"], "accused")
        self.assertEqual(dossier["standingAccusation"]["hypothesisId"], hid)

    def test_accuse_logs_a_cortea_refusal_as_502(self) -> None:
        with mock.patch.object(ui_api, "_live_accuse", lambda d, p, k: (422, {"code": "DOCUMENTS_NOT_HELD"})):
            status, data = self.live.call("/engine/temp/accuse", "POST", {"hypothesis_id": self.hid(SUSPECT),
                                                                         "confirm": True})
        self.assertEqual(status, 502)
        self.assertIn("DOCUMENTS_NOT_HELD", data["error"])
        con = self.settings.connect()
        self.addCleanup(con.close)
        self.assertEqual(con.execute(f"SELECT http_status FROM {ui_api.ACCUSE_LOG}").fetchone()[0], 422)
        self.assertEqual(con.execute("SELECT status FROM hypothesis WHERE person_id = ?", (SUSPECT,)).fetchone()[0], "open")

    # ---------------------------------------------------------------- isolation
    def test_api_routes_still_work_and_the_client_is_never_imported_at_module_level(self) -> None:
        self.assertEqual(self.ro.call("/api/health")[0], 200)
        source = pathlib.Path(ui_api.__file__).read_text(encoding="utf-8")
        top = [line for line in source.splitlines() if line.startswith(("import ", "from "))]
        self.assertFalse([line for line in top if "cortea_client" in line])
        self.assertEqual(self.ro.call("/engine/temp/nothing")[0], 404)
        self.assertEqual(self.ro.call("/engine/temp/people", "POST", {})[0], 405)


if __name__ == "__main__":
    unittest.main()
