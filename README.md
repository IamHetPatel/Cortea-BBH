# ForensicPulse — Audit Clue Forensic Investigation Workbench

Built for the **Cortea "Audit Clue: Who Cooked the Books?"** challenge at Tech: Europe Hackathon Berlin 2026.

ForensicPulse is an end-to-end, high-precision forensic audit platform designed to investigate **1M+ row general ledgers** in milliseconds at **zero metered PBC cost**, surface automated **cross-document smoking guns**, protect auditors from **guilty-vs-innocent look-alike traps**, and walk judges interactively from **Conclusion → Source Document** in Presentation Mode.

---

## Key Capabilities

1. **17 Zero-Cost DuckDB Forensic Detectors (`backend/forensic_engine.py`)**
   - Scales effortlessly to 1M+ ledger lines (~1.08M rows rolled up & searched in milliseconds via DuckDB).
   - Automatically surfaces:
     - **Goods 3-Way Match Bypass + Rush Pay** (catches fictitious goods receipts without stores logs)
     - **Flat-Pay Hourly Ghost Employees** & **Role-Normalized Salary Outliers** (+3σ+)
     - **Unauthorized Self-Approved Entries Outside Active Delegations** (separates real overrides from delegated look-alikes!)
     - **Unvoided Tweaked Duplicate AP Invoices** (`R`, `-1`, `-A`, `/2` suffixes) & **Rush AP Payments**
     - **Expense Claim Threshold Structuring** (non-round claims clustered under `$500` / `$60` limits)
     - **Period-End Revenue Reversals / Dec Spikes**, **Expense Capitalization**, **Inventory Shrinkage**, **Unlisted Vendors**, **Split Purchases**, **Off-Schedule Payments**, and **Price Drift**.

2. **Cache-First Metered PBC Client (`backend/pbc_client.py`)**
   - Strict SQLite deduplication (`pbc_cache.db`) guarantees no `transaction_id` is ever billed twice.
   - Pre-flight cost preview (`POST /api/datasets/{ds}/pbc/preview`) shows exact `0u cached` vs `1u new` cost before spending a single unit.
   - Automatic recursive batch splitting on HTTP `422 too_broad`, `Idempotency-Key` headers, and resilient retries on `429`/`503`/network timeouts.

3. **Automated Cross-Document Smoking-Gun Engine (`backend/evidence_analyzer.py`)**
   - **Payroll Account Match**: Cross-references `payee_setup` `First payment: GJ-...` directly against the general ledger to expose wire payees or ghost employees paid into an employee's own payroll bank account.
   - **Employee Home Address Match & Hijacked Payee Address**: Compares `account_holder` / `payee_setup` addresses against `registry_extract` corporate addresses AND all cached `personnel_file` home addresses.
   - **Expense Receipt Overstatement**: Parses HTML, PDF, and OCR-scanned image receipts (`pymupdf` + `tesseract`), nets out no-receipt per-diem allowances, and flags inflated claims (while avoiding OCR false positives).
   - **Registry Ownership & Manual Payment Account Overrides**: Flags employees listed on company registry extracts or manually keying beneficiary accounts on payment runs.
   - **Guilty-vs-Innocent Look-Alike Trap Analyzer**: Warns auditors about disclosed related parties (`disclosures/all.csv`), active written delegations (`delegations/all.csv`), documented severance/rehire HR actions, and valid per-diem allowances.

4. **Interactive Full-Stack Workbench (`frontend/` + `backend/main.py`)**
   - **Triage & Leads Queue**: KPI strip, automated smoking-gun spotlight, monthly revenue vs AP chart, category filters, look-alike warnings, and one-click surgical inspection.
   - **Split-Pane Investigation Workbench**: Journal lines, DOA/delegation verification, trap checks, related entries, and inline **Original Source (HTML/PDF/Image)** vs **Parsed/OCR** document viewer.
   - **Interactive Entity Link Graph**: Pan/zoom SVG graph connecting People ↔ Bank Accounts ↔ Transactions ↔ PBC Documents, highlighting shared and smoking-gun links.
   - **1M-Row Ledger & Free Records Explorer**: Instant DuckDB search/pagination + browser for all policies, disclosures, delegations, authority matrix, access rights, covenants, and meeting minutes.
   - **Case Builder & Presentation Mode (Conclusion → Source)**: Staff picker, **Auto-Draft Forensic Reasoning**, live accusation submission/withdrawal, and a judge-ready executive walkthrough linking every verified conclusion directly back to its source records.

---

## Verified Practice Dataset Results (`Anron Manufacturing, Inc.`)

> **Full Forensic Methodology**: See [FORENSIC_PLAYBOOK.md](./FORENSIC_PLAYBOOK.md) for the complete step-by-step guide on how each fraud was discovered (0-cost SQL fingerprints, 1-unit PBC smoking-gun proofs, innocent look-alike traps, and Final-dataset strategy).

All 5 confirmed culprits rank in the **Top 12 of 110 zero-cost leads** and trigger **automated smoking guns**:

| # | Confirmed Culprit | Role | Scheme | Automated Smoking Gun |
|---|---|---|---|---|
| 1 | **Clara N. Merwell** (`p-00293`) | General ledger accountant | 5 self-approved mid-month wires (`$1,869.30`) outside delegation windows to *"Lorford Counsel"* | `payroll_account_match`: `ACCT-608757243969` `First payment GJ-2025-0002100` = Clara's payroll |
| 2 | **Callum E. Northwood** (`p-00019`) | Dept. manager, Production | Fraudulent supplier `bank_notice` changes + tweaked duplicate invoices (`Yarview`, `Vexford`) | `payee_address_mismatch`: `ACCT-785719231206` (`Maria A. Weswell`) ≠ supplier registered address |
| 3 | **Emil K. Merwood** (`p-00339`) | Dept. manager, Field service | 19 non-round inflated expense claims structured under `$500` second-approval threshold | `receipt_overstatement`: `GJ-2025-0010493` claimed `$499.20` vs `$395.63` receipt (`+$103.57`) |
| 4 | **Lucas K. Fairmore** (`p-00343`) | HR business partner | Created 2 flat-pay ghost employees (`Kenji W. Everford`, `Wei T. Cromwood`, `+4.7σ–4.98σ`) | `payroll_account_match`: `ACCT-779773792037` `First payment GJ-2025-0002062` = Lucas's payroll |
| 5 | **Nora S. Keston** (`p-00105`) | Dept. manager, Quality | Fictitious goods receipts (`Ostmark Actuators`, no stores log, 1–4d rush pay) to hijacked account | `employee_home_address_match`: `ACCT-606419815288` address = Nora's home (`2613 Station St`) |

---

## Quick Start

### 1. Run the Full-Stack Server (Backend + Built Frontend)
```bash
.venv/bin/uvicorn backend.main:app --host 127.0.0.1 --port 8000
```
Open **http://127.0.0.1:8000** in your browser.

### 2. Switching to the Final Dataset (Sunday 09:00)
1. Click **`Final`** in the top dataset switcher bar.
2. Click **`Download & Index FINAL Dataset`** (downloads free `ledger.csv.gz` & `records.zip`, indexes ~1M rows into DuckDB, and runs all 17 zero-cost detectors automatically).
3. Triage top-ranked leads, fetch surgical 1-unit PBCs, verify smoking guns, and submit/withdraw accusations directly from Case Builder.

### 3. Run End-to-End Tests & 1M-Row Benchmark
```bash
.venv/bin/python tests/test_e2e.py
```

### 4. Frontend Development Mode (Optional)
```bash
cd frontend && npm run dev
```
