# ForensicPulse — Forensic Investigation Playbook & Fraud Detection Methodology

This document explains **exactly how we discovered and proved each fraud** in the Cortea *Audit Clue* Practice dataset (`Anron Manufacturing, Inc.`, 107,930 ledger lines / 45,165 entries) — including our **research framework**, the **0-cost SQL ledger fingerprints**, the **1-unit PBC smoking-gun proofs**, the **innocent look-alike traps** we uncovered, and how the exact same playbook generalizes to the unseen **1M-row Final dataset**.

---

## 1. The Core Research Pattern (How We Hunt Frauds Without Wasting PBC Units)

Every investigation follows a strict **4-Stage Funnel** designed around two constraints of *Audit Clue*:
1. **Metered efficiency**: Every `transaction_id` sent to `POST /api/{dataset}/pbc` costs 1 unit. The general ledger (`ledger.csv.gz`) and company records (`records.zip`) are **100% free**.
2. **False-accusation penalty**: Sloppy control overrides, disclosed related parties, and normal business edge cases exist deliberately as **innocent look-alikes**.

### Stage 0 — Map the "Capability Universe" from Free Company Records (0 Units)
Before touching the ledger, we parse the free reference files in `records/` into DuckDB tables:
- **`access_rights/all.csv`**: Defines the **exact universe of possible fraud mechanisms** in the ERP! Every fraudster must abuse one or more system rights (e.g. `set journal approval outside workflow`, `file supplier bank notice`, `create employee record`, `accept goods and services`, `submit expense claims`, `release billing hold`, `edit payment bank details`, `edit payroll bank details`).
- **`authority_matrix/all.csv` & `delegations/all.csv`**: Defines exact dollar limits per title and dated temporary delegations (e.g. month-end close windows, vacation coverage).
- **`disclosures/all.csv`**: Lists formally declared related-party suppliers — **critical** to avoid false positives on innocent disclosed vendors.
- **`policy/POL-*.html`**: Defines exact quantitative thresholds (e.g., `POL-EXP`: `$60` receipt threshold & `$500` second-approval limit; `POL-PROC`: `$25,000` 3-way match / approval threshold; `POL-PAY`: Tue/Thu payment runs & 30-day terms; `POL-DOA`: self-approval rules; `POL-REV`: shipment/cutoff & contract rules).

### Stage 1 — Zero-Cost Statistical & Structural Triage in DuckDB (0 Units)
We run **17 vectorized DuckDB SQL detectors** (`backend/forensic_engine.py`, <1s on 100K–1M rows) to rank anomalous clusters rather than individual random lines. We look for **structural breaks** where a single person or counterparty breaks the statistical invariant of their peer group.

### Stage 2 — Surgical 1-Unit PBC Pull (1 Unit per Cluster!)
We **never** bulk-fetch 10 transactions for a lead. We pick the **single highest-signal transaction** (`recommended_pbc_ids[0]`) because a single 1-unit PBC bundle returns 8–16 linked documents covering the entire trail:
- `entry_change_history-*.csv` (who created/modified/overrode the record and when)
- `entry_correspondence-*.html` (internal emails!)
- `payee_setup-ACCT-*.html` & `account_holder-ACCT-*.html` (**where the money actually went!**)
- `vendor_master-*.csv`, `vendor_change_history-*.csv`, `registry_extract-*.pdf` (corporate identity & registered address)
- `claim_form-*.html` + `expense_receipt-*` or `goods_receipt-*.html` + `purchase_order-*.html` + `payment_instruction-*.html` + `personnel_file-*.html`

### Stage 3 — The Golden Rule: Prove Personal Financial Gain (Not Just a Control Failure!)
Our biggest breakthrough came from analyzing our two early false accusations (`Leslie K. Dunman` and `Mei P. Hartson`):
> **A control violation alone is NOT fraud. Every true culprit has a provable personal financial gain trail.**

We therefore require at least one **automated cross-document smoking gun** (`backend/evidence_analyzer.py`) before filing an accusation:

