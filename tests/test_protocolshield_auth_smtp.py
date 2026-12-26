"""
ProtocolShield-Aligned Authentication & SMTP Security Regression Suite
AI Career Preparation Agent

Covers:
1. Complete 10-case password reset security matrix (DB SHA-256 hash storage,
   single-use replay rejection, expiry rejection, prior token invalidation,
   token_version session invalidation, SMTP delivery, production 503 fail-closed,
   undelivered token invalidation on EmailDeliveryError, zero sensitive log leaks).
2. Privilege escalation guards (/register, /signup, PUT /api/profile, /promote-user).
3. SlidingWindowRateLimiter & proxy IP anti-spoofing (TRUSTED_PROXIES).
4. Change password & logout-all session invalidation.
5. Production startup validation & Cache-Control: no-store headers on /api/auth/*.
"""

import concurrent.futures
import hashlib
import logging
import os
import sys
import uuid
from datetime import datetime, timedelta, timezone
from typing import Optional
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient
from starlette.requests import Request

backend_path = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "backend"))
if backend_path not in sys.path:
    sys.path.insert(0, backend_path)

from backend.app.core.config import Settings
from backend.app.core.security import (
    SlidingWindowRateLimiter,
    decode_access_token,
    rate_limiter,
    resolve_client_ip,
)
from backend.app.db.database import SessionLocal, init_db
from backend.app.db.models import ConsumedOAuthState, PasswordReset, Profile, User
from backend.app.main import app
from backend.app.services.email_service import EmailDeliveryError

init_db()
client = TestClient(app)


def _hash_token(raw: str) -> str:
    return hashlib.sha256(raw.strip().encode("utf-8")).hexdigest()


def _cleanup_user(email: str) -> None:
    db = SessionLocal()
    try:
        u = db.query(User).filter(User.email == email.lower()).first()
        if u:
            db.delete(u)
            db.commit()
    finally:
        db.close()


def _make_mock_request(direct_ip: Optional[str], xff: Optional[str] = None) -> Request:
    headers = []
    if xff is not None:
        headers.append((b"x-forwarded-for", xff.encode("latin-1")))
    scope = {
        "type": "http",
        "method": "GET",
        "path": "/",
        "headers": headers,
        "client": (direct_ip, 12345) if direct_ip is not None else None,
    }
    return Request(scope)


