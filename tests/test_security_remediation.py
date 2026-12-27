"""
Comprehensive Backend Security Remediation Verification Suite
AI Career Preparation Agent

Covers:
1. Sandbox hardening (fail-closed prod Docker mandate, streaming output limits,
   process tree termination, secret scrubbing, network block, hidden test redaction,
   language validation, aggregate test limits, Docker flags & cleanup).
2. Demo authentication hardening (prod block, isolated per-session accounts even in dev,
   rate limiting, no admin escalation, seeding guard).
3. Distributed Redis rate limiting (Lua invocation, per-IP + per-user, 429 + Retry-After,
   Redis outage fallback & fail-closed 503, bounded memory).
4. AI resource abuse prevention (quotas, concurrency, dedup, prompt/token budgets,
   Gemini header key, cascade deadline, usage telemetry, /api/ai/ask auth + isolation).
5. Peer room & reverse interview authorization (high-entropy IDs, hashed tokens,
   owner/participant checks, teleprompter redaction, expiry, WS auth/revocation/no-autocreate,
   reverse session ownership).
6. Database reliability (fail-fast init_db, isolated temp DB Alembic migration cycle).
7. Error disclosure, log redaction, correlation IDs, HTML export XSS escaping,
   experiences moderation admin guard, monitoring metrics auth, CORS, CSP & conditional HSTS.
"""

import asyncio
import json
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from alembic import command
from alembic.config import Config
from fastapi import HTTPException
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from starlette.websockets import WebSocketDisconnect

# Run tests against an isolated temporary database so backend/career_agent.db is untouched
_REPO_ROOT = Path(__file__).resolve().parent.parent
_BACKEND_DIR = _REPO_ROOT / "backend"
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))
if str(_BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(_BACKEND_DIR))

from backend.app.core.config import settings
from backend.app.core.logging_config import (
    ai_metrics_tracker,
    redact_sensitive_data,
    sanitize_correlation_id,
)
from backend.app.core.rate_limiter import (
    DistributedRateLimiter,
    RedisUnavailableError,
    SlidingWindowRateLimiter,
)
from backend.app.core.security import create_access_token, hash_token, rate_limiter, revoke_token
from backend.app.db.database import SessionLocal, init_db
from backend.app.db.models import User, seed_initial_data
from backend.app.main import app
from backend.app.services.ai.llm.gemini_service import GeminiLLMService
from backend.app.services.ai.llm.llm_service import CascadingLLMService, LocalGroundedLLMService
from backend.app.services.ai.usage_guard import (
    acquire_ai_slot,
    ai_concurrency_limiter,
    check_ai_quota,
    check_duplicate_ai_request,
    enforce_prompt_budget,
    record_ai_usage,
)
from backend.app.services.peer_room_service import PeerRoom, default_peer_room_service
from backend.app.services.sandbox import (
    DockerSandboxExecutor,
    ExecutionLimits,
    ExecutionStatus,
    TestCase as SandboxTestCase,
    default_sandbox_manager,
)

SandboxTestCase.__test__ = False


@pytest.fixture(scope="module", autouse=True)
def _init_test_db():
    init_db()


@pytest.fixture
def client():
    rate_limiter.clear()
    ai_concurrency_limiter.reset()
    return TestClient(app)


def _register_user(client: TestClient, email: str, password: str = "StrongPass123!", name: str = "Sec Tester"):
    client.post("/api/auth/register", json={"name": name, "email": email, "password": password})
    res = client.post("/api/auth/login", json={"email": email, "password": password})
    assert res.status_code == 200, res.text
    return res.json()["access_token"], res.json()["user"]


# =============================================================================
# 1. P0 – Code Execution Sandbox Security Tests
# =============================================================================

