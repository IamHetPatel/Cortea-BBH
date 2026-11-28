# Fraud playbook: schemes, ledger fingerprints, proving documents, innocent look-alikes

Purpose: the knowledge a detector needs. Every detector in the engine maps to a row here. Accusations name people and entries; naming the scheme is optional. Sources: ACFE occupational fraud tree (asset misappropriation, corruption, financial statement fraud), ISA 240 journal-entry testing, standard forensic analytics. [Inference] for which schemes Cortea planted; update from the worked examples and the practice solution.

## Read first: Cortea's own list and the trap

Cortea's portal lists the patterns it uses (see `15_portal_and_data.md` §5): invoice paid twice, inflated or duplicate expense claims, supplier nobody can find, ghost employee, split purchases, prices drifting up, sales in the wrong period, stock or assets disappearing, stock counted but not there, costs recorded as assets, sales funded by the company, and window-dressing where nobody takes money. "Other kinds exist." The Final is "a different problem", so every row below stays in scope.

**The trap in their worked example: the person on the ledger line is doing their job.** The AP clerk keyed both entries; the culprit was the department manager who requested the order, signed for goods that never came, owned the supplier and did not declare it. Detectors find the transactions; documents find the person. Score preparers and approvers only through role conflicts, not through being on the line.

**What free data can and cannot show (practice profile):** no bank accounts, addresses or owners for staff or suppliers; no posting times. Free data does have the authority matrix (approval limits per role), access rights (who can edit bank details, override the duplicate check, release payments), the delegations register, the disclosures register (declared interests, the innocent twin for A1/B1), policies, covenants and board papers.

## How to read a row

- **Fingerprint:** what you can see in the free data (ledger + staff + supplier + customer) before any request. Zero cost.
- **Person link:** how the ledger ties the scheme to a human. Without this, no accusation.
- **Proving document:** the one request that turns suspicion into evidence. This is what the request planner optimises for.
- **Innocent twin:** a legitimate pattern that looks the same. The exoneration check tests for it.

## A. Asset misappropriation, outgoing money (most likely in a manufacturer case)

| # | Scheme | Fingerprint in free data | Person link | Proving document | Innocent twin |
|---|---|---|---|---|---|
| A1 | **Shell vendor / supplier owned by an employee** | New supplier, paid much faster than its terms (invoice-to-payment lag from matching INV and PAYREF entries by invoice number in Memo), few entries, round or just-under-limit amounts, services or goods with no stores movement | **Only in documents:** registry extract naming the employee as owner, supplier master record showing who onboarded it, PO requester, goods-receipt signer, correspondence pushing for payment | Registry extract + supplier master record + goods receipt signed by the requester + disclosures register showing no declaration | A legitimate small contractor with a round retainer; a new supplier after a supply change |
| A2 | **Pass-through / kickback** (real vendor overbills, employee gets a cut) | One vendor's unit prices drift up vs peers; same approver on all; volume concentrated with one vendor despite alternatives; price above market | Approver concentration: one employee approves 90%+ of this vendor | Invoice vs PO or contract price mismatch; later invoices with inflated quantities; receipt note showing fewer goods | A sole-source supplier with real price rises; a long-term contract |
| A3 | **Invoice splitting** (structuring under approval limit) | Several invoices from one vendor, same day or week, each just under a threshold, summing to a large amount; sequential invoice numbers | The approver whose limit the splits sit under | Invoices with consecutive numbers, same description, same date | Legitimate milestone billing; a supplier's own credit limit |
| A4 | **Duplicate payment** (pay twice, redirect the second) | Same vendor, same amount, same or near-same invoice number (`1234` vs `1234A`), 1 to 30 days apart | Who posted the second; who changed the payee bank account | Second invoice is a copy or altered; bank statement shows a different payee account for the second payment | An honest double-posting that was later reversed (look for the credit note) |
| A5 | **Vendor bank-account change / payment diversion** | Supplier master data bank account changed shortly before a large payment, then changed back; change by someone outside procurement | Who edited the supplier record (if master data has history); who approved payments in the window | Bank statement showing payee account ≠ the vendor's long-standing account; the "change request" letter if it exists | A vendor that genuinely switched banks (permanent change, confirmed on later invoices) |
| A6 | **Expense reimbursement** (fake, inflated, duplicate, personal) | Employee expense claims: round amounts, just under per-diem or receipt threshold, weekends, duplicates across months, claims while on leave, personal merchants | The claimant (direct) and a lax approver (secondary) | Receipt: missing, altered date or amount, merchant not plausible, same receipt submitted twice | Genuine heavy travellers; a sales rep with real weekend client dinners |
| A7 | **Ghost employee / payroll** | A staff record with no manager, no department activity, end date missing, pay continues after leaving, same bank account as another employee, no expense or system activity | The payroll clerk or HR person who created the record; the shared bank account owner | Bank statement showing salary to an account owned by a different employee; missing contract | A legitimately shared household account; a part-timer with low activity |
| A8 | **Petty cash / small-value skimming** | Many small cash postings by one person, Benford deviation on first digits for that person, growing over time | The custodian | Receipts that do not match amounts, or no receipt | A site office with real petty cash needs |

## B. Corruption and conflicts of interest

