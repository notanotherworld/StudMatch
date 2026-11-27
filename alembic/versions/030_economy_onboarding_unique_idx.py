"""Add unique partial index on economy onboarding and referral transactions

Revision ID: 030_economy_onboarding_unique_idx
Revises: 029_user_received_gifts
"""
from alembic import op
import sqlalchemy as sa

revision = "030_economy_onboarding_unique_idx"
down_revision = "029_user_received_gifts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    is_pg = conn.dialect.name == "postgresql"

    if is_pg:
        op.execute("""
            CREATE UNIQUE INDEX IF NOT EXISTS uq_econ_tx_onboarding 
            ON economy_transactions (user_id, reference_id) 
            WHERE tx_type IN ('onboarding', 'referral');
        """)
    else:
        try:
            op.execute("""
                CREATE UNIQUE INDEX IF NOT EXISTS uq_econ_tx_onboarding 
                ON economy_transactions (user_id, reference_id);
            """)
        except Exception:
            pass


def downgrade() -> None:
    conn = op.get_bind()
    is_pg = conn.dialect.name == "postgresql"
    if is_pg:
        op.execute("DROP INDEX IF EXISTS uq_econ_tx_onboarding;")
    else:
        try:
            op.execute("DROP INDEX IF EXISTS uq_econ_tx_onboarding;")
        except Exception:
            pass