| Smoking Gun Code | Cross-Document Mechanism | What It Proves |
|---|---|---|
| `payroll_account_match` | `payee_setup-ACCT-*.html` → `First payment: GJ-...` joined back to DuckDB `entries` (`source = 'Payroll'`) | A supplier/wire/ghost bank account is literally an employee's **own payroll bank account**! |
| `employee_home_address_match` | `account_holder` / `payee_setup` address compared against all cached `personnel_file-p-*.html` `Home address` fields | A vendor's remittance account is registered to an employee's **personal home address**! |
| `payee_address_mismatch` | `account_holder` / `payee_setup` address ≠ `registry_extract` `Registered address` (or `Set up from: payee setup form` on an AP vendor) | Vendor payments were **hijacked/diverted** to an individual or shell account! |
| `receipt_overstatement` | `claim_form` `Total claimed` (minus documented no-receipt per-diem allowances) > sum of parsed `expense_receipt-*` totals | Claimant **fabricated/inflated** expense reimbursement amounts! |
| `employee_owns_entity` | `staff.name` appears inside `registry_extract-*` shareholders/directors (and NOT in `disclosures/all.csv`) | Undisclosed **employee-owned shell vendor**! |
| `manual_payment_account_override` | `payment_instruction-*.html` shows `Beneficiary account keyed manually by != None recorded` | AP specialist manually altered a payment-run bank account! |

---

## 2. Case-by-Case Breakdown: How Each Fraud Was Found & Proved

All 5 confirmed Practice culprits rank in the **Top 12 out of 110 zero-cost leads** in `ForensicEngine` and trigger **automated smoking guns** in `EvidenceAnalyzer`.

---

### Case 1 — Unauthorized Self-Approved Wire Diversion ("Lorford Counsel")
- **Culprit**: **Clara N. Merwell** (`p-00293`, employee `#286351`, General ledger accountant)
- **Abused Access Rights**: `post manual journals`, `set journal approval outside workflow`
- **Confirmed Entries (5/5)**: `GJ-2025-0003082`, `GJ-2025-0006346`, `GJ-2025-0009923`, `GJ-2025-0020852`, `GJ-2025-0033390` (`$1,869.30` total)

#### Step 1: Zero-Cost Ledger Fingerprint (`_detect_doa_and_delegation_violations`)
1. We queried all ledger entries where `preparer_id = approver_id` (self-approvals).
2. Three finance staff self-approved entries (`Kofi D. Mercombe`, `Cyrus C. Halworth`, `Clara N. Merwell`).
3. **The breakthrough join**: Joining against `delegations/all.csv` (`posting_date BETWEEN valid_from AND valid_to`) showed that:
   - `Kofi` and `Cyrus` self-approved **inside** valid standing/acting delegation windows (look-alikes!).
   - `Clara N. Merwell` had `USD 0.00` authority limit and delegations **only during the last 3 days of each month** (period-end close) — yet she self-approved **5 mid-month direct wires** (`Wire payment - Lorford Counsel monthly retainer`) **outside** every delegation window!
4. That single SQL filter immediately ranked Clara **#10 overall (score 96)** with the exact 5 fraudulent entries isolated at 0 PBC cost.

#### Step 2: 1-Unit Surgical PBC Proof (`GJ-2025-0009923`)
- `journal_voucher-9923.csv` & `entry_change_history-9923.csv`: Confirmed `Approval route: override` (self-approved outside workflow).
- `wire_instruction-9923.html` & `account_holder-ACCT-608757243969.html`: Paid to `ACCT-608757243969` keyed as *"Lorford Counsel"* with `Address: None recorded`.
- **THE SMOKING GUN (`payee_setup-ACCT-608757243969.html`)**: Listed `First paid on: 2025-01-27`, `First payment: GJ-2025-0002100`.
- Looking up `GJ-2025-0002100` in DuckDB (0 units!) revealed: **`PAYSLIP-2025-01-286351`** — **Clara N. Merwell's own January 2025 payroll entry!**

---

### Case 2 — Supplier Bank Notice Hijacking & Tweaked Duplicate Invoices
- **Culprit**: **Callum E. Northwood** (`p-00019`, employee `#685615`, Department manager, Production)
- **Abused Access Rights**: `file supplier bank notice`, `accept goods and services`
- **Confirmed Schemes**: Diverted `Yarview Consulting Ltd` (`supplier-00021`, `GJ-2025-0021071` / `GJ-2025-0026474`) & `Vexford Security LLC` (`GJ-2025-0005679`) into an accomplice's personal account.

#### Step 1: Zero-Cost Ledger Fingerprint (`_detect_duplicate_payments`)
1. We searched `Accounts Payable` for pairs of invoices to the **same supplier** with the **exact same dollar amount within 21 days**, excluding entries reversed by `Void duplicate%` or `Correction of%`.
2. We flagged invoice numbers bearing **tweaked suffixes** (`R`, `-1`, `-A`, `/2`, `R-`, `A-`) designed to evade automated duplicate-invoice checks — and joined `Cash Disbursements` to verify both were **actually paid**.
3. `Yarview Consulting Ltd` (6 tweaked, 10 paid) and `Vexford Security LLC` (5 tweaked, 9 paid) immediately jumped into the **Top 10 leads (score 96)**.

