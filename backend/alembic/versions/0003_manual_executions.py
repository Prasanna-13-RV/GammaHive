"""Store independently recorded manual executions.

Revision ID: 0003_manual_executions
Revises: 0002_research_runs
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003_manual_executions"
down_revision = "0002_research_runs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "manual_executions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("auth.users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("exchange", sa.String(60), nullable=False),
        sa.Column("instrument", sa.String(80), nullable=False),
        sa.Column("underlying", sa.String(30), nullable=False),
        sa.Column("option_type", sa.String(4), nullable=False),
        sa.Column("side", sa.String(4), nullable=False),
        sa.Column("strike", sa.Numeric(38, 18), nullable=False),
        sa.Column("expiry", sa.DateTime(timezone=True), nullable=False),
        sa.Column("premium", sa.Numeric(38, 18), nullable=False),
        sa.Column("quantity", sa.Numeric(38, 18), nullable=False),
        sa.Column("multiplier", sa.Numeric(38, 18), nullable=False),
        sa.Column("fees", sa.Numeric(38, 18), nullable=False),
        sa.Column("quote_currency", sa.String(20), nullable=False),
        sa.Column("fee_currency", sa.String(20), nullable=False),
        sa.Column("executed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_manual_executions_user_id", "manual_executions", ["user_id"])
    op.execute("ALTER TABLE public.manual_executions ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_index("ix_manual_executions_user_id", table_name="manual_executions")
    op.drop_table("manual_executions")
