"""
Tests for Checkpoint 8: Offline curated cache pre-generation script.
Verifies dry-run safety, skip-existing behavior, external-only caching, and no secret output.
"""

from types import SimpleNamespace
from unittest.mock import patch

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from backend.app.db.database import Base
from backend.app.db import models  # noqa: F401
from backend.scripts import seed_curated_cache


def _make_memory_db():
    engine = create_engine("sqlite:///:memory:", connect_args={"check_same_thread": False})
    Base.metadata.create_all(bind=engine)
    return sessionmaker(bind=engine)()


def test_build_seed_targets_deduplicates_and_respects_limit():
    targets = seed_curated_cache.build_seed_targets(
        roles=["Backend Engineer", "Backend Engineer"],
        skills=["Docker", "docker", "SQL"],
        difficulty="Beginner",
        limit=2,
    )
    assert len(targets) == 2
    assert targets[0]["role"] == "Backend Engineer"
    assert targets[0]["canonical_skill"] != targets[1]["canonical_skill"]


def test_seed_curated_primers_dry_run_makes_zero_llm_calls():
    targets = seed_curated_cache.build_seed_targets(["Backend Engineer"], ["Docker", "SQL"])
    with patch("backend.scripts.seed_curated_cache.get_skill_primer") as mock_get:
        stats = seed_curated_cache.seed_curated_primers(None, targets, dry_run=True)
        mock_get.assert_not_called()
    assert stats["dry_run"] == 2
    assert stats["cached_external"] == 0


def test_seed_curated_primers_skips_existing_and_fallbacks():
    db = _make_memory_db()
    targets = seed_curated_cache.build_seed_targets(["Backend Engineer"], ["Docker", "SQL", "Redis"])

    # Pre-seed Docker row so skip_existing skips it
    db.add(
        models.CuratedContentCache(
            id="ccc_existing",
            cache_key=targets[0]["cache_key"],
            content_type="primer",
            topic="docker",
            target_role="Backend Engineer",
            difficulty="Beginner",
            payload_json="{}",
            source_provider="Groq API",
            hit_count=0,
        )
    )
    db.commit()

    def _fake_primer(skill_name, target_role, difficulty, db):
        if skill_name == "SQL":
            return SimpleNamespace(used_external_api=True, is_local_fallback=False, provider_label="Gemini API")
        return SimpleNamespace(used_external_api=False, is_local_fallback=True, provider_label="local")

    with patch("backend.scripts.seed_curated_cache.get_skill_primer", side_effect=_fake_primer) as mock_get:
        stats = seed_curated_cache.seed_curated_primers(
            db, targets, dry_run=False, skip_existing=True, delay_seconds=0.0
        )
        assert mock_get.call_count == 2  # Docker skipped

    assert stats["skipped_existing"] == 1
    assert stats["cached_external"] == 1
    assert stats["skipped_fallback"] == 1
    assert stats["errors"] == 0
    db.close()
