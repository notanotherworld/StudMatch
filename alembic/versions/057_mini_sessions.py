"""Revocable Mini App sessions."""
from alembic import op
from database.models import MiniSession

revision = '057_mini_sessions'
down_revision = '054_visibility'
branch_labels = depends_on = None


def upgrade():
    MiniSession.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    MiniSession.__table__.drop(op.get_bind(), checkfirst=True)
