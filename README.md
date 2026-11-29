# ForensicPulse — Audit Clue Forensic Investigation Workbench

Built for the **Cortea "Audit Clue: Who Cooked the Books?"** challenge at Tech: Europe Hackathon Berlin 2026.

ForensicPulse is an interactive forensic audit workbench built around the three core audit goals: **find the people behind the fraud, prove it from source documents, and ask for as few metered document requests as possible** — scaling cleanly to **1M+ ledger rows** at zero upfront PBC cost.

> For agent instructions, architectural conventions, and user taste guidelines, see [AGENTS.md](./AGENTS.md).
> For the complete forensic methodology, see [FORENSIC_PLAYBOOK.md](./FORENSIC_PLAYBOOK.md).
> For the deterministic 5-slot proof engine contract and anti-overfitting rules, see [ENGINE.md](./ENGINE.md) and [SECURITY.md](./SECURITY.md).

---

## Key Capabilities

1. **20 Zero-Cost DuckDB & Statistical Detectors (`backend/forensic_engine.py`)**
   - Screens `107,930` raw lines (`45,165` journal entries) into `83` prioritized leads in `~0.44s` at **0 metered units** (`1,300:1` compression), scaling to 1M+ rows.
   - Combines relational SQL tests, dynamic policy-cliff parsing (`POL-EXP.html`, `authority_matrix/all.csv`), **MDL-Lite account-pair surprise** (`−log₂ P(account pair | source, preparer)`), **within-supplier payment lag baselines**, **exclusive-preparer unlisted wire detection**, **covenant ratio headroom**, and **entity-level multi-detector fusion**.

2. **Deterministic 5-Slot Proof Engine, Final-Only Detectors & Knowledge Graph (`engine/` + `backend/het_engine.py`)**
   - Stdlib-only forensic proof engine integrated in-process (`ENGINE.md` Option B) with bidirectional zero-cost PBC cache sync (`data/<ds>/pbc/` ↔ `pbc_cache.db`).
   - Enforces **5 proof slots (`S1` Acted · `S2` Benefit/Control · `S3` Contradiction · `S4` Innocents Tested · `S5` Citable)** + exculpatory **Vetoes** (declared interest, reversed duplicate, covering delegation, documented bank change) that hard-block false accusations in preflight.
   - Adds **8 Final-only scheme detectors** (`engine/detect_more.py`: threshold splits, price drift, costs booked as assets, unexplained asset reliefs, round-trip payments, purchase cut-off, reciprocal approvals, out-of-scope delegations), a **Knowledge Graph (`engine/kg.py`)** surfacing shared bank accounts/addresses with field provenance, a deterministic slot-filling **Request Planner (`engine/planner.py`)**, and optional **Aikido Zen** runtime firewall (`engine/secure.py`).

3. **Adaptive Empirical-Bayes VoI Request Optimizer (`backend/voi_ranker.py`)**
   - Enforces the **1-Unit Probe Rule** (1 diagnostic entry per entity cluster first), propagates entity/culprit resolutions across sibling leads, and updates per-category `Beta(5, 5)` precision posteriors online to minimize metered units per culprit (`5/6` Practice culprits in **7 units**, `6/6` in **11 units**; `-68%` units on 20-FP unseen Final stress tests).

4. **Glass-Box Evidence Engine & Guilty-vs-Innocent Attribution (`backend/evidence_analyzer.py`)**
   - Automated cross-document smoking guns: `payroll_account_match`, `employee_home_address_match` (weighted Fellegi-Sunter address matching), `payee_address_mismatch`, `spoofed_approval_override`, `receipt_overstatement`, and `registry_employee_match`.
   - Separates **Strong Suspects (Benefit + Knowledge)** from **Keyer Only — Likely Innocent** clerks, and renders an explicit exculpatory verdict checklist (`Likely Not Fraud` vs `Fraud Indicated`) alongside Het's `S1`–`S5` proof slots and KG collisions.

5. **Calm 4-Stage URL-Routed Workbench + Dev Pipeline & Proof Inspector (`frontend/`)**
   - **Stage 1 — Leads (`/:dataset/leads`)**: Goal-focused queue with inline `S1`–`S5` proof badges on engine-verified cases, `To Review | Fraud Leads | Cleared | All` tabs, inline expandable rows, and strict API-only `Confirmed` badges with hover tooltips.
   - **Stage 2 — Request (`/:dataset/request`)**: Focused 1-unit request confirmation gate with zero-cost disclosure/delegation checks and collapsible cluster entry picker.
   - **Stage 3 — Inspect (`/:dataset/inspect/:entryId`)**: Compact verdict strip, collapsible **Deterministic 5-Slot Proof Engine & KG** panel with clickable `S1`–`S5` citations, tabbed `Documents | People & Entry` rail, and distraction-free Original/Text/AI viewer.
   - **Stage 4 — Dossiers (`/:dataset/dossier`)**: Conclusion → Source presentation cards, transparent **False Accusations** & **Withdrawn** breakdowns, and Draft Verdict builder with dual Safety Gate + 1-click **5-Slot Engine Draft**.
   - **Top-Right `⋮` Menu & `⌘K` Command Palette**: Houses `Ledger Explorer`, `Company Records`, `Ledger Statistics`, `Autonomy Settings`, 4-tab **Pipeline, 5-Slot Proof & ClickHouse Inspector** (`DuckDB 20` | `5-Slot Engine & KG` | `Engine Planner` | `ClickHouse OLAP`), **Guided 2-Min Demo**, and **Presentation Mode (118% zoom)**.

---

## Partner Technology Integrations (4 / 4 Wired in Production)