class TestSandboxSecurity:
    def test_production_mandates_docker_and_fails_closed(self):
        job = default_sandbox_manager.create_job(user_id="u1", code='print("escape")', language="python")
        with patch.dict(os.environ, {"ENVIRONMENT": "production"}):
            with patch.object(default_sandbox_manager.docker_executor, "is_available", return_value=False):
                res = default_sandbox_manager.run_job(job=job)
                assert res.status == ExecutionStatus.SANDBOX_ERROR
                assert res.executor_type == "docker"
                assert "mandatory in production" in (res.error_message or "").lower()

            # Explicitly requesting process in production is strictly blocked
            res_proc = default_sandbox_manager.run_job(job=job, preferred_mode="process")
            assert res_proc.status == ExecutionStatus.SANDBOX_ERROR
            assert "prohibited in production" in (res_proc.error_message or "").lower()

    def test_docker_unavailable_never_falls_back_to_process(self):
        job = default_sandbox_manager.create_job(user_id="u1", code='print("x")', language="python")
        with patch.object(default_sandbox_manager.docker_executor, "is_available", return_value=False):
            res = default_sandbox_manager.run_job(job=job, preferred_mode="docker")
            assert res.status == ExecutionStatus.SANDBOX_ERROR
            assert res.executor_type == "docker"

    def test_process_executor_blocks_secret_env_access(self):
        with patch.dict(os.environ, {"SECRET_KEY": "TOP_SECRET_VALUE", "GEMINI_API_KEY": "AIzaFAKEKEY123456"}):
            job = default_sandbox_manager.create_job(
                user_id="u1",
                code='import os; print("S=" + str(os.environ.get("SECRET_KEY"))); print("G=" + str(os.environ.get("GEMINI_API_KEY")))',
                language="python",
            )
            res = default_sandbox_manager.run_job(job=job, preferred_mode="process")
            assert res.status == ExecutionStatus.PASSED
            assert "TOP_SECRET_VALUE" not in res.stdout
            assert "AIzaFAKEKEY123456" not in res.stdout
            assert "S=None" in res.stdout
            assert "G=None" in res.stdout

    def test_process_executor_blocks_network_connections(self):
        job = default_sandbox_manager.create_job(
            user_id="u1",
            code='import socket\nsocket.create_connection(("1.1.1.1", 80), timeout=1)\n',
            language="python",
        )
        res = default_sandbox_manager.run_job(job=job, preferred_mode="process")
        assert res.status == ExecutionStatus.RUNTIME_ERROR
        assert "network access is disabled" in res.stderr.lower()

    def test_process_executor_infinite_loop_timeout(self):
        limits = ExecutionLimits(cpu_timeout_seconds=0.5)
        job = default_sandbox_manager.create_job(
            user_id="u1",
            code="while True:\n    pass\n",
            language="python",
            limits=limits,
        )
        res = default_sandbox_manager.run_job(job=job, preferred_mode="process")
        assert res.status == ExecutionStatus.TIME_LIMIT_EXCEEDED
        assert res.exit_code == 124

    def test_process_executor_streaming_output_limit_exceeded(self):
        limits = ExecutionLimits(cpu_timeout_seconds=2.0, max_output_bytes=4096)
        job = default_sandbox_manager.create_job(
            user_id="u1",
            code="for _ in range(10000):\n    print('A' * 100)\n",
            language="python",
            limits=limits,
        )
        res = default_sandbox_manager.run_job(job=job, preferred_mode="process")
        assert res.status == ExecutionStatus.OUTPUT_LIMIT_EXCEEDED
        assert len(res.stdout.encode("utf-8")) <= 4096

    def test_process_executor_excessive_stderr_limit_exceeded(self):
        limits = ExecutionLimits(cpu_timeout_seconds=2.0, max_output_bytes=2048)
        job = default_sandbox_manager.create_job(
            user_id="u1",
            code="import sys\nfor _ in range(1000):\n    sys.stderr.write('E' * 64 + '\\n')\n",
            language="python",
            limits=limits,
        )
        res = default_sandbox_manager.run_job(job=job, preferred_mode="process")
        assert res.status == ExecutionStatus.OUTPUT_LIMIT_EXCEEDED

    def test_process_executor_child_process_tree_killed_on_timeout(self):
        limits = ExecutionLimits(cpu_timeout_seconds=0.6)
        job = default_sandbox_manager.create_job(
            user_id="u1",
            code="import subprocess, sys\nsubprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\nimport time; time.sleep(30)\n",
            language="python",
            limits=limits,
        )
        t0 = time.perf_counter()
        res = default_sandbox_manager.run_job(job=job, preferred_mode="process")
        elapsed = time.perf_counter() - t0
        assert res.status == ExecutionStatus.TIME_LIMIT_EXCEEDED
        assert elapsed < 5.0

    def test_hidden_test_cases_never_expose_inputs_expected_or_actual_outputs(self):
        job = default_sandbox_manager.create_job(
            user_id="u1",
            code='def secret_fn(x):\n    return "SECRET_OUT_" + x\n',
            language="python",
        )
        tests = [
            SandboxTestCase(input_data='secret_fn("HIDDEN_IN_123")', expected_output="SECRET_OUT_HIDDEN_IN_123", is_hidden=True),
            SandboxTestCase(input_data='secret_fn("HIDDEN_IN_999")', expected_output="WRONG_EXPECTED_XYZ", is_hidden=True),
        ]
        res = default_sandbox_manager.run_job(job=job, test_cases=tests, preferred_mode="process")
        serialized = res.model_dump_json()
        assert "HIDDEN_IN_123" not in serialized
        assert "HIDDEN_IN_999" not in serialized
        assert "SECRET_OUT_HIDDEN_IN_123" not in serialized
        assert "SECRET_OUT_HIDDEN_IN_999" not in serialized
        assert "WRONG_EXPECTED_XYZ" not in serialized

    def test_aggregate_test_case_count_limit(self):
        limits = ExecutionLimits(max_test_cases=3)
        job = default_sandbox_manager.create_job(user_id="u1", code="print(1)", language="python", limits=limits)
        tests = [SandboxTestCase(input_data="", expected_output="1", is_hidden=True) for _ in range(5)]
        res = default_sandbox_manager.run_job(job=job, test_cases=tests, preferred_mode="process")
        assert res.status == ExecutionStatus.SECURITY_VIOLATION

    def test_execution_api_rejects_unsupported_language_and_unknown_challenge(self, client):
        demo = client.post("/api/auth/demo-login")
        headers = {"Authorization": f"Bearer {demo.json()['access_token']}"}

        bad_lang = client.post("/api/execution/jobs", json={"code": "console.log(1)", "language": "javascript"}, headers=headers)
        assert bad_lang.status_code == 400

        bad_ch = client.post("/api/execution/jobs", json={"code": "print(1)", "challenge_id": "nonexistent_id"}, headers=headers)
        assert bad_ch.status_code == 404

    def test_docker_executor_hardening_flags_and_cleanup_on_timeout(self):
        executor = DockerSandboxExecutor(image="python:3.11-slim")
        job = default_sandbox_manager.create_job(user_id="u1", code="while True: pass", language="python")
        captured_cmds = []

        def fake_run_bounded(cmd, **kwargs):
            captured_cmds.append(cmd)
            if "on_abort" in kwargs and kwargs["on_abort"]:
                kwargs["on_abort"]()
            return (124, "", "", True, False, 2000.0)

        with patch.object(executor, "is_available", return_value=True), \
             patch("backend.app.services.sandbox.docker_executor.run_bounded_subprocess", side_effect=fake_run_bounded), \
             patch.object(executor, "_force_remove_container") as mock_rm:
            res = executor.execute(job)

        assert res.status == ExecutionStatus.TIME_LIMIT_EXCEEDED
        assert len(captured_cmds) == 1
        cmd = captured_cmds[0]
        assert "--network" in cmd and "none" in cmd
        assert "--read-only" in cmd
        assert "--cap-drop" in cmd and "ALL" in cmd
        assert "--security-opt" in cmd and "no-new-privileges:true" in cmd
        assert "--user" in cmd and "1000:1000" in cmd
        assert "--name" in cmd
        assert "--ipc" in cmd and "none" in cmd
        assert any(arg.startswith("--memory=") for arg in cmd)
        assert any(arg.startswith("--cpus=") for arg in cmd)
        assert any(arg.startswith("--pids-limit=") for arg in cmd)
        assert "--tmpfs" in cmd
        assert mock_rm.call_count >= 1


