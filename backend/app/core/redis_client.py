"""
Shared Redis Client Helper (Optional Multi-Worker Backing Store)
AI Career Preparation Agent

Provides:
- Thread-safe lazy Redis client created from REDIS_URL with reconnect cooldown.
- Graceful None return when REDIS_URL is unset or Redis is temporarily unreachable,
  so local dev and single-worker deployments keep running cleanly on in-memory fallbacks.
- JSON cache get/set helpers with TTL.
- Atomic distributed lock acquire/release (compare-and-delete via Lua).
- Atomic bounded counter slot acquire/release with TTL for AI concurrency guards.
"""

import json
import logging
import re
import threading
import time
import uuid
from contextlib import contextmanager
from typing import Any, Optional
from urllib.parse import urlparse

from .config import get_runtime_setting

logger = logging.getLogger("redis_client")

_LOCK = threading.Lock()
_CLIENT: Optional[Any] = None
_CLIENT_URL: Optional[str] = None
_LAST_FAILURE_TS: float = 0.0
_LAST_WARN_TS: float = 0.0
_RECONNECT_COOLDOWN_SECONDS: float = 15.0

_RELEASE_LOCK_LUA = """
if redis.call('GET', KEYS[1]) == ARGV[1] then
    return redis.call('DEL', KEYS[1])
else
    return 0
end
"""

_ACQUIRE_SLOT_LUA = """
local key = KEYS[1]
local limit = tonumber(ARGV[1])
local ttl = tonumber(ARGV[2])
local current = tonumber(redis.call('GET', key) or '0')
if current >= limit then
    return 0
end
local next_val = redis.call('INCR', key)
redis.call('EXPIRE', key, ttl)
return next_val
"""

_RELEASE_SLOT_LUA = """
local key = KEYS[1]
local current = tonumber(redis.call('GET', key) or '0')
if current <= 1 then
    redis.call('DEL', key)
    return 0
end
return redis.call('DECR', key)
"""


def set_redis_client(client: Optional[Any]) -> None:
    """Injects a Redis client (used by tests or custom connection pools)."""
    global _CLIENT, _CLIENT_URL, _LAST_FAILURE_TS
    with _LOCK:
        _CLIENT = client
        _CLIENT_URL = "injected" if client is not None else None
        _LAST_FAILURE_TS = 0.0


def reset_redis_client() -> None:
    """Clears cached/injected Redis client state."""
    set_redis_client(None)


def _mark_failure(exc: Exception, context: str) -> None:
    global _CLIENT, _CLIENT_URL, _LAST_FAILURE_TS, _LAST_WARN_TS
    now = time.time()
    with _LOCK:
        if _CLIENT_URL != "injected":
            _CLIENT = None
            _CLIENT_URL = None
            _LAST_FAILURE_TS = now
        should_warn = (now - _LAST_WARN_TS) >= 30.0
        if should_warn:
            _LAST_WARN_TS = now
    if should_warn:
        logger.warning("Redis %s failed (%s); falling back to in-memory behavior.", context, type(exc).__name__)


def normalize_redis_url(raw_url: str) -> str:
    """
    Safely normalizes Redis URLs copied from cloud dashboards (e.g., Upstash).
    - Strips surrounding quotes/whitespace.
    - Extracts the URL if pasted as a full `redis-cli --tls -u ...` command.
    - Upgrades `redis://` to `rediss://` when `--tls` is present or the host is `.upstash.io`.
    """
    clean = (raw_url or "").strip().strip('"').strip("'")
    if not clean:
        return ""
    had_tls_flag = bool(re.search(r"(^|\s)--tls(\s|$)", clean))
    m = re.search(r"(rediss?://\S+)", clean)
    if m:
        clean = m.group(1).strip('"').strip("'")
    try:
        parsed = urlparse(clean)
        host = (parsed.hostname or "").lower()
        if parsed.scheme == "redis" and (had_tls_flag or host.endswith(".upstash.io")):
            clean = "rediss://" + clean[len("redis://"):]
    except Exception:
        pass
    return clean


