from alembic import op
from database import chat_schema

revision = '061_chat'
down_revision = '060_refunded'


def upgrade():
    chat_schema.upgrade(op.get_bind())


def downgrade():
    # Keep receipts and deduplication keys for a safe application rollback.
    pass