# =============================================================================
# 2. P0 – Demo Authentication Hardening Tests
# =============================================================================

class TestDemoAuthHardening:
    def test_demo_login_blocked_in_production(self, client):
        with patch.dict(os.environ, {"ENVIRONMENT": "production", "ENABLE_DEMO_LOGIN": "true"}):
            res = client.post("/api/auth/demo-login")
            assert res.status_code == 403
            providers = client.get("/api/auth/providers").json()
            assert providers["demo"] is False

    def test_demo_login_blocked_when_disabled_in_dev(self, client):
        with patch.dict(os.environ, {"ENVIRONMENT": "development", "ENABLE_DEMO_LOGIN": "false"}):
            res = client.post("/api/auth/demo-login")
            assert res.status_code == 403

    def test_demo_login_creates_isolated_per_session_users_in_dev(self, client):
        res1 = client.post("/api/auth/demo-login")
        res2 = client.post("/api/auth/demo-login")
        assert res1.status_code == 200
        assert res2.status_code == 200
        u1 = res1.json()["user"]
        u2 = res2.json()["user"]
        assert u1["id"] != u2["id"]
        assert u1["id"].startswith("demo_")
        assert u2["id"].startswith("demo_")
        assert res1.json()["is_demo"] is True
        with SessionLocal() as db:
            db_u1 = db.query(User).filter(User.id == u1["id"]).first()
            db_u2 = db.query(User).filter(User.id == u2["id"]).first()
            assert db_u1 is not None and db_u1.account_role == "candidate"
            assert db_u2 is not None and db_u2.account_role == "candidate"

        # Demo user 1 cannot access demo user 2's profile
        cross = client.get(
            f"/api/profile?user_id={u2['id']}",
            headers={"Authorization": f"Bearer {res1.json()['access_token']}"},
        )
        assert cross.status_code == 403

    def test_demo_login_rate_limited(self, client):
        rate_limiter.clear()
        with patch.dict(os.environ, {"RATE_LIMIT_IN_TESTS": "1"}):
            statuses = [client.post("/api/auth/demo-login").status_code for _ in range(11)]
        assert statuses[:10] == [200] * 10
        assert statuses[10] == 429

    def test_seed_initial_data_skips_demo_user_in_production(self):
        engine = create_engine("sqlite:///:memory:")
        from backend.app.db.database import Base
        from sqlalchemy.orm import sessionmaker
        Base.metadata.create_all(bind=engine)
        Session = sessionmaker(bind=engine)
        with patch.dict(os.environ, {"ENVIRONMENT": "production", "ENABLE_DEMO_SEEDING": "true"}):
            with Session() as db:
                seed_initial_data(db)
                assert db.query(User).filter(User.id == "user-001").first() is None


