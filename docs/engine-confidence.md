# Engine: how confidence works

Status: design, 28 Nov evening. Based on 19 real practice requests (161 documents, cached in `data/practice/pbc/`), a free-data lead scan, three competing designs and two adversarial reviews. Supersedes the likelihood-ratio sketch in `30_system_design.md` §6 and the gate in `32` §2 where they differ.

## 1. The core idea: two separate numbers

| | Priority score | Proof slots |
|---|---|---|
| Question it answers | Where should the next unit go? | May we accuse this person? |
| Form | One number in decibans (log-odds) | Five yes/no slots, each filled by a cited document field |
| Used by | Request planner, board ranking | Accusation gate only |
| Can it accuse? | **Never** | Yes, when all five are filled |

Why two: a probability built from hand-set weights can climb to 0.99 by repeating the same weak signal ten times. With no feedback in the Final, that is how an innocent clerk gets accused. Slots cannot be filled by repetition.

## 2. What carries confidence

- **Lead:** a pattern in free data pointing at entries (e.g. invoice entered twice, both paid). No person yet.
- **Hypothesis:** `person × act × party`, e.g. "Mercombe × self-approved wires × Lormont Planning". This is the unit that has a score and slots.
- **Evidence row:** one fact, from free data or one document field, attached to a hypothesis. Append-only.
- **Role record:** every other person on the same entries, with a verdict: `did their job`, `cleared by <rule>`, or `open`.

## 3. Priority score (ranking only)

`score_dB = prior + Σ evidence weights`, then `P = 1 / (1 + 10^(−dB/10))`.

- **Prior:** from the base rate. Practice: 6 culprits in 350 staff → −17.6 dB. Final: 20 / staff count.
- **Weights:** fixed per evidence type, small integers: weak +3, medium +5, strong +7, exculpating −3 to −8.
- **Three rules that stop inflation:**
  1. **Correlation groups.** Facts that are the same event seen twice (the override on the voucher and in the change history) count once.
  2. **Repeat cap.** The same evidence type across many entries counts at most twice its weight.
  3. **Role-bound cap.** If a person's job makes them appear on every such entry (two clerks key all 7,336 AP invoices; one person approves every payment), free-data evidence for them is capped at +3 in total.

Weights are judgment, not measurement. They only order the queue, so being roughly right is enough.

## 4. Proof slots (the gate)

| Slot | Meaning | Filled by (real fields seen in documents) |
|---|---|---|
| S1 Actor | A document names this person, by `p-` ID, doing a **non-routine act** | `Duplicate check overridden by`, `Beneficiary account keyed manually by`, `Account entered on that payment by`, `Approval route: override` + `Approval recorded by` = preparer, `Billing release overridden by`, `Accepted by` with no stores log, `Supplier onboarded by`, change-history `Changed by` |
| S2 Benefit or control | The person gains or controls the other side | `account_holder` name or address = the person or their household (personnel file: home address, emergency contacts); registry owner = exact full name match, corroborated by address; incentive statement payout driven by the entries |
| S3 Contradiction | Records disagree, or a control was bypassed | goods accepted but stores log empty; receipt total ≠ claim; shipped after invoiced across a period end; paid account ≠ vendor master; no third-party document where peers have one |
| S4 Innocence tested | Every veto below was checked and none applies | see §5 |
| S5 Citable | At least one cited entry is covered by a document we hold | request log |

**Accuse only when S1 to S5 are all filled and a human signs off.** Being the ledger preparer or approver never fills S1. A name in correspondence never fills S1.

## 5. Vetoes (true innocent explanations block, they don't subtract)

- Interest declared in the disclosures register **before** the supplier's first invoice.
- The duplicate was voided, corrected or refunded (`ap_adjustment_note`, supplier refund).
- A delegation covers the approval on that date **and** the act is within the role's access rights **and** the person did not approve their own entry.
- The red flag was not shown to the approver (`approval_record: Shown to the approver`).
- Bank change with the employee's own email and a change-request reference (`BCR-`), new account held by the same person.

### 5a. Gate guards added after the adversarial review (28 Nov evening)

[Decision] An adversarial review built planted-innocent cases and found four ways an innocent became accusable. Each is now a coded rule with a regression test (`tests/test_detect_docs.py::FalseAccusationReview`, `tests/test_evidence.py::GateTest`).