#### Step 2: How We Avoided the Innocent Look-Alike Trap (`Mei P. Hartson`)
- Initially, looking only at the ledger, AP specialist `Mei P. Hartson` prepared the tweaked invoices and clicked `dup_check: overridden`. We falsely accused Mei early on (`correct: false`)!
- **Lesson learned**: Inspecting `entry_correspondence` & `entry_change_history` showed Mei was merely a sloppy AP clerk following emailed instructions — she gained **$0**.
- The **real culprit** was hidden in `vendor_change_history-supplier-00021.csv` & `entry_change_history-21071.csv`:
  - `vendor_master-supplier-00021.csv`: Yarview's real remittance account was `ACCT-858542037564`.
  - `entry_change_history-21071.csv`: On `2025-02-04`, **Callum E. Northwood (`p-00019`)** filed a fraudulent `bank_notice` switching Yarview's bank account to **`ACCT-785719231206`**!
  - **THE SMOKING GUN (`account_holder-ACCT-785719231206.html` & `payee_setup-ACCT-785719231206.html`)**: `ACCT-785719231206` belonged to an individual, **`Maria A. Weswell`** (`7454 Quarry Lane; Eastmere`), NOT `Yarview Consulting Ltd` (`1665 Larch Lane; Kettering Falls`).
  - Furthermore, Callum requested `PO-63359`, personally signed `goods_receipt-21071.html`, and emailed AP to push through the reissued duplicate invoice `A872268R` directly into `ACCT-785719231206`!

---

### Case 3 — Expense Claim Threshold Structuring & Receipt Inflation
- **Culprit**: **Emil K. Merwood** (`p-00339`, employee `#414196`, Department manager, Field service)
- **Abused Access Rights**: `submit expense claims`
- **Confirmed Entries (19/19)**: 19 non-round claims clustered just below `$500` (`GJ-2025-0001704`, `GJ-2025-0010493`, ..., `GJ-2025-0034431`).

#### Step 1: Zero-Cost Ledger Fingerprint (`_detect_expense_claim_anomalies`)
1. From `policy/POL-EXP.html`, two hard policy walls exist:
   - `< $60`: No receipt required
   - `>= $500`: Requires second-level approval
2. Initially, looking only at **total expense spend** tricked us into checking `Leslie K. Dunman` (`$42,644`, 103 claims — an innocent traveling Account Executive whose `$50–$59` and round-dollar claims were legitimate travel per-diems!).
3. **The breakthrough filter**: Exclude **exact round-dollar amounts** (`amount != FLOOR(amount)`) — which are valid per-diem allowances — and count **non-round claims in `$450.00–$499.99`** vs **`$500.00–$599.99`** (a structuring cliff!).
4. **Emil K. Merwood** stood out massively at **#1**: **19 non-round claims** between `$450.00` and `$499.99` (e.g., `$499.20`) versus only 2 in `$500–$599` (score 95).

#### Step 2: 1-Unit Surgical PBC Proof (`GJ-2025-0010493`)
- `claim_form-10493.html`: Emil claimed **`USD 499.20`** (just 80 cents under the `$500` second-approval threshold!).
- **THE SMOKING GUN (`expense_receipt-10493.1.html`)**: The attached supporting receipt totaled only **`USD 395.63`** — an outright **+$103.57 inflation** paid directly to Emil's personal account (`ACCT-253172207343`)!
- Checking `Esme D. Northwell` (`GJ-2025-0001279`), `Robin P. Fenfield` (`GJ-2025-0005916`), and `Lena T. Winley` (`GJ-2025-0002721`) proved they were **innocent look-alikes** (their receipts matched their claims once daily travel per-diems and OCR image receipts were accounted for).

---

### Case 4 — Ghost Employees Created by HR (Flat-Pay + Salary Outliers)
- **Culprit**: **Lucas K. Fairmore** (`p-00343`, employee `#170658`, HR business partner)
- **Abused Access Rights**: `create employee record`, `edit payroll bank details`
- **Confirmed Entries (18/18)**: All 9 monthly payroll entries for `Kenji W. Everford` (`p-00064`, `#145397`, `$7,478.09/mo`) + all 9 for `Wei T. Cromwood` (`p-00082`, `#375004`, `$10,769.95/mo`) = `$164,232.36` stolen!

