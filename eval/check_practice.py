"""Practice scoreboard: exactly the known culprits are accusable, no decoy is, and where free data ranks them.

Run:  python3 eval/check_practice.py            exit 1 on any miss or false accusable
Needs data/practice/engine.sqlite built with the cached practice documents (see docs/engine.md).

Use the result to find causes, never to add a rule that names a practice person, supplier or amount
(tests/test_no_practice_strings.py enforces that). A culprit that is not accusable means a mechanism
is missing; a decoy that is accusable means a guard is missing. Write either one generally, test it
against an innocent twin, then check eval/check_labels.py and eval/planted_innocents.py still pass.
"""
from __future__ import annotations

import sys

from _common import answers, best_per_person, scratch_copy, slot_line, verdicts, require_dataset
from engine import db


def free_only_ranks(dataset: str) -> dict:
    """Person rank (first appearance) when only free-data evidence is kept: the cold-start ordering."""
    def drop_docs(con):
        con.execute("DELETE FROM evidence WHERE source != 'free'")
    with scratch_copy(dataset, edit=drop_docs, rerun=False) as con:
        res, _ = verdicts(con)
    order = {}
    for r in res:
        order.setdefault(r.person_id, len(order) + 1)
    return order


def main() -> int:
    ans = answers()
    dataset = ans["dataset"]
    require_dataset(dataset)
    con = db.connect(dataset)
    res, accusable = verdicts(con)
    con.close()
    best = best_per_person(res)
    cold = free_only_ranks(dataset)
    culprits, decoys = ans["culprits"], ans["innocent_decoys"]

    print(f"{dataset}: {len(res)} hypotheses, {len(accusable)} persons accusable\n")
    print("CULPRITS                    hyp  rank  slots                     status       free-only person rank")
    for pid, info in culprits.items():
        if pid in best:
            i, r = best[pid]
            print(f"  {info['name']:<24}  {r.hypothesis_id:>4}  {i:>4}  {slot_line(r):<24}  {r.status:<11}  "
                  f"{cold.get(pid, '-')}")
        else:
            print(f"  {info['name']:<24}  no hypothesis")
    print("\nDECOYS (must not be accusable)")
    for pid, info in decoys.items():
        i, r = best.get(pid, (None, None))
        print(f"  {info['name']:<24}  " + (f"{r.hypothesis_id:>4}  {i:>4}  {slot_line(r):<24}  {r.status}" if r else "no hypothesis"))

    missed = [culprits[p]["name"] for p in culprits if p not in accusable]
    false = sorted(accusable - set(culprits))
    print()
    if missed:
        print("MISSED culprits (not accusable):", ", ".join(missed))
    if false:
        names = {**{p: i["name"] for p, i in decoys.items()}}
        print("FALSE accusable:", ", ".join(names.get(p, p) for p in false))
    if missed or false:
        return 1
    print(f"OK: all {len(culprits)} culprits accusable, nobody else.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
