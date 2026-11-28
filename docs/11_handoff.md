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

Tests: `python3 -m unittest discover -s tests` (137 passing at last commit).

## In progress when this note was written
Engine build slice 2, running as a workflow: `detect_free.py` (free-data leads), `detect_docs.py` (document rules that fill slots), `planner.py` (next request, refusals, `--execute --live`), `llm.py` (Gemini extraction of PDFs and images, accusation text), `api.py` (JSON API for the UI) with `docs/45_engine_api.md`. Check its output, run the tests, then commit.

## Practice state
- Practice units used: 29 (20 entries requested by Het, 9 by teammates). 161 documents cached in `data/practice/pbc/`.
- No accusations sent yet.

## Next steps
1. Verify slice 2 on practice: the journal-wire case (entry GJ-2025-0001475) must end with S1 filled and S2 empty; the planner must propose a request that brings that person's own records.
2. Write the one-page diagrams: objects, sequence, one worked case. No extra complexity.
3. Predict first, then accuse on practice: freeze the engine, write down its accusable list, then send. Use practice feedback to fix causes, never to add case-specific rules.
4. Agree the KG tables with Dominik, and hand `docs/45_engine_api.md` to Dev.
