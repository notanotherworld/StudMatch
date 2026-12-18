"""Mini App exposures and durable first matches."""
from alembic import op
revision = '040_card_views'
down_revision = '039_deck_delivery'
branch_labels = depends_on = None


def upgrade():
    op.execute('CREATE TABLE IF NOT EXISTS card_views (id VARCHAR(32) PRIMARY KEY, viewer_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE, candidate_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE, mode VARCHAR(16) NOT NULL, seen_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP);')
    op.execute('CREATE INDEX IF NOT EXISTS ix_card_views_mode_time ON card_views(mode, seen_at);')
    op.execute('CREATE TABLE IF NOT EXISTS first_matches (user_id BIGINT REFERENCES users(id) ON DELETE CASCADE, mode VARCHAR(16), matched_at TIMESTAMPTZ NOT NULL, PRIMARY KEY(user_id, mode));')
    op.execute("INSERT INTO first_matches (user_id, mode, matched_at) SELECT uid, kind, MIN(stamp) FROM (SELECT user1_id AS uid, CAST(mode AS VARCHAR) AS kind, created_at AS stamp FROM matches WHERE project_id IS NULL UNION ALL SELECT user2_id, CAST(mode AS VARCHAR), created_at FROM matches WHERE project_id IS NULL) AS pairs WHERE kind IN ('dating','career') GROUP BY uid, kind ON CONFLICT (user_id, mode) DO UPDATE SET matched_at = excluded.matched_at WHERE excluded.matched_at < first_matches.matched_at;")


def downgrade():
    op.drop_table('card_views')
    op.drop_table('first_matches')
