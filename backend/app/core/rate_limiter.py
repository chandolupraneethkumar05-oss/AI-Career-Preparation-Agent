"""
Distributed Redis-Backed Sliding Window Rate Limiter
AI Career Preparation Agent

Provides:
- Atomic Redis Lua sliding-window rate limiting shared across workers/instances.
- Safe bounded in-memory fallback when Redis is unconfigured or temporarily unavailable
  (with optional fail-closed mode via RATE_LIMIT_FAIL_CLOSED=true).
- Per-IP and per-user enforcement helpers.
"""

import logging
import math
import threading
import time
import uuid
from typing import Any, Optional, Tuple

from .config import _parse_bool, get_runtime_setting, is_runtime_production

logger = logging.getLogger("rate_limiter")

# Atomic sliding window log script in Redis Lua:
# KEYS[1] = rate limit key
# ARGV[1] = current timestamp in ms
# ARGV[2] = window size in ms
# ARGV[3] = max requests allowed in window
# ARGV[4] = unique member id
# Returns {allowed (1|0), retry_after_seconds}
_SLIDING_WINDOW_LUA = """
local key = KEYS[1]
local now = tonumber(ARGV[1])
local window = tonumber(ARGV[2])
local limit = tonumber(ARGV[3])
local member = ARGV[4]
local cutoff = now - window

redis.call('ZREMRANGEBYSCORE', key, '-inf', cutoff)
local count = redis.call('ZCARD', key)

if count >= limit then
    local oldest = redis.call('ZRANGE', key, 0, 0, 'WITHSCORES')
    local retry_ms = window
    if oldest and #oldest >= 2 then
        local earliest = tonumber(oldest[2])
        retry_ms = math.max(1000, (earliest + window) - now)
    end
    redis.call('PEXPIRE', key, window)
    return {0, math.ceil(retry_ms / 1000)}
end

redis.call('ZADD', key, now, member)
redis.call('PEXPIRE', key, window)
return {1, 0}
"""


class SlidingWindowRateLimiter:
    """
    Thread-safe bounded in-memory sliding window rate limiter with automatic memory cleanup.
    Used directly in local single-process development or as a circuit-broken fallback
    when Redis is unavailable.
    """

    def __init__(self, max_entries: int = 10000, cleanup_interval_seconds: float = 60.0):
        self._lock = threading.Lock()
        self._history: dict[str, tuple[list[float], float]] = {}
        self._max_entries = max(1, max_entries)
        self._cleanup_interval_seconds = max(0.0, cleanup_interval_seconds)
        self._last_cleanup = time.time()

    def _prune_unlocked(self, now: float) -> int:
        removed = 0
        stale_keys = []
        for k, (times, win) in self._history.items():
            cutoff = now - win
            valid = [t for t in times if t > cutoff]
            if not valid:
                stale_keys.append(k)
            elif len(valid) != len(times):
                self._history[k] = (valid, win)
        for k in stale_keys:
            del self._history[k]
            removed += 1
        self._last_cleanup = now
        return removed

    def prune_expired(self, now: Optional[float] = None) -> int:
        ts = now if now is not None else time.time()
        with self._lock:
            return self._prune_unlocked(ts)

    def check(self, key: str, max_requests: int, window_seconds: int) -> Tuple[bool, int]:
        if max_requests <= 0:
            return False, max(1, int(window_seconds))

        now = time.time()
        win = float(max(1, window_seconds))
        cutoff = now - win
        with self._lock:
            if (
                (now - self._last_cleanup) >= self._cleanup_interval_seconds
                or len(self._history) >= self._max_entries
            ):
                self._prune_unlocked(now)

            existing = self._history.get(key)
            if existing is not None:
                valid_times = [t for t in existing[0] if t > cutoff]
            else:
                valid_times = []

            if len(valid_times) >= max_requests:
                earliest = valid_times[0]
                retry_after = max(1, int(math.ceil(earliest + win - now)))
                self._history[key] = (valid_times, win)
                return False, retry_after

            if key not in self._history and len(self._history) >= self._max_entries:
                oldest_key = min(
                    self._history.keys(),
                    key=lambda k: self._history[k][0][-1] if self._history[k][0] else 0.0,
                )
                del self._history[oldest_key]

            valid_times.append(now)
            self._history[key] = (valid_times, win)
            return True, 0

    def active_key_count(self) -> int:
        with self._lock:
            return len(self._history)

    def clear(self) -> None:
        with self._lock:
            self._history.clear()
            self._last_cleanup = time.time()


class RedisUnavailableError(RuntimeError):
    """Raised when Redis is required (fail-closed mode) and unreachable."""


