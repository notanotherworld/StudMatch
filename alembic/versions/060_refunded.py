"""Allow refunds on databases initialized with the original paymentstatus."""
from alembic import op

revision = '060_refunded'
down_revision = '059_account'


def upgrade():
    if op.get_bind().dialect.name == 'postgresql':
        op.execute("ALTER TYPE paymentstatus ADD VALUE IF NOT EXISTS 'refunded'")


def downgrade():
    # Keep the enum value: existing refunds must remain readable.
    pass