"""Store per-user live order limits.

Revision ID: 0010_live_limits
Revises: 0009_run_paper_accounts
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0010_live_limits"
down_revision = "0009_run_paper_accounts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "live_limits",
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("auth.users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("max_margin_usdt", sa.Numeric(20, 6), nullable=False),
        sa.Column("max_leverage", sa.Numeric(8, 2), nullable=False),
        sa.CheckConstraint("max_margin_usdt > 0 AND max_leverage >= 1 AND max_leverage <= 20", name="ck_live_limits_values"),
    )
    op.execute("ALTER TABLE public.live_limits ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_table("live_limits")
