"""Audit remediation: payments.product_code, matches & employer access unique indexes, shop_items sync

Revision ID: 032_audit_remediation
Revises: 031_duolingo_streak_retention_system
"""
from alembic import op

revision = "032_audit_remediation"
down_revision = "031_duolingo_streak_retention_system"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    is_pg = conn.dialect.name == "postgresql"

    if is_pg:
        # 1. Сохраняем строковый код товара в платежах (исключает подмену кастомных тарифов на premium_1m)
        op.execute("ALTER TABLE payments ADD COLUMN IF NOT EXISTS product_code VARCHAR(100);")
        op.execute("UPDATE payments SET product_code = product::text WHERE product_code IS NULL;")

        # 2. Дедупликация matches и уникальные индексы для защиты от гонки одновременных лайков
        op.execute(
            """
            DELETE FROM matches a USING matches b
            WHERE a.ctid < b.ctid
              AND a.project_id IS NULL
              AND b.project_id IS NULL
              AND a.mode = b.mode
              AND LEAST(a.user1_id, a.user2_id) = LEAST(b.user1_id, b.user2_id)
              AND GREATEST(a.user1_id, a.user2_id) = GREATEST(b.user1_id, b.user2_id);
            """
        )
        op.execute(
            """
            DELETE FROM matches a USING matches b
            WHERE a.ctid < b.ctid
              AND a.project_id IS NOT NULL
              AND b.project_id IS NOT NULL
              AND a.project_id = b.project_id
              AND LEAST(a.user1_id, a.user2_id) = LEAST(b.user1_id, b.user2_id)
              AND GREATEST(a.user1_id, a.user2_id) = GREATEST(b.user1_id, b.user2_id);
            """
        )
        op.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_matches_pair_mode
            ON matches (LEAST(user1_id, user2_id), GREATEST(user1_id, user2_id), mode)
            WHERE project_id IS NULL;
            """
        )
        op.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_matches_pair_project
            ON matches (LEAST(user1_id, user2_id), GREATEST(user1_id, user2_id), project_id)
            WHERE project_id IS NOT NULL;
            """
        )

        # 3. Дедупликация employer_profile_access и уникальный индекс
        op.execute(
            """
            DELETE FROM employer_profile_access a USING employer_profile_access b
            WHERE a.ctid < b.ctid
              AND a.employer_id = b.employer_id
              AND a.profile_id = b.profile_id;
            """
        )
        op.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_employer_profile_access_pair
            ON employer_profile_access (employer_id, profile_id);
            """
        )

        # 4. Синхронизация shop_items в PostgreSQL: деактивация premium_1d (защита от x3 фарма) и цена premium_30d
        op.execute("UPDATE shop_items SET is_active = FALSE WHERE code = 'premium_1d';")
        op.execute("UPDATE shop_items SET price_credits = 250 WHERE code = 'premium_30d' AND price_credits = 400;")
    else:
        try:
            op.execute("ALTER TABLE payments ADD COLUMN product_code VARCHAR(100);")
        except Exception:
            pass
        try:
            op.execute("UPDATE payments SET product_code = product WHERE product_code IS NULL;")
        except Exception:
            pass
        try:
            op.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_matches_pair_mode "
                "ON matches (MIN(user1_id, user2_id), MAX(user1_id, user2_id), mode) "
                "WHERE project_id IS NULL;"
            )
        except Exception:
            pass
        try:
            op.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_employer_profile_access_pair "
                "ON employer_profile_access (employer_id, profile_id);"
            )
        except Exception:
            pass
        try:
            op.execute("UPDATE shop_items SET is_active = 0 WHERE code = 'premium_1d';")
            op.execute("UPDATE shop_items SET price_credits = 250 WHERE code = 'premium_30d' AND price_credits = 400;")
        except Exception:
            pass


def downgrade() -> None:
    conn = op.get_bind()
    is_pg = conn.dialect.name == "postgresql"
    if is_pg:
        op.execute("DROP INDEX IF EXISTS uq_employer_profile_access_pair;")
        op.execute("DROP INDEX IF EXISTS uq_matches_pair_project;")
        op.execute("DROP INDEX IF EXISTS uq_matches_pair_mode;")
        op.execute("ALTER TABLE payments DROP COLUMN IF EXISTS product_code;")
