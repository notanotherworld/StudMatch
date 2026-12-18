"""Preserve unknown completion dates of legacy profiles."""
from alembic import op
import sqlalchemy as sa

revision = '038_first_completion'
down_revision = '037_skip_cooldown'
branch_labels = depends_on = None


def upgrade():
    if not any(c['name'] == 'first_completed_at' for c in sa.inspect(op.get_bind()).get_columns('profiles')):
        op.add_column('profiles', sa.Column('first_completed_at', sa.DateTime(timezone=True), nullable=True))


def downgrade():
    op.drop_column('profiles', 'first_completed_at')
