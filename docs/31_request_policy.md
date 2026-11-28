# Request policy: which document to ask for next

This is the part judges will remember if we do it well. "Efficiency: how much you find for how many document requests." Goal: maximise correct people (each with at least one correct cited entry) per metered unit, with zero wrong accusations.

## 0. Official cost model [Fact, `15_portal_and_data.md`]

- 1 unit per transaction ID per request. Asking again is charged again. Batching does not save units; it only saves rate limit.
- Requests that return nothing (`no_evidence`) or are rejected (`too_broad`, unknown ID) cost nothing.
- A response carries the entry's paperwork **plus the records of the people and companies involved** (supplier master, registry extract, disclosures, correspondence). So the **first** request that touches a party is worth far more than later ones about the same party.
- Practice units do not count. The Final is ranked on `metered_units` on a public leaderboard.

## 0.5 Practice as a free lab

Before the Final, use practice requests to learn a **document map**: for each Source (Accounts Payable, Cash Disbursements, Expense Claims, Payroll, Inventory, Sales, General, ...), which document kinds come back and which parties' records they bring. On Sunday the planner then knows, before spending a unit, what an entry can prove. Sample 2 to 3 entries per Source early on Saturday.

## 1. Framing

A request is an experiment. Before sending it we know (a) which hypotheses the returned document can touch, (b) what we expect to see if the hypothesis is true vs false, (c) how much proven value we unlock if it confirms. We pick the transaction that buys the most of that per request.

Three quantities per candidate transaction `t`:

- **Coverage** `H(t)`: the set of open hypotheses whose required evidence can come from `t`'s documents. A transaction tied to a shell vendor touches the A1 hypothesis of the linked employee; a bank statement may cover many transactions (see the document map, §0.5).
- **Information gain** `IG(t)`: expected reduction in uncertainty over `H(t)`. With the simple likelihood-ratio posteriors from `30_system_design.md` section 6, compute: for each hypothesis h in H(t), `p = posterior(h)`, outcomes "confirms" with prob p·LR⁺/(…) etc. Approximation that is good enough and explainable: `IG(t) ≈ Σ_h p_h (1 − p_h) · strength(evidence_kind)` where strength is 1 for decisive evidence (bank payee = employee), 0.5 for supportive (generic invoice), 0.2 for weak.
- **Value at stake** `V(t)`: sum of amounts over all transactions that the hypothesis would cover if confirmed (the whole scheme, not just `t`). It is a tie-breaker only: the judges do not require amounts.

Score: `gain(t) = IG(t) · (1 + β · new_parties(t))`, where `new_parties(t)` counts suspicious people or suppliers on the entry whose records we do not hold yet. Value at stake `V(t)` is now only a tie-breaker, because the judges do not require amounts. Rank, show top 10 with the reason string, auditor approves.

## 2. Which transaction within a hypothesis

Not the biggest one, the most **diagnostic** one:
- A1 shell vendor: the **first** payment (shows the vendor onboarding quality) or the **largest** (shows value); request the first, then the largest only if the first was inconclusive.
- A3 splitting: one of the split invoices, ideally the second (invoice number sequence visible).
- A4 duplicate: the **second** payment (the diverted one).
- A5 bank change: the payment right **after** the change.
- A6 expenses: the claim with the weakest innocent explanation (weekend + round + no obvious client).
- A7 ghost: one salary payment (bank statement) plus, if needed, the contract.
- D1 manual journal: the largest reversed entry.

## 3. Stop rules

- **Per hypothesis:** stop when posterior ≥ 0.95 with at least one decisive document and one ledger pattern (gate in `32_...md`), or when posterior ≤ 0.05.
- **Per person:** stop once one chain passes the gate. A correct accusation needs only one cited entry that is part of what they did; do not spend units proving more. Cite extra entries only when they are already supported by documents we hold.
- **Global:** stop when the best `gain(t)` falls below a floor we set from the practice case (the point where the practice curve flattened). Show the curve on the scoreboard.
- **Never** request a transaction for a person with no open hypothesis.

## 4. Batching

Batching saves rate limit, not units: each ID costs one unit either way. Keep batches at 3 IDs. Prefer one entry per suspicious party, since a party's records come with any entry that involves it.

## 5. What the planner shows the auditor

For each candidate: transaction id, amount, counterparty, person, hypothesis, "if we see X this confirms, if we see Y this refutes", expected gain, value at stake, cumulative requests so far. One click to approve, one to skip with a reason (logged, used as a feature later if time).

## 5.5 Demo budget

[Open: Batch 1 Q1, does the Final accept requests after 14:00? Fallback: make the demo request before 13:15 and replay it from the cache on stage.] Reserve about 5 Final units for the live demo, where judges watch the tool make real requests. Pick in advance an entry whose documents will visibly settle an open hypothesis.

## 6. Baselines for the write-up and the demo

- **Request everything** (naive): N requests, 100% coverage.
- **Random k**: expected coverage.
- **Top-k by suspicion only** (no hypothesis, no value): our v0.
- **Ours**: hypothesis + gain. Plot people found (and entries matched) against units for all four on the practice case. This chart goes in the README and on stage.

## 7. Cool extensions, only if the core works

- **Counter-request:** before accusing, spend one request on the strongest innocent explanation (the exoneration document) if its result would flip the decision. Costs one request, saves a wrong accusation.
- **Skip-reason learning:** when the auditor skips a recommendation, lower the weight of that detector for that person.
- **Party-first sampling:** the API takes Entry numbers only, but one entry brings a supplier's or person's records. Pick the cheapest entry that touches each suspicious party.
