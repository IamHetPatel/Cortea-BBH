"""Synthetic attribution tests: keying or filing alone never yields Benefit / Strong Suspect.

Fully in-memory (fake store + fake PBC client): no DuckDB, no cache, no network.
    PYTHONPATH=. .venv/bin/python -m unittest -q tests.test_attribution_keyer
"""
from __future__ import annotations

import unittest
from typing import Any

from backend.evidence_analyzer import EvidenceAnalyzer

STAFF = [
    # person_id, employee_no, name, title, department, site
    ("p-90001", "900001", "Ava Q. Testclerk", "Accounts payable specialist", "Finance", "HQ"),
    ("p-90003", "900003", "Cara S. Selfpay", "General ledger accountant", "Finance", "HQ"),
    ("p-90004", "900004", "Eli M. Approver", "Finance manager", "Finance", "HQ"),
    ("p-90005", "900005", "Dan T. Supervisor", "Accounts payable supervisor", "Finance", "HQ"),
]

TX_KEYED = "GJ-2099-0000001"   # supplier invoice paid to a re-keyed account whose address mismatches the registry
TX_SELF = "GJ-2099-0000002"    # self-approved wire to an account that is the preparer's own payroll account
TX_PAYROLL = "GJ-2099-0000020"  # the preparer's payroll entry (first payment on that account)

ENTRIES: dict[str, dict[str, Any]] = {
    TX_KEYED: {
        "entry_id": TX_KEYED, "posting_date": "2099-03-01", "source": "Accounts Payable", "doc_num": "INV-1",
        "memo": "Supplier invoice", "total": 4100.0,
        "preparer": "Ava Q. Testclerk", "preparer_id": "p-90001", "approver": "Eli M. Approver", "approver_id": "p-90004",
    },
    TX_SELF: {
        "entry_id": TX_SELF, "posting_date": "2099-03-15", "source": "General Journal", "doc_num": "JV-2",
        "memo": "Wire payment - consulting", "total": 5200.0,
        "preparer": "Cara S. Selfpay", "preparer_id": "p-90003", "approver": "Cara S. Selfpay", "approver_id": "p-90003",
    },
    TX_PAYROLL: {
        "entry_id": TX_PAYROLL, "posting_date": "2099-01-31", "source": "Payroll", "doc_num": "PR-1",
        "memo": "Payroll run - employee 900003", "total": 3000.0,
        "preparer": "", "preparer_id": "", "approver": "", "approver_id": "",
    },
}


def _doc(doc_id: str, filename: str, tx: str, text: str) -> dict[str, Any]:
    return {"document_id": doc_id, "filename": filename, "content_type": "text/html", "transaction_ids": [tx], "parsed": {"text": text}}


PAYEE_KEYED = _doc(
    "doc-k1", "payee_setup-ACCT-111111111111.html", TX_KEYED,
    "Payee setup record\nAccount\nACCT-111111111111\nPayee name as keyed\nNorthwind Widgets LLC\n"
    "Address as keyed\n12 Elm Street; Faketown\nSet up from\npayment run\nFirst paid on\n2099-02-20\n"
    "First payment\nGJ-2099-0000009\nAccount entered on that payment by\nAva Q. Testclerk (p-90001)\n",
)
REGISTRY_KEYED = _doc(
    "doc-k2", "registry_extract-REG-90000001.html", TX_KEYED,
    "Company registry extract\nEntity\nNorthwind Widgets LLC\nRegistered address\n900 Harbor Road; Othercity\n",
)
CHANGE_HISTORY_NOTICE = _doc(
    "doc-k3", "entry_change_history-1.csv", TX_KEYED,
    "Changed at,Changed by,Record,Record type,Field,Old value,New value\n"
    "2099-02-10 09:00,Dan T. Supervisor (p-90005),supplier-90001,vendors,bank_notice,-,ACCT-111111111111\n",
)
PURCHASE_ORDER_DAN = _doc(
    "doc-k4", "purchase_order-1.html", TX_KEYED,
    "Purchase order\nRequested by | Dan T. Supervisor (p-90005)\nOrder total | USD 4,100.00\n",
)
PAYEE_SELF = _doc(
    "doc-s1", "payee_setup-ACCT-222222222222.html", TX_SELF,
    "Payee setup record\nAccount\nACCT-222222222222\nPayee name as keyed\nGeneric Advisory Ltd\n"
    "Address as keyed\n45 Oak Avenue; Sometown\nSet up from\npayee setup form\nFirst paid on\n2099-01-31\n"
    "First payment\nGJ-2099-0000020\nAccount entered on that payment by\nNone recorded\n",
)


class FakeStore:
    def fetchall(self, sql: str, params: list | None = None) -> list[tuple]:
        if "FROM staff" in sql:
            return list(STAFF)
        return []  # access_rights, disclosures

    def fetchone(self, sql: str, params: list | None = None) -> tuple | None:
        e = ENTRIES.get((params or [None])[0])
        if not e:
            return None
        if sql.startswith("SELECT source FROM entries"):
            return (e["source"],)
        if "memo, ROUND(total_debit, 2) FROM entries" in sql:
            return (e["entry_id"], e["posting_date"], e["source"], e["doc_num"], e["memo"], e["total"])
        if "preparer_id, approver, approver_id FROM entries" in sql:
            return (e["posting_date"], e["source"], e["doc_num"], e["memo"], e["total"],
                    e["preparer"], e["preparer_id"], e["approver"], e["approver_id"])
        if sql.startswith("SELECT posting_date::VARCHAR FROM entries"):
            return (e["posting_date"],)
        return None

    def get_entry_detail(self, tx: str) -> dict[str, Any] | None:
        e = ENTRIES.get(tx)
        if not e:
            return None
        self_approved = bool(e["preparer_id"]) and e["preparer_id"] == e["approver_id"]
        return {
            "entry": dict(e),
            "doa_check": {"self_approved": self_approved, "active_delegations": [], "over_limit": False},
            "disclosures": [],
        }