| # | Scheme | Fingerprint | Person link | Proving document | Innocent twin |
|---|---|---|---|---|---|
| B1 | **Undisclosed related party** | Supplier or customer shares address, phone, surname, bank, or registration contact with an employee; favourable terms (long payment terms, discounts) | The employee with the link, especially if they approve | Invoice contact details matching the employee; contract with non-standard terms | A disclosed related-party transaction at market terms |
| B2 | **Bid rigging** | Same vendor wins all orders of a category; losing bids absent; approvals bypass procurement | The buyer | PO without tender documents; identical quotes | Framework agreement |

## C. Incoming money and revenue (customer side)

| # | Scheme | Fingerprint | Person link | Proving document | Innocent twin |
|---|---|---|---|---|---|
| C1 | **Lapping / skimming receivables** | Customer payments applied late, chains of partial applications, write-offs and credit notes by one person, customer balances ageing abnormally | AR clerk who posts receipts and credit notes | Bank statement date vs posting date gap; credit note without a reason; customer remittance that does not match | Seasonal customers, disputes |
| C2 | **Revenue cut-off / fake sales** | Spike of sales in the last days of a period, reversed early in the next; customers with no payments ever; round-trip (sale then purchase from same party) | Sales manager with a target; whoever posted the manual entries | Invoice dated before shipment proof; credit note in next period | Genuine quarter-end push with real cash later |

## D. Financial statement fraud and manual journals (ISA 240 tests)

| # | Scheme | Fingerprint | Person link | Proving document | Innocent twin |
|---|---|---|---|---|---|
| D1 | **Manual journals at period end** | Manual entries, round amounts, posted at period end or on weekends, by senior staff, to unusual account pairs (revenue vs suspense), reversed later | Poster and approver (often the same senior person) | Supporting memo absent or vague | Legitimate accruals and reclassifications (they recur monthly and have memos) |
| D2 | **Capitalising expenses / inventory inflation** | Repairs booked as assets; inventory adjustments upward before period end | Controller | Invoice description contradicts the GL account | Real capex projects |

## D3. Window-dressing near a target or covenant (nobody takes money)

| Fingerprint | Person link | Proving document | Innocent twin |
|---|---|---|---|
| Quarter-end entries that move a covenant ratio (the zip has quarterly covenant certificates for two loans), revenue pulled forward, expenses capitalised, stock adjustments, accrual releases, close to a threshold | Whoever prepared and approved the manual entries, and who signed the certificate or presented to the board (board minutes) | Board minutes or certificate vs the entries; missing support for the adjustments | Routine period-end accruals with memos that recur monthly |

## E. Cross-cutting signals (feed the person score, not a scheme on their own)

- **Self-approval or approver = creator**, or approver outside the chain of command.
- **Weekend and holiday postings** by a person who otherwise posts on weekdays. The ledger has dates only, no times, so there is no after-hours signal.
- **Benford's law per person and per vendor**, not globally. Globally it is diluted. Needs at least ~300 entries to mean anything.
- **Round amounts** and **just-under-threshold amounts**: the authority matrix gives approval limits per role (practice: AP supervisor 10,000; finance manager 50,000; controller 250,000). Still histogram amounts per approver, because effective limits in policies can differ from the matrix.
- **Role conflicts from access rights:** a person whose role can both enter invoices and edit payment bank details or override the duplicate check has opportunity. Opportunity is a weight, never evidence.
- **Approvals outside authority:** approver's role limit below the amount, unless the delegations register covers that date.
- **Vendor concentration per approver**, **approver concentration per vendor**.
- **Timing patterns:** monthly on the same day, growing amounts, last business day.
- **Description quality:** vague memos ("services", "consulting", "misc"), reused descriptions, descriptions that mismatch the GL account.
- **Sequence gaps and duplicates** in invoice numbers per vendor: a vendor whose invoices to us are consecutive (1001, 1002, 1003) has no other customers, i.e. a shell.

## F. Severity (optional context only; the portal says amounts are not required)

Primary: **proven amount** = sum of transactions covered by the evidence chain. Secondary modifiers for the dossier text: duration in months, number of controls bypassed, seniority, collusion. Mention the amount in the reasoning only when it is easy to state.

## G. What Cortea planted last time [Fact, from participant repos of their Summer Lock-In 2026 case]

Four schemes and seven legitimate decoys in a ~20k-row German packaging company case: **A1 fake vendor** (self-approved, no goods receipt), **D2 capitalised repairs**, **C2 cut-off** (December service invoiced in January with no accrual), **A3 threshold splitting** (same-day payments just under the approval limit). Rules there: cite the exact document, page and passage; flagging clean items counts against you. Build detectors for these four first, then widen. Expect decoys shaped like each scheme (a real new vendor, a real capex project, a real late invoice with an accrual, legitimate milestone billing). Source links in `10_decision_log.md`.

## H. The innocent-outlier trap

Cortea said outliers are planted. Expect at least: a big one-off legitimate purchase, an employee whose surname matches a vendor owner with no money link, a genuine vendor bank change, a year-end accrual batch, a round-number rent. The exoneration check in `32_evidence_and_accusations.md` lists the tests. Rule: a person is accused only if the innocent twin for their scheme has been tested and failed.
