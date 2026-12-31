"""Store each user's paper-trading account.

Revision ID: 0006_paper_trading
Revises: 0005_proposals_risk
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0006_paper_trading"
down_revision = "0005_proposals_risk"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "paper_accounts",
        sa.Column("user_id", postgresql.UUID(as_uuid=True),
                  sa.ForeignKey("auth.users.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("state", postgresql.JSONB(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.execute("ALTER TABLE public.paper_accounts ENABLE ROW LEVEL SECURITY")


def downgrade() -> None:
    op.drop_table("paper_accounts")
