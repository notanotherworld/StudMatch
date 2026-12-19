"""Application state and append-only history. Legacy rows migrate on access."""
from alembic import op
import sqlalchemy as sa

revision = "044_project_applications"
down_revision = "043_project_fields"
branch_labels = depends_on = None


def upgrade():
    bind = op.get_bind()
    if not sa.inspect(bind).has_table("project_applications"):
        op.create_table(
            "project_applications",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("project_id", sa.Uuid(), sa.ForeignKey("projects.id", ondelete="CASCADE"), nullable=False),
            sa.Column("candidate_id", sa.BigInteger(), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
            sa.Column("role", sa.String(100), nullable=False),
            sa.Column("message", sa.Text(), nullable=False),
            sa.Column("share_career", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("share_portfolio", sa.Boolean(), nullable=False, server_default=sa.false()),
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("match_id", sa.Uuid(), sa.ForeignKey("matches.id", ondelete="SET NULL"), unique=True),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("project_id", "candidate_id", name="uq_project_application_candidate"),
        )
        op.create_index("idx_application_queue", "project_applications", ["project_id", "status", "role"])
        op.create_index("idx_application_candidate", "project_applications", ["candidate_id", "updated_at"])
    if not sa.inspect(bind).has_table("project_application_history"):
        op.create_table(
            "project_application_history",
            sa.Column("id", sa.Uuid(), primary_key=True),
            sa.Column("application_id", sa.Uuid(), sa.ForeignKey("project_applications.id", ondelete="CASCADE"), nullable=False),
            sa.Column("actor_id", sa.BigInteger()),
            sa.Column("previous_status", sa.String(20)),
            sa.Column("status", sa.String(20), nullable=False),
            sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
            sa.UniqueConstraint("application_id", "status", name="uq_application_history_step"),
        )


def downgrade():
    op.drop_table("project_application_history")
    op.drop_table("project_applications")
