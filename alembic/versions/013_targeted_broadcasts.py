"""Add targeting and scheduling fields to broadcast_logs table

Revision ID: 013_targeted_broadcasts
Revises: 012_fake_users
"""
from alembic import op
import sqlalchemy as sa

revision = "013_targeted_broadcasts"
down_revision = "012_fake_users"
branch_labels = None
depends_on = None


def upgrade() -> None:
    existing_cols = {c["name"] for c in sa.inspect(op.get_bind()).get_columns("broadcast_logs")}
    for col in [
        sa.Column("target_filters", sa.Text(), nullable=True),
        sa.Column("photo_url", sa.String(length=300), nullable=True),
        sa.Column("button_text", sa.String(length=100), nullable=True),
        sa.Column("button_url", sa.String(length=500), nullable=True),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=20), nullable=False, server_default="completed"),
    ]:
        if col.name not in existing_cols:
            op.add_column("broadcast_logs", col)


def downgrade() -> None:
    op.drop_column("broadcast_logs", "status")
    op.drop_column("broadcast_logs", "scheduled_at")
    op.drop_column("broadcast_logs", "button_url")
    op.drop_column("broadcast_logs", "button_text")
    op.drop_column("broadcast_logs", "photo_url")
    op.drop_column("broadcast_logs", "target_filters")
