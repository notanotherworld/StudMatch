"""Order snapshots and shop request receipts."""

from alembic import op
from database.shop_schema import upgrade as apply_schema

revision = "052_shop_checkout"
down_revision = "051_project_orgs"
branch_labels = depends_on = None


def upgrade():
    apply_schema(op.get_bind())


def downgrade():
    op.drop_table("shop_receipts")
    op.drop_index("ix_shop_pending", table_name="payments")
    op.drop_index("uq_payment_request", table_name="payments")
    for name in ("checkout_url", "snapshot", "request_id"):
        op.drop_column("payments", name)
