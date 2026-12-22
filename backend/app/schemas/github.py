"""
Pydantic Schemas for GitHub Repository Ingestion & Project Review Agent
AI Career Preparation Agent
"""

from typing import Optional, List, Dict, Any
from datetime import datetime
from pydantic import BaseModel, Field, ConfigDict


class GitHubConnectStartRequest(BaseModel):
    include_private: bool = Field(
        default=False,
        description="False (default): read-only public repos. True: optional full repo scope for private repos."
    )
    redirect_uri: Optional[str] = Field(None, max_length=512)
    redirect_to: Optional[str] = Field("/projects", max_length=256)
    auto_analyze_limit: Optional[int] = Field(default=5, ge=0, le=20)


class GitHubConnectStartResponse(BaseModel):
    authorize_url: str
    state: str
    redirect_uri: str
    include_private: bool
    scope_requested: str


class GitHubConnectCallbackRequest(BaseModel):
    code: str = Field(..., min_length=4, max_length=512)
    state: str = Field(..., min_length=10, max_length=2048)
    redirect_uri: Optional[str] = Field(None, max_length=512)


class GitHubSyncRequest(BaseModel):
    auto_analyze: bool = Field(default=True)
    max_analyze: int = Field(default=5, ge=0, le=20)
    include_forks: bool = Field(default=False)
    include_archived: bool = Field(default=False)
    force_refresh: bool = Field(default=False)


class GitHubAnalyzeRequest(BaseModel):
    force: bool = Field(default=False)


class GitHubBatchAnalyzeRequest(BaseModel):
    repo_ids: List[str] = Field(..., min_length=1, max_length=10)
    force: bool = Field(default=False)


class GitHubJobResponse(BaseModel):
    id: str
    status: str
    trigger_source: str
    total_repos: int
    processed_repos: int
    succeeded_repos: int
    failed_repos: int
    skipped_repos: int
    current_repo: Optional[str] = None
    current_stage: Optional[str] = None
    error_summary: Optional[str] = None
    progress_percent: int = 0
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class GitHubConnectionStatusResponse(BaseModel):
    oauth_configured: bool = False
    is_github_login: bool = False
    github_username: Optional[str] = None
    connected: bool = False
    repo_access_granted: bool = False
    connection_mode: str = "none"  # none | public_only | all_repos
    include_private: bool = False
    needs_repo_consent: bool = False
    sync_status: str = "idle"
    last_synced_at: Optional[datetime] = None
    total_repos: int = 0
    analyzed_repos: int = 0
    pending_repos: int = 0
    total_questions: int = 0
    avg_health_score: Optional[float] = None
    active_job: Optional[GitHubJobResponse] = None


class GitHubImprovementItem(BaseModel):
    category: str
    severity: str  # high | medium | low
    title: str
    evidence_file: Optional[str] = None
    issue: str
    recommendation: str
    effort: str = "medium"  # low | medium | high
    impact: str = "medium"  # low | medium | high


class GitHubHealthBreakdownItem(BaseModel):
    label: str
    score: int
    max: int
    percentage: int
    status: str


class GitHubInterviewQuestionItem(BaseModel):
    id: str
    repo_id: str
    repo_name: Optional[str] = None
    question_text: str
    category: str
    difficulty: str
    target_role_tag: Optional[str] = None
    evidence_file: Optional[str] = None
    evidence_detail: Optional[str] = None
    why_asked: Optional[str] = None
    expected_points: List[str] = Field(default_factory=list)
    follow_up_hint: Optional[str] = None
    generation_source: str = "local_knowledge_base"
    used_external_api: bool = False
    created_at: Optional[datetime] = None


class GitHubProjectAnalysisResponse(BaseModel):
    id: str
    repo_id: str
    commit_sha: Optional[str] = None
    project_summary: str
    architecture_overview: str
    tech_stack: List[str] = Field(default_factory=list)
    files_inspected: List[str] = Field(default_factory=list)
    health_score: int = 0
    readiness_breakdown: List[GitHubHealthBreakdownItem] = Field(default_factory=list)
    deterministic_findings: List[Dict[str, Any]] = Field(default_factory=list)
    improvements: List[GitHubImprovementItem] = Field(default_factory=list)
    resume_bullets: List[str] = Field(default_factory=list)
    generation_source: str = "local_knowledge_base"
    used_external_api: bool = False
    is_local_fallback: bool = True
    provider_name: str = "local-deterministic-analyzer"
    provider_label: str = "Local Deterministic Inspector & Knowledge Base"
    generation_notice: Optional[str] = None
    updated_at: Optional[datetime] = None


class GitHubRepositorySummary(BaseModel):
    id: str
    github_repo_id: str
    owner: str
    name: str
    full_name: str
    html_url: str
    description: Optional[str] = ""
    default_branch: str
    visibility: str
    is_fork: bool
    is_archived: bool
    is_empty: bool
    primary_language: Optional[str] = ""
    languages: Dict[str, Any] = Field(default_factory=dict)
    topics: List[str] = Field(default_factory=list)
    stars_count: int = 0
    forks_count: int = 0
    open_issues_count: int = 0
    size_kb: int = 0
    pushed_at: Optional[datetime] = None
    priority_rank: float = 0.0
    analysis_status: str = "pending"
    last_error: Optional[str] = None
    last_analyzed_at: Optional[datetime] = None
    health_score: Optional[int] = None
    improvements_count: int = 0
    questions_count: int = 0
    used_external_api: Optional[bool] = None
    generation_source: Optional[str] = None
    generation_notice: Optional[str] = None


class GitHubRepositoryDetailResponse(BaseModel):
    repository: GitHubRepositorySummary
    analysis: Optional[GitHubProjectAnalysisResponse] = None
    questions: List[GitHubInterviewQuestionItem] = Field(default_factory=list)
