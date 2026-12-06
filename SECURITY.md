# Security

This tool reads a company's books and its documents, spends metered requests on a public leaderboard, and files accusations against named people. The risks that matter are leaked secrets, units spent or accusations sent by mistake, and untrusted document content running code or steering a model. Each control below names the file where it is enforced.

## Controls

| Risk | Control | Where |
|---|---|---|
| Secrets in the repo | API keys live in `.env` (gitignored); `.env.example` holds names only. Git history on every branch has been scanned for key patterns: none found. | `.gitignore`, `.env.example` |
| Units spent by mistake | The engine sidecar refuses document requests and accusations unless started with `--live` (`403`, nothing reaches Cortea); the FastAPI backend obeys the kill switch below (`423`). Each request takes at most 3 entry ids and needs an `Idempotency-Key`. Entries already held or requested are skipped, so a repeat is never paid twice. | `engine/api.py`, `engine/ui_api.py`, `engine/cortea_client.py` |
| Wrong accusation | **Server gate on every filing** (`POST /api/datasets/{ds}/accusations`): the accused must match a staff record, the 5-slot proof engine must have an `accusable` case *on the cited entries* (a veto on any of them wins), the evidence analyzer must report no blocker, and nobody with that id or name may already be accused. Otherwise the server answers `409` with the reasons. A human can file past it only with a written `override_reason` (20+ characters), which is logged and written to ClickHouse telemetry. The engine sidecar sends only `accusable` hypotheses after `confirm: true`. The autopilot never auto-files unless the engine says `accusable` (a missing engine counts as "no"). | `backend/api/accusations.py` (`accusation_gate`), `backend/het_engine.py` (`verify_accusation_with_engine`), `engine/evidence.py`, `engine/ui_api.py` |
| Kill switch lost on restart | **Block All API Requests** is kept in `data/.block_api_requests` and re-read at startup; `BLOCK_API_REQUESTS=true` in the environment or `.env` forces it on. The engine's own Cortea client checks the same switch before any call. | `backend/config.py`, `backend/api/system.py`, `engine/cortea_client.py` |
| Paying twice for one entry | Documents are requested one entry per call (Cortea's reply does not say which document belongs to which entry), at most 3 entries per request, under a per-dataset lock. The idempotency key is `sha256(dataset|entry)` in both clients, so retries, restarts and the other client replay instead of paying. Entries the engine already holds are imported before every request. | `backend/pbc_client.py`, `engine/cortea_client.py` |
| Open login on a shared machine | The dev skip-auth door answers only requests from this machine (`127.0.0.1` / `::1`); set `AUTH_DEV_SKIP_ENABLED=false` when deploying behind a proxy. | `backend/auth.py` |
| SQL explorer escaping the ledger | User SQL must be one `SELECT`/`WITH`; comments, `SETTINGS`, `FORMAT`, `INTO OUTFILE`, `information_schema` and every ClickHouse table function except pure generators are refused (the list is read from chDB itself). 34 attack probes (file write/read, sqlite, URL and socket access) are blocked. | `backend/clickhouse_analytics.py` (`run_readonly_sql`) |
| Untrusted documents running script | Raw documents are served with `Content-Security-Policy: sandbox`. In the UI, HTML is sanitised and shown in a script-less sandboxed iframe. | `engine/api.py`, `web/src/components/SourceDocument.tsx` |
| Path traversal | A document file is served only if its stored path resolves inside the dataset's documents folder; the request never supplies a path. | `engine/api.py` (`document_raw`), `engine/ui_api.py` (`_doc_path`) |
| SQL injection | Every value goes in as a query parameter. Table and column names come from constants, never from the request. | `engine/*.py` |
| Cross-origin reads | CORS answers only `localhost`, `127.0.0.1` and `::1` origins. The server binds to `127.0.0.1` by default. | `engine/api.py` |
| Prompt injection from documents | No model is used in detection, scoring, unit spending or the accusation gate. Gemini only transcribes PDFs and images, and is told to treat their text as data. Its fields are accepted only when every digit string matches a second, independent reading. An optional rewrite of the accusation text is rejected if it adds any number, id or name not in the evidence. | `engine/llm.py` |
| Vulnerable dependencies | The engine uses only the Python standard library. Web: `npm audit` reports 0 vulnerabilities (the dev-only `puppeteer-core` was moved to 25.19.0 to clear 9 high findings in its transitive dependencies). | `pyproject.toml`, `web/package.json` |

## Aikido (partner integration)

- **Code scanning (SAST, dependencies, secrets, IaC):** the repository is connected at `app.aikido.dev` with GitHub sign-in. Both dependency lockfiles (`uv.lock` for Python and `frontend/package-lock.json` with 0 npm audit vulnerabilities) are committed and kept in sync on `main`.
- **Zen in-app firewall (FastAPI workbench):** [backend/security_zen.py](backend/security_zen.py) runs `aikido_zen.protect()` at the very top of [backend/main.py](backend/main.py), before framework, HTTP and database imports, when `AIKIDO_TOKEN` is set or `AIKIDO_ZEN_ENABLED=true`. It attaches `AikidoFastAPIMiddleware`, and an outer middleware calls `aikido_zen.set_user({...})` with the signed-in auditor, so attack reports and rate limits are per user. Verified: with `AIKIDO_BLOCK=true` Zen blocked a path-traversal probe on `/records/file`. Without a token it protects locally but reports nothing to the dashboard.
- **Zen in-app firewall (standalone stdlib engine API):** `python3 -m engine.secure <dataset> [--live]` starts `engine.api` under `aikido_zen.protect()` (`uv sync --extra security` or `pip install ".[security]"`).
- **Read-only ClickHouse SQL sandboxing:** [backend/clickhouse_analytics.py](backend/clickhouse_analytics.py) enforces single-statement `SELECT`/`WITH`-only queries and blocks all DDL/DML and external table functions (`url`, `file`, `remote`, `s3`, etc.).
- **Sandboxed document serving:** Both `engine/api.py` and `backend/api/documents.py` serve raw PBC documents with `Content-Security-Policy: sandbox` and isolate HTML previews in script-less iframes.

## Reporting

Found a problem? Open an issue on the repository without secrets or personal data in it.
