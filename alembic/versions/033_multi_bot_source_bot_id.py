"""Multi-bot support: add users.source_bot_id

Revision ID: 033_multi_bot_source_bot_id
Revises: 032_audit_remediation
"""
from alembic import op

revision = "033_multi_bot_source_bot_id"
down_revision = "032_audit_remediation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    is_pg = conn.dialect.name == "postgresql"

    if is_pg:
        op.execute("ALTER TABLE users ADD COLUMN IF NOT EXISTS source_bot_id BIGINT;")
        op.execute("CREATE INDEX IF NOT EXISTS idx_users_source_bot_id ON users (source_bot_id);")
    else:
        cols = [row[1] for row in conn.exec_driver_sql("PRAGMA table_info('users')").fetchall()]
        if "source_bot_id" not in cols:
            op.execute("ALTER TABLE users ADD COLUMN source_bot_id BIGINT;")
        op.execute("CREATE INDEX IF NOT EXISTS idx_users_source_bot_id ON users (source_bot_id);")


def downgrade() -> None:
    conn = op.get_bind()
    is_pg = conn.dialect.name == "postgresql"

    if is_pg:
        op.execute("DROP INDEX IF EXISTS idx_users_source_bot_id;")
        op.execute("ALTER TABLE users DROP COLUMN IF EXISTS source_bot_id;")
    else:
        op.execute("DROP INDEX IF EXISTS idx_users_source_bot_id;")
