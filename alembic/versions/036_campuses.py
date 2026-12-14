"""Вузы, поисковые сокращения и отдельные курсы в фильтре людей."""

from alembic import op
from sqlalchemy import text

from database.campus_seed import MARKER, upgrade_campuses

revision = "036_campuses"
down_revision = "035_hr_growth_monetization_v2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    upgrade_campuses(op.get_bind())


def downgrade() -> None:
    # Не удаляем университеты: на добавленные записи уже могут ссылаться студенты.
    op.drop_column("profiles", "filter_university_id")
    op.drop_column("profiles", "filter_years")
    op.drop_column("universities", "aliases")
    op.get_bind().execute(text("DELETE FROM system_settings WHERE key=:key"), {"key": MARKER})
