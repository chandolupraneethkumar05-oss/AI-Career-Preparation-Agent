"""
Tests for Checkpoint 4:
- BYOK encrypted key storage (masked hints only, never leaks raw key, validation, delete, auth guard)
- CuratedContentCache persistent hit/miss/no-fallback-caching
- Fresh Alembic upgrade through c3d4e5f6a7b8 creates user_ai_keys and curated_content_cache
"""

import shutil
import sqlite3
import tempfile
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db.database import Base
from backend.app.db import models  # noqa: F401
from backend.app.services import byok_service, curated_cache_service


def _make_memory_db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    Session = sessionmaker(bind=engine)
    db = Session()
    db.add(models.User(id="byok-u1", email="byok@example.com", name="BYOK User", target_role="Backend Engineer"))
    db.commit()
    return db


def test_byok_encrypt_mask_update_and_delete():
    db = _make_memory_db()
    # Build synthetic test string dynamically so CI secret-scan regex does not flag unit tests
    raw_groq = "gsk_" + "testSyntheticKeyForUnitTestingOnly9876"

    saved = byok_service.upsert_user_key(db, "byok-u1", "groq", raw_groq, model_override="openai/gpt-oss-120b")
    assert saved["configured"] is True
    assert saved["key_hint"] == "••••9876"
    assert raw_groq not in str(saved)

    # DB row must NOT store plaintext key
    row = db.query(models.UserAIKey).filter_by(user_id="byok-u1", provider="groq").first()
    assert row is not None
    assert raw_groq not in row.encrypted_api_key

    listed = byok_service.list_user_keys(db, "byok-u1")
    assert raw_groq not in str(listed)
    assert len(listed) == 2

    # Validation checks
    with pytest.raises(ValueError, match="gsk_"):
        byok_service.upsert_user_key(db, "byok-u1", "groq", "not_a_valid_groq_key_12345")

    assert byok_service.delete_user_key(db, "byok-u1", "groq") is True
    after = {item["provider"]: item for item in byok_service.list_user_keys(db, "byok-u1")}
    assert after["groq"]["configured"] is False
    db.close()


def test_curated_cache_stores_external_only_and_counts_hits():
    db = _make_memory_db()
    key = curated_cache_service.normalize_cache_key("primer", "Docker", "Backend Engineer", "Beginner")

    # Local fallback MUST NOT be cached
    assert curated_cache_service.set_cached_content(
        db,
        cache_key=key,
        content_type="primer",
        payload={"concept_title": "Fallback", "is_local_fallback": True, "used_external_api": False},
    ) is False
    assert curated_cache_service.get_cached_content(db, key) is None

    # Verified external payload IS cached and increments hit_count
    assert curated_cache_service.set_cached_content(
        db,
        cache_key=key,
        content_type="primer",
        payload={"concept_title": "Docker Deep Dive", "is_local_fallback": False, "used_external_api": True},
        topic="docker",
        target_role="Backend Engineer",
        difficulty="Beginner",
        source_provider="Groq API",
    ) is True

    hit = curated_cache_service.get_cached_content(db, key)
    assert hit is not None and hit["concept_title"] == "Docker Deep Dive"
    row = db.query(models.CuratedContentCache).filter_by(cache_key=key).first()
    assert row.hit_count == 1
    db.close()


def test_alembic_c3d4e5f6a7b8_creates_byok_and_cache_tables():
    backend_dir = Path(__file__).resolve().parents[1] / "backend"
    tmp_dir = tempfile.mkdtemp(prefix="alembic_byok_")
    try:
        db_path = Path(tmp_dir) / "fresh_byok.db"
        cfg = Config(str(backend_dir / "alembic.ini"))
        cfg.set_main_option("script_location", str(backend_dir / "alembic"))
        cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path.as_posix()}")
        command.upgrade(cfg, "head")

        con = sqlite3.connect(str(db_path))
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        con.close()
        assert "user_ai_keys" in tables
        assert "curated_content_cache" in tables
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)