| Guard | Where | Stops |
|---|---|---|
| With no counterparty (payroll, expenses), S2 counts only on an entry that also carries an S1 act, or whose documents include the S2 document | `evidence._connect_benefit` | S1, S2 and S3 taken from three different employees' entries adding up to one case |
| S4 holds only when the last innocence check is newer than every S1/S2 claim and every pending check | `evidence._fresh_innocence` | an S4 from an earlier run surviving a new claim |
| A hypothesis whose person is not in the staff table (`party:<name>` placeholders) is never accusable | `evidence._status` | counterparty leads reaching the gate |
| An exact holder name fills S2 only when it is unique among staff **and** the holder address is on that person's file | `detect_docs.holder_corroborated` | a namesake holding the supplier's account |
| An address on the files of more than two staff (office, staff housing, PO box) never fills S2; household addresses come only from household/emergency sections | `shared_address_max_staff`, `household_section_words` | everyone at the office address getting S2 |
| The paid employee's own account at their own household address is no collision for anyone living there | `_descriptor` | a spouse who also works there getting S2 |
| A contradiction attaches only to hypotheses with their own S1 or S2 claim on that entry | `second_pass` | the ledger preparer collecting S3 for someone else's act |
| S1 needs an actor label (`... by`); in a value, `manual` is not a bypass word | `collect_acts` | `Cc`, `Manual journal reviewer`, `manual cheque` |
| Interest register matched by company name without legal-form suffix and via the supplier table; unreadable dates block S4 | `_veto_interest` | `Acme Limited` vs `Acme Ltd` missing the veto |
| Delegation: an approval logged in the change history counts as the approval; open-ended dates cover; the delegator's limit applies; an empty register blocks S4 | `_veto_delegation` | the delegation veto never firing on the practice layout |
| The held adjustment entry is the cover, not an entry needing cover; an opposite-sign equal amount counts as a reversal | `_veto_reversed` | honest voided duplicates |

[Open] Still not handled: an act that is the person's normal job but fires the label rule every time (a clerk who keys every beneficiary manually), and a refund net of a fee. Neither is accusable alone, because S2 is still needed.

After any rule change, rebuild derived evidence: `python3 -m engine.evidence <dataset> --reset`, then `detect_free` and `detect_docs`. Documents, the request log and human marks (`accused`, `dropped`) are kept.

### 5b. Recall rules (28 Nov night), validated on the practice answers

[Fact] Teammates' practice accusations confirmed five culprits. A sixth (impersonated approvals) and two false accusations (Hartson, Dunman) are in `FORENSIC_PLAYBOOK.md` on the `dominik` branch. With the rules below and 9 practice requests, exactly those six are accusable, and the planted-innocent harness stays at zero.

| Rule | Slots | Practice case it proves | Innocent twin it leaves alone |
|---|---|---|---|
| An account whose first payment was an employee's own payroll or expense entry is theirs; a counterparty or another employee paid into it | S2 (+S3 when two staff share it) | Merwell (payee account first used for her payroll); Fairmore (ghost paid into his account) | Two staff at one home address (household account) |
| A person switched a counterparty's bank account to one held by somebody else | S2 control, S3 holder ≠ counterparty | Northwood (Yarview → Maria A. Weswell) | A genuine change to the supplier's own account |
| An approval recorded under another person's identity ("approved as p-…") | S1 for the recorder, exculpating row for the person named | Halworth (recorded as Mercombe) | Self-recorded approval (Mercombe's own wires) |
| Preparer also recorded the approval | S3 | Halworth, Merwell | — |
| Claim lines needing receipts exceed the receipts | S1, S2 for the claimant, S3 | Merwood ($499.20 claimed vs $395.63 receipt) | Allowance lines (Dunman); unreadable receipts (Winley) |
| Payout rests on contested sales: T ≤ B and B − contested < T | S2; credited after payout with no clawback is S3 | (practice has none) | A rep far above target |
| One receipt behind claims on two entries | S3, S1 for each claimant | (practice has none) | Same amount, distinct receipt numbers |

Free data: claims under a limit count only odd amounts (whole amounts are allowances). Pay anomalies sit on the employee record (`party:employee record p-…`), so the person who created or changed it is found from its documents. The planner spends one unit on each of the best five no-person leads; that is how Keston and Northwood surface.

### 5c. Robustness for the Final (29 Nov, early)

**Wording-independent labels.** [Fact] Before this change, rewording practice labels with synonyms ("Modified by" for "Changed by") dropped the result from 6 accusable to 0. The engine failed safe but found nobody. Rules now read a canonical label: `label_aliases` (regex) first, then `label_concepts` (key words, with "… by" kept apart from "… date"). Evidence keeps the original label for citation.

