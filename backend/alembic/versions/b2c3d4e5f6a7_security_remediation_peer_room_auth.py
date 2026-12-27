"""security_remediation_peer_room_auth

Revision ID: b2c3d4e5f6a7
Revises: a1b2c3d4e5f6
Create Date: 2026-12-26 19:22:00.000000

Adds peer_room_sessions ownership, hashed room access token, and expiration columns
plus missing indexes in an idempotent, PostgreSQL- and SQLite-compatible migration.
Note: On fresh empty databases, schema creation is performed by app startup (create_all + stamp)
before subsequent Alembic revisions run.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "b2c3d4e5f6a7"
down_revision: Union[str, Sequence[str], None] = "a1b2c3d4e5f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _has_column(conn, table: str, column: str) -> bool:
    insp = sa.inspect(conn)
    if not insp.has_table(table):
        return False
    return any(col["name"] == column for col in insp.get_columns(table))


def _has_index(conn, table: str, index_name: str) -> bool:
    insp = sa.inspect(conn)
    if not insp.has_table(table):
        return False
    return any(idx.get("name") == index_name for idx in insp.get_indexes(table))


def upgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)

    if insp.has_table("reminder_logs") and _has_index(conn, "reminder_logs", "uq_reminder_logs_user_date"):
        op.drop_index("uq_reminder_logs_user_date", table_name="reminder_logs")
    if insp.has_table("peer_room_sessions"):
        with op.batch_alter_table("peer_room_sessions", schema=None) as batch_op:
            if not _has_column(conn, "peer_room_sessions", "owner_id"):
                batch_op.add_column(sa.Column("owner_id", sa.String(length=64), nullable=True))
            if not _has_column(conn, "peer_room_sessions", "access_token_hash"):
                batch_op.add_column(sa.Column("access_token_hash", sa.String(length=64), nullable=True))
            if not _has_column(conn, "peer_room_sessions", "expires_at"):
                batch_op.add_column(sa.Column("expires_at", sa.DateTime(), nullable=True))

        if not _has_index(conn, "peer_room_sessions", "ix_peer_room_sessions_owner_id"):
            op.create_index("ix_peer_room_sessions_owner_id", "peer_room_sessions", ["owner_id"])
        if not _has_index(conn, "peer_room_sessions", "ix_peer_room_sessions_access_token_hash"):
            op.create_index("ix_peer_room_sessions_access_token_hash", "peer_room_sessions", ["access_token_hash"])
        if not _has_index(conn, "peer_room_sessions", "ix_peer_room_sessions_expires_at"):
            op.create_index("ix_peer_room_sessions_expires_at", "peer_room_sessions", ["expires_at"])

    # Ensure reminder_logs unique constraint index exists
    if insp.has_table("reminder_logs") and not _has_index(conn, "reminder_logs", "uq_reminder_logs_user_date"):
        op.create_index("uq_reminder_logs_user_date", "reminder_logs", ["user_id", "reminder_date"], unique=True)


def downgrade() -> None:
    conn = op.get_bind()
    insp = sa.inspect(conn)
    if insp.has_table("reminder_logs") and _has_index(conn, "reminder_logs", "uq_reminder_logs_user_date"):
        op.drop_index("uq_reminder_logs_user_date", table_name="reminder_logs")
    if insp.has_table("peer_room_sessions"):
        for idx_name in (
            "ix_peer_room_sessions_expires_at",
            "ix_peer_room_sessions_access_token_hash",
            "ix_peer_room_sessions_owner_id",
        ):
            if _has_index(conn, "peer_room_sessions", idx_name):
                op.drop_index(idx_name, table_name="peer_room_sessions")
        with op.batch_alter_table("peer_room_sessions", schema=None) as batch_op:
            for col_name in ("expires_at", "access_token_hash", "owner_id"):
                if _has_column(conn, "peer_room_sessions", col_name):
                    batch_op.drop_column(col_name)
