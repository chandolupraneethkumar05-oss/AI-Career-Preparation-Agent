"""
User Product Feedback API Routes
AI Career Preparation Agent
"""

import logging
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ...db.database import get_db
from ...db.models import User
from ...schemas.feedback import (
    ProductFeedbackCreate,
    ProductFeedbackResponse
)
from ...services.feedback_service import (
    submit_feedback,
    get_user_feedback
)
from ...core.security import enforce_rate_limit
from ..deps import get_current_user, verify_user_ownership

logger = logging.getLogger("feedback_routes")

router = APIRouter(prefix="/feedback", tags=["Product Feedback"])


@router.post(
    "",
    response_model=ProductFeedbackResponse,
    dependencies=[Depends(enforce_rate_limit(max_requests=5, window_seconds=3600, prefix="feedback_submit", per_user=True))],
)
@router.post(
    "/",
    response_model=ProductFeedbackResponse,
    dependencies=[Depends(enforce_rate_limit(max_requests=5, window_seconds=3600, prefix="feedback_submit", per_user=True))],
)
def submit_product_feedback(
    feedback_in: ProductFeedbackCreate,
    user_id: Optional[str] = Query(None, description="Candidate User ID"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Submits user product feedback, bug reports, or evaluation rubric feedback.
    Enforces a rate limit of 5 submissions per hour per user.
    """
    effective_user_id = verify_user_ownership(user_id, current_user)
    try:
        return submit_feedback(db, user_id=effective_user_id, feedback_in=feedback_in)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc))
    except Exception:
        logger.exception("Error submitting feedback for user_id=%s", effective_user_id)
        raise HTTPException(status_code=500, detail="Internal error submitting feedback.")


@router.get("/mine", response_model=List[ProductFeedbackResponse])
def get_my_feedback_history(
    user_id: Optional[str] = Query(None, description="Candidate User ID"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Retrieves the list of feedback submissions submitted by the candidate.
    """
    effective_user_id = verify_user_ownership(user_id, current_user)
    try:
        return get_user_feedback(db, user_id=effective_user_id)
    except Exception:
        logger.exception("Error fetching feedback for user_id=%s", effective_user_id)
        raise HTTPException(status_code=500, detail="Internal error fetching feedback.")