# =============================================================================
# 3. P1 – Distributed Rate Limiting Tests
# =============================================================================

class TestDistributedRateLimiting:
    def test_redis_atomic_lua_invoked_and_enforces_429(self):
        mock_redis = MagicMock()
        mock_script = MagicMock(side_effect=[[1, 0], [1, 0], [0, 42]])
        mock_redis.register_script.return_value = mock_script

        rl = DistributedRateLimiter(redis_client=mock_redis)
        assert rl.check("test:k", 2, 60) == (True, 0)
        assert rl.check("test:k", 2, 60) == (True, 0)
        assert rl.check("test:k", 2, 60) == (False, 42)
        assert mock_script.call_count == 3

    def test_redis_outage_falls_back_safely_or_fails_closed(self):
        mock_redis = MagicMock()
        mock_redis.register_script.return_value = MagicMock(side_effect=ConnectionError("redis down"))

        rl = DistributedRateLimiter(redis_client=mock_redis)
        # Fail-open bounded fallback
        allowed, _ = rl.check("fb:k", 1, 60, fail_closed=False)
        assert allowed is True
        allowed2, retry = rl.check("fb:k", 1, 60, fail_closed=False)
        assert allowed2 is False
        assert retry >= 1

        # Fail-closed raises RedisUnavailableError
        with pytest.raises(RedisUnavailableError):
            rl.check("fc:k", 1, 60, fail_closed=True)

    def test_memory_fallback_is_bounded(self):
        limiter = SlidingWindowRateLimiter(max_entries=5, cleanup_interval_seconds=0.0)
        for i in range(20):
            limiter.check(f"key_{i}", 5, 60)
        assert limiter.active_key_count() <= 5

    def test_retry_after_header_on_429_for_ai_endpoint(self, client):
        from backend.app.schemas.ai import AskAIResponse
        rate_limiter.clear()
        token, _ = _register_user(client, "rl_ai@testsec.com")
        headers = {"Authorization": f"Bearer {token}"}
        fake_resp = AskAIResponse(
            answer="Stubbed test answer",
            key_points=["pt1"],
            sources=[],
            language="en",
            grounded=True,
        )
        with patch.dict(os.environ, {"RATE_LIMIT_IN_TESTS": "1"}), \
             patch("backend.app.api.routes.ai.ai_orchestrator.process_query", return_value=fake_resp):
            last_res = None
            for i in range(16):
                last_res = client.post(
                    "/api/ai/ask",
                    json={"message": f"Explain gradient descent variation {i}"},
                    headers=headers,
                )
        assert last_res.status_code == 429
        assert "Retry-After" in last_res.headers


