"""HR Growth & Monetization v2: PDF resumes, employer self-registration, B2B billing

Revision ID: 035_hr_growth_monetization_v2
Revises: 034_hr_vacancies_matching
"""
from alembic import op

revision = "035_hr_growth_monetization_v2"
down_revision = "034_hr_vacancies_matching"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    is_pg = conn.dialect.name == "postgresql"

    if is_pg:
        # 1. Расширение profiles (PDF-резюме)
        op.execute("ALTER TABLE profiles ADD COLUMN IF NOT EXISTS career_resume_url VARCHAR(500);")
        op.execute("ALTER TABLE profiles ADD COLUMN IF NOT EXISTS career_resume_filename VARCHAR(255);")
        op.execute("ALTER TABLE profiles ADD COLUMN IF NOT EXISTS career_resume_uploaded_at TIMESTAMP WITH TIME ZONE;")

        # 2. Расширение employers (суточный буст лайков)
        op.execute("ALTER TABLE employers ADD COLUMN IF NOT EXISTS bonus_likes_today INTEGER NOT NULL DEFAULT 0;")
        op.execute("ALTER TABLE employers ADD COLUMN IF NOT EXISTS bonus_likes_date VARCHAR(10);")

        # 3. Гарантируем существование enum paymentstatus
        op.execute(
            """
            DO $$ BEGIN
                CREATE TYPE paymentstatus AS ENUM ('pending', 'succeeded', 'canceled', 'refunded');
            EXCEPTION WHEN duplicate_object THEN null;
            END $$;
            """
        )

        # 4. Заявки на саморегистрацию компаний / HR
        op.execute(
            """
            CREATE TABLE IF NOT EXISTS employer_registration_requests (
                id UUID PRIMARY KEY,
                company_name VARCHAR(200) NOT NULL,
                inn VARCHAR(20),
                website VARCHAR(200),
                company_description TEXT,
                contact_name VARCHAR(100) NOT NULL,
                contact_email VARCHAR(255),
                tg_contact VARCHAR(100),
                desired_login VARCHAR(64) NOT NULL,
                password_hash VARCHAR(255) NOT NULL,
                applicant_tg_user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
                source VARCHAR(20) NOT NULL DEFAULT 'web',
                status VARCHAR(20) NOT NULL DEFAULT 'pending',
                moderation_note TEXT,
                reviewed_by_admin_id INTEGER REFERENCES admins(id) ON DELETE SET NULL,
                reviewed_at TIMESTAMP WITH TIME ZONE,
                created_employer_id INTEGER REFERENCES employers(id) ON DELETE SET NULL,
                created_at TIMESTAMP WITH TIME ZONE DEFAULT now()
            );
            """
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS idx_emp_reg_status_created "
            "ON employer_registration_requests (status, created_at);"
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS idx_emp_reg_login "
            "ON employer_registration_requests (desired_login);"
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS idx_emp_reg_applicant_tg "
            "ON employer_registration_requests (applicant_tg_user_id);"
        )

        # 5. B2B-платежи работодателей (ЮКасса)
        op.execute(
            """
            CREATE TABLE IF NOT EXISTS employer_payments (
                id UUID PRIMARY KEY,
                employer_id INTEGER NOT NULL REFERENCES employers(id) ON DELETE CASCADE,
                initiated_by_recruiter_id UUID REFERENCES employer_recruiters(id) ON DELETE SET NULL,
                yookassa_payment_id VARCHAR(100),
                tariff_code VARCHAR(50) NOT NULL,
                tariff_type VARCHAR(20) NOT NULL DEFAULT 'subscription',
                tariff_title VARCHAR(120) NOT NULL,
                amount_rub NUMERIC(10, 2) NOT NULL,
                duration_days INTEGER,
                granted_max_vacancies INTEGER,
                granted_daily_likes INTEGER,
                granted_bonus_likes INTEGER,
                previous_snapshot_json TEXT,
                status paymentstatus NOT NULL DEFAULT 'pending',
                created_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
                updated_at TIMESTAMP WITH TIME ZONE,
                paid_at TIMESTAMP WITH TIME ZONE
            );
            """
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS idx_emp_pay_employer_created "
            "ON employer_payments (employer_id, created_at);"
        )
        op.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_emp_pay_yk_id "
            "ON employer_payments (yookassa_payment_id);"
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS idx_emp_pay_status "
            "ON employer_payments (status);"
        )
    else:
        for stmt in (
            "ALTER TABLE profiles ADD COLUMN career_resume_url VARCHAR(500);",
            "ALTER TABLE profiles ADD COLUMN career_resume_filename VARCHAR(255);",
            "ALTER TABLE profiles ADD COLUMN career_resume_uploaded_at DATETIME;",
            "ALTER TABLE employers ADD COLUMN bonus_likes_today INTEGER NOT NULL DEFAULT 0;",
            "ALTER TABLE employers ADD COLUMN bonus_likes_date VARCHAR(10);",
        ):
            try:
                op.execute(stmt)
            except Exception:
                pass

        op.execute(
            """
            CREATE TABLE IF NOT EXISTS employer_registration_requests (
                id VARCHAR(36) PRIMARY KEY,
                company_name VARCHAR(200) NOT NULL,
                inn VARCHAR(20),
                website VARCHAR(200),
                company_description TEXT,
                contact_name VARCHAR(100) NOT NULL,
                contact_email VARCHAR(255),
                tg_contact VARCHAR(100),
                desired_login VARCHAR(64) NOT NULL,
                password_hash VARCHAR(255) NOT NULL,
                applicant_tg_user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
                source VARCHAR(20) NOT NULL DEFAULT 'web',
                status VARCHAR(20) NOT NULL DEFAULT 'pending',
                moderation_note TEXT,
                reviewed_by_admin_id INTEGER REFERENCES admins(id) ON DELETE SET NULL,
                reviewed_at DATETIME,
                created_employer_id INTEGER REFERENCES employers(id) ON DELETE SET NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS idx_emp_reg_status_created "
            "ON employer_registration_requests (status, created_at);"
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS idx_emp_reg_login "
            "ON employer_registration_requests (desired_login);"
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS idx_emp_reg_applicant_tg "
            "ON employer_registration_requests (applicant_tg_user_id);"
        )

        op.execute(
            """
            CREATE TABLE IF NOT EXISTS employer_payments (
                id VARCHAR(36) PRIMARY KEY,
                employer_id INTEGER NOT NULL REFERENCES employers(id) ON DELETE CASCADE,
                initiated_by_recruiter_id VARCHAR(36) REFERENCES employer_recruiters(id) ON DELETE SET NULL,
                yookassa_payment_id VARCHAR(100),
                tariff_code VARCHAR(50) NOT NULL,
                tariff_type VARCHAR(20) NOT NULL DEFAULT 'subscription',
                tariff_title VARCHAR(120) NOT NULL,
                amount_rub NUMERIC(10, 2) NOT NULL,
                duration_days INTEGER,
                granted_max_vacancies INTEGER,
                granted_daily_likes INTEGER,
                granted_bonus_likes INTEGER,
                previous_snapshot_json TEXT,
                status VARCHAR(20) NOT NULL DEFAULT 'pending',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME,
                paid_at DATETIME
            );
            """
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS idx_emp_pay_employer_created "
            "ON employer_payments (employer_id, created_at);"
        )
        op.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_emp_pay_yk_id "
            "ON employer_payments (yookassa_payment_id);"
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS idx_emp_pay_status "
            "ON employer_payments (status);"
        )


def downgrade() -> None:
    conn = op.get_bind()
    is_pg = conn.dialect.name == "postgresql"

    if is_pg:
        op.execute("DROP TABLE IF EXISTS employer_payments CASCADE;")
        op.execute("DROP TABLE IF EXISTS employer_registration_requests CASCADE;")
        op.execute("ALTER TABLE employers DROP COLUMN IF EXISTS bonus_likes_date;")
        op.execute("ALTER TABLE employers DROP COLUMN IF EXISTS bonus_likes_today;")
        op.execute("ALTER TABLE profiles DROP COLUMN IF EXISTS career_resume_uploaded_at;")
        op.execute("ALTER TABLE profiles DROP COLUMN IF EXISTS career_resume_filename;")
        op.execute("ALTER TABLE profiles DROP COLUMN IF EXISTS career_resume_url;")
    else:
        op.execute("DROP TABLE IF EXISTS employer_payments;")
        op.execute("DROP TABLE IF EXISTS employer_registration_requests;")
        for col in ("bonus_likes_date", "bonus_likes_today"):
            try:
                op.execute(f"ALTER TABLE employers DROP COLUMN {col};")
            except Exception:
                pass
        for col in ("career_resume_uploaded_at", "career_resume_filename", "career_resume_url"):
            try:
                op.execute(f"ALTER TABLE profiles DROP COLUMN {col};")
            except Exception:
                pass
