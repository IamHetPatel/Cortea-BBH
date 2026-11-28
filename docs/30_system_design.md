# System design

Status: draft for the design review, Sat 28 Nov afternoon. API and data facts come from `15_portal_and_data.md` (official portal, read 14:40).

## 1. Design principles

1. **Free data first.** The ledger and the records zip (staff, suppliers, customers, authority matrix, access rights, delegations, disclosures, policies, board papers) are free. Squeeze everything out of them before the first request. Most of the detection score comes from here.
2. **Requests are the scarce resource.** Every request must be justified by a hypothesis it can confirm or refute. No "let's see what this is".
3. **No LLM in the loop that scores.** Detectors and scores are deterministic SQL and Python so they run on 1M rows in seconds and are explainable. LLMs read documents and write prose.
4. **Provenance everywhere.** Every finding = {scheme, person, transaction ids, document ids, rule that fired, numbers}. The UI only displays what the engine stored with citations.
5. **Human in the loop at the two costly actions:** sending a request and sending an accusation. The auditor clicks; the system recommends. This is also what Cortea's customers expect.
6. **Replayable.** Every API response is recorded to `fixtures/`. The whole run can be replayed offline for the video and the demo.

## 2. Architecture

```
                 free: ledger + records zip           Cortea API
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
Vendor        id, name, category, city (free); owner, bank, address, onboarded_by (only from requested documents)
Customer      same shape
Entry         entry_number (GJ-2025-#######, the API id), posting_date, source, document_number, memo,
              counterparty_name (parsed from memo), counterparty_id (matched to supplier/customer list),
              preparer_id, approver_id, amount (sum of debits), accounts[]
Line          line_id, entry_number, line, account, debit, credit
Role          role, title, approval_limit, scope, rights[] (authority matrix + access rights)
Delegation    from_id, to_id, valid_from, valid_to, scope
Disclosure    person_id, supplier_id, filed_on, nature
Finding       id, detector, scheme (A1..D2), person_id?, vendor_id?, txn_ids[], score, numbers(json), explain
Hypothesis    id, person_id, scheme, prior, posterior, status(open|confirmed|refuted|exonerated),
              required_evidence[] , finding_ids[]
Request       id, txn_id, hypothesis_ids[], expected_gain, status(planned|approved|sent|returned), sent_at
Document      document_id, request_id, entry_numbers[], filename, content_type, sha256, path, kind (po|invoice|goods_receipt|registry|supplier_master|disclosure|correspondence|bank|payslip|other), extracted(json), checks(json)
Unavailable   request_id, reference, status (partial|unavailable|poor_quality), reason
Evidence      id, hypothesis_id, document_id?, txn_ids[], kind(ledger_pattern|doc_contradiction|identity_link),
              claim, supports(bool), weight
Accusation    id, accusation_id (from API), person_id, employee_id, entry_numbers[], evidence_ids[], document_ids[],
              memo_md, status(draft|signed|sent|acked), sent_at, response(json)
```

ClickHouse tables: `ledger` (raw lines), `entries` (one row per Entry number), `entries_f` (derived: counterparty, is_round, is_weekend, under_limit_gap vs approver role limit, dup_key, invoice_number parsed from memo, pay_lag_days for invoice-to-payment pairs on (supplier, full ref), benford_digit), `vendor_stats`, `person_stats`. Practice is 108k lines and fits in memory; the Final is ~1M lines, where ClickHouse earns its place.

## 4. Pipeline stages

| Stage | Input | Output | Cost | Owner |
|---|---|---|---|---|
| S0 ingest | ledger CSV.gz + records zip (records CSVs use CRLF and a preamble of varying length: read from the first blank line; `index.csv` has none) | ClickHouse + SQLite masters | free | Luca |
| S1 features | ledger | `entries_f` | free | Het |
| S2 detectors | `entries_f`, masters | findings | free | Het + Luca |
| S3 relationship graph | entries + masters | edges: prepared, approved, counterparty, employee named in memo, invoice paid by, delivery for, reports to, has role, delegated to, declared interest. Identity links (owns, onboarded, received goods) are added at S8 from documents | free | Luca |
| S4 scoring | findings, links | person scores, hypotheses with priors | free | Het |
| S5 request plan | hypotheses | ranked txn ids with expected gain | free | Het |
| S6 request (human approves) | txn ids | documents | **counts** | auditor |
| S7 doc reading | documents | extracted fields + checks | Gemini $ | Dev |
| S8 evidence update | extracted vs ledger | evidence rows, posterior update, new hypotheses | free | Het |
| loop S5-S8 until stop rule | | | | |
| S9 exoneration + gate | hypotheses | accusation drafts | free | Het |
| S10 dossier | drafts | audit memo markdown | Gemini $ | Dev (template) |
| S11 sign-off + send | drafts | accusation sent | not metered; Final can be withdrawn, practice cannot | auditor |

