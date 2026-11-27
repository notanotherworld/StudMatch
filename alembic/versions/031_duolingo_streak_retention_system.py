"""Add Duolingo streak retention system columns to users table

Revision ID: 031_duolingo_streak_retention_system
Revises: 030_economy_onboarding_unique_idx
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "031_duolingo_streak_retention_system"
down_revision = "030_economy_onboarding_unique_idx"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    is_pg = conn.dialect.name == "postgresql"

    if is_pg:
        op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS today_swipes_count INT DEFAULT 0;")
        op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS last_activity_date TIMESTAMP WITH TIME ZONE;")
        op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS streak_broken_at TIMESTAMP WITH TIME ZONE;")
        op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS streak_repair_available BOOLEAN DEFAULT FALSE;")
        op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS streak_milestones_claimed INT[];")
    else:
        try:
            op.execute("ALTER TABLE users ADD COLUMN today_swipes_count INTEGER DEFAULT 0;")
        except Exception:
            pass
        try:
            op.execute("ALTER TABLE users ADD COLUMN last_activity_date TIMESTAMP;")
        except Exception:
            pass
        try:
            op.execute("ALTER TABLE users ADD COLUMN streak_broken_at TIMESTAMP;")
        except Exception:
            pass
        try:
            op.execute("ALTER TABLE users ADD COLUMN streak_repair_available BOOLEAN DEFAULT 0;")
        except Exception:
            pass
        try:
            op.execute("ALTER TABLE users ADD COLUMN streak_milestones_claimed TEXT;")
        except Exception:
            pass


def downgrade() -> None:
    conn = op.get_bind()
    is_pg = conn.dialect.name == "postgresql"

    if is_pg:
        op.execute("ALTER TABLE users DROP COLUMN IF EXISTS streak_milestones_claimed;")
        op.execute("ALTER TABLE users DROP COLUMN IF EXISTS streak_repair_available;")
        op.execute("ALTER TABLE users DROP COLUMN IF EXISTS streak_broken_at;")
        op.execute("ALTER TABLE users DROP COLUMN IF EXISTS last_activity_date;")
        op.execute("ALTER TABLE users DROP COLUMN IF EXISTS today_swipes_count;")
    else:
        pass