# =============================================================================
# 4. P1 – AI Resource Abuse Prevention Tests
# =============================================================================

class TestAIResourceProtection:
    def test_ai_ask_requires_auth_and_prevents_cross_tenant_context_read(self, client):
        res_unauth = client.post("/api/ai/ask", json={"message": "Explain Docker"})
        assert res_unauth.status_code == 401

        tok_a, _ = _register_user(client, "ai_a@testsec.com")
        _, user_b = _register_user(client, "ai_b@testsec.com")
        res_cross = client.post(
            "/api/ai/ask",
            json={"message": "Explain Docker", "user_id": user_b["id"]},
            headers={"Authorization": f"Bearer {tok_a}"},
        )
        assert res_cross.status_code == 403

    def test_ai_quota_and_dedup_and_concurrency_guards(self):
        rate_limiter.clear()
        ai_concurrency_limiter.reset()
        with patch.dict(os.environ, {"AI_QUOTA_IN_TESTS": "1", "AI_HOURLY_REQUEST_QUOTA": "2", "AI_DAILY_REQUEST_QUOTA": "5"}):
            check_ai_quota("usr_q", "test")
            check_ai_quota("usr_q", "test")
            with pytest.raises(HTTPException) as exc:
                check_ai_quota("usr_q", "test")
            assert exc.value.status_code == 429

            check_duplicate_ai_request("usr_d", "ask", "identical prompt", cooldown_seconds=5)
            with pytest.raises(HTTPException) as exc2:
                check_duplicate_ai_request("usr_d", "ask", "identical prompt", cooldown_seconds=5)
            assert exc2.value.status_code == 429

        with patch.dict(os.environ, {"AI_MAX_CONCURRENT_PER_USER": "1"}):
            with acquire_ai_slot("usr_c"):
                with pytest.raises(HTTPException) as exc3:
                    with acquire_ai_slot("usr_c"):
                        pass
                assert exc3.value.status_code == 429

    def test_prompt_budget_and_usage_tracking(self):
        truncated = enforce_prompt_budget("x" * 1000, max_chars=500)
        assert len(truncated) == 500
        before = ai_metrics_tracker.get_metrics()["total_requests"]
        record_ai_usage("gemini:test", "hello world" * 10, "response text" * 5)
        after = ai_metrics_tracker.get_metrics()
        assert after["total_requests"] == before + 1
        assert after["estimated_cost_usd"] >= 0.0

    def test_gemini_uses_header_not_query_param_for_api_key(self):
        svc = GeminiLLMService(api_key="FAKE_GEMINI_KEY_12345")
        captured = {}

        class FakeResp:
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): pass
            def read(self):
                return json.dumps({"candidates": [{"content": {"parts": [{"text": "ok"}]}}]}).encode("utf-8")

        def fake_urlopen(req, timeout=15):
            captured["url"] = req.full_url
            captured["headers"] = {k.lower(): v for k, v in req.header_items()}
            return FakeResp()

        with patch("backend.app.services.ai.llm.gemini_service.urllib.request.urlopen", side_effect=fake_urlopen):
            out = svc._call_gemini("hello", "sys")
        assert out == "ok"
        assert "key=" not in captured["url"]
        assert "FAKE_GEMINI_KEY_12345" not in captured["url"]
        assert captured["headers"].get("x-goog-api-key") == "FAKE_GEMINI_KEY_12345"


# =============================================================================
# 5. P1 – Peer Room & Reverse Interview Authorization Tests
# =============================================================================

