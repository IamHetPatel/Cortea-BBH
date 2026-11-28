# Evidence standard, exoneration, severity, accusation gate

Cortea checks the evidence, not just the name. Wrong accusations cost points. Precision first.

## 1. Evidence kinds

| Kind | Source | Example | Weight (LR) |
|---|---|---|---|
| ledger_pattern | free data | 6 invoices from vendor V, each €4,9xx, approved by P within one week | ×3 to ×10 depending on detector |
| identity_link | requested doc (registry extract, supplier master record) | registry names P as the supplier's only member; P onboarded the supplier | ×50 |
| doc_contradiction | requested doc | bank statement payee account ≠ vendor master, = P's | ×50 |
| doc_quality | requested doc | invoice: no VAT id, no itemisation, generic template, Decision-1 tampering conf 0.9 | ×3 |
| doc_missing | requested doc | goods receipt missing, stores log has no entry | ×2 only. Cortea plants missing paperwork as noise. Strong only when it contradicts a document that claims the opposite (P signed for delivery, stores log empty). |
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
| D1 manual journals | doc_missing (no support) on ≥2 entries + reversal pattern | period-end or weekend posting |

Gate rule [Decision]: accuse only when (1) the chain above is complete, (2) posterior ≥ 0.95, (3) the exoneration checklist has been run for the person **and for the people around them**, (4) at least one cited entry is directly covered by a held document, (5) a human signed off (Vonage 2FA if built, else a confirm dialog). In the Final we get no feedback, so the gate is the only safeguard; withdraw any accusation that later evidence weakens.

## 3. Exoneration checklist (run before any accusation)

- Is there a reversal, credit note or refund for the suspicious entries?
- Does the pattern recur for many people (then it is a process, not a person)?
- Does the person's own baseline explain it (shift worker, sales rep, site office)?
- Is the vendor link coincidental (same surname only, no address/bank match)?
- Is the vendor real elsewhere in the data (sells to other departments, has POs, goods receipts)?
- Was the limit threshold inferred correctly (would a different threshold dissolve the split pattern)?
- Did the document actually contradict the ledger, or did extraction fail (check raw output and confidence)?

Each check is written into the dossier as "Considered and rejected because …". That line is what makes an auditor trust the tool.

## 3.5 The people around them [Fact: required by the practice brief]

For every accused person, list everyone else on the cited entries and their documents: preparer, approver, requester, receiver, the supplier contact. For each, one line on why they are not to blame, from free data where possible: their role's access rights (keying invoices is the AP clerk's job), a filed disclosure, a delegation covering the approval, or a document showing they raised a concern. This is the "trap" in Cortea's worked example, and the judges will ask.

## 4. Severity (optional context only)

The portal says: "You do not have to name the scheme or say how much it cost." Keep the amount as one line of context in the reasoning when it is easy to state. It is not part of the gate.

If stated, the amount = sum of transaction amounts in the proven chain, extended to the pattern (all invoices from the shell vendor, not only the ones with documents). State the extension explicitly: "€38,400 documented, €212,000 by pattern". Add duration, number of entries, controls bypassed.

## 5. Accusation payload [Fact, `15_portal_and_data.md` §3]

```json
{
  "name": "Full Name As In Records",
  "employee_id": "p-00159 or the employee number",
  "transaction_ids": ["GJ-2025-0008743", "GJ-2025-0009640"],
  "document_ids": ["<ids from our PBC responses, 1 to 20>"],
  "reasoning": "50 to 4000 characters, plain text"
}
```

Reasoning template (judges read it): who and what in one sentence; the chain, each step naming its document ID or a zip file path (e.g. `disclosures/all.csv`); who else is on the entries and why they are not to blame; what we checked and rejected. Written from evidence rows only; a validator checks that every ID mentioned is held and every path exists in the zip.

Practice calibration: every practice accusation returns `correct` and `entries_matched` of `entries_cited`. Log both against the gate's posterior to set the threshold before Sunday.

## 6. Dossier (audit memo) structure

1. Conclusion in one sentence (who, and which entries; scheme and amount optional).
2. Evidence chain, numbered, each line with document id or transaction ids.
3. Alternative explanations considered and why rejected.
4. Amount and extent (optional).
5. Recommended next step for the client (e.g. freeze vendor, HR process).

Written by `gemini-4-carbon` from the structured evidence rows only. The model is not allowed to add facts; the template checks that every cited id exists in the evidence store.

## 7. Suspicious but unproven

Everyone with open hypotheses and posterior between 0.3 and 0.95 is shown as "suspicious, unproven" with the request that would settle it. Never sent as an accusation.
