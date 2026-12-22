"""ats_recalc_provenance_and_github_projects

Revision ID: a1b2c3d4e5f6
Revises: 5ee644e96ecf
Create Date: 2026-12-22 19:28:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "a1b2c3d4e5f6"
down_revision: Union[str, Sequence[str], None] = "5ee644e96ecf"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(conn, table: str, column: str) -> bool:
    insp = sa.inspect(conn)
    if not insp.has_table(table):
        return False
    return any(col["name"] == column for col in insp.get_columns(table))


def upgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)

    # 1. ResumeAnalysis provenance & recalculation columns
    if insp.has_table("resume_analyses"):
        new_ra_cols = [
            ("impact_metrics_count", sa.Column("impact_metrics_count", sa.Integer(), nullable=True)),
            ("used_custom_jd", sa.Column("used_custom_jd", sa.Boolean(), nullable=True, server_default=sa.text("0"))),
            ("is_role_aligned", sa.Column("is_role_aligned", sa.Boolean(), nullable=True, server_default=sa.text("1"))),
            ("score_basis", sa.Column("score_basis", sa.Text(), nullable=True)),
            ("recalculated_from_role", sa.Column("recalculated_from_role", sa.String(length=64), nullable=True)),
            ("generation_source", sa.Column("generation_source", sa.String(length=64), nullable=True, server_default=sa.text("'local_knowledge_base'"))),
            ("used_external_api", sa.Column("used_external_api", sa.Boolean(), nullable=True, server_default=sa.text("0"))),
            ("is_local_fallback", sa.Column("is_local_fallback", sa.Boolean(), nullable=True, server_default=sa.text("1"))),
            ("provider_name", sa.Column("provider_name", sa.String(length=128), nullable=True, server_default=sa.text("'local-deterministic-rubric'"))),
            ("provider_label", sa.Column("provider_label", sa.String(length=128), nullable=True, server_default=sa.text("'Local Deterministic Rubric & Knowledge Base'"))),
            ("generation_notice", sa.Column("generation_notice", sa.Text(), nullable=True)),
        ]
        with op.batch_alter_table("resume_analyses", schema=None) as batch_op:
            for col_name, col in new_ra_cols:
                if not _has_column(conn, "resume_analyses", col_name):
                    batch_op.add_column(col)

    # 2. Optional linked GitHub repo on interviews
    if insp.has_table("interviews") and not _has_column(conn, "interviews", "github_repo_id"):
        with op.batch_alter_table("interviews", schema=None) as batch_op:
            batch_op.add_column(sa.Column("github_repo_id", sa.String(length=64), nullable=True))

    # 3. GitHub connection, repository catalog, jobs, analyses, and interview questions
    if not insp.has_table("github_connections"):
        op.create_table(
            "github_connections",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("user_id", sa.String(length=64), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, unique=True),
            sa.Column("github_user_id", sa.String(length=64), nullable=False),
            sa.Column("github_username", sa.String(length=128), nullable=False),
            sa.Column("access_token_encrypted", sa.Text(), nullable=False),
            sa.Column("token_scopes", sa.String(length=256), nullable=False),
            sa.Column("connection_mode", sa.String(length=32), nullable=False),
            sa.Column("repo_access_granted", sa.Boolean(), nullable=False),
            sa.Column("include_private", sa.Boolean(), nullable=False),
            sa.Column("sync_status", sa.String(length=32), nullable=False),
            sa.Column("last_synced_at", sa.DateTime(), nullable=True),
            sa.Column("revoked_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_github_connections_user_id", "github_connections", ["user_id"])

    if not insp.has_table("github_repositories"):
        op.create_table(
            "github_repositories",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("user_id", sa.String(length=64), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("connection_id", sa.String(length=64), sa.ForeignKey("github_connections.id", ondelete="CASCADE"), nullable=False),
            sa.Column("github_repo_id", sa.String(length=64), nullable=False),
            sa.Column("owner", sa.String(length=128), nullable=False),
            sa.Column("name", sa.String(length=256), nullable=False),
            sa.Column("full_name", sa.String(length=384), nullable=False),
            sa.Column("html_url", sa.String(length=512), nullable=False),
            sa.Column("description", sa.Text(), nullable=True),
            sa.Column("default_branch", sa.String(length=128), nullable=False),
            sa.Column("visibility", sa.String(length=16), nullable=False),
            sa.Column("is_fork", sa.Boolean(), nullable=False),
            sa.Column("is_archived", sa.Boolean(), nullable=False),
            sa.Column("is_empty", sa.Boolean(), nullable=False),
            sa.Column("primary_language", sa.String(length=64), nullable=True),
            sa.Column("languages_json", sa.Text(), nullable=False),
            sa.Column("topics_json", sa.Text(), nullable=False),
            sa.Column("stars_count", sa.Integer(), nullable=False),
            sa.Column("forks_count", sa.Integer(), nullable=False),
            sa.Column("open_issues_count", sa.Integer(), nullable=False),
            sa.Column("size_kb", sa.Integer(), nullable=False),
            sa.Column("pushed_at", sa.DateTime(), nullable=True),
            sa.Column("etag", sa.String(length=256), nullable=True),
            sa.Column("selected_for_analysis", sa.Boolean(), nullable=False),
            sa.Column("priority_rank", sa.Float(), nullable=False),
            sa.Column("last_ingested_sha", sa.String(length=64), nullable=True),
            sa.Column("analysis_status", sa.String(length=32), nullable=False),
            sa.Column("last_error", sa.Text(), nullable=True),
            sa.Column("last_analyzed_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("user_id", "github_repo_id", name="uq_github_repos_user_repo"),
        )
        op.create_index("ix_github_repositories_user_id", "github_repositories", ["user_id"])

    if not insp.has_table("github_analysis_jobs"):
        op.create_table(
            "github_analysis_jobs",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("user_id", sa.String(length=64), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("status", sa.String(length=32), nullable=False),
            sa.Column("trigger_source", sa.String(length=32), nullable=False),
            sa.Column("repo_ids_json", sa.Text(), nullable=False),
            sa.Column("auto_analyze_limit", sa.Integer(), nullable=False),
            sa.Column("force_refresh", sa.Boolean(), nullable=False),
            sa.Column("total_repos", sa.Integer(), nullable=False),
            sa.Column("processed_repos", sa.Integer(), nullable=False),
            sa.Column("succeeded_repos", sa.Integer(), nullable=False),
            sa.Column("failed_repos", sa.Integer(), nullable=False),
            sa.Column("skipped_repos", sa.Integer(), nullable=False),
            sa.Column("current_repo", sa.String(length=384), nullable=True),
            sa.Column("current_stage", sa.String(length=128), nullable=True),
            sa.Column("error_summary", sa.Text(), nullable=True),
            sa.Column("started_at", sa.DateTime(), nullable=True),
            sa.Column("completed_at", sa.DateTime(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_github_analysis_jobs_user_id", "github_analysis_jobs", ["user_id"])

    if not insp.has_table("github_project_analyses"):
        op.create_table(
            "github_project_analyses",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("user_id", sa.String(length=64), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("repo_id", sa.String(length=64), sa.ForeignKey("github_repositories.id", ondelete="CASCADE"), nullable=False, unique=True),
            sa.Column("commit_sha", sa.String(length=64), nullable=True),
            sa.Column("project_summary", sa.Text(), nullable=False),
            sa.Column("architecture_overview", sa.Text(), nullable=False),
            sa.Column("tech_stack_json", sa.Text(), nullable=False),
            sa.Column("files_inspected_json", sa.Text(), nullable=False),
            sa.Column("health_score", sa.Integer(), nullable=False),
            sa.Column("readiness_breakdown_json", sa.Text(), nullable=False),
            sa.Column("deterministic_findings_json", sa.Text(), nullable=False),
            sa.Column("improvements_json", sa.Text(), nullable=False),
            sa.Column("resume_bullets_json", sa.Text(), nullable=False),
            sa.Column("generation_source", sa.String(length=64), nullable=False),
            sa.Column("used_external_api", sa.Boolean(), nullable=False),
            sa.Column("is_local_fallback", sa.Boolean(), nullable=False),
            sa.Column("provider_name", sa.String(length=128), nullable=False),
            sa.Column("provider_label", sa.String(length=128), nullable=False),
            sa.Column("generation_notice", sa.Text(), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_github_project_analyses_user_id", "github_project_analyses", ["user_id"])

    if not insp.has_table("github_interview_questions"):
        op.create_table(
            "github_interview_questions",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("user_id", sa.String(length=64), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("repo_id", sa.String(length=64), sa.ForeignKey("github_repositories.id", ondelete="CASCADE"), nullable=False),
            sa.Column("analysis_id", sa.String(length=64), sa.ForeignKey("github_project_analyses.id", ondelete="CASCADE"), nullable=False),
            sa.Column("question_text", sa.Text(), nullable=False),
            sa.Column("category", sa.String(length=64), nullable=False),
            sa.Column("difficulty", sa.String(length=32), nullable=False),
            sa.Column("target_role_tag", sa.String(length=64), nullable=True),
            sa.Column("evidence_file", sa.String(length=512), nullable=True),
            sa.Column("evidence_detail", sa.Text(), nullable=True),
            sa.Column("why_asked", sa.Text(), nullable=True),
            sa.Column("expected_points_json", sa.Text(), nullable=False),
            sa.Column("follow_up_hint", sa.Text(), nullable=True),
            sa.Column("generation_source", sa.String(length=64), nullable=False),
            sa.Column("used_external_api", sa.Boolean(), nullable=False),
            sa.Column("created_at", sa.DateTime(), nullable=False),
        )
        op.create_index("ix_github_interview_questions_user_id", "github_interview_questions", ["user_id"])


def downgrade() -> None:
    op.drop_table("github_interview_questions")
    op.drop_table("github_project_analyses")
    op.drop_table("github_analysis_jobs")
    op.drop_table("github_repositories")
    op.drop_table("github_connections")
    with op.batch_alter_table("interviews", schema=None) as batch_op:
        batch_op.drop_column("github_repo_id")
    with op.batch_alter_table("resume_analyses", schema=None) as batch_op:
        for col_name in (
            "generation_notice",
            "provider_label",
            "provider_name",
            "is_local_fallback",
            "used_external_api",
            "generation_source",
            "recalculated_from_role",
            "score_basis",
            "is_role_aligned",
            "used_custom_jd",
            "impact_metrics_count",
        ):
            batch_op.drop_column(col_name)
