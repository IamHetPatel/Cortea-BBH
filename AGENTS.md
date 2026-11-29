# AGENTS.md — Vouch Working Guide & User Taste Profile

> **Living Document Rule (Automatic Update):** Keep this file up to date **automatically** after every user-requested design, UX, copy, or behavioral change — record *what* was decided, *why* the user wants it, and any pitfalls learned so future sessions never regress it. Read this at the start of every session before making design, copy, or engineering decisions.

---

## 1. Mission & Core Product Goal

**Vouch** is an interactive forensic audit workbench built for **Cortea "Audit Clue: Who Cooked the Books?"** (`https://audit-clue.exe.xyz`).

Every product, UI, and algorithmic decision must directly serve the three official goals:
1. **Find the people**: Identify who knowingly committed fraud, separate them from innocent employees doing their job, and quantify each scheme (`6` culprits on Practice, `20` on Final).
2. **Prove it**: Trace every conclusion back to original ledger entries and PBC source documents. Accusing innocent people penalizes points — exculpatory evidence must rule out innocent look-alikes before accusing.
3. **Ask for less**: Minimize metered PBC document requests per culprit found (1-unit surgical probes instead of bulk pulls).

**Live Demo Standard**: A judge or auditor must be able to follow the product effortlessly from **Conclusion → Source Document**, with a clear, generalizable forensic idea behind it.

---

## 2. User Taste, Preferences & Design Principles

Capture and honor these recurring patterns from our collaboration:

### Visual & UX Taste
- **Keep the warm-stone editorial aesthetic**: `#FAFAF9` canvas, `white` cards, `stone-900` ink/primary, `stone-500` muted secondary, `emerald` cleared/API-confirmed, `rose` fraud/smoking-gun, `amber` caution/metered cost, `Inter` + `JetBrains Mono` (`tabular-nums` for amounts/counts).
- **Aggressively eliminate clutter**:
  - Avoid walls of heavy bordered cards, redundant summary boxes, wrapping rows of 12+ pill filters, unrequested extra knobs/budget caps, and blocking intermediate popups/modals.
  - Prefer calm spacing, clean horizontal scannable rows with inline expand-on-click details, centered single-column confirmation screens (Stage 2), and spacious 2-column reading workbenches (Stage 3).
  - Tuck power-user & developer tools neatly inside the top-right **`⋮` (3-dots) menu** (`Ledger Explorer`, `Company Records`, `Ledger Statistics`, `Dev Pipeline Inspector`) rather than crowding the main navigation bar. **Never duplicate `⋮` menu actions as extra toolbar buttons** (e.g., `Ledger Stats` must NOT sit next to `Refresh` on Stage 1).
  - **Clarify ambiguous action buttons with hover tooltips**: Any button whose scope could be unclear (like `Refresh` on Stage 1) must have an `InfoTooltip` explaining exactly what it refreshes and whether it spends metered units (`0 metered units spent`).
- **Browser-native navigation always works**:
  - Maintain real `<a href>` links and History API URL routing (`/:dataset/leads`, `/:dataset/request`, `/:dataset/inspect/:entryId`, `/:dataset/dossier`, `/:dataset/dossier/draft`, plus `?lead=`, `?doc=`, `?drawer=`, `?stats=1`) so browser Back/Forward, refresh, and deep links always work.
