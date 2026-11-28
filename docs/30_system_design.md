# System design

Status: draft for the design review, Sat 28 Nov afternoon. Everything about the Cortea API is [Open] until the API reference is read; the shapes below are placeholders to be replaced in the "API contract" section.

## 1. Design principles

1. **Free data first.** Ledger + staff + supplier + customer are free. Squeeze everything out of them before the first request. Most of the detection score comes from here.
2. **Requests are the scarce resource.** Every request must be justified by a hypothesis it can confirm or refute. No "let's see what this is".
3. **No LLM in the loop that scores.** Detectors and scores are deterministic SQL and Python so they run on 1M rows in seconds and are explainable. LLMs read documents and write prose.
4. **Provenance everywhere.** Every finding = {scheme, person, transaction ids, document ids, rule that fired, numbers}. The UI only displays what the engine stored with citations.
5. **Human in the loop at the two costly actions:** sending a request and sending an accusation. The auditor clicks; the system recommends. This is also what Cortea's customers expect.
6. **Replayable.** Every API response is recorded to `fixtures/`. The whole run can be replayed offline for the video and the demo.

## 2. Architecture

```
                 free downloads (CSV/JSON)           Cortea API
                 ledger, staff, supplier,        requests / accusations /
                 customer, company                     leaderboard
                          |                                 ^
                          v                                 |
   +----------------- engine/ (Python, FastAPI) ---------------------------+
   |  ingest  ->  ClickHouse (ledger, masters, derived features)          |
   |  detectors (SQL + python)  ->  findings table                        |
   |  entity graph (networkx)   ->  person <-> vendor <-> account links   |
   |  scoring  ->  person_score, hypotheses                               |
   |  request_planner  ->  ranked transaction ids + expected gain         |
   |  cortea_client (--live guard, fixture recorder)                      |
   |  doc_reader (Gemini Hydrogen JSON + Decision 1 yes/no)  -> evidence  |
   |  evidence_store  ->  chains per hypothesis                            |
   |  accusation_gate + exoneration  ->  accusation drafts                |
   |  dossier_writer (Gemini Carbon/Neon)  ->  audit memo per person      |
   |  signoff (Vonage Verify v2)  ->  send accusation                     |
   +---------------------------------------------------------------------+
                          |  REST + SSE
                          v
   web/ (React + Vite + xyflow): board, dossier, evidence viewer,
   request queue, scoreboard, sign-off dialog
```

Monolith on purpose. One process, one repo, one `docker compose up`. SQLite for engine state (findings, hypotheses, evidence, requests, accusations); ClickHouse for the ledger and analytics.

## 3. Data model (engine state, SQLite via SQLModel)

```
Person        id, employee_no, name, role, dept, manager_id, approval_limit?, bank?, address?
Vendor        id, name, bank, address, contact, created_at, created_by?
Customer      same shape
Txn           id (Cortea id), date, posted_at, amount, currency, gl_account, cost_centre,
              counterparty_type, counterparty_id, created_by, approved_by, memo, doc_ref, payment_method
Finding       id, detector, scheme (A1..D2), person_id?, vendor_id?, txn_ids[], score, numbers(json), explain
Hypothesis    id, person_id, scheme, prior, posterior, status(open|confirmed|refuted|exonerated),
              required_evidence[] , finding_ids[]
Request       id, txn_id, hypothesis_ids[], expected_gain, status(planned|approved|sent|returned), sent_at
Document      id (Cortea doc id), request_id, txn_id, type, mime, path, extracted(json), checks(json)
Evidence      id, hypothesis_id, document_id?, txn_ids[], kind(ledger_pattern|doc_contradiction|identity_link),
              claim, supports(bool), weight
Accusation    id, person_id, employee_no, scheme, severity_amount, evidence_ids[], document_ids[],
              memo_md, status(draft|signed|sent|acked), sent_at, response(json)
```

ClickHouse tables: `ledger` (raw), `ledger_f` (derived features per row: is_round, is_weekend, hour, under_threshold_gap, dup_key, benford_digit, memo_class), `vendor_stats`, `person_stats` (materialised by SQL).

## 4. Pipeline stages

| Stage | Input | Output | Cost | Owner |
|---|---|---|---|---|
| S0 ingest | CSVs | ClickHouse + SQLite masters | free | Het |
| S1 features | ledger | `ledger_f` | free | Het |
| S2 detectors | `ledger_f`, masters | findings | free | Het + Luca |
| S3 entity graph | masters + findings | identity links (A1, B1) | free | Luca |
| S4 scoring | findings, links | person scores, hypotheses with priors | free | Het |
| S5 request plan | hypotheses | ranked txn ids with expected gain | free | Het |
| S6 request (human approves) | txn ids | documents | **counts** | auditor |
| S7 doc reading | documents | extracted fields + checks | Gemini $ | Dev |
| S8 evidence update | extracted vs ledger | evidence rows, posterior update, new hypotheses | free | Het |
| loop S5-S8 until stop rule | | | | |
| S9 exoneration + gate | hypotheses | accusation drafts | free | Het |
| S10 dossier | drafts | audit memo markdown | Gemini $ | Dev (template) |
| S11 sign-off + send | drafts | accusation sent | **irreversible?** [Open] | auditor |

## 5. Detectors (S2): first five, then the rest

Build in this order (A1, A3, D2, C2 first: those are the schemes Cortea planted in their previous case, see playbook §G); each is a SQL query returning (txn_ids, person, vendor, score, numbers). Playbook refs in `20_fraud_playbook.md`.

