"""
Resume & ATS Analysis API Endpoints
AI Career Preparation Agent
"""

import logging
from typing import Optional, List
from fastapi import APIRouter, UploadFile, File, Form, HTTPException, Depends, Query, status
from sqlalchemy.orm import Session

from ..core.security import enforce_rate_limit
from ..db.database import get_db
from ..db.models import User, ResumeAnalysis
from ..schemas.resume import (
    ResumeAnalysisResponse,
    ResumeHistoryResponse,
    ResumeRecalculateRequest
)
from ..services.ai.usage_guard import acquire_ai_slot, check_ai_quota
from ..services.resume_extractor import ResumeExtractionError
from ..services.resume_analysis_service import resume_analysis_service
from .deps import get_current_user, verify_user_ownership

logger = logging.getLogger("resume_routes")
router = APIRouter(prefix="/resume", tags=["Resume & ATS Analysis"])


@router.post(
    "/analyze",
    response_model=ResumeAnalysisResponse,
    dependencies=[
        Depends(enforce_rate_limit(max_requests=10, window_seconds=60, prefix="resume_analyze", per_user=True, user_max_requests=6))
    ],
)
async def analyze_resume(
    file: Optional[UploadFile] = File(None),
    rawText: Optional[str] = Form(None),
    target_role: Optional[str] = Form(None),
    targetRole: Optional[str] = Form(None),
    job_description: Optional[str] = Form(None),
    jobDescription: Optional[str] = Form(None),
    user_id: Optional[str] = Form(None),
    userId: Optional[str] = Form(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Analyzes uploaded PDF/DOCX resume file or text against target career role.
    Computes explainable ATS-style score, extracts canonical skills, identifies
    core vs optional missing skills, persists to SQLite, and updates Skill Gap & Recommendations.
    Requires authenticated session; candidate ownership is strictly enforced.
    """
    requested_id = userId or user_id
    effective_user_id = verify_user_ownership(requested_id, current_user)
    effective_role = targetRole or target_role or (current_user.target_role if current_user and current_user.target_role else None)
    effective_job_desc = jobDescription or job_description

    file_bytes = b""
    filename = "pasted_resume.txt"

    if file:
        filename = file.filename or "uploaded_resume.pdf"
        max_resume_bytes = 10 * 1024 * 1024
        try:
            chunks = []
            total = 0
            while True:
                chunk = await file.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_resume_bytes:
                    raise HTTPException(status_code=413, detail="Uploaded resume file exceeds maximum allowed size (10 MB).")
                chunks.append(chunk)
            file_bytes = b"".join(chunks)
        except HTTPException:
            raise
        except Exception:
            logger.exception("Failed to read uploaded resume file")
            raise HTTPException(status_code=400, detail="Failed to read uploaded file.")
    elif rawText:
        text_content = rawText.strip()
        if not text_content:
            raise HTTPException(status_code=400, detail="The provided resume text is empty.")
        file_bytes = text_content.encode("utf-8")
        filename = "pasted_resume.txt"
    else:
        raise HTTPException(status_code=400, detail="Please upload a PDF or DOCX file, or provide resume text.")

    check_ai_quota(effective_user_id, feature="resume_analyze")
    try:
        import asyncio
        with acquire_ai_slot(effective_user_id):
            result = await asyncio.to_thread(
                resume_analysis_service.analyze_resume_document,
                file_bytes=file_bytes,
                filename=filename,
                target_role=effective_role,
                job_description=effective_job_desc,
                user_id=effective_user_id,
                db=db,
            )
        return result
    except HTTPException:
        raise
    except ResumeExtractionError as ext_err:
        raise HTTPException(status_code=400, detail=ext_err.message)
    except Exception:
        logger.exception("Error analyzing resume for user_id=%s", effective_user_id)
        raise HTTPException(status_code=500, detail="Error analyzing resume document.")


@router.post(
    "/recalculate",
    response_model=ResumeAnalysisResponse,
    dependencies=[
        Depends(enforce_rate_limit(max_requests=15, window_seconds=60, prefix="resume_recalc", per_user=True, user_max_requests=10))
    ],
)
def recalculate_resume_for_role(
    payload: ResumeRecalculateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Automatically recalculates the candidate's saved ATS score against a new target role
    using persisted extracted skills, section flags, and impact metrics (no re-upload, no XP awarded).
    """
    recalculated = resume_analysis_service.recalculate_for_target_role(
        db=db,
        user_id=current_user.id,
        new_target_role=payload.target_role,
        analysis_id=payload.analysis_id,
    )
    if not recalculated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No saved resume analysis found to recalculate. Please analyze a resume first."
        )
    return recalculated


@router.get("/latest", response_model=ResumeAnalysisResponse)
@router.get("/latest/{user_id}", response_model=ResumeAnalysisResponse)
def get_latest_resume(
    user_id: Optional[str] = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Retrieves the candidate's latest saved ATS resume analysis with tenant ownership check."""
    effective_id = verify_user_ownership(user_id, current_user)
    analysis = resume_analysis_service.get_latest_analysis(db=db, user_id=effective_id)
    if not analysis:
        raise HTTPException(status_code=404, detail="No resume analysis found for this candidate.")
    return analysis


@router.get("/history", response_model=ResumeHistoryResponse)
@router.get("/history/{user_id}", response_model=ResumeHistoryResponse)
def get_resume_history(
    user_id: Optional[str] = None,
    limit: int = Query(10, ge=1, le=50),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Retrieves chronological resume analysis history for candidate with tenant ownership check."""
    effective_id = verify_user_ownership(user_id, current_user)
    return resume_analysis_service.get_analysis_history(db=db, user_id=effective_id, limit=limit)


@router.get("/compare")
def compare_resumes(
    base_id: str = Query(..., description="Base resume analysis ID"),
    target_id: str = Query(..., description="Target resume analysis ID"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """
    Compares two ATS resume diagnostic audits for the candidate, computing
    score progression, newly matched skills, and remaining gaps.
    """
    base = db.query(ResumeAnalysis).filter(ResumeAnalysis.id == base_id, ResumeAnalysis.user_id == current_user.id).first()
    target = db.query(ResumeAnalysis).filter(ResumeAnalysis.id == target_id, ResumeAnalysis.user_id == current_user.id).first()

    if not base or not target:
        raise HTTPException(status_code=404, detail="One or both resume audits not found or unauthorized")

    base_matched = set(base.matched_skills or [])
    target_matched = set(target.matched_skills or [])

    newly_matched = list(target_matched - base_matched)
    lost_skills = list(base_matched - target_matched)
    score_delta = (target.ats_score or 0) - (base.ats_score or 0)

    return {
        "success": True,
        "base_analysis": {
            "id": base.id,
            "filename": base.filename,
            "ats_score": base.ats_score,
            "target_role": base.target_role,
            "matched_skills_count": len(base_matched)
        },
        "target_analysis": {
            "id": target.id,
            "filename": target.filename,
            "ats_score": target.ats_score,
            "target_role": target.target_role,
            "matched_skills_count": len(target_matched)
        },
        "score_delta": score_delta,
        "newly_matched_skills": newly_matched,
        "regressed_skills": lost_skills,
        "verdict": f"ATS Score changed by {score_delta:+d} points."
    }


@router.get("/{analysis_id}", response_model=ResumeAnalysisResponse)
def get_resume_analysis_by_id(
    analysis_id: str,
    user_id: Optional[str] = Query(None, description="Optional user ID for ownership validation"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Retrieves a specific resume analysis record, enforcing tenant authorization."""
    effective_id = verify_user_ownership(user_id, current_user)

    record = db.query(ResumeAnalysis).filter(ResumeAnalysis.id == analysis_id).first()
    if not record:
        raise HTTPException(status_code=404, detail="Resume analysis record not found.")

    if record.user_id != effective_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Forbidden: You do not have permission to view another candidate's resume analysis."
        )

    analysis = resume_analysis_service.get_analysis_by_id(db=db, analysis_id=analysis_id, user_id=effective_id)
    if not analysis:
        raise HTTPException(status_code=404, detail="Resume analysis record not found.")
    return analysis


# Backwards compatibility alias for prototype /parse endpoint
@router.post("/parse")
async def parse_resume_legacy(
    file: Optional[UploadFile] = File(None),
    rawText: Optional[str] = Form(None),
    targetRole: Optional[str] = Form(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db)
):
    """Legacy compatibility endpoint pointing to genuine analysis service."""
    res = await analyze_resume(
        file=file,
        rawText=rawText,
        targetRole=targetRole,
        user_id=current_user.id,
        current_user=current_user,
        db=db
    )
    return {
        "status": "success",
        "data": res
    }
