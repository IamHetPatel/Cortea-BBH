# Security

This tool reads a company's books and its documents, spends metered requests on a public leaderboard, and files accusations against named people. The risks that matter are leaked secrets, units spent or accusations sent by mistake, and untrusted document content running code or steering a model. Each control below names the file where it is enforced.

## Controls

| Risk | Control | Where |
|---|---|---|
| Secrets in the repo | API keys live in `.env` (gitignored); `.env.example` holds names only. Git history on every branch has been scanned for key patterns: none found. | `.gitignore`, `.env.example` |
| Units spent by mistake | The API refuses document requests and accusations unless the server is started with `--live`: it answers `403` and nothing reaches Cortea. Each request takes at most 3 entry ids and needs an `Idempotency-Key`. Entries already held or requested are skipped, so a repeat is never paid twice. | `engine/api.py`, `engine/ui_api.py`, `engine/cortea_client.py` |
| Wrong accusation | An accusation is sent only for a hypothesis whose replayed evidence fills all five proof slots with no veto, and only after `confirm: true`. The payload is built from cited evidence rows, not from free text. Every attempt is logged. | `engine/evidence.py`, `engine/ui_api.py` (`ui_accusation_log`) |
| Untrusted documents running script | Raw documents are served with `Content-Security-Policy: sandbox`. In the UI, HTML is sanitised and shown in a script-less sandboxed iframe. | `engine/api.py`, `web/src/components/SourceDocument.tsx` |
| Path traversal | A document file is served only if its stored path resolves inside the dataset's documents folder; the request never supplies a path. | `engine/api.py` (`document_raw`), `engine/ui_api.py` (`_doc_path`) |
| SQL injection | Every value goes in as a query parameter. Table and column names come from constants, never from the request. | `engine/*.py` |
| Cross-origin reads | CORS answers only `localhost`, `127.0.0.1` and `::1` origins. The server binds to `127.0.0.1` by default. | `engine/api.py` |
| Prompt injection from documents | No model is used in detection, scoring, unit spending or the accusation gate. Gemini only transcribes PDFs and images, and is told to treat their text as data. Its fields are accepted only when every digit string matches a second, independent reading. An optional rewrite of the accusation text is rejected if it adds any number, id or name not in the evidence. | `engine/llm.py` |
| Vulnerable dependencies | The engine uses only the Python standard library. Web: `npm audit` reports 0 vulnerabilities (the dev-only `puppeteer-core` was moved to 25.19.0 to clear 9 high findings in its transitive dependencies). | `pyproject.toml`, `web/package.json` |

## Aikido (partner integration)

- **Code scanning (SAST, dependencies, secrets, IaC):** the repository is connected at `app.aikido.dev` with GitHub sign-in. Both dependency lockfiles (`uv.lock` for Python and `frontend/package-lock.json` with 0 npm audit vulnerabilities) are committed and kept in sync on `main`.
- **Zen in-app firewall (FastAPI production workbench):** [backend/security_zen.py](backend/security_zen.py) loads `AIKIDO_TOKEN` / `AIKIDO_BLOCK` at the very top of [backend/main.py](backend/main.py) before framework/HTTP/DB imports, invokes `aikido_zen.protect()`, attaches `AikidoFastAPIMiddleware` for request-level attack detection & rate limiting, and binds Vonage OAuth auditor identities via `aikido_zen.set_user()`.
- **Zen in-app firewall (standalone stdlib engine API):** `python3 -m engine.secure <dataset> [--live]` starts `engine.api` under `aikido_zen.protect()` (`uv sync --extra security` or `pip install ".[security]"`).
- **Read-only ClickHouse SQL sandboxing:** [backend/clickhouse_analytics.py](backend/clickhouse_analytics.py) enforces single-statement `SELECT`/`WITH`-only queries and blocks all DDL/DML and external table functions (`url`, `file`, `remote`, `s3`, etc.).
- **Sandboxed document serving:** Both `engine/api.py` and `backend/main.py` serve raw PBC documents with `Content-Security-Policy: sandbox` and isolate HTML previews in script-less iframes.

## Reporting

Found a problem? Open an issue on the repository without secrets or personal data in it.
