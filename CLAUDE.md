# Cortea-BBH: notes for AI coding agents

Hackathon project, 28-29 Nov 2026. Fraud investigation tool for auditors. Submission deadline Sun 14:00 CET.

## Read first
- `docs/00_INDEX.md` then `docs/30_system_design.md`. Do not design around guesses about Cortea's API: check `docs/10_decision_log.md` for what is confirmed.
- Labels in docs: [Fact] [Inference] [Decision] [Open]. Treat [Open] items as unknown.

## Working rules
- Engine before polish. Anything that changes detection, requests or accusations must keep `eval/` passing on the practice case.
- Never call the Cortea request or accusation API from tests or scripts without the `--live` flag. Every transaction ID sent costs one unit, repeats are charged again, and the Final count is on a public leaderboard. Default to the recorded fixtures in `fixtures/`.
- API facts are in `docs/15_portal_and_data.md`. Every POST carries an Idempotency-Key. Check the cache before requesting any ID. Team rule: at most 3 IDs per request (the API allows 100 IDs and 50 documents; three always fit). API limits: 4 in flight, 60 requests per minute.
- Do not probe the Cortea service beyond the documented API; the organisers forbid it.
- Raw data lives in `data/` (gitignored). Records CSVs have a preamble before the header row.
- No LLM calls inside the detector or scoring loop. LLMs are used only for document extraction, dossier writing and optional lead triage. See `docs/30_system_design.md`.
- Every finding must carry provenance: ledger row ids and document ids. A finding without a citation is a bug.
- Keep secrets in `.env` (gitignored). The repo goes public at submission.
- Python 3.11+, type hints, small modules. Frontend in `web/`. Engine in `engine/`. Fixtures and eval in `eval/`.

## Subagents and workflows (usage)
- Use a multi-agent workflow only for big tasks: a build slice or a cross-file review. At most 5 agents unless the user asks for more.
- Do summaries, lookups and small edits inline or with one agent.
- Pass `model: 'opus'` to every subagent and workflow agent. Do not use Sonnet or Haiku for this project.
- Start a fresh session between phases; `docs/11_handoff.md` carries the state.

## Feature freeze
Sun 08:30 CET, before the Final opens at 09:00. After that only bug fixes, the Final run, README and docs.
