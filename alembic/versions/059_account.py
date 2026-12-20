"""Voluntary account pause and directional blocks."""
from alembic import op
import sqlalchemy as sa

revision = '059_account'
down_revision = '058_alerts'
branch_labels = depends_on = None


def upgrade():
    op.add_column('users', sa.Column('deactivated', sa.Boolean(), nullable=False, server_default=sa.false()))
    op.create_table('account_blocks', *[
        sa.Column(key, sa.BigInteger(), sa.ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
        for key in ('owner_id', 'target_id')])


def downgrade():
    op.drop_table('account_blocks')
    op.drop_column('users', 'deactivated')
