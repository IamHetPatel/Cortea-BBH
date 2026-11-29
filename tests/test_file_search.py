"""Full-text file search over synthetic documents and records in a temp folder.

The LLM extractors and every HTTP request are trapped: search must read local files only.
Run: PYTHONPATH=. .venv/bin/python -m unittest -v tests.test_file_search
"""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import httpx
import pymupdf

from backend import llm_extractor
from backend.config import settings
from backend.dataset_loader import DatasetStore
from backend.file_search import parse_query, search_files, term_pattern
from backend.pbc_client import AuditClueClient


def _forbidden(*args, **kwargs):  # type: ignore[no-untyped-def]
    raise AssertionError("file search must not call an LLM or the network")


class FileSearchTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.outside = Path(tmp.name)
        patches = [
            mock.patch.object(settings, "data_dir", self.outside / "data"),
            mock.patch.object(llm_extractor, "is_llm_configured", lambda: True),
            mock.patch.object(llm_extractor, "extract_visual_document", _forbidden),
            mock.patch.object(llm_extractor, "analyze_correspondence_semantic", _forbidden),
            mock.patch.object(httpx.Client, "send", _forbidden),
            mock.patch.object(httpx, "post", _forbidden),
        ]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        self.store = DatasetStore("practice")
        self.client = AuditClueClient("practice")

    def add_doc(self, doc_id: str, filename: str, text: str, entries: list[str]) -> None:
        with self.client._conn() as c:
            c.execute(
                "INSERT INTO documents (document_id, filename, content_type, download_path, parsed_json, created_at) "
                "VALUES (?, ?, 'text/plain', '/x', ?, '2026-01-01')",
                (doc_id, filename, json.dumps({"kind": "text", "text": text})),
            )
            c.executemany("INSERT INTO tx_documents VALUES (?, ?)", [(e, doc_id) for e in entries])

    def add_records(self, files: dict[str, tuple[str, str | bytes]]) -> None:
        root = self.store.records_dir
        root.mkdir(parents=True, exist_ok=True)
        index = ["path,kind,subject ids,title"]
        for rel, (title, body) in files.items():
            index.append(f"{rel},{rel.split('/')[0]},all,{title}")
            if rel.startswith(".."):
                continue
            target = root / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(body.encode() if isinstance(body, str) else body)
        (root / "index.csv").write_text("\n".join(index) + "\n")

    def search(self, q: str, **kwargs):  # type: ignore[no-untyped-def]
        return search_files(store=self.store, client=self.client, q=q, **kwargs)

    def names(self, q: str, group: str = "documents", **kwargs) -> list[str]:  # type: ignore[no-untyped-def]
        return [h["filename"] for h in self.search(q, **kwargs)[group]["hits"]]

    # -- query parsing -------------------------------------------------
    def test_query_terms_and_minimum_length(self) -> None:
        self.assertEqual(parse_query('  alpha "two  words" Alpha '), ["alpha", "two words"])
        self.assertEqual(parse_query("a"), [])
        self.assertEqual(parse_query('""'), [])
        self.assertEqual(parse_query('"unclosed phrase'), ["unclosed", "phrase"])

    def test_numbers_match_with_or_without_separators(self) -> None:
        for term in ("1234567", "1,234,567", "$1,234,567"):
            self.assertTrue(term_pattern(term).search("Total USD 1,234,567.00"), term)
            self.assertTrue(term_pattern(term).search("1234567"), term)
        self.assertFalse(term_pattern("12500").search("125,00"))
        self.assertTrue(term_pattern("4200.50").search("4,200.50"))
        self.assertFalse(term_pattern("4200.50").search("4,200,50"))

    def test_special_characters_are_literal(self) -> None:
        self.add_doc("d1", "memo.txt", "approved (override) [x] a.b*c", ["E-1"])
        for q in ("(override)", "[x]", "a.b*c"):
            self.assertEqual(self.names(q), ["memo.txt"], q)
        self.assertEqual(self.names(".*"), [])

    # -- matching ------------------------------------------------------
    def test_name_and_content_matches_with_name_ranked_first(self) -> None:
        self.add_doc("d1", "notes.txt", "header\nSee the Widget invoice\nwidget again", ["E-1"])
        self.add_doc("d2", "widget-order.txt", "nothing relevant", ["E-2"])
        res = self.search("widget")["documents"]
        self.assertEqual([h["filename"] for h in res["hits"]], ["widget-order.txt", "notes.txt"])
        by_name, by_content = res["hits"]
        self.assertEqual((by_name["match_in"], by_name["content_matched"], by_name["line_no"]), ("name", False, None))
        self.assertEqual((by_content["match_in"], by_content["line_no"]), ("content", 2))
        self.assertEqual(by_content["snippet"], "See the Widget invoice")

    def test_every_term_must_match_and_may_span_name_and_content(self) -> None:
        self.add_doc("d1", "ledger-note.txt", "paid to the harbour agency", ["E-1"])
        self.assertEqual(self.names("ledger harbour"), ["ledger-note.txt"])
        self.assertEqual(self.search("ledger harbour")["documents"]["hits"][0]["match_in"], "content")
        self.assertEqual(self.names("ledger missing"), [])
        self.assertEqual(self.names('"harbour agency"'), ["ledger-note.txt"])
        self.assertEqual(self.names('"agency harbour"'), [])

    def test_phrase_wrapping_two_lines_still_has_a_line_number(self) -> None:
        self.add_doc("d1", "wrap.txt", "one\nblue\nheron\nfour", ["E-1"])
        hit = self.search('"blue heron"')["documents"]["hits"][0]
        self.assertEqual((hit["line_no"], hit["snippet"]), (2, "blue"))

    def test_long_lines_are_trimmed_around_the_match(self) -> None:
        self.add_doc("d1", "long.txt", "x " * 300 + "needle " + "y " * 300, ["E-1"])
        snippet = self.search("needle")["documents"]["hits"][0]["snippet"]
        self.assertIn("needle", snippet)
        self.assertLessEqual(len(snippet), 122)
        self.assertTrue(snippet.startswith("…") and snippet.endswith("…"))

    def test_limit_reports_the_full_total(self) -> None:
        for i in range(5):
            self.add_doc(f"d{i}", f"file-{i}.txt", "common", [f"E-{i}"])
        res = self.search("common", limit=2)["documents"]
        self.assertEqual((res["total"], len(res["hits"])), (5, 2))

    # -- entry restriction ---------------------------------------------
    def test_restriction_none_empty_and_subset(self) -> None:
        self.add_doc("d1", "shared.txt", "token", ["E-1", "E-2"])
        self.add_doc("d2", "other.txt", "token", ["E-3"])
        self.add_records({"policy/P-1.html": ("Token policy", "<p>token</p>")})
        self.assertEqual(self.search("token", tx_ids=None)["documents"]["total"], 2)
        empty = self.search("token", tx_ids=[])
        self.assertEqual((empty["documents"]["total"], empty["records"]["total"]), (0, 1))
        subset = self.search("token", tx_ids=["E-2"])["documents"]
        self.assertEqual([(h["filename"], h["transaction_ids"]) for h in subset["hits"]], [("shared.txt", ["E-2"])])
        # An entry outside the restriction cannot be probed by its id.
        self.assertEqual(self.names("E-1", tx_ids=["E-2"]), [])
        self.assertEqual(self.names("E-1"), ["shared.txt"])

    # -- records -------------------------------------------------------
    def test_records_match_title_html_pdf_and_csv_without_llm_calls(self) -> None:
        pdf = pymupdf.open()
        pdf.new_page().insert_text((72, 72), "quartz")  # under 30 characters: the normal parser would use Vision
        self.add_records(
            {
                "contract/contract-agreement.html": ("Supply terms", "<table><tr><td>quartz</td><td>9</td></tr></table>"),
                "board/B-1.pdf": ("Board paper", pdf.tobytes()),
                "trial_balance/T-1.csv": ("Quarter balance", "account,amount\nquartz,10\n"),
                "meeting_minutes/M-1.html": ("Quartz committee", "<p>minutes</p>"),
            }
        )
        self.assertEqual(
            sorted(self.names("quartz", "records")), ["B-1.pdf", "M-1.html", "T-1.csv", "contract-agreement.html"]
        )
        top = self.search("quartz")["records"]["hits"][0]
        self.assertEqual((top["path"], top["title"], top["match_in"]), ("meeting_minutes/M-1.html", "Quartz committee", "name"))

    def test_record_paths_cannot_escape_the_records_folder(self) -> None:
        self.add_records({"../secret.txt": ("Secret", "")})
        (self.store.records_dir.parent / "secret.txt").write_text("classified")
        self.assertEqual(self.names("classified", "records"), [])
        self.assertEqual(self.names("secret", "records"), [])

    def test_unreadable_record_is_still_found_by_name(self) -> None:
        self.add_records({"board/broken.pdf": ("Broken paper", b"not a pdf")})
        with self.assertLogs("vouch", level="WARNING"):
            self.assertEqual(self.names("broken", "records"), ["broken.pdf"])

    def test_missing_records_return_an_empty_group(self) -> None:
        self.add_doc("d1", "a.txt", "token", ["E-1"])
        res = self.search("token")
        self.assertEqual((res["documents"]["total"], res["records"]), (1, {"total": 0, "hits": []}))

    # -- cache ---------------------------------------------------------
    def test_new_documents_rereads_and_record_edits_are_picked_up(self) -> None:
        self.add_doc("d1", "a.txt", "first", ["E-1"])
        self.add_records({"policy/P-1.html": ("Policy", "<p>old wording</p>")})
        self.assertEqual(self.names("second"), [])
        self.assertEqual(self.names("revised", "records"), [])

        self.add_doc("d2", "b.txt", "second", ["E-2"])
        self.assertEqual(self.names("second"), ["b.txt"])

        with self.client._conn() as c:
            c.execute("UPDATE documents SET parsed_json = ? WHERE document_id = 'd1'", (json.dumps({"text": "re-read text"}),))
        self.assertEqual(self.names("re-read"), ["a.txt"])

        (self.store.records_dir / "policy" / "P-1.html").write_text("<p>revised wording, longer</p>")
        self.assertEqual(self.names("revised", "records"), ["P-1.html"])


if __name__ == "__main__":
    unittest.main()