class TestPeerAndReverseRoomSecurity:
    def test_peer_room_entropy_access_token_and_teleprompter_redaction(self, client):
        tok_owner, user_owner = _register_user(client, "peer_owner@testsec.com")
        tok_other, _ = _register_user(client, "peer_other@testsec.com")

        create_res = client.post(
            "/api/peer-rooms/create",
            json={"role": "Backend Engineer", "difficulty": "Intermediate"},
            headers={"Authorization": f"Bearer {tok_owner}"},
        )
        assert create_res.status_code == 200
        data = create_res.json()
        room_id = data["room_id"]
        room_token = data["room_token"]
        assert len(room_id) >= 21  # PEER- + 16 hex chars
        assert len(room_token) >= 32

        # Attach a secret teleprompter question
        room = default_peer_room_service.get_room(room_id)
        room.current_question = {
            "id": "q1",
            "question": "Design a queue",
            "topic": "Systems",
            "difficulty": "Intermediate",
            "what_to_look_for": ["SECRET_RUBRIC_POINT"],
            "red_flags": ["SECRET_RED_FLAG"],
        }

        # Unauthenticated status -> 401
        assert client.get(f"/api/peer-rooms/{room_id}").status_code == 401
        # Unrelated authenticated user -> 403
        assert client.get(f"/api/peer-rooms/{room_id}", headers={"Authorization": f"Bearer {tok_other}"}).status_code == 403
        # Wrong token -> 403
        assert client.get(f"/api/peer-rooms/{room_id}", headers={"X-Room-Token": "wrong"}).status_code == 403
        # Guest with valid room token -> 200, teleprompter redacted
        guest_res = client.get(f"/api/peer-rooms/{room_id}", headers={"X-Room-Token": room_token})
        assert guest_res.status_code == 200
        assert "SECRET_RUBRIC_POINT" not in guest_res.text
        assert "SECRET_RED_FLAG" not in guest_res.text
        # Owner JWT -> 200, sees teleprompter
        owner_res = client.get(f"/api/peer-rooms/{room_id}", headers={"Authorization": f"Bearer {tok_owner}"})
        assert owner_res.status_code == 200
        assert "SECRET_RUBRIC_POINT" in owner_res.text

        # Unauthenticated report -> 401
        assert client.get(f"/api/peer-rooms/{room_id}/report").status_code == 401
        assert client.post(f"/api/peer-rooms/{room_id}/report").status_code == 401

        # Expired room -> 410
        room.expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
        assert client.get(f"/api/peer-rooms/{room_id}", headers={"X-Room-Token": room_token}).status_code == 410

    def test_peer_room_websocket_rejects_unknown_unauth_and_revoked_tokens(self, client):
        # 1. Unknown room must NOT be auto-created
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect("/api/ws/peer-room/PEER-DOESNOTEXIST999"):
                pass
        assert default_peer_room_service.get_room("PEER-DOESNOTEXIST999") is None

        # Create real room
        create_res = client.post("/api/peer-rooms/create", json={"role": "SWE", "difficulty": "Beginner"})
        room_id = create_res.json()["room_id"]
        room_token = create_res.json()["room_token"]

        # 2. Action before join rejected
        with client.websocket_connect(f"/api/ws/peer-room/{room_id}") as ws:
            ws.send_json({"type": "code_sync", "code": "pwn()"})
            err = ws.receive_json()
            assert err["type"] == "error"

        # 3. Join without room_token or owner JWT rejected
        with client.websocket_connect(f"/api/ws/peer-room/{room_id}") as ws:
            ws.send_json({"type": "join", "role": "candidate", "userName": "Intruder"})
            err = ws.receive_json()
            assert err["type"] == "error"
            assert "access denied" in err["message"].lower()

        # 4. Revoked JWT rejected on WS
        tok, user = _register_user(client, "ws_revoked@testsec.com")
        with SessionLocal() as db:
            revoke_token(tok, db, user["id"])
        with client.websocket_connect(f"/api/ws/peer-room/{room_id}") as ws:
            ws.send_json({"type": "join", "role": "candidate", "token": tok, "roomToken": room_token})
            err = ws.receive_json()
            assert err["type"] == "error"
            assert "revoked" in err["message"].lower()

        # 5. Valid room_token succeeds for controlled guest join
        with client.websocket_connect(f"/api/ws/peer-room/{room_id}") as ws:
            ws.send_json({"type": "join", "role": "candidate", "userName": "Guest", "roomToken": room_token})
            joined = ws.receive_json()
            assert joined["type"] == "joined"

    def test_reverse_interview_authorization(self, client):
        start_res = client.post("/api/interviews/reverse/start", json={"role": "SWE", "difficulty": "Intermediate"})
        assert start_res.status_code == 200
        sess_id = start_res.json()["session"]["session_id"]
        sess_token = start_res.json()["session_token"]

        # Without token -> 401
        assert client.post("/api/interviews/reverse/ask", json={"session_id": sess_id, "message": "Hi"}).status_code == 401
        assert client.post("/api/interviews/reverse/finish", json={"session_id": sess_id}).status_code == 401

        # With wrong token -> 403
        assert client.post(
            "/api/interviews/reverse/ask",
            json={"session_id": sess_id, "message": "Hi", "session_token": "bad"},
        ).status_code == 403

        # With valid token -> 200
        ok_res = client.post(
            "/api/interviews/reverse/ask",
            json={"session_id": sess_id, "message": "Explain hash map collisions.", "session_token": sess_token},
        )
        assert ok_res.status_code == 200


