# Request policy: which document to ask for next

This is the part judges will remember if we do it well. "Efficiency: how much you find for how many document requests." Goal: maximise proven fraud value per request, with zero wrong accusations.

## 1. Framing

A request is an experiment. Before sending it we know (a) which hypotheses the returned document can touch, (b) what we expect to see if the hypothesis is true vs false, (c) how much proven value we unlock if it confirms. We pick the transaction that buys the most of that per request.

Three quantities per candidate transaction `t`:

- **Coverage** `H(t)`: the set of open hypotheses whose required evidence can come from `t`'s documents. A transaction tied to a shell vendor touches the A1 hypothesis of the linked employee; a bank statement may cover many transactions (ask Cortea, Batch 1 Q3).
- **Information gain** `IG(t)`: expected reduction in uncertainty over `H(t)`. With the simple likelihood-ratio posteriors from `30_system_design.md` section 6, compute: for each hypothesis h in H(t), `p = posterior(h)`, outcomes "confirms" with prob p·LR⁺/(…) etc. Approximation that is good enough and explainable: `IG(t) ≈ Σ_h p_h (1 − p_h) · strength(evidence_kind)` where strength is 1 for decisive evidence (bank payee = employee), 0.5 for supportive (generic invoice), 0.2 for weak.
- **Value at stake** `V(t)`: sum of amounts over all transactions that the hypothesis would cover if confirmed (the whole scheme, not just `t`). Severity is judged, so proving a €200k scheme with one document beats proving a €2k one.

Score: `gain(t) = IG(t) · V(t)^α` with α ≈ 0.5 so value matters but does not drown out uncertainty. Rank, show top 10 with the reason string, auditor approves.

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
- **Per person:** stop once one scheme is proven and the severity amount is bounded. Do not spend requests proving a second scheme for the same person unless the severity would double. [Open: ask whether multiple schemes per person change the score.]
- **Global:** stop when the best `gain(t)` falls below a floor we set from the practice case (the point where the practice curve flattened). Show the curve on the scoreboard.
- **Never** request a transaction for a person with no open hypothesis.

## 4. Batching

If one request returns all documents for a transaction, batching is free. If a bank statement covers a period, one statement can settle several hypotheses: prefer transactions in the same month for the same vendor. Decide once Batch 1 Q3 is answered.

## 5. What the planner shows the auditor

For each candidate: transaction id, amount, counterparty, person, hypothesis, "if we see X this confirms, if we see Y this refutes", expected gain, value at stake, cumulative requests so far. One click to approve, one to skip with a reason (logged, used as a feature later if time).

## 6. Baselines for the write-up and the demo

- **Request everything** (naive): N requests, 100% coverage.
- **Random k**: expected coverage.
- **Top-k by suspicion only** (no hypothesis, no value): our v0.
- **Ours**: hypothesis + gain. Plot proven value vs requests for all four on the practice case. This chart goes in the README and on stage.

## 7. Cool extensions, only if the core works

- **Counter-request:** before accusing, spend one request on the strongest innocent explanation (the exoneration document) if its result would flip the decision. Costs one request, saves a wrong accusation.
- **Skip-reason learning:** when the auditor skips a recommendation, lower the weight of that detector for that person.
- **Vendor-level requests:** if the API allows requesting by vendor instead of txn [Open], a single vendor request may be cheaper.
