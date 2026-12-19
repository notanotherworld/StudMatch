"""Optional project details and student preferences."""
from alembic import op
import sqlalchemy as sa

revision = "043_project_fields"
down_revision = "042_project_pairs"
branch_labels = depends_on = None


def upgrade():
    inspector = sa.inspect(op.get_bind())
    for table, field in (("projects", "details"), ("profiles", "project_preferences")):
        if field not in {col["name"] for col in inspector.get_columns(table)}:
            op.add_column(table, sa.Column(field, sa.JSON(), nullable=True))


def downgrade():
    op.drop_column("profiles", "project_preferences")
    op.drop_column("projects", "details")
