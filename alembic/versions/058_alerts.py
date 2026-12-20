"""Personal Telegram delivery preferences and pending counters."""
from alembic import op
import sqlalchemy as sa

revision = '058_alerts'
down_revision = '057_mini_sessions'
branch_labels = depends_on = None


def upgrade():
    op.create_table('alert_center',
        sa.Column('user_id', sa.BigInteger(), sa.ForeignKey('users.id', ondelete='CASCADE'), primary_key=True),
        sa.Column('options', sa.JSON(), nullable=False),
        sa.Column('counts', sa.JSON(), nullable=False),
        sa.Column('oldest', sa.DateTime(timezone=True)),
        sa.Column('last_sent', sa.DateTime(timezone=True)),
        sa.Column('next_due', sa.DateTime(timezone=True), index=True))


def downgrade():
    op.drop_table('alert_center')
