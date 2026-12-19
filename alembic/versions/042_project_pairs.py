"""Separate founder decisions by candidate."""
from alembic import op
revision = '042_project_pairs'
down_revision = '041_student_proofs'
branch_labels = depends_on = None


def upgrade():
    op.execute('CREATE UNIQUE INDEX IF NOT EXISTS uq_project_participants ON swipes (from_user_id, to_user_id, to_project_id) WHERE to_project_id IS NOT NULL;')
    op.execute('DROP INDEX IF EXISTS uq_swipe_pair_project;')


def downgrade():
    # Never discard decisions if the old constraint no longer fits.
    op.execute('CREATE UNIQUE INDEX IF NOT EXISTS uq_swipe_pair_project ON swipes (from_user_id, to_project_id) WHERE to_project_id IS NOT NULL;')
    op.execute('DROP INDEX IF EXISTS uq_project_participants;')
