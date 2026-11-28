"""Cross-PBC Entity Graph (DuckDB + NetworkX) and 0-unit post-PBC collision detector."""

from __future__ import annotations

import json
import re
from typing import Any

import networkx as nx

from tickmark.parsers.dates import (
    ACCT_RE,
    PERSON_ID_RE,
    REG_RE,
    SUPPLIER_ID_RE,
    normalize_name,
)
from tickmark.storage.duckdb_store import DuckDBStore


def init_graph_tables(db: DuckDBStore) -> None:
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS graph_nodes (
          node_id VARCHAR PRIMARY KEY,
          node_type VARCHAR,
          label VARCHAR,
          source VARCHAR,
          attrs_json VARCHAR
        )
        """
    )
    db.execute(
        """
        CREATE TABLE IF NOT EXISTS graph_edges (
          src_id VARCHAR,
          dst_id VARCHAR,
          edge_type VARCHAR,
          doc_id VARCHAR,
          entry_number VARCHAR,
          attrs_json VARCHAR
        )
        """
    )


def seed_graph_from_records(db: DuckDBStore) -> int:
    """Seed graph nodes/edges from free records.zip tables (staff, suppliers, customers, disclosures, delegations)."""
    db.execute("DROP TABLE IF EXISTS graph_nodes")
    db.execute("DROP TABLE IF EXISTS graph_edges")
    init_graph_tables(db)

    db.execute(
        """
        INSERT INTO graph_nodes
        SELECT person_id, 'person', name, 'records:staff-directory',
               json_object('employee_no', employee_no, 'name_norm', name_norm, 'title', title, 'role', role, 'dept', department)
        FROM staff_directory
        """
    )
    db.execute(
        """
        INSERT INTO graph_nodes
        SELECT supplier_id, 'supplier', name, 'records:supplier-list',
               json_object('name_norm', name_norm, 'category', category, 'city', city)
        FROM suppliers
        """
    )
    db.execute(
        """
        INSERT INTO graph_nodes
        SELECT customer_id, 'customer', name, 'records:customer-list',
               json_object('name_norm', name_norm, 'city', city)
        FROM customers
        """
    )
    # Disclosures edges
    db.execute(
        """
        INSERT INTO graph_edges
        SELECT
          person_id,
          COALESCE(supplier_id, 'disc:' || lower(nature)),
          'DISCLOSED',
          'records:disclosures/all.csv',
          NULL,
          json_object('filed_on', strftime(filed_on, '%Y-%m-%d'), 'nature', nature)
        FROM disclosures
        WHERE person_id IS NOT NULL
        """
    )
    # Delegations edges
    db.execute(
        """
        INSERT INTO graph_edges
        SELECT
          from_person_id,
          to_person_id,
          'DELEGATED_TO',
          'records:delegations/all.csv',
          NULL,
          json_object('valid_from', strftime(valid_from, '%Y-%m-%d'), 'valid_to', strftime(valid_to, '%Y-%m-%d'), 'scope', scope)
        FROM delegations
        WHERE from_person_id IS NOT NULL AND to_person_id IS NOT NULL
        """
    )
    cnt = db.fetchone_dict("SELECT COUNT(*) AS n FROM graph_nodes")
    return int(cnt["n"]) if cnt else 0


def _upsert_node(db: DuckDBStore, node_id: str, node_type: str, label: str, source: str, attrs: dict[str, Any] | None = None) -> None:
    db.execute(
        """
        INSERT INTO graph_nodes VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(node_id) DO NOTHING
        """,
        [node_id, node_type, label, source, json.dumps(attrs or {})],
    )


def _add_edge(
    db: DuckDBStore,
    src_id: str,
    dst_id: str,
    edge_type: str,
    doc_id: str,
    entry_number: str | None = None,
    attrs: dict[str, Any] | None = None,
) -> None:
    db.execute(
        "INSERT INTO graph_edges VALUES (?, ?, ?, ?, ?, ?)",
        [src_id, dst_id, edge_type, doc_id, entry_number, json.dumps(attrs or {})],
    )


def ingest_pbc_doc_into_graph(
    db: DuckDBStore,
    *,
    doc_id: str,
    doc_type: str,
    parsed: dict[str, Any],
    plain_text: str,
    entry_number: str | None = None,
) -> list[dict[str, Any]]:
    """Extract entities/relationships from a parsed PBC doc into DuckDB graph and run 0u collision checks."""
    init_graph_tables(db)
    _upsert_node(db, doc_id, "document", parsed.get("title") or doc_id, f"pbc:{doc_type}")

    # 1. Generic bank accounts & registry numbers mentioned anywhere
    accts = sorted(set(ACCT_RE.findall(plain_text)))
    regs = sorted(set(REG_RE.findall(plain_text)))
    sup_ids = sorted(set(SUPPLIER_ID_RE.findall(plain_text)))
    pers_ids = sorted(set(PERSON_ID_RE.findall(plain_text)))

    for a in accts:
        _upsert_node(db, a, "bank_acct", a, f"pbc:{doc_id}")
    for rg in regs:
        _upsert_node(db, rg, "registry", rg, f"pbc:{doc_id}")

    # 2. Structured HTML extraction by WeasyPrint template class
    cells = parsed.get("cells") or {}
    kv_dict = {k.lower(): v for k, v in (parsed.get("kv_pairs") or [])}

    # Purchase Order (`t-purchase_order`)
    if doc_type == "t-purchase_order":
        sup = cells.get("Supplier ID") or (sup_ids[0] if sup_ids else None)
        req = cells.get("Requested by", "")
        m_p = PERSON_ID_RE.search(req)
        if m_p and sup:
            _add_edge(db, m_p.group(1), sup, "REQUESTED_PO", doc_id, entry_number, {"raw": req})

    # Goods Receipt & Stores Log (`t-acceptance_record`)
    elif doc_type == "t-acceptance_record":
        acc_by = cells.get("Accepted by", "")
        m_p = PERSON_ID_RE.search(acc_by)
        sup_name = cells.get("Supplier", "")
        sup_target = sup_ids[0] if sup_ids else f"name:{normalize_name(sup_name)}"
        if m_p:
            _add_edge(
                db,
                m_p.group(1),
                sup_target,
                "ACCEPTED_GRN",
                doc_id,
                entry_number,
                {"stores_empty": bool(parsed.get("has_empty_sentinel"))},
            )

    # Company Registry Extract (`t-registry_extract`) — external registries omit p-NNNNN!
    elif doc_type == "t-registry_extract":
        entity_name = kv_dict.get("entity", "")
        reg_no = regs[0] if regs else f"reg:{normalize_name(entity_name)}"
        reg_addr = kv_dict.get("registered address", "")
        # Resolve entity to supplier/customer if possible
        ent_norm = normalize_name(entity_name)
        sup_match = db.fetchone_dict("SELECT supplier_id FROM suppliers WHERE name_norm = ?", [ent_norm])
        cust_match = db.fetchone_dict("SELECT customer_id FROM customers WHERE name_norm = ?", [ent_norm])
        ent_node = (
            sup_match["supplier_id"]
            if sup_match
            else (cust_match["customer_id"] if cust_match else f"entity:{ent_norm}")
        )
        _upsert_node(db, ent_node, "supplier" if sup_match else ("customer" if cust_match else "external_entity"), entity_name, f"pbc:{doc_id}")
        _add_edge(db, ent_node, reg_no, "REGISTERED_AS", doc_id, entry_number)
        if reg_addr:
            addr_node = f"addr:{normalize_name(reg_addr)}"
            _upsert_node(db, addr_node, "address", reg_addr, f"pbc:{doc_id}")
            _add_edge(db, ent_node, addr_node, "HAS_ADDRESS", doc_id, entry_number)

        # Link Members / Managers / Officers by normalized full name -> staff_directory (with duplicate-name guard!)
        for tbl in parsed.get("tables") or []:
            sec = (tbl.get("section") or "").lower()
            if any(k in sec for k in ("member", "owner", "shareholder", "manager", "officer", "director")):
                for r in tbl.get("rows") or []:
                    person_name = r.get("Name", "").strip()
                    if not person_name:
                        continue
                    pnorm = normalize_name(person_name)
                    staff_matches = db.fetchall_dicts(
                        "SELECT person_id, name FROM staff_directory WHERE name_norm = ?", [pnorm]
                    )
                    ambiguous = len(staff_matches) > 1
                    if staff_matches:
                        for sm in staff_matches:
                            _add_edge(
                                db,
                                sm["person_id"],
                                ent_node,
                                "OWNS_OR_MANAGES",
                                doc_id,
                                entry_number,
                                {
                                    "section": tbl.get("section"),
                                    "details": r,
                                    "ambiguous_name_match": ambiguous,
                                },
                            )
                    else:
                        ext_p = f"extperson:{pnorm}"
                        _upsert_node(db, ext_p, "external_person", person_name, f"pbc:{doc_id}")
                        _add_edge(db, ext_p, ent_node, "OWNS_OR_MANAGES", doc_id, entry_number, {"details": r})

    # Email Thread (`t-email_thread`)
    elif doc_type == "t-email_thread":
        for msg in parsed.get("messages") or []:
            f_ids = PERSON_ID_RE.findall(msg.get("from", ""))
            t_ids = PERSON_ID_RE.findall(msg.get("to", ""))
            for fp in f_ids:
                for tp in t_ids:
                    _add_edge(
                        db,
                        fp,
                        tp,
                        "EMAILED",
                        doc_id,
                        entry_number,
                        {"sent": msg.get("sent"), "subject": msg.get("subject")},
                    )

    # Personnel file / Payslip / Claim form / Account holder — link ONLY the actual holder/employee (never Manager/Approver!)
    elif doc_type in ("t-personnel_file", "t-payslip", "t-generic", "t-system_export", "t-payment_confirmation"):
        owner_pid = (
            cells.get("Person ID")
            or (PERSON_ID_RE.search(cells.get("Employee", "")).group(1) if PERSON_ID_RE.search(cells.get("Employee", "")) else None)
            or (PERSON_ID_RE.search(cells.get("Claimant", "")).group(1) if PERSON_ID_RE.search(cells.get("Claimant", "")) else None)
        )
        acct_holder_name = cells.get("Account holder") or kv_dict.get("account holder") or cells.get("Beneficiary name")
        acct_val = (
            cells.get("Payroll account")
            or cells.get("Reimbursed to account")
            or cells.get("Paid to account")
            or cells.get("Beneficiary account")
            or cells.get("Account")
            or kv_dict.get("account")
            or (accts[0] if len(accts) == 1 else None)
        )
        if acct_val and acct_val.startswith("ACCT-"):
            _upsert_node(db, acct_val, "bank_acct", acct_val, f"pbc:{doc_id}")
            if owner_pid and owner_pid.startswith("p-"):
                _add_edge(db, owner_pid, acct_val, "PAID_TO_ACCT", doc_id, entry_number)
            elif acct_holder_name:
                hnorm = normalize_name(acct_holder_name)
                sm = db.fetchone_dict("SELECT person_id FROM staff_directory WHERE name_norm = ?", [hnorm])
                supm = db.fetchone_dict("SELECT supplier_id FROM suppliers WHERE name_norm = ?", [hnorm])
                if sm:
                    _add_edge(db, sm["person_id"], acct_val, "PAID_TO_ACCT", doc_id, entry_number)
                elif supm:
                    _add_edge(db, supm["supplier_id"], acct_val, "REMITS_TO", doc_id, entry_number)
                else:
                    ext = f"holder:{hnorm}"
                    _upsert_node(db, ext, "account_holder", acct_holder_name, f"pbc:{doc_id}")
                    _add_edge(db, ext, acct_val, "OWNS_BANK_ACCT", doc_id, entry_number)

    # 3. CSV PBC records (supplier master, employee HR/payroll record, bank details, disclosures)
    if doc_type == "csv" and isinstance(parsed.get("rows"), list):
        for r in parsed["rows"]:
            sup_id = r.get("Supplier ID") or (sup_ids[0] if sup_ids else None)
            remit = r.get("Remittance account") or r.get("Bank account") or r.get("Account")
            onboarded_by = r.get("Onboarded by", "")
            reg_no = r.get("Registry no")
            addr = r.get("Registered address")
            emp_id = r.get("Person ID") or (PERSON_ID_RE.search(r.get("Employee", "")).group(1) if PERSON_ID_RE.search(r.get("Employee", "")) else None)

            if sup_id and remit and remit.startswith("ACCT-"):
                _upsert_node(db, remit, "bank_acct", remit, f"pbc:{doc_id}")
                _add_edge(db, sup_id, remit, "REMITS_TO", doc_id, entry_number)
            if emp_id and remit and remit.startswith("ACCT-"):
                _upsert_node(db, remit, "bank_acct", remit, f"pbc:{doc_id}")
                _add_edge(db, emp_id, remit, "PAID_TO_ACCT", doc_id, entry_number)
            if sup_id and onboarded_by:
                m_ob = PERSON_ID_RE.search(onboarded_by)
                if m_ob:
                    _add_edge(db, m_ob.group(1), sup_id, "ONBOARDED_SUPPLIER", doc_id, entry_number, {"onboarded_on": r.get("Onboarded on")})
            if sup_id and reg_no and reg_no.startswith("REG"):
                _upsert_node(db, reg_no, "registry", reg_no, f"pbc:{doc_id}")
                _add_edge(db, sup_id, reg_no, "REGISTERED_AS", doc_id, entry_number)
            if sup_id and addr and addr != "-":
                addr_node = f"addr:{normalize_name(addr)}"
                _upsert_node(db, addr_node, "address", addr, f"pbc:{doc_id}")
                _add_edge(db, sup_id, addr_node, "HAS_ADDRESS", doc_id, entry_number)

    return detect_graph_collisions(db)


def detect_graph_collisions(db: DuckDBStore) -> list[dict[str, Any]]:
    """Run 0-unit cross-entity graph collision queries immediately after every PBC ingest."""
    init_graph_tables(db)
    collisions: list[dict[str, Any]] = []

    # 1. Shared bank accounts across distinct entities (e.g. employee <-> supplier, or 2+ employees)
    acct_hits = db.fetchall_dicts(
        """
        SELECT
          dst_id AS bank_acct,
          list(DISTINCT src_id) AS linked_entities,
          list(DISTINCT doc_id) AS docs
        FROM graph_edges
        WHERE edge_type IN ('REMITS_TO', 'PAID_TO_ACCT', 'MENTIONED_WITH_ACCT')
        GROUP BY dst_id
        HAVING COUNT(DISTINCT src_id) >= 2
        """
    )
    for h in acct_hits:
        collisions.append(
            {
                "collision_type": "SHARED_BANK_ACCOUNT",
                "key": h["bank_acct"],
                "entities": list(h["linked_entities"]),
                "docs": list(h["docs"]),
                "severity": "CRITICAL",
            }
        )

    # 2. Employee owns/manages a supplier/entity without timely disclosure
    own_hits = db.fetchall_dicts(
        """
        SELECT
          e.src_id AS person_id,
          e.dst_id AS entity_id,
          e.doc_id,
          e.attrs_json,
          EXISTS(
            SELECT 1 FROM timely_disclosed_entities td
            WHERE td.person_id = e.src_id AND td.entity_id = e.dst_id AND td.is_timely
          ) AS is_timely_disclosed
        FROM graph_edges e
        WHERE e.edge_type = 'OWNS_OR_MANAGES' AND e.src_id LIKE 'p-%'
        """
    )
    for h in own_hits:
        if not h["is_timely_disclosed"]:
            collisions.append(
                {
                    "collision_type": "UNDISCLOSED_EMPLOYEE_OWNERSHIP",
                    "key": f"{h['person_id']}->{h['entity_id']}",
                    "entities": [h["person_id"], h["entity_id"]],
                    "docs": [h["doc_id"]],
                    "attrs": json.loads(h["attrs_json"] or "{}"),
                    "severity": "CRITICAL",
                }
            )

    # 3. Shared registered address across distinct entities
    addr_hits = db.fetchall_dicts(
        """
        SELECT
          dst_id AS addr_node,
          list(DISTINCT src_id) AS linked_entities,
          list(DISTINCT doc_id) AS docs
        FROM graph_edges
        WHERE edge_type = 'HAS_ADDRESS'
        GROUP BY dst_id
        HAVING COUNT(DISTINCT src_id) >= 2
        """
    )
    for h in addr_hits:
        collisions.append(
            {
                "collision_type": "SHARED_ADDRESS",
                "key": h["addr_node"],
                "entities": list(h["linked_entities"]),
                "docs": list(h["docs"]),
                "severity": "HIGH",
            }
        )

    return collisions


def build_networkx_graph(db: DuckDBStore) -> nx.MultiDiGraph:
    """Materialize in-memory NetworkX MultiDiGraph for multi-hop path queries."""
    init_graph_tables(db)
    g = nx.MultiDiGraph()
    for n in db.fetchall_dicts("SELECT * FROM graph_nodes"):
        g.add_node(n["node_id"], node_type=n["node_type"], label=n["label"], source=n["source"])
    for e in db.fetchall_dicts("SELECT * FROM graph_edges"):
        g.add_edge(
            e["src_id"],
            e["dst_id"],
            edge_type=e["edge_type"],
            doc_id=e["doc_id"],
            entry_number=e["entry_number"],
        )
    return g
