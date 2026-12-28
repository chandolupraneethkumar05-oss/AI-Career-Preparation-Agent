"""
Persistent DB-Backed Curated Content Cache
AI Career Preparation Agent

Stores verified external-LLM-generated reusable content (JIT primers, model answers,
core interview questions) so repeat campus queries are served in milliseconds at $0 cost.
Never caches local fallback/template responses.
"""

import json
import logging
import uuid
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session

from ..db.models import CuratedContentCache, utc_now

logger = logging.getLogger("curated_cache")


def normalize_cache_key(content_type: str, topic: str, target_role: str = "", difficulty: str = "") -> str:
    parts = [
        content_type.strip().lower(),
        topic.strip().lower()[:100],
        target_role.strip().lower()[:80],
        difficulty.strip().lower()[:32],
    ]
    return ":".join(parts)[:255]


def get_cached_content(db: Optional[Session], cache_key: str) -> Optional[Dict[str, Any]]:
    if db is None or not cache_key:
        return None
    try:
        row = db.query(CuratedContentCache).filter(CuratedContentCache.cache_key == cache_key).first()
        if not row:
            return None
        payload = json.loads(row.payload_json)
        if not isinstance(payload, dict):
            return None
        try:
            row.hit_count = int(row.hit_count or 0) + 1
            row.updated_at = utc_now()
            db.commit()
        except Exception:
            db.rollback()
        return payload
    except Exception as exc:
        logger.debug("Curated cache lookup skipped (%s)", type(exc).__name__)
        return None


def set_cached_content(
    db: Optional[Session],
    *,
    cache_key: str,
    content_type: str,
    payload: Dict[str, Any],
    topic: str = "",
    target_role: str = "",
    difficulty: str = "",
    source_provider: str = "",
) -> bool:
    if db is None or not cache_key or not isinstance(payload, dict):
        return False
    # Never pollute the shared cache with local fallback outputs
    if payload.get("is_local_fallback") is True or payload.get("used_external_api") is False:
        return False
    try:
        now = utc_now()
        serialized = json.dumps(payload)
        existing = db.query(CuratedContentCache).filter(CuratedContentCache.cache_key == cache_key).first()
        if existing:
            existing.payload_json = serialized
            existing.source_provider = source_provider[:128]
            existing.updated_at = now
        else:
            db.add(
                CuratedContentCache(
                    id=f"ccc_{uuid.uuid4().hex[:12]}",
                    cache_key=cache_key[:255],
                    content_type=content_type[:32],
                    topic=topic[:128],
                    target_role=target_role[:128],
                    difficulty=difficulty[:32],
                    payload_json=serialized,
                    source_provider=source_provider[:128],
                    hit_count=0,
                    created_at=now,
                    updated_at=now,
                )
            )
        db.commit()
        return True
    except Exception as exc:
        db.rollback()
        logger.warning("Curated cache write skipped (%s)", type(exc).__name__)
        return False
