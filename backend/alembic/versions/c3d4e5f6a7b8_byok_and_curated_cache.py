"""byok_and_curated_cache

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-12-28 16:10:00.000000

Adds:
- user_ai_keys (Fernet-encrypted BYOK provider keys per user; masked hints only)
- curated_content_cache (DB-backed reusable cache for verified external LLM outputs)
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, Sequence[str], None] = "b2c3d4e5f6a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)

    if not insp.has_table("user_ai_keys"):
        op.create_table(
            "user_ai_keys",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("user_id", sa.String(length=64), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("provider", sa.String(length=32), nullable=False),
            sa.Column("encrypted_api_key", sa.Text(), nullable=False),
            sa.Column("key_hint", sa.String(length=16), nullable=False, server_default=""),
            sa.Column("model_override", sa.String(length=128), nullable=True),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("user_id", "provider", name="uq_user_ai_keys_user_provider"),
        )
        op.create_index("ix_user_ai_keys_id", "user_ai_keys", ["id"])
        op.create_index("ix_user_ai_keys_user_id", "user_ai_keys", ["user_id"])

    if not insp.has_table("curated_content_cache"):
        op.create_table(
            "curated_content_cache",
            sa.Column("id", sa.String(length=64), primary_key=True),
            sa.Column("cache_key", sa.String(length=255), nullable=False),
            sa.Column("content_type", sa.String(length=32), nullable=False),
            sa.Column("topic", sa.String(length=128), nullable=False, server_default=""),
            sa.Column("target_role", sa.String(length=128), nullable=False, server_default=""),
            sa.Column("difficulty", sa.String(length=32), nullable=False, server_default=""),
            sa.Column("payload_json", sa.Text(), nullable=False),
            sa.Column("source_provider", sa.String(length=128), nullable=False, server_default=""),
            sa.Column("hit_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("created_at", sa.DateTime(), nullable=False),
            sa.Column("updated_at", sa.DateTime(), nullable=False),
            sa.UniqueConstraint("cache_key", name="uq_curated_content_cache_key"),
        )
        op.create_index("ix_curated_content_cache_id", "curated_content_cache", ["id"])
        op.create_index("ix_curated_content_cache_cache_key", "curated_content_cache", ["cache_key"], unique=True)
        op.create_index("ix_curated_content_cache_content_type", "curated_content_cache", ["content_type"])


def downgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if insp.has_table("curated_content_cache"):
        op.drop_table("curated_content_cache")
    if insp.has_table("user_ai_keys"):
        op.drop_table("user_ai_keys")
