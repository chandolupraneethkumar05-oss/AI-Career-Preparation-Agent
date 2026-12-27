"""
Structured Logging, Correlation Tracking & AI Telemetry
AI Career Preparation Agent
"""

import json
import logging
import re
import threading
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone
from typing import Any, Dict, Optional

# Request Correlation ID Context Variable for async request tracing
correlation_id_ctx: ContextVar[str] = ContextVar("correlation_id", default="-")

_SAFE_REQUEST_ID_RE = re.compile(r"^[a-zA-Z0-9._-]{1,64}$")


def sanitize_correlation_id(raw_id: Optional[str]) -> str:
    """Validates inbound X-Request-ID against safe characters/length, else generates UUID4."""
    if raw_id:
        candidate = raw_id.strip()
        if _SAFE_REQUEST_ID_RE.match(candidate):
            return candidate
    return str(uuid.uuid4())


# Sensitive keys & token formats to scrub from logs
SENSITIVE_PATTERNS = [
    (re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE), r"\1***REDACTED***"),
    (
        re.compile(
            r"([?&](?:key|api_key|token|access_token|room_token|reset_token|id_token|code)=)[^&\s'\"]+",
            re.IGNORECASE,
        ),
        r"\1***REDACTED***",
    ),
    (
        re.compile(
            r"((?:x-api-key|x-internal-secret|x-room-token|x-reverse-session-token|"
            r"password|new_password|current_password|hashed_password|smtp_password|"
            r"client_secret|token_encryption_key|secret_key|jwt_secret_key|jwt_secret|"
            r"access_token|refresh_token|reset_token|room_token|id_token|session_token|"
            r"api_key|secret|token|authorization|cookie|set-cookie))"
            r"\s*[:=]\s*['\"]?([^'\",\s}]+)",
            re.IGNORECASE,
        ),
        r"\1=***REDACTED***",
    ),
    (
        re.compile(
            r"(['\"](?:password|new_password|current_password|hashed_password|smtp_password|"
            r"client_secret|access_token|refresh_token|reset_token|room_token|id_token|"
            r"session_token|api_key|secret|token|authorization|cookie|set-cookie)['\"]\s*:\s*)"
            r"['\"][^'\"]+['\"]",
            re.IGNORECASE,
        ),
        r"\1\"***REDACTED***\"",
    ),
    (
        re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b"),
        "[REDACTED_EMAIL]",
    ),
]


def redact_sensitive_data(message: str) -> str:
    """Scans and masks credentials, passwords, tokens, cookies, API keys, and emails from log messages."""
    if not message:
        return message
    redacted = str(message)
    for pattern, replacement in SENSITIVE_PATTERNS:
        redacted = pattern.sub(replacement, redacted)
    return redacted


class StructuredJsonFormatter(logging.Formatter):
    """
    Emits single-line JSON log events containing correlation ID, module,
    log severity, and automatic credential/PII redaction.
    """

    def format(self, record: logging.LogRecord) -> str:
        cid = correlation_id_ctx.get("-")
        log_payload: Dict[str, Any] = {
            "timestamp": datetime.now(timezone.utc).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": redact_sensitive_data(record.getMessage()),
            "correlation_id": cid,
        }

        if record.exc_info:
            log_payload["exception"] = redact_sensitive_data(self.formatException(record.exc_info))

        # Include custom extra metadata if passed
        for key in (
            "event",
            "method",
            "path",
            "status_code",
            "duration_ms",
            "provider",
            "model",
            "user_id",
            "error_type",
        ):
            if hasattr(record, key):
                val = getattr(record, key)
                if isinstance(val, str):
                    val = redact_sensitive_data(val)
                log_payload[key] = val

        return json.dumps(log_payload)


