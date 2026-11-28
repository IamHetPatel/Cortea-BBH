# Fraud playbook: schemes, ledger fingerprints, proving documents, innocent look-alikes

Purpose: the knowledge a detector needs. Every detector in the engine maps to a row here. Every accusation names a scheme from here. Sources: ACFE occupational fraud tree (asset misappropriation, corruption, financial statement fraud), ISA 240 journal-entry testing, standard forensic analytics. [Inference] for which schemes Cortea planted; update from the worked examples and the practice solution.

## How to read a row

- **Fingerprint:** what you can see in the free data (ledger + staff + supplier + customer) before any request. Zero cost.
- **Person link:** how the ledger ties the scheme to a human. Without this, no accusation.
- **Proving document:** the one request that turns suspicion into evidence. This is what the request planner optimises for.
- **Innocent twin:** a legitimate pattern that looks the same. The exoneration check tests for it.

## A. Asset misappropriation, outgoing money (most likely in a manufacturer case)

| # | Scheme | Fingerprint in free data | Person link | Proving document | Innocent twin |
|---|---|---|---|---|---|
| A1 | **Shell vendor** (employee invoices the company through a fake supplier) | New supplier, few or one contact, round or just-under-limit amounts, no goods receipt or PO, services not goods, growing frequency, PO box address | Supplier bank account / address / phone / email matches a staff record or a relative (same surname + same address); supplier created_by or approved_by the same person who approves its invoices | Invoice (generic template, no VAT id, no itemisation) + bank statement showing payee account = employee's | A legitimate small contractor with a round retainer; a new supplier after a supply change |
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
| D1 | **Manual journals at period end** | Manual entries, round amounts, posted outside hours, by senior staff, to unusual account pairs (revenue vs suspense), reversed later | Poster and approver (often the same senior person) | Supporting memo absent or vague | Legitimate accruals and reclassifications (they recur monthly and have memos) |
| D2 | **Capitalising expenses / inventory inflation** | Repairs booked as assets; inventory adjustments upward before period end | Controller | Invoice description contradicts the GL account | Real capex projects |

## E. Cross-cutting signals (feed the person score, not a scheme on their own)

- **Self-approval or approver = creator**, or approver outside the chain of command.
- **Weekend, holiday and out-of-hours postings** by a person who is otherwise 9 to 5. Manufacturing has shift workers: compare each person to their own baseline, not to the company.
- **Benford's law per person and per vendor**, not globally. Globally it is diluted. Needs at least ~300 entries to mean anything.
- **Round amounts** and **just-under-threshold amounts**: thresholds are unknown, so infer them. Histogram amounts per approver; a cliff just below a number (e.g. many at 4,900 to 4,999, few at 5,000 to 5,100) reveals the limit.
- **Threshold inference** also tells who has which approval limit if staff data lacks it.
- **Vendor concentration per approver**, **approver concentration per vendor**.
- **Timing patterns:** monthly on the same day, growing amounts, last business day.
- **Description quality:** vague memos ("services", "consulting", "misc"), reused descriptions, descriptions that mismatch the GL account.
- **Sequence gaps and duplicates** in invoice numbers per vendor: a vendor whose invoices to us are consecutive (1001, 1002, 1003) has no other customers, i.e. a shell.

## F. Severity (how serious each case is) [Inference, confirm format with Cortea]

Primary: **proven amount** = sum of transactions covered by the evidence chain. Secondary modifiers for the dossier text: duration in months, number of controls bypassed, seniority, collusion. Report the primary number; mention the modifiers in prose.

## G. What Cortea planted last time [Fact, from participant repos of their Summer Lock-In 2026 case]

Four schemes and seven legitimate decoys in a ~20k-row German packaging company case: **A1 fake vendor** (self-approved, no goods receipt), **D2 capitalised repairs**, **C2 cut-off** (December service invoiced in January with no accrual), **A3 threshold splitting** (same-day payments just under the approval limit). Rules there: cite the exact document, page and passage; flagging clean items counts against you. Build detectors for these four first, then widen. Expect decoys shaped like each scheme (a real new vendor, a real capex project, a real late invoice with an accrual, legitimate milestone billing). Source links in `10_decision_log.md`.

## H. The innocent-outlier trap

Cortea said outliers are planted. Expect at least: a big one-off legitimate purchase, an employee whose surname matches a vendor owner with no money link, a genuine vendor bank change, a year-end accrual batch, a shift supervisor who posts at 03:00, a round-number rent. The exoneration check in `32_evidence_and_accusations.md` lists the tests. Rule: a person is accused only if the innocent twin for their scheme has been tested and failed.
