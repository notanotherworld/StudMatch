"""Add is_fake and auto_match_mode to users table

Revision ID: 012_fake_users
Revises: 011_dual_profiles
"""
from alembic import op
import sqlalchemy as sa

revision = "012_fake_users"
down_revision = "011_dual_profiles"
branch_labels = None
depends_on = None


def upgrade() -> None:
    existing_cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("users")}
    for col in [
        sa.Column("is_fake", sa.Boolean(), nullable=False, server_default="false"),
        sa.Column("auto_match_mode", sa.String(length=20), nullable=True, server_default="instant"),
    ]:
        if col.name not in existing_cols:
            op.add_column("users", col)


def downgrade() -> None:
    op.drop_column("users", "auto_match_mode")
    op.drop_column("users", "is_fake")
