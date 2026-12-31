"""Each trading run (paper or real) keeps its own paper account, so many runs can coexist.

Revision ID: 0009_run_paper_accounts
Revises: 0008_live_orders
"""
import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0009_run_paper_accounts"
down_revision = "0008_live_orders"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("trading_sessions", sa.Column("paper_state", postgresql.JSONB(), nullable=True))


def downgrade() -> None:
    op.drop_column("trading_sessions", "paper_state")
