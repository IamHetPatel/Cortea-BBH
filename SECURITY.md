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

- **Code scanning (SAST, dependencies, secrets, IaC):** the repository is connected at app.aikido.dev with GitHub sign-in. Findings are fixed or justified in this file.
- **Zen in-app firewall:** `python3 -m engine.secure <dataset> [--live]` starts the same API with Aikido Zen loaded before any engine import (`pip install ".[security]"`).
  - Zen instruments `sqlite3` and outbound HTTP (the Cortea API and Gemini).
  - With `AIKIDO_TOKEN` in `.env`, it reports to the Aikido dashboard; `AIKIDO_BLOCK=true` turns on blocking.
  - Request-level attack detection needs a framework Zen supports (Flask, Django, FastAPI/Starlette, Quart). The engine API uses the standard library's `http.server`, so its own guards above still do that job.
- **For a FastAPI backend** (for example the `backend/` on the `dominik` branch), add these two lines at the very top of the entry module, above every other import:

  ```python
  import aikido_zen
  aikido_zen.protect()
  ```

## Reporting

Found a problem? Open an issue on the repository without secrets or personal data in it.
