# Evidence standard, exoneration, severity, accusation gate

Cortea checks the evidence, not just the name. Wrong accusations cost points. Precision first.

## 1. Evidence kinds

| Kind | Source | Example | Weight (LR) |
|---|---|---|---|
| ledger_pattern | free data | 6 invoices from vendor V, each €4,9xx, approved by P within one week | ×3 to ×10 depending on detector |
| identity_link | free data | V's bank account = P's payroll bank account | ×50 |
| doc_contradiction | requested doc | bank statement payee account ≠ vendor master, = P's | ×50 |
| doc_quality | requested doc | invoice: no VAT id, no itemisation, generic template, Decision-1 tampering conf 0.9 | ×3 |
| doc_missing | requested doc | "no document exists" for a €30k payment | ×5 (confirm with Cortea that missing is meaningful) |
| exoneration | free data or doc | credit note reverses the duplicate | ×0.05 |

## 2. Minimal chains per scheme (gate requirement)

| Scheme | Must have | Plus one of |
|---|---|---|
| A1 shell vendor | identity_link OR doc_contradiction (payee = employee) | ledger_pattern (new vendor, round, no PO), doc_quality |
| A2 kickback | doc_contradiction (invoice price ≠ contract/PO) | approver_concentration |
| A3 splitting | ledger_pattern (splits) + approver = P | doc: consecutive invoice numbers |
| A4 duplicate | doc_contradiction (second payee differs) OR altered invoice | ledger dup + no reversal |
| A5 bank change | doc_contradiction (payee ≠ long-standing account) | master-data edit by P |
| A6 expenses | doc_contradiction or doc_missing on ≥2 claims | ledger_pattern |
| A7 ghost | doc_contradiction (salary to another employee's account) | no activity |
| D1 manual journals | doc_missing (no support) on ≥2 entries + reversal pattern | out-of-hours |

Gate rule [Decision]: accuse only when (1) the chain above is complete, (2) posterior ≥ 0.95, (3) the exoneration checklist for that scheme has been run and failed to exonerate, (4) a human signed off (Vonage).

## 3. Exoneration checklist (run before any accusation)

- Is there a reversal, credit note or refund for the suspicious entries?
- Does the pattern recur for many people (then it is a process, not a person)?
- Does the person's own baseline explain it (shift worker, sales rep, site office)?
- Is the vendor link coincidental (same surname only, no address/bank match)?
- Is the vendor real elsewhere in the data (sells to other departments, has POs, goods receipts)?
- Was the limit threshold inferred correctly (would a different threshold dissolve the split pattern)?
- Did the document actually contradict the ledger, or did extraction fail (check raw output and confidence)?

Each check is written into the dossier as "Considered and rejected because …". That line is what makes an auditor trust the tool.

## 4. Severity [Inference; confirm format]

`severity_amount` = sum of transaction amounts in the proven chain, extended to the pattern (all invoices from the shell vendor, not only the ones with documents). State the extension explicitly: "€38,400 documented, €212,000 by pattern". Add duration, number of entries, controls bypassed.

## 5. Accusation payload (placeholder, fix from API ref)

```json
{
  "name": "…", "employee_number": "…",
  "scheme": "A1 shell vendor",
  "severity_amount": 212000,
  "documents": ["doc_…", "doc_…"],
  "transactions": ["txn_…"],
  "summary": "two sentences, facts only"
}
```

## 6. Dossier (audit memo) structure

1. Conclusion in one sentence (who, what scheme, how much).
2. Evidence chain, numbered, each line with document id or transaction ids.
3. Alternative explanations considered and why rejected.
4. Severity and extent.
5. Recommended next step for the client (e.g. freeze vendor, HR process).

Written by `gemini-4-carbon` from the structured evidence rows only. The model is not allowed to add facts; the template checks that every cited id exists in the evidence store.

## 7. Suspicious but unproven

Everyone with open hypotheses and posterior between 0.3 and 0.95 is shown as "suspicious, unproven" with the request that would settle it. Never sent as an accusation.
