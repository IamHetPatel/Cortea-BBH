"""Shared helpers for the eval scripts: practice answers, a scratch copy of a dataset, the gate's verdicts."""
from __future__ import annotations

import contextlib
import io
import json
import pathlib
import sqlite3
import sys
import tempfile
from typing import Callable, Dict, List, Optional, Set, Tuple

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine import db, detect_docs, detect_free, evidence as ev  # noqa: E402

ANSWERS = ROOT / "eval" / "practice_answers.json"


def answers() -> dict:
    return json.loads(ANSWERS.read_text(encoding="utf-8"))


def require_dataset(dataset: str) -> pathlib.Path:
    path = ROOT / "data" / dataset / "engine.sqlite"
    if not path.is_file():
        sys.exit(f"no {path}: build it first (python3 -m engine.load {dataset}, docparse, llm --extract, "
                 f"detect_free, detect_docs; see docs/engine.md)")
    return path


@contextlib.contextmanager
def scratch_copy(dataset: str, edit: Optional[Callable[[sqlite3.Connection], None]] = None,
                 rerun: bool = True):
    """Yield a connection to a copy of data/<dataset>/engine.sqlite in a temporary folder.

    `edit` changes the copy first (e.g. rename document labels). With `rerun`, derived evidence is reset
    and detect_free + detect_docs run again on the copy, so the result reflects the edited inputs.
    The real database is never written.
    """
    src_path = require_dataset(dataset)
    old_root = db.ROOT
    with tempfile.TemporaryDirectory(prefix="eval-") as tmp:
        root = pathlib.Path(tmp)
        (root / "data" / "copy").mkdir(parents=True)
        src = sqlite3.connect(src_path)
        dst = sqlite3.connect(root / "data" / "copy" / "engine.sqlite")
        src.backup(dst)
        src.close()
        if edit:
            edit(dst)
            dst.commit()
        dst.close()
        try:
            db.ROOT = root
            if rerun:
                with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
                    con = db.connect("copy")
                    ev.reset_derived(con)
                    con.close()
                    detect_free.main(["copy"])
                    detect_docs.main(["copy"])
            con = db.connect("copy")
            try:
                yield con
            finally:
                con.close()
        finally:
            db.ROOT = old_root


def verdicts(con: sqlite3.Connection, culprits: Optional[int] = None) -> Tuple[List[ev.Replay], Set[str]]:
    """(ranked results, ids of persons with at least one accusable hypothesis)."""
    res = ev.rank(con, culprits=culprits) if culprits else ev.rank(con)
    return res, {r.person_id for r in res if r.status == "accusable"}


def slot_line(r: ev.Replay) -> str:
    return " ".join(s + ("+" if r.slots[s].filled else "-") for s in ev.SLOTS)


def best_per_person(res: List[ev.Replay]) -> Dict[str, Tuple[int, ev.Replay]]:
    """Each person's most complete hypothesis (most slots filled, then rank) with its 1-based rank."""
    best: Dict[str, Tuple[int, ev.Replay]] = {}
    for i, r in enumerate(res, 1):
        filled = sum(r.slots[s].filled for s in ev.SLOTS)
        cur = best.get(r.person_id)
        if cur is None or filled > sum(cur[1].slots[s].filled for s in ev.SLOTS):
            best[r.person_id] = (i, r)
    return best
