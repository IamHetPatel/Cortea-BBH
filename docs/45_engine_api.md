# Engine API: for the frontend

A small JSON API over the engine database. Read-only apart from one POST that asks for reasoning text. It never calls the Cortea API and never spends a unit.

## Start it

```
python3 -m engine.api practice --port 8800
```

- Base URL: `http://127.0.0.1:8800/api`. The dataset (`practice` or `final`) is fixed when the server starts.
- `python3 -m engine.api practice --check` prints the counts and exits. `--verbose` logs every request.
- CORS: any page served from `localhost`, `127.0.0.1` or `::1` (any port) may call it. Other origins get no CORS header.
- Needs `data/<dataset>/engine.sqlite`, made by `python3 -m engine.load <dataset>` and `python3 -m engine.docparse <dataset>`.

## How a screen uses it

```mermaid
flowchart LR
    A[Board] -->|GET /summary, /hypotheses| B[Ranked list]
    B -->|click a row| C[GET /hypotheses/id]
    C -->|case picture| D[GET /graph?hypothesis=id]
    C -->|click an evidence row| E[GET /entries/n and /documents/id]
    E -->|show the file| F[GET /documents/id/raw]
    B -->|what to request next| G[GET /plan]
```

## Endpoints

| Method and path | Returns |
|---|---|
| `GET /api/health` | `{ok, dataset}` |
| `GET /api/summary` | Counts: entries, persons, documents held, units spent, hypotheses by status |
| `GET /api/hypotheses?status=&limit=` | Hypotheses ranked by score, highest first. `status` is one or more of `open`, `accusable`, `vetoed`, `accused`, `dropped`, comma separated; any other value is a 400. `limit` defaults to 50 |
| `GET /api/hypotheses/{id}` | One hypothesis in full: every evidence row and what it counted, which rows fill each slot, vetoes, role records |
| `GET /api/persons/{id}` | Directory row, manager, role and approval limit, their hypotheses, entry counts by type (prepared, approved, about them) |
| `GET /api/entries/{entry_number}` | The entry, its lines, the documents held for it, its linked invoice or payments, evidence rows that cite it |
| `GET /api/documents/{id}` | Document row and every parsed field |
| `GET /api/documents/{id}/raw` | The file itself, with its content type |
| `GET /api/plan?n=` | The planner's next `n` proposed requests (501 until `engine.planner` exists) |
| `GET /api/graph?hypothesis={id}` | Nodes and edges of one case |
| `POST /api/hypotheses/{id}/reasoning?draft=` | Accusation reasoning text for one accusable hypothesis, built from its evidence rows (no network). 409 when the hypothesis is not accusable; add `draft=1` to get a text marked `DRAFT, NOT ACCUSABLE` instead. No body needed |

### UI contract (`/engine/{dataset}/...`, `engine/ui_api.py`)

Served by the same process, shaped as `web/src/api/types.ts` (docs/ui_contract.md). The dataset in the path must be the one the server was started with.

