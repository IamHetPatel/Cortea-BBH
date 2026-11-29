# eval: checks that stop overfitting and false accusations

Practice has 6 known culprits. The Final has 20 unknown ones, about 10 times the data, and gives no feedback. A rule that only works because we know the practice answers costs points on Sunday, and so does a rule that makes an innocent accusable. These checks catch both. Run them after any change to detection, slots, vetoes or the planner.

```
python3 eval/run_all.py        # everything below, exit 1 if anything fails
```

| Check | What it proves | Needs |
|---|---|---|
| `tests/test_no_practice_strings.py` (in the unit suite) | No practice culprit, decoy, person id or counterparty name appears in `engine/`. Rules describe mechanisms, not cases. | nothing |
| `planted_innocents.py` | Innocent look-alikes stay non-accusable: a clerk keying invoices as her job, household accounts, a namesake account holder, a shared office address, declared interests, covering delegations, stale innocence checks, and more. | nothing (in-memory) |
| `check_practice.py` | Exactly the 6 practice culprits are accusable; Hartson, Dunman, Mercombe and the two ghost records are not. Also prints each culprit's rank on free data alone (cold start). | `data/practice/engine.sqlite` with the cached documents |
| `check_labels.py` | Rewording document labels with synonyms (two sets of 20) does not change who is accusable. | same |

## Rules for using the practice answers

1. **`practice_answers.json` is read by `eval/` only.** Nothing in `engine/` may read it or contain its names (the unit suite enforces this).
2. **A miss is a missing mechanism.** If a culprit is not accusable, describe what the documents show in general terms (for example "an account whose first payment was an employee's own payroll"). Write the rule that way, and add a test with an innocent twin that must stay clear.
3. **Never tune the proof slots to the answers.** Weights only order the queue; the gate decides accusability.
4. **Every new rule that can fill S2 or S3 gets a planted-innocent case** in `planted_innocents.py`.
5. **Synonym sets go stale once you have seen them.** When you change label handling, write a fresh set first, run it once, and only then read the output.
6. **For schemes practice does not contain** (the Final mix differs), plant one instance into a copy of practice and check the detector finds it and ignores its decoy. `tests/test_detect_more.py` does this for splits, price drift, capitalised costs, write-offs, round trips, cut-off, reciprocal approvals and delegation scope.