| Practice documents | Before | Now |
|---|---|---|
| Original wording | 6 / 6 accusable, 0 innocent | 6 / 6, 0 |
| Labels reworded (synonym set 1) | 0 / 6 | 6 / 6, 0 |
| Second synonym set not used to build the fix (only partly blind) | 0 / 6 | 6 / 6, 0 |

**More document rules, from Cortea's scheme list.** Each has a test against its innocent twin. Practice has none of these schemes, and none of the rules fires there.

| Rule | Slots | Innocent twin |
|---|---|---|
| Goods delivered to an employee's home address | S2 | Two staff at one home (household) |
| One bank account behind two counterparty names | S3 | One holder with two trading names |
| Supplier account switched, then switched back | S3 | One permanent bank change |
| Paid after the leave date | S3 | Documented final-pay run within the grace days |
| Same person onboarded a supplier and accepted its goods / counted and approved | S3 | Different people in each role |
| Incentive payout resting on later credited sales | S2, S3 | A rep well above target |
| One receipt behind two claims | S1, S3 | Same amount, distinct receipt numbers |

**Free-data detectors for scheme families practice lacks** (`engine/detect_more.py`, registered through `detect_free.register_more()`). Every limit comes from the data: role limits, policy amounts, cliffs, and each counterparty's own rate.

| Detector | Signal | Decoy it leaves alone |
|---|---|---|
| `splits` | 3+ entries from one counterparty within a week, each in [0.95·L, L), sum over L | Milestone billing weeks apart; a supplier whose normal invoices sit in the band |
| `price_drift` | Upward trend after removing the category trend, rising in both halves | One contract step; a category-wide rise |
| `costs_as_assets` | Supplier booked to an asset when it is mostly expensed; rare expense → asset journals | Equipment suppliers; stock-count gains |
| `asset_relief` | Write-offs outside routine relief; count losses with robust z ≥ 4; disposals below book | A scrapping with no buyer |
| `round_trip` | Customer receipt within 30 days of a payment of about the same amount to the same name | Supplier refunds; two-way trade every month |
| `purchase_cutoff` | Year-end month far below a supplier's usual, next month far above | An accrual naming the supplier or amount |
| `reciprocal` | Two people approve each other far above their approval shares | A team approving many people |
| `delegation_scope` | Over-limit approvals covered only by a delegation outside its learned family | Approvals within the approver's own limit |

[Fact] On practice each gives 0 leads. Planted into a practice copy, all 8 schemes were caught and 5 decoys were not. Known gaps: two-piece splits (chance pairs at that level already occur in practice), no unit prices (drift uses amounts), cut-off only at year end.

**Not used: an LLM to flag transactions in batches.** It gives suspicion, not proof. It is nondeterministic, so a flag can't be traced, and slow at about a million rows. A false flag that turns into an accusation costs points. LLMs stay at extraction and accusation text (§9).

## 6. Storage (SQLite, append-only evidence)

```
hypothesis   id, person_id, act, party, status(open|accusable|accused|dropped|vetoed), created_at
evidence     id, hypothesis_id, kind, slot(S1..S5|none), weight_db, group_key,
             entry_number, document_id, field_label, field_value, source(free|doc), created_at
role_record  hypothesis_id, person_id, role_on_entries, verdict, evidence_id
document     document_id, entry_number, kind, content_sha, path, parsed_json
request_log  entry_number, hypothesis_id, reason, expected_slot, requested_at, units
```

Scores and slots are never stored. They are **recomputed by replaying the evidence table**, so every number on screen traces to rows with a document ID and a quoted field. That replay is also the demo: click a score, see the rows.

## 7. Worked example on real documents: Mercombe × Lormont Planning

| Step | Evidence | dB | Slot |
|---|---|---|---|
| Prior | 6 of 350 | −17.6 | |
| Free | Self-approved General-journal wires to a payee not in the supplier list, 10 times, ~106k (repeat-capped) | +7 | |
| Doc, `GJ-2025-0001475` | Voucher: `Approval route: override`, `Approval recorded by` himself; change history "approved as p-00197" (one group) | +7 | S1 |
| Doc | Payee setup: he keyed the beneficiary account himself on the first payment | +5 | S1 |
| Doc | No invoice or contract behind "per agreement" (rent, tax and loan wires all had one) | +3 | S3 |
| Free | Delegation from the controller exists for journal approvals | −3 | not a veto: it does not cover approving his own entry |
| | **Total** | **+1.4 dB ≈ 58%** | S1 ✓ S3 ✓ S5 ✓ **S2 empty** |