- **Crystal-clear glass-box explanations (especially for innocent look-alikes!)**:
  - When a flagged entry is **NOT** fraud (e.g., Torwick duplicate-check operational error), the UI must immediately explain *why* it is innocent (e.g., emerald verdict strip + clickable check pills that jump directly to the verifying document).
  - **Grounded Document Line Highlighting (Stage 3)**: When inspecting any document for a case (HTML, CSV, Text/OCR, PDF/Image), highlight **both** suspicious lines (`rose`/`amber`) and exculpatory/clearing lines on innocent look-alikes (`emerald`) across all corroborating case documents, with a `Highlights ON/OFF` toggle and `Prev/Next` jump. Auto-scroll smoothly *inside* the document viewer (never scrolling the outer page window) to the first highlighted line on open, and never flood correspondence headers with repeated suspect-name highlights.
  - **Newly Loaded Document Indicators & Multi-Entry Switcher (Stage 2 → Stage 3)**: When the user manually selects/loads entries in Stage 2, always open Stage 3 directly onto the **newly fetched/selected entry** (never dump them back on an older already-cached entry). Show a compact **Loaded entries** switcher strip at the top of Stage 3 whenever 2–3 entries were selected together, sort newly loaded documents to the top of the left rail with emerald **`New`** unread badges (and an `N new documents unviewed` bar with `Mark all seen`), and clear each document's `New` badge as soon as the auditor moves past it (unread-style).
  - **All Referenced Documents Listed + Full-Screen Person Profile (Stage 3)**: Whenever a smoking gun, verdict check, or 5-Slot Engine rule references a cached document from another entry (e.g., `personnel_file-p-00105.html` for a home-address match), include it directly in Stage 3's `Documents` rail with a **`Linked`** badge and its highlighted matching line so the auditor never sees an un-openable citation. In `People & Entry`, every person card is clickable to open a full-screen **Person Profile** dialog (`GET /api/datasets/{dataset}/staff/{person_id}`, 0 metered units) showing title/org/manager/direct reports, approval limit, access rights, disclosures, delegations, extracted home address & bank accounts, all held documents with inline preview, 5-slot hypotheses/KG collisions, and ledger activity.
  - **Full-text File Search (`⌘K`)**: File search lives **inside the command palette** (not a new screen or drawer): `Documents` + `Company Records` groups, file name **and** content, snippets, ↑/↓/Enter. It costs 0 units and makes no API or LLM call. All words must match; `"quotes"` = phrase; `12500` also finds `12,500`. Ledger rows stay in `Ledger Explorer`. Opening a hit lands on the marked match (`?doc=&find=` on Stage 3, `?drawer=records&record=&recordFind=`) and keeps the case draft. **Search marks are sky-colored and a separate layer** (rose/amber/emerald are reserved for evidence). With **Hide API Accusations & Units** on, document results cover **only entries requested this session** (records are free, always searched), so a fresh manual run can't see evidence it hasn't counted.
  - Show **false accusations** transparently in the final Dossiers view (how many, who was accused, and the submitted reasoning) — never bury them.
- **Strict honesty in labels & terminology**:
  - **ONLY use `"Confirmed"`** when the Audit Clue API literally returned `correct: true` for that accusation!
  - On `Final` (ungraded until scoring), use **`Filed`** / **`Standing`** — never `"Confirmed"`.
  - For local cross-document checks, use **`Fraud Indicated`**, **`Evidence ready`**, **`Verified`**, or **`Logged`** — never `"Confirmed"`.
  - Always attach a clear **hover tooltip** (`InfoTooltip`) to status badges explaining what `"Confirmed"` / `"Standing"` / `"False"` means (and when multiple leads map to one confirmed person, explicitly show `→ <Culprit Name>` and the lead-to-accusation mapping!).
  - Never show raw `"cached"` jargon in user-facing UI copy (use `"Available to inspect"` / `"Already retrieved"`).

### Engineering & Research Rigor
- **Zero overfitting, zero hardcoding, zero brute-forcing**:
  - Never hardcode Practice names, supplier names, or policy dollar thresholds; parse limits dynamically from `records/policy/POL-*.html` and `authority_matrix/all.csv`.
  - Assume the Final dataset is ~10× larger (~1M ledger rows, 20 unknown culprits, different fraud mix) and starts with **zero cache**.
