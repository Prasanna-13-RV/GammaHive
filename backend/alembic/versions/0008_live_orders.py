"""Order tickets for approved real-money futures orders.

Revision ID: 0008_live_orders
Revises: 0007_ai_team
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008_live_orders"
down_revision = "0007_ai_team"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "live_orders",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("auth.users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("ticket", postgresql.JSONB(), nullable=False),
        sa.Column("result", postgresql.JSONB()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("decided_at", sa.DateTime(timezone=True)),
    )
    op.create_index("ix_live_orders_user_id", "live_orders", ["user_id"])
    op.execute("ALTER TABLE public.live_orders ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_table("live_orders")
