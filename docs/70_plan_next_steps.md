# Plan: now to submission

Updated 28 Nov ~14:45. **The Final runs Sun 09:00 to 14:00, the same hours as the hackathon deadline.** So everything that is not the Final run must be finished before 09:00 Sunday: engine, tool, video, README draft.

## Step 0, right now (Het, 5 minutes)

- **Register the team on https://audit-clue.exe.xyz/join if not done.** Signup only works "while signup is open". The token is **shown once**: put it in `.env` as `CORTEA_TOKEN` and in the team password manager immediately. Valid 48 hours, so a Saturday afternoon signup covers the Sunday demo.
- Post Batch 1 from `60_mentor_questions.md` in Discord.

## Next 60 minutes: design phase, in parallel

| Who | Task | Output |
|---|---|---|
| Het | Walk the team through `15_portal_and_data.md` (10 minutes). Then finish `30_system_design.md` data model against the real columns. | design review |
| Luca | Loader for the ledger and the records zip (skip the CSV preamble), into ClickHouse and SQLite. Parse the counterparty out of Memo. Link Preparer ID and Approver ID to the staff directory, roles to the authority matrix and access rights. | `engine/ingest/`, `eval/data_profile.md` |
| Dev | Cortea client: register-free, token from `.env`, `--live` guard, **Idempotency-Key on every POST**, cache every response and file by document_id and sha256, retry on 429/503. Then make the first practice requests: 2 to 3 entries per Source, about 25 in total, to see which documents each entry type returns. | `engine/cortea_client.py`, `fixtures/practice/`, first "document map" notes |
| Dominik | Scaffold `web/` (React + Vite + xyflow) and `engine/` FastAPI hello-world; board with staff cards from the staff directory. | running app |
| All | 30-minute design review at the end of the hour. | decisions logged |

Practice requests are free for judging, but stay disciplined: always cache, never request the same ID twice. We want a realistic units number for the write-up.

## Saturday 16:00 to 20:00: skeleton end to end on practice

Goal by 20:00: one practice culprit found and accused correctly through the tool.

- Het: detectors (the five in `30_system_design.md` §5), person scores, request planner v0.
- Luca: entity links from documents (registry extracts, supplier master records, disclosures), the "people around them" query (everyone on the same entries and their role).
- Dev: document parsing (HTML and CSV directly, PDFs and images with Gemini), evidence rows, the document map: for each Source, which document types come back.
- Dominik: dossier drawer, evidence viewer (HTML, CSV, PDF, image), request queue.

## Saturday 20:00 to 01:00: the parts that score

- Het: planner v1 (party coverage, see `31_request_policy.md`), accusation gate, exoneration of the people around them.
- Luca: `eval/scoreboard.py` from practice accusation responses: found, wrong, entries_matched/cited, units used.
- Dev: reasoning-text generator (from evidence rows only, 50 to 4000 characters), Vonage sign-off, Aikido scan.
- Dominik: usage counter from `/usage`, scoreboard panel, sign-off dialog, polish the six-click demo path.
- **23:00: full practice run. Target 6 of 6 found, 0 wrong. Write the numbers in `50_eval_plan.md`.**
- Freeze detector weights after the 23:00 practice run. Then only parameters and bug fixes until the 08:30 feature freeze.

## Night

Sleep in shifts. Whoever is awake: README setup steps, `docker compose up` from a clean clone, Aikido findings.

## Sunday

- **07:00 to 08:30: record the 2-minute video on the practice case** (Dominik drives). Three takes max. **Feature freeze at 08:30.**
- 09:00: **Final released.** Download ledger and zip, run the loader. Check the layout matches; fix the column mapping if not.
- 09:20: run detectors, review the top persons by hand before any request.
- 09:30 to 12:30: request loop, a few IDs at a time, every request approved by a human. Keep a written log (`50_eval_plan.md`).
- From ~11:00: accuse as each case passes the gate, through the Vonage sign-off. Withdraw any accusation that later evidence weakens.
- **Reserve about 5 units** for real requests during the live demo. [Open: Batch 1 Q1, whether the Final accepts requests after 14:00. Fallback: make the demo request before 13:15 and replay it from the cache on stage.]
- 12:30: freeze accusations. README final with the practice numbers and our Final units. Repo public check (no keys, `.env` never committed). Aikido screenshot.
- 13:15: submit. Not 13:59.
- Afternoon: live demo on the Final case.

## Cut list, in order, if we run late

1. Timeline replay animation
2. Audience "inject a fraud" stage moment
3. Vonage 2FA (plain confirm dialog instead; Tavily becomes the fourth partner tech for scheme references in the dossier)
4. Gemini reasoning writer (templated reasoning instead)

Never cut: loader, detectors, request planner with caching, accusation gate, people-around-them exoneration, evidence viewer, usage counter, README.
