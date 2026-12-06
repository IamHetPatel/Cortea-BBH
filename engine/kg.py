"""Knowledge graph over the engine tables: fills kg_node and kg_edge (docs/knowledge-graph.md).

A view and a lead source. It never writes evidence and never fills a proof slot: that stays in
engine/detect_docs.py. Standard library only, no network, no LLM.

Run:  python3 -m engine.kg <dataset> [--db PATH] [--dry-run] [--all-entries] [--top N]
      rebuilds kg_node / kg_edge in data/<dataset>/engine.sqlite (or --db) and prints the counts
      and the top collisions. It writes ONLY those two tables (delete then insert, idempotent).

Nodes (type: id)
  person            p-xxxxx for staff (attrs.staff = true); "name:<normalised name>" for a person
                    named in a document who is not resolved to staff (account holder, registry owner,
                    emergency contact). Names are never merged into staff: an exact full-name match is
                    a separate `same_name_as` edge with source 'inferred' (contract rule 3).
  supplier, customer  the dataset id
  payee             "payee:<company name without legal suffix>": a counterparty not in either list
  account           the raw account id as first written; one account written two ways is one node
                    (keyed on detect_docs.norm_account)
  address           "address:<detect_docs.norm_address>"; label keeps the raw text
  registry_entity   the raw registration number, else "entity:<company name>"
  entry, document   the dataset id
Every edge carries provenance: source free|doc|inferred, the entry it came from, the document and the
exact doc_field label and value. Free facts from a records table name it in field_label ("entry.preparer_id",
"disclosure.supplier_name"). Inferred edges (exact-name and fuzzy-address matches) are shown but are leads only.

Edge types: the contract's (prepared, approved, requested, accepted_goods, released, counted, overrode_check,
keyed_account, recorded_approval, changed_record, onboarded, paid_to, remittance_account, held_by, lives_at,
emergency_contact_at, registered_at, owns, directs, declared_interest, delegated_to, reports_to) plus
documented_by (entry -> document), about (document -> its subject person), paid_employee (entry with no
counterparty -> the employee it pays), employee_on_entry (entry -> the employee named on it, e.g. a sales rep),
counterparty (entry -> supplier/customer/payee), payer_account (entry -> account), own_account (person ->
account on their own file), holder_address (account -> address), registered_as (supplier/customer/payee ->
registry_entity), emergency_contact (person -> name), account_rep, logged, acted, named_in (person -> document),
same_name_as and similar_address (inferred).

Collisions: an account, address or person-name reachable both from a staff member (their own file, a payment
to them, their home or household) and from a counterparty (master data, a payment to it, its registry record),
or from two different staff. Each comes with the edge paths on both sides.
"""
from __future__ import annotations

import argparse
import collections
import difflib
import hashlib
import json
import re
import sqlite3
import sys
from typing import Any, Dict, Iterable, List, NamedTuple, Optional, Sequence, Set, Tuple

from engine import db
from engine.detect_docs import CONFIG as DOC_CONFIG
from engine.detect_docs import canonical_label, is_blank, norm, norm_account, norm_address, norm_company, norm_name

# =====================================================================================
# CONFIG: labels are compared lower-cased with whitespace collapsed (detect_docs.norm).
# Label lists shared with detect_docs are read from its CONFIG so both read documents alike.
# Nothing below names a company, a person, an amount or an entry.
# =====================================================================================


def _doc_labels(key: str, default: Sequence[str]) -> List[str]:
    return list(DOC_CONFIG.get(key, default))  # type: ignore[arg-type]


CONFIG: Dict[str, Any] = {
    "subject_labels": _doc_labels("subject_labels", ["person id"]),
    "own_entry_labels": _doc_labels("own_entry_labels", ["journal entry", "adjustment journal", "first payment"]),
    "row_entry_labels": _doc_labels("row_entry_labels", ["journal entry"]),
    "row_record_labels": _doc_labels("row_subject_labels", ["record"]),   # change-log cell naming what changed
    "person_account_labels": _doc_labels("person_account_labels", ["payroll account", "paid to account"]),
    "paid_person_account_labels": ["paid to account", "reimbursed to account"],   # the entry paid this account
    "master_account_labels": _doc_labels("master_account_labels", ["remittance account", "bank account"]),
    "beneficiary_account_labels": ["beneficiary account"],
    "payer_account_labels": ["payer account"],
    "descriptor_account_labels": _doc_labels("descriptor_account_labels", ["account"]),
    "holder_name_labels": _doc_labels("holder_name_labels", ["account holder", "payee name as keyed"]),
    "holder_address_labels": _doc_labels("holder_address_labels", ["holder address", "address as keyed"]),
    "first_payment_labels": _doc_labels("first_payment_labels", ["first payment"]),
    "party_name_labels": _doc_labels("party_name_labels", ["supplier", "customer", "name", "entity"]),
    "party_id_labels": ["supplier id", "customer id", "number", "supplier", "customer", "payer"],
    "party_address_labels": _doc_labels("party_address_labels", ["registered address"]),
    "home_address_labels": _doc_labels("home_address_labels", ["home address"]),
    "household_address_labels": _doc_labels("household_address_labels", ["address"]),
    "household_section_words": _doc_labels("household_section_words", ["emergency", "household", "contact"]),
    "contact_name_labels": _doc_labels("contact_name_labels", ["contact"]),
    "registry_number_labels": ["registration number", "registry number", "company number"],
    "registry_name_labels": ["entity", "entity name", "company name", "registered name"],
    "registry_ref_labels": ["registry no", "registry number", "registration number"],   # in master rows
    "owner_section_words": _doc_labels("owner_section_words", ["director", "officer", "shareholder", "owner"]),
    "ownership_section_words": ["shareholder", "member", "owner", "beneficial", "partner"],   # else: directs
    "owner_name_labels": _doc_labels("owner_name_labels", ["name"]),
    "manager_labels": ["manager", "line manager", "reports to"],
    "rep_labels": ["account rep", "sales rep", "account manager"],
    "ignored_labels": ["text", "document title"],      # page furniture: footers repeat the company's own address
    # person -> entry acts, first match wins: (edge type, words looked for in the label)
    "actor_edge_types": [
        ("overrode_check", ["overridden by", "overrode", "override"]),
        ("keyed_account", ["keyed manually by", "keyed by", "account entered"]),
        ("recorded_approval", ["approval recorded by"]),
        ("onboarded", ["onboarded by"]),
        ("approved", ["approved by"]),
        ("prepared", ["prepared by", "posted by"]),
        ("requested", ["requested by", "ordered by"]),
        ("accepted_goods", ["accepted by", "received by"]),
        ("released", ["released by", "release"]),
        ("counted", ["counted by"]),
        ("changed_record", ["changed by", "modified by", "edited by"]),
        ("logged", ["logged by"]),
    ],
    "actor_label_suffixes": _doc_labels("actor_label_suffixes", [" by"]),
    "actor_fallback_type": "acted",
    # value shapes
    "account_min_digits": 6,          # a bank account id carries at least this many digits ...
    "account_max_len": 40,            # ... and is short; ledger (GL) account names are excluded by lookup
    "address_needs_digit": True,      # "Federal revenue services" in an address field is not an address
    "name_must_start_upper": True,    # "name as keyed on the payment" in a holder field is not a name
    # fuzzy address match (Fellegi-Sunter style, ported from the Vouch prototype): inferred edges only
    "fuzzy_address": True,
    "fuzzy_weights": {"street_number": (5.0, -4.0), "city": (3.5, -2.0), "street_name": (3.0, -1.5)},
    "fuzzy_city_min_ratio": 0.85,
    "fuzzy_street_min_ratio": 0.72,
    "fuzzy_match_min_weight": 7.0,
    # collisions and queries
    "shared_address_max_staff": int(DOC_CONFIG.get("shared_address_max_staff", 2)),  # type: ignore[call-overload]
    "default_hops": 2,
    "max_hops": 4,
    "default_max_nodes": 300,
    "max_nodes_cap": 2000,
    "hub_degree": 40,                 # a node with more edges is shown but not walked through (busy supplier)
    "collision_limit": 20,
}
EDGE_SOURCE_ORDER = {"doc": 0, "inferred": 1, "free": 2}      # neighbourhood walks document facts first
STAFF_PAID_EDGES = ("paid_to", "payer_account")
COUNTERPARTY_TYPES = ("supplier", "customer", "payee", "registry_entity")
# =====================================================================================

