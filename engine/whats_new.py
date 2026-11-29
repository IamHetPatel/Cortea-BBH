"""What is new in a dataset compared with a reference dataset (by default practice).

The Final is "a different problem". This lists what the engine has never seen before, so rules are written
against the real data instead of guesses:

  1. free records   record kinds in records/index.csv that the reference does not have (0 units)
  2. ledger         entry types (memo kinds) the reference does not have, and the act family each falls into;
                    entry types whose share of the ledger grew a lot (0 units)
  3. documents      document kinds the reference never returned, and field labels that are new for a kind
                    the reference did return (fills in as documents are fetched)

Read only: it opens both engine databases and the records index, never writes, never calls the network.
Nothing here names a company, a person, an amount or an entry.

Run:  python3 -m engine.whats_new final [--against practice] [--json]
"""
from __future__ import annotations

import argparse
import collections
import csv
import json
import pathlib
import sqlite3
import sys
from typing import Any, Dict, List, Optional, Sequence, Set

from engine import acts, db
from engine.detect_docs import norm

# CONFIG
CONFIG = {
    "share_growth": 3.0,        # an entry type whose share of entries grew at least this many times is listed
    "share_min": 0.001,         # ... if it holds at least this share of the new ledger
    "max_labels_per_kind": 25,  # labels printed per document kind
    "max_rows": 30,             # rows printed per section
}


def _open_ro(path: pathlib.Path) -> Optional[sqlite3.Connection]:
    if not path.exists():
        return None
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    return con


def _record_files(dataset_dir: pathlib.Path) -> Dict[str, Set[str]]:
    """kind -> file names without extension (a record kept as both .html and .pdf counts once)."""
    index = dataset_dir / "records" / "index.csv"
    out: Dict[str, Set[str]] = collections.defaultdict(set)
    if not index.exists():
        return out
    with index.open(newline="", encoding="utf-8") as fh:
        for row in csv.DictReader(fh):
            kind = (row.get("kind") or "").strip()
            if kind:
                out[kind].add(pathlib.PurePosixPath((row.get("path") or "").strip()).stem)
    return out


def _record_kinds(dataset_dir: pathlib.Path) -> collections.Counter:
    return collections.Counter({k: len(v) for k, v in _record_files(dataset_dir).items()})


def _memo_kinds(con: Optional[sqlite3.Connection]) -> collections.Counter:
    if con is None:
        return collections.Counter()
    return collections.Counter({r[0] or "": r[1] for r in con.execute("SELECT memo_kind, COUNT(*) FROM entry GROUP BY 1")})


def _doc_labels(con: Optional[sqlite3.Connection]) -> Dict[str, collections.Counter]:
    out: Dict[str, collections.Counter] = collections.defaultdict(collections.Counter)
    if con is None:
        return out
    for kind, label, n in con.execute(
            "SELECT d.kind, f.label, COUNT(*) FROM doc_field f JOIN document d USING (document_id) GROUP BY 1, 2"):
        out[kind or ""][norm(label)] += n
    for (kind,) in con.execute("SELECT DISTINCT kind FROM document"):
        out.setdefault(kind or "", collections.Counter())
    return out