class DistributedRateLimiter:
    """
    Hybrid Redis + bounded in-memory sliding-window rate limiter.
    - When REDIS_URL is configured, executes atomic Lua sliding-window operations in Redis.
    - When Redis fails or is unreachable:
      * If RATE_LIMIT_FAIL_CLOSED=true (strict production mode) and fail_closed=True, raises RedisUnavailableError.
      * Otherwise falls back to a bounded in-memory limiter (avoiding unbounded RAM growth)
        and logs a throttled warning, retrying Redis after a short cooldown.
    """

    def __init__(
        self,
        max_fallback_entries: int = 10000,
        reconnect_cooldown_seconds: float = 15.0,
        redis_client: Optional[Any] = None,
    ):
        self._fallback = SlidingWindowRateLimiter(max_entries=max_fallback_entries)
        self._lock = threading.Lock()
        self._client: Optional[Any] = redis_client
        self._client_url: Optional[str] = "injected" if redis_client is not None else None
        self._script: Optional[Any] = None
        self._last_failure_ts: float = 0.0
        self._reconnect_cooldown = max(1.0, reconnect_cooldown_seconds)
        self._last_warn_ts: float = 0.0

    def set_redis_client(self, client: Optional[Any]) -> None:
        """Explicitly inject a Redis client (primarily for testing or custom pools)."""
        with self._lock:
            self._client = client
            self._client_url = "injected" if client is not None else None
            self._script = None
            self._last_failure_ts = 0.0

    def _get_client(self) -> Optional[Any]:
        with self._lock:
            if self._client_url == "injected" and self._client is not None:
                return self._client

            redis_url = str(get_runtime_setting("REDIS_URL", "REDIS_URL") or "").strip()
            if not redis_url:
                return None

            now = time.time()
            if self._last_failure_ts and (now - self._last_failure_ts) < self._reconnect_cooldown:
                return None

            if self._client is not None and self._client_url == redis_url:
                return self._client

            try:
                import redis  # type: ignore

                client = redis.Redis.from_url(
                    redis_url,
                    socket_timeout=0.5,
                    socket_connect_timeout=0.5,
                    decode_responses=True,
                )
                self._client = client
                self._client_url = redis_url
                self._script = None
                return client
            except Exception as exc:
                self._last_failure_ts = now
                if (now - self._last_warn_ts) >= 30.0:
                    logger.warning("Failed to initialize Redis client for rate limiting: %s", type(exc).__name__)
                    self._last_warn_ts = now
                return None

    def _eval_redis(self, client: Any, key: str, max_requests: int, window_seconds: int) -> Tuple[bool, int]:
        now_ms = int(time.time() * 1000)
        window_ms = max(1000, int(window_seconds) * 1000)
        member = f"{now_ms}:{uuid.uuid4().hex[:12]}"
        redis_key = f"rl:{key}"

        if self._script is None and hasattr(client, "register_script"):
            self._script = client.register_script(_SLIDING_WINDOW_LUA)

        if self._script is not None:
            result = self._script(keys=[redis_key], args=[now_ms, window_ms, int(max_requests), member])
        else:
            result = client.eval(_SLIDING_WINDOW_LUA, 1, redis_key, now_ms, window_ms, int(max_requests), member)

        allowed = bool(int(result[0]))
        retry_after = max(0, int(result[1])) if not allowed else 0
        return allowed, retry_after

    def check(
        self,
        key: str,
        max_requests: int,
        window_seconds: int,
        fail_closed: Optional[bool] = None,
    ) -> Tuple[bool, int]:
        if max_requests <= 0:
            return False, max(1, int(window_seconds))

        effective_fail_closed = (
            fail_closed
            if fail_closed is not None
            else (
                is_runtime_production()
                and _parse_bool(get_runtime_setting("RATE_LIMIT_FAIL_CLOSED", "RATE_LIMIT_FAIL_CLOSED"), False)
            )
        )

        client = self._get_client()
        if client is not None:
            try:
                return self._eval_redis(client, key, max_requests, window_seconds)
            except Exception as exc:
                now = time.time()
                with self._lock:
                    if self._client_url != "injected":
                        self._last_failure_ts = now
                        self._client = None
                        self._script = None
                if (now - self._last_warn_ts) >= 30.0:
                    logger.warning(
                        "Redis rate limiter error (%s); %s",
                        type(exc).__name__,
                        "failing closed" if effective_fail_closed else "falling back to bounded in-memory limiter",
                    )
                    self._last_warn_ts = now
                if effective_fail_closed:
                    raise RedisUnavailableError("Rate limiting backend is temporarily unavailable.") from exc
        elif effective_fail_closed:
            raise RedisUnavailableError("Rate limiting backend is not configured or unavailable.")

        return self._fallback.check(key, max_requests, window_seconds)

    @property
    def backend_mode(self) -> str:
        return "redis" if self._get_client() is not None else "memory_fallback"

    def prune_expired(self, now: Optional[float] = None) -> int:
        return self._fallback.prune_expired(now=now)

    def active_key_count(self) -> int:
        return self._fallback.active_key_count()

    def clear(self) -> None:
        self._fallback.clear()
        with self._lock:
            self._last_failure_ts = 0.0
