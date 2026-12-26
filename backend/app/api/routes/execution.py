"""
Code Execution API Routes
AI Career Preparation Agent
"""

from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from ...core.security import enforce_rate_limit
from ...db.models import User
from ...services.sandbox import (
    ExecutionResult,
    TestCase,
    default_sandbox_manager,
)
from ...services.sandbox.models import SUPPORTED_LANGUAGES
from ...services.skill_arena_catalog import get_challenge_by_id
from ..deps import get_current_user, get_optional_current_user

router = APIRouter(prefix="/execution", tags=["Secure Code Execution"])

MAX_SUBMITTED_CODE_BYTES = 65536


class ExecutionSubmitRequest(BaseModel):
    code: str = Field(..., min_length=1, max_length=65536, description="Candidate source code")
    challenge_id: Optional[str] = Field(None, max_length=64, description="Optional Skill Arena challenge ID")
    language: str = Field("python", max_length=16, description="Programming language (currently: python)")
    preferred_mode: Optional[str] = Field(None, max_length=16, description="docker | process (process disabled in production)")


@router.get("/capabilities")
def get_execution_capabilities(
    current_user: Optional[User] = Depends(get_optional_current_user),
):
    """
    Reports sandbox capability summary. Detailed backend diagnostics are returned only
    to authenticated callers; unauthenticated callers receive minimal public status.
    """
    caps = default_sandbox_manager.get_system_capabilities()
    if current_user is None:
        return {
            "default_executor": caps["default_executor"],
            "supported_languages": caps["supported_languages"],
            "docker": {"available": caps["docker"]["available"], "isolation": caps["docker"]["isolation"]},
            "process": {"available": caps["process"]["available"], "isolation": caps["process"]["isolation"]},
        }
    return caps


@router.post(
    "/jobs",
    response_model=ExecutionResult,
    dependencies=[
        Depends(
            enforce_rate_limit(
                max_requests=20,
                window_seconds=60,
                prefix="exec_submit",
                per_user=True,
                user_max_requests=15,
                detail_message="Code execution rate limit exceeded. Please wait before submitting again.",
            )
        )
    ],
)
def submit_execution_job(
    request: ExecutionSubmitRequest,
    current_user: User = Depends(get_current_user),
):
    """
    Submits untrusted candidate code for isolated execution.
    Requires authenticated user; enforces language allowlist, size limits, and
    mandatory Docker isolation in production (fail closed).
    """
    if not request.code.strip():
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Submitted code cannot be empty.")

    if len(request.code.encode("utf-8")) > MAX_SUBMITTED_CODE_BYTES:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Submitted code exceeds maximum allowed size of {MAX_SUBMITTED_CODE_BYTES} bytes.",
        )

    norm_lang = (request.language or "python").strip().lower()
    if norm_lang not in SUPPORTED_LANGUAGES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported language '{request.language}'. Supported languages: {', '.join(sorted(SUPPORTED_LANGUAGES))}.",
        )

    norm_mode = request.preferred_mode.strip().lower() if request.preferred_mode else None
    if norm_mode and norm_mode not in ("docker", "container", "process"):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid preferred_mode. Allowed values: 'docker' or 'process'.",
        )

    test_cases: Optional[List[TestCase]] = None
    if request.challenge_id:
        challenge = get_challenge_by_id(request.challenge_id.strip())
        if not challenge:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Referenced coding challenge was not found.",
            )
        if "test_cases" in challenge:
            test_cases = [
                TestCase(
                    input_data=tc.get("input", ""),
                    expected_output=tc.get("expected", ""),
                    is_hidden=tc.get("is_hidden", True),
                    description=tc.get("description"),
                )
                for tc in challenge["test_cases"]
            ]

    job = default_sandbox_manager.create_job(
        user_id=current_user.id,
        code=request.code,
        challenge_id=request.challenge_id,
        language=norm_lang,
    )

    result = default_sandbox_manager.run_job(
        job=job,
        test_cases=test_cases,
        preferred_mode=norm_mode,
    )
    return result


@router.get("/jobs/{job_id}", response_model=ExecutionResult)
def get_job_status(
    job_id: str,
    current_user: User = Depends(get_current_user),
):
    """Retrieves status and outputs for an execution job with strict tenant ownership check."""
    job = default_sandbox_manager.get_job(job_id)
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Execution job '{job_id}' not found.")

    if job.user_id != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Unauthorized access to another candidate's execution job.",
        )

    result = default_sandbox_manager.get_result(job_id)
    if not result:
        return ExecutionResult(
            job_id=job.id,
            status=job.status,
            executor_type="unknown",
        )
    return result
