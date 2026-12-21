"""Growth: direct referrals and non-payable shadow entries."""

revision = "066_growth"
down_revision = "065_academy_events"


def upgrade():
    from alembic import op
    from database.models import GrowthPartner, GrowthReferral, GrowthEntry

    for model in (GrowthPartner, GrowthReferral, GrowthEntry):
        model.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    # Preserve attribution and audit history.
    pass
