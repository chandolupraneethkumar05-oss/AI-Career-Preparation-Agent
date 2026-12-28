"""
AI Resource Abuse Prevention, Quotas, Concurrency Limits & Usage Tracking
AI Career Preparation Agent
"""

import hashlib
import logging
import os
import threading
import time
from contextlib import contextmanager
from typing import Dict, Optional

from fastapi import HTTPException, status

from ...core.config import get_runtime_setting
from ...core.logging_config import ai_metrics_tracker
from ...core.rate_limiter import RedisUnavailableError
from ...core.security import rate_limiter

logger = logging.getLogger("ai.usage_guard")

# Rough blended USD per 1K tokens for telemetry/budget awareness
_MODEL_COST_PER_1K_TOKENS_USD: Dict[str, float] = {
    "openai": 0.0006,
    "gemini": 0.0003,
    "groq": 0.0004,
    "nvidia": 0.0005,
    "xai": 0.0020,
    "huggingface": 0.0004,
    "local": 0.0,
}


def estimate_tokens(text: Optional[str]) -> int:
    """Fast conservative token approximation (~4 chars per token)."""
    if not text:
        return 0
    return max(1, (len(text) + 3) // 4)


def estimate_cost_usd(provider: str, tokens_in: int, tokens_out: int) -> float:
    p_low = (provider or "local").lower()
    rate = 0.0
    for key, val in _MODEL_COST_PER_1K_TOKENS_USD.items():
        if key in p_low:
            rate = val
            break
    return round(((tokens_in + tokens_out) / 1000.0) * rate, 6)


def record_ai_usage(provider: str, prompt: str, response_text: Optional[str]) -> None:
    """Records provider invocation, token estimates, and estimated cost."""
    tokens_in = estimate_tokens(prompt)
    tokens_out = estimate_tokens(response_text)
    cost = estimate_cost_usd(provider, tokens_in, tokens_out)
    ai_metrics_tracker.record_call(
        provider=provider,
        tokens_in=tokens_in,
        tokens_out=tokens_out,
        estimated_cost_usd=cost,
    )


def enforce_prompt_budget(text: str, max_chars: Optional[int] = None) -> str:
    """Caps prompt size sent to external AI providers to protect token budgets."""
    limit = max_chars
    if limit is None:
        try:
            limit = int(get_runtime_setting("AI_MAX_PROMPT_CHARS", "AI_MAX_PROMPT_CHARS") or 24000)
        except (TypeError, ValueError):
            limit = 24000
    limit = max(500, limit)
    if len(text) <= limit:
        return text
    logger.warning("Prompt truncated from %d to %d chars to enforce token budget", len(text), limit)
    return text[:limit]


def get_provider_timeout_seconds(default: int = 15) -> int:
    try:
        return max(3, int(get_runtime_setting("AI_PROVIDER_TIMEOUT_SECONDS", "AI_PROVIDER_TIMEOUT_SECONDS") or default))
    except (TypeError, ValueError):
        return default


def get_cascade_timeout_seconds(default: int = 25) -> int:
    try:
        return max(5, int(get_runtime_setting("AI_CASCADE_TOTAL_TIMEOUT_SECONDS", "AI_CASCADE_TOTAL_TIMEOUT_SECONDS") or default))
    except (TypeError, ValueError):
        return default


def get_max_output_tokens(default: int = 4096) -> int:
    try:
        return max(256, int(get_runtime_setting("AI_MAX_OUTPUT_TOKENS", "AI_MAX_OUTPUT_TOKENS") or default))
    except (TypeError, ValueError):
        return default


def check_ai_quota(user_id: str, feature: str = "general", bypass_in_tests: bool = True) -> None:
    """
    Enforces per-user hourly and daily AI request quotas using the distributed rate limiter.
    Raises HTTP 429 with Retry-After when exceeded.
    """
    if (
        bypass_in_tests
        and (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("TESTING") == "1")
        and os.environ.get("AI_QUOTA_IN_TESTS") != "1"
    ):
        return

    hourly_limit = int(get_runtime_setting("AI_HOURLY_REQUEST_QUOTA", "AI_HOURLY_REQUEST_QUOTA") or 60)
    daily_limit = int(get_runtime_setting("AI_DAILY_REQUEST_QUOTA", "AI_DAILY_REQUEST_QUOTA") or 200)

    try:
        allowed_h, retry_h = rate_limiter.check(f"ai_quota_h:{user_id}", hourly_limit, 3600)
        if not allowed_h:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Hourly AI request quota ({hourly_limit}/hour) exceeded for '{feature}'. Please retry in {retry_h} seconds.",
                headers={"Retry-After": str(retry_h)},
            )
        allowed_d, retry_d = rate_limiter.check(f"ai_quota_d:{user_id}", daily_limit, 86400)
        if not allowed_d:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=f"Daily AI request quota ({daily_limit}/day) exceeded for '{feature}'. Please retry in {retry_d} seconds.",
                headers={"Retry-After": str(retry_d)},
            )
    except RedisUnavailableError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI quota enforcement backend is temporarily unavailable. Please retry shortly.",
            headers={"Retry-After": "5"},
        )


