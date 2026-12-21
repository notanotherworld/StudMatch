from alembic import op
from database import chat_schema

revision = '062_chat_plus'
down_revision = '061_chat'


def upgrade():
    chat_schema.extend(op.get_bind())


def downgrade():
    # Keep user messages and attachment references during a rollback.
    pass