def test_password_reset_full_protocolshield_security_matrix(monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    rate_limiter.clear()

    email = f"ps.reset.{uuid.uuid4().hex[:8]}@example.org"
    old_pw = "InitialStrongPw2026!"
    new_pw = "RotatedStrongPw2026!"

    try:
        # 1. Register user & acquire initial JWT
        reg_resp = client.post(
            "/api/auth/register",
            json={"name": "ProtocolShield Candidate", "email": email, "password": old_pw},
        )
        assert reg_resp.status_code == 201, reg_resp.text
        old_jwt = reg_resp.json()["access_token"]
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {old_jwt}"}).status_code == 200

        # 2. SMTP configured in dev -> captures token via SMTP, stores ONLY SHA-256 hash in DB
        sent_emails: list[tuple[str, str]] = []

        def fake_send_smtp(recipient_email: str, reset_token: str, **_kwargs):
            sent_emails.append((recipient_email, reset_token))

        monkeypatch.setenv("ENVIRONMENT", "development")
        with patch("backend.app.api.routes.auth.is_email_configured", return_value=True), \
             patch("backend.app.api.routes.auth.send_password_reset_email", side_effect=fake_send_smtp):
            req1 = client.post("/api/auth/forgot-password", json={"email": email})

        assert req1.status_code == 200
        assert req1.json()["reset_token"] is None
        assert req1.json()["delivered_via"] == "smtp"
        assert len(sent_emails) == 1 and sent_emails[0][0] == email.lower()
        token1 = sent_emails[0][1]
        assert len(token1) > 20

        db = SessionLocal()
        try:
            rows = db.query(PasswordReset).filter(PasswordReset.email == email.lower()).all()
            assert len(rows) == 1
            assert rows[0].token_hash == _hash_token(token1)
            assert rows[0].token_hash != token1
            assert rows[0].used is False
        finally:
            db.close()

        # 3. Unknown email -> identical generic 200 message
        with patch("backend.app.api.routes.auth.is_email_configured", return_value=False):
            unknown_resp = client.post(
                "/api/auth/forgot-password",
                json={"email": f"nobody.{uuid.uuid4().hex[:6]}@example.org"},
            )
        assert unknown_resp.status_code == 200
        assert unknown_resp.json()["message"] == req1.json()["message"]
        assert unknown_resp.json()["reset_token"] is None

        # 4. Invalid token -> rejected 400
        bad_tok = client.post(
            "/api/auth/reset-password",
            json={"token": "INVALID-RESET-TOKEN-XYZ", "new_password": new_pw},
        )
        assert bad_tok.status_code == 400

        # 5. Expired token -> rejected 400
        monkeypatch.setenv("EXPOSE_DEV_RESET_TOKEN", "true")
        with patch("backend.app.api.routes.auth.is_email_configured", return_value=False):
            req_exp = client.post("/api/auth/forgot-password", json={"email": email})
        expired_token = req_exp.json()["reset_token"]
        assert expired_token is not None

        db = SessionLocal()
        try:
            exp_row = db.query(PasswordReset).filter(PasswordReset.token_hash == _hash_token(expired_token)).first()
            assert exp_row is not None
            exp_row.expires_at = datetime.now(timezone.utc) - timedelta(minutes=30)
            db.commit()
        finally:
            db.close()

        exp_resp = client.post(
            "/api/auth/reset-password",
            json={"token": expired_token, "new_password": new_pw},
        )
        assert exp_resp.status_code == 400

        # 6. Multiple outstanding tokens: issuing token_b invalidates token_a
        with patch("backend.app.api.routes.auth.is_email_configured", return_value=False):
            tok_a = client.post("/api/auth/forgot-password", json={"email": email}).json()["reset_token"]
            tok_b = client.post("/api/auth/forgot-password", json={"email": email}).json()["reset_token"]

        # token_a must already be rejected because token_b superseded it
        superseded = client.post(
            "/api/auth/reset-password",
            json={"token": tok_a, "new_password": new_pw},
        )
        assert superseded.status_code == 400

        # 7. Successful reset with token_b via ProtocolShield alias route
        reset_ok = client.post(
            "/api/auth/forgot-password/reset",
            json={"token": tok_b, "new_password": new_pw},
        )
        assert reset_ok.status_code == 200
        assert reset_ok.json()["success"] is True

        # Reusing token_b must fail 400
        reused_b = client.post(
            "/api/auth/reset-password",
            json={"token": tok_b, "new_password": "AnotherPw2026!"},
        )
        assert reused_b.status_code == 400

        # 8. Old session invalidation: token_version incremented -> old_jwt now returns 401
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {old_jwt}"}).status_code == 401

        # Old password fails 401; new password succeeds 200
        assert client.post("/api/auth/login", json={"email": email, "password": old_pw}).status_code == 401
        new_login = client.post("/api/auth/signin", json={"email": email, "password": new_pw})
        assert new_login.status_code == 200
        new_jwt = new_login.json()["access_token"]
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {new_jwt}"}).status_code == 200

        # 9. Production unconfigured -> 503 fail closed; configured & SMTP error -> 200 & token invalidated
        monkeypatch.setenv("ENVIRONMENT", "production")
        monkeypatch.setenv("SECRET_KEY", "prod_super_secure_key_12345678901234567890")
        monkeypatch.setenv("EXPOSE_DEV_RESET_TOKEN", "false")
        rate_limiter.clear()

        with patch("backend.app.api.routes.auth.is_email_configured", return_value=False):
            unconf_resp = client.post("/api/auth/forgot-password/request", json={"email": email})
        assert unconf_resp.status_code == 503
        assert unconf_resp.json().get("reset_token") is None

        with patch("backend.app.api.routes.auth.is_email_configured", return_value=True), \
             patch("backend.app.api.routes.auth.send_password_reset_email", side_effect=EmailDeliveryError("SMTP down")):
            err_resp = client.post("/api/auth/forgot-password", json={"email": email})
        assert err_resp.status_code == 200
        assert err_resp.json()["reset_token"] is None

        # Verify undelivered token was marked used=True in DB
        db = SessionLocal()
        try:
            unused = db.query(PasswordReset).filter(
                PasswordReset.email == email.lower(),
                PasswordReset.used == False,  # noqa: E712
            ).count()
            assert unused == 0
        finally:
            db.close()

        # 10. Verify logs never contain passwords or reset tokens
        combined_logs = "\n".join(r.getMessage() for r in caplog.records)
        for secret in (old_pw, new_pw, token1, tok_a, tok_b):
            assert secret not in combined_logs
    finally:
        _cleanup_user(email)


def test_privilege_escalation_blocked_and_admin_promotion_invalidates_tokens():
    email = f"priv.esc.{uuid.uuid4().hex[:8]}@example.org"
    admin_email = f"priv.admin.{uuid.uuid4().hex[:8]}@example.org"
    try:
        # Public signup attempting role=admin / target_role=admin
        reg = client.post(
            "/api/auth/signup",
            json={
                "name": "Sneaky User",
                "email": email,
                "password": "ValidPassword2026!",
                "role": "admin",
                "target_role": "admin",
            },
        )
        assert reg.status_code == 201
        user_id = reg.json()["user"]["id"]
        user_tok = reg.json()["access_token"]
        assert reg.json()["user"]["role"] != "admin"
        assert decode_access_token(user_tok)["account_role"] == "candidate"

        # Cannot call admin endpoints
        assert client.get("/api/auth/users", headers={"Authorization": f"Bearer {user_tok}"}).status_code == 403
        assert client.post("/api/reminders/check-now", headers={"Authorization": f"Bearer {user_tok}"}).status_code == 403

        # Cannot escalate via PUT /api/profile
        prof_esc = client.put(
            "/api/profile",
            json={"role": "admin", "target_role": "admin"},
            headers={"Authorization": f"Bearer {user_tok}"},
        )
        assert prof_esc.status_code == 403

        # Create admin in DB to test /promote-user and /users
        client.post(
            "/api/auth/register",
            json={"name": "Admin Owner", "email": admin_email, "password": "AdminPassword2026!"},
        )
        db = SessionLocal()
        try:
            adm = db.query(User).filter(User.email == admin_email).first()
            adm.account_role = "admin"
            adm.role = "admin"
            db.commit()
        finally:
            db.close()

        adm_login = client.post("/api/auth/login", json={"email": admin_email, "password": "AdminPassword2026!"})
        adm_tok = adm_login.json()["access_token"]

        # Non-admin cannot promote
        assert client.post(
            "/api/auth/promote-user",
            json={"user_id": user_id, "target_role": "admin"},
            headers={"Authorization": f"Bearer {user_tok}"},
        ).status_code == 403

        # Admin lists users safely without leaking hashes
        users_resp = client.get("/api/auth/users", headers={"Authorization": f"Bearer {adm_tok}"})
        assert users_resp.status_code == 200
        for row in users_resp.json():
            assert "hashed_password" not in row
            assert "token_version" not in row

        # Admin promotes user -> prior user_tok immediately invalidated via token_version bump
        prom_resp = client.post(
            "/api/auth/promote-user",
            json={"user_id": user_id, "target_role": "recruiter"},
            headers={"Authorization": f"Bearer {adm_tok}"},
        )
        assert prom_resp.status_code == 200
        assert prom_resp.json()["new_role"] == "recruiter"
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {user_tok}"}).status_code == 401

        # Fresh login with expected_role check works
        mismatch = client.post(
            "/api/auth/login",
            json={"email": email, "password": "ValidPassword2026!", "expected_role": "candidate"},
        )
        assert mismatch.status_code == 403
        matched = client.post(
            "/api/auth/login",
            json={"email": email, "password": "ValidPassword2026!", "expected_role": "recruiter"},
        )
        assert matched.status_code == 200
    finally:
        _cleanup_user(email)
        _cleanup_user(admin_email)


def test_change_password_and_logout_all_invalidate_sessions():
    email = f"session.ctl.{uuid.uuid4().hex[:8]}@example.org"
    try:
        reg = client.post(
            "/api/auth/register",
            json={"name": "Session User", "email": email, "password": "Password123!"},
        )
        tok1 = reg.json()["access_token"]
        tok2 = client.post(
            "/api/auth/login",
            json={"email": email, "password": "Password123!"},
        ).json()["access_token"]

        # Change password -> invalidates tok1 and tok2, returns fresh tok3
        chg = client.post(
            "/api/auth/change-password",
            json={"current_password": "Password123!", "new_password": "NewPassword456!"},
            headers={"Authorization": f"Bearer {tok1}"},
        )
        assert chg.status_code == 200
        tok3 = chg.json()["access_token"]
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok1}"}).status_code == 401
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok2}"}).status_code == 401
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok3}"}).status_code == 200

        # Logout-all -> invalidates tok3 as well
        la = client.post("/api/auth/logout-all", headers={"Authorization": f"Bearer {tok3}"})
        assert la.status_code == 200
        assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {tok3}"}).status_code == 401
    finally:
        _cleanup_user(email)