TABLES = """
CREATE TABLE IF NOT EXISTS kg_node (
    id    TEXT PRIMARY KEY,
    type  TEXT,
    label TEXT,
    attrs TEXT
);
CREATE TABLE IF NOT EXISTS kg_edge (
    src TEXT, dst TEXT, type TEXT,
    source TEXT,
    entry_number TEXT,
    document_id TEXT,
    field_label TEXT,
    field_value TEXT
);
CREATE INDEX IF NOT EXISTS ix_kg_edge_src  ON kg_edge(src);
CREATE INDEX IF NOT EXISTS ix_kg_edge_dst  ON kg_edge(dst);
CREATE INDEX IF NOT EXISTS ix_kg_edge_type ON kg_edge(type);
"""


class Edge(NamedTuple):
    src: str
    dst: str
    type: str
    source: str
    entry_number: Optional[str]
    document_id: Optional[str]
    field_label: Optional[str]
    field_value: Optional[str]

    @property
    def key(self) -> str:
        return hashlib.sha1("\x1f".join(str(v) for v in self).encode()).hexdigest()[:12]

    def as_dict(self) -> Dict[str, Any]:
        return {"id": self.key, **self._asdict(), "inferred": self.source == "inferred"}


class Graph:
    """Nodes and edges in memory, with adjacency built on first use."""

    def __init__(self) -> None:
        self.nodes: Dict[str, Dict[str, Any]] = {}
        self.edges: List[Edge] = []
        self._seen: Set[Edge] = set()
        self._out: Optional[Dict[str, List[Edge]]] = None
        self._in: Optional[Dict[str, List[Edge]]] = None
        self._collisions: Optional[List[Dict[str, Any]]] = None

    def add_node(self, nid: str, ntype: str, label: Optional[str], **attrs: Any) -> str:
        node = self.nodes.setdefault(nid, {"id": nid, "type": ntype, "label": label or nid, "attrs": {}})
        for k, v in attrs.items():
            if v is not None and k not in node["attrs"]:
                node["attrs"][k] = v
        return nid

    def add_edge(self, src: str, dst: str, etype: str, source: str, entry: Optional[str] = None,
                 doc: Optional[str] = None, label: Optional[str] = None, value: Optional[str] = None) -> None:
        if not src or not dst or src == dst:
            return
        edge = Edge(src, dst, etype, source, entry, doc, label, value)
        if edge not in self._seen:
            self._seen.add(edge)
            self.edges.append(edge)
            self._out = self._in = None
            self._collisions = None

    def out(self, nid: str) -> List[Edge]:
        self._index()
        return self._out.get(nid, [])  # type: ignore[union-attr]

    def inn(self, nid: str) -> List[Edge]:
        self._index()
        return self._in.get(nid, [])  # type: ignore[union-attr]

    def degree(self, nid: str) -> int:
        return len(self.out(nid)) + len(self.inn(nid))

    def _index(self) -> None:
        if self._out is None:
            out: Dict[str, List[Edge]] = collections.defaultdict(list)
            inn: Dict[str, List[Edge]] = collections.defaultdict(list)
            for e in self.edges:
                out[e.src].append(e)
                inn[e.dst].append(e)
            self._out, self._in = dict(out), dict(inn)

    def is_staff(self, nid: str) -> bool:
        node = self.nodes.get(nid)
        return bool(node and node["type"] == "person" and node["attrs"].get("staff"))

    def type_of(self, nid: str) -> str:
        return (self.nodes.get(nid) or {}).get("type", "")

    def counts(self) -> Dict[str, Dict[str, int]]:
        return {"nodes": dict(sorted(collections.Counter(n["type"] for n in self.nodes.values()).items())),
                "edges": dict(sorted(collections.Counter(e.type for e in self.edges).items())),
                "edge_sources": dict(sorted(collections.Counter(e.source for e in self.edges).items()))}


class Field(NamedTuple):
    document_id: str
    section: str
    row_index: Optional[int]
    label: str
    value: str
    person_id: Optional[str]

    @property
    def nl(self) -> str:
        return canonical_label(self.label)   # the same wording-independent names the document rules use


def _labels(key: str) -> Set[str]:
    return {norm(x) for x in CONFIG[key]}


