# Eval plan

Practice (Anron Manufacturing, 6 culprits, not all acting together) answers every accusation instantly with `correct` and `entries_matched` of `entries_cited`, without limit, and does not count. That is our ground truth. Use it for calibration, not for tuning to Anron: the Final is a different company and "a different problem".

## Metrics (`eval/scoreboard.py`)

| Metric | Definition | Target on practice |
|---|---|---|
| person_recall | responsible people found / total responsible | 6 of 6 (minimum 5) |
| person_precision | correct accusations / accusations sent | 1.0 |
| entries_hit_rate | entries_matched / entries_cited, averaged over correct accusations | ≥ 0.8 |
| accusation_hit | share of practice accusations answered correct = true | 1.0 |
| requests_used | count of txn ids sent | as low as the curve allows |
| value_per_request | proven amount / requests | maximise |
| time_to_first_proof | wall clock from ingest to first gate pass | ≤ 10 min |

## Procedure

1. Record every Cortea response to `fixtures/practice/`. All later eval runs are offline. Accuse in practice only after the gate passes, so the wrong count measures the gate. Keep this discipline until Cortea answers whether practice results are judged (Batch 1 Q7).
2. Run the full loop with the planner in each mode (naive, random, suspicion-only, ours). Save curves.
3. For each person in the solution: did a detector fire, which one, at what rank. Missed people → add or fix a detector in the playbook.
4. For each innocent person with a high score: which detector misfired, what exoneration check should have caught it. Add the check.
5. Calibrate: detector weights and likelihood ratios so that posterior ≥ 0.95 contains only true positives on the practice case. Then **add margin**: the main case is a different company.
6. Freeze detector weights after the 23:00 practice run; feature freeze Sun 08:30. Write the numbers here.

## Our own test cases (`eval/synth/`)

The practice case is small. Build a fraud injector that takes any ledger and plants: a shell vendor tied to a chosen employee, a split pattern under an inferred limit, a duplicate with payee change, an expense series, a ghost employee. Also plant innocent twins. Use it to:
- stress-test detectors on 1M rows for speed,
- measure false positives on innocent twins,
- make the stage "inject a fraud live" moment possible if we keep it.

The injector cannot produce documents, so it tests S0 to S5 only.

## Sunday main-case run checklist

- 09:00 Sunday: download, profile, compare to the practice layout (column mapping may differ).
- Run S0 to S5, look at the top 20 persons by hand before any request.
- Send requests one at a time for the first five; check the returned document types match assumptions.
- Keep a written log: request #, txn, why, what came back, posterior change.
- Accuse only after the gate and the checklist. Record the response.

## Numbers (fill in)

| Run | time | requests | found | wrong | entries_hit_rate | notes |
|---|---|---|---|---|---|---|
| practice v0 | | | | | | |
| practice v1 | | | | | | |
| main | | | | | | |
