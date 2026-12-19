"""Voluntary project reputation and moderated reviews."""

from alembic import op
import sqlalchemy as sa

revision = "050_project_reputation"
down_revision = "049_project_links"
branch_labels = depends_on = None


def upgrade():
    def user(name, pk=False):
        return sa.Column(
            name,
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=pk,
            nullable=False,
        )

    inspector = sa.inspect(op.get_bind())
    if not inspector.has_table("project_reputation_optin"):
        op.create_table("project_reputation_optin", user("user_id", True))
    if not inspector.has_table("project_reviews"):
        op.create_table(
            "project_reviews",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column(
                "project_id",
                sa.Uuid(),
                sa.ForeignKey("projects.id", ondelete="CASCADE"),
                nullable=False,
            ),
            user("author"),
            user("recipient"),
            sa.Column("score", sa.Integer(), nullable=False),
            sa.Column("note", sa.String(400), nullable=False),
            sa.Column("status", sa.String(12), nullable=False),
            sa.Column(
                "created",
                sa.DateTime(timezone=True),
                server_default=sa.func.now(),
                nullable=False,
            ),
            sa.UniqueConstraint(
                "project_id", "author", "recipient", name="uq_project_peer_review"
            ),
        )
        op.create_index(
            "ix_review_recipient", "project_reviews", ["recipient", "status"]
        )
        op.create_index("ix_review_queue", "project_reviews", ["status", "created"])


def downgrade():
    op.drop_table("project_reviews")
    op.drop_table("project_reputation_optin")
