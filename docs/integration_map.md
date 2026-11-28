# Engine ↔ Frontend Integration Map

## 1. Engine Entry Points & HTTP API (`engine/api.py`)
- **Offline CLI pipeline** (Python 3.11+, stdlib + SQLite at `data/<dataset>/engine.sqlite`): `engine.load`, `engine.docparse`, `engine.llm --extract`, `engine.detect_free`, `engine.detect_docs`, `engine.evidence`, `engine.planner`.
- **HTTP JSON API** (`python3 -m engine.api <dataset> --port 8800`, localhost CORS only):
  - Existing: `GET /api/health`, `/api/summary`, `/api/hypotheses`, `/api/hypotheses/{id}`, `/api/persons/{id}`, `/api/entries/{entry_number}`, `/api/documents/{id}`, `/api/documents/{id}/raw` (`CSP: sandbox`), `/api/plan?n=`, `/api/graph?hypothesis={id}`, `POST /api/hypotheses/{id}/reasoning?draft=1`.
  - Added for UI integration (in `engine/api.py`): `GET /api/entries` (paged/filtered ledger, max 200/page, never ships full ~1M lines), `GET /api/monthly-volume` (13-month real debit volume), `GET /api/persons` (directory with prepared/approved counts), `GET /api/accusations`, `POST /api/pbc` (cache-first, max 3 IDs, Idempotency-Key, 60/min & 4-in-flight guard, requires `--live` on server), `POST /api/accuse` & `DELETE /api/accuse/{id}` (Final withdraw, requires `--live`).

## 2. UI Type → Engine Mapping (`web/src/api/types.ts` ↔ `engine/api.py`)
| Frontend Type | Engine Source Endpoint & Fields | Status |
|---|---|---|
| `LedgerSummary` | `GET /api/summary` + `GET /api/monthly-volume` (`entries`, `persons`, monthly volume) | Needs mapping |
| `Usage` | `GET /api/summary` (`units_spent`, `entries_with_documents`, `entries`) + server rate-limit state | Needs mapping |
| `Person` / Leads | `GET /api/hypotheses` (`person`, `score_db`, `probability`, `slots`, `status`, `vetoes`) + `GET /api/persons` | Needs mapping |
| `Signal` | `GET /api/hypotheses/{id}` → `evidence[]` (`kind`, `weight_db`, `counted_db`, `slot`, `entry_number`, `document_id`, `note`) | Needs mapping |
| `CoActorSummary` ("Why not them") | `GET /api/hypotheses/{id}` → `role_records[]` (`person`, `role_on_case`, `verdict`, `reason`) | Ready |
| `LedgerRowSummary` | `GET /api/entries?page=&limit=&q=&source=&filter=` (SQLite `entry` table, paged) | Needs endpoint |
| `Doc` & `ExtractedFact` | `GET /api/documents/{id}` (`document.content_sha`, `raw_url`, `fields[]`) + `GET /api/documents/{id}/raw` | Ready |
| `RequestPlan` / Queue | `GET /api/plan?n=15` (`engine.planner.plan`: entry, hypothesis, slot, reason) | Ready |
| `Accusation` | `POST /api/hypotheses/{id}/reasoning?draft=1` + `GET/POST/DELETE /api/accuse` via `cortea_client` | Needs endpoint |
| `ActivityEvent` | `request_log` + `evidence.created_at` (no dedicated audit-log table) | Engine gap (explicit empty/log notice) |
| `RelationshipGraph` | `GET /api/graph?hypothesis={id}` (`nodes[]`, `edges[]`) | Ready |

## 3. Partner Technologies Audit (Code vs Docs)
| Partner | Status in Code | Location / Notes |
|---|---|---|
| **Gemini (Google DeepMind)** | **Wired in code** | `engine/llm.py` (`gemini-4-hydrogen` PDF/image double-read OCR, `gemini-4-neon` reasoning rewrite, REST + `llm_cache/`) |
| **Aikido** | **External repo scanner** | Not imported in code; GitHub repo SAST/SCA/secrets scan documented in `docs/80_partner_tech.md` |
| **ClickHouse** | **Docs / `.env.example` only** | Not imported in `engine/`; engine uses stdlib `sqlite3` (`engine/db.py`) |
| **Vonage Verify v2** | **Docs / `.env.example` only** | Not imported in `engine/`; planned 2FA sign-off for accusations |
| **Gradium / Tavily** | **Explicitly skipped** | Excluded in `docs/80_partner_tech.md` |

## 4. Engine Code Not Used Directly by the UI
- Offline CLI pipeline modules (run ahead of serving, not called per HTTP request): `engine/load.py`, `engine/docparse.py`, `engine/detect_free.py`, `engine/detect_docs.py`, `engine/acts.py`.
- CLI-only test/evaluation scripts: `tests/test_*.py` (340 unit tests).
