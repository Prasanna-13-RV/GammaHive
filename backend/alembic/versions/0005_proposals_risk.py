"""Store user risk settings and proposal drafts.

Revision ID: 0005_proposals_risk
Revises: 0004_strategy_registry
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0005_proposals_risk"
down_revision = "0004_strategy_registry"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "risk_settings",
        sa.Column("user_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("auth.users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("limits", postgresql.JSONB(), nullable=False),
        sa.Column("paused", sa.Boolean(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "trade_proposals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("auth.users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("details", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(32), nullable=False),
        sa.Column("last_assessment", postgresql.JSONB(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('DRAFT', 'USER_CANCELLED')", name="ck_trade_proposals_status"),
    )
    op.create_index("ix_trade_proposals_user_id", "trade_proposals", ["user_id"])
    op.execute("ALTER TABLE public.risk_settings ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.trade_proposals ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_index("ix_trade_proposals_user_id", table_name="trade_proposals")
    op.drop_table("trade_proposals")
    op.drop_table("risk_settings")
