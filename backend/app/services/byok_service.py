"""
Bring Your Own Key (BYOK) Service
AI Career Preparation Agent

Encrypts, stores, lists (masked), removes, and resolves per-user Gemini/Groq API keys.
Plaintext keys are NEVER returned by API routes or written to logs.
"""

import logging
import uuid
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from ..core.security import decrypt_secret, encrypt_secret
from ..db.models import UserAIKey, utc_now

logger = logging.getLogger("byok_service")

SUPPORTED_BYOK_PROVIDERS = ("gemini", "groq")


def _build_key_hint(raw_key: str) -> str:
    clean = raw_key.strip()
    if len(clean) <= 4:
        return "••••"
    return f"••••{clean[-4:]}"


def validate_byok_key(provider: str, raw_key: str) -> str:
    prov = (provider or "").strip().lower()
    if prov not in SUPPORTED_BYOK_PROVIDERS:
        raise ValueError(f"Unsupported provider '{provider}'. Supported: {', '.join(SUPPORTED_BYOK_PROVIDERS)}.")
    clean = (raw_key or "").strip()
    if len(clean) < 12 or len(clean) > 256:
        raise ValueError("API key length must be between 12 and 256 characters.")
    if any(ch.isspace() for ch in clean):
        raise ValueError("API key must not contain whitespace.")
    if prov == "groq" and not clean.startswith("gsk_"):
        raise ValueError("Groq API keys start with 'gsk_'.")
    return clean


def list_user_keys(db: Session, user_id: str) -> List[Dict[str, Any]]:
    rows = db.query(UserAIKey).filter(UserAIKey.user_id == user_id).all()
    by_provider = {r.provider: r for r in rows}
    result: List[Dict[str, Any]] = []
    for prov in SUPPORTED_BYOK_PROVIDERS:
        row = by_provider.get(prov)
        result.append(
            {
                "provider": prov,
                "configured": row is not None,
                "key_hint": row.key_hint if row else None,
                "model_override": row.model_override if row else None,
                "updated_at": row.updated_at.isoformat() if row and row.updated_at else None,
            }
        )
    return result


def upsert_user_key(
    db: Session,
    user_id: str,
    provider: str,
    raw_key: str,
    model_override: Optional[str] = None,
) -> Dict[str, Any]:
    prov = provider.strip().lower()
    clean_key = validate_byok_key(prov, raw_key)
    encrypted = encrypt_secret(clean_key)
    hint = _build_key_hint(clean_key)
    clean_model = (model_override or "").strip()[:128] or None
    now = utc_now()

    row = db.query(UserAIKey).filter(UserAIKey.user_id == user_id, UserAIKey.provider == prov).first()
    if row:
        row.encrypted_api_key = encrypted
        row.key_hint = hint
        row.model_override = clean_model
        row.updated_at = now
    else:
        row = UserAIKey(
            id=f"uak_{uuid.uuid4().hex[:12]}",
            user_id=user_id,
            provider=prov,
            encrypted_api_key=encrypted,
            key_hint=hint,
            model_override=clean_model,
            created_at=now,
            updated_at=now,
        )
        db.add(row)
    db.commit()
    db.refresh(row)
    return {
        "provider": row.provider,
        "configured": True,
        "key_hint": row.key_hint,
        "model_override": row.model_override,
        "updated_at": row.updated_at.isoformat() if row.updated_at else None,
    }


def delete_user_key(db: Session, user_id: str, provider: str) -> bool:
    prov = (provider or "").strip().lower()
    if prov not in SUPPORTED_BYOK_PROVIDERS:
        raise ValueError(f"Unsupported provider '{provider}'.")
    deleted = (
        db.query(UserAIKey)
        .filter(UserAIKey.user_id == user_id, UserAIKey.provider == prov)
        .delete(synchronize_session=False)
    )
    db.commit()
    return bool(deleted)


def resolve_user_llm_service(
    db: Optional[Session],
    user_id: Optional[str],
    fallback_factory: Callable[[], Any],
) -> Any:
    """
    Returns a CascadingLLMService preferring the user's decrypted BYOK keys ahead of
    the server's global fallback chain. Preserves default global-key behavior when no
    BYOK key is configured or decryption fails.
    """
    default_service = fallback_factory()
    if db is None or not user_id:
        return default_service

    try:
        rows = db.query(UserAIKey).filter(UserAIKey.user_id == user_id).all()
        if not rows:
            return default_service

        from .ai.llm.gemini_service import GeminiLLMService
        from .ai.llm.groq_service import GroqLLMService
        from .ai.llm.llm_service import CascadingLLMService

        byok_services = []
        for row in rows:
            try:
                raw_key = decrypt_secret(row.encrypted_api_key)
                if not raw_key:
                    continue
                if row.provider == "gemini":
                    byok_services.append(GeminiLLMService(api_key=raw_key, model=row.model_override or None))
                elif row.provider == "groq":
                    byok_services.append(GroqLLMService(api_key=raw_key, model=row.model_override or None))
            except Exception as exc:
                logger.warning("BYOK key decrypt skipped for user=%s provider=%s (%s)", user_id, row.provider, type(exc).__name__)
                continue

        if not byok_services:
            return default_service
        return CascadingLLMService(byok_services[0], [*byok_services[1:], default_service])
    except Exception as exc:
        logger.debug("BYOK resolution fell back to global service (%s)", type(exc).__name__)
        return default_service
