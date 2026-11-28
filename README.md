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

### 5. Connecting the live Python engine
Set `VITE_ENGINE_BASE_URL` (defaults to `/engine`) in `.env` (gitignored) and run the Python backend implementing the contract in [docs/ui_contract.md](docs/ui_contract.md).

### 6. Build and verification
```bash
npm --prefix web run build
```
Light-mode screenshots at `390px`, `1440px`, and `1920×1080` (Stage 125%) are stored in `docs/screenshots/`. Known limitations are tracked in [docs/known_issues.md](docs/known_issues.md).
