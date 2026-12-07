"""HR vacancies matching: quotas, recruiters, invites, vacancies, swipes, matches, chat, reports

Revision ID: 034_hr_vacancies_matching
Revises: 033_multi_bot_source_bot_id
"""
from alembic import op

revision = "034_hr_vacancies_matching"
down_revision = "033_multi_bot_source_bot_id"
branch_labels = None
depends_on = None


def upgrade() -> None:
    conn = op.get_bind()
    is_pg = conn.dialect.name == "postgresql"

    if is_pg:
        # 1. Расширение employers
        op.execute("ALTER TABLE employers ADD COLUMN IF NOT EXISTS max_active_vacancies INTEGER NOT NULL DEFAULT 3;")
        op.execute("ALTER TABLE employers ADD COLUMN IF NOT EXISTS daily_likes_limit INTEGER NOT NULL DEFAULT 30;")
        op.execute("ALTER TABLE employers ADD COLUMN IF NOT EXISTS tariff_name VARCHAR(30) NOT NULL DEFAULT 'free';")
        op.execute("ALTER TABLE employers ADD COLUMN IF NOT EXISTS tariff_until TIMESTAMP WITH TIME ZONE;")
        op.execute("ALTER TABLE employers ADD COLUMN IF NOT EXISTS logo_url VARCHAR(300);")

        # 2. Гарантируем существование enum reportstatus
        op.execute(
            """
            DO $$ BEGIN
                CREATE TYPE reportstatus AS ENUM ('pending', 'resolved', 'dismissed');
            EXCEPTION WHEN duplicate_object THEN null;
            END $$;
            """
        )

        # 3. Новые таблицы
        op.execute(
            """
            CREATE TABLE IF NOT EXISTS employer_recruiters (
                id UUID PRIMARY KEY,
                employer_id INTEGER NOT NULL REFERENCES employers(id) ON DELETE CASCADE,
                tg_user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                display_name VARCHAR(100) NOT NULL,
                role VARCHAR(30) NOT NULL DEFAULT 'recruiter',
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                linked_via VARCHAR(20) NOT NULL DEFAULT 'invite',
                created_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
                CONSTRAINT uq_employer_recruiter_pair UNIQUE (employer_id, tg_user_id)
            );
            """
        )
        op.execute("CREATE INDEX IF NOT EXISTS idx_employer_recruiters_employer_id ON employer_recruiters (employer_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_employer_recruiters_tg_user_id ON employer_recruiters (tg_user_id);")

        op.execute(
            """
            CREATE TABLE IF NOT EXISTS employer_invite_tokens (
                id UUID PRIMARY KEY,
                employer_id INTEGER NOT NULL REFERENCES employers(id) ON DELETE CASCADE,
                token VARCHAR(64) NOT NULL UNIQUE,
                created_by_admin_id INTEGER REFERENCES admins(id) ON DELETE SET NULL,
                max_uses INTEGER NOT NULL DEFAULT 1,
                uses_count INTEGER NOT NULL DEFAULT 0,
                expires_at TIMESTAMP WITH TIME ZONE NOT NULL,
                is_active BOOLEAN NOT NULL DEFAULT TRUE,
                created_at TIMESTAMP WITH TIME ZONE DEFAULT now()
            );
            """
        )
        op.execute("CREATE INDEX IF NOT EXISTS idx_employer_invite_tokens_employer_id ON employer_invite_tokens (employer_id);")
        op.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_employer_invite_tokens_token ON employer_invite_tokens (token);")

        op.execute(
            """
            CREATE TABLE IF NOT EXISTS vacancies (
                id UUID PRIMARY KEY,
                employer_id INTEGER NOT NULL REFERENCES employers(id) ON DELETE CASCADE,
                responsible_recruiter_id UUID REFERENCES employer_recruiters(id) ON DELETE SET NULL,
                title VARCHAR(200) NOT NULL,
                direction VARCHAR(50) NOT NULL DEFAULT 'it',
                employment_type VARCHAR(30) NOT NULL DEFAULT 'internship',
                work_format VARCHAR(30) NOT NULL DEFAULT 'remote',
                city VARCHAR(100),
                salary_min INTEGER,
                salary_max INTEGER,
                is_paid BOOLEAN NOT NULL DEFAULT TRUE,
                salary_comment VARCHAR(120),
                required_skills TEXT[] NOT NULL DEFAULT '{}',
                target_min_year INTEGER,
                target_max_year INTEGER,
                short_pitch VARCHAR(300) NOT NULL,
                description TEXT NOT NULL,
                status VARCHAR(20) NOT NULL DEFAULT 'active',
                moderation_note TEXT,
                created_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
                updated_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
                published_at TIMESTAMP WITH TIME ZONE
            );
            """
        )
        op.execute("CREATE INDEX IF NOT EXISTS idx_vacancies_employer_id ON vacancies (employer_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vacancies_status ON vacancies (status);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vacancies_status_published ON vacancies (status, published_at);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vacancies_employer_status ON vacancies (employer_id, status);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vacancies_filters ON vacancies (direction, work_format, employment_type);")

        op.execute(
            """
            CREATE TABLE IF NOT EXISTS vacancy_swipes (
                id UUID PRIMARY KEY,
                vacancy_id UUID NOT NULL REFERENCES vacancies(id) ON DELETE CASCADE,
                employer_id INTEGER NOT NULL REFERENCES employers(id) ON DELETE CASCADE,
                candidate_user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                actor_side VARCHAR(15) NOT NULL,
                actor_recruiter_id UUID REFERENCES employer_recruiters(id) ON DELETE SET NULL,
                action VARCHAR(15) NOT NULL,
                comment VARCHAR(300),
                is_response_to_incoming BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
                CONSTRAINT uq_vacancy_swipe_side UNIQUE (vacancy_id, candidate_user_id, actor_side)
            );
            """
        )
        op.execute("CREATE INDEX IF NOT EXISTS idx_vswipe_vacancy_id ON vacancy_swipes (vacancy_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vswipe_employer_id ON vacancy_swipes (employer_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vswipe_candidate_user_id ON vacancy_swipes (candidate_user_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vswipe_hr_quota ON vacancy_swipes (employer_id, actor_side, action, created_at);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vswipe_cand_quota ON vacancy_swipes (candidate_user_id, actor_side, action, is_response_to_incoming, created_at);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vswipe_incoming_hr ON vacancy_swipes (vacancy_id, actor_side, action, created_at);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vswipe_incoming_cand ON vacancy_swipes (candidate_user_id, actor_side, action, created_at);")

        op.execute(
            """
            CREATE TABLE IF NOT EXISTS vacancy_matches (
                id UUID PRIMARY KEY,
                vacancy_id UUID NOT NULL REFERENCES vacancies(id) ON DELETE CASCADE,
                employer_id INTEGER NOT NULL REFERENCES employers(id) ON DELETE CASCADE,
                candidate_user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                candidate_tg_approved BOOLEAN NOT NULL DEFAULT FALSE,
                hr_tg_approved BOOLEAN NOT NULL DEFAULT FALSE,
                tg_unlocked_at TIMESTAMP WITH TIME ZONE,
                status VARCHAR(20) NOT NULL DEFAULT 'active',
                created_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
                CONSTRAINT uq_vacancy_match_pair UNIQUE (vacancy_id, candidate_user_id)
            );
            """
        )
        op.execute("CREATE INDEX IF NOT EXISTS idx_vmatch_vacancy_id ON vacancy_matches (vacancy_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vmatch_employer_id ON vacancy_matches (employer_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vmatch_candidate_user_id ON vacancy_matches (candidate_user_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vmatch_emp_created ON vacancy_matches (employer_id, created_at);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vmatch_cand_created ON vacancy_matches (candidate_user_id, created_at);")

        op.execute(
            """
            CREATE TABLE IF NOT EXISTS vacancy_chat_messages (
                id UUID PRIMARY KEY,
                match_id UUID NOT NULL REFERENCES vacancy_matches(id) ON DELETE CASCADE,
                sender_side VARCHAR(15) NOT NULL,
                sender_user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
                sender_recruiter_id UUID REFERENCES employer_recruiters(id) ON DELETE SET NULL,
                sender_name VARCHAR(100),
                text TEXT NOT NULL,
                msg_type VARCHAR(20) NOT NULL DEFAULT 'text',
                is_read_by_candidate BOOLEAN NOT NULL DEFAULT FALSE,
                is_read_by_hr BOOLEAN NOT NULL DEFAULT FALSE,
                created_at TIMESTAMP WITH TIME ZONE DEFAULT now()
            );
            """
        )
        op.execute("CREATE INDEX IF NOT EXISTS idx_vchat_match_id ON vacancy_chat_messages (match_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vchat_match_created ON vacancy_chat_messages (match_id, created_at);")

        op.execute(
            """
            CREATE TABLE IF NOT EXISTS vacancy_reports (
                id UUID PRIMARY KEY,
                vacancy_id UUID NOT NULL REFERENCES vacancies(id) ON DELETE CASCADE,
                reporter_user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                reason VARCHAR(500) NOT NULL,
                status reportstatus NOT NULL DEFAULT 'pending',
                resolved_by INTEGER REFERENCES admins(id) ON DELETE SET NULL,
                created_at TIMESTAMP WITH TIME ZONE DEFAULT now(),
                CONSTRAINT uq_vacancy_report_pair UNIQUE (vacancy_id, reporter_user_id)
            );
            """
        )
        op.execute("CREATE INDEX IF NOT EXISTS idx_vreport_vacancy_id ON vacancy_reports (vacancy_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vreport_reporter_user_id ON vacancy_reports (reporter_user_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vreport_status ON vacancy_reports (status);")

        # 4. Расширение employer_profile_access + частичные уникальные индексы
        op.execute("ALTER TABLE employer_profile_access ADD COLUMN IF NOT EXISTS vacancy_id UUID REFERENCES vacancies(id) ON DELETE SET NULL;")
        op.execute("ALTER TABLE employer_profile_access ADD COLUMN IF NOT EXISTS vacancy_match_id UUID REFERENCES vacancy_matches(id) ON DELETE SET NULL;")
        op.execute("ALTER TABLE employer_profile_access ADD COLUMN IF NOT EXISTS source VARCHAR(20) NOT NULL DEFAULT 'admin_grant';")
        op.execute("CREATE INDEX IF NOT EXISTS idx_epa_vacancy_id ON employer_profile_access (vacancy_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_epa_vacancy_match_id ON employer_profile_access (vacancy_match_id);")

        op.execute("ALTER TABLE employer_profile_access DROP CONSTRAINT IF EXISTS uq_employer_profile_access_pair;")
        op.execute("DROP INDEX IF EXISTS uq_employer_profile_access_pair;")

        op.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_epa_legacy_pair
            ON employer_profile_access (employer_id, profile_id)
            WHERE vacancy_id IS NULL;
            """
        )
        op.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS uq_epa_vacancy_pair
            ON employer_profile_access (employer_id, profile_id, vacancy_id)
            WHERE vacancy_id IS NOT NULL;
            """
        )

        # 5. Системные настройки (idempotent)
        op.execute(
            """
            INSERT INTO system_settings (key, value, description)
            VALUES ('vacancies_premoderation', 'false', 'Включить обязательную премодерацию новых и изменённых вакансий HR')
            ON CONFLICT (key) DO NOTHING;
            """
        )
        op.execute(
            """
            INSERT INTO system_settings (key, value, description)
            VALUES ('default_hr_max_active_vacancies', '3', 'Лимит активных вакансий компании по умолчанию (или после истечения тарифа)')
            ON CONFLICT (key) DO NOTHING;
            """
        )
        op.execute(
            """
            INSERT INTO system_settings (key, value, description)
            VALUES ('default_hr_daily_likes_limit', '30', 'Дневной лимит исходящих лайков HR по умолчанию (или после истечения тарифа)')
            ON CONFLICT (key) DO NOTHING;
            """
        )
        op.execute(
            """
            INSERT INTO system_settings (key, value, description)
            VALUES ('student_daily_vacancy_likes_limit', '10', 'Дневной лимит исходящих откликов студента на вакансии (без Premium)')
            ON CONFLICT (key) DO NOTHING;
            """
        )
    else:
        # SQLite
        emp_cols = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info('employers')").fetchall()}
        if "max_active_vacancies" not in emp_cols:
            op.execute("ALTER TABLE employers ADD COLUMN max_active_vacancies INTEGER NOT NULL DEFAULT 3;")
        if "daily_likes_limit" not in emp_cols:
            op.execute("ALTER TABLE employers ADD COLUMN daily_likes_limit INTEGER NOT NULL DEFAULT 30;")
        if "tariff_name" not in emp_cols:
            op.execute("ALTER TABLE employers ADD COLUMN tariff_name VARCHAR(30) NOT NULL DEFAULT 'free';")
        if "tariff_until" not in emp_cols:
            op.execute("ALTER TABLE employers ADD COLUMN tariff_until DATETIME;")
        if "logo_url" not in emp_cols:
            op.execute("ALTER TABLE employers ADD COLUMN logo_url VARCHAR(300);")

        op.execute(
            """
            CREATE TABLE IF NOT EXISTS employer_recruiters (
                id VARCHAR(36) PRIMARY KEY,
                employer_id INTEGER NOT NULL REFERENCES employers(id) ON DELETE CASCADE,
                tg_user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                display_name VARCHAR(100) NOT NULL,
                role VARCHAR(30) NOT NULL DEFAULT 'recruiter',
                is_active BOOLEAN NOT NULL DEFAULT 1,
                linked_via VARCHAR(20) NOT NULL DEFAULT 'invite',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT uq_employer_recruiter_pair UNIQUE (employer_id, tg_user_id)
            );
            """
        )
        op.execute("CREATE INDEX IF NOT EXISTS idx_employer_recruiters_employer_id ON employer_recruiters (employer_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_employer_recruiters_tg_user_id ON employer_recruiters (tg_user_id);")

        op.execute(
            """
            CREATE TABLE IF NOT EXISTS employer_invite_tokens (
                id VARCHAR(36) PRIMARY KEY,
                employer_id INTEGER NOT NULL REFERENCES employers(id) ON DELETE CASCADE,
                token VARCHAR(64) NOT NULL UNIQUE,
                created_by_admin_id INTEGER REFERENCES admins(id) ON DELETE SET NULL,
                max_uses INTEGER NOT NULL DEFAULT 1,
                uses_count INTEGER NOT NULL DEFAULT 0,
                expires_at DATETIME NOT NULL,
                is_active BOOLEAN NOT NULL DEFAULT 1,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        op.execute("CREATE INDEX IF NOT EXISTS idx_employer_invite_tokens_employer_id ON employer_invite_tokens (employer_id);")
        op.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_employer_invite_tokens_token ON employer_invite_tokens (token);")

        op.execute(
            """
            CREATE TABLE IF NOT EXISTS vacancies (
                id VARCHAR(36) PRIMARY KEY,
                employer_id INTEGER NOT NULL REFERENCES employers(id) ON DELETE CASCADE,
                responsible_recruiter_id VARCHAR(36) REFERENCES employer_recruiters(id) ON DELETE SET NULL,
                title VARCHAR(200) NOT NULL,
                direction VARCHAR(50) NOT NULL DEFAULT 'it',
                employment_type VARCHAR(30) NOT NULL DEFAULT 'internship',
                work_format VARCHAR(30) NOT NULL DEFAULT 'remote',
                city VARCHAR(100),
                salary_min INTEGER,
                salary_max INTEGER,
                is_paid BOOLEAN NOT NULL DEFAULT 1,
                salary_comment VARCHAR(120),
                required_skills TEXT NOT NULL DEFAULT '[]',
                target_min_year INTEGER,
                target_max_year INTEGER,
                short_pitch VARCHAR(300) NOT NULL,
                description TEXT NOT NULL,
                status VARCHAR(20) NOT NULL DEFAULT 'active',
                moderation_note TEXT,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                updated_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                published_at DATETIME
            );
            """
        )
        op.execute("CREATE INDEX IF NOT EXISTS idx_vacancies_employer_id ON vacancies (employer_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vacancies_status ON vacancies (status);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vacancies_status_published ON vacancies (status, published_at);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vacancies_employer_status ON vacancies (employer_id, status);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vacancies_filters ON vacancies (direction, work_format, employment_type);")

        op.execute(
            """
            CREATE TABLE IF NOT EXISTS vacancy_swipes (
                id VARCHAR(36) PRIMARY KEY,
                vacancy_id VARCHAR(36) NOT NULL REFERENCES vacancies(id) ON DELETE CASCADE,
                employer_id INTEGER NOT NULL REFERENCES employers(id) ON DELETE CASCADE,
                candidate_user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                actor_side VARCHAR(15) NOT NULL,
                actor_recruiter_id VARCHAR(36) REFERENCES employer_recruiters(id) ON DELETE SET NULL,
                action VARCHAR(15) NOT NULL,
                comment VARCHAR(300),
                is_response_to_incoming BOOLEAN NOT NULL DEFAULT 0,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT uq_vacancy_swipe_side UNIQUE (vacancy_id, candidate_user_id, actor_side)
            );
            """
        )
        op.execute("CREATE INDEX IF NOT EXISTS idx_vswipe_vacancy_id ON vacancy_swipes (vacancy_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vswipe_employer_id ON vacancy_swipes (employer_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vswipe_candidate_user_id ON vacancy_swipes (candidate_user_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vswipe_hr_quota ON vacancy_swipes (employer_id, actor_side, action, created_at);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vswipe_cand_quota ON vacancy_swipes (candidate_user_id, actor_side, action, is_response_to_incoming, created_at);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vswipe_incoming_hr ON vacancy_swipes (vacancy_id, actor_side, action, created_at);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vswipe_incoming_cand ON vacancy_swipes (candidate_user_id, actor_side, action, created_at);")

        op.execute(
            """
            CREATE TABLE IF NOT EXISTS vacancy_matches (
                id VARCHAR(36) PRIMARY KEY,
                vacancy_id VARCHAR(36) NOT NULL REFERENCES vacancies(id) ON DELETE CASCADE,
                employer_id INTEGER NOT NULL REFERENCES employers(id) ON DELETE CASCADE,
                candidate_user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                candidate_tg_approved BOOLEAN NOT NULL DEFAULT 0,
                hr_tg_approved BOOLEAN NOT NULL DEFAULT 0,
                tg_unlocked_at DATETIME,
                status VARCHAR(20) NOT NULL DEFAULT 'active',
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT uq_vacancy_match_pair UNIQUE (vacancy_id, candidate_user_id)
            );
            """
        )
        op.execute("CREATE INDEX IF NOT EXISTS idx_vmatch_vacancy_id ON vacancy_matches (vacancy_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vmatch_employer_id ON vacancy_matches (employer_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vmatch_candidate_user_id ON vacancy_matches (candidate_user_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vmatch_emp_created ON vacancy_matches (employer_id, created_at);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vmatch_cand_created ON vacancy_matches (candidate_user_id, created_at);")

        op.execute(
            """
            CREATE TABLE IF NOT EXISTS vacancy_chat_messages (
                id VARCHAR(36) PRIMARY KEY,
                match_id VARCHAR(36) NOT NULL REFERENCES vacancy_matches(id) ON DELETE CASCADE,
                sender_side VARCHAR(15) NOT NULL,
                sender_user_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
                sender_recruiter_id VARCHAR(36) REFERENCES employer_recruiters(id) ON DELETE SET NULL,
                sender_name VARCHAR(100),
                text TEXT NOT NULL,
                msg_type VARCHAR(20) NOT NULL DEFAULT 'text',
                is_read_by_candidate BOOLEAN NOT NULL DEFAULT 0,
                is_read_by_hr BOOLEAN NOT NULL DEFAULT 0,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP
            );
            """
        )
        op.execute("CREATE INDEX IF NOT EXISTS idx_vchat_match_id ON vacancy_chat_messages (match_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vchat_match_created ON vacancy_chat_messages (match_id, created_at);")

        op.execute(
            """
            CREATE TABLE IF NOT EXISTS vacancy_reports (
                id VARCHAR(36) PRIMARY KEY,
                vacancy_id VARCHAR(36) NOT NULL REFERENCES vacancies(id) ON DELETE CASCADE,
                reporter_user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                reason VARCHAR(500) NOT NULL,
                status VARCHAR(20) NOT NULL DEFAULT 'pending',
                resolved_by INTEGER REFERENCES admins(id) ON DELETE SET NULL,
                created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
                CONSTRAINT uq_vacancy_report_pair UNIQUE (vacancy_id, reporter_user_id)
            );
            """
        )
        op.execute("CREATE INDEX IF NOT EXISTS idx_vreport_vacancy_id ON vacancy_reports (vacancy_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vreport_reporter_user_id ON vacancy_reports (reporter_user_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_vreport_status ON vacancy_reports (status);")

        epa_cols = {row[1] for row in conn.exec_driver_sql("PRAGMA table_info('employer_profile_access')").fetchall()}
        if "vacancy_id" not in epa_cols:
            op.execute("ALTER TABLE employer_profile_access ADD COLUMN vacancy_id VARCHAR(36) REFERENCES vacancies(id) ON DELETE SET NULL;")
        if "vacancy_match_id" not in epa_cols:
            op.execute("ALTER TABLE employer_profile_access ADD COLUMN vacancy_match_id VARCHAR(36) REFERENCES vacancy_matches(id) ON DELETE SET NULL;")
        if "source" not in epa_cols:
            op.execute("ALTER TABLE employer_profile_access ADD COLUMN source VARCHAR(20) NOT NULL DEFAULT 'admin_grant';")
        op.execute("CREATE INDEX IF NOT EXISTS idx_epa_vacancy_id ON employer_profile_access (vacancy_id);")
        op.execute("CREATE INDEX IF NOT EXISTS idx_epa_vacancy_match_id ON employer_profile_access (vacancy_match_id);")

        try:
            op.execute("DROP INDEX IF EXISTS uq_employer_profile_access_pair;")
        except Exception:
            pass
        op.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_epa_legacy_pair "
            "ON employer_profile_access (employer_id, profile_id) "
            "WHERE vacancy_id IS NULL;"
        )
        op.execute(
            "CREATE UNIQUE INDEX IF NOT EXISTS uq_epa_vacancy_pair "
            "ON employer_profile_access (employer_id, profile_id, vacancy_id) "
            "WHERE vacancy_id IS NOT NULL;"
        )

        op.execute(
            "INSERT OR IGNORE INTO system_settings (key, value, description) "
            "VALUES ('vacancies_premoderation', 'false', 'Включить обязательную премодерацию новых и изменённых вакансий HR');"
        )
        op.execute(
            "INSERT OR IGNORE INTO system_settings (key, value, description) "
            "VALUES ('default_hr_max_active_vacancies', '3', 'Лимит активных вакансий компании по умолчанию (или после истечения тарифа)');"
        )
        op.execute(
            "INSERT OR IGNORE INTO system_settings (key, value, description) "
            "VALUES ('default_hr_daily_likes_limit', '30', 'Дневной лимит исходящих лайков HR по умолчанию (или после истечения тарифа)');"
        )
        op.execute(
            "INSERT OR IGNORE INTO system_settings (key, value, description) "
            "VALUES ('student_daily_vacancy_likes_limit', '10', 'Дневной лимит исходящих откликов студента на вакансии (без Premium)');"
        )


def downgrade() -> None:
    conn = op.get_bind()
    is_pg = conn.dialect.name == "postgresql"

    if is_pg:
        op.execute(
            "DELETE FROM system_settings WHERE key IN "
            "('vacancies_premoderation', 'default_hr_max_active_vacancies', "
            "'default_hr_daily_likes_limit', 'student_daily_vacancy_likes_limit');"
        )
        op.execute("DROP INDEX IF EXISTS uq_epa_vacancy_pair;")
        op.execute("DROP INDEX IF EXISTS uq_epa_legacy_pair;")
        op.execute("DROP INDEX IF EXISTS idx_epa_vacancy_match_id;")
        op.execute("DROP INDEX IF EXISTS idx_epa_vacancy_id;")
        op.execute("ALTER TABLE employer_profile_access DROP COLUMN IF EXISTS source;")
        op.execute("ALTER TABLE employer_profile_access DROP COLUMN IF EXISTS vacancy_match_id;")
        op.execute("ALTER TABLE employer_profile_access DROP COLUMN IF EXISTS vacancy_id;")
        op.execute(
            """
            DO $$ BEGIN
                CREATE UNIQUE INDEX IF NOT EXISTS uq_employer_profile_access_pair
                ON employer_profile_access (employer_id, profile_id);
            EXCEPTION WHEN others THEN null;
            END $$;
            """
        )

        op.execute("DROP TABLE IF EXISTS vacancy_reports CASCADE;")
        op.execute("DROP TABLE IF EXISTS vacancy_chat_messages CASCADE;")
        op.execute("DROP TABLE IF EXISTS vacancy_matches CASCADE;")
        op.execute("DROP TABLE IF EXISTS vacancy_swipes CASCADE;")
        op.execute("DROP TABLE IF EXISTS vacancies CASCADE;")
        op.execute("DROP TABLE IF EXISTS employer_invite_tokens CASCADE;")
        op.execute("DROP TABLE IF EXISTS employer_recruiters CASCADE;")

        op.execute("ALTER TABLE employers DROP COLUMN IF EXISTS logo_url;")
        op.execute("ALTER TABLE employers DROP COLUMN IF EXISTS tariff_until;")
        op.execute("ALTER TABLE employers DROP COLUMN IF EXISTS tariff_name;")
        op.execute("ALTER TABLE employers DROP COLUMN IF EXISTS daily_likes_limit;")
        op.execute("ALTER TABLE employers DROP COLUMN IF EXISTS max_active_vacancies;")
    else:
        op.execute(
            "DELETE FROM system_settings WHERE key IN "
            "('vacancies_premoderation', 'default_hr_max_active_vacancies', "
            "'default_hr_daily_likes_limit', 'student_daily_vacancy_likes_limit');"
        )
        op.execute("DROP INDEX IF EXISTS uq_epa_vacancy_pair;")
        op.execute("DROP INDEX IF EXISTS uq_epa_legacy_pair;")
        op.execute("DROP INDEX IF EXISTS idx_epa_vacancy_match_id;")
        op.execute("DROP INDEX IF EXISTS idx_epa_vacancy_id;")
        for col_name in ("source", "vacancy_match_id", "vacancy_id"):
            try:
                op.execute(f"ALTER TABLE employer_profile_access DROP COLUMN {col_name};")
            except Exception:
                pass
        try:
            op.execute(
                "CREATE UNIQUE INDEX IF NOT EXISTS uq_employer_profile_access_pair "
                "ON employer_profile_access (employer_id, profile_id);"
            )
        except Exception:
            pass

        for tbl in (
            "vacancy_reports",
            "vacancy_chat_messages",
            "vacancy_matches",
            "vacancy_swipes",
            "vacancies",
            "employer_invite_tokens",
            "employer_recruiters",
        ):
            op.execute(f"DROP TABLE IF EXISTS {tbl};")

        for col_name in ("logo_url", "tariff_until", "tariff_name", "daily_likes_limit", "max_active_vacancies"):
            try:
                op.execute(f"ALTER TABLE employers DROP COLUMN {col_name};")
            except Exception:
                pass
