"""Mini App project exposure receipts."""

from alembic import op
import sqlalchemy as sa

revision = "045_project_exposure"
down_revision = "044_project_applications"
branch_labels = depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("project_exposures"):
        op.create_table(
            "project_exposures",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column(
                "project_id",
                sa.Uuid(),
                sa.ForeignKey("projects.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column(
                "viewer",
                sa.BigInteger(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("source", sa.String(12), nullable=False),
            sa.Column(
                "sent_at", sa.DateTime(timezone=True), nullable=False, index=True
            ),
            *(
                sa.Column(k, sa.DateTime(timezone=True))
                for k in ("viewed", "opened", "saved")
            ),
        )
        op.create_index(
            "ix_project_sent", "project_exposures", ["project_id", "sent_at"]
        )


def downgrade():
    op.drop_table("project_exposures")
