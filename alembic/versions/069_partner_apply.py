"""Preserve application decisions on downgrade."""

revision = "069_partner_apply"
down_revision = "068_growth_days"


def upgrade():
    from alembic import op
    from database.models import PartnerApplication

    PartnerApplication.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    pass