1. **identity_link** (A1/B1): fuzzy join vendor.bank, address, phone, email, contact name vs staff. Exact on bank account, normalised on address, token-set on names. Highest precision signal we have.
2. **threshold_split** (A3): infer approval limits from amount histogram cliffs per approver; find vendor+approver groups with ≥2 invoices within 7 days each within 10% under the limit.
3. **dup_payment** (A4): same vendor, same amount (±0.5%), invoice number edit distance ≤1 or same, within 60 days.
4. **vendor_bank_change** (A5): if master data has history; else, payments to a vendor where doc_ref bank ≠ master bank (needs documents, so becomes a hypothesis instead).
5. **approver_concentration** (A2, E): per vendor, share of amount approved by top approver; per approver, share of their volume with one vendor; self-approval.
6. **expense_pattern** (A6): per claimant, round amounts, under-threshold, weekend, monthly duplicates.
7. **ghost_employee** (A7): payroll to staff with no other activity, shared bank, pay after end date.
8. **manual_journal** (D1): manual/suspense accounts, out-of-hours, period-end, reversed next period.
9. **benford_person** / **benford_vendor** (E): chi-square on first digits, n ≥ 300.
10. **seq_invoice_numbers** (E): vendor invoice numbers to us consecutive → shell.
11. **cutoff_spike** (C2): revenue in last 3 days of period vs reversals in next 5.

Each detector also emits its **innocent-twin test** result when it can be computed from free data (e.g. dup_payment: "a reversal exists" → downgrade).

## 6. Scoring and hypotheses (S4)

- Person score = sum over findings of `weight[detector] * normalised score`, capped per detector so one noisy detector cannot dominate. Weights hand-set from the playbook, calibrated on the practice case (`50_eval_plan.md`).
- Each (person, scheme) pair with a finding becomes a **Hypothesis** with a prior from the score. A hypothesis carries `required_evidence`: the minimal chain for that scheme from the playbook (e.g. A1: identity_link + invoice_generic + bank_payee_match).
- Posterior updates are simple: each evidence row has a likelihood ratio (hand-set per kind, e.g. bank payee = employee account: ×50; generic invoice template: ×3; refuted: ×0.1). Multiply, normalise. Transparent enough to explain on stage.

## 7. Request planner (S5): see `31_request_policy.md`.

## 8. Document reader (S7)

- `gemini-4-hydrogen`, JSON schema output, `resolution: high` on image/PDF parts. Schema per document type: invoice, receipt, bank_statement, contract, other. Fields: counterparty, amount, date, bank account/IBAN, invoice number, line items, approver/signature present, address, VAT id, template quality.
- `gemini-decision-1` for calibrated yes/no checks at near-zero cost: "signs of tampering?", "is this a generic template?", "does the itemisation match the memo?", "is a signature present?". Up to 1,000 questions per call, 150 to 250 ms, calibrated confidence. Use the confidences as evidence weights.
- Escalate to `gemini-4-neon` when Hydrogen's output fails validation or tampering confidence is in the 0.4 to 0.6 band.
- Every extraction stored with the raw model output. Diff vs ledger row → evidence rows (amount mismatch, payee mismatch, date mismatch, counterparty mismatch, missing document).
- Documents are untrusted input. Never put document text into a prompt that has tool access. Extraction prompts are read-only.

## 9. Accusation gate and dossier: see `32_evidence_and_accusations.md`.

## 10. API surface (engine → web)

```
GET  /api/persons                      cards: score, open hypotheses, status
GET  /api/persons/{id}                 dossier: findings, hypotheses, evidence, documents
GET  /api/graph                        nodes + edges for the board (money flows, identity links)
GET  /api/requests/plan?n=10           ranked candidates with expected gain and reason
POST /api/requests                     approve + send (requires --live), returns documents
GET  /api/documents/{id}               file + extraction + checks
GET  /api/accusations/drafts
POST /api/accusations/{id}/signoff     Vonage start
POST /api/accusations/{id}/send        Vonage check + send to Cortea
GET  /api/scoreboard                   requests used, hypotheses by status, practice-case metrics
GET  /api/events (SSE)                 live updates for the board
```

## 11. API contract with Cortea [Open: fill from the API reference]

```
auth:            ?
GET  /ledger?    free download, format?
POST /requests   body: {transaction_ids: [...]}  → documents: [{id, txn_id, type, url|bytes}]  ?
POST /accuse     body: {name, employee_number, documents: [...], severity?, note?}  ?
GET  /leaderboard
```

## 12. Tech choices [Decision]

- Python 3.11, FastAPI, SQLModel/SQLite, ClickHouse via `clickhouse-connect` (Docker) or `chdb` embedded if Docker is a hassle. Decide at scaffold time; both count as ClickHouse.
- `google-genai` ≥ 3.2 (Interactions API), pydantic schemas.
- `networkx` + `rapidfuzz` for entity resolution.
- React + Vite + TypeScript, `@xyflow/react` for the board, Tailwind. No Next.js: no SSR needed, faster build.
- `vonage` + `vonage-verify` for sign-off.
- Aikido GitHub app on the public repo.

## 13. Risks and mitigations

| Risk | Mitigation |
|---|---|
| API shape differs from assumptions | `cortea_client` is the only module that knows the API; everything else uses our `Txn`/`Document` types |
| 1M rows slow in pandas | all detectors in ClickHouse SQL; pandas only on result sets |
| Gemini rate limits on Sunday | batch documents, cache by doc id, Decision 1 for cheap checks, pre-warm keys from two accounts |
| Main case has different schema | ingest has a column-mapping config; profile script run first |
| Wrong accusation | gate + exoneration + human sign-off; precision over recall |
| Requests wasted on practice case counting | ask Batch 1 Q2 before any practice request; use the worked examples' documents if provided |