def test_cache_control_no_store_on_auth_routes():
    res = client.post("/api/auth/demo-login")
    assert res.status_code == 200
    assert res.headers.get("cache-control") == "no-store"


def test_rate_limiter_prunes_bounds_and_ip_anti_spoofing(monkeypatch):
    limiter = SlidingWindowRateLimiter(max_entries=25, cleanup_interval_seconds=0.0)
    fake_now = [1000.0]
    monkeypatch.setattr("backend.app.core.security.time.time", lambda: fake_now[0])

    assert limiter.check("ip:1.1.1.1", max_requests=2, window_seconds=10)[0] is True
    assert limiter.check("ip:1.1.1.1", max_requests=2, window_seconds=10)[0] is True
    allowed, retry = limiter.check("ip:1.1.1.1", max_requests=2, window_seconds=10)
    assert allowed is False and retry >= 1

    fake_now[0] = 1015.0
    assert limiter.prune_expired(now=fake_now[0]) == 1
    assert limiter.active_key_count() == 0

    for i in range(60):
        limiter.check(f"ip:10.0.0.{i}", max_requests=5, window_seconds=60)
    assert limiter.active_key_count() <= 25

    # Concurrent safety
    conc_limiter = SlidingWindowRateLimiter(max_entries=50, cleanup_interval_seconds=0.5)

    def hit(_i: int) -> bool:
        return conc_limiter.check("conc:key", max_requests=10, window_seconds=60)[0]

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(hit, range(20)))
    assert sum(1 for r in results if r) == 10

    # Proxy IP anti-spoofing
    monkeypatch.setenv("TRUSTED_PROXIES", "127.0.0.1,10.0.0.5")
    assert resolve_client_ip(_make_mock_request("198.51.100.77", "8.8.8.8")) == "198.51.100.77"
    assert resolve_client_ip(_make_mock_request("127.0.0.1", "203.0.113.9, 10.0.0.5")) == "203.0.113.9"
    assert resolve_client_ip(_make_mock_request("127.0.0.1", "invalid-ip, 10.0.0.5")) == "127.0.0.1"
    assert resolve_client_ip(_make_mock_request(None, "203.0.113.9")) == "unknown"