# =============================================================================
# 6. P1 – Database Reliability & Isolated Alembic Migration Tests
# =============================================================================

class TestDatabaseReliability:
    def test_init_db_fails_loudly_on_unavailable_database(self):
        with patch("backend.app.db.database.verify_db_connection", side_effect=RuntimeError("db unreachable")):
            with pytest.raises(RuntimeError, match="db unreachable"):
                init_db()

    def test_alembic_peer_room_migration_on_isolated_temp_copy(self):
        # Never touch backend/career_agent.db directly; copy to a temp file
        tmp_dir = tempfile.mkdtemp(prefix="alembic_sec_test_")
        try:
            src_db = _BACKEND_DIR / "career_agent.db"
            dst_db = Path(tmp_dir) / "test_copy.db"
            if src_db.exists():
                shutil.copy2(src_db, dst_db)
                # Remove any stale _alembic_tmp_* in the TEMP copy only
                con = sqlite3.connect(str(dst_db))
                for (tbl,) in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND name LIKE '_alembic_tmp_%'").fetchall():
                    con.execute(f"DROP TABLE IF EXISTS {tbl}")
                con.commit()
                user_count_before = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
                con.close()
            else:
                # Fresh CI checkout (career_agent.db is gitignored): build a minimal
                # pre-migration schema so the real b2c3d4e5f6a7 upgrade is still tested.
                con = sqlite3.connect(str(dst_db))
                con.execute(
                    "CREATE TABLE users (id VARCHAR(64) PRIMARY KEY, email VARCHAR(255))"
                )
                con.execute(
                    "INSERT INTO users (id, email) VALUES ('mig-u1', 'mig@example.com')"
                )
                con.execute(
                    "CREATE TABLE peer_room_sessions (id VARCHAR(64) PRIMARY KEY, status VARCHAR(32))"
                )
                con.execute(
                    "CREATE TABLE reminder_logs (id INTEGER PRIMARY KEY, user_id VARCHAR(64), reminder_date VARCHAR(32))"
                )
                con.commit()
                user_count_before = 1
                con.close()

            cfg = Config(str(_BACKEND_DIR / "alembic.ini"))
            cfg.set_main_option("script_location", str(_BACKEND_DIR / "alembic"))
            cfg.set_main_option("sqlalchemy.url", f"sqlite:///{dst_db.as_posix()}")

            command.stamp(cfg, "a1b2c3d4e5f6")
            command.upgrade(cfg, "head")

            con = sqlite3.connect(str(dst_db))
            cols = [r[1] for r in con.execute("PRAGMA table_info(peer_room_sessions)").fetchall()]
            user_count_after = con.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            con.close()

            assert "owner_id" in cols
            assert "access_token_hash" in cols
            assert "expires_at" in cols
            assert user_count_after == user_count_before
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)


# =============================================================================
# 7. P1/P2 – Error Handling, Redaction, XSS, Moderation, Metrics, CORS & Headers
# =============================================================================

