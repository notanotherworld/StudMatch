"""Persist contextual hints and individual scenario progress."""
revision = '064_guide'
down_revision = '063_academy'


def upgrade():
    from alembic import op
    from database.models import AcademyGuide
    AcademyGuide.__table__.create(op.get_bind(), checkfirst=True)


def downgrade():
    # Retain learning history across application rollbacks.
    pass
