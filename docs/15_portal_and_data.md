# Portal, API and data: the official facts

Source: https://audit-clue.exe.xyz (Cortea's official "Audit Clue" portal), its `/datasets`, `/api`, `/docs` pages and `/openapi.json` (v0.1.0), read 28 Nov ~14:40. Practice data downloaded and profiled the same hour. Everything here is **[Fact]** unless labelled. This file supersedes any guess elsewhere in `docs/`.

## 1. How the weekend runs

| Stage | When | Company | People to find | Feedback | Counts? |
|---|---|---|---|---|---|
| Practice | Saturday | Anron Manufacturing, Inc., FY2025 | **6**, "they did not all act together" | `correct` true/false **immediately**, plus `entries_matched` of `entries_cited` | **No** ("Practice does not count") |
| Final | **Sun 09:00 to 14:00** | "A much larger company and **a different problem**". ~1M ledger lines | **20** | `correct` always null; results **after the event** | Yes |
| Live demo | Sunday afternoon | Final case | | Judges watch the tool **make real requests** and walk from conclusion back to records | Yes |

Judging, per the portal: judges score the **live demo on the Final case**, together with the **Final accusations** and the **metered units**.
- **Who:** name the responsible people and cite the ledger entries and documents that tie them to it. **You do not have to name the scheme or say how much it cost.** Accusing someone the records do not support counts against you.
- **Efficiency:** fewer metered units on the Final. Asking for the same transaction twice is charged twice.
- **Tool:** a working product a person can follow from conclusion to source, with an original idea behind it.
- Practice brief also says: "Be ready to show which records tie each person to it" **and "be ready to show why the people around them are not to blame."**
- "Not every oddity is fraud. Expect **honest mistakes, unusual but legitimate transactions and missing paperwork** next to the real thing."

## 2. What is free and what is metered

| What | How | Cost |
|---|---|---|
| General ledger (all lines, one CSV.gz) | `GET /api/{dataset}/downloads/ledger`, no token | free |
| Company records zip (org manual, staff, suppliers, customers, policies, authority matrix, access rights, delegations, disclosures, financing, board papers, `index.csv`) | `GET /api/{dataset}/downloads/records`, no token | free |
| Documents behind ledger entries | `POST /api/{dataset}/pbc` with Entry numbers | **1 unit per transaction ID, every time** |
| Downloading a granted document | `GET /api/{dataset}/documents/{document_id}` | free (bytes tracked, not metered) |
| Accusations | `POST /api/{dataset}/accuse` | not metered |
| Usage | `GET /api/{dataset}/usage` | free |

A PBC response returns "the entry's own paperwork **and the records of the people and companies involved in it**". In the worked example that meant: purchase order, supplier invoice, goods receipt + stores log, **company registry extract** of the supplier, **supplier master record**, **disclosures register** extract for the requester, and **correspondence**.

## 3. API contract

Base URL `https://audit-clue.exe.xyz`. Header `Authorization: Bearer $TOKEN`. One token per team, from `/join` (`POST /api/teams/register {"team_name": ...}`), **shown once, valid 48 hours, only while signup is open.** Dataset in the path: `practice` or `final`.

```
POST /api/{dataset}/pbc            body {"transaction_ids": ["GJ-2025-0000123", ...]}   header Idempotency-Key (optional, 1-128 ASCII)
  200 Ready {request_id, dataset, dataset_version, status:"ready",
             resolved_scope{transaction_ids, sources:[]},
             documents[{document_id, filename, content_type, bytes, sha256, download_path}],
             unavailable[{reference, status: partial|unavailable|poor_quality, reason}],
             usage{requests, unique_transaction_ids, bytes_downloaded, transaction_units, metered_units, ...},
             metered{transaction_units, question_documents:0}}
  422 UNKNOWN_TRANSACTION | CLARIFICATION_REQUIRED reason=too_broad (>50 docs; costs nothing) | reason=no_evidence (nothing held)
  429 (Retry-After) | 503 (retry with same Idempotency-Key) | 409 duplicate/payload conflict/active lease

GET  /api/{dataset}/documents/{document_id}     the file (PDF, image, HTML or CSV); X-Content-SHA256 header

POST /api/{dataset}/accuse
  body {name (2-120, full name as in records, required),
        employee_id (employee number OR ledger person ID like p-00159; send it),
        transaction_ids (1-100 Entry numbers, required),
        document_ids (1-20 document_ids received in THIS dataset, required),
        reasoning (50-4000 chars plain text, required; may name files from the zip by path)}
  Practice: {correct, entries_matched, entries_cited, found, culprits, wrong}; no cap; cannot be withdrawn; wrong ones counted "test names included".
  Final: correct=null; each accusation stands until withdrawn; max 200.
  422 TRANSACTIONS_REQUIRED | UNKNOWN_TRANSACTION | DOCUMENTS_NOT_HELD | REASONING_REQUIRED  (costs no try)
  Resending the identical accusation changes nothing and costs nothing.
GET    /api/{dataset}/accuse                      list standing accusations
DELETE /api/final/accuse/{accusation_id}          withdraw (Final only)
GET    /api/{dataset}/usage                       metered_units = what we are ranked on (public leaderboard)
```

Correct means: **the person is responsible AND at least one cited entry is part of what they did.**

Limits: 60 requests/minute per team across both datasets, including rejected ones; 4 concurrent; ≤100 IDs and ≤50 documents per request. "Three IDs always fit; ten often do not." First download of a document can take seconds. Without an Idempotency-Key, every POST is a new metered request. "Only requests that returned documents count" toward usage.

Rules of conduct: not a security challenge; do not probe the service or other teams' tokens.

