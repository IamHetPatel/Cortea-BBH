"""Central OAuth 2.0 + Vonage Verify v2 Auditor Authentication Layer."""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
import secrets
import sqlite3
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from backend.config import Settings, settings
from backend.vonage_client import VonageChannel, VonageVerifyClient, VonageVerifyError

logger = logging.getLogger(__name__)

SESSION_COOKIE_NAME = "fp_session"
AUDITOR_ROLE: Literal["auditor"] = "auditor"
AUDITOR_SCOPE = "auditor:read auditor:pbc auditor:accuse"

_CHALLENGE_TTL_SECONDS = 300
_AUTH_CODE_TTL_SECONDS = 60
_RATE_LIMIT_WINDOW_SECONDS = 600
_RATE_LIMIT_MAX_STARTS = 5


def normalize_e164(raw: str) -> str:
    """Normalize and validate an E.164 international phone number."""
    cleaned = re.sub(r"[\s().-]+", "", (raw or "").strip())
    if cleaned.startswith("00"):
        cleaned = "+" + cleaned[2:]
    if not re.fullmatch(r"\+[1-9]\d{7,14}", cleaned):
        raise HTTPException(
            status_code=400,
            detail="Phone number must be in international E.164 format (e.g. +491701234567).",
        )
    return cleaned


def normalize_email(raw: str) -> str:
    cleaned = (raw or "").strip().lower()
    if not re.fullmatch(r"[^@\s]+@[^@\s]+\.[^@\s]+", cleaned):
        raise HTTPException(
            status_code=400,
            detail="Please enter a valid email address (e.g. auditor@firm.com).",
        )
    return cleaned


def mask_phone(phone_e164: str) -> str:
    if not phone_e164:
        return ""
    if len(phone_e164) <= 6:
        return phone_e164
    return f"{phone_e164[:4]}{'*' * (len(phone_e164) - 6)}{phone_e164[-2:]}"


def mask_email(email: str) -> str:
    if "@" not in email:
        return email
    local, domain = email.split("@", 1)
    if len(local) <= 2:
        masked_local = local[0] + "*" * max(1, len(local) - 1)
    else:
        masked_local = f"{local[:2]}{'*' * min(6, len(local) - 2)}"
    return f"{masked_local}@{domain}"


