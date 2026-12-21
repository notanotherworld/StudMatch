"""Academy milestones, daily visits and release acknowledgements."""
revision = '065_academy_events'
down_revision = '064_guide'


def upgrade():
    from alembic import op
    from database.models import AcademyEvent
    AcademyEvent.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    # Keep acknowledgement and cohort dates on rollback.
    pass
