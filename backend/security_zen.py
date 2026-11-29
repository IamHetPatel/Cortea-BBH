"""Aikido Zen runtime in-app firewall integration for ForensicPulse FastAPI backend.

Mirrors `engine/secure.py` for the FastAPI/Starlette server:
- Loads AIKIDO_TOKEN / AIKIDO_BLOCK / AIKIDO_ZEN_ENABLED / AIKIDO_DEBUG from `.env`
  BEFORE framework & HTTP/SQL modules initialize.
- Calls `aikido_zen.protect()` and attaches `AikidoFastAPIMiddleware` when `aikido_zen`
  is installed and either `AIKIDO_TOKEN` is configured or `AIKIDO_ZEN_ENABLED=true`.
- Ties authenticated Vonage OAuth auditor identities into `aikido_zen.set_user()`
  for per-user runtime rate limiting and incident tracing.
- Gracefully stays in standby if `aikido_zen` is uninstalled or no token is configured
  (so unit tests and offline local runs never block or phone home unexpectedly).
"""
from __future__ import annotations

import logging
import os
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

ROOT_DIR = Path(__file__).resolve().parent.parent
_ZEN_ENV_KEYS = ("AIKIDO_TOKEN", "AIKIDO_BLOCK", "AIKIDO_DEBUG", "AIKIDO_ZEN_ENABLED")

_STATE: dict[str, Any] = {
    "installed": False,
    "version": None,
    "active": False,
    "middleware_attached": False,
    "mode": "standby",
    "token_configured": False,
    "error": None,
}


def _load_env_vars(env_file: Path = ROOT_DIR / ".env") -> None:
    if not env_file.exists():
        return
    try:
        for raw in env_file.read_text(encoding="utf-8").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip("'\"")
            if key in _ZEN_ENV_KEYS and val and not os.environ.get(key):
                os.environ[key] = val
    except OSError:
        pass


def bootstrap_zen() -> dict[str, Any]:
    """Initialize Aikido Zen early (call at the very top of backend/main.py)."""
    _load_env_vars()
    if "AIKIDO_TOKEN" in os.environ and not os.environ["AIKIDO_TOKEN"].strip():
        del os.environ["AIKIDO_TOKEN"]   # protect() refuses an empty token string; no token = local-only mode
    token_set = bool(os.environ.get("AIKIDO_TOKEN", "").strip())
    explicitly_enabled = os.environ.get("AIKIDO_ZEN_ENABLED", "").strip().lower() in ("1", "true", "yes")
    blocking = os.environ.get("AIKIDO_BLOCK", "").strip().lower() in ("1", "true", "yes")

    _STATE["token_configured"] = token_set
    try:
        import aikido_zen  # type: ignore[import-not-found]

        _STATE["installed"] = True
        _STATE["version"] = getattr(aikido_zen, "PKG_VERSION", "installed")
    except ImportError:
        _STATE["installed"] = False
        _STATE["active"] = False
        _STATE["mode"] = "not_installed"
        return dict(_STATE)

    if not (token_set or explicitly_enabled):
        _STATE["active"] = False
        _STATE["mode"] = "standby"
        return dict(_STATE)

    try:
        aikido_zen.protect()
        _STATE["active"] = True
        _STATE["mode"] = "blocking" if blocking else "detect_only"
        _STATE["error"] = None
        log.info(
            "Aikido Zen firewall active (version=%s, mode=%s, reporting=%s)",
            _STATE["version"],
            _STATE["mode"],
            "cloud" if token_set else "local_only",
        )
    except Exception as exc:  # noqa: BLE001
        _STATE["active"] = False
        _STATE["mode"] = "error"
        _STATE["error"] = str(exc)
        log.warning("Aikido Zen protect() failed cleanly: %s", exc)
    return dict(_STATE)


def attach_fastapi_middleware(app: Any) -> bool:
    """Attach AikidoFastAPIMiddleware when Aikido Zen is active."""
    if not _STATE.get("active"):
        return False
    try:
        from aikido_zen.middleware import AikidoFastAPIMiddleware  # type: ignore[import-not-found]

        app.add_middleware(AikidoFastAPIMiddleware)
        _STATE["middleware_attached"] = True
        return True
    except Exception as exc:  # noqa: BLE001
        log.warning("Could not attach AikidoFastAPIMiddleware: %s", exc)
        return False


def bind_auditor_identity(user_id: str, name: str) -> None:
    """Bind the Vonage-verified auditor identity to Aikido Zen's active request context."""
    if not _STATE.get("active"):
        return
    try:
        import aikido_zen  # type: ignore[import-not-found]

        aikido_zen.set_user({"id": user_id, "name": name})   # aikido_zen 1.2.x takes one dict
    except Exception as exc:  # noqa: BLE001
        log.debug("Aikido Zen set_user failed: %s", exc)


def is_active() -> bool:
    return bool(_STATE.get("active"))


def get_zen_status() -> dict[str, Any]:
    return {
        "installed": bool(_STATE["installed"]),
        "version": _STATE["version"],
        "active": bool(_STATE["active"]),
        "middleware_attached": bool(_STATE["middleware_attached"]),
        "mode": _STATE["mode"],
        "token_configured": bool(_STATE["token_configured"]),
        "error": _STATE["error"],
    }
