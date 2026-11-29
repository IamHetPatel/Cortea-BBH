"""Vonage Verify API v2 client supporting JWT (Application ID + Private Key) and Basic auth."""
from __future__ import annotations

import base64
import logging
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Literal

import httpx
import jwt

from backend.config import ROOT_DIR, Settings, settings

logger = logging.getLogger(__name__)

VonageChannel = Literal["sms", "voice", "whatsapp", "email"]
SANDBOX_OTP_CODE = "123456"


class VonageVerifyError(Exception):
    """Structured error raised on Vonage Verify v2 failures."""

    def __init__(self, status_code: int, code: str, message: str, detail: Any = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.detail = detail


def _sanitize_brand(raw: str) -> str:
    # Vonage Verify v2 brand: max 18 chars and no / { } : $
    cleaned = re.sub(r"[/{}:$]+", "", (raw or "Vouch").strip())
    return (cleaned or "Vouch")[:18]


def _digits_only_e164(phone_e164: str) -> str:
    return re.sub(r"\D+", "", phone_e164)


class VonageVerifyClient:
    """Thin, resilient REST client for Vonage Verify API v2 (`https://api.nexmo.com/v2/verify`)."""

    def __init__(self, cfg: Settings | None = None, http_client: httpx.Client | None = None) -> None:
        self._cfg = cfg or settings
        self._http_client = http_client
        self._lock = threading.Lock()
        self._sandbox_requests: dict[str, dict[str, Any]] = {}

    def _resolve_private_key_pem(self) -> str | None:
        if self._cfg.vonage_private_key.strip():
            # Support escaped \n in single-line env vars
            return self._cfg.vonage_private_key.strip().replace("\\n", "\n")
        key_path_raw = self._cfg.vonage_private_key_path.strip()
        if not key_path_raw:
            return None
        path = Path(key_path_raw)
        if not path.is_absolute():
            path = ROOT_DIR / path
        if path.is_file():
            return path.read_text(encoding="utf-8")
        return None

    def auth_mode(self) -> Literal["jwt", "basic", "sandbox", "unconfigured"]:
        if self._cfg.auth_sandbox_mode:
            return "sandbox"
        if self._cfg.vonage_application_id.strip() and self._resolve_private_key_pem():
            return "jwt"
        if self._cfg.vonage_api_key.strip() and self._cfg.vonage_api_secret.strip():
            return "basic"
        return "unconfigured"

    def is_configured(self) -> bool:
        return self.auth_mode() != "unconfigured"

    def build_auth_header(self) -> str:
        mode = self.auth_mode()
        if mode == "jwt":
            pem = self._resolve_private_key_pem()
            if pem is None:
                raise AssertionError
            now = int(time.time())
            payload = {
                "application_id": self._cfg.vonage_application_id.strip(),
                "iat": now,
                "exp": now + 300,
                "jti": str(uuid.uuid4()),
            }
            token = jwt.encode(payload, pem, algorithm="RS256")
            if isinstance(token, bytes):
                token = token.decode("utf-8")
            return f"Bearer {token}"
        if mode == "basic":
            raw = f"{self._cfg.vonage_api_key.strip()}:{self._cfg.vonage_api_secret.strip()}"
            encoded = base64.b64encode(raw.encode("utf-8")).decode("ascii")
            return f"Basic {encoded}"
        raise VonageVerifyError(
            status_code=503,
            code="vonage_not_configured",
            message=(
                "Vonage Verify v2 credentials are not configured. Set VONAGE_APPLICATION_ID + "
                "VONAGE_PRIVATE_KEY_PATH (or VONAGE_API_KEY + VONAGE_API_SECRET) in .env."
            ),
        )

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": self.build_auth_header(),
            "Content-Type": "application/json",
            "Accept": "application/json",
        }

    def _request(self, method: str, path: str, json_body: dict[str, Any] | None = None) -> httpx.Response:
        base = self._cfg.vonage_api_base_url.rstrip("/")
        url = f"{base}{path}"
        headers = self._headers()
        try:
            if self._http_client is not None:
                return self._http_client.request(method, url, headers=headers, json=json_body, timeout=15.0)
            with httpx.Client(timeout=15.0) as client:
                return client.request(method, url, headers=headers, json=json_body)
        except httpx.RequestError as exc:
            raise VonageVerifyError(
                status_code=502,
                code="vonage_network_error",
                message=f"Unable to reach Vonage Verify API: {exc}",
            ) from exc

    @staticmethod
    def _parse_error(resp: httpx.Response, fallback_msg: str) -> VonageVerifyError:
        try:
            payload = resp.json()
        except Exception:
            payload = {"raw": resp.text[:500]}

        title = payload.get("title") if isinstance(payload, dict) else None
        detail = payload.get("detail") if isinstance(payload, dict) else None
        msg = detail or title or fallback_msg

        if resp.status_code == 400:
            return VonageVerifyError(400, "vonage_invalid_request", f"Vonage rejected the request: {msg}", payload)
        if resp.status_code == 401:
            return VonageVerifyError(502, "vonage_auth_failed", f"Vonage credentials rejected: {msg}", payload)
        if resp.status_code == 404:
            return VonageVerifyError(404, "vonage_request_not_found", "Verification request not found or expired.", payload)
        if resp.status_code == 409:
            return VonageVerifyError(
                409,
                "vonage_concurrent_request",
                "A verification request is already active for this destination. Please wait or enter your existing code.",
                payload,
            )
        if resp.status_code == 410:
            return VonageVerifyError(
                410,
                "vonage_expired_or_max_attempts",
                "Verification code expired or maximum check attempts reached. Please request a new code.",
                payload,
            )
        if resp.status_code == 429:
            return VonageVerifyError(429, "vonage_rate_limited", "Too many verification requests. Please wait a moment.", payload)
        return VonageVerifyError(502, "vonage_upstream_error", f"Vonage Verify API error ({resp.status_code}): {msg}", payload)

    def start_verification(
        self,
        phone_e164: str | None = None,
        channel: VonageChannel = "sms",
        email: str | None = None,
    ) -> dict[str, Any]:
        if channel not in ("sms", "voice", "whatsapp", "email"):
            raise VonageVerifyError(400, "invalid_channel", f"Unsupported channel '{channel}'.")

        if self._cfg.auth_sandbox_mode:
            req_id = f"sandbox-{uuid.uuid4().hex[:16]}"
            with self._lock:
                self._sandbox_requests[req_id] = {
                    "phone": phone_e164 or "",
                    "email": email or "",
                    "channel": channel,
                    "code": SANDBOX_OTP_CODE,
                    "attempts": 0,
                    "expires_at": time.time() + 300,
                }
            logger.info(
                "[Vonage Sandbox] Issued OTP %s via %s for %s (request_id=%s)",
                SANDBOX_OTP_CODE,
                channel,
                email if channel == "email" else phone_e164,
                req_id,
            )
            return {"request_id": req_id, "sandbox": True}

        if channel == "email":
            if not email:
                raise VonageVerifyError(400, "missing_email", "Email address is required for email verification.")
            step: dict[str, Any] = {"channel": "email", "to": email}
            if self._cfg.vonage_email_from.strip():
                step["from"] = self._cfg.vonage_email_from.strip()
            workflow = [step]
        else:
            if not phone_e164:
                raise VonageVerifyError(400, "missing_phone", f"Phone number is required for {channel} verification.")
            step = {"channel": channel, "to": _digits_only_e164(phone_e164)}
            if channel == "whatsapp" and self._cfg.vonage_whatsapp_from.strip():
                step["from"] = _digits_only_e164(self._cfg.vonage_whatsapp_from)
            workflow = [step]

        code_len = max(4, min(10, int(self._cfg.vonage_code_length or 6)))
        body = {
            "brand": _sanitize_brand(self._cfg.vonage_brand),
            "code_length": code_len,
            "workflow": workflow,
        }
        resp = self._request("POST", "/v2/verify", json_body=body)
        if resp.status_code not in (200, 202):
            raise self._parse_error(resp, "Failed to initiate Vonage verification.")
        data = resp.json()
        req_id = data.get("request_id")
        if not req_id:
            raise VonageVerifyError(502, "vonage_malformed_response", "Vonage did not return a request_id.", data)
        return {"request_id": req_id, "sandbox": False}

    def check_code(self, request_id: str, code: str) -> dict[str, Any]:
        cleaned_code = code.strip()
        if not cleaned_code:
            raise VonageVerifyError(400, "empty_code", "Verification code is required.")

        if self._cfg.auth_sandbox_mode and request_id.startswith("sandbox-"):
            with self._lock:
                rec = self._sandbox_requests.get(request_id)
                if not rec or time.time() > rec["expires_at"]:
                    self._sandbox_requests.pop(request_id, None)
                    raise VonageVerifyError(410, "vonage_expired_or_max_attempts", "Verification code expired.")
                rec["attempts"] += 1
                if rec["attempts"] > 3:
                    self._sandbox_requests.pop(request_id, None)
                    raise VonageVerifyError(
                        410,
                        "vonage_expired_or_max_attempts",
                        "Maximum verification attempts reached. Request a new code.",
                    )
                if cleaned_code != rec["code"]:
                    raise VonageVerifyError(400, "invalid_code", "The verification code is incorrect.")
                self._sandbox_requests.pop(request_id, None)
            return {"request_id": request_id, "status": "completed"}

        resp = self._request("POST", f"/v2/verify/{request_id}", json_body={"code": cleaned_code})
        if resp.status_code != 200:
            if resp.status_code == 400:
                raise VonageVerifyError(400, "invalid_code", "The verification code is incorrect.")
            raise self._parse_error(resp, "Verification code check failed.")
        data = resp.json()
        if data.get("status") != "completed":
            raise VonageVerifyError(400, "verification_incomplete", f"Verification status: {data.get('status')}", data)
        return {"request_id": data.get("request_id", request_id), "status": "completed"}

    def cancel_verification(self, request_id: str) -> None:
        if self._cfg.auth_sandbox_mode and request_id.startswith("sandbox-"):
            with self._lock:
                self._sandbox_requests.pop(request_id, None)
            return
        try:
            self._request("DELETE", f"/v2/verify/{request_id}")
        except Exception:
            pass
