"""
Core Configuration Settings
AI Career Preparation Agent
"""

import json
import logging
import os
import sys
from pathlib import Path
from typing import Any, Optional
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent.parent

try:
    from dotenv import dotenv_values, load_dotenv

    def _load_dotenv_fill_empty(env_path: Path) -> None:
        """Loads .env values for keys that are missing OR empty ('') in os.environ."""
        if not env_path.exists():
            return
        load_dotenv(env_path)
        for k, v in dotenv_values(env_path).items():
            if v is not None and str(v).strip() and not (os.environ.get(k) or "").strip():
                os.environ[k] = str(v).strip()

    # Automatically load environment variables from backend/.env, root .env, and Render secret files
    _load_dotenv_fill_empty(BASE_DIR / ".env")
    _load_dotenv_fill_empty(BASE_DIR.parent / ".env")
    _load_dotenv_fill_empty(Path.cwd() / ".env")
    _load_dotenv_fill_empty(Path("/etc/secrets/.env"))
    _load_dotenv_fill_empty(Path("/etc/secrets/backend.env"))
except ImportError:
    pass

DEFAULT_DB_PATH = BASE_DIR / "career_agent.db"

_DEFAULT_CORS_ORIGINS = [
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:4173",
    "http://127.0.0.1:4173",
    "http://localhost:3000",
    "http://localhost:80",
    "http://localhost",
    "http://127.0.0.1",
]

_INSECURE_DEV_SECRETS = {
    "career-agent-dev-secret-key-3f9b2d8e4a7c1b5a9e8f2c6d0a4b7e1f",
    "secret",
    "changeme",
    "jwt_secret",
    "dev_secret",
    "your-secret-key",
    "replace-me",
    "generate_with_python_secrets_token_hex_32",
    "",
}


def normalize_database_url(url: str) -> str:
    """Rewrites legacy postgres:// and driverless postgresql:// URLs to psycopg v3."""
    clean = (url or "").strip()
    if clean.startswith("postgres://"):
        return "postgresql+psycopg://" + clean[len("postgres://"):]
    if clean.startswith("postgresql://"):
        return "postgresql+psycopg://" + clean[len("postgresql://"):]
    return clean


def _parse_str_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(v).strip() for v in value if str(v).strip()]
    if isinstance(value, str):
        raw = value.strip()
        if not raw:
            return []
        if raw.startswith("["):
            try:
                parsed = json.loads(raw)
                if isinstance(parsed, list):
                    return [str(v).strip() for v in parsed if str(v).strip()]
            except ValueError:
                pass
        return [item.strip() for item in raw.split(",") if item.strip()]
    return []


