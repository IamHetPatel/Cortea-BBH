# AGENTS.md

Guide for coding agents and contributors working in this repository. Read it before changing detection rules, the
proof engine, the accusation flow or the UI. The reasons behind past decisions are in [docs/decisions.md](docs/decisions.md);
add an entry there when you make a decision someone could later want to undo.

## What the project is

Vouch is a forensic audit workbench built for the Cortea "Audit Clue" challenge. Given a company's general ledger and
free records, it ranks who most likely committed fraud, requests as few metered supporting documents as possible,
and lets an auditor file an accusation only when documents prove it. Every product decision serves three goals:

1. **Find the people**: name the person who knowingly did it, not the clerk who keyed the entry.
2. **Prove it**: every claim cites a ledger entry and a document line. Accusing an innocent person costs points.
3. **Ask for less**: every document request is metered; fewer requests per culprit is better.

## Map

| Path | Role |
|---|---|
| `engine/` | Proof engine, standard library only: loader, free-data detectors (`detect_free`, `detect_more`), document rules (`detect_docs`), evidence replay and the five proof slots (`evidence`), knowledge graph (`kg`), request planner (`planner`). |
| `backend/main.py` | Assembles the FastAPI app: Aikido Zen bootstrap, middleware, routers, built frontend. |
| `backend/api/` | One router per area. `common.py` holds the shared dataset helpers and caches, `schemas.py` the request bodies. |
| `backend/forensic_engine.py` | Ledger scanner: 20 DuckDB detectors that rank leads at zero cost. |
| `backend/evidence_analyzer.py` | Cross-document checks and the per-person attribution used by preflight. |
| `backend/het_engine.py` | Bridge from the API to `engine/`: refresh after new documents, snapshots, benefit-check candidates. |
| `backend/pbc_client.py` | Metered document client: cache first, one entry per request, stable idempotency keys. |
| `frontend/src/` | React + Vite workbench: Leads → Request → Inspect → Dossiers, URL-routed. |
| `eval/` | Overfitting and false-accusation checks. |
| `tests/` | Unit and integration tests; `tests/practice_data.py` decides which data-dependent tests can run. |

## Commands

```bash
make install   # uv sync + npm ci
make run       # build the UI, serve API + UI on :8000
make dev       # API with reload on :8000 and Vite on :5173
make test      # pytest; tests that need private practice data skip
make lint      # ruff + tsc
make eval      # overfitting and false-accusation checks
```

Playwright golden screenshots (`cd frontend && npm run test:golden`) are slow: run them only when a change affects
layout or routing, and say in your report when they were not run.

## Invariants (do not break)

- **Server-side accusation gate.** `POST /api/datasets/{ds}/accusations` returns `409` unless the proof engine has an
  accusable case on the *cited* entries, no veto applies, the analyzer reports no blocker and the person is not
  already accused. A human override needs a 20+ character reason and is logged. Never bypass it from UI code.
- **The autopilot never files.** `AUTOPILOT_MAY_FILE` stays `False`; it may request documents and propose cases.
- **Kill switch.** "Block All API Requests" (`data/.block_api_requests`, or `BLOCK_API_REQUESTS=true`) stops every
  outbound call from both API clients. Turn it on whenever you test against the Final dataset.
- **Requests.** At most 3 entries per request, sent one entry per POST with key `sha256(dataset|entry)`, so nothing is
  paid twice.
- **No hardcoded cases.** No person, supplier, amount threshold or entry number from practice may appear in
  `engine/` (`tests/test_no_practice_strings.py` enforces it). Policy limits are parsed from the company records.
- **Mechanisms, not names.** A new rule describes a mechanism and comes with an innocent twin in
  `eval/planted_innocents.py` that must stay non-accusable.
- **Language models never decide guilt.** Detection and proof are deterministic. Gemini only transcribes scanned
  receipts and payslips, and a field is kept only when it matches a verbatim quote (two readings for PDFs and images).
- **Honest labels.** "Confirmed" only when the Audit Clue API returned `correct: true`. Ungraded filings are "Filed"
  or "Standing"; local checks are "Fraud indicated", "Evidence ready" or "Verified".
- **File search** (`⌘K`) uses local parsers only and never calls `extract_document_content` or `read_record_file`,
  which can send a file to Gemini. Search marks are a separate layer and never merge into evidence highlights.

## UI conventions

- Warm stone palette: `#FAFAF9` canvas, white cards, `stone-900` ink, `emerald` = cleared or API-confirmed,
  `rose` = fraud evidence, `amber` = caution or metered cost. Inter for text, JetBrains Mono with `tabular-nums` for
  amounts and ids.
- Calm screens: scannable rows with inline expansion, no walls of bordered cards, no blocking modals for routine steps.
- Power tools live in the `⋮` menu and are never duplicated as toolbar buttons. Any button whose scope is unclear
  (for example "Refresh") gets an `InfoTooltip` that says what it does and whether it spends units.
- Every screen state is a URL (`/:dataset/leads`, `/:dataset/inspect/:entryId`, `?doc=`, `?drawer=`), so Back, Forward,
  refresh and deep links work.
- Innocent look-alikes are explained on screen: which check cleared them and a link to the document line that shows it.

## Pitfalls

- **DuckDB allows one writer.** Do not open `data/<ds>/ledger.duckdb` from a script while the server runs; copy it
  first (as `scripts/run_golden_server.py` does).
- **Rule changes need a refresh.** Evidence is append-only: after changing a detector, run
  `python -m engine.detect_free <ds>` and `python -m engine.detect_docs <ds>` with the server stopped, then restart.
- **Practice resets on restart.** With `practice_clean_slate` on (the default), every server start deletes what was
  fetched for practice and keeps only the free files. `final` is never touched.
- **Biased samples.** Held documents are the ones we chose to request, so they over-represent suspicious entries.
  Do not estimate "how unusual is this" from them alone (see the `rare_sticky` rule in `engine/detect_docs.py`).
- **Node 20+** is needed for the frontend build; Node 18 cannot run the installed TypeScript.
