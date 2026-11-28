# Plan: now to submission

Today is Sat 28 Nov 2026, early afternoon. Deadline Sun 14:00 CET. Feature freeze Sun 10:00. Engine freeze Sat night.

## Right now (next 60 minutes): design phase, in parallel

| Who | Task | Output |
|---|---|---|
| Het | Post Batch 1 in #cortea (`60_mentor_questions.md`). |
| Dev | Go to the Cortea table for Batch 3 (domain questions), then read the API reference and the worked fraud examples; write the endpoint shapes into `30_system_design.md` section "API contract". | Answers in `10_decision_log.md` |
| Het | Download the practice case and the free master data. Write a 20-line profile of every table: columns, types, row counts, nulls, distinct counts. | `eval/data_profile.md` |
| Dominik | Scaffold the repo: `engine/` (FastAPI), `web/` (React + Vite + xyflow), `eval/`, `.env.example`, `README.md` skeleton. Get Gemini and ClickHouse keys. | running hello-world both sides |
| Luca | Read `20_fraud_playbook.md` and the worked examples. Map each worked example to a detector in the playbook table. Note anything the playbook misses. | playbook updated |
| All | 30-minute design review at the end of the hour: walk `30_system_design.md`, decide the API contract and the data model, assign modules. | decisions logged |

## Saturday 15:00 to 19:00: skeleton end to end

Goal: by 19:00 one path works on the practice case with no UI polish: load ledger into ClickHouse, run 5 detectors, score persons, pick 3 transactions, request their documents, extract with Gemini, show one dossier in the UI.

- Het: `ingest`, `detectors` (the 5 cheapest from the playbook), `scoring`, `request_planner` v0 (greedy by suspicion), API client with `--live` guard and fixture recording.
- Dominik: `web/` board with people cards fed from `/api/persons`, dossier panel from `/api/persons/{id}`, request queue from `/api/requests/plan`.
- Luca: `eval/scoreboard.py` against the practice solution once it is published, plus the fixture recorder (every API response saved to `fixtures/`).
- Dev: Cortea client + fixture recorder, Gemini document reader on the first returned documents, dossier template with the auditor. Second question batch.

## Saturday 19:00 to 24:00: the parts that score

- Het: `request_planner` v1 (hypothesis-driven, information gain, see `31_request_policy.md`), accusation gate, exoneration check.
- Luca: entity-resolution graph (staff vs supplier bank accounts, addresses, names), detector calibration on the practice case, synthetic fraud injector for extra test cases.
- Dominik: evidence viewer (document image + extracted fields + ledger row side by side), request queue with "why this request", scoreboard panel.
- Dev: Vonage sign-off, Aikido scan, README outline. Het: pitch outline (15 minutes, not more).
- **23:00: run the full loop on the practice case, record the request count and precision. Write the numbers in `50_eval_plan.md`.**

## Saturday 24:00 to Sunday 08:00

- **Engine freeze at the point where the practice-case score stops improving.** Only parameter changes after that.
- Sleep in two shifts. One person always awake to watch for the main case drop and Discord answers.
- Night owl: Aikido scan, fix findings, README setup steps, `docker compose up` works from a clean clone.

## Sunday

- 08:00: main case loads. Run the engine. Review every proposed request and accusation by hand before sending. Submit accusations through the Vonage sign-off.
- 10:00: **feature freeze.** Record the 2-minute video (Dominik drives and records, narrator per the review decision). Three takes max.
- 11:00: README final, docs of all APIs and tools, public repo check (no keys: run `git log -p | grep -i key`), Aikido screenshot.
- 12:00: pitch rehearsal twice, timed. Backup video of the live demo on a laptop and a phone.
- 13:15: submit. Not 13:59.

## Cut list, in order, if we run late

1. Timeline replay animation
2. Audience "inject a fraud" stage moment (keep the synthetic injector as an eval tool only)
3. Vonage 2FA (replace with a plain confirm dialog, lose the side prize, keep 3 partner techs + Tavily as a fallback fourth: use it to pull fraud-scheme references into the dossier)
4. Gemini dossier writer (fall back to a templated dossier)

Never cut: detectors, request planner, accusation gate, evidence viewer, scoreboard, README.
