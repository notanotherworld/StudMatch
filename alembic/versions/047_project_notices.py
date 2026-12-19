"""Project notification settings and deduplicated outbox."""

from alembic import op
import sqlalchemy as sa

revision = "047_project_notices"
down_revision = "046_scouting"
branch_labels = depends_on = None


def upgrade():
    bind = op.get_bind()

    def user():
        return sa.Column(
            "user_id",
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            primary_key=True,
        )

    if not sa.inspect(bind).has_table("project_notice_settings"):
        op.create_table(
            "project_notice_settings",
            user(),
            sa.Column("options", sa.JSON(), nullable=False),
            sa.Column("last_sent", sa.DateTime(timezone=True)),
            sa.Column("checked", sa.DateTime(timezone=True)),
            sa.Column("next_due", sa.DateTime(timezone=True), index=True),
        )
    if not sa.inspect(bind).has_table("project_notices"):
        op.create_table(
            "project_notices",
            user(),
            sa.Column("event", sa.String(150), primary_key=True),
            sa.Column(
                "project_id",
                sa.Uuid(),
                sa.ForeignKey("projects.id", ondelete="CASCADE"),
            ),
            sa.Column("kind", sa.String(28), nullable=False),
            sa.Column("payload", sa.JSON(), nullable=False),
            sa.Column("created", sa.DateTime(timezone=True), nullable=False),
            sa.Column("handled", sa.Boolean(), nullable=False),
        )
        op.create_index(
            "ix_pn_pending", "project_notices", ["user_id", "handled", "created"]
        )


def downgrade():
    op.drop_table("project_notices")
    op.drop_table("project_notice_settings")