Result: top of the queue, **not accusable**. Lormont's owner (Rahul W. Oakstead, 5214 Linden Avenue, Ashby Cross) is not staff. The planner's next request is therefore named by the empty slot: one of Mercombe's own expense or payroll entries, which returns his personnel file (home address, emergency contacts) to test against that owner and address. One unit, one purpose.

Counter-example: **Hartson × duplicate invoices.** She overrode the duplicate check on the Torwick copy (S1), and keyed 42 of 46 double-paid copies. But the money went to Torwick's own account, so S2 is empty, and her free-data evidence is role-capped. She stays a documented lead. Open decision in §10.

## 8. How the planner uses this

1. Rank open hypotheses by score.
2. For the top one, find the first empty slot.
3. Pick the cheapest entry whose document kinds fill it, from the coverage map below.
4. Refuse, in code: an entry already held; a payment when its invoice is available; a receipt when its sale is available; more than 4 units on one hypothesis without human override.
5. [Decision, 28 Nov review] Also refuse:
   - a hypothesis whose person is not on staff (`party:` placeholders);
   - an own-record request when that person's own documents of those kinds are already held, and more than one own-record request per person in one plan;
   - more than 6 units per person across all their hypotheses (`max_units_per_person`);
   - more than 6 planned hypotheses per person (`max_hypotheses_per_person`).
6. A request whose documents arrive but leave the expected slot empty writes `request_found_nothing` (−3 dB, slot none). Leads decay instead of keeping their rank until the cap. Run `python3 -m engine.planner <dataset> --record-misses` after manual requests.
7. Cold start (nothing held): explore one entry per entry type, taken from the best-ranked leads' own entries, not the lowest entry number.

**Coverage map (measured, one request each):** supplier invoice → 15 to 16 docs including the payment's documents, vendor master, registry, account holder; expense claim → claim, receipts, personnel file, whole-year claims list, account holder; payroll → payslip, timesheet, personnel file, bank change history; sale → order, invoice, dispatch, receipt, customer records, the rep's bonus and incentive statements; journal wire → voucher, wire instruction, payee setup, registry. Party and person documents keep the same document ID across entries.

## 9. Where an LLM is used

Three fenced calls, no agent framework:
1. PDF and JPEG documents → the same typed fields the HTML parser produces (about 10% of documents).
2. Accusation reasoning text, from verified evidence rows only.
3. Optional: sort correspondence into routine vs meaningful.

The LLM never sets a weight, fills a slot, or spends a unit. **LangGraph is not worth it here:** the loop is linear (plan, request, parse, insert, replay, gate), SQLite already gives resume and replay, and a non-deterministic investigator is the main false-accusation risk in a no-feedback Final. Cortea said they judge the demo, the units and the accusations, not the backend; the visible evidence trail is what shows.

## 10. Calibrating on practice, and open decisions

- Tune weights only so that the six practice culprits rise into the top of the queue. Do not tune the slots.
- A generic rule to test tonight on the 161 cached documents, at zero units: "a field that reads `None recorded` in most documents of its kind but names a person here". If it holds, it is the part most likely to survive Sunday's "different problem".
- **Open, needs Het's call:** may we accuse on repeated control bypass with no benefit link (the Hartson case)? Practice can answer it with one accusation, but wrong practice accusations are counted and we don't yet know if that matters (mentor question 7).
- Missed by every design reviewed: culprits acting through a relative (only an address or emergency-contact match shows it), and collusion between two people.

## 11. Build order (about 8 hours)

| Hours | Work | Done when |
|---|---|---|
| 0 to 1 | SQLite schema, ledger and records loaders | ledger loads in one pass |
| 1 to 2.5 | Parsers keyed on filename prefix: label/value HTML, preamble + table CSV; extract every `Name (p-xxxxx)` with its field label | all 161 cached documents parse |
| 2.5 to 3.5 | Rare-actor rule, account and name match rules → evidence rows | flags Hartson on 4550 and Mercombe on 1475, silent on the clean entries |
| 3.5 to 4.5 | Replay, slots, vetoes, role records | 1475 replays to "lead, S2 empty" |
| 4.5 to 5.5 | Planner with coverage map and refusals | proposes next 3 entries with reasons |
| 5.5 to 6.5 | Free detectors: double-paid invoices, non-supplier wires, expense patterns, manual sales invoices | top-10 people list |
| 6.5 to 7.25 | The LLM calls, cached by content hash | PDF registry yields same fields as HTML |
| 7.25 to 8 | Full practice run | score against the 6 culprits |