- **Optimize metered PBC units scientifically**:
  - Enforce the **1-Unit Probe Rule** (1 diagnostic entry per entity cluster first), **entity-level multi-detector fusion**, **evidence/culprit propagation**, and **Empirical-Bayes `Beta(5,5)` VoI ranking** with untested-category exploration.
  - **Audit Clue API Request Counting & Offline Kill Switch**: The Audit Clue API keeps count of our requests (especially critical in **Final** mode). Always use the backend-enforced **Block All API Requests** kill switch (`⋮` → `Block All API Requests`, `POST /api/dev/block-api`, or `BLOCK_API_REQUESTS=true` in `.env`) whenever testing or dry-running in Final mode to guarantee **zero** outbound HTTP requests leave `AuditClueClient` or `DatasetStore`. Use **Hide API Accusations & Units** (`⋮` → Developer Mode, practice-only) to get a fresh session starting at `0/6 confirmed · 0 units` — hiding both prior API accusations and the cumulative Cortea `/usage` unit count — so the user can manually investigate from scratch and count how many requests they make in this session to find the 6 frauds.
- **No silent LLM hallucinations**:
  - Deterministic SQL + deterministic parsers drive core detection (`0` LLM calls needed for triage!). Any optional AI semantic read must use verbatim quote-offset grounding (discard ungrounded claims).
- **Developer observability**:
  - Keep the **Dev Pipeline Inspector** (`⋮` → `Pipeline Inspector` / `?drawer=dev`) accurate with live per-detector telemetry (`rows_scanned`, `raw_hits`, `surviving_leads`, `elapsed_ms`, sample outputs, errors, and Empirical-Bayes posteriors). It already caught a real SQL syntax bug in Detector `#01` on first inspection!
- **Playwright golden tests are on demand only**:
  - **Don't run `test:golden` or `test:golden:update` after every change** — the suite now takes a long time and the screenshots rarely get looked at. Run it only when the user asks. If a change seems risky enough to warrant it (e.g., broad layout or routing/history changes), **ask first**.
  - By default, check UI changes with `npm run build`, and say in the report that the golden suite was not run.

---

## 3. Architecture Map

### Backend (`backend/`)
- [main.py](backend/main.py) — FastAPI REST API + static SPA fallback (`frontend/dist`). Key endpoints: `/status`, `/overview`, `/statistics`, `/pipeline`, `/leads`, `/ledger`, `/entries/{id}`, `/pbc/preview`, `/pbc`, `/documents`, `/records`, `/search` (POST, file search), `/staff`, `/accusations`, `/autopilot/proposal`, `/autopilot/step`.
- [file_search.py](backend/file_search.py) — Zero-unit full-text search over retrieved PBC document text and free record files (cached in-memory scan, no index table). Query parsing is mirrored in [searchTerms.ts](frontend/src/searchTerms.ts): **change both together**.
- [dataset_loader.py](backend/dataset_loader.py) — DuckDB loader & SQL query helpers. **Always use `store.cursor()`** for independent concurrent queries (prevents DuckDB `ResourceInUseException`).
- [forensic_engine.py](backend/forensic_engine.py) — **20 zero-cost DuckDB/statistical detectors** (`run_all()` & `run_with_trace()`), entity-level fusion (`_fuse_entity_leads`), dynamic policy threshold parser, MDL-Lite account-pair surprise (`−log₂ P`), covenant headroom detector, exclusive-preparer manual wire detector, and 1-unit VoI diagnosticity picker.
- [voi_ranker.py](backend/voi_ranker.py) — Adaptive Empirical-Bayes `Beta(5,5)` VoI ranker (`apply_adaptive_voi_ranking`), separating `confirmed_culprit` (strictly API `correct: true`) from `filed_standing` (Final ungraded), `smoking_gun_ready`, `cleared_by_evidence`, and `pending`.
- [evidence_analyzer.py](backend/evidence_analyzer.py) — Cross-document smoking-gun engine (`payroll_account_match`, `employee_home_address_match`, `payee_address_mismatch`, `spoofed_approval_override`, `receipt_overstatement`, `registry_employee_match`), weighted Fellegi-Sunter address matcher, per-person `Benefit + Knowledge + Opportunity` attribution (instigator vs. keyer-only), and Glass-Box Exculpatory Verdict engine (`evaluate_evidence_verdict`).
- [pbc_client.py](backend/pbc_client.py) — SQLite-cached (`pbc_cache.db`) metered PBC API client with idempotency, retry, and `422 too_broad` splitting.
- [doc_parser.py](backend/doc_parser.py) — Deterministic HTML/CSV/PDF/OCR parsers + optional grounded Gemini Vision/Semantic extraction with quote-offset verification.

