"""Opt-in project scouting and direct invitations."""

from alembic import op
import sqlalchemy as sa

revision = "046_scouting"
down_revision = "045_project_exposure"
branch_labels = depends_on = None


def upgrade():
    bind = op.get_bind()

    def user(name, **kw):
        return sa.Column(
            name,
            sa.BigInteger(),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            **kw,
        )

    if not sa.inspect(bind).has_table("scout_consent"):
        op.create_table(
            "scout_consent",
            user("user_id", primary_key=True),
            sa.Column("token", sa.String(24), unique=True),
        )
    if not sa.inspect(bind).has_table("scout_invites"):
        op.create_table(
            "scout_invites",
            sa.Column("id", sa.Uuid(), primary_key=True),
            user("owner"),
            user("candidate"),
            sa.Column(
                "project_id",
                sa.Uuid(),
                sa.ForeignKey("projects.id", ondelete="SET NULL"),
            ),
            sa.Column("role", sa.String(100), nullable=False),
            sa.Column("status", sa.String(16), nullable=False),
            *(
                sa.Column(n, sa.DateTime(timezone=True), nullable=False)
                for n in ("created_at", "updated_at")
            ),
        )
        op.create_index("ix_scout_owner_time", "scout_invites", ["owner", "created_at"])
        op.create_index("ix_scout_target", "scout_invites", ["candidate", "status"])


def downgrade():
    op.drop_table("scout_invites")
    op.drop_table("scout_consent")
