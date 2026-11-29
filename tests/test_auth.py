"""Comprehensive tests for Central OAuth 2.0 + Vonage Verify v2 Auditor Login Layer."""
from __future__ import annotations

import base64
import tempfile
import time
from pathlib import Path
from typing import Any

import httpx
import jwt
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from backend.auth import (
    AUDITOR_ROLE,
    SESSION_COOKIE_NAME,
    AuthService,
    auth_service,
    compute_pkce_s256,
)
from backend.config import Settings
from backend.main import app
from backend.vonage_client import SANDBOX_OTP_CODE, VonageVerifyClient, VonageVerifyError


def _make_rsa_pem() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("utf-8")


NETWORK_CLIENT = ("203.0.113.7", 50000)   # a visitor from another machine (TEST-NET-3 address)


def test_unauthenticated_api_access_blocked() -> None:
    client = TestClient(app, client=NETWORK_CLIENT)

    # Public routes stay accessible
    assert client.get("/api/health").status_code == 200
    cfg = client.get("/api/auth/config")
    assert cfg.status_code == 200
    assert cfg.json()["provider"] == "vonage_verify_v2"
    assert cfg.json()["required_role"] == "auditor"

    # Protected platform endpoints require Auditor authentication
    for method, url in [
        ("GET", "/api/auth/me"),
        ("GET", "/api/status"),
        ("GET", "/api/datasets/practice/overview"),
        ("GET", "/api/datasets/practice/leads"),
        ("GET", "/api/datasets/practice/ledger"),
        ("GET", "/api/datasets/practice/records"),
        ("GET", "/api/datasets/practice/accusations"),
        ("POST", "/api/datasets/practice/pbc/preview"),
    ]:
        resp = client.request(method, url, json={"transaction_ids": ["GJ-2025-0010262"]} if method == "POST" else None)
        assert resp.status_code == 401, f"Expected 401 on {method} {url}, got {resp.status_code}"


def test_local_auto_login_only_without_vonage_and_only_on_this_machine() -> None:
    cfg = auth_service.get_public_config()
    local = TestClient(app).get("/api/auth/me")
    if cfg["dev_skip_enabled"] and not cfg["vonage_configured"]:
        assert local.status_code == 200 and local.json()["user"]["amr"] == ["dev_auto"]
    else:
        assert local.status_code == 401
    assert TestClient(app, client=NETWORK_CLIENT).get("/api/auth/me").status_code == 401
    assert TestClient(app, client=NETWORK_CLIENT).post("/api/auth/dev-skip").status_code == 403


def test_vonage_client_jwt_and_basic_auth_headers() -> None:
    pem = _make_rsa_pem()
    captured: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(
            {
                "method": request.method,
                "url": str(request.url),
                "auth": request.headers.get("Authorization"),
                "body": request.read().decode("utf-8"),
            }
        )
        if request.url.path == "/v2/verify":
            return httpx.Response(202, json={"request_id": "vonage-req-123"})
        if request.url.path == "/v2/verify/vonage-req-123":
            return httpx.Response(200, json={"request_id": "vonage-req-123", "status": "completed"})
        return httpx.Response(404, json={"title": "Not Found"})

    # 1. JWT auth mode (Application ID + RSA private key)
    jwt_cfg = Settings(
        _env_file=None,
        vonage_application_id="app-uuid-1234",
        vonage_private_key=pem,
        auth_sandbox_mode=False,
    )
    mock_http = httpx.Client(transport=httpx.MockTransport(handler))
    v_jwt = VonageVerifyClient(cfg=jwt_cfg, http_client=mock_http)
    assert v_jwt.auth_mode() == "jwt"
    res = v_jwt.start_verification("+49 170 1234567", channel="sms")
    assert res["request_id"] == "vonage-req-123"
    auth_hdr = captured[-1]["auth"]
    assert auth_hdr.startswith("Bearer ")
    decoded = jwt.decode(auth_hdr.split(" ", 1)[1], options={"verify_signature": False})
    assert decoded["application_id"] == "app-uuid-1234"
    # Phone sent to Vonage must be digits-only (no leading '+')
    assert '"to":"491701234567"' in captured[-1]["body"].replace(" ", "")

    chk = v_jwt.check_code("vonage-req-123", "654321")
    assert chk["status"] == "completed"

    # 2. Basic auth fallback (API Key + Secret) + WhatsApp & Email workflow payloads
    basic_cfg = Settings(
        _env_file=None,
        vonage_api_key="mykey",
        vonage_api_secret="mysecret",
        vonage_whatsapp_from="+491700001111",
        vonage_email_from="verify@forensicpulse.example",
        auth_sandbox_mode=False,
    )
    v_basic = VonageVerifyClient(cfg=basic_cfg, http_client=mock_http)
    assert v_basic.auth_mode() == "basic"
    expected_b64 = base64.b64encode(b"mykey:mysecret").decode("ascii")
    assert v_basic.build_auth_header() == f"Basic {expected_b64}"

    v_basic.start_verification("+49 170 9876543", channel="whatsapp")
    wa_body = captured[-1]["body"].replace(" ", "")
    assert '"channel":"whatsapp"' in wa_body
    assert '"to":"491709876543"' in wa_body
    assert '"from":"491700001111"' in wa_body

    v_basic.start_verification(channel="email", email="auditor@firm.com")
    em_body = captured[-1]["body"].replace(" ", "")
    assert '"channel":"email"' in em_body
    assert '"to":"auditor@firm.com"' in em_body
    assert '"from":"verify@forensicpulse.example"' in em_body

    # 3. Unconfigured error
    unconf = VonageVerifyClient(cfg=Settings(_env_file=None, auth_sandbox_mode=False))
    assert unconf.auth_mode() == "unconfigured"
    try:
        unconf.start_verification("+491701234567")
        raise AssertionError("Expected VonageVerifyError")
    except VonageVerifyError as exc:
        assert exc.status_code == 503


