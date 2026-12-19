"""Admin-issued project mandates and reviewed affiliations."""

from alembic import op
import sqlalchemy as sa

revision = "051_project_orgs"
down_revision = "050_project_reputation"
branch_labels = depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())

    def fk(name, kind, table, **options):
        return sa.Column(
            name, kind, sa.ForeignKey(table + ".id", ondelete="CASCADE"), **options
        )

    if not inspector.has_table("project_representatives"):
        op.create_table(
            "project_representatives",
            sa.Column("id", sa.Uuid(), primary_key=True),
            fk("user_id", sa.BigInteger(), "users", nullable=False),
            fk("employer_id", sa.Integer(), "employers", index=True),
            fk("university_id", sa.Integer(), "universities", index=True),
            sa.Column("role", sa.String(12), nullable=False),
            sa.UniqueConstraint(
                "user_id", "employer_id", name="uq_project_company_rep"
            ),
            sa.UniqueConstraint("user_id", "university_id", name="uq_project_uni_rep"),
            sa.CheckConstraint(
                "(employer_id IS NULL) <> (university_id IS NULL)",
                name="ck_project_rep_org",
            ),
        )
    if not inspector.has_table("project_affiliations"):
        op.create_table(
            "project_affiliations",
            sa.Column("id", sa.Uuid(), primary_key=True),
            fk("project_id", sa.Uuid(), "projects", nullable=False, unique=True),
            fk(
                "representative_id",
                sa.Uuid(),
                "project_representatives",
                nullable=False,
                index=True,
            ),
            sa.Column("status", sa.String(12), nullable=False),
            sa.Column("approved_at", sa.DateTime(timezone=True)),
        )


def downgrade():
    op.drop_table("project_affiliations")
    op.drop_table("project_representatives")
