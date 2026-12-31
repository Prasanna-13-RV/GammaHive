"""Persist user-owned research runs.

Revision ID: 0002_research_runs
Revises: 0001_user_profiles
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002_research_runs"
down_revision = "0001_user_profiles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "research_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id", postgresql.UUID(as_uuid=True),
            sa.ForeignKey("auth.users.id", ondelete="CASCADE"), nullable=False,
        ),
        sa.Column("instrument", sa.String(40), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("result", postgresql.JSONB, nullable=False),
    )
    op.create_index("ix_research_runs_user_id", "research_runs", ["user_id"])
    op.execute("ALTER TABLE public.research_runs ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_index("ix_research_runs_user_id", table_name="research_runs")
    op.drop_table("research_runs")
