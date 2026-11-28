# Vonage OAuth Central Auditor Login — Merge & Integration Guide

> [!CAUTION]
> **INSTRUCTIONS FOR MERGING AGENTS / DEVELOPERS — DO NOT MERGE THIS FILE!**
>
> This file (`VONAGE_OAUTH_MERGE_NOTES.md`) exists **only** on branch `vonage-oauth` as temporary merge guidance.
> **Do NOT include `VONAGE_OAUTH_MERGE_NOTES.md` in the merged target branch** (`dominik`, `main`, etc.).
>
> When merging `vonage-oauth` into your target branch, remove this file before committing the merge:
> ```bash
> git merge --no-commit --no-ff vonage-oauth
> git rm -f VONAGE_OAUTH_MERGE_NOTES.md
> # resolve any conflicts using the instructions below, then:
> git commit -m "Merge branch 'vonage-oauth': add Vonage OAuth central auditor login"
> ```
> If the merge already created a merge commit, immediately remove it with `git rm VONAGE_OAUTH_MERGE_NOTES.md && git commit --amend --no-edit` (or a follow-up removal commit).

---

## 1. What This Branch Achieves

Adds a **central OAuth 2.0 + Vonage Verify v2 login layer** to ForensicPulse so that **every user must authenticate with the `auditor` role** before accessing any platform UI or API endpoint:

1. **Central OAuth 2.0 (Authorization Code + PKCE) backed by Vonage Verify API v2**:
   - Supports **4 Vonage Verify v2 channels**: `sms`, `voice`, `whatsapp`, and `email`.
   - Supports **both** Vonage credential formats automatically:
     - **JWT auth** (`VONAGE_APPLICATION_ID` + `VONAGE_PRIVATE_KEY_PATH` or inline `VONAGE_PRIVATE_KEY`)
     - **Basic auth** (`VONAGE_API_KEY` + `VONAGE_API_SECRET`)
   - Flow: `POST /api/auth/oauth/authorize` (starts Vonage Verify v2 + stores PKCE challenge/state) → `POST /api/auth/oauth/verify` (checks OTP with Vonage, mints single-use 60s authorization code) → `POST /api/auth/oauth/token` (verifies PKCE `code_verifier`, issues HS256 OAuth Bearer JWT with `role: "auditor"` and sets an `HttpOnly; SameSite=Lax` cookie `fp_session`).
2. **Strict Backend RBAC Enforcement**:
   - Every platform API route (`/api/status` and all `/api/datasets/**`, including `/documents/{id}/raw`) requires a valid signed token with `role == "auditor"` via FastAPI's `Depends(require_auditor)`.
   - Unauthenticated requests get `401 Unauthorized`; non-auditor role claims get `403 Forbidden`.
   - Accepts either `Authorization: Bearer <token>` OR the `fp_session` `HttpOnly` cookie (so inline `<iframe>`/`<img>` document previews stay authenticated without leaking tokens into URLs).
   - Logout (`/api/auth/logout`) persists revoked token `jti`s and login/logout audit events in SQLite (`data/auth_audit.db`).
   - Everyone who verifies receives `role: "auditor"` by default; setting `AUDITOR_ALLOWLIST` in `.env` restricts access to listed E.164 phone numbers / emails.
3. **Frontend Central Login Gate & Dev Side Door**:
   - Unauthenticated visitors on any route (including deep links like `/practice/inspect/GJ-...`) are gated behind `<AuditorLogin />` and land right back on their requested route immediately upon login.
   - Authenticated header displays the current Auditor badge and a **Sign out** button.
   - Includes a development side-door **`Skip auth`** button pinned in the **bottom left** (`fixed bottom-4 left-4`), backed by `POST /api/auth/dev-skip` (still mints a real signed `auditor` JWT + cookie). Controlled by `AUTH_DEV_SKIP_ENABLED` (`true` by default for dev; set `false` to disable/hide in production).

---

## 2. File-by-File Change Manifest

### New Files
| File | Purpose |
|---|---|
| `backend/vonage_client.py` | Thin `httpx`-based Vonage Verify v2 REST client (`sms`, `voice`, `whatsapp`, `email`), supporting JWT (`RS256`) & Basic auth plus `AUTH_SANDBOX_MODE`. |
| `backend/auth.py` | Central OAuth 2.0 + PKCE + Auditor RBAC service, `require_auditor` FastAPI dependency, SQLite revocation/audit log (`data/auth_audit.db`), and `/api/auth/*` router. |
| `frontend/src/components/AuditorLogin.tsx` | Central Auditor login UI (4-channel Vonage Verify v2 flow + bottom-left `Skip auth` dev side door). |
| `.env.example` | Documents all Cortea, Gemini, Vonage Verify v2, and OAuth session environment variables. |
| `tests/test_auth.py` | Backend unit/integration suite covering `401`/`403` enforcement, JWT & Basic Vonage headers, full PKCE OAuth flow, WhatsApp/Email flows, logout revocation, dev-skip toggle, and allowlist. |
| `frontend/tests/auth.spec.ts` | Playwright browser spec verifying login gate blocking, bottom-left `Skip auth` position & login, reload cookie persistence, and sign out. |
| `VONAGE_OAUTH_MERGE_NOTES.md` | **DO NOT MERGE** — delete before finalizing the merge. |

