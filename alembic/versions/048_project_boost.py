"""Project promotion receipts survive project deletion to preserve bonus limits."""

from alembic import op
import sqlalchemy as sa

revision = "048_project_boost"
down_revision = "047_project_notices"
branch_labels = depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("project_boosts"):
        op.create_table(
            "project_boosts",
            sa.Column(
                "user_id",
                sa.BigInteger(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                primary_key=True,
            ),
            sa.Column("request_id", sa.Uuid(), primary_key=True),
            sa.Column("project_id", sa.Uuid(), nullable=False, index=True),
            sa.Column("plan", sa.String(12), nullable=False),
            sa.Column("started", sa.DateTime(timezone=True), nullable=False),
            sa.Column(
                "expires", sa.DateTime(timezone=True), nullable=False, index=True
            ),
            sa.Column("cost", sa.Integer(), nullable=False),
        )


def downgrade():
    op.drop_table("project_boosts")
