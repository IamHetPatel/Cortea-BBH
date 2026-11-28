# Known Issues and Limitations

Tracked honestly during the Big Berlin Hack build of Audit Clue (`web/`).

## 1. Live Practice Document Recording Skipped (Missing `.env` Token)
- **Status**: Skipped cleanly without blocking.
- **Detail**: No `.env` file with a Cortea team bearer token was present in the workspace during this autonomous run. Per Hard Rule 4, no live `POST /api/practice/pbc` requests were made.
- **How to enable**: Place `CORTEA_TOKEN=<token>` in `.env` (gitignored), start the Python engine (`engine/`), and switch the top-bar mode switch from `Fixture` to `Practice-live`.

## 2. Python Detection Engine Endpoints Not Yet Running
- **Status (28 Nov, late)**: Resolved. `engine/ui_api.py` serves every `/engine/{dataset}/*` endpoint from `python3 -m engine.api <dataset>`; see README section 5. Withdrawing a Final accusation (`DELETE /engine/final/accuse/{id}`) is not wired yet.
- **Original status**: Frontend ready; awaiting `engine/` HTTP server.
- **Detail**: `LiveEngineAdapter` (`web/src/api/client.ts`) targets `/engine/{dataset}/*` (configurable via `VITE_ENGINE_BASE_URL`). In `Fixture` mode (default), real general ledger statistics (`45,165` entries, `107,930` lines) and the real staff-to-ledger join (`350` staff + `SYSTEM` as `ID only`) load directly from `web/public/data/`, while suspect rankings, document previews, and request queues remain empty until the user explicitly clicks `Load sample fixture` (synthetic `FIXTURE-####` IDs).
- **Contract**: Every expected TypeScript type and HTTP endpoint is documented in `docs/ui_contract.md`.

## 3. Large Practice Ledger Entries JSON Generated Locally
- **Status**: By design (gitignored).
- **Detail**: `web/public/data/practice-ledger-entries.json` (~11 MB, all 45,165 distinct practice entries) is generated locally from `data/practice_ledger.csv.gz` via `npm --prefix web run ledger:summary` and is gitignored so the repository stays lightweight. The ~1M-line Final ledger is never parsed in the browser; `LiveEngineAdapter` pages and filters server-side via `GET /engine/final/ledger`.

## 4. Document Rendering for Binary PDFs / Images
- **Status**: Structured viewer + sandboxed HTML iframe + CSV hairline table implemented.
- **Detail**: HTML documents render in a sandboxed `<iframe>`, CSVs render as hairline tables, and `X-Content-SHA256` checksums + bidirectional extracted-fact highlights work for all kinds. Full canvas `pdf.js` page rendering for live binary PDFs will activate once recorded practice PDFs are fetched with a live token.
