"""AI team: agent files, setting proposals, trading sessions and their event feed.

Revision ID: 0007_ai_team
Revises: 0006_paper_trading
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007_ai_team"
down_revision = "0006_paper_trading"
branch_labels = None
depends_on = None
USERS = "auth.users.id"


def upgrade() -> None:
    op.create_table(
        "agent_files",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(USERS, ondelete="CASCADE"), primary_key=True),
        sa.Column("agent_id", sa.String(32), primary_key=True),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "agent_proposals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(USERS, ondelete="CASCADE"), nullable=False),
        sa.Column("agent_id", sa.String(32), nullable=False),
        sa.Column("param", sa.String(40), nullable=False),
        sa.Column("old_value", sa.Numeric(18, 6)),
        sa.Column("new_value", sa.Numeric(18, 6), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_agent_proposals_user_id", "agent_proposals", ["user_id"])
    op.create_table(
        "trading_sessions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey(USERS, ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("config", postgresql.JSONB(), nullable=False),
        sa.Column("usage", postgresql.JSONB(), nullable=False),
        sa.Column("cycles", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_cycle_at", sa.DateTime(timezone=True)),
        sa.Column("next_cycle_at", sa.DateTime(timezone=True)),
        sa.Column("note", sa.String(300)),
    )
    op.create_index("ix_trading_sessions_user_id", "trading_sessions", ["user_id"])
    op.create_table(
        "session_events",
        sa.Column("id", sa.BigInteger(), primary_key=True, autoincrement=True),
        sa.Column("session_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("trading_sessions.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("kind", sa.String(24), nullable=False),
        sa.Column("agent", sa.String(32)),
        sa.Column("text", sa.String(1200), nullable=False),
        sa.Column("data", postgresql.JSONB()),
    )
    op.create_index("ix_session_events_session_id", "session_events", ["session_id"])
    for table in ("agent_files", "agent_proposals", "trading_sessions", "session_events"):
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    for table in ("session_events", "trading_sessions", "agent_proposals", "agent_files"):
        op.drop_table(table)