### Frontend (`frontend/src/`)
- [App.tsx](frontend/src/App.tsx) — Shell, minimal top bar, `⋮` Tools & Developer menu, URL-synced route state.
- [router.ts](frontend/src/router.ts) — Zero-dependency History API SPA router (`parseRoute`, `buildUrl`, `getDocumentTitle`).
- [components/Step1Leads.tsx](frontend/src/components/Step1Leads.tsx) & [components/AutopilotCard.tsx](frontend/src/components/AutopilotCard.tsx) — Stage 1: Investigation Queue with 3-level Autonomy Control (`Manual Co-Pilot` proposing next doc + evidence chain, `Assisted` auto-loading docs & pausing for human accusation approval, `Full Autopilot` with strict guardrails), `To Review | Fraud Leads | Cleared | All`, inline expandable rows, and API-confirmed tooltips.
- [components/AutonomySettingsModal.tsx](frontend/src/components/AutonomySettingsModal.tsx) — Settings dialog (accessible from `⋮` menu & Stage 1 `Change mode`) to configure autonomy level, auto-clear look-alikes, and ≥2 independent doc-type guardrails.
- [components/Step2RequestPBC.tsx](frontend/src/components/Step2RequestPBC.tsx) — Stage 2: Focused 1-Unit Request Gate with free-record checks and collapsible cluster entry picker.
- [components/Step3InspectEvidence.tsx](frontend/src/components/Step3InspectEvidence.tsx) & [docHighlight.ts](frontend/src/docHighlight.ts) — Stage 3: Evidence Workbench (compact verdict strip with clickable document-jump check pills + tabbed `Documents | People & Entry` rail + spacious viewer with grounded HTML/CSV/Text line highlighting, auto-scroll inside viewer, `Prev/Next` navigation, and `Highlights ON/OFF` toggle).
- [components/Step4Dossier.tsx](frontend/src/components/Step4Dossier.tsx) — Stage 4: Filed Dossiers (Conclusion → Source), full False Accusations & Withdrawn sections, and Draft Verdict builder.
- [components/DevPipelineDrawer.tsx](frontend/src/components/DevPipelineDrawer.tsx) — Mini Dev Mode showing `rows → entries → 20 detectors → fusion → VoI leads` with live ms timings & expandable sample hits.
- [components/CommandPalette.tsx](frontend/src/components/CommandPalette.tsx), [searchTerms.ts](frontend/src/searchTerms.ts) & [components/SearchMarks.tsx](frontend/src/components/SearchMarks.tsx) — `⌘K` palette with leads, file search, staff and tools; shared term matching and sky search marks.
- [components/InfoTooltip.tsx](frontend/src/components/InfoTooltip.tsx) — Accessible hover/focus tooltip component.
- [components/UtilityDrawers.tsx](frontend/src/components/UtilityDrawers.tsx) & [components/LedgerStatsModal.tsx](frontend/src/components/LedgerStatsModal.tsx) — Ledger Explorer, Company Records browser, and Ledger Statistics modal.

---

## 4. Verified Practice Benchmarks (`Anron Manufacturing, Inc.`)