class TestErrorsHeadersAndBonusFixes:
    def test_log_redaction_and_correlation_id_sanitization(self):
        raw = (
            "Authorization: Bearer eyJhbGciOi.payload.sig "
            "password=SuperSecret!123 api_key=sk-123456 "
            "https://example.com?key=AIzaSECRET999 "
            "contact=alice@example.com"
        )
        red = redact_sensitive_data(raw)
        assert "eyJhbGciOi" not in red
        assert "SuperSecret!123" not in red
        assert "sk-123456" not in red
        assert "AIzaSECRET999" not in red
        assert "alice@example.com" not in red

        # CRLF / injection attempt replaced with UUID
        clean_id = sanitize_correlation_id("bad\r\nheader-injection")
        assert "\r" not in clean_id and "\n" not in clean_id
        assert sanitize_correlation_id("req-abc-123") == "req-abc-123"

    def test_readiness_probe_hides_raw_db_error(self, client):
        with patch("backend.app.main.engine.connect", side_effect=RuntimeError("SELECT * FROM secrets failed at /var/db")):
            res = client.get("/api/ready")
            assert res.status_code == 503
            body = res.json()
            assert "secrets" not in json.dumps(body)
            assert "/var/db" not in json.dumps(body)
            assert "correlation_id" in body

    def test_monitoring_metrics_requires_internal_secret_or_admin(self, client):
        assert client.get("/api/monitoring/metrics").status_code == 401
        tok, _ = _register_user(client, "cand_metrics@testsec.com")
        assert client.get("/api/monitoring/metrics", headers={"Authorization": f"Bearer {tok}"}).status_code == 403
        with patch.dict(os.environ, {"INTERNAL_SCHEDULER_KEY": "metrics_secret_key_xyz"}):
            ok = client.get("/api/monitoring/metrics", headers={"X-Internal-Secret": "metrics_secret_key_xyz"})
            assert ok.status_code == 200

    def test_experience_moderation_requires_admin_role(self, client):
        assert client.patch("/api/experiences/exp-seed-001/moderate", json={"moderation_status": "REJECTED"}).status_code == 401
        tok, _ = _register_user(client, "cand_mod@testsec.com")
        assert client.patch(
            "/api/experiences/exp-seed-001/moderate",
            json={"moderation_status": "REJECTED"},
            headers={"Authorization": f"Bearer {tok}"},
        ).status_code == 403

    def test_html_interview_export_escapes_xss_payloads(self, client):
        tok, user = _register_user(client, "xss_test@testsec.com", name="<script>alert(1)</script>")
        headers = {"Authorization": f"Bearer {tok}"}
        create_res = client.post(
            "/api/interviews",
            json={
                "role": "<img src=x onerror=alert(2)>",
                "overall_score": 80,
                "feedback_summary": "<svg onload=alert(3)>",
            },
            headers=headers,
        )
        assert create_res.status_code == 200
        int_id = create_res.json()["id"]
        exp_res = client.get(f"/api/interviews/{int_id}/export?format=html", headers=headers)
        assert exp_res.status_code == 200
        assert "<script>alert(1)</script>" not in exp_res.text
        assert "<img src=x onerror=alert(2)>" not in exp_res.text
        assert "<svg onload=alert(3)>" not in exp_res.text
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in exp_res.text

    def test_security_headers_csp_and_conditional_hsts(self, client):
        # HTTP request should NOT include HSTS
        res_http = client.get("/api/health")
        assert res_http.status_code == 200
        assert res_http.headers.get("X-Content-Type-Options") == "nosniff"
        assert res_http.headers.get("X-Frame-Options") == "DENY"
        assert "Content-Security-Policy" in res_http.headers
        assert "default-src 'none'" in res_http.headers["Content-Security-Policy"]
        assert "Strict-Transport-Security" not in res_http.headers
        assert "X-Request-ID" in res_http.headers

        # HTTPS request with HSTS enabled includes HSTS
        with patch.dict(os.environ, {"ENABLE_HSTS": "true"}):
            res_https = client.get("/api/health", headers={"X-Forwarded-Proto": "https"})
            assert "Strict-Transport-Security" in res_https.headers

    def test_cors_restricts_methods_and_headers(self, client):
        res = client.options(
            "/api/auth/login",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "Authorization,Content-Type",
            },
        )
        allow_methods = res.headers.get("access-control-allow-methods", "")
        allow_headers = res.headers.get("access-control-allow-headers", "")
        assert "*" not in allow_methods
        assert "*" not in allow_headers
        assert "POST" in allow_methods
