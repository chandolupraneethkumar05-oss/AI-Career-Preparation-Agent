"""
BYOK (Bring Your Own Key) Management Routes
AI Career Preparation Agent

Allows authenticated candidates to store, inspect (masked), and delete their own
personal Gemini or Groq API keys. Raw keys are encrypted at rest and never returned.
"""

from typing import List, Optional

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from ...core.security import enforce_rate_limit
from ...db.database import get_db
from ...db.models import User
from ...services.byok_service import delete_user_key, list_user_keys, upsert_user_key
from ..deps import get_current_user

router = APIRouter(prefix="/ai/keys", tags=["AI BYOK Keys"])


class BYOKKeyUpsertRequest(BaseModel):
    api_key: str = Field(..., min_length=12, max_length=256)
    model_override: Optional[str] = Field(default=None, max_length=128)


class BYOKKeyStatusResponse(BaseModel):
    provider: str
    configured: bool
    key_hint: Optional[str] = None
    model_override: Optional[str] = None
    updated_at: Optional[str] = None


@router.get("", response_model=List[BYOKKeyStatusResponse])
def get_my_ai_keys(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Returns masked status of the authenticated user's configured BYOK keys."""
    return list_user_keys(db, current_user.id)


@router.put(
    "/{provider}",
    response_model=BYOKKeyStatusResponse,
    dependencies=[Depends(enforce_rate_limit(max_requests=10, window_seconds=300, prefix="byok_put", per_user=True))],
)
def save_my_ai_key(
    provider: str,
    payload: BYOKKeyUpsertRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Encrypts and saves a user's personal Gemini or Groq API key."""
    try:
        return upsert_user_key(
            db=db,
            user_id=current_user.id,
            provider=provider,
            raw_key=payload.api_key,
            model_override=payload.model_override,
        )
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except RuntimeError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Server encryption key is not configured for BYOK storage.",
        )


@router.delete("/{provider}")
def remove_my_ai_key(
    provider: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Deletes the authenticated user's saved BYOK key for the specified provider."""
    try:
        deleted = delete_user_key(db, current_user.id, provider)
        return {"deleted": deleted, "provider": provider.strip().lower()}
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