def _parse_bool(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    raw = str(value).strip().lower()
    if raw in {"1", "true", "yes", "on"}:
        return True
    if raw in {"0", "false", "no", "off"}:
        return False
    return default


def _parse_int(value: Any, default: int) -> int:
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return default


def _parse_cors_origins() -> list[str]:
    raw = os.getenv("CORS_ORIGINS") or os.getenv("BACKEND_CORS_ORIGINS")
    if raw:
        origins = _parse_str_list(raw)
        if origins:
            return origins
    return list(_DEFAULT_CORS_ORIGINS)


class Settings(BaseModel):
    PROJECT_NAME: str = "AI Career Preparation Agent API"
    VERSION: str = "1.0.0"
    API_PREFIX: str = "/api"
    ENVIRONMENT: str = Field(
        default_factory=lambda: os.getenv("ENVIRONMENT", os.getenv("APP_ENV", "development")).strip().lower()
    )
    DEBUG: bool = Field(default_factory=lambda: _parse_bool(os.getenv("DEBUG"), False))

    # Database Configuration (defaults to canonical backend/career_agent.db; normalizes Neon postgres URLs)
    DATABASE_URL: str = (
        f"sqlite:///{DEFAULT_DB_PATH.as_posix()}"
        if not os.getenv("DATABASE_URL") or os.getenv("DATABASE_URL") == "sqlite:///./career_agent.db"
        else normalize_database_url(os.getenv("DATABASE_URL", ""))
    )

    # Recordings Media Storage Directory
    RECORDINGS_STORAGE_DIR: str = os.getenv(
        "RECORDINGS_STORAGE_DIR",
        (BASE_DIR / "storage" / "recordings").as_posix()
    )

    # CORS settings - scoped specifically to frontend Vite and preview hosts
    CORS_ORIGINS: list[str] = Field(default_factory=_parse_cors_origins)
    FRONTEND_URL: str = Field(
        default_factory=lambda: os.getenv("FRONTEND_URL", "http://localhost:5173").strip()
    )

    # JWT & Session Configuration (ProtocolShield-aligned)
    JWT_SECRET_KEY: str = Field(
        default_factory=lambda: (os.getenv("SECRET_KEY") or os.getenv("JWT_SECRET_KEY") or "").strip()
    )
    JWT_ALGORITHM: str = Field(
        default_factory=lambda: os.getenv("JWT_ALGORITHM", "HS256").strip() or "HS256"
    )
    JWT_ISSUER: str = Field(
        default_factory=lambda: os.getenv("JWT_ISSUER", "career-agent-api").strip() or "career-agent-api"
    )
    JWT_AUDIENCE: str = Field(
        default_factory=lambda: os.getenv("JWT_AUDIENCE", "career-agent-client").strip() or "career-agent-client"
    )
    ACCESS_TOKEN_EXPIRE_MINUTES: int = Field(
        default_factory=lambda: _parse_int(os.getenv("ACCESS_TOKEN_EXPIRE_MINUTES"), 60 * 24 * 7)
    )
    PASSWORD_RESET_EXPIRE_MINUTES: int = Field(
        default_factory=lambda: _parse_int(os.getenv("PASSWORD_RESET_EXPIRE_MINUTES"), 30)
    )

    # Demo & Development Security Guardrails
    ENABLE_DEMO_SEEDING: bool = Field(
        default_factory=lambda: _parse_bool(
            os.getenv("ENABLE_DEMO_SEEDING"),
            default=(os.getenv("ENVIRONMENT", os.getenv("APP_ENV", "development")).strip().lower() not in {"production", "prod", "staging"}),
        )
    )
    ENABLE_DEMO_LOGIN: bool = Field(
        default_factory=lambda: _parse_bool(
            os.getenv("ENABLE_DEMO_LOGIN"),
            default=(os.getenv("ENVIRONMENT", os.getenv("APP_ENV", "development")).strip().lower() not in {"production", "prod", "staging"}),
        )
    )
    DEMO_SESSION_TTL_HOURS: int = Field(
        default_factory=lambda: max(1, _parse_int(os.getenv("DEMO_SESSION_TTL_HOURS"), 24))
    )
    EXPOSE_DEV_RESET_TOKEN: bool = Field(
        default_factory=lambda: _parse_bool(
            os.getenv("EXPOSE_DEV_RESET_TOKEN", os.getenv("ALLOW_DEV_PASSWORD_RESET_TOKEN")),
            False,
        )
    )

    # Code Execution Sandbox Configuration
    SANDBOX_DEFAULT_EXECUTOR: str = Field(
        default_factory=lambda: os.getenv(
            "SANDBOX_DEFAULT_EXECUTOR",
            "docker"
            if os.getenv("ENVIRONMENT", os.getenv("APP_ENV", "development")).strip().lower() in {"production", "prod", "staging"}
            else "process",
        ).strip().lower()
    )
    ENABLE_LOCAL_PROCESS_SANDBOX: bool = Field(
        default_factory=lambda: _parse_bool(
            os.getenv("ENABLE_LOCAL_PROCESS_SANDBOX"),
            default=(os.getenv("ENVIRONMENT", os.getenv("APP_ENV", "development")).strip().lower() not in {"production", "prod", "staging"}),
        )
    )
    SANDBOX_DOCKER_IMAGE: str = Field(
        default_factory=lambda: os.getenv("SANDBOX_DOCKER_IMAGE", "python:3.11-slim").strip() or "python:3.11-slim"
    )
    SANDBOX_MAX_TEST_CASES: int = Field(
        default_factory=lambda: max(1, _parse_int(os.getenv("SANDBOX_MAX_TEST_CASES"), 25))
    )
    SANDBOX_MAX_TOTAL_TIMEOUT_SECONDS: float = Field(
        default_factory=lambda: max(1.0, float(_parse_int(os.getenv("SANDBOX_MAX_TOTAL_TIMEOUT_SECONDS"), 15)))
    )
    SANDBOX_MAX_TOTAL_OUTPUT_BYTES: int = Field(
        default_factory=lambda: max(4096, _parse_int(os.getenv("SANDBOX_MAX_TOTAL_OUTPUT_BYTES"), 131072))
    )
    SANDBOX_DOCKER_AVAILABILITY_TTL_SECONDS: float = Field(
        default_factory=lambda: max(1.0, float(_parse_int(os.getenv("SANDBOX_DOCKER_AVAILABILITY_TTL_SECONDS"), 10)))
    )

    # Distributed Rate Limiting (Redis)
    REDIS_URL: str = Field(
        default_factory=lambda: os.getenv("REDIS_URL", "").strip()
    )
    REDIS_SOCKET_TIMEOUT_SECONDS: float = Field(
        default_factory=lambda: max(0.5, min(10.0, float(os.getenv("REDIS_SOCKET_TIMEOUT_SECONDS", "2.0") or "2.0")))
    )
    RATE_LIMIT_FAIL_CLOSED: bool = Field(
        default_factory=lambda: _parse_bool(os.getenv("RATE_LIMIT_FAIL_CLOSED"), False)
    )

    # AI Resource Protection & Quotas
    AI_DAILY_REQUEST_QUOTA: int = Field(
        default_factory=lambda: max(10, _parse_int(os.getenv("AI_DAILY_REQUEST_QUOTA"), 200))
    )
    AI_HOURLY_REQUEST_QUOTA: int = Field(
        default_factory=lambda: max(5, _parse_int(os.getenv("AI_HOURLY_REQUEST_QUOTA"), 60))
    )
    AI_MAX_CONCURRENT_PER_USER: int = Field(
        default_factory=lambda: max(1, _parse_int(os.getenv("AI_MAX_CONCURRENT_PER_USER"), 4))
    )
    AI_MAX_PROMPT_CHARS: int = Field(
        default_factory=lambda: max(2000, _parse_int(os.getenv("AI_MAX_PROMPT_CHARS"), 24000))
    )
    AI_PROVIDER_TIMEOUT_SECONDS: int = Field(
        default_factory=lambda: max(3, _parse_int(os.getenv("AI_PROVIDER_TIMEOUT_SECONDS"), 15))
    )
    AI_CASCADE_TOTAL_TIMEOUT_SECONDS: int = Field(
        default_factory=lambda: max(5, _parse_int(os.getenv("AI_CASCADE_TOTAL_TIMEOUT_SECONDS"), 25))
    )
    AI_MAX_OUTPUT_TOKENS: int = Field(
        default_factory=lambda: max(256, _parse_int(os.getenv("AI_MAX_OUTPUT_TOKENS"), 4096))
    )

    # Peer Interview Room Lifecycle
    PEER_ROOM_TTL_SECONDS: int = Field(
        default_factory=lambda: max(300, _parse_int(os.getenv("PEER_ROOM_TTL_SECONDS"), 14400))
    )

    # Database Reliability & Pooling
    DB_POOL_SIZE: int = Field(
        default_factory=lambda: max(1, _parse_int(os.getenv("DB_POOL_SIZE"), 10))
    )
    DB_MAX_OVERFLOW: int = Field(
        default_factory=lambda: max(0, _parse_int(os.getenv("DB_MAX_OVERFLOW"), 20))
    )
    DB_POOL_RECYCLE_SECONDS: int = Field(
        default_factory=lambda: max(60, _parse_int(os.getenv("DB_POOL_RECYCLE_SECONDS"), 1800))
    )
    SQLITE_ENABLE_WAL: bool = Field(
        default_factory=lambda: _parse_bool(os.getenv("SQLITE_ENABLE_WAL"), True)
    )
    AUTO_RUN_ALEMBIC: bool = Field(
        default_factory=lambda: _parse_bool(os.getenv("AUTO_RUN_ALEMBIC"), False)
    )

    # Transport Security & CSP
    ENABLE_HSTS: bool = Field(
        default_factory=lambda: _parse_bool(os.getenv("ENABLE_HSTS"), False)
    )
    HSTS_MAX_AGE_SECONDS: int = Field(
        default_factory=lambda: max(0, _parse_int(os.getenv("HSTS_MAX_AGE_SECONDS"), 31536000))
    )
    CSP_POLICY: str = Field(
        default_factory=lambda: os.getenv("CSP_POLICY", "").strip()
    )

    # Trusted Reverse Proxies
    TRUSTED_PROXIES: list[str] = Field(
        default_factory=lambda: _parse_str_list(os.getenv("TRUSTED_PROXIES")) or ["127.0.0.1", "::1"]
    )

    # Google & GitHub OAuth 2.0 Configuration
    GOOGLE_CLIENT_ID: str = Field(
        default_factory=lambda: os.getenv("GOOGLE_CLIENT_ID", "").strip()
    )
    GITHUB_CLIENT_ID: str = Field(
        default_factory=lambda: os.getenv("GITHUB_CLIENT_ID", "").strip()
    )
    GITHUB_CLIENT_SECRET: str = Field(
        default_factory=lambda: os.getenv("GITHUB_CLIENT_SECRET", "").strip()
    )
    GITHUB_REDIRECT_URI: str = Field(
        default_factory=lambda: os.getenv("GITHUB_REDIRECT_URI", "").strip()
    )
    GITHUB_SYNC_MAX_REPOS: int = Field(
        default_factory=lambda: _parse_int(os.getenv("GITHUB_SYNC_MAX_REPOS"), 500)
    )
    GITHUB_AUTO_ANALYZE_LIMIT: int = Field(
        default_factory=lambda: _parse_int(os.getenv("GITHUB_AUTO_ANALYZE_LIMIT"), 5)
    )
    TOKEN_ENCRYPTION_KEY: str = Field(
        default_factory=lambda: os.getenv("TOKEN_ENCRYPTION_KEY", "").strip()
    )

    # SMTP Email Delivery Configuration (ProtocolShield-aligned, replaces Resend)
    EMAIL_PROVIDER: str = Field(
        default_factory=lambda: (os.getenv("EMAIL_PROVIDER") or os.getenv("EMAIL_MODE") or "").strip().lower()
    )
    EMAIL_FROM: str = Field(
        default_factory=lambda: (
            os.getenv("EMAIL_FROM") or os.getenv("SMTP_FROM") or os.getenv("SMTP_USER") or ""
        ).strip()
    )
    SMTP_HOST: str = Field(default_factory=lambda: os.getenv("SMTP_HOST", "").strip())
    SMTP_PORT: int = Field(default_factory=lambda: _parse_int(os.getenv("SMTP_PORT"), 587))
    SMTP_USER: str = Field(default_factory=lambda: os.getenv("SMTP_USER", "").strip())
    SMTP_PASSWORD: str = Field(default_factory=lambda: os.getenv("SMTP_PASSWORD", "").strip())
    SMTP_USE_TLS: bool = Field(default_factory=lambda: _parse_bool(os.getenv("SMTP_USE_TLS"), True))
    SMTP_SENDER_NAME: str = Field(
        default_factory=lambda: os.getenv("SMTP_SENDER_NAME", "AI Career Preparation Agent").strip()
        or "AI Career Preparation Agent"
    )

    # Legacy Security API Key field retained for settings compatibility
    PASSWORD_RESET_API_KEY: str = os.getenv("PASSWORD_RESET_API_KEY", os.getenv("RESET_PASSWORD_API_KEY", "")).strip()

    # Dedicated Per-Interview-Mode AI API Keys
    INTERVIEW_TEXT_API_KEY: str = os.getenv("INTERVIEW_TEXT_API_KEY", "").strip()
    INTERVIEW_VIDEO_API_KEY: str = os.getenv("INTERVIEW_VIDEO_API_KEY", "").strip()
    INTERVIEW_FACE_TO_FACE_API_KEY: str = os.getenv("INTERVIEW_FACE_TO_FACE_API_KEY", "").strip()
    INTERVIEW_PEER_CHAMBER_API_KEY: str = os.getenv("INTERVIEW_PEER_CHAMBER_API_KEY", "").strip()
    INTERVIEW_REVERSE_MOCK_API_KEY: str = os.getenv("INTERVIEW_REVERSE_MOCK_API_KEY", "").strip()
    INTERVIEW_TECH_FOCUS_API_KEY: str = os.getenv("INTERVIEW_TECH_FOCUS_API_KEY", os.getenv("TECH_INTERVIEW_API_KEY", "")).strip()

    # Dedicated Skill Gap Assessment AI API Key
    SKILL_GAP_API_KEY: str = os.getenv("SKILL_GAP_API_KEY", "").strip()

    # Dedicated JIT Skill Primer AI API Key
    SKILL_PRIMER_API_KEY: str = os.getenv("SKILL_PRIMER_API_KEY", os.getenv("JIT_PRIMER_API_KEY", "")).strip()

    # Dedicated Resume ATS Score AI API Key
    RESUME_ATS_API_KEY: str = os.getenv("RESUME_ATS_API_KEY", os.getenv("ATS_SCORE_API_KEY", "")).strip()

    # Dedicated GitHub Repository Analysis & Interview Question Agent API Key
    GITHUB_AGENT_API_KEY: str = os.getenv("GITHUB_AGENT_API_KEY", "").strip()

    def is_production(self) -> bool:
        return (self.ENVIRONMENT or "development").lower().strip() in {"production", "prod", "staging"}

    def get_cors_origins(self) -> list[str]:
        origins = [o.rstrip("/") for o in self.CORS_ORIGINS if o and o.strip()]
        frontend = (self.FRONTEND_URL or "").strip().rstrip("/")
        if frontend and frontend != "*" and frontend not in origins:
            origins.append(frontend)
        if self.is_production() and frontend and "localhost" not in frontend and "127.0.0.1" not in frontend:
            if set(self.CORS_ORIGINS) == set(_DEFAULT_CORS_ORIGINS):
                origins = [frontend]
        return origins

    def validate_production_secrets(self) -> None:
        """
        Validates that production environments are not started with insecure
        default secrets or unsafe flags. Called during application startup.
        Raises SystemExit in production when configuration is unsafe.
        """
        if self.is_production():
            if self.DEBUG:
                logger.critical("[STARTUP FAILURE] DEBUG must be False in production.")
                sys.exit(1)
            if self.EXPOSE_DEV_RESET_TOKEN:
                logger.critical(
                    "[STARTUP FAILURE] Insecure reset-token configuration detected: "
                    "EXPOSE_DEV_RESET_TOKEN must be False in production environments."
                )
                sys.exit(1)
            if self.ENABLE_DEMO_LOGIN:
                logger.critical(
                    "[STARTUP FAILURE] ENABLE_DEMO_LOGIN must be False in production environments."
                )
                sys.exit(1)
            if self.ENABLE_DEMO_SEEDING:
                logger.critical(
                    "[STARTUP FAILURE] ENABLE_DEMO_SEEDING must be False in production environments."
                )
                sys.exit(1)
            if self.ENABLE_LOCAL_PROCESS_SANDBOX:
                logger.critical(
                    "[STARTUP FAILURE] ENABLE_LOCAL_PROCESS_SANDBOX must be False in production environments."
                )
                sys.exit(1)
            if (self.SANDBOX_DEFAULT_EXECUTOR or "").lower() == "process":
                logger.critical(
                    "[STARTUP FAILURE] SANDBOX_DEFAULT_EXECUTOR cannot be 'process' in production environments."
                )
                sys.exit(1)
            if "*" in self.TRUSTED_PROXIES:
                logger.critical(
                    "[STARTUP FAILURE] TRUSTED_PROXIES cannot contain wildcard '*' in production."
                )
                sys.exit(1)
            if "*" in self.CORS_ORIGINS:
                logger.critical(
                    "[STARTUP FAILURE] CORS_ORIGINS cannot contain wildcard '*' when credentials are enabled."
                )
                sys.exit(1)
            secret = (self.JWT_SECRET_KEY or os.getenv("SECRET_KEY") or os.getenv("JWT_SECRET_KEY") or "").strip()
            if secret.lower() in _INSECURE_DEV_SECRETS or len(secret) < 32 or len(set(secret)) < 8:
                logger.critical(
                    "[STARTUP FAILURE] Production environment requires a strong SECRET_KEY / JWT_SECRET_KEY "
                    "(at least 32 random characters). Generate with: python -c \"import secrets; print(secrets.token_urlsafe(48))\""
                )
                sys.exit(1)
            if not (self.SMTP_HOST or "").strip():
                logger.warning(
                    "[CONFIG WARNING] SMTP_HOST is not configured in production; "
                    "self-service password reset emails will return HTTP 503 until configured."
                )
            if (self.GITHUB_CLIENT_ID or "").strip() and (self.GITHUB_CLIENT_SECRET or "").strip():
                enc_key = (os.getenv("TOKEN_ENCRYPTION_KEY") or "").strip()
                if not enc_key or enc_key.lower() in _INSECURE_DEV_SECRETS or len(enc_key) < 32 or len(set(enc_key)) < 8:
                    logger.warning(
                        "[CONFIG WARNING] TOKEN_ENCRYPTION_KEY should be set to a strong >=32-character secret "
                        "when GitHub OAuth is configured in production (GitHub repo connect fails closed until set)."
                    )


settings = Settings()

_TRACKED_ENV_KEYS = (
    "ENVIRONMENT",
    "APP_ENV",
    "DEBUG",
    "SECRET_KEY",
    "JWT_SECRET_KEY",
    "JWT_ALGORITHM",
    "JWT_ISSUER",
    "JWT_AUDIENCE",
    "ACCESS_TOKEN_EXPIRE_MINUTES",
    "PASSWORD_RESET_EXPIRE_MINUTES",
    "ENABLE_DEMO_SEEDING",
    "ENABLE_DEMO_LOGIN",
    "DEMO_SESSION_TTL_HOURS",
    "SANDBOX_DEFAULT_EXECUTOR",
    "ENABLE_LOCAL_PROCESS_SANDBOX",
    "SANDBOX_DOCKER_IMAGE",
    "SANDBOX_MAX_TEST_CASES",
    "SANDBOX_MAX_TOTAL_TIMEOUT_SECONDS",
    "SANDBOX_MAX_TOTAL_OUTPUT_BYTES",
    "REDIS_URL",
    "REDIS_SOCKET_TIMEOUT_SECONDS",
    "RATE_LIMIT_FAIL_CLOSED",
    "AI_DAILY_REQUEST_QUOTA",
    "AI_HOURLY_REQUEST_QUOTA",
    "AI_MAX_CONCURRENT_PER_USER",
    "AI_MAX_PROMPT_CHARS",
    "AI_PROVIDER_TIMEOUT_SECONDS",
    "AI_CASCADE_TOTAL_TIMEOUT_SECONDS",
    "AI_MAX_OUTPUT_TOKENS",
    "PEER_ROOM_TTL_SECONDS",
    "ENABLE_HSTS",
    "HSTS_MAX_AGE_SECONDS",
    "CSP_POLICY",
    "EXPOSE_DEV_RESET_TOKEN",
    "ALLOW_DEV_PASSWORD_RESET_TOKEN",
    "TRUSTED_PROXIES",
    "FRONTEND_URL",
    "EMAIL_PROVIDER",
    "EMAIL_MODE",
    "EMAIL_FROM",
    "SMTP_FROM",
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_USER",
    "SMTP_PASSWORD",
    "SMTP_USE_TLS",
    "SMTP_SENDER_NAME",
    "GOOGLE_CLIENT_ID",
    "GITHUB_CLIENT_ID",
    "GITHUB_CLIENT_SECRET",
    "GITHUB_REDIRECT_URI",
    "TOKEN_ENCRYPTION_KEY",
    "GITHUB_AGENT_API_KEY",
)
_INITIAL_ENV_SNAPSHOT = {k: os.environ.get(k) for k in _TRACKED_ENV_KEYS}
_HOT_RELOAD_ENV_KEYS = {
    "GOOGLE_CLIENT_ID",
    "GITHUB_CLIENT_ID",
    "GITHUB_CLIENT_SECRET",
    "GITHUB_REDIRECT_URI",
    "EMAIL_PROVIDER",
    "EMAIL_MODE",
    "EMAIL_FROM",
    "SMTP_FROM",
    "SMTP_HOST",
    "SMTP_PORT",
    "SMTP_USER",
    "SMTP_PASSWORD",
    "SMTP_USE_TLS",
    "SMTP_SENDER_NAME",
}


def _read_dotenv_fallback(key: str) -> Optional[str]:
    """Reads fresh OAuth values from .env at runtime if updated while server is running."""
    if os.getenv("PYTEST_CURRENT_TEST"):
        return None
    try:
        from dotenv import dotenv_values
        for env_path in (
            BASE_DIR / ".env",
            BASE_DIR.parent / ".env",
            Path("/etc/secrets/.env"),
            Path("/etc/secrets/backend.env"),
        ):
            if env_path.exists():
                values = dotenv_values(env_path)
                val = values.get(key)
                if val is not None and str(val).strip():
                    return str(val).strip()
    except Exception:
        pass
    return None


def get_runtime_setting(attr: str, *env_keys: str) -> Any:
    """
    Resolves a configuration setting supporting both test-time `os.environ` patches,
    direct `monkeypatch.setattr(settings, ...)` overrides, and runtime `.env` updates.
    """
    for key in env_keys:
        current_val = os.environ.get(key)
        if current_val != _INITIAL_ENV_SNAPSHOT.get(key):
            return current_val
    val = getattr(settings, attr)
    if (not val or not str(val).strip()) and env_keys and env_keys[0] in _HOT_RELOAD_ENV_KEYS:
        hot_val = _read_dotenv_fallback(env_keys[0])
        if hot_val is not None:
            return hot_val
    return val


def is_runtime_production() -> bool:
    env = str(get_runtime_setting("ENVIRONMENT", "ENVIRONMENT", "APP_ENV") or "development").strip().lower()
    return env in {"production", "prod", "staging"}
