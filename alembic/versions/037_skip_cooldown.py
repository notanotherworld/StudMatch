"""Count existing skips as the first cooldown step."""
from alembic import op
import sqlalchemy as sa

revision = "037_skip_cooldown"
down_revision = "036_campuses"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if not any(c["name"] == "skip_count" for c in sa.inspect(op.get_bind()).get_columns("swipes")):
        op.add_column("swipes", sa.Column("skip_count", sa.Integer(), nullable=False, server_default="1"))


def downgrade() -> None:
    op.drop_column("swipes", "skip_count")
