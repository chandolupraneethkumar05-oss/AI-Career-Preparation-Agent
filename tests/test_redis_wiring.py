"""
Unit tests for Checkpoint 2: Shared Redis wiring (primer cache, AI concurrency slots, scheduler lock).
Uses an in-memory fake Redis client implementing get/set(nx,ex)/eval semantics so tests run in CI
with zero external Redis daemon required.
"""

from unittest.mock import patch

import pytest

from backend.app.core import redis_client
from backend.app.schemas.skill import PrimerQuizQuestion, SkillPrimerResponse
from backend.app.services import primer_service
from backend.app.services.ai.usage_guard import _UserConcurrencyLimiter
from backend.app.services.scheduler import ProactiveScheduler


class _FakeRedis:
    def __init__(self):
        self.store = {}
        self.ttls = {}

    def get(self, key):
        return self.store.get(key)

    def set(self, key, value, nx=False, ex=None):
        if nx and key in self.store:
            return False
        self.store[key] = value
        if ex is not None:
            self.ttls[key] = ex
        return True

    def delete(self, key):
        existed = key in self.store
        self.store.pop(key, None)
        self.ttls.pop(key, None)
        return 1 if existed else 0

    def ping(self):
        return True

    def eval(self, script, numkeys, *args):
        key = args[0]
        if "INCR" in script:
            limit = int(args[1])
            ttl = int(args[2])
            current = int(self.store.get(key) or 0)
            if current >= limit:
                return 0
            nxt = current + 1
            self.store[key] = str(nxt)
            self.ttls[key] = ttl
            return nxt
        if "DECR" in script:
            current = int(self.store.get(key) or 0)
            if current <= 1:
                self.delete(key)
                return 0
            nxt = current - 1
            self.store[key] = str(nxt)
            return nxt
        if "GET" in script and "DEL" in script:
            token = args[1]
            if self.store.get(key) == token:
                return self.delete(key)
            return 0
        raise NotImplementedError(script)


@pytest.fixture(autouse=True)
def _clean_redis():
    redis_client.reset_redis_client()
    primer_service._PRIMER_CACHE.clear()
    primer_service._LATEST_PRIMER_BY_SKILL.clear()
    yield
    redis_client.reset_redis_client()
    primer_service._PRIMER_CACHE.clear()
    primer_service._LATEST_PRIMER_BY_SKILL.clear()


def test_primer_cache_shared_across_replicas_via_redis():
    fake = _FakeRedis()
    redis_client.set_redis_client(fake)

    sample = SkillPrimerResponse(
        skill_name="Docker",
        concept_title="Docker Fundamentals",
        plain_english_definition="Containers isolate processes.",
        why_role_needs_it="Consistent builds.",
        core_mental_models=["Dockerfile", "Image", "Container"],
        interview_golden_qa={"question": "VM vs Container?", "answer": "Shared kernel."},
        verification_quiz=[
            PrimerQuizQuestion(id=1, question="Q1?", options=["A", "B"], correct_option_index=0, explanation="E1"),
            PrimerQuizQuestion(id=2, question="Q2?", options=["A", "B"], correct_option_index=0, explanation="E2"),
        ],
    )
    primer_service._cache_primer("docker", "Backend Engineer", "Intermediate", sample)

    # Simulate another replica with empty local RAM cache
    primer_service._PRIMER_CACHE.clear()
    primer_service._LATEST_PRIMER_BY_SKILL.clear()

    loaded = primer_service._get_cached_primer("docker", "Backend Engineer", "Intermediate")
    assert loaded is not None
    assert loaded.concept_title == "Docker Fundamentals"
    assert len(loaded.verification_quiz) == 2
    assert fake.ttls["primer:docker:backend engineer:intermediate"] == 3600


def test_ai_concurrency_slots_enforced_in_redis():
    fake = _FakeRedis()
    redis_client.set_redis_client(fake)
    limiter = _UserConcurrencyLimiter(slot_ttl_seconds=60)

    assert limiter.acquire("u1", limit=2) is True
    assert limiter.acquire("u1", limit=2) is True
    assert limiter.acquire("u1", limit=2) is False
    assert fake.store["ai_slot:u1"] == "2"

    limiter.release("u1")
    assert limiter.acquire("u1", limit=2) is True
    limiter.release("u1")
    limiter.release("u1")
    assert "ai_slot:u1" not in fake.store