| Method and path | Returns |
|---|---|
| `GET /engine/{ds}/command-center` | `CommandCenterSnapshot`: ledger summary, usage, engine people (a case with provenance, or a role-record clearance), next planned request, activity; plus `counterpartyLeads` (party:* placeholders, never accusable) |
| `GET /engine/{ds}/people` | `PeopleDirectorySnapshot`: every person with ledger counts, co-actors and the engine status of their lead case |
| `GET /engine/{ds}/people/{id}` | `PersonDossierSnapshot`: signals (one per evidence row, with entry numbers and/or document ids), held documents with cited fields, why-not-them (role records first), `cases` (slots, vetoes, exposure), offline `reasoningDraft`, the person's planned requests |
| `GET /engine/{ds}/ledger?filter=&source=&q=&offset=&limit=` | `LedgerQueryResult`, paged server-side (500 rows by default) |
| `GET /engine/{ds}/entries/{entry}` | One entry, every held document for it with all parsed fields (cited ones flagged), the evidence rows that cite it |
| `GET /engine/{ds}/documents/{id}/raw` | PDFs and images for the browser viewer (no CSP sandbox); other types keep `sandbox` |
| `GET /engine/{ds}/request-plan`, `GET /engine/{ds}/usage` | Planner rows as queue items; usage (held + requested entries, Cortea's free `GET /usage` only under `--live`, cached 30 s) |
| `POST /engine/{ds}/pbc` | **403 unless `--live`.** Body `{transaction_ids}` (at most 3), header `Idempotency-Key` required; held or already-requested entries are skipped; each new entry goes through `cortea_client.pbc` (its own per-entry Idempotency-Key), is logged in `request_log`, then documents are parsed and detectors rerun (`planner._refresh`, `record_misses`) |
| `POST /engine/{ds}/accuse` | **403 unless `--live`.** Body `{hypothesis_id, confirm: true}`; 409 unless the replayed status is `accusable`. Payload = person name, employee number, cited entries (max 100), held cited documents (max 20), `llm.write_reasoning` text; logged with the response in `ui_accusation_log`; the hypothesis is marked `accused` on a 2xx |

Exposure (severity) of a case = sum of `entry.amount` over the distinct entries its evidence cites, including entries listed after `| entries:` in free-lead notes; veto rows and `request_found_nothing` rows are left out. Severity: high from 50,000, medium from 10,000 (`SEVERITY_BY_EXPOSURE`). An invoice and its payment both count.

## Things to know

- **Errors** always look like `{"error": "message"}`. Status 400 is a bad parameter, 404 not found, 405 wrong method, 409 the database is not ready to score or the hypothesis is not accusable (reasoning), 501 a module is not built yet, 500 a bug.
- **Score and slots are computed on every call**, never stored. `score_db` orders the list; `probability` is the same number as a 0 to 1 value. Neither decides an accusation.
- **`slots`** are the five proof slots S1 to S5. A hypothesis is `accusable` only when all five are true and there is no veto. `next_empty_slot` is what the next request should fill.
- **`status`** is what to show. It equals `stored_status` when a human has marked the case `accused` or `dropped`, otherwise `computed_status`.
- **Evidence rows:** `weight_db` is the row's own weight, `counted_db` is what it added after the caps, and `cap_reason` says why they differ (or why a slot claim was ignored). `slot` is the slot the row claims; `fills_slot` is the slot it actually fills, or null.
- **`units_spent`** counts entries we hold documents for or have asked for (`entry_document` ∪ `request_log`). Requests made straight through `cortea_client` write no `request_log` row, so the log alone undercounts. It is our own count: teammates' requests on the same dataset are not in it. Cortea's metered number comes from `GET /usage` under `--live`. `documents_extracted_by_model` counts PDFs and images read by Gemini; `documents_parsed` counts HTML/CSV only.
- **Raw documents are untrusted.** The server sends them with `Content-Security-Policy: sandbox`. Show HTML in `<iframe sandbox>`.
- **Hypothesis ids are not stable.** They change when derived evidence is rebuilt (`python3 -m engine.evidence <dataset> --reset`). Look ids up through `/hypotheses`; never hard-code them. The examples below use id 1 for Mercombe × Lormont Planning; after the 28 Nov rebuild that hypothesis is id 34.
- **Graph:** node `type` is `person`, `party`, `entry` or `document`. Node `id` is `type:ref`; `ref` is the id to use in the other endpoints. The suspect has `suspect: true`; other people carry their role-record `verdict`.

## Example responses

Captured from the running server on the practice data, lists trimmed to 2 items. Practice has no hypotheses until the detectors run, so the hypothesis and graph examples come from a scratch copy of the database seeded with the worked example of `33_engine_confidence.md` section 7 (real document fields). Ids and scores will differ on the real run.

### `GET /api/health`

Status 200

```json
{
  "ok": true,
  "dataset": "practice"
}
```


### `GET /api/summary`

Status 200

```json
{
  "dataset": "practice",
  "entries": 45165,
  "persons": 350,
  "documents_held": 161,
  "documents_parsed": 150,
  "entries_with_documents": 20,
  "units_spent": 0,
  "hypotheses": {
    "total": 1,
    "by_status": {
      "open": 1
    }
  },
  "prior_db": -17.58
}
```


### `GET /api/hypotheses?status=open&limit=5`

Status 200

```json
{
  "total": 1,
  "matched": 1,
  "hypotheses": [
    {
      "id": 1,
      "person": {
        "id": "p-00197",
        "name": "Kofi D. Mercombe",
        "title": "Finance manager"
      },
      "act": "wire",
      "party": "Lormont Planning",
      "score_db": -1.58,
      "probability": 0.4098,
      "slots": {
        "S1": true,
        "S2": false,
        "S3": false,
        "S4": false,
        "S5": true
      },
      "vetoes": 0,
      "status": "open",
      "computed_status": "open",
      "stored_status": "open",
      "next_empty_slot": "S2",
      "rank": 1
    }
  ]
}
```


### `GET /api/hypotheses/1`

Status 200

```json
{
  "id": 1,
  "person": {
    "id": "p-00197",
    "name": "Kofi D. Mercombe",
    "title": "Finance manager"
  },
  "act": "wire",
  "party": "Lormont Planning",
  "score_db": -1.58,
  "probability": 0.4098,
  "slots": {
    "S1": true,
    "S2": false,
    "S3": false,
    "S4": false,
    "S5": true
  },
  "vetoes": 0,
  "status": "open",
  "computed_status": "open",
  "stored_status": "open",
  "next_empty_slot": "S2",
  "prior_db": -17.58,
  "evidence": [
    {
      "id": 1,
      "kind": "self_approved_non_supplier_wire",
      "weight_db": 7.0,
      "counted_db": 7.0,
      "cap_reason": null,
      "slot": "none",
      "fills_slot": null,
      "group_key": "free:wires:Lormont Planning",
      "entry_number": null,
      "document_id": null,
      "field_label": null,
      "field_value": null,
      "source": "free",
      "note": "self-approved wires to a payee not on the supplier list",
      "created_at": "2026-11-28 18:59:11"
    },
    {
      "id": 2,
      "kind": "approval_override_self",
      "weight_db": 7.0,
      "counted_db": 7.0,
      "cap_reason": null,
      "slot": "S1",
      "fills_slot": "S1",
      "group_key": "doc:GJ-2025-0001475:self_approval",
      "entry_number": "GJ-2025-0001475",
      "document_id": "doc-eb5c0415e877633b242e",
      "field_label": "Approval recorded by",
      "field_value": "Kofi D. Mercombe (p-00197)",
      "source": "doc",
      "note": null,
      "created_at": "2026-11-28 18:59:11"
    }
  ],
  "slot_evidence": {
    "S1": [
      2,
      3
    ],
    "S2": [],
    "S3": [],
    "S4": [],
    "S5": [
      6
    ]
  },
  "veto_evidence": [],
  "role_records": [
    {
      "person": {
        "id": "p-00209",
        "name": "Jordan G. Thornbrook",
        "title": "Financial controller"
      },
      "role_on_case": "correspondent",
      "verdict": "did_their_job",
      "reason": "named only in correspondence"
    }
  ]
}
```


### `GET /api/persons/p-00197`

Status 200

```json
{
  "person": {
    "person_id": "p-00197",
    "employee_no": "269308",
    "name": "Kofi D. Mercombe",
    "title": "Finance manager",
    "department": "Finance",
    "site": "Head office",
    "manager_id": "p-00209",
    "role": "fin_mgr"
  },
  "manager": {
    "id": "p-00209",
    "name": "Jordan G. Thornbrook",
    "title": "Financial controller"
  },
  "role": {
    "role": "fin_mgr",
    "title": "Finance manager",
    "approval_limit": 50000.0,
    "scope": "own function"
  },
  "hypotheses": [
    {
      "id": 1,
      "person": {
        "id": "p-00197",
        "name": "Kofi D. Mercombe",
        "title": "Finance manager"
      },
      "act": "wire",
      "party": "Lormont Planning",
      "score_db": -1.58,
      "probability": 0.4098,
      "slots": {
        "S1": true,
        "S2": false,
        "S3": false,
        "S4": false,
        "S5": true
      },
      "vetoes": 0,
      "status": "open",
      "computed_status": "open",
      "stored_status": "open",
      "next_empty_slot": "S2",
      "rank": 1
    }
  ],
  "role_records": [],
  "entries": {
    "prepared": [
      {
        "memo_kind": "wire",
        "entries": 162,
        "amount": 2721086.23
      },
      {
        "memo_kind": "accrual",
        "entries": 38,
        "amount": 297084.27
      }
    ],
    "approved": [
      {
        "memo_kind": "ap_invoice",
        "entries": 732,
        "amount": 20725087.15
      },
      {
        "memo_kind": "accrual_reversal",
        "entries": 555,
        "amount": 5197394.51
      }
    ],
    "about": [
      {
        "memo_kind": "payroll",
        "entries": 13,
        "amount": 150297.68
      },
      {
        "memo_kind": "expense_claim",
        "entries": 3,
        "amount": 613.12
      }
    ]
  }
}
```


### `GET /api/entries/GJ-2025-0004550`

Status 200

```json
{
  "entry": {
    "entry_number": "GJ-2025-0004550",
    "posting_date": "2025-02-17",
    "source": "Accounts Payable",
    "document_number": "INV-926068-A",
    "memo": "Torwick Power Systems Inc inv INV-926068-A",
    "amount": 18369.73,
    "preparer_id": "p-00169",
    "approver_id": "p-00197",
    "party_kind": "supplier",
    "party_name": "Torwick Power Systems Inc",
    "party_id": "supplier-00055",
    "ref": "INV-926068-A",
    "employee_no": null,
    "employee_id": null,
    "memo_kind": "ap_invoice"
  },
  "preparer": {
    "id": "p-00169",
    "name": "Mei P. Hartson",
    "title": "Accounts payable specialist"
  },
  "approver": {
    "id": "p-00197",
    "name": "Kofi D. Mercombe",
    "title": "Finance manager"
  },
  "employee": null,
  "lines": [
    {
      "line_id": "JEL-00010995",
      "account": "INVENTORY 001 Inventory",
      "debit": 18369.73,
      "credit": null
    },
    {
      "line_id": "JEL-00010996",
      "account": "AP 001 Accounts payable",
      "debit": null,
      "credit": 18369.73
    }
  ],
  "documents": [
    {
      "document_id": "doc-d4b16d69930ed9c10d18",
      "kind": "account_holder",
      "filename": "account_holder-ACCT-846910958294.html",
      "content_type": "text/html",
      "parsed": 1
    },
    {
      "document_id": "doc-cf1941ec19efe1099470",
      "kind": "ap_voucher",
      "filename": "ap_voucher-4550.html",
      "content_type": "text/html",
      "parsed": 1
    }
  ],
  "payments": [
    {
      "entry_number": "GJ-2025-0008079",
      "posting_date": "2025-03-20",
      "source": "Cash Disbursements",
      "memo_kind": "ap_payment",
      "amount": 18369.73,
      "party_name": "Torwick Power Systems Inc",
      "preparer_id": "p-00159",
      "approver_id": "p-00236",
      "lag_days": 31
    }
  ],
  "invoices": [],
  "requested": null,
  "evidence": []
}
```


### `GET /api/documents/doc-eb5c0415e877633b242e`

Status 200

```json
{
  "document": {
    "document_id": "doc-eb5c0415e877633b242e",
    "kind": "journal_voucher",
    "filename": "journal_voucher-1475.csv",
    "content_type": "text/csv",
    "content_sha": "d805e4dd21e511fe0c75109db2486db1cb7fb08b0feed0018a701e6c1f370322",
    "parsed": 1,
    "raw_url": "/api/documents/doc-eb5c0415e877633b242e/raw"
  },
  "entries": [
    "GJ-2025-0001475"
  ],
  "fields": [
    {
      "id": 31037,
      "section": "",
      "row_index": null,
      "label": "Record",
      "value": "Journal voucher",
      "person_id": null
    },
    {
      "id": 31038,
      "section": "",
      "row_index": null,
      "label": "Source",
      "value": "Anron Manufacturing, Inc.",
      "person_id": null
    }
  ]
}
```


### `GET /api/documents/doc-eb5c0415e877633b242e/raw`

Status 200, `Content-Type: text/csv`, `Content-Security-Policy: sandbox`, 554 bytes. First bytes:

```
Record,Journal voucher
Source,"Anron Manufacturing, Inc."
Voucher,JV-000198
Posting date,2025-01-21
Journal entry,GJ-2025-0001475
Journal type,payment
Pur
```


### `GET /api/plan?n=3`

Status 501

```json
{
  "error": "engine.planner is not available on this server (No module named 'engine.planner'); this endpoint works once engine.planner.plan exists"
}
```


### `GET /api/graph?hypothesis=1`

Status 200

```json
{
  "hypothesis": 1,
  "nodes": [
    {
      "id": "person:p-00197",
      "type": "person",
      "label": "Kofi D. Mercombe",
      "ref": "p-00197",
      "suspect": true
    },
    {
      "id": "party:Lormont Planning",
      "type": "party",
      "label": "Lormont Planning",
      "ref": "Lormont Planning"
    }
  ],
  "edges": [
    {
      "from": "person:p-00197",
      "to": "party:Lormont Planning",
      "label": "wire"
    },
    {
      "from": "person:p-00209",
      "to": "person:p-00197",
      "label": "correspondent: did_their_job"
    }
  ]
}
```


### `POST /api/hypotheses/1/reasoning`

Status 409 (hypothesis 1 is not accusable)

```json
{
  "error": "hypothesis 1 is open, not accusable: no accusation text (next empty slot: S2); add ?draft=1 for a draft that is not an accusation"
}
```

### `POST /api/hypotheses/1/reasoning?draft=1`

Status 200 (text shortened)

```json
{
  "hypothesis_id": 1,
  "draft": true,
  "reasoning": "DRAFT, NOT ACCUSABLE (status open; unfilled: S2). Kofi D. Mercombe (p-00197) is held responsible for irregular wire activity involving Lormont Planning.\nWho acted: rare actor - entry GJ-2025-0001475, document doc-7a7d62dbd6cf93e778d0 - ..."
}
```


### `GET /api/hypotheses/999`

Status 404

```json
{
  "error": "no hypothesis 999"
}
```
