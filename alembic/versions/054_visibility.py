"""Independent discovery restrictions and temporary pause."""
from alembic import op
from database.models import DiscoverySettings

revision = '054_visibility'
down_revision = '053_market_growth'
branch_labels = depends_on = None


def upgrade():
    DiscoverySettings.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    DiscoverySettings.__table__.drop(op.get_bind(), checkfirst=True)