## 4. Practice data profile (Anron Manufacturing, FY2025; the ledger runs Jan 2025 to Jan 2026)

**Ledger:** 107,930 lines, 45,165 entries (Entry number `GJ-2025-#######`), 18 columns, 2.5 MB gz / 25 MB raw. 13 months, Jan 2025 to Jan 2026, about 7.3k to 9.3k lines a month. Opening balances are entry GJ-2025-0000001.

| Column | Notes |
|---|---|
| Entry number | **the transaction ID for PBC and accusations** |
| Line, Line ID, Parent line ID | Line ID `JEL-########`, not used by the API |
| Posting date | `MM/DD/YYYY`, **date only, no time** → no after-hours detector |
| Source | Sales 7.5k entries, Accounts Payable 7.3k, Cash Disbursements 7.3k, Cash Receipts 7.1k, Inventory 6.5k, Payroll 4.2k, General 2.2k, Expense Claims 2.1k, Bank 0.8k, Treasury 58, Property 57 |
| Document number | prefixes: INV, PAYSLIP, PAYREF, RCPT, DN, EC, SI, BANK, WIRE, CN, SC, RCF, "Not applicable - internal journal" |
| Memo | **counterparty lives here** ("AP pymt - Dorway Bearings LLC inv INV-194077"); must be parsed |
| Account | 40 accounts, `CODE 001 Name` |
| Debit, Credit | amounts, one side filled |
| Preparer, Preparer ID | 313 preparers incl. `SYSTEM`; ID `p-#####` filled on 40k lines |
| Approver, Approver ID | **only 22 approvers**, filled on 32k lines |
| Status, Company, Company code | constant |

**Company records zip (88 files):** `index.csv` (path, kind, subject ids, title), staff directory (350 people: Person ID, Employee no, Name, Title, Department, Site, Manager), supplier list (250: ID, Name, Category, City), customer list (666: ID, Name, City), **authority matrix (role, approval limit, scope)**, **access rights (role → rights such as "edit payment bank details", "override duplicate check", "release payment runs")**, **delegations register (who stood in for whom, when)**, **disclosures register (declared outside interests, with supplier IDs)**, chart of accounts, item master, opening receivables/payables, policies (DOA, expenses, payments, procurement, revenue) as PDF and HTML, organisation manual, board minutes and resolutions, loans, covenants, leases, rent schedules, property titles, insurance, share register, tax filings, trial balances.

**Not in free data:** staff or supplier bank accounts, addresses, owners. Identity links (supplier owned by employee, shared bank) come **only from requested documents** (registry extract, supplier master record, bank details).

CSV format note: every records CSV except `index.csv` starts with a preamble of varying length (3 to 11 lines) (`Record,…`, `Source,…`, `Number,…`, optional `Filter`, `Page`, `Further pages`), a blank line, then the header row. Files use CRLF line endings, so split on `\r?\n`. The loader reads from the first blank line on.

**Free leads verified in practice (leads, not verdicts):** supplier invoice refs come in six formats (INV-, SI-, IN, A, plain digits, YYYY-), and each payment memo repeats the exact ref, so invoices pair with payments on (supplier, full ref). 36 invoices were entered a second time with an altered ref (`-1`, `/2`, `-A`, `R`, `CR-`) and both copies were paid: 10 suppliers, 200,310.12 in total. 30 AP entries are "Void duplicate entry" or "Correction of keying error" reversals, the planted honest twins. Employees appear in memos only as employee numbers (payroll, expense claims, sales rep), all matching the staff directory.

## 5. Cortea's own pattern list (from `/docs`)

Worked example: **supplier owned by an employee** (Exemplar Manufacturing, a different company). Ledger signal: supplier paid in 5 days on 30-day terms, both entries keyed by an AP clerk. Proof of who: the **department manager** requested the PO, accepted the goods herself with no stores-log entry, is the registry's only member of the supplier, brought the supplier in, declared no interest, and pushed for quick payment in correspondence. **Innocent look-alike:** a machine operator with a declared supplier interest. **Trap:** the AP clerk whose name is on the ledger lines because entering invoices is the job.

Other patterns listed: invoice paid twice (sometimes to a different account); expense claims above the receipt or the same receipt twice; supplier nobody can find (no real address, or bank details matching an employee); ghost employee (no manager, no time records, shared bank account); purchases split under an approval limit; prices drifting up for one supplier with the same approver; sales booked in the wrong period; stock or assets quietly disappearing (write-offs, scrapping, "lost" items); stock counted but not there; costs recorded as assets; sales that aren't real (customer funded by the company); "in some of these nobody takes money: the books are made to look better, usually to reach a target". Honest mistakes: a voided duplicate, a late invoice, an account typo; check whether it was caught and reversed. "Other kinds exist and are not listed here."

## 6. What this changes (summary; details in each doc)

1. **The person on the ledger line is often the trap.** Preparers and approvers do their jobs. The culprit is often the one who requested, received, onboarded or owns, which only documents show.
2. **Severity and scheme names are not required.** The gate is about the right person with at least one correct entry and real documents.
3. **Practice is a free oracle.** Unlimited accusations with instant feedback and entry-level hit counts, and practice units do not count. Use it to learn what documents each entry type returns and to calibrate the gate.
4. **The first request touching a supplier or person is the expensive-to-skip one**, because it brings the master record, registry extract and disclosures for everyone involved. Later requests about the same party mostly add only the entry's own paperwork.
5. **Many documents are HTML or CSV.** Parse them directly; use Gemini only for PDFs and images.
6. **Always send an Idempotency-Key and cache every response.** A retry without one is charged again.
7. **The demo makes real requests on the Final.** Budget a few units for it.
8. **Final is a different problem.** Detectors must be general; nothing tuned to Anron carries over.
