"""Persist Academy progress without enrolling existing accounts."""
revision = '063_academy'
down_revision = '062_chat_plus'


def upgrade(bind=None):
    from database.models import AcademyProgress
    if bind is None:
        from alembic import op
        bind = op.get_bind()
    AcademyProgress.__table__.create(bind, checkfirst=True)


def downgrade():
    # Preserve the payout ledger so rolling forward cannot pay twice.
    pass