class AIMetricsTracker:
    """Thread-safe telemetry tracking for AI provider invocations, tokens, estimated cost, and fallbacks."""

    def __init__(self):
        self._lock = threading.Lock()
        self._total_requests = 0
        self._provider_calls: Dict[str, int] = {}
        self._provider_successes: Dict[str, int] = {}
        self._provider_failures: Dict[str, int] = {}
        self._provider_timeouts: Dict[str, int] = {}
        self._provider_rate_limits: Dict[str, int] = {}
        self._provider_latency_ms_total: Dict[str, float] = {}
        self._provider_latency_samples: Dict[str, int] = {}
        self._provider_tokens_in: Dict[str, int] = {}
        self._provider_tokens_out: Dict[str, int] = {}
        self._estimated_cost_usd = 0.0
        self._fallback_count = 0
        self._last_provider_used: Optional[str] = None

    def record_call(
        self,
        provider: str,
        tokens_in: int = 0,
        tokens_out: int = 0,
        estimated_cost_usd: float = 0.0,
    ):
        with self._lock:
            self._total_requests += 1
            self._provider_calls[provider] = self._provider_calls.get(provider, 0) + 1
            if tokens_in:
                self._provider_tokens_in[provider] = self._provider_tokens_in.get(provider, 0) + int(tokens_in)
            if tokens_out:
                self._provider_tokens_out[provider] = self._provider_tokens_out.get(provider, 0) + int(tokens_out)
            if estimated_cost_usd:
                self._estimated_cost_usd += float(estimated_cost_usd)

    def record_success(self, provider: str, latency_ms: float = 0.0):
        with self._lock:
            self._provider_successes[provider] = self._provider_successes.get(provider, 0) + 1
            if latency_ms and latency_ms > 0:
                self._provider_latency_ms_total[provider] = self._provider_latency_ms_total.get(provider, 0.0) + float(latency_ms)
                self._provider_latency_samples[provider] = self._provider_latency_samples.get(provider, 0) + 1
            self._last_provider_used = provider

    def record_failure(self, provider: str, error: str):
        err_str = str(error)
        err_lower = err_str.lower()
        with self._lock:
            self._provider_failures[provider] = self._provider_failures.get(provider, 0) + 1
            if "timeout" in err_lower or "timed out" in err_lower:
                self._provider_timeouts[provider] = self._provider_timeouts.get(provider, 0) + 1
            if "429" in err_lower or "rate limit" in err_lower or "rate_limit" in err_lower:
                self._provider_rate_limits[provider] = self._provider_rate_limits.get(provider, 0) + 1
        cid = correlation_id_ctx.get("-")
        logger = logging.getLogger("ai_telemetry")
        logger.warning(
            "AI Provider Failure: %s failed with %s",
            provider,
            redact_sensitive_data(err_str),
            extra={"event": "ai_failure", "provider": provider, "correlation_id": cid},
        )

    def record_fallback(self):
        with self._lock:
            self._fallback_count += 1

    def get_metrics(self) -> Dict[str, Any]:
        with self._lock:
            avg_latency_ms = {
                p: round(self._provider_latency_ms_total[p] / n, 1)
                for p, n in self._provider_latency_samples.items()
                if n > 0
            }
            return {
                "total_requests": self._total_requests,
                "provider_calls": dict(self._provider_calls),
                "provider_successes": dict(self._provider_successes),
                "provider_failures": dict(self._provider_failures),
                "timeout_counts": dict(self._provider_timeouts),
                "rate_limit_counts": dict(self._provider_rate_limits),
                "avg_latency_ms": avg_latency_ms,
                "tokens_in": dict(self._provider_tokens_in),
                "tokens_out": dict(self._provider_tokens_out),
                "estimated_cost_usd": round(self._estimated_cost_usd, 6),
                "fallbacks_invoked": self._fallback_count,
                "last_provider_used": self._last_provider_used,
            }


ai_metrics_tracker = AIMetricsTracker()


def setup_structured_logging():
    """Configures root logger with structured JSON output and security redactions."""
    root_logger = logging.getLogger()
    for handler in list(root_logger.handlers):
        root_logger.removeHandler(handler)

    console_handler = logging.StreamHandler()
    console_handler.setFormatter(StructuredJsonFormatter())
    root_logger.addHandler(console_handler)
    root_logger.setLevel(logging.INFO)
