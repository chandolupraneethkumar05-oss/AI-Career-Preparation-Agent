"""
GitHub Repository Connection, Sync, Project Review Agent & Interview Question Routes
AI Career Preparation Agent
"""

import json
import logging
import re
import uuid
from datetime import datetime, timezone
from typing import List, Optional
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc
from sqlalchemy.orm import Session

from ...core.config import settings
from ...core.security import (
    create_oauth_state,
    decrypt_secret,
    encrypt_secret,
    enforce_rate_limit,
    verify_and_consume_oauth_state,
)
from ...db.database import get_db
from ...db.models import (
    GitHubAnalysisJob,
    GitHubConnection,
    GitHubInterviewQuestion,
    GitHubProjectAnalysis,
    GitHubRepository,
    User,
)
from ...schemas.github import (
    GitHubAnalyzeRequest,
    GitHubBatchAnalyzeRequest,
    GitHubConnectCallbackRequest,
    GitHubConnectionStatusResponse,
    GitHubConnectStartRequest,
    GitHubConnectStartResponse,
    GitHubHealthBreakdownItem,
    GitHubImprovementItem,
    GitHubInterviewQuestionItem,
    GitHubJobResponse,
    GitHubProjectAnalysisResponse,
    GitHubRepositoryDetailResponse,
    GitHubRepositorySummary,
    GitHubSyncRequest,
)
from ...services.github_agent_service import enqueue_github_job, github_analysis_worker
from ...services.github_client import revoke_github_oauth_grant
from ..deps import get_current_user
from .auth import _resolve_github_oauth_config, _resolve_safe_github_redirect_uri

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/github", tags=["GitHub Projects & Review Agent"])


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _safe_json(raw: Optional[str], fallback):
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except Exception:
        return fallback


def _job_to_response(job: GitHubAnalysisJob) -> GitHubJobResponse:
    total = int(job.total_repos or 0)
    processed = int(job.processed_repos or 0)
    if job.status == "completed":
        pct = 100
    elif total > 0:
        pct = min(99, int(round((processed / total) * 100)))
    elif job.status == "running":
        pct = 15
    else:
        pct = 0
    return GitHubJobResponse(
        id=job.id,
        status=job.status,
        trigger_source=job.trigger_source,
        total_repos=total,
        processed_repos=processed,
        succeeded_repos=int(job.succeeded_repos or 0),
        failed_repos=int(job.failed_repos or 0),
        skipped_repos=int(job.skipped_repos or 0),
        current_repo=job.current_repo,
        current_stage=job.current_stage,
        error_summary=job.error_summary,
        progress_percent=pct,
        started_at=job.started_at,
        completed_at=job.completed_at,
        created_at=job.created_at,
    )


def _repo_to_summary(
    repo: GitHubRepository,
    analysis: Optional[GitHubProjectAnalysis],
    q_count: int,
) -> GitHubRepositorySummary:
    improvements = _safe_json(analysis.improvements_json, []) if analysis else []
    return GitHubRepositorySummary(
        id=repo.id,
        github_repo_id=repo.github_repo_id,
        owner=repo.owner,
        name=repo.name,
        full_name=repo.full_name,
        html_url=repo.html_url,
        description=repo.description or "",
        default_branch=repo.default_branch,
        visibility=repo.visibility,
        is_fork=bool(repo.is_fork),
        is_archived=bool(repo.is_archived),
        is_empty=bool(repo.is_empty),
        primary_language=repo.primary_language or "",
        languages=_safe_json(repo.languages_json, {}),
        topics=_safe_json(repo.topics_json, []),
        stars_count=int(repo.stars_count or 0),
        forks_count=int(repo.forks_count or 0),
        open_issues_count=int(repo.open_issues_count or 0),
        size_kb=int(repo.size_kb or 0),
        pushed_at=repo.pushed_at,
        priority_rank=float(repo.priority_rank or 0.0),
        analysis_status=repo.analysis_status or "pending",
        last_error=repo.last_error,
        last_analyzed_at=repo.last_analyzed_at,
        health_score=analysis.health_score if analysis else None,
        improvements_count=len(improvements) if isinstance(improvements, list) else 0,
        questions_count=q_count,
        used_external_api=analysis.used_external_api if analysis else None,
        generation_source=analysis.generation_source if analysis else None,
        generation_notice=analysis.generation_notice if analysis else None,
    )