class FakeClient:
    def __init__(self, docs: list[dict[str, Any]]):
        self.docs = docs

    def get_all_cached_documents(self) -> list[dict[str, Any]]:
        return list(self.docs)

    def get_documents_for_transactions(self, txs: list[str]) -> list[dict[str, Any]]:
        return [d for d in self.docs if set(d["transaction_ids"]) & set(txs)]

    def get_cached_tx_ids(self) -> set[str]:
        return {tx for d in self.docs for tx in d["transaction_ids"]}


def _attrs(an: EvidenceAnalyzer, tx: str) -> dict[str, dict[str, Any]]:
    docs = an.client.get_documents_for_transactions([tx])
    sgs = [sg for sg in an.build_evidence_graph()["smoking_guns"] if tx in sg.get("transaction_ids", [])]
    sgs.extend(an._check_payee_address_mismatch(tx, docs, {}))
    return {a["person_id"]: a for a in an.compute_person_attribution(an.store.get_entry_detail(tx), docs, sgs)}


class TestKeyerNeverBecomesBeneficiary(unittest.TestCase):
    def setUp(self) -> None:
        docs = [PAYEE_KEYED, REGISTRY_KEYED, CHANGE_HISTORY_NOTICE, PAYEE_SELF]
        self.an = EvidenceAnalyzer(FakeStore(), FakeClient(docs))  # type: ignore[arg-type]

    def test_mismatch_records_keyer_not_linked_person(self) -> None:
        sgs = self.an._check_payee_address_mismatch(TX_KEYED, [PAYEE_KEYED, REGISTRY_KEYED], {})
        mism = [s for s in sgs if s["code"] == "payee_address_mismatch"]
        self.assertEqual(len(mism), 1)
        self.assertNotIn("linked_person", mism[0])
        self.assertEqual(mism[0]["keyed_by"]["person_id"], "p-90001")

    def test_clerk_who_only_keyed_is_keyer_only_and_blocked(self) -> None:
        clerk = _attrs(self.an, TX_KEYED)["p-90001"]
        self.assertEqual(clerk["benefit"], [])
        self.assertEqual(clerk["knowledge"], [])
        self.assertEqual(clerk["classification"], "keyer_only")
        self.assertEqual(clerk["attribution_score"], 0)

        all_doc_ids = [d["document_id"] for d in self.an.client.get_all_cached_documents()]
        res = self.an.evaluate_accusation_safety(person_id="p-90001", transaction_ids=[TX_KEYED], document_ids=all_doc_ids)
        self.assertTrue(res["has_factual_contradiction"])  # the account mismatch itself is real...
        self.assertEqual(res["verdict"], "high_false_accusation_risk")  # ...but the keyer is not the culprit
        self.assertFalse(res["can_auto_accuse"])
        # Citing every file must not satisfy the multi-document guardrail for someone no check fired against
        self.assertEqual(res["independent_doc_types"], 0)

    def test_filing_bank_notice_alone_is_not_benefit_or_strong(self) -> None:
        filer = _attrs(self.an, TX_KEYED)["p-90005"]
        self.assertEqual(filer["benefit"], [])
        self.assertIn("Filed supplier bank detail change notice (bank_notice)", filer["knowledge"])
        self.assertNotEqual(filer["classification"], "strong_suspect")
        res = self.an.evaluate_accusation_safety(person_id="p-90005", transaction_ids=[TX_KEYED], require_multi_doc=False)
        self.assertNotEqual(res["verdict"], "safe_to_submit")
        self.assertFalse(res["can_auto_accuse"])

    def test_filer_who_also_controls_the_purchase_is_strong_via_diversion(self) -> None:
        an = EvidenceAnalyzer(  # type: ignore[arg-type]
            FakeStore(), FakeClient([PAYEE_KEYED, REGISTRY_KEYED, CHANGE_HISTORY_NOTICE, PURCHASE_ORDER_DAN])
        )
        filer = _attrs(an, TX_KEYED)["p-90005"]
        self.assertEqual(filer["benefit"], [])  # still no Benefit claimed
        self.assertTrue(filer["diversion"])
        self.assertEqual(filer["classification"], "strong_suspect")
        self.assertEqual(_attrs(an, TX_KEYED)["p-90001"]["classification"], "keyer_only")

    def test_own_payroll_account_recipient_is_strong_and_safe(self) -> None:
        cara = _attrs(self.an, TX_SELF)["p-90003"]
        self.assertTrue(cara["benefit"])
        self.assertEqual(cara["classification"], "strong_suspect")
        res = self.an.evaluate_accusation_safety(person_id="p-90003", transaction_ids=[TX_SELF])
        self.assertEqual(res["verdict"], "safe_to_submit", res)
        self.assertTrue(res["can_auto_accuse"])
        self.assertGreaterEqual(res["independent_doc_types"], 2)


if __name__ == "__main__":
    unittest.main()