- **Data reduction**: `107,930` raw lines → `45,165` journal entries → `90` raw hits across `13/20` fired detectors → `83` fused leads in `~0.44s` at `0` PBC units (`1,300:1` compression).
- **Cold-start PBC efficiency**: `5/6` culprits in **7 units (`1.40 u/culprit`)**, `6/6` culprits in **11 units (`1.83 u/culprit`)**; unseen Final 20-FP stress test: `28 → 9` units (`-68%`).
- **6/6 API-confirmed (`correct: true`) culprits**:
  1. **Clara N. Merwell** (`p-00293`, `#286351`) — Self-approved mid-month wires to own payroll account (`Lorford Counsel`).
  2. **Callum E. Northwood** (`p-00019`, `#685615`) — Fraudulent supplier `bank_notice` diversion (`Yarview Consulting Ltd`).
  3. **Emil K. Merwood** (`p-00339`, `#414196`) — Non-round inflated expense claims bunched under `$500` cliff.
  4. **Lucas K. Fairmore** (`p-00343`, `#170658`) — 2 flat-pay ghost employees (`Kenji W. Everford` & `Wei T. Cromwood`) paid into his own payroll account.
  5. **Nora S. Keston** (`p-00105`, `#903900`) — Fictitious goods receipts (`Ostmark Actuators Inc`) paid to account matching her home address.
  6. **Cyrus C. Halworth** (`p-00326`, `#361099`) — 7 exclusive direct manual wires (`Jorbrook Architects`) with spoofed manager approval (`approved as p-00197`).

---

## 5. Operational Gotchas & Verification Commands

