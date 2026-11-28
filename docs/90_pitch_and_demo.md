# Pitch and demo

Audience for the track: Cortea auditors and engineers. Audience for the finals: a general jury and 350 builders. Same demo, different first sentence.

## Story in three lines
1. AI can flag odd numbers. An auditor still has to find the person and prove it without accusing the wrong one.
2. Our tool treats every document request as an experiment: it asks only for the document that would change the decision.
3. Result on the practice case: X of 6 found, 0 wrong, N units versus M for "request everything". Final: Y accusations on Z units (fill in from `50_eval_plan.md`).

## 2-minute video (Sun 07:00 to 08:30 on the practice case, before the Final opens; Dominik drives and records, narrator decided at the design review)
- 0:00 the problem, one sentence, over the board.
- 0:15 board: the company as a graph, scores from free data only, "no request sent yet".
- 0:35 dossier: hypotheses, what would settle them.
- 0:50 request queue: the planner's reason sentence, approve one.
- 1:05 evidence viewer: document vs ledger, contradiction highlighted.
- 1:20 gate passes, exoneration list, sign-off code, accusation sent.
- 1:35 scoreboard curve vs baselines.
- 1:50 what we learned about the market (one sentence) and the stack.

## 5-minute finals (if we win the track)
- 0:00 hook: "Accusing an innocent employee is the worst outcome in an audit. Our tool is built around not doing that."
- 0:30 live demo on the Final case, making a real request in front of the judges (if the Final is still open after 14:00; otherwise replay the request logged before 13:15), then walking from the conclusion back to the records, including why the people around the culprit are not to blame.
- 3:00 the planner chart and the numbers.
- 3:45 what is real about this: Cortea's customers are audit firms; the memo format is what a partner signs.
- 4:15 partner tech in one breath, team, ask.

## Backup
- Recorded run on a laptop and a phone. If the API is down, replay from fixtures with the same UI (the replay flag makes the client serve fixtures).
- One person owns the clicker, one talks. Nobody else touches the laptop.

## Write-up (README section "What we learned")
- Which schemes appeared, which signals found them before any request, where the planner saved requests, where it wasted them, what a wrong-accusation near-miss looked like and how the exoneration check caught it.