def _analysis_to_response(analysis: GitHubProjectAnalysis) -> GitHubProjectAnalysisResponse:
    breakdown_raw = _safe_json(analysis.readiness_breakdown_json, [])
    improvements_raw = _safe_json(analysis.improvements_json, [])
    return GitHubProjectAnalysisResponse(
        id=analysis.id,
        repo_id=analysis.repo_id,
        commit_sha=analysis.commit_sha,
        project_summary=analysis.project_summary,
        architecture_overview=analysis.architecture_overview,
        tech_stack=_safe_json(analysis.tech_stack_json, []),
        files_inspected=_safe_json(analysis.files_inspected_json, []),
        health_score=int(analysis.health_score or 0),
        readiness_breakdown=[GitHubHealthBreakdownItem(**b) for b in breakdown_raw if isinstance(b, dict)],
        deterministic_findings=_safe_json(analysis.deterministic_findings_json, []),
        improvements=[GitHubImprovementItem(**im) for im in improvements_raw if isinstance(im, dict)],
        resume_bullets=_safe_json(analysis.resume_bullets_json, []),
        generation_source=analysis.generation_source,
        used_external_api=bool(analysis.used_external_api),
        is_local_fallback=bool(analysis.is_local_fallback),
        provider_name=analysis.provider_name,
        provider_label=analysis.provider_label,
        generation_notice=analysis.generation_notice,
        updated_at=analysis.updated_at,
    )


def _question_to_item(q: GitHubInterviewQuestion, repo_name: Optional[str] = None) -> GitHubInterviewQuestionItem:
    return GitHubInterviewQuestionItem(
        id=q.id,
        repo_id=q.repo_id,
        repo_name=repo_name,
        question_text=q.question_text,
        category=q.category,
        difficulty=q.difficulty,
        target_role_tag=q.target_role_tag,
        evidence_file=q.evidence_file,
        evidence_detail=q.evidence_detail,
        why_asked=q.why_asked,
        expected_points=_safe_json(q.expected_points_json, []),
        follow_up_hint=q.follow_up_hint,
        generation_source=q.generation_source,
        used_external_api=bool(q.used_external_api),
        created_at=q.created_at,
    )


@router.get("/status", response_model=GitHubConnectionStatusResponse)
def get_github_status(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Returns candidate's GitHub repository connection state, summary counts, and active job."""
    client_id, client_secret, _ = _resolve_github_oauth_config()
    oauth_configured = bool(client_id and client_secret)
    is_github_login = bool(
        (current_user.auth_provider or "").lower() == "github" or current_user.github_username
    )

    conn = db.query(GitHubConnection).filter(GitHubConnection.user_id == current_user.id).first()
    repos = db.query(GitHubRepository).filter(GitHubRepository.user_id == current_user.id).all()
    analyses = db.query(GitHubProjectAnalysis).filter(GitHubProjectAnalysis.user_id == current_user.id).all()
    total_questions = db.query(GitHubInterviewQuestion).filter(
        GitHubInterviewQuestion.user_id == current_user.id
    ).count()

    avg_health = (
        round(sum(a.health_score for a in analyses) / len(analyses), 1) if analyses else None
    )
    active_job = (
        db.query(GitHubAnalysisJob)
        .filter(
            GitHubAnalysisJob.user_id == current_user.id,
            GitHubAnalysisJob.status.in_(["queued", "running"]),
        )
        .order_by(desc(GitHubAnalysisJob.created_at))
        .first()
    )
    latest_job = active_job or (
        db.query(GitHubAnalysisJob)
        .filter(GitHubAnalysisJob.user_id == current_user.id)
        .order_by(desc(GitHubAnalysisJob.created_at))
        .first()
    )

    connected = bool(conn and conn.repo_access_granted)
    analyzed_count = sum(1 for r in repos if r.analysis_status == "completed")
    pending_count = sum(1 for r in repos if r.analysis_status in ("pending", "queued"))

    return GitHubConnectionStatusResponse(
        oauth_configured=oauth_configured,
        is_github_login=is_github_login,
        github_username=(conn.github_username if conn else None) or current_user.github_username,
        connected=connected,
        repo_access_granted=connected,
        connection_mode=conn.connection_mode if conn and conn.repo_access_granted else "none",
        include_private=bool(conn.include_private) if conn else False,
        needs_repo_consent=is_github_login and not connected,
        sync_status=conn.sync_status if conn else "idle",
        last_synced_at=conn.last_synced_at if conn else None,
        total_repos=len(repos),
        analyzed_repos=analyzed_count,
        pending_repos=pending_count,
        total_questions=total_questions,
        avg_health_score=avg_health,
        active_job=_job_to_response(latest_job) if latest_job else None,
    )


@router.post(
    "/connect/start",
    response_model=GitHubConnectStartResponse,
    dependencies=[Depends(enforce_rate_limit(max_requests=10, window_seconds=60, prefix="gh_connect_start"))],
)
def start_github_repo_connect(
    payload: GitHubConnectStartRequest,
    current_user: User = Depends(get_current_user),
):
    """
    Step 2 progressive OAuth consent for GitHub repository access.
    - Default (include_private=False): requests minimal read-only identity scope (`read:user user:email`),
      reading ONLY public repositories (no write scope requested).
    - Optional (include_private=True): requests `read:user user:email repo` so private repos can also be inspected.
    """
    client_id, client_secret, configured_redirect = _resolve_github_oauth_config()
    if not client_id or not client_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GitHub OAuth is not configured on this server.",
        )

    redirect_uri = _resolve_safe_github_redirect_uri(payload.redirect_uri, configured_redirect)
    redirect_to = (payload.redirect_to or "/projects").strip()
    if not redirect_to.startswith("/") or redirect_to.startswith("//"):
        redirect_to = "/projects"

    scope = "read:user user:email repo" if payload.include_private else "read:user user:email"
    state = create_oauth_state(
        provider="github_connect",
        redirect_uri=redirect_uri,
        redirect_to=redirect_to,
        extra_claims={
            "user_id": current_user.id,
            "include_private": bool(payload.include_private),
            "auto_analyze_limit": payload.auto_analyze_limit
            if payload.auto_analyze_limit is not None
            else settings.GITHUB_AUTO_ANALYZE_LIMIT,
        },
    )
    query = urlencode({
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "scope": scope,
        "state": state,
    })
    return GitHubConnectStartResponse(
        authorize_url=f"https://github.com/login/oauth/authorize?{query}",
        state=state,
        redirect_uri=redirect_uri,
        include_private=bool(payload.include_private),
        scope_requested=scope,
    )


