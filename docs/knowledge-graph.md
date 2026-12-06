# Knowledge graph contract (engine ↔ KG)

This page is the contract between the knowledge graph (`engine/kg.py`) and the proof engine that reads it. Change both sides together.

## 1. The split

```mermaid
flowchart LR
    A["Engine: load + docparse<br/>fills entry, person, supplier,<br/>document, doc_field tables"] --> B["KG builder<br/>reads those tables,<br/>writes kg_node + kg_edge"]
    B --> C["Engine: detectors + slots<br/>query kg_edge for links"]
    C --> D["Engine API → UI"]
    B -. "graph view" .-> D
```

- **The engine parses everything once.** Ledger, records and every requested document already land in SQLite (`entry`, `person`, `supplier`, `customer`, `document`, `doc_field`). The KG builder reads these tables and never re-parses files.
- **The KG writes nodes and edges** into the same database file, `data/<dataset>/engine.sqlite`.
- **The engine reads edges** to find links, for example "this account is held by this employee", which fills the benefit slot S2.

## 2. Tables the KG fills

```
kg_node  id TEXT PRIMARY KEY,   -- the dataset's own id: p-00123, supplier-00040, ACCT-..., REG-..., GJ-..., doc-...
         type TEXT,             -- person | supplier | customer | payee | account | address | registry_entity | entry | document
         label TEXT,            -- display name
         attrs TEXT             -- JSON, optional

kg_edge  src TEXT, dst TEXT, type TEXT,
         source TEXT,           -- free | doc
         entry_number TEXT,     -- the entry this fact came from, if any
         document_id TEXT,      -- the document this fact came from, if any
         field_label TEXT,      -- the exact doc_field label, e.g. "Account holder"
         field_value TEXT       -- the exact value as written
```

## 3. Edge types the engine needs

| Edge | From → to | Comes from |
|---|---|---|
| prepared, approved | person → entry | ledger |
| requested, accepted_goods, released, counted | person → entry | purchase order, goods receipt, delivery note, count sheet |
| overrode_check, keyed_account, recorded_approval, changed_record | person → entry | voucher, payee setup, journal voucher, change history |
| onboarded | person → supplier | change history "Supplier onboarded by" |
| paid_to | entry → account | payment instruction, payslip, claim form, wire |
| remittance_account | supplier/customer → account | vendor or customer master |
| held_by | account → person/supplier/payee | account holder |
| lives_at, emergency_contact_at | person → address | personnel file |
| registered_at | supplier/payee/registry_entity → address | registry extract, vendor master |
| owns, directs | person-name → registry_entity | registry extract (name only: see rule 3) |
| declared_interest | person → supplier | disclosures register |
| delegated_to | person → person | delegations register |
| reports_to | person → person | staff directory |

## 4. Rules that protect against false accusations

1. **Every edge cites its row.** An edge with no `entry_number` or `document_id` (for document facts) or table (for free facts) is not used by the engine.
2. **Same normalisation everywhere.** Accounts: strip spaces and case. Addresses: lower case, collapse spaces, drop punctuation. Use one shared helper, not two.
3. **Never merge people on surname.** A registry owner links to a staff member only on an exact full-name match, and that link counts as "needs corroboration" until an address or account also matches.
4. **Ids stay raw.** Use the dataset's ids as written. The engine derives the person-id format from the staff directory at run time.
5. **No inferred edges without a flag.** If the KG infers something (fuzzy match, clustering), give it `source = 'inferred'`. The engine shows it but never lets it fill a slot.

## 5. What the engine gives back

`GET /api/hypotheses/{id}` and `GET /api/graph?hypothesis={id}` (see `engine-api.md`) return the evidence rows and node ids to highlight, so the graph view can colour the path from a person to the money.