@pytest.mark.parametrize(
    "overrides",
    [
        {"DEBUG": True},
        {"EXPOSE_DEV_RESET_TOKEN": True},
        {"ENABLE_DEMO_LOGIN": True},
        {"ENABLE_DEMO_SEEDING": True},
        {"ENABLE_LOCAL_PROCESS_SANDBOX": True},
        {"SANDBOX_DEFAULT_EXECUTOR": "process"},
        {"JWT_SECRET_KEY": "short"},
        {"JWT_SECRET_KEY": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"},
        {"TRUSTED_PROXIES": ["*"]},
        {"CORS_ORIGINS": ["*"]},
    ],
)
def test_settings_validate_production_secrets_fails_closed(overrides):
    base = {
        "ENVIRONMENT": "production",
        "DEBUG": False,
        "EXPOSE_DEV_RESET_TOKEN": False,
        "ENABLE_DEMO_LOGIN": False,
        "ENABLE_DEMO_SEEDING": False,
        "ENABLE_LOCAL_PROCESS_SANDBOX": False,
        "SANDBOX_DEFAULT_EXECUTOR": "docker",
        "JWT_SECRET_KEY": "X9!vQ2#mZ7pL4$wN8kR1@cB6tY3&hJ5s",
        "TRUSTED_PROXIES": ["127.0.0.1"],
        "CORS_ORIGINS": ["https://career-agent.example.com"],
        "EMAIL_PROVIDER": "smtp",
        "SMTP_HOST": "smtp.gmail.com",
    }
    Settings(**base).validate_production_secrets()

    base.update(overrides)
    with pytest.raises(SystemExit):
        Settings(**base).validate_production_secrets()


def _mock_httpx_github_client(
    *,
    token_status: int = 200,
    token_payload: Optional[dict] = None,
    user_status: int = 200,
    user_payload: Optional[dict] = None,
    emails_status: int = 200,
    emails_payload: Optional[list] = None,
):
    """Build a context-manager mock matching backend.app.api.routes.auth.httpx.Client."""
    mock_http = MagicMock()
    mock_http.__enter__.return_value = mock_http
    mock_http.__exit__.return_value = False

    token_resp = MagicMock()
    token_resp.status_code = token_status
    token_resp.json.return_value = token_payload if token_payload is not None else {"access_token": "gho_mock_access_123"}

    user_resp = MagicMock()
    user_resp.status_code = user_status
    user_resp.json.return_value = user_payload if user_payload is not None else {
        "id": 987654321,
        "login": "gh-tester",
        "name": "GitHub Tester",
    }

    emails_resp = MagicMock()
    emails_resp.status_code = emails_status
    emails_resp.json.return_value = emails_payload if emails_payload is not None else [
        {"email": "gh-tester@testauth.com", "primary": True, "verified": True}
    ]

    def _get(url, **kwargs):
        if url.endswith("/user/emails"):
            return emails_resp
        return user_resp

    mock_http.post.return_value = token_resp
    mock_http.get.side_effect = _get
    return mock_http


def test_auth_providers_and_github_start_fail_closed(monkeypatch):
    rate_limiter.clear()
    monkeypatch.delenv("GITHUB_CLIENT_ID", raising=False)
    monkeypatch.delenv("GITHUB_CLIENT_SECRET", raising=False)
    monkeypatch.delenv("GITHUB_REDIRECT_URI", raising=False)

    prov_res = client.get("/api/auth/providers")
    assert prov_res.status_code == 200
    prov_body = prov_res.json()
    assert prov_body["email"] is True
    assert prov_body["github"] is False
    assert isinstance(prov_body["smtp"], bool)

    unconfigured_res = client.post(
        "/api/auth/github/start",
        json={"redirect_uri": "http://localhost:5173/login"},
    )
    assert unconfigured_res.status_code == 503
    assert "unavailable" in unconfigured_res.json()["detail"].lower()

    monkeypatch.setenv("GITHUB_CLIENT_ID", "gh_test_client_id")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "gh_test_secret_123456")
    monkeypatch.setenv("GITHUB_REDIRECT_URI", "http://localhost:5173/login")

    prov_enabled = client.get("/api/auth/providers")
    assert prov_enabled.status_code == 200
    assert prov_enabled.json()["github"] is True

    # Open-redirect & invalid callback path protection
    bad_origin_res = client.post(
        "/api/auth/github/start",
        json={"redirect_uri": "https://evil.attacker.com/login"},
    )
    assert bad_origin_res.status_code == 400

    bad_path_res = client.post(
        "/api/auth/github/start",
        json={"redirect_uri": "http://localhost:5173/oauth-hijack"},
    )
    assert bad_path_res.status_code == 400

    ok_res = client.post(
        "/api/auth/github/start",
        json={
            "redirect_uri": "http://localhost:5173/login",
            "redirect_to": "/dashboard",
            "expected_role": "candidate",
        },
    )
    assert ok_res.status_code == 200
    ok_body = ok_res.json()
    assert ok_body["authorize_url"].startswith("https://github.com/login/oauth/authorize?")
    assert "client_id=gh_test_client_id" in ok_body["authorize_url"]
    assert ok_body["redirect_uri"] == "http://localhost:5173/login"
    assert len(ok_body["state"]) > 20


