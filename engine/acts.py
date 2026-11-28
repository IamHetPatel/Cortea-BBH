"""Shared naming: which hypothesis a fact about an entry belongs to.

A hypothesis is (person_id, act, party). `act` is a coarse family derived from the
entry type, so free-data leads and document facts about the same person, family and
counterparty land on the same hypothesis. Nothing here is company specific.
"""
import sqlite3

# CONFIG: memo_kind prefix -> act family. First match wins; unknown kinds fall back to the Source.
ACT_FAMILIES = [
    ("ap_", "payables"),
    ("supplier_refund", "payables"),
    ("wire", "wire"),
    ("expense_", "expenses"),
    ("payroll", "payroll"),
    ("sales_", "sales"),
    ("customer_deposit", "sales"),
    ("cogs_", "inventory"),
    ("stock_", "inventory"),
    ("accrual", "journal"),
    ("reclass", "journal"),
    ("depreciation", "journal"),
    ("loan_", "treasury"),
]


def act_for_kind(memo_kind: str | None, source: str | None = None) -> str:
    """Return the act family for an entry type."""
    kind = (memo_kind or "").lower()
    for prefix, family in ACT_FAMILIES:
        if kind.startswith(prefix):
            return family
    return (source or "other").strip().lower().replace(" ", "_") or "other"


def act_and_party(con: sqlite3.Connection, entry_number: str) -> tuple[str, str]:
    """Return (act, party) for an entry; party is the counterparty name or ''."""
    row = con.execute(
        "SELECT memo_kind, source, party_name FROM entry WHERE entry_number = ?", (entry_number,)
    ).fetchone()
    if row is None:
        return "other", ""
    return act_for_kind(row["memo_kind"], row["source"]), (row["party_name"] or "")
