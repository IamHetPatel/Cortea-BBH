# Known Issues & Open Items

1. **Engine `detect_docs` & `llm --extract` require cached PBC documents**: On a fresh clone without `data/<dataset>/pbc/`, `GET /api/documents/{id}/raw` returns 404 and hypotheses remain in `open` status until PBC documents are fetched in live mode (`--live`) or copied into `data/<dataset>/pbc/`.
2. **Engine S2 coverage on expense & sales schemes** (from `docs/11_handoff.md`): Two S2 rules (self-benefit expense reimbursement and `incentive_payout_link` for sales reps) remain open decisions in the engine before the Final freeze.
3. **Activity feed table**: The engine SQLite schema has `request_log` and `evidence.created_at` but no dedicated `activity_log` table; `LiveEngineAdapter` renders an explicit empty/not-available activity state rather than inventing events.
4. **Partner technologies not yet wired in code**: Gemini (`engine/llm.py`) is wired in code and Aikido runs externally on the GitHub repo; ClickHouse and Vonage Verify v2 are documented in `docs/80_partner_tech.md` and `.env.example` but not imported in `engine/`.
5. **No live Cortea calls executed during verification**: Per `CLAUDE.md`, `CORTEA_TOKEN` was not used during automated verification; live `POST /api/pbc` and `POST /api/accuse` require adding `CORTEA_TOKEN` to `.env` and launching the server with `--live`.
