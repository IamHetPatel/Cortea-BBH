# Final (Bnron Manufacturing) — free-data reconnaissance, 0 units spent

Built offline on 29 Nov from the free ledger and records only (kill switch on, 0 outbound calls).
Every item below is a **lead to test with documents**, not an accusation.

## Shape
- 1,077,766 ledger lines, 460,795 entries, same 40 accounts and 11 sources as practice (10x scale).
- 2,500 people in the directory (2,319 headcount at year end), 2,500 suppliers, 6,666 customers, 92 disclosures.
- Scanner: 612 leads from 20 detectors, no detector errors. Proof checker: 355 open cases, none provable without documents.
- Officers: CEO p-01326 Marcus Y. Fencombe, CFO p-00187 Cyrus N. Ashmore (signs every covenant certificate),
  Controller p-01517 Lucas W. Hartman.

## What is new versus practice (`python -m engine.whats_new final`)
- Policies **POL-CAP** (maintenance, freight, software, contractor fees must be expensed; capital request and asset
  number required) and **POL-STK** (changing a counted quantity needs the reason on file).
- Access right "amend stock count". New memo wording: "Transfer to / from property and equipment", "Accrual to property
  and equipment", sponsorship wires, tweaked invoice suffixes (R, -A, /2), "Void duplicate entry".

## Patterns worth documents (ranked by how clearly the free data points at people)
1. **Costs moved into fixed assets at quarter ends** — 69 "Transfer to property and equipment" entries, $2.41M, out of
   professional fees, freight, repairs, wages and office supplies (POL-CAP says these must be expensed). Only at
   Mar/Jun/Sep/Dec ends. Self-approved: Odile S. Blackby p-00694 (finance manager, 9 entries $568k),
   Fatima W. Cromman p-00718 (3), Vera E. Elmley p-00610 (3). Largest preparer: Kenji N. Aldwell p-00991 (approved by others).
2. **Stock count gains at quarter ends** — net gain $1.22M (practice: net loss). Fatima W. Cromman p-00718 $488k on
   30 Sep ($412k approved by the CFO); Helen C. Fairbrook p-00507 $538k on 31 Dec (approved by the controller);
   Petra S. Everworth p-01782 $259k Mar/Jun.
3. **January 2026 sales reversals** $2.90M (about 4.6% of the month vs about 1% elsewhere): year-end cut-off.
4. **Exclusive manual wires to unlisted payees** — Kenji N. Aldwell (Northmont Associates, $429k), Petra S. Everworth
   (Galiton Ventures $371k, Ravwick $240k).
5. Cash-theft patterns from practice still fire (duplicate/tweaked invoices, expense claims under the $500 cliff,
   fictitious receipts, salary outliers); salary outliers are numerous and may hold honest decoys.

Names recur across 1, 2 and 4 (Cromman, Everworth, Aldwell): one person can be one accusation with several schemes.

## Innocent explanations already in the records
- Casey A. Pemridge p-01350 keyed all 9 sponsorship wires and declared being unpaid treasurer of the sponsored society.
- Period-end, standing (Cromman, Elmley) and absence delegations cover out-of-workflow approvals inside their windows.
- Covenant headroom is comfortable all year and certificates do not tie to the trial balance in practice either
  (generator artefact): not a motive by itself. No bonus plan appears in any record.
- Lease LS-04R late signing, late July interest, mislabelled tax periods: all also present in practice.
