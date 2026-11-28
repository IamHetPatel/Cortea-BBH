"""TICKMARK FastAPI application mounting all audit workbench APIs and built React SPA."""

from __future__ import annotations

from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from tickmark.config import get_settings
from tickmark.web.backend.routes import accusations, cases, pbc, render, triage

app = FastAPI(title="TICKMARK Forensic Audit Workbench", version="0.1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "http://localhost:8000", "http://127.0.0.1:8000"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(triage.router)
app.include_router(cases.router)
app.include_router(pbc.router)
app.include_router(render.router)
app.include_router(accusations.router)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok", "service": "tickmark"}


# Serve built React SPA if present
_DIST_DIR = get_settings().repo_root / "web" / "frontend" / "dist"
if _DIST_DIR.exists():
    assets_dir = _DIST_DIR / "assets"
    if assets_dir.exists():
        app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

    @app.get("/{full_path:path}")
    def serve_spa(full_path: str):
        candidate = _DIST_DIR / full_path
        if full_path and candidate.is_file():
            return FileResponse(str(candidate))
        return FileResponse(str(_DIST_DIR / "index.html"))