def test_github_oauth_callback_creates_user_prevents_replay_and_links_profile(monkeypatch):
    rate_limiter.clear()
    monkeypatch.setenv("GITHUB_CLIENT_ID", "gh_test_client_id")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "gh_test_secret_123456")
    monkeypatch.setenv("GITHUB_REDIRECT_URI", "http://localhost:5173/login")

    uid = uuid.uuid4().hex[:8]
    gh_email = f"gh_new_{uid}@testauth.com"
    gh_id = f"99{int(uid, 16) % 10000000}"
    gh_login = f"gh-dev-{uid}"

    try:
        # 1. Forged / malformed CSRF state rejected
        forged_res = client.post(
            "/api/auth/github/callback",
            json={"code": "gh_code_1", "state": "forged.state.token", "redirect_uri": "http://localhost:5173/login"},
        )
        assert forged_res.status_code == 401

        # 2. Unverified GitHub email rejected (and consumes state single-use)
        state_unverified = client.post(
            "/api/auth/github/start",
            json={"redirect_uri": "http://localhost:5173/login"},
        ).json()["state"]

        unverified_http = _mock_httpx_github_client(
            user_payload={"id": gh_id, "login": gh_login, "name": "Unverified Dev"},
            emails_payload=[{"email": gh_email, "primary": True, "verified": False}],
        )
        with patch("backend.app.api.routes.auth.httpx.Client", return_value=unverified_http):
            unverified_res = client.post(
                "/api/auth/github/callback",
                json={"code": "gh_code_unverified", "state": state_unverified, "redirect_uri": "http://localhost:5173/login"},
            )
        assert unverified_res.status_code == 401
        assert "verified email" in unverified_res.json()["detail"].lower()

        # Replaying same state with verified email still rejected (single-use CSRF state)
        verified_http = _mock_httpx_github_client(
            user_payload={"id": gh_id, "login": gh_login, "name": "GitHub Candidate"},
            emails_payload=[{"email": gh_email, "primary": True, "verified": True}],
        )
        with patch("backend.app.api.routes.auth.httpx.Client", return_value=verified_http):
            replay_unverified_res = client.post(
                "/api/auth/github/callback",
                json={"code": "gh_code_replay", "state": state_unverified, "redirect_uri": "http://localhost:5173/login"},
            )
        assert replay_unverified_res.status_code == 401

        # 3. Happy path creates GitHub candidate user, populates profile, and returns Bearer JWT
        state_valid = client.post(
            "/api/auth/github/start",
            json={"redirect_uri": "http://localhost:5173/login", "expected_role": "candidate"},
        ).json()["state"]

        with patch("backend.app.api.routes.auth.httpx.Client", return_value=verified_http):
            cb_res = client.post(
                "/api/auth/github/callback",
                json={"code": "gh_code_valid", "state": state_valid, "redirect_uri": "http://localhost:5173/login"},
            )
        assert cb_res.status_code == 200
        cb_data = cb_res.json()
        assert cb_data["user"]["email"] == gh_email
        assert cb_data["user"]["auth_provider"] == "github"
        assert cb_data["user"]["github_username"] == gh_login
        assert cb_data["is_demo"] is False

        me_res = client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {cb_data['access_token']}"},
        )
        assert me_res.status_code == 200
        assert me_res.json()["email"] == gh_email

        db = SessionLocal()
        try:
            u = db.query(User).filter(User.email == gh_email).first()
            assert u is not None
            assert u.hashed_password is None
            assert u.github_id == gh_id
            assert u.auth_provider == "github"
            prof = db.query(Profile).filter(Profile.user_id == u.id).first()
            assert prof is not None
            assert prof.github_url == f"https://github.com/{gh_login}"
        finally:
            db.close()

        # Password login for passwordless GitHub account fails gracefully with guidance
        pwd_login_res = client.post(
            "/api/auth/login",
            json={"email": gh_email, "password": "SomePassword123!"},
        )
        assert pwd_login_res.status_code == 401
        assert "github sign-in" in pwd_login_res.json()["detail"].lower()

        # Replaying consumed valid state fails
        with patch("backend.app.api.routes.auth.httpx.Client", return_value=verified_http):
            replay_res = client.post(
                "/api/auth/github/callback",
                json={"code": "gh_code_valid", "state": state_valid, "redirect_uri": "http://localhost:5173/login"},
            )
        assert replay_res.status_code == 401
    finally:
        _cleanup_user(gh_email)
        db = SessionLocal()
        try:
            db.query(ConsumedOAuthState).delete()
            db.commit()
        finally:
            db.close()