def get_redis_client() -> Optional[Any]:
    """Returns a connected Redis client if REDIS_URL is configured and healthy, else None."""
    global _CLIENT, _CLIENT_URL, _LAST_FAILURE_TS, _LAST_WARN_TS
    with _LOCK:
        if _CLIENT_URL == "injected" and _CLIENT is not None:
            return _CLIENT

        redis_url = normalize_redis_url(str(get_runtime_setting("REDIS_URL", "REDIS_URL") or ""))
        if not redis_url:
            return None

        now = time.time()
        if _LAST_FAILURE_TS and (now - _LAST_FAILURE_TS) < _RECONNECT_COOLDOWN_SECONDS:
            return None

        if _CLIENT is not None and _CLIENT_URL == redis_url:
            return _CLIENT

        try:
            import redis  # type: ignore

            try:
                timeout_s = max(
                    0.5,
                    min(10.0, float(get_runtime_setting("REDIS_SOCKET_TIMEOUT_SECONDS", "REDIS_SOCKET_TIMEOUT_SECONDS") or 2.0)),
                )
            except (TypeError, ValueError):
                timeout_s = 2.0

            client = redis.Redis.from_url(
                redis_url,
                socket_timeout=timeout_s,
                socket_connect_timeout=timeout_s,
                decode_responses=True,
            )
            _CLIENT = client
            _CLIENT_URL = redis_url
            return client
        except Exception as exc:
            _LAST_FAILURE_TS = now
            should_warn = (now - _LAST_WARN_TS) >= 30.0
            if should_warn:
                _LAST_WARN_TS = now
            if should_warn:
                logger.warning("Failed to initialize shared Redis client: %s", type(exc).__name__)
            return None


def cache_set_json(key: str, payload: Any, ttl_seconds: int = 3600) -> bool:
    client = get_redis_client()
    if client is None:
        return False
    try:
        serialized = json.dumps(payload)
        client.set(key, serialized, ex=max(1, int(ttl_seconds)))
        return True
    except Exception as exc:
        _mark_failure(exc, "cache_set_json")
        return False


def cache_get_json(key: str) -> Optional[Any]:
    client = get_redis_client()
    if client is None:
        return None
    try:
        raw = client.get(key)
        if not raw:
            return None
        return json.loads(raw)
    except Exception as exc:
        _mark_failure(exc, "cache_get_json")
        return None


def acquire_lock(lock_key: str, ttl_seconds: int = 120) -> Optional[str]:
    """
    Attempts to acquire a distributed Redis lock.
    Returns:
      - Lock token string if acquired
      - "" (empty string) if Redis is healthy and another replica holds the lock
      - None if Redis is unavailable (caller decides whether to run locally)
    """
    client = get_redis_client()
    if client is None:
        return None
    token = uuid.uuid4().hex
    try:
        acquired = client.set(lock_key, token, nx=True, ex=max(1, int(ttl_seconds)))
        return token if acquired else ""
    except Exception as exc:
        _mark_failure(exc, "acquire_lock")
        return None


def release_lock(lock_key: str, token: Optional[str]) -> bool:
    if not token:
        return False
    client = get_redis_client()
    if client is None:
        return False
    try:
        res = client.eval(_RELEASE_LOCK_LUA, 1, lock_key, token)
        return bool(res)
    except Exception as exc:
        _mark_failure(exc, "release_lock")
        return False


@contextmanager
def distributed_lock(lock_key: str, ttl_seconds: int = 120):
    """
    Context manager yielding True if this worker should execute the job:
      - True when lock was acquired in Redis OR Redis is unconfigured/unavailable (single-node fallback)
      - False when Redis is healthy and another worker already holds the lock
    """
    token = acquire_lock(lock_key, ttl_seconds=ttl_seconds)
    if token == "":
        yield False
        return
    try:
        yield True
    finally:
        if token:
            release_lock(lock_key, token)


def try_acquire_slot(slot_key: str, limit: int, ttl_seconds: int = 60) -> Optional[bool]:
    """
    Atomically acquires a slot up to `limit` in Redis.
    Returns True (acquired), False (at capacity), or None (Redis unavailable).
    """
    client = get_redis_client()
    if client is None:
        return None
    try:
        res = client.eval(_ACQUIRE_SLOT_LUA, 1, slot_key, int(limit), max(1, int(ttl_seconds)))
        return bool(int(res or 0) > 0)
    except Exception as exc:
        _mark_failure(exc, "try_acquire_slot")
        return None


def release_slot(slot_key: str) -> bool:
    client = get_redis_client()
    if client is None:
        return False
    try:
        client.eval(_RELEASE_SLOT_LUA, 1, slot_key)
        return True
    except Exception as exc:
        _mark_failure(exc, "release_slot")
        return False


def get_redis_status() -> str:
    """
    Returns safe, secret-free Redis health status:
      - "unconfigured" when REDIS_URL is not set and no client is injected
      - "connected" when PING succeeds
      - "unreachable" when configured but PING fails
    """
    with _LOCK:
        injected = _CLIENT_URL == "injected" and _CLIENT is not None
    redis_url = str(get_runtime_setting("REDIS_URL", "REDIS_URL") or "").strip()
    if not injected and not redis_url:
        return "unconfigured"
    client = get_redis_client()
    if client is None:
        return "unreachable"
    try:
        return "connected" if client.ping() else "unreachable"
    except Exception as exc:
        _mark_failure(exc, "ping")
        return "unreachable"
