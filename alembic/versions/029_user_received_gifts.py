"""Add user received gifts table and fortune wheel fields

Revision ID: 029_user_received_gifts
Revises: 028_projects_swipes_unique_constraint
"""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "029_user_received_gifts"
down_revision = "028_projects_swipes_unique_constraint"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    is_pg = conn.dialect.name == "postgresql"

    # 1. Fortune wheel columns
    if is_pg:
        op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS last_fortune_spin_at TIMESTAMP WITH TIME ZONE;")
        op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS fortune_spins_count INT DEFAULT 0;")
        op.execute("""
            CREATE TABLE IF NOT EXISTS user_received_gifts (
                id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
                sender_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
                recipient_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                gift_code VARCHAR(50) NOT NULL,
                gift_title VARCHAR(100) NOT NULL,
                gift_icon VARCHAR(20) NOT NULL,
                message VARCHAR(200),
                is_anonymous BOOLEAN DEFAULT FALSE,
                is_pinned BOOLEAN DEFAULT FALSE,
                created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
            );
        """)
        op.execute("CREATE INDEX IF NOT EXISTS idx_gifts_recipient_created ON user_received_gifts (recipient_id, created_at);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_gifts_sender_created ON user_received_gifts (sender_id, created_at);")
    else:
        # SQLite
        try:
            op.execute("ALTER TABLE users ADD COLUMN last_fortune_spin_at TIMESTAMP;")
        except Exception:
            pass
        try:
            op.execute("ALTER TABLE users ADD COLUMN fortune_spins_count INTEGER DEFAULT 0;")
        except Exception:
            pass
        try:
            op.execute("""
                CREATE TABLE IF NOT EXISTS user_received_gifts (
                    id TEXT PRIMARY KEY,
                    sender_id INTEGER REFERENCES users(id) ON DELETE SET NULL,
                    recipient_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    gift_code VARCHAR(50) NOT NULL,
                    gift_title VARCHAR(100) NOT NULL,
                    gift_icon VARCHAR(20) NOT NULL,
                    message VARCHAR(200),
                    is_anonymous BOOLEAN DEFAULT 0,
                    is_pinned BOOLEAN DEFAULT 0,
                    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
            op.execute("CREATE INDEX IF NOT EXISTS idx_gifts_recipient_created ON user_received_gifts (recipient_id, created_at);")
            op.execute("CREATE INDEX IF NOT EXISTS idx_gifts_sender_created ON user_received_gifts (sender_id, created_at);")
        except Exception:
            pass


def downgrade() -> None:
    conn = op.get_bind()
    is_pg = conn.dialect.name == "postgresql"
    if is_pg:
        op.execute("DROP TABLE IF EXISTS user_received_gifts CASCADE;")
        op.execute("ALTER TABLE users DROP COLUMN IF EXISTS fortune_spins_count;")
        op.execute("ALTER TABLE users DROP COLUMN IF EXISTS last_fortune_spin_at;")
    else:
        try:
            op.execute("DROP TABLE IF EXISTS user_received_gifts;")
        except Exception:
            pass