def test_scheduler_distributed_lock_prevents_duplicate_runs():
    fake = _FakeRedis()
    redis_client.set_redis_client(fake)
    sched = ProactiveScheduler()

    # Simulate another replica already holding the lock
    fake.set("sched:lock:reminders", "other-worker-token", nx=True, ex=180)
    assert sched.run_check_cycle() == []

    # After lock is cleared, this worker can acquire and release cleanly
    fake.delete("sched:lock:reminders")
    with patch("backend.app.services.scheduler.SessionLocal") as mock_sl:
        mock_db = mock_sl.return_value
        mock_db.query.return_value.filter.return_value.all.return_value = []
        assert sched.run_check_cycle() == []
    assert "sched:lock:reminders" not in fake.store


def test_graceful_fallback_without_redis():
    with redis_client.distributed_lock("sched:lock:test") as should_run:
        assert should_run is True

    limiter = _UserConcurrencyLimiter()
    assert limiter.acquire("u_mem", limit=1) is True
    assert limiter.acquire("u_mem", limit=1) is False
    limiter.release("u_mem")
    assert limiter.acquire("u_mem", limit=1) is True


def test_normalize_database_url_rewrites_neon_urls():
    from backend.app.core.config import normalize_database_url

    assert (
        normalize_database_url("postgres://user:pass@ep-demo.neon.tech/neondb?sslmode=require")
        == "postgresql+psycopg://user:pass@ep-demo.neon.tech/neondb?sslmode=require"
    )
    assert (
        normalize_database_url("postgresql://user:pass@ep-demo.neon.tech/neondb?sslmode=require")
        == "postgresql+psycopg://user:pass@ep-demo.neon.tech/neondb?sslmode=require"
    )
    assert (
        normalize_database_url("postgresql+psycopg://user:pass@ep-demo.neon.tech/neondb?sslmode=require")
        == "postgresql+psycopg://user:pass@ep-demo.neon.tech/neondb?sslmode=require"
    )
    assert normalize_database_url("sqlite:///./career_agent.db") == "sqlite:///./career_agent.db"


def test_redis_status_and_ready_endpoint_safe_reporting(monkeypatch):
    from fastapi.testclient import TestClient
    from backend.app.main import app

    monkeypatch.setenv("REDIS_URL", "")
    assert redis_client.get_redis_status() == "unconfigured"

    fake = _FakeRedis()
    redis_client.set_redis_client(fake)
    assert redis_client.get_redis_status() == "connected"

    res = TestClient(app).get("/api/ready")
    assert res.status_code == 200
    body = res.json()
    assert body["database"] == "connected"
    assert body["redis"] == "connected"

    class _DownRedis:
        def ping(self):
            raise ConnectionError("boom")

    redis_client.set_redis_client(_DownRedis())
    assert redis_client.get_redis_status() == "unreachable"
    # App degrades gracefully so /api/ready stays 200 while reporting redis=unreachable
    res2 = TestClient(app).get("/api/ready")
    assert res2.status_code == 200
    assert res2.json()["redis"] == "unreachable"
    assert "boom" not in res2.text


def test_normalize_redis_url_handles_upstash_cli_paste():
    # Synthetic non-secret placeholder URL (never a real token)
    raw_cli = "redis-cli --tls -u redis://default:fake_pw@example-123.upstash.io:6379"
    assert redis_client.normalize_redis_url(raw_cli) == "rediss://default:fake_pw@example-123.upstash.io:6379"
    assert redis_client.normalize_redis_url("  'rediss://localhost:6380/0'  ") == "rediss://localhost:6380/0"
    assert redis_client.normalize_redis_url("redis://localhost:6379/0") == "redis://localhost:6379/0"
    assert redis_client.normalize_redis_url("") == ""
