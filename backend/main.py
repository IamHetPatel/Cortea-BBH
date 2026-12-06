"""Vouch API: assembles the routers, security middleware and the built frontend into one FastAPI app."""
from __future__ import annotations

# Aikido Zen is bootstrapped before any HTTP or SQL module is imported, so its runtime protection covers every sink.
from backend import security_zen

security_zen.bootstrap_zen()

import uuid  # noqa: E402
from contextlib import asynccontextmanager  # noqa: E402
from pathlib import Path  # noqa: E402
from typing import Any  # noqa: E402

from fastapi import FastAPI, HTTPException  # noqa: E402
from fastapi.middleware.cors import CORSMiddleware  # noqa: E402
from fastapi.responses import FileResponse, HTMLResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

from backend.api import (  # noqa: E402
    accusations,
    autopilot,
    common,
    datasets,
    documents,
    ledger,
    partners,
    people,
    proof_engine,
    records,
    system,
    telemetry,
)
from backend.auth import auth_router  # noqa: E402
from backend.config import settings  # noqa: E402
from backend.practice_reset import reset_practice_clean_slate  # noqa: E402


@asynccontextmanager
async def _lifespan(_app: FastAPI):  # type: ignore[no-untyped-def]
    common.SERVER_BOOT_ID = uuid.uuid4().hex
    if settings.practice_clean_slate:
        reset_practice_clean_slate()
    yield


app = FastAPI(
    title="Vouch API",
    version="1.2.0",
    description="Forensic audit workbench: ranked fraud leads from the ledger, metered document requests, a five-slot "
    "proof engine and a server-side gate in front of every accusation.",
    lifespan=_lifespan,
)

security_zen.attach_fastapi_middleware(app)


@app.middleware("http")
async def _zen_identity(request, call_next):  # type: ignore[no-untyped-def]
    """Tell Aikido Zen who is calling. Added after the Zen middleware, so it runs first (outer layer) and Zen's
    per-user attack reports and rate limits see the signed-in auditor."""
    if security_zen.is_active():
        from backend.auth import auth_service, extract_token_from_request

        token = extract_token_from_request(request)
        if token:
            try:
                user = auth_service.verify_access_token(token)
                security_zen.bind_auditor_identity(user.sub, user.name)
            except Exception:  # noqa: BLE001 - an invalid token is handled by require_auditor
                pass
    return await call_next(request)


app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins_list,
    allow_origin_regex=r"^https?://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(auth_router)
for _router in (
    system.public_router,
    system.router,
    datasets.router,
    ledger.router,
    records.router,
    documents.router,
    people.router,
    telemetry.router,
    accusations.router,
    autopilot.router,
    proof_engine.router,
    partners.router,
):
    app.include_router(_router)


# The built frontend (frontend/dist), served from the same origin; any non-API path falls back to index.html so
# client-side routes such as /final/inspect/<entry> survive a refresh.
FRONTEND_DIST = Path(__file__).resolve().parent.parent / "frontend" / "dist"
if FRONTEND_DIST.exists():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    def serve_spa(full_path: str) -> Any:
        if full_path.startswith("api/"):
            raise HTTPException(status_code=404, detail="API endpoint not found")
        target = (FRONTEND_DIST / full_path).resolve()
        if target.is_file() and target.is_relative_to(FRONTEND_DIST.resolve()):
            return FileResponse(target)
        index_html = FRONTEND_DIST / "index.html"
        if index_html.exists():
            return HTMLResponse(index_html.read_text(encoding="utf-8"))
        raise HTTPException(status_code=404, detail="Frontend not built")
