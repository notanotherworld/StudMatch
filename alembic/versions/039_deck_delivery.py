"""Per-mode unique deck deliveries."""
from alembic import op

revision = '039_deck_delivery'
down_revision = '038_first_completion'
branch_labels = depends_on = None


def upgrade():
    op.execute('CREATE TABLE IF NOT EXISTS deck_deliveries (viewer_id BIGINT REFERENCES users(id) ON DELETE CASCADE, mode VARCHAR(16), candidate_id BIGINT REFERENCES users(id) ON DELETE CASCADE, PRIMARY KEY(viewer_id, mode, candidate_id));')
    op.execute('CREATE INDEX IF NOT EXISTS ix_deck_reach ON deck_deliveries(candidate_id, mode);')


def downgrade():
    op.drop_table('deck_deliveries')
