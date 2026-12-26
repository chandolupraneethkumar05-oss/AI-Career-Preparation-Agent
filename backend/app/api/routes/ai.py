"""
AI Career Intelligence API Endpoints
AI Career Preparation Agent
"""

import logging
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from ...core.security import enforce_rate_limit
from ...db.database import get_db
from ...db.models import User
from ...schemas.ai import (
    AskAIRequest,
    AskAIResponse,
    KnowledgeSourcesResponse,
    AIStatusResponse,
)
from ...services.ai.ai_orchestrator import ai_orchestrator
from ...services.ai.usage_guard import (
    acquire_ai_slot,
    check_ai_quota,
    check_duplicate_ai_request,
)
from ..deps import get_current_user, verify_user_ownership

logger = logging.getLogger("ai_routes")

router = APIRouter(prefix="/ai", tags=["AI Career Intelligence & RAG"])


@router.post(
    "/ask",
    response_model=AskAIResponse,
    dependencies=[
        Depends(
            enforce_rate_limit(
                max_requests=20,
                window_seconds=60,
                prefix="ai_ask",
                per_user=True,
                user_max_requests=15,
                detail_message="AI assistant rate limit exceeded. Please wait before asking again.",
            )
        )
    ],
)
def ask_career_assistant(
    payload: AskAIRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Evaluates candidate career/technical question using RAG retrieval over
    curated career preparation curriculum and personalizes response using candidate career context.
    Requires authentication and derives user identity strictly from verified JWT.
    """
    effective_user_id = verify_user_ownership(payload.user_id, current_user)
    if not payload.message or len(payload.message.strip()) < 2:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Query message must contain at least 2 characters.")

    check_ai_quota(effective_user_id, feature="ai_ask")
    check_duplicate_ai_request(effective_user_id, feature="ai_ask", payload_text=payload.message, cooldown_seconds=3)

    sanitized_req = payload.model_copy(update={"user_id": effective_user_id})
    try:
        with acquire_ai_slot(effective_user_id):
            return ai_orchestrator.process_query(request=sanitized_req, db=db)
    except HTTPException:
        raise
    except Exception:
        logger.exception("AI Assistant execution failed for user_id=%s", effective_user_id)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="AI Assistant could not process your request right now. Please try again later.",
        )


@router.get("/sources", response_model=KnowledgeSourcesResponse)
def get_knowledge_sources():
    """Returns catalog of all 18 indexed RAG curriculum knowledge categories and topics."""
    return ai_orchestrator.get_knowledge_sources_summary()


@router.get("/status", response_model=AIStatusResponse)
def get_ai_status():
    """Returns operational status of the RAG retrieval engine and LLM provider."""
    return ai_orchestrator.get_ai_status()