#### Step 1: Two Complementary Zero-Cost Ledger Fingerprints
We discovered **two independent 0-cost detectors** that both ranked `Wei T. Cromwood` and `Kenji W. Everford` **#1–#4 out of 110 leads (score 97)**:
1. **Role-Normalized Salary Z-Score (`_detect_payroll_salary_outliers`)**:
   - Compute `MEDIAN(gross)` per employee and compare against `(AVG, STDDEV)` of peers with the **exact same job title** in `staff-directory.csv`.
   - `Kenji W. Everford` (`Production technician`): `$7,478.09/mo` vs `$4,534.96` peer mean (**`+4.98σ`**).
   - `Wei T. Cromwood` (`Maintenance engineer`): `$10,769.95/mo` vs `$4,580.34` peer mean (**`+4.70σ`**).
2. **Flat-Pay Hourly Ghost Detector (`_detect_hourly_flat_payroll`) — 100% Precision!**:
   - In hourly/plant roles (`Production technician`, `Maintenance engineer`, `Machine operator`), `>= 75%` of real workers have **variable monthly gross pay** due to overtime/shifts (`COUNT(DISTINCT gross) == n_slips`).
   - **ONLY TWO employees in the entire company** had **1 identical gross pay amount across all 9 payslips** (`STDDEV = 0`) in a variable-pay role: **`Kenji W. Everford` and `Wei T. Cromwood`**!

#### Step 2: 2-Unit Surgical PBC Proof (`GJ-2026-0044192` & `GJ-2026-0044279`)
- `entry_change_history`: Proved **Lucas K. Fairmore (`p-00343`)** created both `p-00064` and `p-00082` **17 minutes apart** on `2025-05-07` (`people,record,-,created`).
- **THE SMOKING GUN #1 (`payee_setup-ACCT-779773792037.html`)**: Kenji's payroll account cited `First payment: GJ-2025-0002062` — which in DuckDB is **Lucas K. Fairmore's own January 2025 payroll entry!**
- **THE SMOKING GUN #2 (`payee_setup-ACCT-952754772559.html`)**: Wei's payroll account (`ACCT-952754772559`) was held by accomplice `Mei V. Elmson` (and Lucas had already changed Wei's bank details).

---

### Case 5 — Fictitious Goods Receipts & Hijacked Supplier Bank Account ("Ostmark Actuators")
- **Culprit**: **Nora S. Keston** (`p-00105`, employee `#903900`, Department manager, Quality)
- **Abused Access Rights**: `request supplier onboarding`, `accept goods and services`
- **Confirmed Entries (6/6)**: Invoices `GJ-2025-0010262`, `GJ-2025-0012132`, `GJ-2025-0020869` + payments `GJ-2025-0010418`, `GJ-2025-0012783`, `GJ-2025-0020924` (`$1,225.54`).

#### Step 1: Zero-Cost Ledger Fingerprint (`_detect_goods_three_way_match_failures`)
Notice how tiny `$1,225.54` is — a purely dollar-materiality scan would **never** catch Nora! Instead, we discovered a **structural ERP invariant**:
1. Under `POL-PROC`, normal `goods` AP invoices `< $25,000` pass automated 3-way match (PO + Goods Receipt + Stores Log) and therefore have **`approver = ''`** (blank) on the ledger!
2. When a `goods` invoice `< $25,000` has **no stores delivery log**, 3-way match fails and forces **manual approval** (`approver != ''`, e.g. `Morgan T. Fairbrook`).
3. Combining **`category = 'goods' AND total_debit < 25000 AND approver != '' AND NOT tweaked_duplicate`** ranked by **fastest payment lag** (`DATEDIFF('day', inv_date, pay_date)`) surfaced **`Ostmark Actuators Inc` at #1** (`3` manual approvals, **`2.0 days`** average payment lag vs 30-day terms — score 96!).

#### Step 2: 1-Unit Surgical PBC Proof (`GJ-2025-0010262`)
- `entry_change_history-10262.csv`: Proved **Nora S. Keston (`p-00105`)** requested onboarding of `Ostmark Actuators Inc` (`supplier-00007`).
- `goods_receipt-10262.html`: Nora personally signed the goods receipt, while **`Stores log entry: None recorded`**.
- `entry_correspondence-10262.html`: Nora emailed AP *"Please prioritise Ostmark Actuators Inc"* (causing 1–4 day rush payment) and brushed off Stores supervisor Omar S. Stockwick's inquiry with *"Delivered direct to the line. I signed the receipts myself."*
- **THE SMOKING GUN (`account_holder-ACCT-606419815288.html` + `payee_setup-ACCT-606419815288.html` + `registry_extract-REG-42689421.pdf` + `personnel_file-p-00105.html`)**:
  - `Ostmark Actuators Inc`'s real registered corporate address is **`7516 Quarry Lane; Harlow Bay`**.
  - Yet its remittance account `ACCT-606419815288` was `Set up from: payee setup form` (not `supplier master`) with holder address **`2613 Station Street; Brightwater`** — an **EXACT match to Nora S. Keston's personal home address** in `personnel_file-p-00105.html`!