## 5. Detectors (S2): first five, then the rest

Build the first five in this order: dup_payment, fast_payment, threshold_split, approver_concentration with authority breaches, expense_pattern. They cover Cortea's own pattern list and need only free data. Each is a SQL query returning (txn_ids, person, vendor, score, numbers). Playbook refs in `20_fraud_playbook.md`.

1. **fast_payment** (A1, from Cortea's worked example): pair each AP invoice with its payment on (supplier name, full invoice ref) parsed from both memos; supplier refs come in six formats (INV-, SI-, IN, A, plain digits, YYYY-), and prior-year invoices are in `opening_items/all.csv`; flag suppliers paid far faster than their peers or their usual lag. Free, and points at suppliers worth one request.
   **identity_link** (A1/B1) moves to S8: it runs on requested documents (registry extract, supplier master record, correspondence) because free data has no banks, addresses or owners. Exact on names and person IDs, token-set on names.
2. **threshold_split** (A3): approval limits from the authority matrix by approver role (histogram cliffs as a cross-check); find vendor+approver groups with ≥2 entries within 7 days each within 10% under the limit.
3. **dup_payment** (A4): AP entries with the same supplier and amount whose invoice refs match after stripping a suffix or prefix (`-1`, `/2`, `-A`, `R`, `CR-`), where both copies were paid. Drop pairs cancelled by a "Void duplicate entry" or "Correction of keying error" entry. Practice check: 36 such invoices across 10 suppliers, 200,310.12 paid twice; the 30 void or correction entries are the planted honest twins. An edit-distance rule misses all 36.
4. **vendor_bank_change** (A5): if master data has history; else, payments to a vendor where doc_ref bank ≠ master bank (needs documents, so becomes a hypothesis instead).
5. **approver_concentration and authority breaches** (A2, E): per vendor, share approved by the top approver; self-approval (preparer_id = approver_id); amount above the approver's role limit without a covering delegation.
6. **expense_pattern** (A6): per claimant, round amounts, under-threshold, weekend, monthly duplicates.
7. **ghost_employee** (A7): payroll to staff with no other activity, shared bank, pay after end date.
8. **manual_journal** (D1, D3): Source = General, round, period-end and quarter-end, reversed next period, moving accounts that feed covenant ratios.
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

- **HTML and CSV documents are parsed directly** (BeautifulSoup, csv). No LLM, no cost, exact. In the worked example 4 of 8 proving documents were HTML or CSV.
- PDFs and images: `gemini-4-hydrogen`, JSON schema output, `resolution: high` on image/PDF parts. Schema per document kind: purchase order, invoice, goods receipt, registry extract, supplier master, bank statement, payslip, expense receipt, correspondence, other. Fields: counterparty, amount, date, bank account/IBAN, invoice number, line items, approver/signature present, address, VAT id, template quality.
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

## 11. API contract with Cortea

The full contract is in `15_portal_and_data.md` §3. Rules for `engine/cortea_client.py`, the only module that talks to the API:
- Token from `.env` (`CORTEA_TOKEN`); base URL `https://audit-clue.exe.xyz`; dataset is a parameter (`practice` | `final`).
- `--live` flag required for `pbc` and `accuse`; otherwise serve from `fixtures/`.
- Every POST gets an Idempotency-Key = sha256(dataset + sorted IDs), so a retry is free. Across runs the persistent cache is the protection: never send an ID we already hold.
- Before requesting an ID, check the cache. Never send an ID twice. Log units after every call from the returned `usage`.
- Batch at most 3 IDs per request ("three always fit"); on `too_broad` split and retry (no cost).
- Honour 429 Retry-After; retry 503 with the same key; max 4 in flight, 60 per minute.
- Download every granted document once, verify `X-Content-SHA256`, store under `fixtures/{dataset}/docs/{document_id}`.
- Accusations: validate locally (name, employee_id, 1 to 100 entries, 1 to 20 held documents, 50 to 4000 characters of reasoning) before sending.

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
| Final layout differs from practice | `cortea_client` and the loader are the only modules that know formats; column mapping is config |
| 1M rows slow in pandas | all detectors in ClickHouse SQL; pandas only on result sets |
| Gemini rate limits on Sunday | batch documents, cache by doc id, Decision 1 for cheap checks, pre-warm keys from two accounts |
| Main case has different schema | ingest has a column-mapping config; profile script run first |
| Wrong accusation | gate + exoneration + human sign-off; precision over recall |
| Paying twice for the same ID | cache check before every request, Idempotency-Key on every POST |
| Token lost (shown once) | store it in `.env` and the team password manager at signup |