- **DuckDB write lock**: Never run standalone scripts or test servers directly against `data/practice/ledger.duckdb` while `uvicorn` is running on port `8000`. Copy `ledger.duckdb` to a temp directory (as [scripts/run_golden_server.py](scripts/run_golden_server.py) does on port `8011`).
- **Server reload**: If `uvicorn` on port `8000` was started without `--reload`, restart it after backend or `frontend/dist` rebuilds.
- **Git hygiene**: Never commit `.env`, `data/`, `frontend/dist/`, `frontend/test-results/`, or `frontend/tests/golden-screenshots/`. Keep Playwright golden baselines (`frontend/tests/__screenshots__/`) committed; they may lag behind UI changes until a golden run is requested.
- **Server accusation gate (never bypass in UI code)**: `POST /accusations` returns `409 {code, message, blockers, engine_status}` unless the 5-slot engine has an `accusable` case on the *cited* entries, the analyzer has no blocker, and the person was not already accused. A human override needs `override_reason` (20+ chars) and is logged. The autopilot auto-files only on engine `accusable`; an unavailable engine counts as "no".
- **Login on a laptop**: without Vonage credentials, `require_auditor` signs in a browser on this machine as "Local Auditor" (and the dev-skip button works); a network visitor gets 401/403. Set `AUTH_DEV_SKIP_ENABLED=false` behind a reverse proxy, where every client looks local.
- **Kill switch persists**: the ⋮ toggle writes `data/.block_api_requests`; `BLOCK_API_REQUESTS=true` in env/.env forces it on. `engine/cortea_client.py` obeys the same switch.
- **Document requests**: max 3 entries per request, sent one entry per POST with key `sha256(dataset|entry)` (shared with the engine client) under a per-dataset lock, so nothing is paid twice.
- **Gemini runs inside the refresh**: `het_engine.refresh_after_pbc` transcribes new PDFs/images (cached in `data/<ds>/llm_cache`) before the proof rules run. Without `GEMINI_API_KEY`, receipts and payslips stay unread and S3 contradictions from them never fill.
- **File search must never call `extract_document_content` / `read_record_file`**: they can send a file to Gemini (semantic read picked by filename, Vision on PDF pages with little text). `file_search.py` uses local parsers only. (Opening a record in the drawer still goes through `read_record_file`.)
- **Never merge search terms into `doc.highlights`**: the document rail counts them and the evidence banner falls back to emerald, so a search hit would look "cleared".
- **HTML documents contain print-only running headers** that are hidden on screen. Search counts and scrolls to rendered matches only (checked in the iframe's `onLoad`). Evidence highlight counts still include hidden ones, so `Prev/Next` can land on an invisible line (open issue).
- **Plain-language map for non-technical readers**: [HOW_IT_WORKS.md](HOW_IT_WORKS.md).

### Standard Verification Commands
```bash
# 0. One command for the engine + overfitting + backend safety rules (no network; run before every merge)
.venv/bin/python eval/run_all.py

# 1. Full Backend & Analysis Merge-Safety Regression Suite (21 unittest checks, 0 API calls)
PYTHONPATH=. .venv/bin/python -m unittest tests/test_regression_suite.py -v

# 2. Backend SOTA, attribution, verdict & cold-start VoI test suite (9 tests)
PYTHONPATH=. .venv/bin/python tests/test_sota_upgrades.py

# File search unit tests (synthetic data, LLM and network trapped)
PYTHONPATH=. .venv/bin/python -m unittest tests/test_file_search.py -v

# 3. Frontend TypeScript + Vite production build
cd frontend && npm run build

# 4. ON DEMAND ONLY (slow; ask first): Playwright golden screenshot & browser-history regression suite (8 tests)
cd frontend && npm run test:golden

# 5. ON DEMAND ONLY: update golden baselines after intentional UI changes (then visually inspect the updated PNGs)
cd frontend && npm run test:golden:update
```

---

## 6. Evolution Log (Notes & Patterns Learned)
- **2026-11-28**: Adopted SOTA forensic upgrades (per-person Benefit/Knowledge/Opportunity attribution, MDL-Lite bit-surprise, Fellegi-Sunter address matching, quote-offset grounding, dynamic policy threshold parsing, covenant headroom).
- **2026-11-28**: Discovered Culprit #6 (`Cyrus C. Halworth`) via generalizable exclusive-preparer manual wire detector (`#20`) + spoofed approval override check.
- **2026-11-28**: Redesigned UI for calm editorial clarity, added History API URL routing, strict API-only `"Confirmed"` wording with `InfoTooltip`, full False Accusations reporting in Dossiers, consolidated `⋮` tools/dev menu, and live `Dev Pipeline Inspector` + Playwright golden visual regression tests.
- **2026-11-28**: Added 3-level configurable **Autonomy Settings** (`Manual Co-Pilot` with evidence-chain doc proposals & 1-click step loading, `Assisted` auto-loading docs & pausing for human accusation approval, and `Full Autopilot` with strict multi-doc guardrails) via `⋮` → `Autonomy Settings` and `/autopilot/proposal` + `/autopilot/step`, plus hard Factual-Contradiction/Keyer-Only pre-submission safety gate and collusion-safe convergence detector.
- **2026-11-29 (pre-Final audit)**: Four audits (overfitting, false-accusation/spend safety, 10x cold start, partner tracks). Renaming every person/supplier/id in practice left all 84 leads in the same ranks; the scanner follows a changed policy limit. Fixed: server-side accusation gate + duplicate check; engine verdict only from cases on the cited entries (veto wins); engine build on `final` read `data/ledger.csv` (wrong folder) and the autopilot treated "engine unavailable" as allowed; kill switch persisted and enforced in the engine client; one-entry-per-POST with stable idempotency keys and a request lock; ClickHouse SQL explorer allowed file read/write and SSRF via table functions and comment tricks (now blocked); dev skip-auth limited to this machine; Zen `set_user` signature; Gemini key moved to a header; Gemini extraction added to the post-fetch refresh; engine S4 approval checks no longer held hostage by bystander approvals (Merwood regression after 18 extra practice fetches).
- **2026-11-29 (auditor UX polish)**: Extended **Hide API Accusations & Units** to also reset the Practice header unit counter to `0 units` per fresh session (`sessionStorage`) so manual runs track exact requests made; removed duplicate `Ledger Stats` button next to `Refresh` on Stage 1 and added an `InfoTooltip` clarifying what `Refresh` does (0 metered units); added deterministic cross-document suspicious (`rose`/`amber`) and exculpatory (`emerald`) line highlighting in Stage 3 (`compute_document_highlights` + `docHighlight.ts`) with contained auto-scroll inside the iframe/text viewer, `Prev/Next` jump, and `Highlights ON/OFF` toggle. Made updating `AGENTS.md` with user decisions & rationale automatic.
- **2026-11-29 (manual multi-entry load & New doc indicators)**: Fixed Stage 2 → Stage 3 opening the old cached entry when a user manually selects additional entries; Stage 3 now opens the newly fetched/selected entry first, shows a compact **Loaded entries** switcher for multi-entry pulls, sorts newly loaded docs to the top of the rail with emerald unread **`New`** badges (cleared as each doc is viewed, plus `Mark all seen`).
- **2026-11-29 (cross-referenced docs & full-screen Person Profile)**: Included all cross-referenced cached documents (e.g., `personnel_file-p-00105.html` for home-address matches, plus engine proof-slot/KG-collision docs) directly in Stage 3's `Documents` rail with `Linked` badges and line highlights; added zero-unit `GET /api/datasets/{dataset}/staff/{person_id}` and full-screen `PersonProfileModal` accessible by clicking any person in `People & Entry`.
- **2026-11-29 (Practice clean-slate on server restart)**: Enabled `practice_clean_slate = True` by default (strictly `practice` only — `final` is never touched). Every FastAPI server restart (`_lifespan` -> `reset_practice_clean_slate()`) deletes all API-fetched practice files (`pbc_cache.db`, `pbc_docs/`, `pbc/`, `llm_cache/`, `engine.sqlite`), keeps only the free base files (`ledger.csv*`, `records.zip`, `records/`, `ledger.duckdb`), and rebuilds a base-files-only `engine.sqlite`. `AuditClueClient` isolates practice usage and accusations to the fresh session (0 units, 0 accusations, no remote old-team leakage, local fallback grading if the shared token already completed Practice with `409`), and a fresh `server_boot_id` clears stale practice-only browser storage (`vouch_cleared_practice`, session caches) on reconnect. `scripts/run_golden_server.py` explicitly sets `PRACTICE_CLEAN_SLATE=false` for populated golden screenshot tests.
- **2026-11-29 (golden tests on demand)**: The Playwright golden suite is no longer part of routine verification; run it only when the user asks, or ask first. Why: it takes a long time and the screenshots rarely get looked at.
- **2026-11-29 (full-text file search)**: Added file name + content search to `⌘K` (user's choice over a separate search view or drawer), with sky-colored marks in the opened document (user's choice: neutral, so it can't be read as evidence) and session-only document results in Hide mode (user's choice: keeps the manual unit count honest). The palette also gained ↑/↓/Enter, and opening a lead from it now counts toward the hide-mode session units like Stage 1 does. Golden tests 14–16 cover search. At that time the suite had 6 older failures (`auth.spec`, 01, 04, 05, 07, 08) that also happen without this change; baselines were not updated.
- **2026-11-29 (UI bug sweep)**: User asked to find and fix the small UI bugs. Fixed, each reproduced or traced first:
  - *Spend/filing safety*: the Assisted/Autopilot loop now stops when the Leads page unmounts (it kept sending paid steps with no Stop button); Space on `Hold to…` needs the same 800ms hold as Enter (a tap used to file); a practice case draft no longer carries into Final; the `API Blocked` switch reverts if the backend refuses; `Withdraw` needs a second, in-place `Confirm withdraw` click (no blocking popup); changing the accused person drops the other person's auto-draft; sidebar `Related` entries no longer silently join the accusation's citations (unretrieved ones open the Request Gate).
  - *Honesty/consistency*: the Fraud Leads banner counts only API-confirmed leads as linked; user-cleared leads no longer show `Evidence ready`; `Top pick` is row 1 (sort on unrounded priority); one term, **False Accusations**; ledger stats says posting days, not "time span"; `Clear Lead` only appears when the open entry belongs to that lead.
  - *Behavior*: `Inspect` opens an entry whose documents are held (new `cached_entry_ids` on `/leads`); Filed/Draft tabs no longer wipe the draft; deep-linked entry is remembered per dataset; clearing a lead no longer wipes the autopilot step log; stale dataset loads are ignored; CSV preview in Dossiers renders instead of downloading; palette staff rows open the Person Profile; ledger source/sort apply immediately with empty/error states; no flash of empty states while loading; malformed URLs no longer blank the app.
- **2026-11-29 (Final: why auto-load found little)**: 73 units, 2 accusations. Four fixes the user asked for:
  1. *Benefit check first* (`het_engine.benefit_probe_candidates`, used by `/autopilot/proposal` and `/autopilot/step`): an open engine case with S1+S3 but no S2 (acts wire, payroll, payables, expenses) gets the person's own payroll/claim entry requested **before any new lead**; it returns their personnel file to compare with the payee. The loop pauses when it completes a case (`engine_case_ready`). Why: the loader only ever took first looks, so cases sat at 4 of 5 boxes.
  2. *Sticky "rare act"* (`rare_sticky` in `detect_docs`): a field once judged rare stays rare unless it turns routine. Why: requested documents are a biased sample; fetching 12 ghost payrolls pushed "Changed by" to 50% and 7 ghosts lost their evidence.
  3. *Theft over rule-breaking*: sole preparer of every wire to an unlisted payee is no longer "routine" when listed payees almost never have one preparer (measured each run: 0 of 135 on Final); new SoD rule `setup_payee_and_prepared`; new veto `veto_paid_supplier_own_account` (manual wire settling a real, singly paid invoice into the supplier's own master account). `write_leads` now replaces a pattern's superseded free kind.
  4. *Reversal veto*: a sale reversed in a later quarter after the person's incentive counted it is not a correction; stale vetoes are deleted when their check runs clear.
  5. *Never shipped, then reversed* (`invoiced_not_shipped_reversed`, S3): a goods invoice whose dispatch record has no ship date and that a later ledger entry reverses. Exempt from the "fires on most entries = format artefact" suppression, because it needs an independent ledger reversal and the held invoices were chosen for looking suspicious. Closed Chloe Marlstead and Tomas Fairstead. Early billing that ships later or gets paid stays clear.
  - Final outcome: 9 filed (Weswell, Halbrook, Whitley, Garworth, Radman, Thornton, Marlstead, Fairstead, Fairwood) at about 103 units. Benefit checks that found no link: the unlisted-payee wire preparers (Greenton, Aldwell, Everworth, Cromman, Everwell) and Whitford (Marham).
  - Pitfall: the live engine DB keeps old rows until `python -m engine.detect_free final` and `python -m engine.detect_docs final` run with the new code (server stopped), then restart the server. `npm run build` needs Node 20+ (`PATH=/opt/homebrew/bin:$PATH`); nvm's Node 18 fails on TypeScript.
- **Pitfalls**: never put `dossierMode` back into the stage `key` in `App.tsx` (it remounts `Step4Dossier` and wipes the draft; the form is now cleared explicitly after filing). Any long-running client loop needs an unmount cleanup. Open: the draft's typed reasoning and chosen person are still lost when you leave Stage 4 for another stage; `test_regression_suite.py` has failures that also occur without the UI sweep (3 on `352ce1b` with the local practice data; Cyrus C. Halworth rates `suspect`, not `strong_suspect`).