def test_github_oauth_links_existing_email_user_and_enforces_role(monkeypatch):
    rate_limiter.clear()
    monkeypatch.setenv("GITHUB_CLIENT_ID", "gh_test_client_id")
    monkeypatch.setenv("GITHUB_CLIENT_SECRET", "gh_test_secret_123456")
    monkeypatch.setenv("GITHUB_REDIRECT_URI", "http://localhost:5173/login")

    uid = uuid.uuid4().hex[:8]
    email = f"gh_link_{uid}@testauth.com"
    gh_id = f"88{int(uid, 16) % 10000000}"
    gh_login = f"gh-linker-{uid}"

    try:
        reg_res = client.post(
            "/api/auth/register",
            json={"email": email, "name": "Existing Candidate", "password": "StrongPassword123!"},
        )
        assert reg_res.status_code == 201

        linked_http = _mock_httpx_github_client(
            user_payload={"id": gh_id, "login": gh_login, "name": "Existing Candidate"},
            emails_payload=[{"email": email, "primary": True, "verified": True}],
        )

        # Role mismatch fails cleanly (candidate logging into recruiter mode)
        state_mismatch = client.post(
            "/api/auth/github/start",
            json={"redirect_uri": "http://localhost:5173/login", "expected_role": "recruiter"},
        ).json()["state"]
        with patch("backend.app.api.routes.auth.httpx.Client", return_value=linked_http):
            mismatch_res = client.post(
                "/api/auth/github/callback",
                json={"code": "gh_code_mismatch", "state": state_mismatch, "redirect_uri": "http://localhost:5173/login"},
            )
        assert mismatch_res.status_code == 403

        # Matching role succeeds and links GitHub ID to existing email account
        state_ok = client.post(
            "/api/auth/github/start",
            json={"redirect_uri": "http://localhost:5173/login", "expected_role": "candidate"},
        ).json()["state"]
        with patch("backend.app.api.routes.auth.httpx.Client", return_value=linked_http):
            link_res = client.post(
                "/api/auth/github/callback",
                json={"code": "gh_code_link", "state": state_ok, "redirect_uri": "http://localhost:5173/login"},
            )
        assert link_res.status_code == 200
        link_body = link_res.json()
        assert link_body["user"]["email"] == email
        assert link_body["user"]["github_username"] == gh_login

        # Existing password login still works after linking GitHub
        pwd_res = client.post(
            "/api/auth/login",
            json={"email": email, "password": "StrongPassword123!"},
        )
        assert pwd_res.status_code == 200
    finally:
        _cleanup_user(email)
        db = SessionLocal()
        try:
            db.query(ConsumedOAuthState).delete()
            db.commit()
        finally:
            db.close()