| Partner | Integration | Where |
|---|---|---|
| **1. ClickHouse (`chDB` + Cloud)** | Embedded ClickHouse C++ OLAP (`chdb`) for vectorized ledger quantiles (`quantileExact`), Benford χ²/MAD analysis, persistent `MergeTree` AI/agent telemetry (`fp_obs.audit_telemetry`), optional ClickHouse Cloud HTTPS mode, and a sandboxed live read-only SQL explorer in the Pipeline Inspector. | [backend/clickhouse_analytics.py](backend/clickhouse_analytics.py), `GET /api/datasets/{ds}/clickhouse/analytics`, `POST /api/datasets/{ds}/clickhouse/query` |
| **2. Vonage Verify v2 (OAuth 2.0)** | Central OAuth 2.0 + PKCE (S256) auditor authentication via Vonage Verify v2 (SMS / Voice / WhatsApp / Email) protecting every platform `/api/*` route, with audit event log & dev skip side-door. | [backend/auth.py](backend/auth.py), [backend/vonage_client.py](backend/vonage_client.py), [frontend/src/components/AuditorLogin.tsx](frontend/src/components/AuditorLogin.tsx) |
| **3. Aikido Security (Zen + SAST/SCA)** | In-app runtime firewall (`aikido_zen.protect()` + `AikidoFastAPIMiddleware` bound to Vonage auditor identity + `python3 -m engine.secure`), synced `uv.lock` & `frontend/package-lock.json` (`0` npm vulns), sandboxed raw doc CSP, and SQL sandbox guards. | [backend/security_zen.py](backend/security_zen.py), [engine/secure.py](engine/secure.py), [SECURITY.md](SECURITY.md) |
| **4. Google Gemini** | Vision OCR double-read transcription for scanned PDFs/images, quote-offset grounded semantic correspondence analysis (discards ungrounded claims), and citation-locked accusation reasoning polish. | [backend/llm_extractor.py](backend/llm_extractor.py), [engine/llm.py](engine/llm.py) |

---

## Verified Practice Results (`Anron Manufacturing, Inc.`)

All **6/6** culprits confirmed (`correct: true`) by the Audit Clue API:

| # | Confirmed Culprit | Role | Scheme | Automated Smoking Gun |
|---|---|---|---|---|
| 1 | **Clara N. Merwell** (`p-00293`, `#286351`) | General ledger accountant | 5 self-approved mid-month wires (`$1,869.30`) outside delegation windows to *"Lorford Counsel"* | `payroll_account_match`: `ACCT-608757243969` `First payment GJ-2025-0002100` = Clara's payroll |
| 2 | **Callum E. Northwood** (`p-00019`, `#685615`) | Dept. manager, Production | Fraudulent supplier `bank_notice` diversion (`Yarview Consulting Ltd`) | `payee_address_mismatch`: `ACCT-785719231206` (`Maria A. Weswell`) ≠ supplier registered address |
| 3 | **Emil K. Merwood** (`p-00339`, `#414196`) | Dept. manager, Field service | 19 non-round inflated expense claims structured under `$500` second-approval threshold | `receipt_overstatement`: `GJ-2025-0010493` claimed `$499.20` vs `$395.63` receipt (`+$103.57`) |
| 4 | **Lucas K. Fairmore** (`p-00343`, `#170658`) | HR business partner | Created 2 flat-pay ghost employees (`Kenji W. Everford`, `Wei T. Cromwood`) | `payroll_account_match`: `ACCT-779773792037` `First payment GJ-2025-0002062` = Lucas's payroll |
| 5 | **Nora S. Keston** (`p-00105`, `#903900`) | Dept. manager, Quality | Fictitious goods receipts (`Ostmark Actuators Inc`, no stores log, 2d rush pay) | `employee_home_address_match`: `ACCT-606419815288` address = Nora's home (`2613 Station St`) |
| 6 | **Cyrus C. Halworth** (`p-00326`, `#361099`) | Finance staff | 7 exclusive direct manual wires (`$74,801.44`) to unlisted *"Jorbrook Architects"* | `spoofed_approval_override`: change history shows Halworth approved entries `as p-00197` (Kofi D. Mercombe) |

---

## Quick Start & Verification

### 1. Run the Full-Stack Server (Backend + Built Frontend)
```bash
.venv/bin/uvicorn backend.main:app --host 127.0.0.1 --port 8000
```
Open **http://127.0.0.1:8000** in your browser.

### 2. Build Frontend
```bash
cd frontend && npm run build
```

### 3. Run Engine, Backend & Playwright Tests
```bash
# Deterministic 5-slot engine eval suite (427 unit tests + 11 planted-innocent groups + 6/6 practice + label synonyms)
python3 eval/run_all.py

# FastAPI + Het engine integration suite (0 API calls)
PYTHONPATH=. .venv/bin/python -m unittest tests/test_het_backend_integration.py -v

# Backend regression & SOTA suites (0 API calls)
PYTHONPATH=. .venv/bin/python -m unittest tests/test_regression_suite.py -v
PYTHONPATH=. .venv/bin/python tests/test_sota_upgrades.py

# Playwright golden screenshot & browser-history regression suite (8 tests)
cd frontend && npm run test:golden
```

### 4. Switching to the Final Dataset
1. Click **`Final`** in the top dataset toggle.
2. Click **`Download FINAL Files (Free)`** to download `ledger.csv.gz` + `records.zip`, index into DuckDB, and run all 20 zero-cost detectors.
3. Follow the VoI spotlight (`1 unit` per entity cluster), verify source documents, and submit/withdraw standing accusations from Stage 4.
