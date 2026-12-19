"""Opaque project and collection links."""

from alembic import op
import sqlalchemy as sa

revision = "049_project_links"
down_revision = "048_project_boost"
branch_labels = depends_on = None


def upgrade():
    if not sa.inspect(op.get_bind()).has_table("project_links"):
        op.create_table(
            "project_links",
            sa.Column("token", sa.String(32), primary_key=True),
            sa.Column(
                "sender",
                sa.BigInteger(),
                sa.ForeignKey("users.id", ondelete="CASCADE"),
                nullable=False,
            ),
            sa.Column("target", sa.String(36), nullable=False),
            sa.UniqueConstraint(
                "sender", "target", name="uq_project_link_sender_target"
            ),
        )


def downgrade():
    op.drop_table("project_links")
