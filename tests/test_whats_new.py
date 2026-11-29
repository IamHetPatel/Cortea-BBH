"""engine.whats_new lists what a dataset has that the reference does not, and nothing else."""
import pathlib
import sqlite3
import tempfile
import unittest

from engine import db, whats_new


def _dataset(root: pathlib.Path, name: str, records, memo_kinds, docs) -> None:
    d = root / name
    (d / "records").mkdir(parents=True)
    (d / "records" / "index.csv").write_text("path,kind,subject ids,title\n" +
                                             "".join(f"{k}/{n}.csv,{k},all,x\n" for k in records for n in (["POL-A", "POL-B"] if k == "policy" and name == "new" else ["POL-A"] if k == "policy" else ["x"])))
    con = sqlite3.connect(d / "engine.sqlite")
    con.executescript(db.SCHEMA)
    for i, kind in enumerate(memo_kinds):
        con.execute("INSERT INTO entry (entry_number, posting_date, source, amount, memo_kind) VALUES (?, ?, ?, ?, ?)",
                    (f"E{i}", "2025-01-01", "Any", 1.0, kind))
    for n, (kind, labels) in enumerate(docs.items()):
        con.execute("INSERT INTO document (document_id, kind, filename, parsed) VALUES (?, ?, 'f', 1)", (f"d{n}", kind))
        for label in labels:
            con.execute("INSERT INTO doc_field (document_id, label, value) VALUES (?, ?, 'v')", (f"d{n}", label))
    con.commit()
    con.close()


class WhatsNewTest(unittest.TestCase):
    def test_lists_only_what_the_reference_lacks(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            _dataset(root, "ref", ["policy", "delegations"], ["ap_invoice"] * 90 + ["wire"] * 10,
                     {"supplier_invoice": ["Total due"]})
            _dataset(root, "new", ["policy", "bonus_plan"], ["ap_invoice"] * 50 + ["wire"] * 40 + ["capex_transfer"] * 10,
                     {"supplier_invoice": ["Total due", "Project code"], "capitalisation_memo": ["Asset class"]})
            res = whats_new.compare("new", "ref", root=root)
        self.assertEqual([r["kind"] for r in res["new_record_kinds"]], ["bonus_plan"])
        self.assertEqual(res["missing_record_kinds"], ["delegations"])
        self.assertEqual([m["memo_kind"] for m in res["new_memo_kinds"]], ["capex_transfer"])
        self.assertFalse(res["new_memo_kinds"][0]["known_family"])      # no act family yet: flagged
        self.assertEqual([g["memo_kind"] for g in res["grown_memo_kinds"]], ["wire"])   # 10% -> 40%
        self.assertEqual([d["kind"] for d in res["new_document_kinds"]], ["capitalisation_memo"])
        self.assertEqual(res["new_labels_on_known_kinds"], [{"kind": "supplier_invoice", "labels": ["project code"]}])
        self.assertEqual(res["new_record_files"], [{"kind": "policy", "files": ["POL-B"]}])   # a new policy file
        self.assertIn("capex_transfer", whats_new.report(res))


if __name__ == "__main__":
    unittest.main()
