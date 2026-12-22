"""Preserve simulated payouts on downgrade."""

revision = "070_shadow_payout"
down_revision = "069_partner_apply"


def upgrade():
    from alembic import op
    from database.models import ShadowPayout

    ShadowPayout.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    pass
