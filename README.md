# Cortea-BBH: fraud investigation tool for auditors

Big Berlin Hack, 28–29 Nov 2026, Cortea track. Find the people behind the fraud, prove it with cited documents, and use as few metered document requests as possible.

Start at [docs/00_INDEX.md](docs/00_INDEX.md) for system design and [design.md](design.md) for the locked Hallmark Console design system.

## Frontend: setup and run

The investigation workspace lives in `web/` (React 18 + strict TypeScript + Vite + Tailwind v4 + `react-virtuoso` + TanStack Query + Zustand).

### 1. Install dependencies
```bash
npm --prefix web install
```

### 2. Download free practice data and build local JSON summaries
The general ledger (`data/practice_ledger.csv.gz`) and company records zip (`data/practice_records.zip`) are free and require no token (`data/` is gitignored):
```bash
mkdir -p data
curl -fSL https://audit-clue.exe.xyz/api/practice/downloads/ledger -o data/practice_ledger.csv.gz
curl -fSL https://audit-clue.exe.xyz/api/practice/downloads/records -o data/practice_records.zip
unzip -qo data/practice_records.zip -d data/practice_records
npm --prefix web run ledger:summary
```
This parses preambles before CSV header rows and writes:
- `web/public/data/practice-ledger-summary.json` (45,165 entries, 107,930 lines, 13-month posting volume, descriptive facts)
- `web/public/data/practice-people.json` (350 staff joined to ledger Preparer/Approver IDs; unmatched `SYSTEM` shown as `ID only`)
- `web/public/data/practice-ledger-entries.json` (gitignored, used by the virtualised Ledger Explorer in practice mode)

### 3. Run the development server
```bash
npm --prefix web run dev
```
Open `http://localhost:5173/`. The workspace defaults to **Paper (light)** mode and **Fixture** API mode (zero live network calls).

### 4. Modes and fixtures
- **Fixture (default)**: Loads real practice ledger and joined staff data; never calls the Cortea API; metered units stay at `0`. Synthetic fixture rows (`FIXTURE-0001`, `DOC-FIXTURE-001`) live in `fixtures/` and load **only** when clicking **Load sample fixture** (always tagged `Sample fixture`).
- **Practice-live**: Opt-in mode for the Python engine (`engine/`) talking to Cortea’s practice dataset (instant feedback, does not count toward Final). Displays a persistent live banner.
- **Final-live**: Requires typing `FINAL-LIVE` in a confirmation dialog. Every PBC request spends scored units and accusations stand until withdrawn.

### 5. Connecting the live Python engine (Practice-live)
One Python process serves the engine API (`/api/*`) and the UI contract (`/engine/*`, `engine/ui_api.py`); the Vite dev server proxies both to it.
```bash
python3 -m engine.api practice --port 8800          # read-only: real engine data; POST /pbc and /accuse answer 403
python3 -m engine.api practice --port 8800 --live   # also lets the UI request documents and accuse (spends units)
npm --prefix web run dev                            # then Session menu (...) -> Practice
```
- Without `--live` the UI shows a read-only banner and nothing can reach Cortea. With `--live`, `POST /engine/practice/pbc` takes at most 3 entry numbers, drops entries already held or asked for, needs an `Idempotency-Key`, then parses the new documents and reruns the document detectors; `POST /engine/practice/accuse` is sent only for a hypothesis whose five proof slots are filled (no veto), with entries, documents and reasoning built by the engine, and is logged in the `ui_accusation_log` table.
- Engine on another port: `ENGINE_URL=http://127.0.0.1:8801 npm --prefix web run dev`. `VITE_ENGINE_BASE_URL` still overrides the `/engine` base for a non-proxied setup.

### Security and Aikido
See `SECURITY.md`. To run the engine API under Aikido Zen: `pip install ".[security]"`, set `AIKIDO_TOKEN` in `.env`, then `python3 -m engine.secure practice --port 8800` (same arguments as `engine.api`).

### 6. Build and verification
```bash
npm --prefix web run build
```
Light-mode screenshots at `390px`, `1440px`, and `1920×1080` (Stage 125%) are stored in `docs/screenshots/`. Known limitations are tracked in [docs/known_issues.md](docs/known_issues.md).
