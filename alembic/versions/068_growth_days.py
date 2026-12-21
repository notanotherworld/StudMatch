"""Distinct qualifying days for invited students."""

revision = "068_growth_days"
down_revision = "067_invites"


def upgrade():
    from alembic import op
    from database.models import GrowthDay

    GrowthDay.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    pass
