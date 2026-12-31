"""Create application user profiles.

Revision ID: 0001_user_profiles
Revises:
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0001_user_profiles"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_profiles",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("auth.users.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.execute("ALTER TABLE public.user_profiles ENABLE ROW LEVEL SECURITY")
    op.execute(
        "CREATE POLICY user_profiles_select_own ON public.user_profiles "
        "FOR SELECT TO authenticated USING (auth.uid() = id)"
    )
    op.execute(
        "CREATE POLICY user_profiles_insert_own ON public.user_profiles "
        "FOR INSERT TO authenticated WITH CHECK (auth.uid() = id)"
    )
    op.execute("GRANT SELECT, INSERT ON public.user_profiles TO authenticated")


def downgrade() -> None:
    op.execute("DROP POLICY IF EXISTS user_profiles_insert_own ON public.user_profiles")
    op.execute("DROP POLICY IF EXISTS user_profiles_select_own ON public.user_profiles")
    op.drop_table("user_profiles")
