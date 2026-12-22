"""
Security, Password Hashing & Token Authentication
AI Career Preparation Agent
"""

import os
import json
import base64
import hmac
import hashlib
import ipaddress
import secrets
import threading
import time
import math
import uuid
import logging
from datetime import datetime, timedelta, timezone
from typing import Optional, Dict, Any
import bcrypt
from fastapi import HTTPException, Request, status

from .config import (
    _INSECURE_DEV_SECRETS,
    _parse_str_list,
    get_runtime_setting,
    is_runtime_production,
)

logger = logging.getLogger(__name__)

DEFAULT_DEV_SECRET = "career-agent-dev-secret-key-3f9b2d8e4a7c1b5a9e8f2c6d0a4b7e1f"
ALGORITHM = "HS256"
DEFAULT_EXPIRE_MINUTES = 60 * 24 * 7  # 7 days
MAX_PASSWORD_BYTES = 72  # Bcrypt algorithmic limit


class SlidingWindowRateLimiter:
    """
    Thread-safe in-memory sliding window rate limiter with automatic memory cleanup.
    Prunes expired timestamps, removes inactive keys, and caps maximum tracked entries.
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

    def check(self, key: str, max_requests: int, window_seconds: int) -> tuple[bool, int]:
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
                retry_after = max(1, int(earliest + win - now))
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


rate_limiter = SlidingWindowRateLimiter()


def resolve_client_ip(request: Request) -> str:
    """
    Resolves client IP safely without trusting spoofable headers from untrusted clients.
    Only inspects X-Forwarded-For when the direct socket peer is in TRUSTED_PROXIES,
    walking right-to-left past trusted proxies and validating IP syntax.
    """
    if not request.client or not request.client.host:
        return "unknown"

    direct_ip = request.client.host.strip()
    raw_trusted = get_runtime_setting("TRUSTED_PROXIES", "TRUSTED_PROXIES")
    trusted = {p.strip() for p in _parse_str_list(raw_trusted) if p and p.strip()}
    if direct_ip not in trusted:
        return direct_ip

    forwarded = request.headers.get("x-forwarded-for")
    if not forwarded:
        return direct_ip

    hops = [h.strip() for h in forwarded.split(",") if h.strip()]
    for hop in reversed(hops):
        try:
            normalized = str(ipaddress.ip_address(hop))
        except ValueError:
            return direct_ip
        if normalized not in trusted:
            return normalized
    return direct_ip


def enforce_rate_limit(
    max_requests: int,
    window_seconds: int,
    prefix: str = "general",
    detail_message: Optional[str] = None,
    bypass_in_tests: bool = True,
):
    """
    FastAPI dependency factory enforcing sliding-window rate limiting per client IP.
    Returns HTTP 429 Too Many Requests with Retry-After header.
    """
    async def limiter_dependency(request: Request):
        if (
            bypass_in_tests
            and (os.environ.get("PYTEST_CURRENT_TEST") or os.environ.get("TESTING") == "1")
            and os.environ.get("RATE_LIMIT_IN_TESTS") != "1"
        ):
            return

        client_ip = resolve_client_ip(request)
        key = f"{prefix}:{client_ip}"
        allowed, retry_after = rate_limiter.check(key, max_requests, window_seconds)
        if not allowed:
            msg = detail_message or f"Rate limit exceeded. Too many attempts. Please retry in {retry_after} seconds."
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=msg,
                headers={"Retry-After": str(retry_after)},
            )

    return limiter_dependency


def get_secret_key() -> str:
    """
    Retrieves the HMAC secret key.
    Enforces that in production environments (ENVIRONMENT=production or APP_ENV=production),
    a secure, non-default secret key (>= 32 characters) MUST be provided.
    """
    key = str(get_runtime_setting("JWT_SECRET_KEY", "SECRET_KEY", "JWT_SECRET_KEY") or "").strip()
    if is_runtime_production():
        if not key or key.lower() in _INSECURE_DEV_SECRETS or len(key) < 32:
            raise RuntimeError(
                "CRITICAL SECURITY CONFIGURATION ERROR: SECRET_KEY must be explicitly set to a strong, "
                "unique key (at least 32 characters) in production environments. Refusing to run with "
                "default, missing, or insecure secret key."
            )
        return key
    return key or DEFAULT_DEV_SECRET


def hash_password(plain_password: str) -> str:
    """Hashes a plaintext password using bcrypt with salt."""
    if not plain_password:
        raise ValueError("Password cannot be empty")
    pwd_bytes = plain_password.encode("utf-8")
    if len(pwd_bytes) > MAX_PASSWORD_BYTES:
        raise ValueError(f"Password exceeds maximum supported length of {MAX_PASSWORD_BYTES} bytes")
    salt = bcrypt.gensalt(rounds=12)
    hashed = bcrypt.hashpw(pwd_bytes, salt)
    return hashed.decode("utf-8")


def verify_password(plain_password: str, hashed_password: str) -> bool:
    """Verifies a plaintext password against a stored bcrypt hash."""
    if not plain_password or not hashed_password:
        return False
    pwd_bytes = plain_password.encode("utf-8")
    if len(pwd_bytes) > MAX_PASSWORD_BYTES:
        return False
    try:
        return bcrypt.checkpw(pwd_bytes, hashed_password.encode("utf-8"))
    except Exception:
        return False


def _b64url_encode(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("utf-8")


def _b64url_decode(data: str) -> bytes:
    padding = 4 - (len(data) % 4)
    if padding != 4:
        data += "=" * padding
    return base64.urlsafe_b64decode(data.encode("utf-8"))


def hash_token(token: str) -> str:
    """Computes fixed-length SHA-256 digest of token for indexing and revocation checks."""
    return hashlib.sha256(token.strip().encode("utf-8")).hexdigest()


def generate_password_reset_token() -> str:
    """Generates a cryptographically random URL-safe single-use reset token."""
    return secrets.token_urlsafe(32)


def hash_reset_token(token: str) -> str:
    """Computes SHA-256 hash of a reset token for database lookup without storing plaintext."""
    return hashlib.sha256(token.strip().encode("utf-8")).hexdigest()


def revoke_token(token: str, db: Any, user_id: str) -> bool:
    """
    Invalidates a bearer token on the server side by adding it (and its JTI) to RevokedToken.
    Prevents any further authentication attempts using this token.
    """
    from ..db.models import RevokedToken
    try:
        token_id = hash_token(token)
        claims = decode_access_token(token)
        jti = claims.get("jti") if claims else None
        expires_at = (
            int(claims.get("exp"))
            if claims and isinstance(claims.get("exp"), (int, float))
            else int(time.time()) + (DEFAULT_EXPIRE_MINUTES * 60)
        )

        existing = db.query(RevokedToken).filter(RevokedToken.id == token_id).first()
        if not existing:
            token_prefix = token[:12] if len(token) >= 12 else token
            revoked_record = RevokedToken(
                id=token_id,
                jti=jti,
                user_id=user_id,
                expires_at=expires_at,
                token_preview=token_prefix
            )
            db.add(revoked_record)
            db.commit()
        return True
    except Exception:
        db.rollback()
        return False


def is_token_revoked(token: str, db: Any, jti: Optional[str] = None) -> bool:
    """Checks whether a token or its JTI has been revoked on the server. Fails closed on DB errors."""
    if not token or db is None:
        return False
    from ..db.models import RevokedToken
    from sqlalchemy import or_
    try:
        token_id = hash_token(token)
        if jti:
            match = db.query(RevokedToken).filter(
                or_(RevokedToken.id == token_id, RevokedToken.jti == jti)
            ).first()
        else:
            match = db.query(RevokedToken).filter(RevokedToken.id == token_id).first()
        return match is not None
    except Exception as exc:
        logger.error("Token revocation lookup error: %s", type(exc).__name__)
        return True


def create_access_token(data: Dict[str, Any], expires_delta: Optional[timedelta] = None) -> str:
    """
    Creates a signed, tamper-proof bearer token with JTI, token_version, issuer, audience, and expiration.
    Uses cryptographically strong HMAC-SHA256 signature.
    """
    to_encode = data.copy()
    now_ts = int(time.time())
    if expires_delta:
        expire_ts = now_ts + int(expires_delta.total_seconds())
    else:
        raw_exp = get_runtime_setting("ACCESS_TOKEN_EXPIRE_MINUTES", "ACCESS_TOKEN_EXPIRE_MINUTES")
        try:
            exp_minutes = int(raw_exp) if raw_exp is not None else DEFAULT_EXPIRE_MINUTES
        except (TypeError, ValueError):
            exp_minutes = DEFAULT_EXPIRE_MINUTES
        expire_ts = now_ts + (exp_minutes * 60)

    issuer = str(get_runtime_setting("JWT_ISSUER", "JWT_ISSUER") or "career-agent-api").strip()
    audience = str(get_runtime_setting("JWT_AUDIENCE", "JWT_AUDIENCE") or "career-agent-client").strip()

    to_encode.setdefault("jti", uuid.uuid4().hex)
    to_encode.setdefault("token_version", 1)
    to_encode.update({
        "iat": now_ts,
        "exp": expire_ts,
        "iss": issuer,
        "aud": audience,
    })

    header = {"alg": ALGORITHM, "typ": "JWT"}
    header_json = json.dumps(header, separators=(",", ":")).encode("utf-8")
    payload_json = json.dumps(to_encode, separators=(",", ":")).encode("utf-8")

    header_b64 = _b64url_encode(header_json)
    payload_b64 = _b64url_encode(payload_json)

    secret_key = get_secret_key()
    signing_input = f"{header_b64}.{payload_b64}".encode("utf-8")
    signature = hmac.new(secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    signature_b64 = _b64url_encode(signature)

    return f"{header_b64}.{payload_b64}.{signature_b64}"


def decode_access_token(token: str, db: Optional[Any] = None) -> Optional[Dict[str, Any]]:
    """
    Verifies token signature, algorithm, issuer, audience, claims, expiration, and revocation in constant time.
    Returns decoded claims dictionary or None if invalid, expired, or revoked.
    """
    if not token or not isinstance(token, str):
        return None

    parts = token.split(".")
    if len(parts) != 3:
        return None

    header_b64, payload_b64, signature_b64 = parts
    secret_key = get_secret_key()

    # Verify signature in constant time
    signing_input = f"{header_b64}.{payload_b64}".encode("utf-8")
    expected_sig = hmac.new(secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    expected_sig_b64 = _b64url_encode(expected_sig)

    if not hmac.compare_digest(signature_b64, expected_sig_b64):
        return None

    try:
        header_bytes = _b64url_decode(header_b64)
        header = json.loads(header_bytes.decode("utf-8"))
    except Exception:
        return None

    try:
        payload_bytes = _b64url_decode(payload_b64)
        payload = json.loads(payload_bytes.decode("utf-8"))
    except Exception:
        return None

    # Verify header and payload are dictionaries and algorithm matches
    if not isinstance(header, dict) or not isinstance(payload, dict):
        return None
    if header.get("alg") != ALGORITHM:
        return None

    # Single-purpose media streaming tickets cannot be used as master API bearer tokens
    if payload.get("scope") == "media_stream" or header.get("typ") == "TICKET":
        return None

    # Validate required 'sub' (subject/user_id) claim
    sub = payload.get("sub")
    if not isinstance(sub, str) or not sub.strip():
        return None

    # Validate required 'exp' (expiration) claim
    exp = payload.get("exp")
    if exp is None:
        return None
    if isinstance(exp, bool) or not isinstance(exp, (int, float)) or math.isnan(exp) or math.isinf(exp) or exp <= 0:
        return None
    if time.time() >= exp:
        return None

    # Validate optional 'iat' (issued-at) claim if present
    iat = payload.get("iat")
    if iat is not None:
        if isinstance(iat, bool) or not isinstance(iat, (int, float)) or math.isnan(iat) or math.isinf(iat) or iat <= 0:
            return None

    # Validate issuer and audience claims
    expected_issuer = str(get_runtime_setting("JWT_ISSUER", "JWT_ISSUER") or "career-agent-api").strip()
    expected_audience = str(get_runtime_setting("JWT_AUDIENCE", "JWT_AUDIENCE") or "career-agent-client").strip()
    if payload.get("iss") != expected_issuer or payload.get("aud") != expected_audience:
        return None

    # Check server-side revocation if db session provided
    if db is not None and is_token_revoked(token, db, jti=payload.get("jti")):
        return None

    return payload


def create_stream_ticket(user_id: str, session_id: str, expires_in_seconds: int = 120) -> str:
    """
    Creates a tightly scoped, short-lived ticket specifically for HTML5 media streaming.
    Valid only for the given session_id and candidate, expiring in 120 seconds.
    Cannot be used for general API access.
    """
    now_ts = int(time.time())
    payload = {
        "sub": user_id,
        "sid": session_id,
        "scope": "media_stream",
        "iat": now_ts,
        "exp": now_ts + expires_in_seconds
    }
    header = {"alg": ALGORITHM, "typ": "TICKET"}
    header_json = json.dumps(header, separators=(",", ":")).encode("utf-8")
    payload_json = json.dumps(payload, separators=(",", ":")).encode("utf-8")

    header_b64 = _b64url_encode(header_json)
    payload_b64 = _b64url_encode(payload_json)

    secret_key = get_secret_key()
    signing_input = f"{header_b64}.{payload_b64}".encode("utf-8")
    signature = hmac.new(secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    signature_b64 = _b64url_encode(signature)

    return f"{header_b64}.{payload_b64}.{signature_b64}"


def verify_stream_ticket(ticket: str, session_id: str, db: Optional[Any] = None) -> Optional[str]:
    """
    Verifies and atomically consumes a short-lived stream ticket.
    Guarantees:
    - 3-part format: header.payload.signature
    - Valid HMAC-SHA256 signature
    - Safe JSON decoding without unhandled exceptions
    - scope strictly equals 'media_stream'
    - sid strictly equals session_id
    - sub (user_id) is non-empty string
    - exp claim exists, is numeric, and has not elapsed
    - iat claim is numeric and not in future (> now + 60)
    - Single-use replay protection: atomically logged in consumed_stream_tickets table if db is provided.
    Returns authenticated user_id if valid and successfully consumed, else None.
    """
    if not ticket or not isinstance(ticket, str):
        return None

    parts = ticket.split(".")
    if len(parts) != 3:
        return None

    header_b64, payload_b64, signature_b64 = parts
    secret_key = get_secret_key()

    signing_input = f"{header_b64}.{payload_b64}".encode("utf-8")
    expected_sig = hmac.new(secret_key.encode("utf-8"), signing_input, hashlib.sha256).digest()
    expected_sig_b64 = _b64url_encode(expected_sig)

    if not hmac.compare_digest(signature_b64, expected_sig_b64):
        return None

    try:
        header_bytes = _b64url_decode(header_b64)
        header = json.loads(header_bytes.decode("utf-8"))
        if not isinstance(header, dict) or header.get("alg") != ALGORITHM:
            return None
    except Exception:
        return None

    try:
        payload_bytes = _b64url_decode(payload_b64)
        payload = json.loads(payload_bytes.decode("utf-8"))
    except Exception:
        return None

    if not isinstance(payload, dict):
        return None

    # Scope validation
    if payload.get("scope") != "media_stream":
        return None

    # Session ID validation
    sid = payload.get("sid")
    if not sid or not isinstance(sid, str) or sid != session_id:
        return None

    # Candidate ID validation
    sub = payload.get("sub")
    if not sub or not isinstance(sub, str) or not sub.strip():
        return None

    # Expiration validation (must be present, numeric, finite, non-boolean, positive, and not expired)
    exp = payload.get("exp")
    if exp is None or isinstance(exp, bool) or not isinstance(exp, (int, float)):
        return None
    if math.isnan(exp) or math.isinf(exp) or exp <= 0:
        return None
    if time.time() > exp:
        return None

    # Issued-at validation (must be present, numeric, finite, non-boolean, positive, and not in future)
    iat = payload.get("iat")
    if iat is None or isinstance(iat, bool) or not isinstance(iat, (int, float)):
        return None
    if math.isnan(iat) or math.isinf(iat) or iat <= 0:
        return None
    if iat > time.time() + 60:
        return None

    # Server-side atomic consumption
    if db is not None:
        from ..db.models import ConsumedStreamTicket
        ticket_hash = hashlib.sha256(ticket.encode("utf-8")).hexdigest()

        # Check if already consumed
        already_consumed = (
            db.query(ConsumedStreamTicket)
            .filter(ConsumedStreamTicket.ticket_hash == ticket_hash)
            .first()
        )
        if already_consumed:
            return None

        consumed_record = ConsumedStreamTicket(
            ticket_hash=ticket_hash,
            user_id=sub,
            session_id=session_id,
            consumed_at=datetime.now(timezone.utc),
            expires_at=int(exp)
        )
        try:
            db.add(consumed_record)
            db.commit()
        except Exception:
            db.rollback()
            return None

    return sub


def verify_consumed_ticket_for_range(ticket: str, session_id: str, db: Optional[Any] = None) -> Optional[str]:
    """
    Validates an already-consumed stream ticket for subsequent HTTP Range requests (seeking/scrubbing)
    originating from an active HTML5 video playback session.
    Guarantees:
    - Ticket has valid HMAC-SHA256 signature
    - Safe JSON decoding without unhandled exceptions
    - scope strictly equals 'media_stream'
    - sid strictly equals session_id
    - sub (user_id) is non-empty string
    - Ticket has not expired (now <= exp)
    - Ticket was previously verified and atomically consumed in consumed_stream_tickets
    Returns authenticated user_id if valid active streaming session, else None.
    """
    if not ticket or not isinstance(ticket, str) or db is None:
        return None

    parts = ticket.split(".")
    if len(parts) != 3:
        return None

    header_b64, payload_b64, signature_b64 = parts
    expected_sig = hmac.new(
        get_secret_key().encode("utf-8"),
        f"{header_b64}.{payload_b64}".encode("utf-8"),
        hashlib.sha256
    ).digest()
    expected_sig_b64 = _b64url_encode(expected_sig)

    if not hmac.compare_digest(signature_b64, expected_sig_b64):
        return None

    try:
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception:
        return None

    if not isinstance(payload, dict):
        return None

    if payload.get("scope") != "media_stream":
        return None

    sid = payload.get("sid")
    if not sid or sid != session_id:
        return None

    sub = payload.get("sub")
    if not sub or not isinstance(sub, str) or not sub.strip():
        return None

    exp = payload.get("exp")
    if exp is None or isinstance(exp, bool) or not isinstance(exp, (int, float)):
        return None
    if math.isnan(exp) or math.isinf(exp) or exp <= 0 or time.time() > exp:
        return None

    from ..db.models import ConsumedStreamTicket
    ticket_hash = hashlib.sha256(ticket.encode("utf-8")).hexdigest()
    consumed_record = (
        db.query(ConsumedStreamTicket)
        .filter(
            ConsumedStreamTicket.ticket_hash == ticket_hash,
            ConsumedStreamTicket.session_id == session_id,
            ConsumedStreamTicket.user_id == sub
        )
        .first()
    )
    if not consumed_record:
        return None

    if time.time() > consumed_record.expires_at:
        return None

    return sub


def cleanup_expired_consumed_tickets(db: Any) -> int:
    """
    Removes expired consumed-ticket records from database.
    Safe maintenance utility to prevent table bloat.
    """
    if db is None:
        return 0
    from ..db.models import ConsumedStreamTicket
    now = int(time.time())
    try:
        deleted = (
            db.query(ConsumedStreamTicket)
            .filter(ConsumedStreamTicket.expires_at < now)
            .delete(synchronize_session=False)
        )
        db.commit()
        return deleted
    except Exception:
        db.rollback()
        return 0


def create_oauth_state(
    provider: str = "github",
    redirect_uri: str = "",
    redirect_to: str = "/dashboard",
    expected_role: Optional[str] = None,
    expires_seconds: int = 600,
    extra_claims: Optional[Dict[str, Any]] = None,
) -> str:
    """Creates a signed, short-lived OAuth CSRF state token."""
    now_ts = int(time.time())
    payload: Dict[str, Any] = {
        "nonce": uuid.uuid4().hex,
        "provider": provider,
        "redirect_uri": redirect_uri,
        "redirect_to": redirect_to,
        "expected_role": expected_role,
        "purpose": "oauth_state",
        "iat": now_ts,
        "exp": now_ts + expires_seconds,
    }
    if extra_claims:
        for k, v in extra_claims.items():
            if k not in {"purpose", "iat", "exp", "nonce", "provider"}:
                payload[k] = v
    header = {"alg": ALGORITHM, "typ": "OAUTH_STATE"}
    header_b64 = _b64url_encode(json.dumps(header, separators=(",", ":")).encode("utf-8"))
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":")).encode("utf-8"))
    signing_input = f"{header_b64}.{payload_b64}".encode("utf-8")
    sig = hmac.new(get_secret_key().encode("utf-8"), signing_input, hashlib.sha256).digest()
    return f"{header_b64}.{payload_b64}.{_b64url_encode(sig)}"


def verify_and_consume_oauth_state(
    state: str,
    provider: str = "github",
    db: Optional[Any] = None,
) -> Optional[Dict[str, Any]]:
    """
    Verifies HMAC signature, expiration, and single-use consumption of an OAuth CSRF state token.
    Returns decoded claims on success, or None if invalid, expired, or already consumed.
    """
    if not state or not isinstance(state, str):
        return None
    parts = state.split(".")
    if len(parts) != 3:
        return None
    header_b64, payload_b64, signature_b64 = parts
    expected_sig = hmac.new(
        get_secret_key().encode("utf-8"),
        f"{header_b64}.{payload_b64}".encode("utf-8"),
        hashlib.sha256,
    ).digest()
    if not hmac.compare_digest(signature_b64, _b64url_encode(expected_sig)):
        return None
    try:
        header = json.loads(_b64url_decode(header_b64).decode("utf-8"))
        payload = json.loads(_b64url_decode(payload_b64).decode("utf-8"))
    except Exception:
        return None
    if not isinstance(header, dict) or not isinstance(payload, dict):
        return None
    if header.get("alg") != ALGORITHM or header.get("typ") != "OAUTH_STATE":
        return None
    if payload.get("purpose") != "oauth_state" or payload.get("provider") != provider:
        return None
    exp = payload.get("exp")
    if exp is None or isinstance(exp, bool) or not isinstance(exp, (int, float)) or math.isnan(exp) or math.isinf(exp):
        return None
    if time.time() > exp:
        return None

    if db is not None:
        from ..db.models import ConsumedOAuthState
        state_hash = hash_token(state)
        if db.query(ConsumedOAuthState).filter(ConsumedOAuthState.state_hash == state_hash).first():
            return None
        try:
            db.add(ConsumedOAuthState(state_hash=state_hash, provider=provider, expires_at=int(exp)))
            db.commit()
        except Exception:
            db.rollback()
            return None
    return payload


def _get_token_fernet():
    """
    Returns a Fernet symmetric cipher for encrypting third-party OAuth tokens at rest.
    Requires TOKEN_ENCRYPTION_KEY in production (fails closed); derives from JWT secret
    only in non-production development/test environments.
    """
    from cryptography.fernet import Fernet

    raw_key = str(get_runtime_setting("TOKEN_ENCRYPTION_KEY", "TOKEN_ENCRYPTION_KEY") or "").strip()
    if not raw_key:
        if is_runtime_production():
            raise RuntimeError(
                "TOKEN_ENCRYPTION_KEY must be configured in production to store OAuth tokens securely."
            )
        raw_key = f"dev-token-enc:{get_secret_key()}"
    derived = base64.urlsafe_b64encode(hashlib.sha256(raw_key.encode("utf-8")).digest())
    return Fernet(derived)


def encrypt_secret(plaintext: str) -> str:
    """Encrypts a sensitive secret string (e.g., GitHub OAuth token) for DB storage."""
    if not plaintext:
        return ""
    fernet = _get_token_fernet()
    return fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")


def decrypt_secret(ciphertext: str) -> str:
    """Decrypts an encrypted secret string from DB storage."""
    if not ciphertext:
        return ""
    fernet = _get_token_fernet()
    return fernet.decrypt(ciphertext.encode("ascii")).decode("utf-8")
