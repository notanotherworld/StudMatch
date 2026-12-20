"""Wheel ledger and shop funnel."""

from alembic import op
from database.models import WheelWin, MarketEvent

revision = "053_market_growth"
down_revision = "052_shop_checkout"
branch_labels = depends_on = None


def upgrade():
    for table in (WheelWin.__table__, MarketEvent.__table__):
        table.create(op.get_bind(), checkfirst=True)


def downgrade():
    for table in (MarketEvent.__table__, WheelWin.__table__):
        table.drop(op.get_bind(), checkfirst=True)
