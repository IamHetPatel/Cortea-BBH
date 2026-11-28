# Audit Clue — Forensic General-Ledger Investigation Workbench

Built for the **Cortea Track at Big Berlin Hack (28–29 Nov 2026)**. Audit Clue pairs a deterministic Python 3.11+ forensic detection & proof-slot engine (`engine/`) with an editorial React + TypeScript investigation workbench (`web/`), designed to trace every finding from person → signal → ledger entry → source document in ≤ 3 clicks while minimizing metered PBC document requests.

## Architecture

```mermaid
flowchart LR
  subgraph Data["Local Data (gitignored)"]
    GL["ledger.csv & records/"]
    DB["data/<dataset>/engine.sqlite"]
    PBC["data/<dataset>/pbc/ (cached docs)"]
  end

  subgraph Engine["Python 3.11+ Engine (engine/)"]
    Pipe["load → docparse → llm --extract → detect_free → detect_docs → evidence → planner"]
    API["engine/api.py (localhost:8800/api)"]
    Live["engine/live_actions.py (--live guard, cache-first, max 3 IDs, 60/min, 4 in-flight)"]
    Client["engine/cortea_client.py (Bearer CORTEA_TOKEN)"]
  end

  subgraph Web["React + Vite Frontend (web/)"]
    UI["Case Home · Evidence Ledger · Accusations"]
    Map["web/src/api/mappers.ts (zod validation)"]
  end

  GL --> Pipe --> DB
  PBC --> Pipe
  DB --> API
  API --> Map --> UI
  UI -->|"Explicit confirm only"| API -->|"--live only"| Live --> Client -->|"audit-clue.exe.xyz"| Ext["Cortea Audit Clue API"]
  Client --> PBC
```

## Quick Start

### 1. Prerequisites
- **Python 3.11+** (stdlib only for the engine & API — zero pip packages required)
- **Node.js 18+** and `npm`

### 2. Environment Setup
Copy `.env.example` to `.env` (never commit `.env`):
```bash
cp .env.example .env
```
Variables in `.env.example`:
- `CORTEA_TOKEN` — Team bearer token for `https://audit-clue.exe.xyz` (held only by the Python engine, never exposed to the browser)
- `CORTEA_API_BASE` — Default `https://audit-clue.exe.xyz`
- `GEMINI_API_KEY` — Used by `engine/llm.py` for scanned PDF/image transcription and optional reasoning rewrites
- `CLICKHOUSE_HOST`, `CLICKHOUSE_PASSWORD`, `VONAGE_APPLICATION_ID`, `VONAGE_PRIVATE_KEY_PATH`, `SIGNOFF_PHONE` — Optional partner configuration (see Partner Technologies below)

### 3. Install & Build Frontend
```bash
npm --prefix web install
npm --prefix web run build
```

### 4. Prepare Dataset & Run Offline Engine Pipeline
Place the downloaded ledger and records under `data/practice/ledger.csv` and `data/practice/records/` (or `data/final/` for the Final), then run the idempotent offline pipeline:
```bash
python3 -m engine.load practice
python3 -m engine.docparse practice        # parses cached HTML/CSV PBC docs
python3 -m engine.detect_free practice     # free-data detectors (no LLM, no network)
python3 -m engine.detect_docs practice     # document proof-slot rules & vetoes
python3 -m engine.evidence practice        # print ranked hypotheses
```

### 5. Run Engine API + Web UI Together
```bash
make dev
```
- **Web UI**: `http://127.0.0.1:5173/` (proxies `/api/*` to the local engine)
- **Engine API (read-only default)**: `http://127.0.0.1:8800/api/health`

### 6. Modes, Fixtures & Live Runs
- **Fixture mode (default in UI)**: Zero network calls, zero units spent. Shows real descriptive ledger facts by default, with an explicit **Load sample fixture** toggle (`FIXTURE-####` IDs) and a 7-beat **2-minute Demo mode** (`Session menu ⋯ → Demo mode`).
- **Practice live / Final live**: Switch in the Session menu (`Final live` requires typing `FINAL-LIVE`). To enable metered `POST /api/pbc` and `POST /api/accuse` calls on the local server, start the engine API explicitly with `--live`:
  ```bash
  python3 -m engine.api practice --port 8800 --live
  ```
- **No automatic spend**: Neither PBC requests nor accusations are ever sent automatically; every metered action requires explicit user confirmation (and an 800ms press-and-hold confirmation for live accusations).

## APIs, Frameworks & Tools Used
- **Backend (`engine/`)**: Python 3.12 stdlib (`sqlite3`, `http.server`, `urllib.request`, `unittest`), deterministic Bayesian log-odds + 5-proof-slot (`S1`–`S5`) evidence replay, 340 unit tests (`make test`).
- **Frontend (`web/`)**: React 18, TypeScript 5.7, Vite 6, Tailwind CSS v4, TanStack Query v5, Zustand v5, Zod v4 (strict runtime API validation), React Virtuoso (virtualised ~1M-ready tables), Lucide Icons, self-hosted Newsreader / Host Grotesk / Atkinson Hyperlegible Mono fonts.
- **Quality & Verification**: Hallmark `sloplint --render` (0 FAIL, 0 REFLEX, 0 WARN), Puppeteer/Chrome responsive & E2E verification.

## Partner Technologies
| Partner | Status | Role |
|---|---|---|
| **Google DeepMind (Gemini)** | **Wired in code** (`engine/llm.py`) | Double-read OCR extraction (`gemini-4-hydrogen`) for scanned PDFs/images with digit cross-checks + cached reasoning rewrite (`gemini-4-neon`). Never inside the detector/scoring loop. |
| **Aikido Security** | **External repo scan** | GitHub SAST, SCA, and secret scanning (`docs/80_partner_tech.md`). |
| **ClickHouse** | **Documented / optional** | Documented in `docs/80_partner_tech.md` & `.env.example`; current engine runs on stdlib SQLite for zero-dependency portability. |
| **Vonage Verify v2** | **Documented / optional** | Planned 2FA SMS sign-off for accusations (`docs/80_partner_tech.md`); not yet imported in `engine/`. |

## License
MIT — see [LICENSE](LICENSE).