def test_full_oauth_pkce_vonage_flow_and_logout() -> None:
    # Temporarily wire sandbox mode on the shared auth_service for full HTTP TestClient flow
    orig_sandbox = auth_service._cfg.auth_sandbox_mode
    auth_service._cfg.auth_sandbox_mode = True
    try:
        client = TestClient(app)
        verifier = "test-pkce-verifier-string-with-sufficient-entropy-0123456789"
        challenge = compute_pkce_s256(verifier)
        state = "oauth-state-xyz"

        # Step 1: Authorize (triggers Vonage Verify v2 challenge)
        r1 = client.post(
            "/api/auth/oauth/authorize",
            json={
                "name": "Elena Richter",
                "email": "elena@audit.example",
                "phone": "+49 170 5550199",
                "channel": "sms",
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            },
        )
        assert r1.status_code == 200, r1.text
        auth_data = r1.json()
        req_id = auth_data["request_id"]
        assert auth_data["state"] == state
        assert auth_data["masked_phone"].startswith("+491")

        # Wrong code fails cleanly
        bad = client.post(
            "/api/auth/oauth/verify",
            json={"request_id": req_id, "state": state, "code": "000000"},
        )
        assert bad.status_code == 400

        # Step 2: Verify valid Vonage code -> receive one-time OAuth authorization_code
        r2 = client.post(
            "/api/auth/oauth/verify",
            json={"request_id": req_id, "state": state, "code": SANDBOX_OTP_CODE},
        )
        assert r2.status_code == 200, r2.text
        auth_code = r2.json()["code"]
        assert r2.json()["state"] == state

        # PKCE verifier mismatch is rejected (and consumes single-use auth code)
        r_bad_pkce = client.post(
            "/api/auth/oauth/token",
            json={"grant_type": "authorization_code", "code": auth_code, "code_verifier": "wrong-verifier"},
        )
        assert r_bad_pkce.status_code == 400

        # Re-run cleanly with matching PKCE verifier
        r1b = client.post(
            "/api/auth/oauth/authorize",
            json={
                "name": "Elena Richter",
                "email": "elena@audit.example",
                "phone": "+491705550199",
                "channel": "sms",
                "state": state,
                "code_challenge": challenge,
                "code_challenge_method": "S256",
            },
        )
        req_id2 = r1b.json()["request_id"]
        r2b = client.post(
            "/api/auth/oauth/verify",
            json={"request_id": req_id2, "state": state, "code": SANDBOX_OTP_CODE},
        )
        auth_code2 = r2b.json()["code"]

        # Step 3: Exchange authorization_code + PKCE verifier for Bearer JWT + HttpOnly cookie
        r3 = client.post(
            "/api/auth/oauth/token",
            json={"grant_type": "authorization_code", "code": auth_code2, "code_verifier": verifier},
        )
        assert r3.status_code == 200, r3.text
        tok_data = r3.json()
        assert tok_data["token_type"] == "Bearer"
        assert tok_data["user"]["role"] == AUDITOR_ROLE
        assert tok_data["user"]["name"] == "Elena Richter"
        assert SESSION_COOKIE_NAME in client.cookies

        # Replay of authorization code must fail
        replay = client.post(
            "/api/auth/oauth/token",
            json={"grant_type": "authorization_code", "code": auth_code2, "code_verifier": verifier},
        )
        assert replay.status_code == 400

        # Authenticated session works via Cookie AND via Bearer token
        me = client.get("/api/auth/me")
        assert me.status_code == 200
        assert me.json()["user"]["role"] == "auditor"

        st = client.get("/api/status")
        assert st.status_code == 200

        # Non-auditor role token is rejected with 403 Forbidden
        non_auditor_token = jwt.encode(
            {
                "sub": "viewer:123",
                "name": "Not An Auditor",
                "email": "",
                "phone": "+491705550199",
                "role": "viewer",
                "scope": "read",
                "amr": ["vonage_verify_v2"],
                "jti": "viewer-jti-1",
                "iat": int(time.time()),
                "exp": int(time.time()) + 300,
            },
            auth_service._signing_secret(),
            algorithm="HS256",
        )
        viewer_client = TestClient(app)
        forbidden = viewer_client.get(
            "/api/status",
            headers={"Authorization": f"Bearer {non_auditor_token}"},
        )
        assert forbidden.status_code == 403

        # Logout revokes the token and clears the session
        out = client.post("/api/auth/logout")
        assert out.status_code == 200
        assert client.get("/api/auth/me").status_code == 401
        # Even using the previously issued Bearer token must fail after logout (revoked JTI)
        revoked_check = viewer_client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {tok_data['access_token']}"},
        )
        assert revoked_check.status_code == 401
    finally:
        auth_service._cfg.auth_sandbox_mode = orig_sandbox


