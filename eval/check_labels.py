"""Wording robustness: reword document labels with synonyms on a copy of practice; the verdicts must not move.

Run:  python3 eval/check_labels.py           exit 1 when any rewording loses a culprit or adds an accusable

The Final may word its documents differently. Before the canonical label layer (detect_docs.CONFIG
label_aliases / label_concepts) set A dropped practice from 6 accusable to 0. Both sets below are now
known, so they no longer prove generality on their own: when you change label handling, add a fresh
set you did not look at while making the change, and run it once before reading the output closely.
"""
from __future__ import annotations

import sys

from _common import answers, scratch_copy, verdicts

SYNONYM_SETS = {
    "A": {
        "Changed by": "Modified by", "First payment": "Initial payment", "Payee name as keyed": "Payee name",
        "Account holder": "Holder name", "Holder address": "Holder's address", "Address as keyed": "Payee address",
        "Home address": "Residential address", "Paid to account": "Bank account no.",
        "Reimbursed to account": "Reimbursement account", "Claimed": "Amount claimed", "Total": "Total amount",
        "Accepted by": "Received by", "Stores log entry": "Warehouse log", "Approval recorded by": "Approval entered by",
        "Person ID": "Employee ID", "Beneficiary account": "Payee account", "Record": "Object",
        "Requested by": "Ordered by", "Prepared by": "Created by", "Approved by": "Authorised by",
    },
    "B": {
        "Changed by": "Change made by", "First payment": "First used for", "Payee name as keyed": "Name keyed",
        "Account holder": "Account name", "Holder address": "Account address", "Address as keyed": "Address keyed",
        "Home address": "Address (home)", "Paid to account": "Net pay to account", "Reimbursed to account": "Refund account",
        "Claimed": "Line amount", "Total": "Amount due", "Accepted by": "Goods accepted by",
        "Stores log entry": "Stores log reference", "Approval recorded by": "Approval keyed by", "Person ID": "Staff number",
        "Beneficiary account": "Credit account", "Record": "Changed record", "Requested by": "Raised by",
        "Prepared by": "Entered by", "Approved by": "Approver",
    },
}


def run(dataset: str, synonyms: dict | None) -> set:
    def rename(con):
        for old, new in (synonyms or {}).items():
            con.execute("UPDATE doc_field SET label = ? WHERE label = ?", (new, old))
    with scratch_copy(dataset, edit=rename) as con:
        return verdicts(con)[1]


def main() -> int:
    ans = answers()
    dataset, culprits = ans["dataset"], set(ans["culprits"])
    baseline = run(dataset, None)
    print(f"original wording: {len(baseline & culprits)}/{len(culprits)} culprits accusable, "
          f"{len(baseline - culprits)} others")
    failed = False
    for name, syn in SYNONYM_SETS.items():
        got = run(dataset, syn)
        lost, added = sorted(baseline - got), sorted(got - baseline)
        ok = not lost and not (got - culprits)
        failed |= not ok
        print(f"synonym set {name} ({len(syn)} labels): {len(got & culprits)}/{len(culprits)} culprits, "
              f"{len(got - culprits)} others" + ("" if ok else f"   LOST {lost} ADDED {added}"))
    print("FAIL" if failed else "OK: verdicts do not depend on label wording")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
