"""Opaque student invitation links."""

revision = "067_invites"
down_revision = "066_growth"


def upgrade():
    from alembic import op
    from database.models import InviteCode

    InviteCode.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    # Keep links valid on re-upgrade.
    pass