def compute_pkce_s256(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


@dataclass
class PendingChallenge:
    request_id: str
    state: str
    name: str
    email: str
    phone: str
    channel: VonageChannel
    code_challenge: str | None
    code_challenge_method: str
    created_at: float
    expires_at: float


@dataclass
class IssuedAuthCode:
    code: str
    state: str
    name: str
    email: str
    phone: str
    channel: VonageChannel
    vonage_request_id: str
    code_challenge: str | None
    code_challenge_method: str
    expires_at: float


class AuditorUser(BaseModel):
    sub: str
    name: str
    email: str
    phone: str
    role: Literal["auditor"] = AUDITOR_ROLE
    scope: str = AUDITOR_SCOPE
    amr: list[str] = Field(default_factory=lambda: ["vonage_verify_v2"])
    jti: str
    iat: int
    exp: int


class OAuthAuthorizeRequest(BaseModel):
    name: str = Field(..., min_length=2, max_length=120)
    email: str = Field(default="", max_length=180)
    phone: str = Field(default="", max_length=32)
    channel: VonageChannel = "sms"
    state: str = Field(default="", max_length=128)
    code_challenge: str | None = Field(default=None, max_length=128)
    code_challenge_method: Literal["S256", "plain"] = "S256"


class OAuthVerifyRequest(BaseModel):
    request_id: str = Field(..., min_length=4, max_length=128)
    state: str = Field(default="", max_length=128)
    code: str = Field(..., min_length=4, max_length=10)


class OAuthTokenRequest(BaseModel):
    grant_type: Literal["authorization_code"] = "authorization_code"
    code: str = Field(..., min_length=8, max_length=256)
    code_verifier: str | None = Field(default=None, max_length=256)


class OAuthResendRequest(BaseModel):
    request_id: str = Field(..., min_length=4, max_length=128)
    state: str = Field(default="", max_length=128)
    channel: VonageChannel | None = None


class DevSkipRequest(BaseModel):
    name: str = Field(default="Dev Auditor", min_length=2, max_length=120)
    email: str = Field(default="dev.auditor@forensicpulse.local", max_length=180)


class AuthService:
    """Central OAuth 2.0 + Vonage Verify v2 service enforcing Auditor RBAC."""

    def __init__(
        self,
        cfg: Settings | None = None,
        vonage_client: VonageVerifyClient | None = None,
        db_path: Path | None = None,
    ) -> None:
        self._cfg = cfg or settings
        self.vonage = vonage_client or VonageVerifyClient(self._cfg)
        self._lock = threading.Lock()
        self._ephemeral_secret: str | None = None
        self._pending: dict[str, PendingChallenge] = {}
        self._auth_codes: dict[str, IssuedAuthCode] = {}
        self._rate_limits: dict[str, list[float]] = {}

        if db_path is None:
            self._cfg.data_dir.mkdir(parents=True, exist_ok=True)
            db_path = self._cfg.data_dir / "auth_audit.db"
        self._db_path = db_path
        self._init_db()

    def _init_db(self) -> None:
        self._db_path.parent.mkdir(parents=True, exist_ok=True)
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS revoked_tokens (
                    jti TEXT PRIMARY KEY,
                    revoked_at INTEGER NOT NULL,
                    exp INTEGER NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS audit_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    created_at INTEGER NOT NULL,
                    event_type TEXT NOT NULL,
                    sub TEXT,
                    name TEXT,
                    phone TEXT,
                    role TEXT,
                    detail TEXT
                )
                """
            )
            conn.commit()

    def _signing_secret(self) -> str:
        configured = self._cfg.auth_secret_key.strip()
        if configured:
            return configured
        if self._ephemeral_secret is None:
            self._ephemeral_secret = secrets.token_urlsafe(48)
            logger.warning(
                "AUTH_SECRET_KEY is not set; using an ephemeral in-memory secret. "
                "Set AUTH_SECRET_KEY in .env to keep auditor sessions valid across restarts."
            )
        return self._ephemeral_secret

    def _log_event(
        self,
        event_type: str,
        sub: str = "",
        name: str = "",
        phone: str = "",
        role: str = AUDITOR_ROLE,
        detail: str = "",
    ) -> None:
        try:
            with sqlite3.connect(str(self._db_path)) as conn:
                conn.execute(
                    "INSERT INTO audit_events (created_at, event_type, sub, name, phone, role, detail) VALUES (?, ?, ?, ?, ?, ?, ?)",
                    (int(time.time()), event_type, sub, name, phone, role, detail),
                )
                conn.commit()
        except Exception as exc:
            logger.warning("Failed to write auth audit event: %s", exc)

    def list_audit_events(self, limit: int = 50) -> list[dict[str, Any]]:
        limit = max(1, min(200, limit))
        with sqlite3.connect(str(self._db_path)) as conn:
            rows = conn.execute(
                "SELECT id, created_at, event_type, sub, name, phone, role, detail "
                "FROM audit_events ORDER BY id DESC LIMIT ?",
                (limit,),
            ).fetchall()
        return [
            {
                "id": r[0],
                "created_at": r[1],
                "event_type": r[2],
                "sub": r[3],
                "name": r[4],
                "phone": r[5],
                "role": r[6],
                "detail": r[7],
            }
            for r in rows
        ]

    def _is_revoked(self, jti: str) -> bool:
        with sqlite3.connect(str(self._db_path)) as conn:
            row = conn.execute("SELECT 1 FROM revoked_tokens WHERE jti = ?", (jti,)).fetchone()
            return row is not None

    def revoke_token(self, token: str) -> None:
        try:
            claims = jwt.decode(
                token,
                self._signing_secret(),
                algorithms=["HS256"],
                options={"verify_exp": False},
            )
        except jwt.PyJWTError:
            return
        jti = str(claims.get("jti") or "")
        if not jti:
            return
        exp = int(claims.get("exp") or (time.time() + self._cfg.auth_token_ttl_seconds))
        with sqlite3.connect(str(self._db_path)) as conn:
            conn.execute(
                "INSERT OR REPLACE INTO revoked_tokens (jti, revoked_at, exp) VALUES (?, ?, ?)",
                (jti, int(time.time()), exp),
            )
            # Prune expired revocations lazily
            conn.execute("DELETE FROM revoked_tokens WHERE exp < ?", (int(time.time()) - 3600,))
            conn.commit()
        self._log_event(
            "logout",
            sub=str(claims.get("sub") or ""),
            name=str(claims.get("name") or ""),
            phone=str(claims.get("phone") or ""),
            role=str(claims.get("role") or ""),
            detail=f"jti={jti}",
        )

    def _check_allowlist(self, phone_e164: str, email: str) -> None:
        allowlist = self._cfg.auditor_allowlist_set
        if not allowlist:
            return
        normalized_allow = {item.lower() for item in allowlist}
        if (phone_e164 and phone_e164.lower() in normalized_allow) or (email and email.lower() in normalized_allow):
            return
        self._log_event(
            "authorize_denied_allowlist",
            phone=mask_phone(phone_e164) if phone_e164 else mask_email(email),
            detail="Not on AUDITOR_ALLOWLIST",
        )
        raise HTTPException(
            status_code=403,
            detail="This account is not registered as an authorized auditor.",
        )

    def _enforce_rate_limit(self, target_key: str) -> None:
        if self._cfg.auth_sandbox_mode:
            return
        now = time.time()
        with self._lock:
            history = [t for t in self._rate_limits.get(target_key, []) if now - t < _RATE_LIMIT_WINDOW_SECONDS]
            if len(history) >= _RATE_LIMIT_MAX_STARTS:
                raise HTTPException(
                    status_code=429,
                    detail="Too many verification requests for this destination. Please wait a few minutes.",
                )
            history.append(now)
            self._rate_limits[target_key] = history

    def _prune_expired(self) -> None:
        now = time.time()
        for k in [k for k, v in self._pending.items() if v.expires_at < now]:
            self._pending.pop(k, None)
        for k in [k for k, v in self._auth_codes.items() if v.expires_at < now]:
            self._auth_codes.pop(k, None)

    def get_public_config(self) -> dict[str, Any]:
        return {
            "provider": "vonage_verify_v2",
            "auth_mode": self.vonage.auth_mode(),
            "vonage_configured": self.vonage.is_configured(),
            "channels": ["sms", "voice", "whatsapp", "email"],
            "code_length": max(4, min(10, int(self._cfg.vonage_code_length or 6))),
            "required_role": AUDITOR_ROLE,
            "allowlist_enforced": bool(self._cfg.auditor_allowlist_set),
            "dev_skip_enabled": bool(self._cfg.auth_dev_skip_enabled),
            "sandbox_mode": bool(self._cfg.auth_sandbox_mode),
        }

    def start_oauth_authorize(self, body: OAuthAuthorizeRequest) -> dict[str, Any]:
        name = body.name.strip()
        email = ""
        phone_e164 = ""
        if body.channel == "email":
            email = normalize_email(body.email)
            if body.phone.strip():
                phone_e164 = normalize_e164(body.phone)
        else:
            phone_e164 = normalize_e164(body.phone)
            if body.email.strip():
                email = normalize_email(body.email)

        self._check_allowlist(phone_e164, email)
        rate_key = email if body.channel == "email" else phone_e164
        self._enforce_rate_limit(rate_key)

        try:
            started = self.vonage.start_verification(
                phone_e164=phone_e164 or None,
                channel=body.channel,
                email=email or None,
            )
        except VonageVerifyError as exc:
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

        state = body.state.strip() or secrets.token_urlsafe(16)
        now = time.time()
        req_id = started["request_id"]
        with self._lock:
            self._prune_expired()
            self._pending[req_id] = PendingChallenge(
                request_id=req_id,
                state=state,
                name=name,
                email=email,
                phone=phone_e164,
                channel=body.channel,
                code_challenge=body.code_challenge,
                code_challenge_method=body.code_challenge_method,
                created_at=now,
                expires_at=now + _CHALLENGE_TTL_SECONDS,
            )

        masked_dest = mask_email(email) if body.channel == "email" else mask_phone(phone_e164)
        self._log_event(
            "vonage_challenge_started",
            name=name,
            phone=masked_dest,
            detail=f"channel={body.channel} request_id={req_id}",
        )
        return {
            "request_id": req_id,
            "state": state,
            "channel": body.channel,
            "masked_phone": mask_phone(phone_e164) if phone_e164 else masked_dest,
            "masked_destination": masked_dest,
            "expires_in": _CHALLENGE_TTL_SECONDS,
            "sandbox": bool(started.get("sandbox")),
        }

    def resend_oauth_authorize(self, body: OAuthResendRequest) -> dict[str, Any]:
        with self._lock:
            self._prune_expired()
            prev = self._pending.get(body.request_id)
        if not prev:
            raise HTTPException(status_code=404, detail="Verification session expired. Please start login again.")
        if body.state and not hmac.compare_digest(prev.state, body.state):
            raise HTTPException(status_code=400, detail="OAuth state mismatch.")

        # Best-effort cancel old Vonage verification before starting a fresh one
        self.vonage.cancel_verification(prev.request_id)
        with self._lock:
            self._pending.pop(prev.request_id, None)

        return self.start_oauth_authorize(
            OAuthAuthorizeRequest(
                name=prev.name,
                email=prev.email,
                phone=prev.phone,
                channel=body.channel or prev.channel,
                state=prev.state,
                code_challenge=prev.code_challenge,
                code_challenge_method=prev.code_challenge_method,  # type: ignore[arg-type]
            )
        )

    def verify_challenge_and_issue_code(self, body: OAuthVerifyRequest) -> dict[str, Any]:
        with self._lock:
            self._prune_expired()
            challenge = self._pending.get(body.request_id)
        if not challenge:
            raise HTTPException(
                status_code=404,
                detail="Verification session not found or expired. Please request a new code.",
            )
        if body.state and not hmac.compare_digest(challenge.state, body.state):
            raise HTTPException(status_code=400, detail="OAuth state mismatch.")

        try:
            self.vonage.check_code(body.request_id, body.code)
        except VonageVerifyError as exc:
            self._log_event(
                "vonage_challenge_failed",
                name=challenge.name,
                phone=mask_phone(challenge.phone),
                detail=f"code={exc.code} request_id={body.request_id}",
            )
            if exc.status_code in (404, 410):
                with self._lock:
                    self._pending.pop(body.request_id, None)
            raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc

        auth_code = secrets.token_urlsafe(32)
        with self._lock:
            self._pending.pop(body.request_id, None)
            self._auth_codes[auth_code] = IssuedAuthCode(
                code=auth_code,
                state=challenge.state,
                name=challenge.name,
                email=challenge.email,
                phone=challenge.phone,
                channel=challenge.channel,
                vonage_request_id=challenge.request_id,
                code_challenge=challenge.code_challenge,
                code_challenge_method=challenge.code_challenge_method,
                expires_at=time.time() + _AUTH_CODE_TTL_SECONDS,
            )

        return {
            "code": auth_code,
            "state": challenge.state,
            "expires_in": _AUTH_CODE_TTL_SECONDS,
        }

    def exchange_auth_code(self, body: OAuthTokenRequest) -> tuple[str, AuditorUser]:
        with self._lock:
            self._prune_expired()
            issued = self._auth_codes.pop(body.code, None)

        if not issued or time.time() > issued.expires_at:
            raise HTTPException(status_code=400, detail="Invalid or expired OAuth authorization code.")

        if issued.code_challenge:
            if not body.code_verifier:
                raise HTTPException(status_code=400, detail="PKCE code_verifier is required.")
            expected = (
                compute_pkce_s256(body.code_verifier)
                if issued.code_challenge_method == "S256"
                else body.code_verifier
            )
            if not hmac.compare_digest(expected, issued.code_challenge):
                raise HTTPException(status_code=400, detail="PKCE code_verifier verification failed.")

        identity_seed = issued.phone or issued.email or issued.name
        sub = f"auditor:{hashlib.sha256(identity_seed.encode('utf-8')).hexdigest()[:16]}"
        token, user = self._mint_auditor_token(
            sub=sub,
            name=issued.name,
            email=issued.email,
            phone=issued.phone,
            amr=["vonage_verify_v2", f"vonage_{issued.channel}"],
        )
        self._log_event(
            "login_vonage_oauth",
            sub=user.sub,
            name=user.name,
            phone=mask_phone(user.phone) if user.phone else mask_email(user.email),
            role=user.role,
            detail=f"request_id={issued.vonage_request_id} channel={issued.channel}",
        )
        return token, user

    def issue_dev_skip_session(self, body: DevSkipRequest) -> tuple[str, AuditorUser]:
        if not self._cfg.auth_dev_skip_enabled:
            raise HTTPException(status_code=403, detail="Development auth bypass is disabled.")
        token, user = self._mint_auditor_token(
            sub="auditor:dev-local",
            name=body.name.strip() or "Dev Auditor",
            email=body.email.strip() or "dev.auditor@forensicpulse.local",
            phone="dev-bypass",
            amr=["dev_skip"],
        )
        self._log_event(
            "login_dev_skip",
            sub=user.sub,
            name=user.name,
            phone="dev-bypass",
            role=user.role,
            detail="Development side-door login",
        )
        return token, user

    def _mint_auditor_token(
        self,
        *,
        sub: str,
        name: str,
        email: str,
        phone: str,
        amr: list[str],
    ) -> tuple[str, AuditorUser]:
        now = int(time.time())
        exp = now + int(self._cfg.auth_token_ttl_seconds)
        jti = uuid.uuid4().hex
        claims = {
            "sub": sub,
            "name": name,
            "email": email,
            "phone": phone,
            "role": AUDITOR_ROLE,
            "scope": AUDITOR_SCOPE,
            "amr": amr,
            "jti": jti,
            "iat": now,
            "exp": exp,
        }
        token = jwt.encode(claims, self._signing_secret(), algorithm="HS256")
        if isinstance(token, bytes):
            token = token.decode("utf-8")
        return token, AuditorUser(**claims)

    def verify_access_token(self, token: str) -> AuditorUser:
        try:
            claims = jwt.decode(token, self._signing_secret(), algorithms=["HS256"])
        except jwt.ExpiredSignatureError as exc:
            raise HTTPException(status_code=401, detail="Auditor session expired. Please sign in again.") from exc
        except jwt.PyJWTError as exc:
            raise HTTPException(status_code=401, detail="Invalid authentication token.") from exc

        jti = str(claims.get("jti") or "")
        if not jti or self._is_revoked(jti):
            raise HTTPException(status_code=401, detail="Session has been signed out. Please sign in again.")

        role = claims.get("role")
        if role != AUDITOR_ROLE:
            raise HTTPException(status_code=403, detail="Auditor role required to access this platform.")

        try:
            return AuditorUser(**claims)
        except Exception as exc:
            raise HTTPException(status_code=401, detail="Malformed authentication session.") from exc

    def set_session_cookie(self, response: Response, token: str) -> None:
        response.set_cookie(
            key=SESSION_COOKIE_NAME,
            value=token,
            max_age=int(self._cfg.auth_token_ttl_seconds),
            httponly=True,
            samesite="lax",
            secure=bool(self._cfg.auth_cookie_secure),
            path="/",
        )

    @staticmethod
    def clear_session_cookie(response: Response) -> None:
        response.delete_cookie(key=SESSION_COOKIE_NAME, path="/")


auth_service = AuthService()


def extract_token_from_request(request: Request) -> str | None:
    auth_header = request.headers.get("authorization") or ""
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        if token:
            return token
    cookie_token = request.cookies.get(SESSION_COOKIE_NAME)
    if cookie_token:
        return cookie_token.strip()
    return None


_LOCAL_CLIENTS = {"127.0.0.1", "::1", "localhost", "testclient"}   # "testclient" = FastAPI TestClient


def _is_local_client(request: Request) -> bool:
    return (request.client.host if request.client else "") in _LOCAL_CLIENTS


def require_auditor(request: Request) -> AuditorUser:
    """FastAPI dependency enforcing an authenticated Auditor session on every protected route."""
    token = extract_token_from_request(request)
    if not token:
        # Local development without Vonage credentials: a browser on this machine is signed in automatically.
        # Network visitors still get 401, the same rule as the dev-skip button below.
        if (
            auth_service._cfg.auth_dev_skip_enabled
            and not auth_service.get_public_config().get("vonage_configured")
            and _is_local_client(request)
        ):
            now = int(time.time())
            user = AuditorUser(
                sub="auditor:local-dev",
                name="Local Auditor",
                email="auditor@localhost",
                phone="",
                amr=["dev_auto"],
                jti="local-dev",
                iat=now,
                exp=now + 86400,
            )
            request.state.auditor = user
            return user
        raise HTTPException(
            status_code=401,
            detail="Auditor authentication required. Please sign in via Vonage OAuth.",
            headers={"WWW-Authenticate": 'Bearer realm="ForensicPulse", scope="auditor"'},
        )
    user = auth_service.verify_access_token(token)
    request.state.auditor = user
    from backend import security_zen

    security_zen.bind_auditor_identity(user.sub, user.name)
    return user


# ------------------------------------------------------------------
# Central OAuth 2.0 + Vonage Auth Endpoints
# ------------------------------------------------------------------
auth_router = APIRouter(prefix="/api/auth", tags=["auth"])


@auth_router.get("/config")
def get_auth_config() -> dict[str, Any]:
    return auth_service.get_public_config()


@auth_router.post("/oauth/authorize")
def oauth_authorize(body: OAuthAuthorizeRequest) -> dict[str, Any]:
    return auth_service.start_oauth_authorize(body)


@auth_router.post("/oauth/resend")
def oauth_resend(body: OAuthResendRequest) -> dict[str, Any]:
    return auth_service.resend_oauth_authorize(body)


@auth_router.post("/oauth/verify")
def oauth_verify(body: OAuthVerifyRequest) -> dict[str, Any]:
    return auth_service.verify_challenge_and_issue_code(body)


@auth_router.post("/oauth/token")
def oauth_token(body: OAuthTokenRequest, response: Response) -> dict[str, Any]:
    token, user = auth_service.exchange_auth_code(body)
    auth_service.set_session_cookie(response, token)
    return {
        "access_token": token,
        "token_type": "Bearer",
        "expires_in": int(auth_service._cfg.auth_token_ttl_seconds),
        "scope": user.scope,
        "user": user.model_dump(),
    }


@auth_router.post("/dev-skip")
def dev_skip_login(request: Request, response: Response, body: DevSkipRequest | None = None) -> dict[str, Any]:
    # The side door opens only for a browser on this machine: a visitor reaching a shared or deployed instance
    # over the network must sign in with Vonage. (Behind a reverse proxy every client looks local, so set
    # AUTH_DEV_SKIP_ENABLED=false there.)
    if not _is_local_client(request):
        raise HTTPException(status_code=403, detail="Dev skip-auth is only available from this machine.")
    token, user = auth_service.issue_dev_skip_session(body or DevSkipRequest())
    auth_service.set_session_cookie(response, token)
    return {
        "access_token": token,
        "token_type": "Bearer",
        "expires_in": int(auth_service._cfg.auth_token_ttl_seconds),
        "scope": user.scope,
        "user": user.model_dump(),
    }


@auth_router.get("/me")
def get_current_auditor(auditor: AuditorUser = Depends(require_auditor)) -> dict[str, Any]:
    return {"authenticated": True, "user": auditor.model_dump()}


@auth_router.post("/logout")
def logout_auditor(request: Request, response: Response) -> dict[str, Any]:
    token = extract_token_from_request(request)
    if token:
        auth_service.revoke_token(token)
    auth_service.clear_session_cookie(response)
    return {"status": "signed_out"}


@auth_router.get("/audit-log")
def get_auth_audit_log(
    limit: int = 50,
    _auditor: AuditorUser = Depends(require_auditor),
) -> dict[str, Any]:
    return {"events": auth_service.list_audit_events(limit=limit)}