@router.post(
    "/connect/callback",
    response_model=GitHubJobResponse,
    dependencies=[Depends(enforce_rate_limit(max_requests=10, window_seconds=60, prefix="gh_connect_cb"))],
)
def complete_github_repo_connect(
    payload: GitHubConnectCallbackRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    Completes progressive GitHub repo consent:
    1. Consumes signed CSRF state and verifies it belongs to current_user.
    2. Exchanges code server-side and encrypts access token with Fernet.
    3. Saves connection and immediately launches DB-backed repo sync + top-N analysis job.
    """
    client_id, client_secret, configured_redirect = _resolve_github_oauth_config()
    if not client_id or not client_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="GitHub OAuth is not configured on this server.",
        )

    state_claims = verify_and_consume_oauth_state(payload.state, provider="github_connect", db=db)
    if not state_claims:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid, expired, or already-used GitHub connection state.",
        )

    if state_claims.get("user_id") != current_user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="OAuth state does not belong to the authenticated user.",
        )

    redirect_uri = state_claims.get("redirect_uri") or _resolve_safe_github_redirect_uri(
        payload.redirect_uri, configured_redirect
    )

    try:
        with httpx.Client(timeout=12.0) as http_client:
            token_resp = http_client.post(
                "https://github.com/login/oauth/access_token",
                headers={"Accept": "application/json"},
                json={
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "code": payload.code.strip(),
                    "redirect_uri": redirect_uri,
                },
            )
            if token_resp.status_code >= 400:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="GitHub authorization code exchange failed.",
                )
            token_data = token_resp.json()
            gh_access_token = token_data.get("access_token")
            granted_scope = str(token_data.get("scope") or "")
            if not gh_access_token:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail=token_data.get("error_description") or "GitHub code is invalid or expired.",
                )

            gh_headers = {
                "Authorization": f"Bearer {gh_access_token}",
                "Accept": "application/vnd.github+json",
                "User-Agent": "AI-Career-Preparation-Agent",
            }
            user_resp = http_client.get("https://api.github.com/user", headers=gh_headers)
            if user_resp.status_code != 200:
                raise HTTPException(
                    status_code=status.HTTP_401_UNAUTHORIZED,
                    detail="Could not fetch GitHub profile details.",
                )
            gh_user = user_resp.json()
    except HTTPException:
        raise
    except httpx.RequestError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Unable to reach GitHub servers. Please try again.",
        )

    gh_id = str(gh_user.get("id") or "").strip()
    gh_login = str(gh_user.get("login") or current_user.github_username or "").strip()
    if not gh_id or not gh_login:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="GitHub profile missing id/login.")

    granted_scopes = set(re.split(r"[,\s]+", granted_scope.strip())) if granted_scope else set()
    include_private = bool(state_claims.get("include_private", False)) and ("repo" in granted_scopes)
    mode = "all_repos" if include_private else "public_only"

    try:
        encrypted_tok = encrypt_secret(gh_access_token)
    except RuntimeError:
        logger.error("TOKEN_ENCRYPTION_KEY is missing or invalid in production configuration.")
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Server token encryption is not configured securely.",
        )

    now = _utc_now()
    conn = db.query(GitHubConnection).filter(GitHubConnection.user_id == current_user.id).first()
    if not conn:
        conn = GitHubConnection(
            id=f"ghc_{uuid.uuid4().hex[:12]}",
            user_id=current_user.id,
            created_at=now,
        )
        db.add(conn)

    conn.github_user_id = gh_id
    conn.github_username = gh_login
    conn.access_token_encrypted = encrypted_tok
    conn.token_scopes = granted_scope
    conn.connection_mode = mode
    conn.include_private = include_private
    conn.repo_access_granted = True
    conn.revoked_at = None
    conn.sync_status = "idle"
    conn.updated_at = now

    if not current_user.github_id:
        other = db.query(User).filter(User.github_id == gh_id, User.id != current_user.id).first()
        if other:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="This GitHub account is already linked to another user.",
            )
        current_user.github_id = gh_id
    if not current_user.github_username:
        current_user.github_username = gh_login

    db.commit()

    limit = int(state_claims.get("auto_analyze_limit", settings.GITHUB_AUTO_ANALYZE_LIMIT))
    job = enqueue_github_job(
        db=db,
        user_id=current_user.id,
        trigger_source="post_connect",
        auto_analyze_limit=limit,
    )
    github_analysis_worker.notify()
    return _job_to_response(job)


@router.post(
    "/sync-public",
    response_model=GitHubJobResponse,
    dependencies=[Depends(enforce_rate_limit(max_requests=6, window_seconds=60, prefix="gh_sync_public", per_user=True))],
)
def connect_and_sync_public_repos(
    username: Optional[str] = Query(None, max_length=128, description="Optional GitHub username if not already linked"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """
    One-click consent to import & analyze PUBLIC repositories only (zero write scope needed).
    Uses stored encrypted token if already connected, otherwise reads public repos by username.
    """
    import re
    conn = db.query(GitHubConnection).filter(GitHubConnection.user_id == current_user.id).first()
    resolved_username = (username or (conn.github_username if conn else None) or current_user.github_username or "").strip()
    if not resolved_username:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please provide a GitHub username or sign in with GitHub first.",
        )
    if not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?", resolved_username):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid GitHub username format.",
        )
    if conn and conn.access_token_encrypted and conn.include_private and conn.github_username and resolved_username.lower() != conn.github_username.lower():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Disconnect your active private-repo GitHub OAuth connection before syncing a different public username.",
        )

    now = _utc_now()
    if not conn:
        conn = GitHubConnection(
            id=f"ghc_{uuid.uuid4().hex[:12]}",
            user_id=current_user.id,
            github_user_id=current_user.github_id or f"pub_{resolved_username}",
            github_username=resolved_username,
            access_token_encrypted="",
            token_scopes="public_read",
            connection_mode="public_only",
            include_private=False,
            repo_access_granted=True,
            sync_status="idle",
            created_at=now,
            updated_at=now,
        )
        db.add(conn)
    else:
        conn.github_username = resolved_username
        conn.repo_access_granted = True
        if conn.connection_mode == "none":
            conn.connection_mode = "public_only"
        conn.updated_at = now

    if not current_user.github_username:
        current_user.github_username = resolved_username
    db.commit()

    job = enqueue_github_job(
        db=db,
        user_id=current_user.id,
        trigger_source="post_connect",
        auto_analyze_limit=settings.GITHUB_AUTO_ANALYZE_LIMIT,
    )
    github_analysis_worker.notify()
    return _job_to_response(job)


@router.post(
    "/sync",
    response_model=GitHubJobResponse,
    dependencies=[Depends(enforce_rate_limit(max_requests=6, window_seconds=60, prefix="gh_sync", per_user=True))],
)
def trigger_github_sync(
    payload: GitHubSyncRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Re-syncs all accessible repositories and optionally auto-analyzes top-ranked projects."""
    conn = db.query(GitHubConnection).filter(GitHubConnection.user_id == current_user.id).first()
    if not conn or not conn.repo_access_granted:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Please connect your GitHub repositories first.",
        )

    job = enqueue_github_job(
        db=db,
        user_id=current_user.id,
        trigger_source="manual_sync",
        auto_analyze_limit=payload.max_analyze if payload.auto_analyze else 0,
        force_refresh=payload.force_refresh,
    )
    github_analysis_worker.notify()
    return _job_to_response(job)


