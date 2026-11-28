# Research Brief: Forensic Audit Investigation Under Metered Evidence Acquisition ("Audit Clue")

## 1. Problem Overview & Goal
We are building an interactive AI-assisted forensic audit tool for a hackathon challenge ("Audit Clue: Who Cooked the Books?").
Given a company's full 13-month general ledger and corporate records, the goal is to:
1. **Identify the exact individuals responsible for fraud** (20 independent culprits in a ~1,000,000-line general ledger; 6 in a smaller 108,000-line practice company).
2. **Prove each case with primary source documents** (ledger Entry numbers + supporting client document IDs + plain-text reasoning).
3. **Avoid false accusations at all costs**: Innocent look-alikes exist deliberately (honest mistakes, voided duplicates, disclosed related parties, valid written delegations, travel per-diems, and innocent clerks simply keying approved entries).
4. **Minimize metered document requests**: Pulling supporting documents behind ledger entries is billed per transaction ID ("PBC" — Prepared by Client). Fewer requests for more culprits found scores higher.
5. **Deliver a human-in-the-loop auditor UI**: Not a black box; an auditor must be able to triage leads step by step, decide what to request next, inspect original documents, separate knowing perpetrators from innocent staff, and walk judges from conclusion back to source records.

## 2. Exact Data Available
### Free Bulk Downloads (Zero Cost)
- **General Ledger (`ledger.csv.gz`)**: ~1,000,000 journal lines over 13 months (`Entry number`, `Line`, `Posting date`, `Source` [AP, Sales, Payroll, Cash Disbursements, Cash Receipts, Expense Claims, General, Inventory, Bank, Treasury, Property], `Document number`, `Memo`, `Account`, `Debit`, `Credit`, `Preparer/ID`, `Approver/ID`).
- **Company Records (`records.zip`)**: Structured & unstructured corporate files — `staff-directory.csv`, `supplier-list.csv`, `customer-list.csv`, `authority_matrix/all.csv`, `delegations/all.csv`, `access_rights/all.csv` (exact ERP permissions per role), `disclosures/all.csv` (declared conflicts of interest), `policy/POL-*.html` (expense, procurement, payment, DOA, revenue policies), `trial_balance`, `covenant_certificate`, `meeting_minutes`, `loan_agreement`, `lease_agreement`, `item_master`.

### Metered Evidence API (1 Unit per `transaction_id` Requested)
- `POST /api/{dataset}/pbc` with `{"transaction_ids": ["GJ-..."]}` returns 8–16 heterogeneous source documents linked to that entry:
  - HTML/PDF/scanned-image invoices, purchase orders, goods receipts & stores logs, expense claim forms & receipts (including photos requiring OCR), wire/payment instructions, bank statements, `payee_setup` & `account_holder` records, `registry_extract` (shareholders/directors/registered address), `personnel_file` (home address, HR actions, payroll bank account), `entry_change_history.csv`, `vendor_change_history.csv`, and internal email `entry_correspondence.html`.
- Requesting the same `transaction_id` twice charges twice (so local caching is essential). Requests returning >50 docs fail with `too_broad`.

## 3. Target Fraud Typologies (Both Asset Misappropriation & Financial Statement Fraud)
Known and possible schemes include:
- **Asset misappropriation**: Undisclosed employee-owned suppliers, fictitious goods receipts bypassing 3-way match/stores logs, supplier bank-detail hijacking (`bank_notice`) + tweaked-suffix duplicate invoices (`R`, `-1`, `-A`, `/2`), unauthorized self-approved wires outside delegation windows, ghost employees (e.g., flat pay in hourly roles or salary outliers), inflated/structured expense claims below policy thresholds, split purchase orders, vendor price drift/kickbacks, inventory theft/shrinkage/unsupported stock counts.
- **Financial statement / target manipulation (no direct cash theft)**: Period-end revenue cutoff / premature billing hold releases (`bill_and_hold`, `advance_billing`) reversed by post-close credit notes, round-trip/self-funded fake sales, improper capitalization of operating expenses to Fixed Assets to meet loan covenants or bonuses.
- **Key difficulty**: Some frauds are tiny in dollar value (~$1,200) and invisible to materiality-only scans; others are hidden among high-volume legitimate exceptions.

## 4. Our Current Baseline Architecture
- **Zero-cost screening**: DuckDB columnar SQL running 17 deterministic domain/statistical detectors over the ledger joined with `staff`, `suppliers`, `delegations`, `authority_matrix`, and `disclosures` (~0.5s on 100K rows; <1s on 1M rows).
- **Cost-controlled acquisition**: Cache-first SQLite PBC client with surgical 1-entry-per-cluster pulls.
- **Automated cross-document verification**: Rule-based entity & field cross-checks (`payee_setup.FirstPayment -> Payroll`, `account_holder.Address == personnel_file.HomeAddress`, `account_holder.Address != registry_extract.RegisteredAddress`, `claim_form > sum(receipts)` net of per-diems, registry-vs-staff name match) plus a Look-Alike Trap Filter.
- **Frontend**: Minimalist 4-stage human-in-the-loop React workspace (1. Leads → 2. Cost-Gated PBC Request → 3. Document Inspection & Guilty/Innocent Triage → 4. Conclusion-to-Source Dossier).

## 5. What We Want You to Research (State of the Art)
Please search recent academic papers, forensic accounting literature, and ML/AI audit research (2020–2026) and recommend concrete, practical improvements to our approach across these 5 areas:
1. **Unsupervised / Statistical Journal Entry Testing (JET) on Double-Entry Ledgers (~1M rows)**:
   - Beyond our 17 hand-crafted SQL rules, what SOTA methods (e.g., autoencoders/VAEs on account-flow embeddings, Isolation Forest / LOF on journal entry graphs, Benford / Mantissa / digit tests, bipartite graph embeddings of Account × Preparer × Counterparty, rare double-entry account-pair probability models) reliably catch *unknown* fraud patterns (including low-dollar stealth fraud and financial statement manipulation like capitalization/cutoff/round-tripping) without flooding auditors with false positives?
2. **Cost-Sensitive / Active Evidence Acquisition (Minimizing Metered PBC Requests)**:
   - What algorithms from active learning, Bayesian experimental design, or Value-of-Information (VoI) best select *which single `transaction_id`* to query next to maximize information gain across an entire suspect cluster?
3. **Cross-Document Entity Resolution & Multimodal Evidence Verification**:
   - Best practices for extracting structured facts reliably from mixed HTML/PDF/scanned-image/email/CSV audit bundles (OCR error handling, address/name fuzzy matching, detecting subtle contradictions across emails + change logs + contracts) with zero hallucination and strict source grounding.
4. **Distinguishing Knowing Perpetrators from Innocent Look-Alikes**:
   - Research on attribution / root-cause analysis in internal control overrides (separating an innocent AP/AR clerk executing an order from the instigator benefiting financially or hitting a bonus/covenant target).
5. **Practicality Filter**:
   - Prioritize techniques that run fast locally on a laptop (1M rows in seconds/minutes), require zero labeled training data from the unseen Final company, and stay interpretable ("glass-box") for a live audit demo.

Please provide: (a) key papers/methods with concrete takeaways, (b) blind spots in our current 17-detector + rule-based baseline, and (c) the top 3–5 highest-ROI upgrades we should actually implement before the 5-hour Final round.
