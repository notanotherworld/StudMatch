"""Private student verification queue."""
from alembic import op
revision = '041_student_proofs'
down_revision = '040_card_views'
branch_labels = depends_on = None


def upgrade():
    op.execute('CREATE TABLE IF NOT EXISTS student_proofs (id VARCHAR(32) PRIMARY KEY, user_id BIGINT NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE, university_id INTEGER, ext VARCHAR(4) NOT NULL, content BYTEA NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP);')


def downgrade():
    op.drop_table('student_proofs')