def test_google_oauth_oidc_login_and_forgot_password_flow(monkeypatch):
    rate_limiter.clear()
    monkeypatch.delenv("GOOGLE_CLIENT_ID", raising=False)

    prov_disabled = client.get("/api/auth/providers")
    assert prov_disabled.status_code == 200
    assert prov_disabled.json()["google"] is False
    assert prov_disabled.json()["google_client_id"] is None

    unconf_res = client.post(
        "/api/auth/google",
        json={"id_token": "x" * 32},
    )
    assert unconf_res.status_code == 503

    test_client_id = "test-google-client-12345.apps.googleusercontent.com"
    monkeypatch.setenv("GOOGLE_CLIENT_ID", test_client_id)

    prov_enabled = client.get("/api/auth/providers")
    assert prov_enabled.status_code == 200
    assert prov_enabled.json()["google"] is True
    assert prov_enabled.json()["google_client_id"] == test_client_id

    uid = uuid.uuid4().hex[:8]
    google_email = f"google.user.{uid}@gmail.com"
    google_sub = f"google-sub-{uid}"

    try:
        # 1. Invalid Google issuer rejected
        with patch(
            "backend.app.api.routes.auth.google_id_token.verify_oauth2_token",
            return_value={
                "iss": "https://evil-issuer.example.com",
                "sub": google_sub,
                "email": google_email,
                "email_verified": True,
                "name": "Google Candidate",
            },
        ):
            bad_iss = client.post("/api/auth/google", json={"id_token": "valid.format.id_token_xyz"})
        assert bad_iss.status_code == 401

        # 2. Unverified Google email rejected
        with patch(
            "backend.app.api.routes.auth.google_id_token.verify_oauth2_token",
            return_value={
                "iss": "https://accounts.google.com",
                "sub": google_sub,
                "email": google_email,
                "email_verified": False,
                "name": "Google Candidate",
            },
        ):
            unver = client.post("/api/auth/google", json={"id_token": "valid.format.id_token_xyz"})
        assert unver.status_code == 401
        assert "verified" in unver.json()["detail"].lower()

        # 3. Role mismatch on non-candidate tab rejected without creating orphan user
        with patch(
            "backend.app.api.routes.auth.google_id_token.verify_oauth2_token",
            return_value={
                "iss": "https://accounts.google.com",
                "sub": google_sub,
                "email": google_email,
                "email_verified": True,
                "name": "Google Candidate",
            },
        ):
            role_err = client.post(
                "/api/auth/google",
                json={"id_token": "valid.format.id_token_xyz", "expected_role": "recruiter"},
            )
        assert role_err.status_code == 403

        # 4. Valid Google ID token creates candidate account and issues Bearer JWT
        with patch(
            "backend.app.api.routes.auth.google_id_token.verify_oauth2_token",
            return_value={
                "iss": "accounts.google.com",
                "sub": google_sub,
                "email": google_email,
                "email_verified": True,
                "name": "Google Candidate",
            },
        ):
            ok_res = client.post(
                "/api/auth/google",
                json={"id_token": "valid.format.id_token_xyz", "expected_role": "candidate"},
            )
        assert ok_res.status_code == 200
        ok_data = ok_res.json()
        assert ok_data["user"]["email"] == google_email
        assert ok_data["user"]["auth_provider"] == "google"
        assert client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {ok_data['access_token']}"},
        ).status_code == 200

        # Passwordless Google user attempting password login receives Google Sign-In guidance
        pwd_attempt = client.post(
            "/api/auth/login",
            json={"email": google_email, "password": "NotSetYet123!"},
        )
        assert pwd_attempt.status_code == 401
        assert "google sign-in" in pwd_attempt.json()["detail"].lower()

        # 5. Forgot Password for Google-created account dispatches SMTP token & enables Email login
        captured_tokens: list[tuple[str, str]] = []

        def fake_smtp(recipient_email: str, reset_token: str, **_kwargs):
            captured_tokens.append((recipient_email, reset_token))

        monkeypatch.setenv("ENVIRONMENT", "development")
        with patch("backend.app.api.routes.auth.is_email_configured", return_value=True), \
             patch("backend.app.api.routes.auth.send_password_reset_email", side_effect=fake_smtp):
            forgot_res = client.post("/api/auth/forgot-password", json={"email": google_email})
        assert forgot_res.status_code == 200
        assert len(captured_tokens) == 1
        assert captured_tokens[0][0] == google_email

        reset_res = client.post(
            "/api/auth/reset-password",
            json={"token": captured_tokens[0][1], "new_password": "NewGoogleLinkedPw2026!"},
        )
        assert reset_res.status_code == 200

        email_login_res = client.post(
            "/api/auth/login",
            json={"email": google_email, "password": "NewGoogleLinkedPw2026!"},
        )
        assert email_login_res.status_code == 200
        assert email_login_res.json()["user"]["email"] == google_email
    finally:
        _cleanup_user(google_email)