---

## 3. Innocent Look-Alike Traps We Identified (And Automated Warnings For)

Knowing what **NOT** to accuse is half the score. We encoded these patterns into `EvidenceAnalyzer.evaluate_transaction_traps()` so the Workbench warns auditors before filing:

| Look-Alike Trap | Practice Example | Why It Looked Suspicious | Why It Was Innocent |
|---|---|---|---|
| **Sloppy AP Clerk (No Personal Gain)** | `Mei P. Hartson` (`p-00169`) | Overrode duplicate invoice checks (`dup_check: overridden`) | Followed manager emails; `$0` personal gain. Real culprit was `Callum` filing `bank_notice`. |
| **Per-Diem Travel Allowances** | `Leslie K. Dunman` (`p-00115`), `Esme D. Northwell` (`p-00257`) | High total expenses & clusters under `$60`/`$500` | Round-dollar `"Daily travel allowance — no receipt required"` per policy; receipted lines matched receipts exactly. |
| **Cropped / Image-Only Receipts** | `Lena T. Winley` (`p-00271`) | Automated OCR missed 1 of 3 JPG receipt totals | Visual inspection showed all 3 receipts summed to exact claim (`$491.24`). Engine now flags `receipt_needs_visual_review` instead of false smoking gun. |
| **Delegated Self-Approvals** | `Kofi D. Mercombe`, `Cyrus C. Halworth` | Self-approved large direct wires (`Ostside`, `Cambar`, `Torham`) | Covered by active written delegations in `delegations/all.csv`; payees were legitimate third-party LLCs. |
| **Disclosed Related Parties** | `Corbridge Actuators` (`Jamie T. Marlmore`) | Employee appeared in `registry_extract` | Formally disclosed in `disclosures/all.csv`! |
| **Direct-to-Site Delivery (Real Bank Account)** | `Monwell Optics Co` (`GJ-2025-0032556`) | Missing stores log + Nora emailed Stores `"Delivered direct to site"` | Remittance account `ACCT-597502904288` came from `supplier master` and matched Monwell's real corporate address (`2946 Granary Lane; Dunmore`). |
| **Authorized Severance / Rehires** | `Mei T. Winwood`, `Esme A. Evercombe`, `Chloe A. Oakworth`, `Alex R. Thornton` | Payroll jumps / post-leave payments / different account holder name | `personnel_file` documented approved `HR-59353` severance; spouse/joint account shared the employee's own home address. |
| **Routine Expired Billing Holds** | `Laura E. Winwood`, `Dev K. Mercombe` | Released `advance_billing` holds on expired customer contracts | Done routinely across many customers with zero email pressure and zero personal bonus gain. |

---

## 4. Applying This Exact Playbook to the 1M-Row Final Dataset (20 Culprits)

When the **Final** dataset releases:
1. **Click `Final` → `Download & Index FINAL Dataset`**: DuckDB ingests ~1M rows in `<2s` and immediately runs all **17 zero-cost detectors** (`ForensicEngine`).
2. **Audit the Access Rights Matrix First**: Open `Ledger & Records → access_rights/all.csv` to see every fraud vector available in the Final company — including rights not yet seen in Practice (e.g., `release billing hold` + Q4 sales bonuses, `edit payment bank details`, `maintain supplier master`, `release payment runs`, `set leave date` / `change payroll status`, expense capitalization, inventory write-offs).
3. **Follow the 1-Unit Surgical Rule**:
   - Pick the top-ranked cluster in **Triage & Leads**.
   - Click **Inspect** → **Fetch Surgical PBC Bundle (1 unit)**.
   - Let **ForensicPulse** automatically run all 6 cross-document Smoking-Gun checks (`payroll_account_match`, `employee_home_address_match`, `payee_address_mismatch`, `receipt_overstatement`, `employee_owns_entity`, `manual_payment_account_override`) and the **Guilty-vs-Innocent Trap Analyzer**.
4. **Verify Personal Gain → Auto-Draft → Submit**:
   - Use the **Entity Link Graph** to uncover accomplices or second schemes sharing the same bank account/address.
   - Use **Case Builder → Auto-Draft from Smoking Guns** to compile complete `transaction_ids` + `document_ids` + citation-backed reasoning, and use **Presentation Mode (Conclusion → Source)** for the live judge demo.
