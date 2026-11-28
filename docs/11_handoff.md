# Handoff: where the engine stands

Read this first in a fresh session, then `docs/33_engine_confidence.md`. Updated 28 Nov evening.

## Rules that always apply
- Commits are authored by IamHetPatel only. **Never add a Claude co-author line.** Branch: `work-by-Het`.
- Never call the Cortea document or accusation API without the user's go-ahead. `engine/cortea_client.py` caches every response; never request an entry twice.
- Subagents run on Opus. Workflows only for big tasks (see `CLAUDE.md`).
- Final: Sun 09:00 to 14:00. Feature freeze Sun 08:30.

## Team
- **Het:** the engine in `engine/` (leads, document parsing and fetching, confidence, planner).
- **Dominik:** the knowledge graph. Contract in `docs/34_kg_contract.md`. Do not reuse lead generation, parsing or fetching from his `dominik` branch.
- **Dev:** the UI, which calls the engine's JSON API (`docs/45_engine_api.md`).

## Built and pushed
| Module | Does | Run |
|---|---|---|
| `engine/db.py` | SQLite schema, one file per dataset: `data/<dataset>/engine.sqlite` | imported |
| `engine/load.py` | ledger + records into tables, memo parsing, invoice-payment pairs | `python3 -m engine.load practice` |
| `engine/docparse.py` | cached HTML/CSV documents into `doc_field` rows with person ids | `python3 -m engine.docparse practice` |
| `engine/evidence.py` | evidence log, priority score with caps, five proof slots, vetoes | `python3 -m engine.evidence practice` |
| `engine/cortea_client.py` | cached, idempotent document requests | `--live` only |
| `engine/acts.py` | maps an entry to the hypothesis act family and party | imported |

Tests: `python3 -m unittest discover -s tests` (297 passing at commit `3fa7aef`).

## Slice 2: built, unit-tested, NOT yet checked end to end
Committed in `3fa7aef`: `detect_free.py` (free-data leads), `detect_docs.py` (document rules that fill slots, plus `verify_claim`), `planner.py` (next request, refusals, `--execute N --live`), `llm.py` (Gemini extraction of PDFs and images, accusation text), `api.py` (JSON API for the UI) and `docs/45_engine_api.md`. 297 tests pass.

The integration workflow was stopped to save usage, after it had already run part of the pipeline: all 11 PDFs and images were extracted by Gemini (`parsed=2`, responses cached in `data/practice/llm_cache/`, so re-runs cost nothing), and the detectors wrote 87 hypotheses and 130 evidence rows. No files were changed after the commit.

## Next session, step 1: end-to-end check (same standard as the stopped integrator)
Do this inline; it is mechanical. Fix every failure at its cause, keep tests green, commit.
1. `python3 -m unittest discover -s tests`
2. In order: `python3 -m engine.load practice`, `python3 -m engine.docparse practice`, `python3 -m engine.llm practice --extract`, `python3 -m engine.detect_free practice`, `python3 -m engine.detect_docs practice`, `python3 -m engine.evidence practice`, `python3 -m engine.planner practice --top 15`.
3. **Idempotency:** run the two detect steps twice; the evidence row count must not grow.
4. **Worked case A, journal wire (entry GJ-2025-0001475):** must end with S1 filled, S2 empty, status open; the planner must propose a request that brings that person's own records (their expense claim or payroll entry).
5. **Worked case B, duplicate-invoice override (entry GJ-2025-0004550):** S1 attaches to the person in the "Duplicate check overridden by" field; S2 empty.
6. **Nobody accusable from the 20 cached entries** unless a genuine identity collision exists in them. If any hypothesis is accusable, inspect it by hand against the raw documents and say whether it is right.
7. Start `python3 -m engine.api practice --port 8800`, curl every endpoint in `docs/45_engine_api.md`, confirm valid JSON.
8. `grep` `engine/*.py` for practice-specific strings (person names, supplier names, `GJ-2025`, amounts). There must be none outside tests.

## Next session, step 2: two adversarial reviews (Opus agents, read-only, run in parallel)
Do not skip these; they are the quality gate.
- **False accusations:** try to make the engine mark an innocent person accusable. Build synthetic in-memory cases for every planted-innocent pattern: the clerk who keys every invoice; an approver shown clean papers; a declared supplier interest filed before the first invoice; a delegated approver; an honest duplicate that was voided; an employee who changed their own bank account with a request reference; a shared surname with a registry owner; a household member as emergency contact at the employee's own address. Run `detect_docs` and `evidence.replay` on them. On the real practice database, run `verify_claim` on every S1/S2/S3 claim and read 10 evidence rows against the raw documents. Report each way an innocent becomes accusable or gains S2, the exact rows, and the smallest fix. Also list rules too weak to ever fire.
- **Overfitting and unit efficiency:** list every place in `detect_free.py`, `detect_docs.py`, `planner.py` where behaviour depends on practice-specific wording, labels, kinds, thresholds or role structure, and how it fails on a different company (silent or loud). Judge the planner's top 15 proposals: does each plausibly fill its named slot, is there a cheaper entry, does a refusal misfire; estimate units per resolved hypothesis. Check scale: per-row SQL in loops or O(n^2) work at 450k entries, with timings on a 10x synthetic copy outside the repo.
Then fix the findings, re-run step 1, commit and push.

## Practice state
- Practice units used: 29 (20 entries requested by Het, 9 by teammates). 161 documents cached in `data/practice/pbc/`.
- No accusations sent yet.

## Next steps after the checks
1. Write the one-page diagrams: objects, sequence, one worked case. No extra complexity.
2. Predict first, then accuse on practice: freeze the engine, write down its accusable list, then send. Use practice feedback to fix causes, never to add case-specific rules.
3. Agree the KG tables with Dominik, and hand `docs/45_engine_api.md` to Dev.