@router.get("/jobs/{job_id}", response_model=GitHubJobResponse)
def get_github_job_status(
    job_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Retrieves real-time progress of a DB-backed GitHub sync/analysis job."""
    job = db.query(GitHubAnalysisJob).filter(
        GitHubAnalysisJob.id == job_id,
        GitHubAnalysisJob.user_id == current_user.id,
    ).first()
    if not job:
        raise HTTPException(status_code=404, detail="GitHub analysis job not found.")
    return _job_to_response(job)


@router.get("/repos", response_model=List[GitHubRepositorySummary])
def list_github_repositories(
    search: Optional[str] = Query(None, max_length=128),
    language: Optional[str] = Query(None, max_length=64),
    visibility: Optional[str] = Query(None, max_length=16),
    include_forks: bool = Query(True),
    include_archived: bool = Query(True),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Lists all cataloged GitHub repositories for the authenticated candidate."""
    query = db.query(GitHubRepository).filter(GitHubRepository.user_id == current_user.id)
    if not include_forks:
        query = query.filter(GitHubRepository.is_fork == False)  # noqa: E712
    if not include_archived:
        query = query.filter(GitHubRepository.is_archived == False)  # noqa: E712
    if visibility in ("public", "private"):
        query = query.filter(GitHubRepository.visibility == visibility)
    if language:
        query = query.filter(GitHubRepository.primary_language.ilike(language.strip()))
    if search:
        pat = f"%{search.strip()}%"
        query = query.filter(
            (GitHubRepository.name.ilike(pat)) | (GitHubRepository.description.ilike(pat))
        )

    repos = query.order_by(desc(GitHubRepository.priority_rank), desc(GitHubRepository.pushed_at)).all()
    if not repos:
        return []

    repo_ids = [r.id for r in repos]
    analyses = {
        a.repo_id: a
        for a in db.query(GitHubProjectAnalysis).filter(
            GitHubProjectAnalysis.user_id == current_user.id,
            GitHubProjectAnalysis.repo_id.in_(repo_ids),
        ).all()
    }
    q_counts: dict[str, int] = {}
    for row in db.query(GitHubInterviewQuestion.repo_id).filter(
        GitHubInterviewQuestion.user_id == current_user.id,
        GitHubInterviewQuestion.repo_id.in_(repo_ids),
    ).all():
        q_counts[row[0]] = q_counts.get(row[0], 0) + 1

    return [_repo_to_summary(r, analyses.get(r.id), q_counts.get(r.id, 0)) for r in repos]


@router.get("/repos/{repo_id}", response_model=GitHubRepositoryDetailResponse)
def get_github_repository_detail(
    repo_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Returns full analysis report, improvements, resume bullets, and questions for a repository."""
    repo = db.query(GitHubRepository).filter(
        GitHubRepository.id == repo_id,
        GitHubRepository.user_id == current_user.id,
    ).first()
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found.")

    analysis = db.query(GitHubProjectAnalysis).filter(
        GitHubProjectAnalysis.repo_id == repo.id,
        GitHubProjectAnalysis.user_id == current_user.id,
    ).first()
    questions = db.query(GitHubInterviewQuestion).filter(
        GitHubInterviewQuestion.repo_id == repo.id,
        GitHubInterviewQuestion.user_id == current_user.id,
    ).order_by(GitHubInterviewQuestion.created_at.asc()).all()

    return GitHubRepositoryDetailResponse(
        repository=_repo_to_summary(repo, analysis, len(questions)),
        analysis=_analysis_to_response(analysis) if analysis else None,
        questions=[_question_to_item(q, repo.name) for q in questions],
    )


@router.post(
    "/repos/analyze-batch",
    response_model=GitHubJobResponse,
    dependencies=[Depends(enforce_rate_limit(max_requests=6, window_seconds=60, prefix="gh_analyze_batch", per_user=True))],
)
def analyze_repositories_batch(
    payload: GitHubBatchAnalyzeRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Queues up to 10 selected repositories for project-review & question generation."""
    from ...services.ai.usage_guard import check_ai_quota
    check_ai_quota(current_user.id, feature="github_repo_analyze")
    repos = db.query(GitHubRepository).filter(
        GitHubRepository.user_id == current_user.id,
        GitHubRepository.id.in_(payload.repo_ids),
    ).all()
    if not repos:
        raise HTTPException(status_code=404, detail="No matching repositories found.")
    for r in repos:
        r.analysis_status = "queued"
    db.commit()

    job = enqueue_github_job(
        db=db,
        user_id=current_user.id,
        trigger_source="batch",
        repo_ids=[r.id for r in repos],
        auto_analyze_limit=len(repos),
        force_refresh=payload.force,
    )
    github_analysis_worker.notify()
    return _job_to_response(job)


@router.post(
    "/repos/{repo_id}/analyze",
    response_model=GitHubJobResponse,
    dependencies=[Depends(enforce_rate_limit(max_requests=10, window_seconds=60, prefix="gh_analyze_one", per_user=True))],
)
def analyze_repository(
    repo_id: str,
    payload: GitHubAnalyzeRequest = GitHubAnalyzeRequest(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Triggers or re-runs the project-review agent on a single repository."""
    from ...services.ai.usage_guard import check_ai_quota
    check_ai_quota(current_user.id, feature="github_repo_analyze")
    repo = db.query(GitHubRepository).filter(
        GitHubRepository.id == repo_id,
        GitHubRepository.user_id == current_user.id,
    ).first()
    if not repo:
        raise HTTPException(status_code=404, detail="Repository not found.")

    repo.analysis_status = "queued"
    db.commit()

    job = enqueue_github_job(
        db=db,
        user_id=current_user.id,
        trigger_source="single_repo",
        repo_ids=[repo.id],
        auto_analyze_limit=1,
        force_refresh=payload.force,
    )
    github_analysis_worker.notify()
    return _job_to_response(job)


@router.get("/questions", response_model=List[GitHubInterviewQuestionItem])
def list_all_project_questions(
    repo_id: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    difficulty: Optional[str] = Query(None),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Aggregates implementation-grounded interview questions across all analyzed repos."""
    query = db.query(GitHubInterviewQuestion).filter(GitHubInterviewQuestion.user_id == current_user.id)
    if repo_id:
        query = query.filter(GitHubInterviewQuestion.repo_id == repo_id)
    if category:
        query = query.filter(GitHubInterviewQuestion.category.ilike(category.strip()))
    if difficulty:
        query = query.filter(GitHubInterviewQuestion.difficulty.ilike(difficulty.strip()))

    rows = query.order_by(desc(GitHubInterviewQuestion.created_at)).limit(200).all()
    repo_names = {
        r.id: r.name
        for r in db.query(GitHubRepository.id, GitHubRepository.name).filter(
            GitHubRepository.user_id == current_user.id
        ).all()
    }
    return [_question_to_item(q, repo_names.get(q.repo_id)) for q in rows]


@router.delete("/connection")
async def disconnect_github_repos(
    delete_data: bool = Query(False, description="Also delete synced repository catalog, analyses, and questions"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Revokes GitHub repo access, clears stored encrypted token, and optionally purges repo data."""
    conn = db.query(GitHubConnection).filter(GitHubConnection.user_id == current_user.id).first()
    if not conn:
        return {"success": True, "message": "No active GitHub repository connection."}

    client_id, client_secret, _ = _resolve_github_oauth_config()
    if conn.access_token_encrypted and client_id and client_secret:
        try:
            raw_tok = decrypt_secret(conn.access_token_encrypted)
            await revoke_github_oauth_grant(client_id, client_secret, raw_tok)
        except Exception as exc:
            logger.warning("Could not revoke token cleanly: %s", exc)

    if delete_data:
        db.delete(conn)
    else:
        conn.access_token_encrypted = ""
        conn.token_scopes = ""
        conn.repo_access_granted = False
        conn.include_private = False
        conn.connection_mode = "none"
        conn.revoked_at = _utc_now()
        conn.updated_at = _utc_now()

    db.commit()
    return {
        "success": True,
        "deleted_data": delete_data,
        "message": "GitHub repository access revoked successfully.",
    }