def compare(dataset: str, against: str = "practice", root: Optional[pathlib.Path] = None) -> Dict[str, Any]:
    """Return what `dataset` has that `against` does not, section by section."""
    base = (root or db.ROOT / "data")
    new_dir, ref_dir = base / dataset, base / against
    new_con, ref_con = _open_ro(new_dir / "engine.sqlite"), _open_ro(ref_dir / "engine.sqlite")
    try:
        rec_new, rec_ref = _record_kinds(new_dir), _record_kinds(ref_dir)
        files_new, files_ref = _record_files(new_dir), _record_files(ref_dir)
        memo_new, memo_ref = _memo_kinds(new_con), _memo_kinds(ref_con)
        docs_new, docs_ref = _doc_labels(new_con), _doc_labels(ref_con)
    finally:
        for c in (new_con, ref_con):
            if c is not None:
                c.close()

    total_new, total_ref = sum(memo_new.values()) or 1, sum(memo_ref.values()) or 1
    families = {f for _, f in acts.ACT_FAMILIES}
    new_memo = []
    for kind, n in memo_new.most_common():
        if kind in memo_ref:
            continue
        family = acts.act_for_kind(kind, None)
        new_memo.append({"memo_kind": kind, "entries": n, "act_family": family,
                         "known_family": family in families})
    grown = []
    for kind, n in memo_new.most_common():
        share_new, share_ref = n / total_new, memo_ref.get(kind, 0) / total_ref
        if kind in memo_ref and share_new >= CONFIG["share_min"] and share_new >= CONFIG["share_growth"] * share_ref:
            grown.append({"memo_kind": kind, "share_now": round(share_new, 4), "share_before": round(share_ref, 4)})

    new_doc_kinds, new_labels = [], []
    for kind, labels in sorted(docs_new.items()):
        if kind not in docs_ref:
            new_doc_kinds.append({"kind": kind, "labels": [l for l, _ in labels.most_common(CONFIG["max_labels_per_kind"])]})
            continue
        fresh = [l for l, _ in labels.most_common() if l not in docs_ref[kind]]
        if fresh:
            new_labels.append({"kind": kind, "labels": fresh[:CONFIG["max_labels_per_kind"]]})

    return {
        "dataset": dataset, "against": against,
        "ready": {"records": bool(rec_new), "ledger": bool(memo_new), "documents": bool(docs_new)},
        "new_record_kinds": [{"kind": k, "files": n} for k, n in sorted(rec_new.items()) if k not in rec_ref],
        "missing_record_kinds": sorted(k for k in rec_ref if k not in rec_new),
        # new files inside a kind whose file names carry over between datasets (policies: POL-EXP, ...); kinds
        # named per record (one file per entry, period or id) share no names and are skipped
        "new_record_files": [{"kind": k, "files": sorted(files_new[k] - files_ref[k])}
                             for k in sorted(files_new) if k in files_ref and files_new[k] & files_ref[k]
                             and files_new[k] - files_ref[k]],
        "new_memo_kinds": new_memo,
        "grown_memo_kinds": grown,
        "new_document_kinds": new_doc_kinds,
        "new_labels_on_known_kinds": new_labels,
    }


def report(res: Dict[str, Any]) -> str:
    cap = CONFIG["max_rows"]
    lines = [f"What is new in '{res['dataset']}' compared with '{res['against']}'"]
    if not res["ready"]["ledger"]:
        lines.append("  (no engine database for this dataset yet: run the sync first)")

    lines.append("\n1. Free records (0 units)")
    if not res["ready"]["records"]:
        lines.append("   records not unpacked yet (data/<dataset>/records/index.csv)")
    elif res["new_record_kinds"]:
        lines += [f"   NEW  {r['kind']}  ({r['files']} file(s))" for r in res["new_record_kinds"][:cap]]
    else:
        lines.append("   no new record types")
    for r in res.get("new_record_files", [])[:cap]:
        lines.append(f"   NEW FILES in {r['kind']}: " + ", ".join(r["files"][:CONFIG["max_labels_per_kind"]]))
    if res["ready"]["records"] and res["missing_record_kinds"]:
        lines.append("   not present this time: " + ", ".join(res["missing_record_kinds"][:cap]))

    lines.append("\n2. Ledger entry types (0 units)")
    if res["new_memo_kinds"]:
        for m in res["new_memo_kinds"][:cap]:
            note = "" if m["known_family"] else "   <- no act family: add it to engine/acts.py ACT_FAMILIES"
            kind = m["memo_kind"] or "(memo wording no pattern recognises)"
            lines.append(f"   NEW  {kind}  ({m['entries']:,} entries, family '{m['act_family']}'){note}")
    else:
        lines.append("   nothing new")
    for g in res["grown_memo_kinds"][:cap]:
        lines.append(f"   GREW {g['memo_kind']}  {g['share_before']:.2%} -> {g['share_now']:.2%} of entries")

    lines.append("\n3. Documents (fills in as entries are fetched)")
    if not res["ready"]["documents"]:
        lines.append("   no documents held yet")
    for d in res["new_document_kinds"][:cap]:
        lines.append(f"   NEW KIND  {d['kind']}: " + ", ".join(d["labels"]))
    for d in res["new_labels_on_known_kinds"][:cap]:
        lines.append(f"   NEW FIELDS on {d['kind']}: " + ", ".join(d["labels"]))
    if res["ready"]["documents"] and not res["new_document_kinds"] and not res["new_labels_on_known_kinds"]:
        lines.append("   nothing new")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("dataset")
    ap.add_argument("--against", default="practice")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    res = compare(args.dataset, args.against)
    print(json.dumps(res, indent=2) if args.json else report(res))
    return 0


if __name__ == "__main__":
    sys.exit(main())