def check_duplicate_ai_request(
    user_id: str,
    feature: str,
    payload_text: str,
    cooldown_seconds: int = 5,
    bypass_in_tests: bool = True,
) -> None:
    """Prevents rapid accidental/malicious duplicate expensive AI requests."""
    if (
        bypass_in_tests
        and (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("TESTING") == "1")
        and os.environ.get("AI_QUOTA_IN_TESTS") != "1"
    ):
        return

    digest = hashlib.sha256(f"{feature}:{payload_text.strip()}".encode("utf-8")).hexdigest()[:16]
    try:
        allowed, retry_after = rate_limiter.check(f"ai_dedup:{user_id}:{digest}", 1, max(1, cooldown_seconds))
    except RedisUnavailableError:
        return
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Duplicate request detected. Please wait a few seconds before submitting the same request again.",
            headers={"Retry-After": str(retry_after)},
        )


class _UserConcurrencyLimiter:
    """Thread-safe per-user active AI request tracker (Redis-backed with in-memory fallback)."""

    def __init__(self, slot_ttl_seconds: int = 60):
        self._lock = threading.Lock()
        self._active: Dict[str, int] = {}
        self._redis_held: Dict[str, int] = {}
        self._slot_ttl_seconds = max(10, int(slot_ttl_seconds))

    def acquire(self, user_id: str, limit: int) -> bool:
        from ...core.redis_client import try_acquire_slot
        slot_key = f"ai_slot:{user_id}"
        redis_res = try_acquire_slot(slot_key, limit=limit, ttl_seconds=self._slot_ttl_seconds)
        if redis_res is not None:
            if redis_res:
                with self._lock:
                    self._redis_held[user_id] = self._redis_held.get(user_id, 0) + 1
            return redis_res

        with self._lock:
            current = self._active.get(user_id, 0)
            if current >= limit:
                return False
            self._active[user_id] = current + 1
            return True

    def release(self, user_id: str) -> None:
        from ...core.redis_client import release_slot
        with self._lock:
            held_in_redis = self._redis_held.get(user_id, 0)
            if held_in_redis > 0:
                if held_in_redis == 1:
                    self._redis_held.pop(user_id, None)
                else:
                    self._redis_held[user_id] = held_in_redis - 1
                use_redis = True
            else:
                use_redis = False

        if use_redis:
            release_slot(f"ai_slot:{user_id}")
            return

        with self._lock:
            current = self._active.get(user_id, 0)
            if current <= 1:
                self._active.pop(user_id, None)
            else:
                self._active[user_id] = current - 1

    def active_count(self, user_id: str) -> int:
        with self._lock:
            return self._active.get(user_id, 0) + self._redis_held.get(user_id, 0)

    def reset(self) -> None:
        with self._lock:
            self._active.clear()
            self._redis_held.clear()


ai_concurrency_limiter = _UserConcurrencyLimiter()


@contextmanager
def acquire_ai_slot(user_id: str, bypass_in_tests: bool = False):
    """Limits concurrent in-flight AI operations per user."""
    skip = (
        bypass_in_tests
        and (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("TESTING") == "1")
        and os.environ.get("AI_QUOTA_IN_TESTS") != "1"
    )
    if skip:
        yield
        return

    max_concurrent = max(1, int(get_runtime_setting("AI_MAX_CONCURRENT_PER_USER", "AI_MAX_CONCURRENT_PER_USER") or 4))
    if not ai_concurrency_limiter.acquire(user_id, max_concurrent):
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many concurrent AI requests (limit: {max_concurrent}). Please wait for an in-flight request to finish.",
            headers={"Retry-After": "3"},
        )
    try:
        yield
    finally:
        ai_concurrency_limiter.release(user_id)