### Modified Files
| File | What Changed |
|---|---|
| `pyproject.toml` & `uv.lock` | Added `pyjwt[crypto]>=2.10.1` (for Vonage RS256 JWTs and OAuth Bearer HS256 JWTs). |
| `.gitignore` | Added `*.key` and `*.pem` so Vonage private keys are never committed. |
| `backend/config.py` | Added `vonage_*`, `auth_*`, `auditor_allowlist`, and `cors_origins` settings (plus `cors_origins_list` & `auditor_allowlist_set` properties). |
| `backend/main.py` | Mounted `auth_router`; moved `/api/status` and all `/api/datasets/**` endpoints onto `protected = APIRouter(dependencies=[Depends(require_auditor)])`; switched CORS from `allow_origins=["*"]` to `settings.cors_origins_list` so credentialed cookies work. |
| `frontend/src/types.ts` | Added `VonageChannel`, `AuditorUser`, `AuthConfig`, `OAuthAuthorizeResponse`, `OAuthVerifyResponse`, `OAuthTokenResponse`. |
| `frontend/src/api.ts` | Added `credentials: 'include'`, in-memory Bearer token helper (`setAuthToken`), global `401` callback (`setUnauthorizedHandler`), Web Crypto PKCE helper (`generatePkcePair`), and `api.auth.*` methods. |
| `frontend/src/App.tsx` | Checks `api.auth.getConfig()` & `api.auth.me()` on mount, renders `<AuditorLogin />` until authenticated, delays dataset loading until `auditor` is present, and adds the Auditor pill + Sign out button to the header. |
| `frontend/src/components/Step3InspectEvidence.tsx` & `Step4Dossier.tsx` | Added `{ credentials: 'include' }` to direct `fetch(api.documentRawUrl(...))` calls so raw HTML document previews always send the `fp_session` cookie. |
| `tests/test_e2e.py` & `frontend/tests/golden.spec.ts` | Added auditor authentication setup via `/api/auth/dev-skip` so existing E2E and Playwright golden tests pass with auth enforced. |

---

## 3. Merge Instructions for an Agent

If the target branch has diverged from `dominik` (`89f648e`), follow these rules when resolving conflicts:

1. **Drop this file**: Run `git rm -f VONAGE_OAUTH_MERGE_NOTES.md` before finishing the merge commit.
2. **`backend/main.py`**:
   - Keep `app.include_router(auth_router)` and `protected = APIRouter(dependencies=[Depends(require_auditor)])` (included before the SPA catch-all route).
   - **Critical**: Any *new* API routes added on the target branch MUST use `@protected.get/post/put/delete(...)` instead of `@app.*` (only `/api/health`, `/api/auth/*`, and the SPA catch-all remain on `app`).
   - Keep `CORSMiddleware` using `allow_origins=settings.cors_origins_list` with `allow_credentials=True` (never revert to `allow_origins=["*"]` with `allow_credentials=True`, as browsers reject cookies under wildcard CORS).
3. **`frontend/src/App.tsx` & `frontend/src/api.ts`**:
   - Keep the auth bootstrap (`api.auth.getConfig()` + `api.auth.me()`), the `if (!auditor) return <AuditorLogin ... />` gate, and the `if (!auditor) return;` guard on dataset loading.
   - Keep `credentials: 'include'` on `apiFetch` and on any direct `fetch()` calls to `/api/...` (such as raw document previews).
   - Keep the Auditor badge + Sign out button in the top header.
4. **Dependencies**:
   - Ensure `pyjwt[crypto]>=2.10.1` stays in `pyproject.toml`, and run `uv sync --python .venv/bin/python` if `uv.lock` had conflicts.
5. **Secrets hygiene**:
   - Never commit `.env`, `*.key`, or `*.pem`. Ensure `.env.example` stays free of real secrets.

---

## 4. Environment Configuration & Post-Merge Verification

Configure `.env` (copied from `.env.example`) with **either**:
- `VONAGE_API_KEY` + `VONAGE_API_SECRET` (single-quote if secret contains `$`), **or**
- `VONAGE_APPLICATION_ID` + `VONAGE_PRIVATE_KEY_PATH` (or `VONAGE_PRIVATE_KEY`),
- plus `AUTH_SECRET_KEY` (e.g. `openssl rand -hex 32`) and `AUTH_DEV_SKIP_ENABLED=true|false`.

Run after merging:
```bash
# 1. Backend auth tests
PYTHONPATH=. .venv/bin/python tests/test_auth.py

# 2. Frontend typecheck + production bundle
cd frontend && npm run build

# 3. Optional: Playwright auth test (requires `npx playwright install`)
cd frontend && npx playwright test tests/auth.spec.ts
```