def test_dev_skip_side_door_and_allowlist() -> None:
    client = TestClient(app)

    # Dev skip enabled by default -> issues real Auditor session
    r = client.post("/api/auth/dev-skip", json={"name": "Local Dev Auditor"})
    assert r.status_code == 200
    data = r.json()
    assert data["user"]["role"] == "auditor"
    assert "dev_skip" in data["user"]["amr"]
    assert client.get("/api/status").status_code == 200

    # When disabled, dev-skip returns 403
    orig_skip = auth_service._cfg.auth_dev_skip_enabled
    try:
        auth_service._cfg.auth_dev_skip_enabled = False
        blocked = client.post("/api/auth/dev-skip")
        assert blocked.status_code == 403
    finally:
        auth_service._cfg.auth_dev_skip_enabled = orig_skip

    # Optional allowlist check in isolated AuthService
    with tempfile.TemporaryDirectory() as tmp:
        cfg = Settings(
            _env_file=None,
            auth_sandbox_mode=True,
            auditor_allowlist="+491709999999",
            auth_secret_key="test-secret-key-for-allowlist",
            data_dir=Path(tmp),
        )
        svc = AuthService(cfg=cfg, db_path=Path(tmp) / "auth.db")
        from backend.auth import OAuthAuthorizeRequest

        try:
            svc.start_oauth_authorize(OAuthAuthorizeRequest(name="Outsider", phone="+491700000000"))
            raise AssertionError("Expected 403 for unlisted phone")
        except Exception as exc:
            assert getattr(exc, "status_code", None) == 403

        ok = svc.start_oauth_authorize(OAuthAuthorizeRequest(name="Allowed Auditor", phone="+491709999999"))
        assert ok["request_id"].startswith("sandbox-")


def test_whatsapp_and_email_oauth_flows() -> None:
    orig_sandbox = auth_service._cfg.auth_sandbox_mode
    auth_service._cfg.auth_sandbox_mode = True
    try:
        client = TestClient(app)
        cfg = client.get("/api/auth/config").json()
        assert set(cfg["channels"]) == {"sms", "voice", "whatsapp", "email"}

        # 1. Email-only login (no phone required)
        r1 = client.post(
            "/api/auth/oauth/authorize",
            json={"name": "Email Auditor", "email": "elena.richter@audit.example", "channel": "email"},
        )
        assert r1.status_code == 200, r1.text
        d1 = r1.json()
        assert d1["channel"] == "email"
        assert d1["masked_destination"] == "el******@audit.example"
        r2 = client.post(
            "/api/auth/oauth/verify",
            json={"request_id": d1["request_id"], "state": d1["state"], "code": SANDBOX_OTP_CODE},
        )
        assert r2.status_code == 200
        r3 = client.post(
            "/api/auth/oauth/token",
            json={"grant_type": "authorization_code", "code": r2.json()["code"]},
        )
        assert r3.status_code == 200
        u = r3.json()["user"]
        assert u["role"] == "auditor"
        assert u["email"] == "elena.richter@audit.example"
        assert "vonage_email" in u["amr"]

        # 2. WhatsApp login
        wa1 = client.post(
            "/api/auth/oauth/authorize",
            json={"name": "WA Auditor", "phone": "+491705550100", "channel": "whatsapp"},
        )
        assert wa1.status_code == 200, wa1.text
        assert wa1.json()["channel"] == "whatsapp"
        wa2 = client.post(
            "/api/auth/oauth/verify",
            json={"request_id": wa1.json()["request_id"], "state": wa1.json()["state"], "code": SANDBOX_OTP_CODE},
        )
        wa3 = client.post(
            "/api/auth/oauth/token",
            json={"grant_type": "authorization_code", "code": wa2.json()["code"]},
        )
        assert wa3.status_code == 200
        assert "vonage_whatsapp" in wa3.json()["user"]["amr"]
    finally:
        auth_service._cfg.auth_sandbox_mode = orig_sandbox


if __name__ == "__main__":
    for fn in [
        test_unauthenticated_api_access_blocked,
        test_local_auto_login_only_without_vonage_and_only_on_this_machine,
        test_vonage_client_jwt_and_basic_auth_headers,
        test_full_oauth_pkce_vonage_flow_and_logout,
        test_dev_skip_side_door_and_allowlist,
        test_whatsapp_and_email_oauth_flows,
    ]:
        t0 = time.perf_counter()
        fn()
        print(f"PASS {fn.__name__} ({time.perf_counter() - t0:.2f}s)")
    print("\nALL AUTH TESTS PASSED!")