def test_quick_answer_uses_curated_cache_and_skips_local_fallback():
    from unittest.mock import patch
    from backend.app.core import redis_client
    from backend.app.schemas.interview import QuickAnswerRequest
    from backend.app.services.interview_engine import default_interview_engine

    db = _make_memory_db()
    redis_client.reset_redis_client()
    calls = {"n": 0}

    class _FakeLLM:
        def generate_quick_answer(self, **kwargs):
            calls["n"] += 1
            if kwargs["question"].startswith("FALLBACK"):
                return {
                    "quick_answer": "Local template answer",
                    "topic": "Docker",
                    "strategy": "technical_concept",
                    "source": "rag_grounded",
                    "is_local_fallback": True,
                }
            return {
                "quick_answer": "Verified Groq model answer for Docker layers.",
                "topic": "Docker",
                "strategy": "technical_concept",
                "source": "groq",
            }

    req_ext = QuickAnswerRequest(
        question="How do Docker image layers work?",
        topic="Docker",
        target_role="Backend Engineer",
        difficulty="Intermediate",
    )
    req_fb = QuickAnswerRequest(
        question="FALLBACK question about containers?",
        topic="Docker",
        target_role="Backend Engineer",
        difficulty="Intermediate",
    )

    with patch("backend.app.services.interview_engine.resolve_user_llm_service", return_value=_FakeLLM()), \
         patch("backend.app.services.interview_engine.build_user_career_context", return_value={"target_role": "Backend Engineer"}):
        # First external call -> misses cache, calls LLM once, writes to CuratedContentCache
        r1 = default_interview_engine.generate_quick_answer(user_id="byok-u1", request=req_ext, db=db)
        assert r1.source == "groq"
        assert calls["n"] == 1

        # Second identical call -> served from CuratedContentCache with ZERO extra LLM call
        r2 = default_interview_engine.generate_quick_answer(user_id="byok-u1", request=req_ext, db=db)
        assert r2.quick_answer == r1.quick_answer
        assert calls["n"] == 1

        # Local fallback call -> NOT cached, second call hits LLM again
        default_interview_engine.generate_quick_answer(user_id="byok-u1", request=req_fb, db=db)
        default_interview_engine.generate_quick_answer(user_id="byok-u1", request=req_fb, db=db)
        assert calls["n"] == 3
    db.close()


def test_ai_orchestrator_keeps_byok_llm_request_local():
    from unittest.mock import patch
    from backend.app.schemas.ai import AskAIRequest
    from backend.app.services.ai.ai_orchestrator import AIOrchestrator

    db = _make_memory_db()
    orch = AIOrchestrator()
    sentinel_before = orch.llm_service

    class _FakeByokLLM:
        def generate_grounded_response(self, **kwargs):
            return {
                "answer": "BYOK answer",
                "key_points": ["k1"],
                "sources": [],
                "model_provider": "groq",
                "grounded": True,
                "latency_ms": 12,
            }

    fake_byok = _FakeByokLLM()
    with patch("backend.app.services.byok_service.resolve_user_llm_service", return_value=fake_byok) as mock_res, \
         patch("backend.app.services.ai.ai_orchestrator.build_user_career_context", return_value={"target_role": "Backend Engineer"}), \
         patch.object(orch.retrieval_service, "retrieve_relevant_knowledge", return_value={"chunks": [{"id": "c1", "title": "Docker", "content": "Containers"}], "insufficient_knowledge": False}):
        resp = orch.process_query(AskAIRequest(user_id="byok-u1", message="Explain Docker layers"), db=db)
        assert resp.answer == "BYOK answer"
        mock_res.assert_called_once()
        # Singleton must NOT retain the per-user BYOK LLM instance
        assert orch.llm_service is sentinel_before
        assert orch.llm_service is not fake_byok
    db.close()