def _has_word(text: str, words: Iterable[str]) -> bool:
    return any(re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", text) for w in words)


def _is_name(value: str) -> bool:
    """A holder or owner name, not a placeholder or a description ('name as keyed on the payment')."""
    text = value.strip()
    return not is_blank(text) and (not CONFIG["name_must_start_upper"] or text[:1].isupper() or text[:1].isdigit())


def _looks_like_person(value: str) -> bool:
    """'Alex N. Blackton' yes; 'Acme Holdings LLC', 'Government tax account' no (a legal suffix or lower-case word)."""
    text = _strip_party(value)
    if norm_company(text) != norm_name(text):
        return False
    return bool(re.fullmatch(r"[A-Z][a-z'\-]+(?: [A-Z]\.?| [A-Z][a-z'\-]+){1,3}", text))


def _strip_party(value: str) -> str:
    """A party name without a trailing '(id)' and without address parts after ';'."""
    return re.sub(r"\s*\([^)]*\)\s*$", "", value.split(";")[0]).strip()


# ---------------------------------------------------------------------------- building
class Builder:
    """Reads the engine tables once and produces a Graph. Never writes."""

    def __init__(self, con: sqlite3.Connection, all_entries: bool = False) -> None:
        self.con = con
        self.all_entries = all_entries
        self.g = Graph()
        self.persons: Dict[str, sqlite3.Row] = {}
        self.staff_by_name: Dict[str, List[str]] = collections.defaultdict(list)
        for r in self._q("SELECT person_id, employee_no, name, title, department, site, manager_id, role FROM person"
                         " ORDER BY person_id"):
            self.persons[r["person_id"]] = r
            self.staff_by_name[norm_name(r["name"])].append(r["person_id"])
        self.suppliers = {r["supplier_id"]: r for r in self._q("SELECT supplier_id, name, category, city FROM supplier")}
        self.customers = {r["customer_id"]: r for r in self._q("SELECT customer_id, name, city FROM customer")}
        self.party_by_name: Dict[str, List[str]] = collections.defaultdict(list)
        for pid, r in sorted(self.suppliers.items()):
            self.party_by_name[norm_company(r["name"])].append(pid)
        for cid, r in sorted(self.customers.items()):
            self.party_by_name[norm_company(r["name"])].append(cid)
        self.payee_names = {norm_company(r[0]): r[0] for r in self._q(
            "SELECT DISTINCT party_name FROM entry WHERE party_id IS NULL AND party_name IS NOT NULL"
            " ORDER BY party_name") if norm_company(r[0])}
        self.gl_accounts = {norm(r[0]) for r in self._q("SELECT DISTINCT account FROM line")}
        self.docs = {r["document_id"]: r for r in self._q(
            "SELECT document_id, kind, filename, parsed FROM document ORDER BY document_id")}
        self.fields: Dict[str, List[Field]] = collections.defaultdict(list)
        for r in self._q("SELECT document_id, section, row_index, label, value, person_id FROM doc_field ORDER BY id"):
            if r["document_id"] in self.docs:
                self.fields[r["document_id"]].append(Field(r["document_id"], r["section"] or "", r["row_index"],
                                                           r["label"] or "", r["value"] or "", r["person_id"]))
        self.doc_entries: Dict[str, List[str]] = collections.defaultdict(list)
        for r in self._q("SELECT entry_number, document_id FROM entry_document ORDER BY 1, 2"):
            self.doc_entries[r["document_id"]].append(r["entry_number"])
        self._entries: Dict[str, Optional[sqlite3.Row]] = {}
        self.anchored: Set[str] = set()
        self._acct_ids: Dict[str, str] = {}
        self._reg_ids: Dict[str, str] = {}
        self.staff_addresses: Set[str] = set()
        self.party_addresses: Set[str] = set()

    def _q(self, sql: str, args: Sequence[object] = ()) -> List[sqlite3.Row]:
        cur = self.con.cursor()
        cur.row_factory = sqlite3.Row       # independent of the connection's own row_factory
        return cur.execute(sql, tuple(args)).fetchall()

    # ------------------------------------------------------------------ lookups
    def entry(self, number: Optional[str]) -> Optional[sqlite3.Row]:
        text = (number or "").strip()
        if not text or " " in text or len(text) > 40:
            return None
        if text not in self._entries:
            rows = self._q("SELECT entry_number, posting_date, source, document_number, memo, amount, preparer_id,"
                           " approver_id, party_kind, party_name, party_id, employee_no, employee_id, memo_kind"
                           " FROM entry WHERE entry_number = ?", (text,))
            self._entries[text] = rows[0] if rows else None
        return self._entries[text]

    def is_account(self, value: str) -> bool:
        text = value.strip()
        return (not is_blank(text) and len(text) <= int(CONFIG["account_max_len"])
                and sum(c.isdigit() for c in text) >= int(CONFIG["account_min_digits"])
                and norm(text) not in self.gl_accounts)

    def is_address(self, value: str) -> bool:
        return not is_blank(value) and bool(norm_address(value)) and \
            (not CONFIG["address_needs_digit"] or any(c.isdigit() for c in value))

    def ids_in(self, value: str) -> List[str]:
        """Supplier or customer ids written inside a value, e.g. 'Acme Ltd (supplier-00012)'."""
        tokens = re.split(r"[^A-Za-z0-9_\-]+", value)
        return [t for t in tokens if t in self.suppliers or t in self.customers]

    def resolve_party(self, value: str, create_payee: bool = False) -> Optional[str]:
        """Node id of a counterparty named in a value: id in the value, unique list name, known payee."""
        ids = self.ids_in(value)
        if ids:
            return self.party_node(ids[0])
        key = norm_company(_strip_party(value))
        if not key:
            return None
        ids = self.party_by_name.get(key, [])
        if len(ids) == 1:
            return self.party_node(ids[0])
        if key in self.payee_names or create_payee:
            return self.payee_node(self.payee_names.get(key, _strip_party(value)))
        return None

    # ------------------------------------------------------------------ nodes
    def person_node(self, pid: str) -> str:
        r = self.persons.get(pid)
        if r is None:
            return self.g.add_node(pid, "person", pid, staff=False)
        return self.g.add_node(pid, "person", r["name"], staff=True, title=r["title"], department=r["department"],
                               role=r["role"], employee_no=r["employee_no"])

    def party_node(self, pid: str) -> str:
        if pid in self.suppliers:
            r = self.suppliers[pid]
            return self.g.add_node(pid, "supplier", r["name"], category=r["category"], city=r["city"])
        r = self.customers[pid]
        return self.g.add_node(pid, "customer", r["name"], city=r["city"])

    def payee_node(self, name: str) -> str:
        return self.g.add_node(f"payee:{norm_company(name)}", "payee", _strip_party(name))

    def name_node(self, value: str, doc_id: str, label: str) -> str:
        """A person named in a document; linked to staff only by an inferred exact-name edge."""
        key = norm_name(value)
        nid = self.g.add_node(f"name:{key}", "person", value.strip(), staff=False)
        for pid in self.staff_by_name.get(key, []):
            self.g.add_edge(nid, self.person_node(pid), "same_name_as", "inferred", None, doc_id, label, value)
        return nid

    def account_node(self, value: str) -> str:
        key = norm_account(value)
        nid = self._acct_ids.get(key)
        if nid is None:
            nid = value.strip()
            if nid in self.g.nodes and self.g.nodes[nid]["type"] != "account":
                nid = f"account:{key}"
            self._acct_ids[key] = nid
        return self.g.add_node(nid, "account", value.strip())

    def address_node(self, value: str) -> str:
        return self.g.add_node(f"address:{norm_address(value)}", "address", value.strip())

    def registry_node(self, number: str, name: str) -> str:
        if number:
            key = norm_account(number)
            nid = self._reg_ids.setdefault(key, number.strip())
        else:
            nid = f"entity:{norm_company(name)}"
        self.g.add_node(nid, "registry_entity", name.strip() or number.strip(),
                        number=number.strip() or None, name=name.strip() or None)
        node = self.g.nodes[nid]
        if name.strip() and node["label"] == number.strip():   # first seen in a master row, by number only
            node["label"] = name.strip()
        return nid

    def entry_node(self, number: str) -> Optional[str]:
        r = self.entry(number)
        if r is None:
            return None
        self.anchored.add(r["entry_number"])
        return self.g.add_node(r["entry_number"], "entry", r["entry_number"], posting_date=r["posting_date"],
                               amount=r["amount"], source=r["source"], memo_kind=r["memo_kind"], memo=r["memo"],
                               document_number=r["document_number"],
                               self_approved=bool(r["preparer_id"] and r["preparer_id"] == r["approver_id"]))

    def document_node(self, doc_id: str) -> str:
        r = self.docs[doc_id]
        return self.g.add_node(doc_id, "document", f"{r['kind']} {doc_id}", kind=r["kind"], filename=r["filename"],
                               parsed=bool(r["parsed"]))

    # ------------------------------------------------------------------ free data
    def free_tables(self) -> None:
        for pid in self.persons:
            self.person_node(pid)
        for pid, r in self.persons.items():
            if r["manager_id"] and r["manager_id"] != pid:
                self.g.add_edge(pid, self.person_node(r["manager_id"]), "reports_to", "free", None, None,
                                "person.manager_id", r["manager_id"])
        for r in self._q("SELECT filed_on, person_id, supplier_name, supplier_id, nature FROM disclosure"
                         " ORDER BY filed_on, person_id"):
            if not r["person_id"]:
                continue
            party = (self.party_node(r["supplier_id"]) if r["supplier_id"] in self.suppliers
                     else self.resolve_party(r["supplier_name"] or "", create_payee=True))
            if party:
                self.g.add_edge(self.person_node(r["person_id"]), party, "declared_interest", "free", None, None,
                                "disclosure.supplier_name", f"{r['supplier_name']} (filed {r['filed_on']})")
        for r in self._q("SELECT from_id, to_id, valid_from, valid_to, scope FROM delegation"
                         " ORDER BY from_id, to_id, valid_from"):
            if r["from_id"] and r["to_id"]:
                self.g.add_edge(self.person_node(r["from_id"]), self.person_node(r["to_id"]), "delegated_to", "free",
                                None, None, "delegation.scope",
                                f"{r['scope'] or ''} {r['valid_from'] or ''}..{r['valid_to'] or ''}".strip())

    def ledger(self) -> None:
        """prepared / approved / paid_employee / counterparty for anchored entries (or all with all_entries)."""
        for r in self._q("SELECT entry_number FROM evidence WHERE entry_number IS NOT NULL"
                         " UNION SELECT entry_number FROM request_log UNION SELECT entry_number FROM entry_document"):
            self.entry_node(r[0])
        numbers = sorted(self.anchored)
        if self.all_entries:
            numbers = [r[0] for r in self._q("SELECT entry_number FROM entry ORDER BY entry_number")]
        for number in numbers:
            e = self.entry(number)
            if e is None:
                continue
            nid = self.entry_node(number)
            if nid is None:
                raise AssertionError
            for column, etype in (("preparer_id", "prepared"), ("approver_id", "approved")):
                if e[column]:
                    self.g.add_edge(self.person_node(e[column]), nid, etype, "free", number, None,
                                    f"entry.{column}", e[column])
            if e["employee_id"]:
                # an entry with no counterparty pays its employee (payroll, expenses); otherwise the employee is
                # only named on it (the sales rep on a sale) and is no payee
                etype = "employee_on_entry" if e["party_name"] else "paid_employee"
                self.g.add_edge(nid, self.person_node(e["employee_id"]), etype, "free", number, None,
                                "entry.employee_no", e["employee_no"])
            party = None
            if e["party_id"] and (e["party_id"] in self.suppliers or e["party_id"] in self.customers):
                party = self.party_node(e["party_id"])
            elif e["party_name"]:
                party = self.resolve_party(e["party_name"], create_payee=True)
            if party:
                self.g.add_edge(nid, party, "counterparty", "free", number, None, "entry.party_name", e["party_name"])

    # ------------------------------------------------------------------ documents
    def documents(self) -> None:
        for doc_id in self.docs:
            self.document_node(doc_id)
            for number in self.doc_entries.get(doc_id, []):
                nid = self.entry_node(number)
                if nid:
                    self.g.add_edge(nid, doc_id, "documented_by", "doc", number, doc_id)
            self._document(doc_id, [f for f in self.fields.get(doc_id, []) if f.nl not in _labels("ignored_labels")])

    def _own_entry(self, doc_id: str, top: Sequence[Field]) -> Optional[str]:
        """The entry a document is about: a configured entry field naming a ledger entry, else its only link."""
        for label in [norm(x) for x in CONFIG["own_entry_labels"]]:   # in order of preference
            for f in top:
                if f.nl == label and self.entry(f.value):
                    return self.entry_node(f.value)
        linked = self.doc_entries.get(doc_id, [])
        return self.entry_node(linked[0]) if len(linked) == 1 else None

    def _doc_party(self, top: Sequence[Field], own_entry: Optional[str]) -> Optional[str]:
        for f in top:
            if f.nl in _labels("party_id_labels") or f.nl in _labels("party_name_labels"):
                ids = self.ids_in(f.value)
                if ids:
                    return self.party_node(ids[0])
        for f in top:
            if f.nl in _labels("party_name_labels") and not is_blank(f.value):
                party = self.resolve_party(f.value)
                if party:
                    return party
        e = self.entry(own_entry)
        if e is not None and e["party_id"] and (e["party_id"] in self.suppliers or e["party_id"] in self.customers):
            return self.party_node(e["party_id"])
        return None

    def _document(self, doc_id: str, fields: List[Field]) -> None:
        top = [f for f in fields if f.row_index is None]
        rows: Dict[Tuple[str, int], List[Field]] = collections.defaultdict(list)
        for f in fields:
            if f.row_index is not None:
                rows[(f.section, f.row_index)].append(f)
        subject = next((f.person_id for f in top if f.nl in _labels("subject_labels") and f.person_id), None)
        if subject:
            self.g.add_edge(doc_id, self.person_node(subject), "about", "doc", None, doc_id,
                            next(f.label for f in top if f.person_id == subject), subject)
        own_entry = self._own_entry(doc_id, top)
        party = None if subject else self._doc_party(top, own_entry)
        if subject is None:
            self._registry(doc_id, top, rows)
        self._descriptor(doc_id, top)
        for f in top:
            if is_blank(f.value):
                continue
            self._person_field(doc_id, f, subject, own_entry, party, own_entry)
            self._account_field(doc_id, f, subject, own_entry, party)
            self._address_field(doc_id, f, subject, party)
        for (section, _idx), cells in sorted(rows.items(), key=lambda kv: (kv[0][0], kv[0][1])):
            self._row(doc_id, section, cells, subject, own_entry, party)

    def _actor_type(self, label: str) -> Optional[str]:
        text = canonical_label(label)
        for etype, words in CONFIG["actor_edge_types"]:
            if any(w in text for w in words):
                return etype
        if any(text.endswith(s) for s in CONFIG["actor_label_suffixes"]):
            return str(CONFIG["actor_fallback_type"])
        return None

    def _person_field(self, doc_id: str, f: Field, subject: Optional[str], target_entry: Optional[str],
                      party: Optional[str], own_entry: Optional[str], record: Optional[str] = None) -> None:
        """A field naming a staff member: an act on the entry (or record), their manager, a rep, or a mention."""
        if not f.person_id or (f.person_id == subject and f.nl in _labels("subject_labels")):
            return
        pid = self.person_node(f.person_id)
        entry = target_entry or own_entry
        if subject and f.nl in _labels("manager_labels"):
            self.g.add_edge(self.person_node(subject), pid, "reports_to", "doc", entry, doc_id, f.label, f.value)
            return
        if party and f.nl in _labels("rep_labels"):
            self.g.add_edge(pid, party, "account_rep", "doc", entry, doc_id, f.label, f.value)
            return
        etype = self._actor_type(f.label)
        if etype is None:
            self.g.add_edge(pid, doc_id, "named_in", "doc", entry, doc_id, f.label, f.value)
            return
        if etype == "onboarded" and party:
            dst = party
        else:
            dst = record or entry or doc_id
        self.g.add_edge(pid, dst, etype, "doc", entry, doc_id, f.label, f.value)

    def _account_field(self, doc_id: str, f: Field, subject: Optional[str], entry: Optional[str],
                       party: Optional[str]) -> None:
        if not self.is_account(f.value):
            return
        if subject and f.nl in _labels("person_account_labels") | _labels("paid_person_account_labels"):
            acct = self.account_node(f.value)
            self.g.add_edge(self.person_node(subject), acct, "own_account", "doc", entry, doc_id, f.label, f.value)
            if entry and f.nl in _labels("paid_person_account_labels"):
                self.g.add_edge(entry, acct, "paid_to", "doc", entry, doc_id, f.label, f.value)
        elif not subject and f.nl in _labels("master_account_labels") and party:
            self.g.add_edge(party, self.account_node(f.value), "remittance_account", "doc", entry, doc_id,
                            f.label, f.value)
        elif not subject and f.nl in _labels("beneficiary_account_labels") | _labels("payer_account_labels"):
            acct = self.account_node(f.value)
            etype = "paid_to" if f.nl in _labels("beneficiary_account_labels") else "payer_account"
            self.g.add_edge(entry or doc_id, acct, etype, "doc", entry, doc_id, f.label, f.value)

    def _address_field(self, doc_id: str, f: Field, subject: Optional[str], party: Optional[str],
                       entry: Optional[str] = None) -> None:
        if not self.is_address(f.value):
            return
        if subject and f.row_index is None and f.nl in _labels("home_address_labels"):
            addr = self.address_node(f.value)
            self.staff_addresses.add(addr)
            self.g.add_edge(self.person_node(subject), addr, "lives_at", "doc", entry, doc_id, f.label, f.value)
        elif not subject and party and f.nl in _labels("party_address_labels"):
            addr = self.address_node(f.value)
            self.party_addresses.add(addr)
            self.g.add_edge(party, addr, "registered_at", "doc", entry, doc_id, f.label, f.value)

    def _descriptor(self, doc_id: str, top: Sequence[Field]) -> None:
        """An account record: account id, holder name and address, the first payment to it."""
        accounts = [f for f in top if f.nl in _labels("descriptor_account_labels") and self.is_account(f.value)]
        holders = [f for f in top if f.nl in _labels("holder_name_labels") and _is_name(f.value)]
        if not accounts or not holders:
            return
        acct = self.account_node(accounts[0].value)
        first = next((f for f in top if f.nl in _labels("first_payment_labels") and self.entry(f.value)), None)
        entry = self.entry_node(first.value) if first else None
        holder = holders[0]
        target = self.resolve_party(holder.value)
        if target is None:
            person_like = norm_name(holder.value) in self.staff_by_name or _looks_like_person(holder.value)
            target = self.name_node(holder.value, doc_id, holder.label) if person_like \
                else self.payee_node(holder.value)
        self.g.add_edge(acct, target, "held_by", "doc", entry, doc_id, holder.label, holder.value)
        for f in top:
            if f.nl in _labels("holder_address_labels") and self.is_address(f.value):
                self.g.add_edge(acct, self.address_node(f.value), "holder_address", "doc", entry, doc_id,
                                f.label, f.value)
        if first and entry:
            self.g.add_edge(entry, acct, "paid_to", "doc", entry, doc_id, first.label, first.value)

    def _registry(self, doc_id: str, top: Sequence[Field], rows: Dict[Tuple[str, int], List[Field]]) -> bool:
        """A registry extract: the entity, its registered address, owners and directors by name."""
        numbers = [f for f in top if f.nl in _labels("registry_number_labels") and not is_blank(f.value)]
        names = [f for f in top if f.nl in _labels("registry_name_labels") and not is_blank(f.value)]
        if not numbers and not names:
            return False
        entity_name = names[0].value if names else ""
        reg = self.registry_node(numbers[0].value if numbers else "", entity_name)
        linked = self.doc_entries.get(doc_id, [])
        entry = linked[0] if len(linked) == 1 else None
        if names:
            party = self.resolve_party(entity_name)
            if party:
                self.g.add_edge(party, reg, "registered_as", "doc", entry, doc_id, names[0].label, names[0].value)
        for f in top:
            if f.nl in _labels("party_address_labels") and self.is_address(f.value):
                addr = self.address_node(f.value)
                self.party_addresses.add(addr)
                self.g.add_edge(reg, addr, "registered_at", "doc", entry, doc_id, f.label, f.value)
        owner_words = [w for w in CONFIG["owner_section_words"]] + [w + "s" for w in CONFIG["owner_section_words"]]
        own_words = [w for w in CONFIG["ownership_section_words"]] + [w + "s" for w in CONFIG["ownership_section_words"]]
        for (section, _idx), cells in sorted(rows.items()):
            sec = norm(section)
            if not _has_word(sec, owner_words + own_words):
                continue
            etype = "owns" if _has_word(sec, own_words) else "directs"
            for c in cells:
                if c.nl in _labels("owner_name_labels") and _is_name(c.value):
                    owner = self.person_node(c.person_id) if c.person_id else self.name_node(c.value, doc_id, c.label)
                    self.g.add_edge(owner, reg, etype, "doc", entry, doc_id, c.label, c.value)
        return True

    def _record_target(self, cells: Sequence[Field]) -> Optional[str]:
        """What a change-log row changed: a ledger entry, a person, a supplier or a customer."""
        for c in cells:
            if c.nl in _labels("row_record_labels") and not is_blank(c.value):
                if c.person_id:
                    return self.person_node(c.person_id)
                ids = self.ids_in(c.value)
                if ids:
                    return self.party_node(ids[0])
                if self.entry(c.value):
                    return self.entry_node(c.value)
        return None

    def _row(self, doc_id: str, section: str, cells: List[Field], subject: Optional[str], own_entry: Optional[str],
             party: Optional[str]) -> None:
        row_entry = next((self.entry_node(c.value) for c in cells
                          if c.nl in _labels("row_entry_labels") and self.entry(c.value)), None)
        record = self._record_target(cells)
        row_party = None
        for c in cells:
            ids = self.ids_in(c.value) if not is_blank(c.value) else []
            if ids:
                row_party = self.party_node(ids[0])
                break
        if row_party is None:
            names = [c for c in cells if c.nl in _labels("party_name_labels") and not is_blank(c.value)]
            row_party = self.resolve_party(names[0].value) if names and not subject else None
        cp = row_party or party
        entry = row_entry or own_entry
        household = subject and _has_word(norm(section), CONFIG["household_section_words"])
        contact = None
        if household:
            contact_cell = next((c for c in cells if c.nl in _labels("contact_name_labels") and not is_blank(c.value)),
                                None)
            if contact_cell:
                contact = self.name_node(contact_cell.value, doc_id, contact_cell.label)
                self.g.add_edge(self.person_node(subject), contact, "emergency_contact", "doc", None, doc_id,
                                contact_cell.label, contact_cell.value)
        for c in cells:
            if is_blank(c.value):
                continue
            if c.person_id:
                self._person_field(doc_id, c, subject, row_entry, cp, own_entry, record)
            if household and c.nl in _labels("household_address_labels") and self.is_address(c.value):
                addr = self.address_node(c.value)
                self.staff_addresses.add(addr)
                self.g.add_edge(self.person_node(subject), addr, "emergency_contact_at", "doc", None, doc_id,
                                c.label, c.value)
                if contact:
                    self.g.add_edge(contact, addr, "lives_at", "doc", None, doc_id, c.label, c.value)
                continue
            # the label decides what a cell is; the value shape only confirms it (a registry number or a
            # postcode can look like an account id)
            if c.nl in _labels("registry_ref_labels"):
                if cp:
                    self.g.add_edge(cp, self.registry_node(c.value, ""), "registered_as", "doc", entry, doc_id,
                                    c.label, c.value)
                continue
            if c.nl in _labels("party_address_labels"):
                if cp and not subject:
                    self._address_field(doc_id, c, None, cp, entry)
                continue
            if not self.is_account(c.value):
                continue
            if subject and c.nl in _labels("person_account_labels") | _labels("paid_person_account_labels"):
                self.g.add_edge(self.person_node(subject), self.account_node(c.value), "own_account", "doc", entry,
                                doc_id, c.label, c.value)
            elif not subject and cp and c.nl in _labels("master_account_labels"):
                self.g.add_edge(cp, self.account_node(c.value), "remittance_account", "doc", entry, doc_id,
                                c.label, c.value)
            elif row_entry and c.nl in _labels("descriptor_account_labels"):
                # a statement row: the movement of that entry went to (or came from) this account
                self.g.add_edge(row_entry, self.account_node(c.value), "paid_to", "doc", row_entry, doc_id,
                                c.label, c.value)
            elif not subject and c.nl in _labels("beneficiary_account_labels") | _labels("payer_account_labels"):
                etype = "paid_to" if c.nl in _labels("beneficiary_account_labels") else "payer_account"
                self.g.add_edge(entry or doc_id, self.account_node(c.value), etype, "doc", entry, doc_id,
                                c.label, c.value)

    # ------------------------------------------------------------------ inferred
    def fuzzy_addresses(self) -> None:
        """Near-identical staff and counterparty addresses ('Stat1on St' vs 'Station Street'): inferred edges."""
        if not CONFIG["fuzzy_address"]:
            return
        for a in sorted(self.staff_addresses):
            for b in sorted(self.party_addresses):
                if a == b:
                    continue
                score = address_match(self.g.nodes[a]["label"], self.g.nodes[b]["label"])
                if score["is_match"]:
                    detail = ", ".join(f"{k} {v:+.1f}" for k, v in score["components"].items())
                    self.g.add_edge(a, b, "similar_address", "inferred", None, None, "address match weight",
                                    f"{score['weight']:.1f} ({detail})")

    def build(self) -> Graph:
        self.free_tables()
        self.documents()
        self.ledger()
        self.fuzzy_addresses()
        return self.g


def address_match(a: str, b: str) -> Dict[str, Any]:
    """Weighted comparison of two addresses: street number, city or postcode, street name similarity."""
    ca, cb = _address_parts(a), _address_parts(b)
    if not ca["norm"] or not cb["norm"]:
        return {"is_match": False, "weight": 0.0, "components": {}}
    w = CONFIG["fuzzy_weights"]
    comp: Dict[str, float] = {}
    if ca["number"] and cb["number"]:
        comp["street_number"] = w["street_number"][0] if ca["number"] == cb["number"] else w["street_number"][1]
    if ca["postal"] and cb["postal"]:
        comp["city"] = w["city"][0] if ca["postal"] == cb["postal"] else w["city"][1]
    elif ca["city"] and cb["city"]:
        ratio = difflib.SequenceMatcher(None, ca["city"], cb["city"]).ratio()
        comp["city"] = w["city"][0] if ratio >= CONFIG["fuzzy_city_min_ratio"] else (w["city"][1] if ratio < 0.5 else 0.0)
    if ca["street"] and cb["street"]:
        ratio = difflib.SequenceMatcher(None, ca["street"], cb["street"]).ratio()
        comp["street_name"] = round(w["street_name"][0] * ratio, 2) if ratio >= CONFIG["fuzzy_street_min_ratio"] \
            else w["street_name"][1]
    total = round(sum(comp.values()), 2)
    return {"is_match": total >= CONFIG["fuzzy_match_min_weight"], "weight": total, "components": comp}


def _address_parts(addr: str) -> Dict[str, str]:
    parts = [p.strip() for p in re.split(r"[;,\n]", addr or "") if p.strip()]
    street = parts[0] if parts else (addr or "")
    city = parts[-1] if len(parts) > 1 else ""
    m = re.match(r"^\s*(\d+[a-z]?)\b\s*(.*)$", street, re.I)
    postal = re.search(r"\b\d{4,6}\b", city)
    return {"norm": norm_address(addr), "number": m.group(1).lower() if m else "",
            "street": norm_address(m.group(2) if m else street), "city": norm_address(city),
            "postal": postal.group(0) if postal else ""}


def compute(con: sqlite3.Connection, all_entries: bool = False) -> Graph:
    """The graph from the engine tables, in memory. Read-only: safe on a read-only connection."""
    return Builder(con, all_entries=all_entries).build()


_CACHE: Dict[Tuple[Any, ...], Graph] = {}
_FINGERPRINT_SQL = ("SELECT (SELECT count(*) FROM document), (SELECT coalesce(max(id), 0) FROM doc_field),"
                    " (SELECT count(*) FROM entry_document), (SELECT count(*) FROM evidence),"
                    " (SELECT count(*) FROM request_log), (SELECT count(*) FROM person),"
                    " (SELECT count(*) FROM entry), (SELECT count(*) FROM disclosure),"
                    " (SELECT count(*) FROM delegation), (SELECT count(*) FROM supplier)")


def graph(con: sqlite3.Connection) -> Graph:
    """compute(), cached per database file until the tables it reads change."""
    path = next((r[2] for r in con.execute("PRAGMA database_list") if r[1] == "main"), "") or ""
    key = (path, tuple(con.execute(_FINGERPRINT_SQL).fetchone())) if path else None
    if key is not None and key in _CACHE:
        return _CACHE[key]
    g = compute(con)
    if key is not None:
        _CACHE.clear()
        _CACHE[key] = g
    return g


def build(con: sqlite3.Connection, all_entries: bool = False) -> Graph:
    """Rebuild kg_node and kg_edge from the engine tables (delete then insert, one transaction). Idempotent."""
    g = compute(con, all_entries=all_entries)
    con.executescript(TABLES)
    with con:
        con.execute("DELETE FROM kg_edge")
        con.execute("DELETE FROM kg_node")
        con.executemany("INSERT INTO kg_node (id, type, label, attrs) VALUES (?, ?, ?, ?)",
                        [(n["id"], n["type"], n["label"], json.dumps(n["attrs"], sort_keys=True, default=str))
                         for n in sorted(g.nodes.values(), key=lambda n: n["id"])])
        con.executemany("INSERT INTO kg_edge (src, dst, type, source, entry_number, document_id, field_label,"
                        " field_value) VALUES (?, ?, ?, ?, ?, ?, ?, ?)", sorted(g.edges, key=lambda e: tuple(map(str, e))))
    return g


def stored(con: sqlite3.Connection) -> Graph:
    """The graph as last written by build(); empty when the tables do not exist."""
    g = Graph()
    if con.execute("SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'kg_edge'").fetchone() is None:
        return g
    for nid, ntype, label, attrs in con.execute("SELECT id, type, label, attrs FROM kg_node"):
        g.add_node(nid, ntype, label, **(json.loads(attrs) if attrs else {}))
    for row in con.execute("SELECT src, dst, type, source, entry_number, document_id, field_label, field_value"
                           " FROM kg_edge"):
        g.add_edge(*row)
    return g


# ---------------------------------------------------------------------------- collisions
class Link(NamedTuple):
    end: str                 # the staff member or counterparty at the far end
    via: Tuple[Edge, ...]    # edges from the key node to `end`


def _staff_links(g: Graph, key: str, depth: int = 0) -> List[Link]:
    """Staff reachable from an account, address or name through ownership, payment or household edges."""
    out: List[Link] = []
    ktype = g.type_of(key)
    if ktype == "account":
        for e in g.inn(key):
            if e.type == "own_account" and g.is_staff(e.src):
                out.append(Link(e.src, (e,)))
            elif e.type in STAFF_PAID_EDGES and g.type_of(e.src) == "entry":
                out += [Link(p.dst, (e, p)) for p in g.out(e.src) if p.type == "paid_employee" and g.is_staff(p.dst)]
        for e in g.out(key):
            if e.type == "held_by" and g.is_staff(e.dst):
                out.append(Link(e.dst, (e,)))
            elif e.type == "held_by" and g.type_of(e.dst) == "person":
                out += [Link(s.dst, (e, s)) for s in g.out(e.dst) if s.type == "same_name_as" and g.is_staff(s.dst)]
    elif ktype == "address":
        for e in g.inn(key):
            if e.type in ("lives_at", "emergency_contact_at") and g.is_staff(e.src):
                out.append(Link(e.src, (e,)))
            elif e.type == "holder_address" and depth == 0:
                out += [Link(l.end, (e,) + l.via) for l in _staff_links(g, e.src, depth + 1)
                        if not any(x.source == "inferred" for x in l.via)]
    elif ktype == "person" and not g.is_staff(key):
        for e in g.out(key):
            if e.type == "same_name_as" and g.is_staff(e.dst):
                out.append(Link(e.dst, (e,)))
        for e in g.inn(key):
            if e.type == "emergency_contact" and g.is_staff(e.src):
                out.append(Link(e.src, (e,)))
    return out


def _party_links(g: Graph, key: str, depth: int = 0) -> List[Link]:
    """Counterparties reachable from an account, address or name through master, payment or registry edges."""
    out: List[Link] = []
    ktype = g.type_of(key)
    if ktype == "account":
        for e in g.inn(key):
            if e.type == "remittance_account" and g.type_of(e.src) in COUNTERPARTY_TYPES:
                out.append(Link(e.src, (e,)))
            elif e.type in STAFF_PAID_EDGES and g.type_of(e.src) == "entry":
                out += [Link(p.dst, (e, p)) for p in g.out(e.src)
                        if p.type == "counterparty" and g.type_of(p.dst) in COUNTERPARTY_TYPES]
        out += [Link(e.dst, (e,)) for e in g.out(key) if e.type == "held_by" and g.type_of(e.dst) in COUNTERPARTY_TYPES]
    elif ktype == "address":
        for e in g.inn(key):
            if e.type == "registered_at" and g.type_of(e.src) in COUNTERPARTY_TYPES:
                out.append(Link(e.src, (e,)))
            elif e.type == "holder_address" and depth <= 1:
                out += [Link(l.end, (e,) + l.via) for l in _party_links(g, e.src, depth + 1)]
        if depth == 0:     # a near-identical address is followed from the staff side only: reported once
            for e in g.out(key) + g.inn(key):
                if e.type == "similar_address":
                    other = e.dst if e.src == key else e.src
                    out += [Link(l.end, (e,) + l.via) for l in _party_links(g, other, depth + 1)]
    elif ktype == "person" and not g.is_staff(key):
        out += [Link(e.dst, (e,)) for e in g.out(key) if e.type in ("owns", "directs")]
        for e in g.inn(key):
            if e.type == "held_by" and g.type_of(e.src) == "account" and depth == 0:
                out += [Link(l.end, (e,) + l.via) for l in _party_links(g, e.src, depth + 1)]
    return out


def _staff_at(g: Graph, address: str) -> Set[str]:
    return {e.src for e in g.inn(address) if e.type in ("lives_at", "emergency_contact_at") and g.is_staff(e.src)}


def collisions(g: Graph, person: Optional[str] = None, limit: Optional[int] = None,
               include_inferred: bool = True) -> List[Dict[str, Any]]:
    """Accounts, addresses and names reachable from a staff member and from a counterparty (or two staff)."""
    if g._collisions is None:
        g._collisions = _all_collisions(g)
    found = [c for c in g._collisions if (person is None or person in c["staff_ids"])
             and (include_inferred or c["strength"] == "doc")]
    return found[:limit] if limit else found


def _all_collisions(g: Graph) -> List[Dict[str, Any]]:
    found: List[Dict[str, Any]] = []
    max_staff = int(CONFIG["shared_address_max_staff"])
    for key in sorted(n for n, node in g.nodes.items()
                      if node["type"] in ("account", "address") or (node["type"] == "person" and not g.is_staff(n))):
        staff = _dedupe(_staff_links(g, key))
        if not staff:
            continue
        parties = _dedupe(_party_links(g, key))
        staff_ids = sorted({l.end for l in staff})
        if g.type_of(key) == "address":
            routes = {l.via[0].src if l.via[0].type == "holder_address" else None for l in staff + parties}
            if len(routes) == 1 and None not in routes:
                continue           # every link enters through one account: an echo of that account's collision
        if parties:
            kind = "staff_counterparty"
        elif len(staff_ids) > 1:
            kind = "staff_staff"
        else:
            continue
        links = staff + parties
        inferred = any(e.source == "inferred" for l in links for e in l.via)
        flags: List[str] = []
        ktype = g.type_of(key)
        if ktype == "address" and len(_staff_at(g, key)) > max_staff:
            flags.append(f"address on the files of {len(_staff_at(g, key))} staff")
        if ktype == "person":
            flags.append("name match only: needs an address or account to corroborate")
        if kind == "staff_staff":
            homes = [set(a.dst for a in g.out(p) if a.type in ("lives_at", "emergency_contact_at")) for p in staff_ids]
            if len(homes) > 1 and set.intersection(*homes):
                flags.append("the staff share a home or household address")
        score = {"account": 3, "address": 2, "person": 1}.get(ktype, 0) + (0 if inferred else 3) \
            + (2 if kind == "staff_counterparty" else 0) - 3 * len(flags)
        entries = sorted({x for l in links for e in l.via for x in (e.entry_number, e.src, e.dst)
                          if x and g.type_of(x) == "entry"})
        documents = sorted({e.document_id for l in links for e in l.via if e.document_id})
        found.append({
            "key": _node_out(g, key), "kind": kind, "strength": "inferred" if inferred else "doc",
            "flags": flags, "score": score, "staff_ids": staff_ids,
            "staff": [{"node": _node_out(g, l.end), "via": [e.as_dict() for e in l.via]} for l in staff],
            "counterparties": [{"node": _node_out(g, l.end), "via": [e.as_dict() for e in l.via]} for l in parties],
            "entries": entries, "documents": documents,
            "summary": _summary(g, key, staff, parties),
        })
    found.sort(key=lambda c: (-c["score"], c["key"]["id"]))
    return found


def _dedupe(links: List[Link]) -> List[Link]:
    seen: Dict[Tuple[str, Tuple[Edge, ...]], Link] = {}
    for l in links:
        seen.setdefault((l.end, l.via), l)
    return sorted(seen.values(), key=lambda l: (l.end, len(l.via), [e.key for e in l.via]))


def _label(g: Graph, nid: str) -> str:
    node = g.nodes.get(nid) or {}
    label = node.get("label") or nid
    return f"{label} ({nid})" if node.get("type") in ("person", "supplier", "customer") and label != nid \
        and not nid.startswith("name:") else str(label)


def _summary(g: Graph, key: str, staff: List[Link], parties: List[Link]) -> str:
    def side(links: List[Link]) -> str:
        parts = []
        for l in links[:3]:
            path = " / ".join(f"{e.type} ({e.field_label or e.type}: {e.field_value})" if e.field_value else e.type
                              for e in l.via)
            parts.append(f"{_label(g, l.end)} via {path}")
        more = f" and {len(links) - 3} more" if len(links) > 3 else ""
        return "; ".join(parts) + more
    text = f"{g.type_of(key)} {_label(g, key)} reaches staff {side(staff)}"
    return text + (f", and counterparty {side(parties)}" if parties else "")


# ---------------------------------------------------------------------------- neighbourhood
def _node_out(g: Graph, nid: str) -> Dict[str, Any]:
    node = g.nodes.get(nid) or {"id": nid, "type": "unknown", "label": nid, "attrs": {}}
    return {"id": node["id"], "type": node["type"], "label": node["label"], "attrs": dict(node["attrs"])}


def neighbourhood(g: Graph, seeds: Sequence[str], hops: Optional[int] = None,
                  max_nodes: Optional[int] = None) -> Dict[str, Any]:
    """Nodes within `hops` of the seeds (document facts walked first), capped; busy hubs are not walked through."""
    hops = min(max(int(hops if hops is not None else CONFIG["default_hops"]), 0), int(CONFIG["max_hops"]))
    cap = min(max(int(max_nodes or CONFIG["default_max_nodes"]), 1), int(CONFIG["max_nodes_cap"]))
    seeds = [s for s in dict.fromkeys(seeds) if s in g.nodes]
    depth: Dict[str, int] = {s: 0 for s in seeds[:cap]}
    truncated = len(seeds) > cap
    frontier = list(depth)
    for level in range(1, hops + 1):
        nxt: List[str] = []
        for nid in frontier:
            if level > 1 and nid not in seeds and g.degree(nid) > int(CONFIG["hub_degree"]):
                continue
            edges = sorted(g.out(nid) + g.inn(nid), key=lambda e: (EDGE_SOURCE_ORDER.get(e.source, 3), e.type, e.key))
            for e in edges:
                other = e.dst if e.src == nid else e.src
                if other in depth:
                    continue
                if len(depth) >= cap:
                    truncated = True
                    break
                depth[other] = level
                nxt.append(other)
        frontier = nxt
    in_collision = {x["id"] for c in collisions(g) for side in ("staff", "counterparties") for l in c[side]
                    for x in l["via"]}
    nodes = []
    for nid, d in depth.items():
        node = _node_out(g, nid)
        node.update(depth=d, seed=nid in seeds, hub=g.degree(nid) > int(CONFIG["hub_degree"]))
        nodes.append(node)
    edges = [dict(e.as_dict(), collision=e.key in in_collision) for e in g.edges if e.src in depth and e.dst in depth]
    return {"seeds": seeds, "hops": hops, "max_nodes": cap, "truncated": truncated,
            "nodes": nodes, "edges": edges}


def hypothesis_neighbourhood(con: sqlite3.Connection, g: Graph, hypothesis_id: int, hops: Optional[int] = None,
                             max_nodes: Optional[int] = None) -> Dict[str, Any]:
    """The neighbourhood of a case: its person, party, cited entries and documents; evidence and role records marked."""
    row = con.execute("SELECT person_id, act, party FROM hypothesis WHERE id = ?", (hypothesis_id,)).fetchone()
    if row is None:
        raise LookupError(f"no hypothesis {hypothesis_id}")
    person, act, party = row[0], row[1], row[2]
    evidence = con.execute("SELECT kind, slot, entry_number, document_id, field_label, field_value FROM evidence"
                           " WHERE hypothesis_id = ? ORDER BY id", (hypothesis_id,)).fetchall()
    party_id = _find_party(g, party) if party else None
    seeds = [person] + ([party_id] if party_id else []) + \
        [r[2] for r in evidence if r[2]] + [r[3] for r in evidence if r[3]]
    sub = neighbourhood(g, seeds, hops, max_nodes)
    cited = {(r[3], r[4], r[5]) for r in evidence if r[3]}
    slots = collections.defaultdict(set)
    for r in evidence:
        for ref in (r[2], r[3]):
            if ref and r[1] not in ("none", None):
                slots[ref].add(r[1])
    verdicts = {r[0]: {"role": r[1], "verdict": r[2], "reason": r[3]} for r in con.execute(
        "SELECT person_id, role_on_case, verdict, reason FROM role_record WHERE hypothesis_id = ?"
        " ORDER BY person_id, role_on_case", (hypothesis_id,))}
    present = {n["id"] for n in sub["nodes"]}
    for pid in verdicts:
        if pid not in present and pid in g.nodes:
            sub["nodes"].append(dict(_node_out(g, pid), depth=None, seed=False, hub=False))
    for node in sub["nodes"]:
        node["suspect"] = node["id"] == person
        if node["id"] in verdicts:
            node["verdict"] = verdicts[node["id"]]
        if node["id"] in slots:
            node["slots"] = sorted(slots[node["id"]])
    for e in sub["edges"]:
        e["evidence"] = (e["document_id"], e["field_label"], e["field_value"]) in cited
    sub.update(hypothesis={"id": hypothesis_id, "person_id": person, "act": act, "party": party,
                           "party_node": party_id})
    return sub


def _find_party(g: Graph, name: str) -> Optional[str]:
    key = norm_company(_strip_party(name))
    for nid, node in sorted(g.nodes.items()):
        if node["type"] in ("supplier", "customer", "payee") and norm_company(node["label"]) == key:
            return nid
    return None


# ---------------------------------------------------------------------------- API (engine/api.py routes)
def _api_error(status: int, message: str) -> Exception:
    from engine.api import ApiError   # imported here: engine.api loads this module lazily
    return ApiError(status, message)


def _int(query: Dict[str, List[str]], name: str, default: int, top: int) -> int:
    text = (query.get(name) or [""])[0].strip()
    if not text:
        return default
    try:
        value = int(text)
    except ValueError:
        raise _api_error(400, f"query parameter {name} must be an integer, got {text!r}") from None
    if value < 0:
        raise _api_error(400, f"query parameter {name} must be 0 or more")
    return min(value, top)


def api_graph(s: Any, con: sqlite3.Connection, query: Dict[str, List[str]]) -> Dict[str, Any]:
    """GET /api/kg?person=p-..|hypothesis=N|node=<id>[&hops=2&limit=300]; no parameter: counts and top collisions."""
    g = graph(con)
    hops = _int(query, "hops", int(CONFIG["default_hops"]), int(CONFIG["max_hops"]))
    limit = _int(query, "limit", int(CONFIG["default_max_nodes"]), int(CONFIG["max_nodes_cap"])) or 1
    person = (query.get("person") or [""])[0].strip()
    node = (query.get("node") or [""])[0].strip()
    hyp = (query.get("hypothesis") or [""])[0].strip()
    if hyp:
        try:
            return hypothesis_neighbourhood(con, g, int(hyp), hops, limit)
        except ValueError:
            raise _api_error(400, f"hypothesis id must be an integer, got {hyp!r}") from None
        except LookupError as exc:
            raise _api_error(404, str(exc)) from None
    seed = person or node
    if seed:
        if seed not in g.nodes:
            raise _api_error(404, f"no knowledge-graph node {seed!r}")
        sub = neighbourhood(g, [seed], hops, limit)
        sub["collisions"] = [_brief(c) for c in collisions(g, person=seed if g.is_staff(seed) else None,
                                                           limit=int(CONFIG["collision_limit"]))
                             if g.is_staff(seed) or c["key"]["id"] == seed]
        return sub
    return {"counts": g.counts(), "collisions": [_brief(c) for c in collisions(g, limit=5)],
            "usage": "/api/kg?person=<id>|hypothesis=<id>|node=<id>&hops=2&limit=300, /api/kg/collisions"}


def api_collisions(s: Any, con: sqlite3.Connection, query: Dict[str, List[str]]) -> Dict[str, Any]:
    """GET /api/kg/collisions[?person=p-..&limit=20&strength=doc]: collisions with paths and a drawable subgraph."""
    g = graph(con)
    limit = _int(query, "limit", int(CONFIG["collision_limit"]), 1000) or int(CONFIG["collision_limit"])
    person = (query.get("person") or [""])[0].strip() or None
    doc_only = (query.get("strength") or [""])[0].strip().lower() == "doc"
    found = collisions(g, person=person, limit=limit, include_inferred=not doc_only)
    node_ids: Dict[str, None] = {}
    edges: Dict[str, Dict[str, Any]] = {}
    for c in found:
        for side in ("staff", "counterparties"):
            for l in c[side]:
                for e in l["via"]:
                    node_ids.setdefault(e["src"])
                    node_ids.setdefault(e["dst"])
                    edges.setdefault(e["id"], dict(e, collision=True))
    return {"count": len(found), "collisions": found,
            "nodes": [_node_out(g, n) for n in node_ids], "edges": list(edges.values())}


def _brief(c: Dict[str, Any]) -> Dict[str, Any]:
    return {k: c[k] for k in ("key", "kind", "strength", "flags", "score", "staff_ids", "entries", "documents",
                              "summary")}


# ---------------------------------------------------------------------------- CLI
def report(g: Graph, top: int = 10) -> str:
    counts = g.counts()
    lines = [f"knowledge graph: {len(g.nodes)} nodes, {len(g.edges)} edges",
             "  nodes: " + ", ".join(f"{k} {v}" for k, v in counts["nodes"].items()),
             "  edges: " + ", ".join(f"{k} {v}" for k, v in counts["edges"].items()),
             "  edge sources: " + ", ".join(f"{k} {v}" for k, v in counts["edge_sources"].items())]
    found = collisions(g)
    lines.append(f"collisions: {len(found)} ({sum(c['strength'] == 'doc' for c in found)} from documents only)")
    for i, c in enumerate(found[:top], 1):
        flags = f" [{'; '.join(c['flags'])}]" if c["flags"] else ""
        lines.append(f"  {i:>2}. [{c['kind']}, {c['strength']}, score {c['score']}]{flags}")
        lines.append(f"      {c['summary']}")
        lines.append(f"      entries {', '.join(c['entries']) or '-'}; documents {', '.join(c['documents']) or '-'}")
    return "\n".join(lines)


def main(argv: Optional[Sequence[str]] = None) -> int:
    ap = argparse.ArgumentParser(description="Rebuild kg_node / kg_edge and print the top collisions.")
    ap.add_argument("dataset")
    ap.add_argument("--db", help="database file (default data/<dataset>/engine.sqlite)")
    ap.add_argument("--dry-run", action="store_true", help="compute and print, write nothing")
    ap.add_argument("--all-entries", action="store_true", help="every ledger entry, not only the anchored ones")
    ap.add_argument("--top", type=int, default=10)
    args = ap.parse_args(argv)
    path = args.db or str(db.db_path(args.dataset))
    try:
        con = sqlite3.connect(f"file:{path}?mode=ro", uri=True) if args.dry_run else sqlite3.connect(path)
        con.execute("SELECT 1 FROM entry LIMIT 1")
    except sqlite3.Error as exc:
        print(f"cannot open {path}: {exc}", file=sys.stderr)
        return 2
    try:
        g = compute(con, all_entries=args.all_entries) if args.dry_run else build(con, all_entries=args.all_entries)
    finally:
        con.close()
    print(report(g, args.top))
    print("(dry run: nothing written)" if args.dry_run else f"written to kg_node / kg_edge in {path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
