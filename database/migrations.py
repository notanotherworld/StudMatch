"""
Автоматическая синхронизация схемы базы данных при старте приложения.
Гарантирует наличие всех колонок (включая is_fake, auto_match_mode, career_*)
без блокировки event loop и сбоев Alembic.
"""
import logging
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from database.campus_seed import upgrade_campuses

logger = logging.getLogger(__name__)

MIGRATION_STATEMENTS = [
    # 011_dual_profiles
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS career_avatar_file_id VARCHAR(200);",
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS career_goal TEXT;",
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS career_skills INTEGER[];",
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS career_custom_skills TEXT;",
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS career_portfolio_url VARCHAR(300);",
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS career_work_format VARCHAR(50);",
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS career_is_complete BOOLEAN DEFAULT FALSE;",
    # 012_fake_users
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS is_fake BOOLEAN DEFAULT FALSE;",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS auto_match_mode VARCHAR(20) DEFAULT 'instant';",
    # 013_targeted_broadcasts
    "ALTER TABLE broadcast_logs ADD COLUMN IF NOT EXISTS target_filters TEXT;",
    "ALTER TABLE broadcast_logs ADD COLUMN IF NOT EXISTS photo_url VARCHAR(300);",
    "ALTER TABLE broadcast_logs ADD COLUMN IF NOT EXISTS button_text VARCHAR(100);",
    "ALTER TABLE broadcast_logs ADD COLUMN IF NOT EXISTS button_url VARCHAR(500);",
    "ALTER TABLE broadcast_logs ADD COLUMN IF NOT EXISTS scheduled_at TIMESTAMP WITH TIME ZONE;",
    "ALTER TABLE broadcast_logs ADD COLUMN IF NOT EXISTS status VARCHAR(20) DEFAULT 'completed';",
    # 014_delete_legacy_mock_profiles (полное каскадное удаление старых тестовых анкет 900000001..900000010)
    "UPDATE users SET referrer_id = NULL WHERE referrer_id BETWEEN 900000001 AND 900000010;",
    "DELETE FROM swipes WHERE from_user_id BETWEEN 900000001 AND 900000010 OR to_user_id BETWEEN 900000001 AND 900000010;",
    "DELETE FROM matches WHERE user1_id BETWEEN 900000001 AND 900000010 OR user2_id BETWEEN 900000001 AND 900000010;",
    "DELETE FROM achievements WHERE user_id BETWEEN 900000001 AND 900000010;",
    "DELETE FROM payments WHERE user_id BETWEEN 900000001 AND 900000010;",
    "DELETE FROM reports WHERE reporter_id BETWEEN 900000001 AND 900000010 OR reported_id BETWEEN 900000001 AND 900000010;",
    "DELETE FROM data_export_requests WHERE user_id BETWEEN 900000001 AND 900000010;",
    "DELETE FROM email_tokens WHERE user_id BETWEEN 900000001 AND 900000010;",
    "DELETE FROM promo_activations WHERE user_id BETWEEN 900000001 AND 900000010;",
    "DELETE FROM profiles WHERE user_id BETWEEN 900000001 AND 900000010;",
    "DELETE FROM users WHERE id BETWEEN 900000001 AND 900000010;",
    # 015_profile_multi_media (до 3 фото и 1 видео в профиле)
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS photos TEXT[];",
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS video_file_id VARCHAR(200);",
    # 016_emergency_shield_settings (параметры экстренной остановки и защиты от атак)
    "INSERT INTO system_settings (key, value, description) VALUES ('emergency_mode', 'false', 'Экстренная остановка бота') ON CONFLICT (key) DO NOTHING;",
    "INSERT INTO system_settings (key, value, description) VALUES ('freeze_registrations', 'false', 'Заморозка новых регистраций') ON CONFLICT (key) DO NOTHING;",
    "INSERT INTO system_settings (key, value, description) VALUES ('anti_flood_strict', 'false', 'Усиленный режим защиты от атак и флуда') ON CONFLICT (key) DO NOTHING;",
    "INSERT INTO system_settings (key, value, description) VALUES ('emergency_message', '🚨 <b>Сервер временно недоступен</b>\n\nВключён режим защиты от перегрузки. Мы восстановим доступ в ближайшее время!', 'Сообщение при экстренной остановке') ON CONFLICT (key) DO NOTHING;",
    # 017_flood_ban_tracking (учёт спамеров и банов за флуд)
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS flood_ban_count INT DEFAULT 0;",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS is_flagged_spammer BOOLEAN DEFAULT FALSE;",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_banned_at TIMESTAMP WITH TIME ZONE;",
    # 019_add_premium_until (премиум-подписка студентов)
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS premium_until TIMESTAMP WITH TIME ZONE;",
    # 020_promo_codes_guaranteed
    """
    CREATE TABLE IF NOT EXISTS promo_codes (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        code VARCHAR(50) UNIQUE NOT NULL,
        reward_type VARCHAR(30) NOT NULL,
        reward_value INT NOT NULL DEFAULT 1,
        max_activations INT NOT NULL DEFAULT 0,
        activations_count INT NOT NULL DEFAULT 0,
        expires_at TIMESTAMP WITH TIME ZONE,
        is_active BOOLEAN NOT NULL DEFAULT TRUE,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
    );
    """,
    """
    CREATE TABLE IF NOT EXISTS promo_activations (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        promo_id UUID NOT NULL REFERENCES promo_codes(id) ON DELETE CASCADE,
        user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        activated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
        CONSTRAINT uq_user_promo UNIQUE (user_id, promo_id)
    );
    """,
    # 021_profile_age_and_feed_filters
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS age INT;",
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS filter_min_age INT DEFAULT 18;",
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS filter_max_age INT DEFAULT 60;",
    "ALTER TABLE profiles ALTER COLUMN filter_min_age SET DEFAULT 18;",
    "ALTER TABLE profiles ALTER COLUMN filter_max_age SET DEFAULT 60;",
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS filter_min_year INT DEFAULT 1;",
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS filter_max_year INT DEFAULT 6;",
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS filter_major VARCHAR(200);",
    # 022_employer_candidate_status_and_notes
    "ALTER TABLE employer_profile_access ADD COLUMN IF NOT EXISTS status VARCHAR(20) DEFAULT 'new';",
    "ALTER TABLE employer_profile_access ADD COLUMN IF NOT EXISTS hr_comment TEXT;",
    "ALTER TABLE employer_profile_access ADD COLUMN IF NOT EXISTS hr_rating INT DEFAULT 0;",
    "ALTER TABLE employer_profile_access ADD COLUMN IF NOT EXISTS hr_recommendation VARCHAR(30);",
    "ALTER TABLE employer_profile_access ADD COLUMN IF NOT EXISTS hr_tags TEXT;",
    # 023_employer_requests
    """
    CREATE TABLE IF NOT EXISTS employer_requests (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        employer_id INT NOT NULL REFERENCES employers(id) ON DELETE CASCADE,
        title VARCHAR(255) NOT NULL,
        direction VARCHAR(100) DEFAULT 'IT / Разработка',
        skills_required TEXT,
        work_format VARCHAR(50) DEFAULT 'Любой',
        candidates_count INT DEFAULT 5,
        comment TEXT,
        status VARCHAR(30) DEFAULT 'pending',
        created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
        updated_at TIMESTAMP WITH TIME ZONE
    );
    """,
    # 024_add_enum_values (добавление новых типов достижений и тарифов в enum-типы PostgreSQL)
    "ALTER TYPE achievementtype ADD VALUE IF NOT EXISTS 'case_participant';",
    "ALTER TYPE achievementtype ADD VALUE IF NOT EXISTS 'place_3';",
    "ALTER TYPE achievementtype ADD VALUE IF NOT EXISTS 'place_2';",
    "ALTER TYPE achievementtype ADD VALUE IF NOT EXISTS 'place_1';",
    "ALTER TYPE achievementtype ADD VALUE IF NOT EXISTS 'volunteer';",
    "ALTER TYPE achievementtype ADD VALUE IF NOT EXISTS 'internship';",
    "ALTER TYPE achievementtype ADD VALUE IF NOT EXISTS 'forum_attender';",
    "ALTER TYPE achievementtype ADD VALUE IF NOT EXISTS 'forum_speaker';",
    "ALTER TYPE paymentproduct ADD VALUE IF NOT EXISTS 'superlike_1';",
    "ALTER TYPE paymentproduct ADD VALUE IF NOT EXISTS 'superlike_5';",
    # 025_swipe_modes_and_recycling (режимы свайпов и умный ресайклинг анкет)
    """
    DO $$ 
    BEGIN 
        IF NOT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='swipes' AND column_name='mode') THEN 
            ALTER TABLE swipes ADD COLUMN mode modeenum NOT NULL DEFAULT 'dating'; 
        END IF; 
        UPDATE swipes SET mode = 'dating' WHERE mode IS NULL;
        
        ALTER TABLE swipes DROP CONSTRAINT IF EXISTS uq_swipe_pair;
        ALTER TABLE swipes DROP CONSTRAINT IF EXISTS uq_swipe_pair_mode;
    END $$;
    """,
    "CREATE INDEX IF NOT EXISTS idx_swipes_viewer_mode_action_created ON swipes (from_user_id, mode, action, created_at);",
    "CREATE INDEX IF NOT EXISTS idx_swipes_target_mode_action ON swipes (to_user_id, mode, action);",
    # 026_in_app_chat_and_telegram_reveal
    "ALTER TABLE matches ADD COLUMN IF NOT EXISTS user1_tg_approved BOOLEAN DEFAULT FALSE;",
    "ALTER TABLE matches ADD COLUMN IF NOT EXISTS user2_tg_approved BOOLEAN DEFAULT FALSE;",
    "ALTER TABLE matches ADD COLUMN IF NOT EXISTS tg_unlocked_at TIMESTAMP WITH TIME ZONE;",
    """
    CREATE TABLE IF NOT EXISTS chat_messages (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        match_id UUID NOT NULL REFERENCES matches(id) ON DELETE CASCADE,
        sender_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        text TEXT NOT NULL,
        msg_type VARCHAR(20) NOT NULL DEFAULT 'text',
        is_read BOOLEAN NOT NULL DEFAULT FALSE,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_chat_messages_match_created ON chat_messages (match_id, created_at);",
    # 027_add_last_active_at
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_active_at TIMESTAMP WITH TIME ZONE;",
    # 028_user_privacy_settings
    """
    CREATE TABLE IF NOT EXISTS user_privacy_settings (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id BIGINT NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
        online_visibility VARCHAR(20) NOT NULL DEFAULT 'all',
        message_permission VARCHAR(20) NOT NULL DEFAULT 'matches',
        allow_employer_access BOOLEAN NOT NULL DEFAULT TRUE,
        hide_age BOOLEAN NOT NULL DEFAULT FALSE,
        hide_course BOOLEAN NOT NULL DEFAULT FALSE,
        hide_email BOOLEAN NOT NULL DEFAULT FALSE,
        private_photos TEXT[] DEFAULT '{}',
        created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
        updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_user_privacy_user_id ON user_privacy_settings (user_id);",
    # 029_support_tickets
    """
    DO $$ 
    BEGIN 
        IF NOT EXISTS (SELECT 1 FROM pg_type WHERE typname = 'ticketstatus') THEN
            CREATE TYPE ticketstatus AS ENUM ('open', 'in_progress', 'resolved', 'closed');
        END IF;
    END $$;
    """,
    """
    CREATE TABLE IF NOT EXISTS support_tickets (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        category VARCHAR(50) NOT NULL DEFAULT 'other',
        subject VARCHAR(200),
        message TEXT NOT NULL,
        screenshot_url VARCHAR(500),
        device_info TEXT,
        status ticketstatus NOT NULL DEFAULT 'open',
        admin_reply TEXT,
        resolved_by INTEGER REFERENCES admins(id) ON DELETE SET NULL,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
        updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
        resolved_at TIMESTAMP WITH TIME ZONE
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_support_tickets_user_id ON support_tickets (user_id);",
    "CREATE INDEX IF NOT EXISTS idx_support_tickets_status ON support_tickets (status);",
    "CREATE INDEX IF NOT EXISTS idx_support_tickets_created_at ON support_tickets (created_at);",
    # 026_projects_mode_and_tables
    "ALTER TYPE modeenum ADD VALUE IF NOT EXISTS 'projects';",
    """
    CREATE TABLE IF NOT EXISTS projects (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        title VARCHAR(200) NOT NULL,
        pitch VARCHAR(300) NOT NULL,
        description TEXT NOT NULL,
        stage VARCHAR(50) NOT NULL DEFAULT 'idea',
        required_roles VARCHAR[],
        conditions VARCHAR(100),
        demo_url VARCHAR(300),
        pitchdeck_url TEXT,
        cover_url VARCHAR(300),
        is_active BOOLEAN NOT NULL DEFAULT true,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
        updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_projects_user_id ON projects (user_id);",
    "CREATE INDEX IF NOT EXISTS idx_projects_active_created ON projects (is_active, created_at);",
    "CREATE INDEX IF NOT EXISTS idx_projects_stage ON projects (stage);",
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS project_role VARCHAR(100);",
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS project_skills TEXT;",
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS project_bio TEXT;",
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS project_is_complete BOOLEAN DEFAULT FALSE;",
    "ALTER TABLE swipes ADD COLUMN IF NOT EXISTS to_project_id UUID REFERENCES projects(id) ON DELETE CASCADE;",
    "CREATE INDEX IF NOT EXISTS idx_swipes_to_project_id ON swipes (to_project_id);",
    "CREATE TABLE IF NOT EXISTS student_proofs (id VARCHAR(32) PRIMARY KEY, user_id BIGINT NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE, university_id INTEGER, ext VARCHAR(4) NOT NULL, content BYTEA NOT NULL, created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP);",
    "CREATE TABLE IF NOT EXISTS card_views (id VARCHAR(32) PRIMARY KEY, viewer_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE, candidate_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE, mode VARCHAR(16) NOT NULL, seen_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP);",
    "CREATE INDEX IF NOT EXISTS ix_card_views_mode_time ON card_views(mode, seen_at);",
    "CREATE TABLE IF NOT EXISTS first_matches (user_id BIGINT REFERENCES users(id) ON DELETE CASCADE, mode VARCHAR(16), matched_at TIMESTAMPTZ NOT NULL, PRIMARY KEY(user_id, mode));",
    "CREATE TABLE IF NOT EXISTS deck_deliveries (viewer_id BIGINT REFERENCES users(id) ON DELETE CASCADE, mode VARCHAR(16), candidate_id BIGINT REFERENCES users(id) ON DELETE CASCADE, PRIMARY KEY(viewer_id, mode, candidate_id));",
    "CREATE INDEX IF NOT EXISTS ix_deck_reach ON deck_deliveries(candidate_id, mode);",
    # 037_skip_cooldown
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS first_completed_at TIMESTAMPTZ;",
    "ALTER TABLE swipes ADD COLUMN IF NOT EXISTS skip_count INTEGER NOT NULL DEFAULT 1;",
    "ALTER TABLE matches ADD COLUMN IF NOT EXISTS project_id UUID REFERENCES projects(id) ON DELETE SET NULL;",
    "CREATE INDEX IF NOT EXISTS idx_matches_project_id ON matches (project_id);",
    # 027_internal_economy_and_shop
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS credits_balance INT DEFAULT 0;",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS streak_days INT DEFAULT 0;",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_streak_date TIMESTAMP WITH TIME ZONE;",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS streak_freeze_count INT DEFAULT 0;",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS equipped_frame VARCHAR(50);",
    """
    CREATE TABLE IF NOT EXISTS shop_items (
        id SERIAL PRIMARY KEY,
        code VARCHAR(50) UNIQUE NOT NULL,
        title VARCHAR(100) NOT NULL,
        description TEXT,
        category VARCHAR(30) NOT NULL DEFAULT 'consumable',
        price_credits INT NOT NULL DEFAULT 0,
        price_rub INT,
        icon VARCHAR(20) DEFAULT '🛍',
        bonus_type VARCHAR(50),
        bonus_value INT DEFAULT 1,
        duration_days INT,
        is_active BOOLEAN NOT NULL DEFAULT TRUE,
        sort_order INT DEFAULT 0,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_shop_items_category ON shop_items (category);",
    """
    CREATE TABLE IF NOT EXISTS economy_transactions (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        amount INT NOT NULL,
        balance_after INT NOT NULL,
        tx_type VARCHAR(30) NOT NULL,
        reference_id VARCHAR(100),
        description VARCHAR(255) NOT NULL,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_econ_tx_user_created ON economy_transactions (user_id, created_at);",
    "CREATE INDEX IF NOT EXISTS idx_econ_tx_type ON economy_transactions (tx_type);",
    """
    CREATE TABLE IF NOT EXISTS user_daily_quests (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        quest_date TIMESTAMP WITH TIME ZONE NOT NULL,
        quest_key VARCHAR(50) NOT NULL,
        current_progress INT DEFAULT 0,
        target_progress INT NOT NULL DEFAULT 1,
        reward_credits INT NOT NULL DEFAULT 10,
        is_claimed BOOLEAN NOT NULL DEFAULT FALSE,
        claimed_at TIMESTAMP WITH TIME ZONE,
        CONSTRAINT uq_user_daily_quest UNIQUE (user_id, quest_date, quest_key)
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_daily_quests_user_date ON user_daily_quests (user_id, quest_date);",
    """
    CREATE TABLE IF NOT EXISTS user_permanent_quests (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        quest_key VARCHAR(50) NOT NULL,
        current_progress INT DEFAULT 0,
        target_progress INT NOT NULL DEFAULT 1,
        reward_credits INT NOT NULL DEFAULT 50,
        reward_badge VARCHAR(100),
        is_claimed BOOLEAN NOT NULL DEFAULT FALSE,
        claimed_at TIMESTAMP WITH TIME ZONE,
        CONSTRAINT uq_user_permanent_quest UNIQUE (user_id, quest_key)
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_perm_quests_user ON user_permanent_quests (user_id);",
    """
    CREATE TABLE IF NOT EXISTS user_inventory (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        item_code VARCHAR(50) NOT NULL,
        quantity INT NOT NULL DEFAULT 1,
        expires_at TIMESTAMP WITH TIME ZONE,
        is_equipped BOOLEAN NOT NULL DEFAULT FALSE,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_inventory_user_code ON user_inventory (user_id, item_code);",
    # Начальный посев товаров в магазин
    """
    INSERT INTO shop_items (code, title, description, category, price_credits, price_rub, icon, bonus_type, bonus_value, duration_days, sort_order)
    VALUES
        ('superlike_1', '⭐️ Суперлайк', 'Мгновенное уведомление с вашим сообщением прямо на экран', 'consumable', 15, NULL, '⭐️', 'superlike', 1, NULL, 10),
        ('superlike_5', '⭐️ Пакет 5 суперлайков', 'Выгодный пакет из 5 суперлайков', 'consumable', 65, NULL, '⭐️', 'superlike', 5, NULL, 20),
        ('rewind', '🔄 «Шпора» (Откат свайпа)', 'Возможность отменить последний случайный дизлайк или пропуск', 'consumable', 10, NULL, '🔄', 'rewind', 1, NULL, 30),
        ('boost_24h', '⚡️ Буст анкеты 24ч', 'Показ анкеты первым в ленте на 24 часа', 'consumable', 80, 99, '⚡️', 'boost', 24, NULL, 40),
        ('freeze_streak', '🩺 «Справка от врача»', 'Защита серии посещений: спасает стрик при пропуске одного дня', 'insurance', 25, NULL, '🩺', 'freeze', 1, NULL, 50),
        ('premium_1d', '💎 Премиум 1 день', 'Суточный тест-драйв всех премиум возможностей', 'subscription', 30, NULL, '💎', 'premium', 1, 1, 60),
        ('premium_7d', '💎 Премиум 7 дней', 'Неделя безлимитных лайков, фильтров и режима инкогнито', 'subscription', 120, NULL, '💎', 'premium', 7, 7, 70),
        ('premium_30d', '💎 Премиум 30 дней', 'Месяц максимального комфорта и привилегий', 'subscription', 250, 199, '💎', 'premium', 30, 30, 80),
        ('frame_gold', '🥇 Рамка «Отличник»', 'Золотая статусная рамка профиля на 30 дней', 'cosmetic', 150, NULL, '🥇', 'frame', 1, 30, 90),
        ('frame_headman', '👔 Рамка «Староста»', 'Официальный бейдж лидера на 30 дней', 'cosmetic', 150, NULL, '👔', 'frame', 1, 30, 100),
        ('frame_neon', '🌌 Неоновый стиль', 'Яркий киберпанк градиент карточки на 30 дней', 'cosmetic', 200, NULL, '🌌', 'frame', 1, 30, 110)
    ON CONFLICT (code) DO NOTHING;
    """,
    # 028_credit_packs_and_starter_pack
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS has_bought_starter_pack BOOLEAN DEFAULT FALSE;",
    "ALTER TYPE paymentproduct ADD VALUE IF NOT EXISTS 'starter_pack_99';",
    "ALTER TYPE paymentproduct ADD VALUE IF NOT EXISTS 'credits_100';",
    "ALTER TYPE paymentproduct ADD VALUE IF NOT EXISTS 'credits_300';",
    "ALTER TYPE paymentproduct ADD VALUE IF NOT EXISTS 'credits_700';",
    "ALTER TYPE paymentproduct ADD VALUE IF NOT EXISTS 'credits_1500';",
    "ALTER TYPE paymentproduct ADD VALUE IF NOT EXISTS 'credits_3000';",
    "ALTER TYPE paymentproduct ADD VALUE IF NOT EXISTS 'credits_6000';",
    # 029_fortune_wheel_and_gifts
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_fortune_spin_at TIMESTAMP WITH TIME ZONE;",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS fortune_spins_count INT DEFAULT 0;",
    """
    CREATE TABLE IF NOT EXISTS user_received_gifts (
        id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
        sender_id BIGINT REFERENCES users(id) ON DELETE SET NULL,
        recipient_id BIGINT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        gift_code VARCHAR(50) NOT NULL,
        gift_title VARCHAR(100) NOT NULL,
        gift_icon VARCHAR(20) NOT NULL,
        message VARCHAR(200),
        is_anonymous BOOLEAN DEFAULT FALSE,
        is_pinned BOOLEAN DEFAULT FALSE,
        created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
    );
    """,
    "CREATE INDEX IF NOT EXISTS idx_gifts_recipient_created ON user_received_gifts (recipient_id, created_at);",
    "CREATE INDEX IF NOT EXISTS idx_gifts_sender_created ON user_received_gifts (sender_id, created_at);",
    # 028_fix_projects_swipes_unique_constraint (Раздельные уникальные индексы для анкет и проектов)
    "ALTER TABLE swipes DROP CONSTRAINT IF EXISTS uq_swipe_pair_mode;",
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_swipe_pair_mode_user 
    ON swipes (from_user_id, to_user_id, mode) 
    WHERE to_project_id IS NULL;
    """,
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_project_participants ON swipes (from_user_id, to_user_id, to_project_id) WHERE to_project_id IS NOT NULL;",
    "DO $$ BEGIN IF to_regclass('uq_project_participants') IS NOT NULL THEN DROP INDEX IF EXISTS uq_swipe_pair_project; END IF; END $$;",
    # 030_economy_onboarding_unique_idx (Защита от дублирования разовых наград H4)
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_econ_tx_onboarding 
    ON economy_transactions (user_id, reference_id) 
    WHERE tx_type IN ('onboarding', 'referral');
    """,
    # 031_duolingo_streak_retention_system
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS today_swipes_count INT DEFAULT 0;",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS last_activity_date TIMESTAMP WITH TIME ZONE;",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS streak_broken_at TIMESTAMP WITH TIME ZONE;",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS streak_repair_available BOOLEAN DEFAULT FALSE;",
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS streak_milestones_claimed INT[];",
    # 032_audit_remediation: product_code, matches/employer unique indexes, деактивация premium_1d в PG
    "ALTER TABLE payments ADD COLUMN IF NOT EXISTS product_code VARCHAR(100);",
    "UPDATE shop_items SET is_active = FALSE WHERE code = 'premium_1d';",

    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_matches_pair_mode
    ON matches (LEAST(user1_id, user2_id), GREATEST(user1_id, user2_id), mode)
    WHERE project_id IS NULL;
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_matches_pair_project
    ON matches (LEAST(user1_id, user2_id), GREATEST(user1_id, user2_id), project_id)
    WHERE project_id IS NOT NULL;
    """,
    # 033_multi_bot_source_bot_id (идентификатор зеркала-бота, через который пришёл пользователь)
    "ALTER TABLE users ADD COLUMN IF NOT EXISTS source_bot_id BIGINT;",
    "CREATE INDEX IF NOT EXISTS idx_users_source_bot_id ON users (source_bot_id);",
    # 034_hr_vacancies_matching (тарифы HR, рекрутеры, инвайты, вакансии, свайпы, мэтчи, чат, жалобы)
    "ALTER TABLE employers ADD COLUMN IF NOT EXISTS max_active_vacancies INTEGER NOT NULL DEFAULT 3;",
    "ALTER TABLE employers ADD COLUMN IF NOT EXISTS daily_likes_limit INTEGER NOT NULL DEFAULT 30;",
    "ALTER TABLE employers ADD COLUMN IF NOT EXISTS tariff_name VARCHAR(30) NOT NULL DEFAULT 'free';",
    "ALTER TABLE employers ADD COLUMN IF NOT EXISTS tariff_until TIMESTAMP WITH TIME ZONE;",
    "ALTER TABLE employers ADD COLUMN IF NOT EXISTS logo_url VARCHAR(300);",
    """
    DO $$ BEGIN
        CREATE TYPE reportstatus AS ENUM ('pending', 'resolved', 'dismissed');
    EXCEPTION WHEN duplicate_object THEN null;
    END $$;
    """,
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
    """,
    "CREATE INDEX IF NOT EXISTS idx_employer_recruiters_employer_id ON employer_recruiters (employer_id);",
    "CREATE INDEX IF NOT EXISTS idx_employer_recruiters_tg_user_id ON employer_recruiters (tg_user_id);",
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
    """,
    "CREATE INDEX IF NOT EXISTS idx_employer_invite_tokens_employer_id ON employer_invite_tokens (employer_id);",
    "CREATE UNIQUE INDEX IF NOT EXISTS idx_employer_invite_tokens_token ON employer_invite_tokens (token);",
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
    """,
    "CREATE INDEX IF NOT EXISTS idx_vacancies_employer_id ON vacancies (employer_id);",
    "CREATE INDEX IF NOT EXISTS idx_vacancies_status ON vacancies (status);",
    "CREATE INDEX IF NOT EXISTS idx_vacancies_status_published ON vacancies (status, published_at);",
    "CREATE INDEX IF NOT EXISTS idx_vacancies_employer_status ON vacancies (employer_id, status);",
    "CREATE INDEX IF NOT EXISTS idx_vacancies_filters ON vacancies (direction, work_format, employment_type);",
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
    """,
    "CREATE INDEX IF NOT EXISTS idx_vswipe_vacancy_id ON vacancy_swipes (vacancy_id);",
    "CREATE INDEX IF NOT EXISTS idx_vswipe_employer_id ON vacancy_swipes (employer_id);",
    "CREATE INDEX IF NOT EXISTS idx_vswipe_candidate_user_id ON vacancy_swipes (candidate_user_id);",
    "CREATE INDEX IF NOT EXISTS idx_vswipe_hr_quota ON vacancy_swipes (employer_id, actor_side, action, created_at);",
    "CREATE INDEX IF NOT EXISTS idx_vswipe_cand_quota ON vacancy_swipes (candidate_user_id, actor_side, action, is_response_to_incoming, created_at);",
    "CREATE INDEX IF NOT EXISTS idx_vswipe_incoming_hr ON vacancy_swipes (vacancy_id, actor_side, action, created_at);",
    "CREATE INDEX IF NOT EXISTS idx_vswipe_incoming_cand ON vacancy_swipes (candidate_user_id, actor_side, action, created_at);",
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
    """,
    "CREATE INDEX IF NOT EXISTS idx_vmatch_vacancy_id ON vacancy_matches (vacancy_id);",
    "CREATE INDEX IF NOT EXISTS idx_vmatch_employer_id ON vacancy_matches (employer_id);",
    "CREATE INDEX IF NOT EXISTS idx_vmatch_candidate_user_id ON vacancy_matches (candidate_user_id);",
    "CREATE INDEX IF NOT EXISTS idx_vmatch_emp_created ON vacancy_matches (employer_id, created_at);",
    "CREATE INDEX IF NOT EXISTS idx_vmatch_cand_created ON vacancy_matches (candidate_user_id, created_at);",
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
    """,
    "CREATE INDEX IF NOT EXISTS idx_vchat_match_id ON vacancy_chat_messages (match_id);",
    "CREATE INDEX IF NOT EXISTS idx_vchat_match_created ON vacancy_chat_messages (match_id, created_at);",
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
    """,
    "CREATE INDEX IF NOT EXISTS idx_vreport_vacancy_id ON vacancy_reports (vacancy_id);",
    "CREATE INDEX IF NOT EXISTS idx_vreport_reporter_user_id ON vacancy_reports (reporter_user_id);",
    "CREATE INDEX IF NOT EXISTS idx_vreport_status ON vacancy_reports (status);",
    "ALTER TABLE employer_profile_access ADD COLUMN IF NOT EXISTS vacancy_id UUID REFERENCES vacancies(id) ON DELETE SET NULL;",
    "ALTER TABLE employer_profile_access ADD COLUMN IF NOT EXISTS vacancy_match_id UUID REFERENCES vacancy_matches(id) ON DELETE SET NULL;",
    "ALTER TABLE employer_profile_access ADD COLUMN IF NOT EXISTS source VARCHAR(20) NOT NULL DEFAULT 'admin_grant';",
    "CREATE INDEX IF NOT EXISTS idx_epa_vacancy_id ON employer_profile_access (vacancy_id);",
    "CREATE INDEX IF NOT EXISTS idx_epa_vacancy_match_id ON employer_profile_access (vacancy_match_id);",
    "ALTER TABLE employer_profile_access DROP CONSTRAINT IF EXISTS uq_employer_profile_access_pair;",
    "DROP INDEX IF EXISTS uq_employer_profile_access_pair;",
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_epa_legacy_pair
    ON employer_profile_access (employer_id, profile_id)
    WHERE vacancy_id IS NULL;
    """,
    """
    CREATE UNIQUE INDEX IF NOT EXISTS uq_epa_vacancy_pair
    ON employer_profile_access (employer_id, profile_id, vacancy_id)
    WHERE vacancy_id IS NOT NULL;
    """,
    """
    INSERT INTO system_settings (key, value, description)
    VALUES ('vacancies_premoderation', 'false', 'Включить обязательную премодерацию новых и изменённых вакансий HR')
    ON CONFLICT (key) DO NOTHING;
    """,
    """
    INSERT INTO system_settings (key, value, description)
    VALUES ('default_hr_max_active_vacancies', '3', 'Лимит активных вакансий компании по умолчанию (или после истечения тарифа)')
    ON CONFLICT (key) DO NOTHING;
    """,
    """
    INSERT INTO system_settings (key, value, description)
    VALUES ('default_hr_daily_likes_limit', '30', 'Дневной лимит исходящих лайков HR по умолчанию (или после истечения тарифа)')
    ON CONFLICT (key) DO NOTHING;
    """,
    """
    INSERT INTO system_settings (key, value, description)
    VALUES ('student_daily_vacancy_likes_limit', '10', 'Дневной лимит исходящих откликов студента на вакансии (без Premium)')
    ON CONFLICT (key) DO NOTHING;
    """,
    # 035_hr_growth_monetization_v2 (PDF-резюме, саморегистрация HR, B2B-биллинг)
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS career_resume_url VARCHAR(500);",
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS career_resume_filename VARCHAR(255);",
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS career_resume_uploaded_at TIMESTAMP WITH TIME ZONE;",
    "ALTER TABLE employers ADD COLUMN IF NOT EXISTS bonus_likes_today INTEGER NOT NULL DEFAULT 0;",
    "ALTER TABLE employers ADD COLUMN IF NOT EXISTS bonus_likes_date VARCHAR(10);",
    """
    DO $$ BEGIN
        CREATE TYPE paymentstatus AS ENUM ('pending', 'succeeded', 'canceled', 'refunded');
    EXCEPTION WHEN duplicate_object THEN null;
    END $$;
    """,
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
    """,
    "CREATE INDEX IF NOT EXISTS idx_emp_reg_status_created ON employer_registration_requests (status, created_at);",
    "CREATE INDEX IF NOT EXISTS idx_emp_reg_login ON employer_registration_requests (desired_login);",
    "CREATE INDEX IF NOT EXISTS idx_emp_reg_applicant_tg ON employer_registration_requests (applicant_tg_user_id);",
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
    """,
    "CREATE INDEX IF NOT EXISTS idx_emp_pay_employer_created ON employer_payments (employer_id, created_at);",
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_emp_pay_yk_id ON employer_payments (yookassa_payment_id);",
    "CREATE INDEX IF NOT EXISTS idx_emp_pay_status ON employer_payments (status);",
    # 043_project_fields
    "ALTER TABLE projects ADD COLUMN IF NOT EXISTS details JSON;",
    "ALTER TABLE profiles ADD COLUMN IF NOT EXISTS project_preferences JSON;",
]

ALEMBIC_SYNC_STATEMENT = """
    DO $$
    BEGIN
        IF EXISTS (SELECT FROM information_schema.tables WHERE table_name = 'alembic_version') THEN
            ALTER TABLE alembic_version ALTER COLUMN version_num TYPE VARCHAR(128);
            IF NOT EXISTS (SELECT 1 FROM alembic_version WHERE version_num = '071_leagues') THEN
                INSERT INTO first_matches (user_id, mode, matched_at) SELECT uid, kind, MIN(stamp) FROM (SELECT user1_id AS uid, CAST(mode AS VARCHAR) AS kind, created_at AS stamp FROM matches WHERE project_id IS NULL UNION ALL SELECT user2_id, CAST(mode AS VARCHAR), created_at FROM matches WHERE project_id IS NULL) AS pairs WHERE kind IN ('dating','career') GROUP BY uid, kind ON CONFLICT (user_id, mode) DO UPDATE SET matched_at = excluded.matched_at WHERE excluded.matched_at < first_matches.matched_at;
                UPDATE alembic_version SET version_num = '071_leagues';
            END IF;
        ELSE
            CREATE TABLE alembic_version (version_num VARCHAR(128) NOT NULL, CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num));
            INSERT INTO first_matches (user_id, mode, matched_at) SELECT uid, kind, MIN(stamp) FROM (SELECT user1_id AS uid, CAST(mode AS VARCHAR) AS kind, created_at AS stamp FROM matches WHERE project_id IS NULL UNION ALL SELECT user2_id, CAST(mode AS VARCHAR), created_at FROM matches WHERE project_id IS NULL) AS pairs WHERE kind IN ('dating','career') GROUP BY uid, kind ON CONFLICT (user_id, mode) DO UPDATE SET matched_at = excluded.matched_at WHERE excluded.matched_at < first_matches.matched_at;
            INSERT INTO alembic_version (version_num) VALUES ('071_leagues');
        END IF;
    END $$;
"""


def _format_sqlite_default(col) -> str:
    """Форматирует DEFAULT-значение колонки для SQLite ALTER TABLE ADD COLUMN."""
    import re
    if col.server_default is not None and hasattr(col.server_default, "arg"):
        arg = col.server_default.arg
        if isinstance(arg, str):
            s = arg.strip()
            low = s.lower()
            if low == "true":
                return " DEFAULT 1"
            if low == "false":
                return " DEFAULT 0"
            if s.startswith("'") and s.endswith("'") and len(s) >= 2:
                return f" DEFAULT {s}"
            if re.fullmatch(r"-?\d+(\.\d+)?", s):
                return f" DEFAULT {s}"
            if s.upper() in ("CURRENT_TIMESTAMP", "CURRENT_DATE", "CURRENT_TIME", "NULL"):
                return f" DEFAULT {s.upper()}"
            if "(" in s:
                return ""
            escaped = s.replace("'", "''")
            return f" DEFAULT '{escaped}'"
        if hasattr(arg, "text"):
            t = str(arg.text).strip()
            if not t or "(" in t:
                return ""
            return f" DEFAULT {t}"
        return ""
    if col.default is not None and hasattr(col.default, "arg") and not callable(col.default.arg):
        val = col.default.arg
        if isinstance(val, bool):
            return f" DEFAULT {'1' if val else '0'}"
        if isinstance(val, (int, float)):
            return f" DEFAULT {val}"
        if isinstance(val, str):
            escaped = val.replace("'", "''")
            return f" DEFAULT '{escaped}'"
    return ""


async def ensure_database_schema(engine: AsyncEngine) -> None:
    """Выполняет DDL-скрипты добавления новых колонок при старте без остановки приложения."""
    from database.chat_schema import ensure as upgrade_chat
    from database.shop_schema import upgrade as upgrade_shop
    if engine.dialect.name == "sqlite":
        from database.models import Base, ShopItem, Admin, AdminRole
        from sqlalchemy.ext.asyncio import async_sessionmaker, AsyncSession
        from sqlalchemy import select, update

        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)

            def sync_sqlite_columns(sync_conn):
                for table_name, table in Base.metadata.tables.items():
                    res = sync_conn.exec_driver_sql(f"PRAGMA table_info('{table_name}')").fetchall()
                    if not res:
                        continue
                    existing_cols = {row[1] for row in res}
                    for col in table.columns:
                        if table_name == "profiles" and col.name == "filter_university_id":
                            continue  # Добавляем вместе с FK в upgrade_campuses.
                        if col.name not in existing_cols:
                            col_type = col.type.compile(engine.dialect)
                            default_clause = _format_sqlite_default(col)
                            sql = f"ALTER TABLE {table_name} ADD COLUMN {col.name} {col_type}{default_clause}"
                            try:
                                sync_conn.exec_driver_sql(sql)
                                logger.info(f"Добавлена колонка {table_name}.{col.name} ({col_type})")
                            except Exception as e:
                                logger.warning(f"Не удалось добавить колонку {table_name}.{col.name}: {e}")

            await conn.run_sync(sync_sqlite_columns)
            await conn.run_sync(upgrade_chat)
            await conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS uq_project_participants ON swipes (from_user_id, to_user_id, to_project_id) WHERE to_project_id IS NOT NULL;"))
            await conn.execute(text("DROP INDEX IF EXISTS uq_swipe_pair_project;"))
            await conn.run_sync(upgrade_shop)
            from database.models import WheelWin, MarketEvent
            for table in (WheelWin.__table__, MarketEvent.__table__):
                await conn.run_sync(table.create, checkfirst=True)
            await conn.run_sync(upgrade_campuses)

            def create_sqlite_indexes(sync_conn):
                index_ddls = [
                    (
                        "CREATE UNIQUE INDEX IF NOT EXISTS uq_econ_tx_onboarding "
                        "ON economy_transactions (user_id, reference_id) "
                        "WHERE tx_type IN ('onboarding', 'referral');"
                    ),
                    (
                        "CREATE UNIQUE INDEX IF NOT EXISTS uq_epa_legacy_pair "
                        "ON employer_profile_access (employer_id, profile_id) "
                        "WHERE vacancy_id IS NULL;"
                    ),
                    (
                        "CREATE UNIQUE INDEX IF NOT EXISTS uq_epa_vacancy_pair "
                        "ON employer_profile_access (employer_id, profile_id, vacancy_id) "
                        "WHERE vacancy_id IS NOT NULL;"
                    ),
                    "CREATE INDEX IF NOT EXISTS idx_epa_vacancy_id ON employer_profile_access (vacancy_id);",
                    "CREATE INDEX IF NOT EXISTS idx_epa_vacancy_match_id ON employer_profile_access (vacancy_match_id);",
                    "CREATE INDEX IF NOT EXISTS idx_employer_recruiters_employer_id ON employer_recruiters (employer_id);",
                    "CREATE INDEX IF NOT EXISTS idx_employer_recruiters_tg_user_id ON employer_recruiters (tg_user_id);",
                    "CREATE INDEX IF NOT EXISTS idx_employer_invite_tokens_employer_id ON employer_invite_tokens (employer_id);",
                    "CREATE UNIQUE INDEX IF NOT EXISTS idx_employer_invite_tokens_token ON employer_invite_tokens (token);",
                    "CREATE INDEX IF NOT EXISTS idx_vacancies_status_published ON vacancies (status, published_at);",
                    "CREATE INDEX IF NOT EXISTS idx_vacancies_employer_status ON vacancies (employer_id, status);",
                    "CREATE INDEX IF NOT EXISTS idx_vacancies_filters ON vacancies (direction, work_format, employment_type);",
                    "CREATE INDEX IF NOT EXISTS idx_vswipe_hr_quota ON vacancy_swipes (employer_id, actor_side, action, created_at);",
                    "CREATE INDEX IF NOT EXISTS idx_vswipe_cand_quota ON vacancy_swipes (candidate_user_id, actor_side, action, is_response_to_incoming, created_at);",
                    "CREATE INDEX IF NOT EXISTS idx_vswipe_incoming_hr ON vacancy_swipes (vacancy_id, actor_side, action, created_at);",
                    "CREATE INDEX IF NOT EXISTS idx_vswipe_incoming_cand ON vacancy_swipes (candidate_user_id, actor_side, action, created_at);",
                    "CREATE INDEX IF NOT EXISTS idx_vmatch_emp_created ON vacancy_matches (employer_id, created_at);",
                    "CREATE INDEX IF NOT EXISTS idx_vmatch_cand_created ON vacancy_matches (candidate_user_id, created_at);",
                    "CREATE INDEX IF NOT EXISTS idx_vchat_match_created ON vacancy_chat_messages (match_id, created_at);",
                    "CREATE INDEX IF NOT EXISTS idx_emp_reg_status_created ON employer_registration_requests (status, created_at);",
                    "CREATE INDEX IF NOT EXISTS idx_emp_reg_login ON employer_registration_requests (desired_login);",
                    "CREATE INDEX IF NOT EXISTS idx_emp_reg_applicant_tg ON employer_registration_requests (applicant_tg_user_id);",
                    "CREATE INDEX IF NOT EXISTS idx_emp_pay_employer_created ON employer_payments (employer_id, created_at);",
                    "CREATE UNIQUE INDEX IF NOT EXISTS uq_emp_pay_yk_id ON employer_payments (yookassa_payment_id);",
                    "CREATE INDEX IF NOT EXISTS idx_emp_pay_status ON employer_payments (status);",
                ]
                try:
                    sync_conn.exec_driver_sql("DROP INDEX IF EXISTS uq_employer_profile_access_pair;")
                except Exception as e:
                    logger.debug(f"SQLite drop legacy index note: {e}")

                for ddl in index_ddls:
                    try:
                        sync_conn.exec_driver_sql(ddl)
                    except Exception as e:
                        logger.debug(f"SQLite index note: {e}")

            await conn.run_sync(create_sqlite_indexes)

            def seed_sqlite_settings(sync_conn):
                default_settings = [
                    ("vacancies_premoderation", "false", "Включить обязательную премодерацию новых и изменённых вакансий HR"),
                    ("default_hr_max_active_vacancies", "3", "Лимит активных вакансий компании по умолчанию (или после истечения тарифа)"),
                    ("default_hr_daily_likes_limit", "30", "Дневной лимит исходящих лайков HR по умолчанию (или после истечения тарифа)"),
                    ("student_daily_vacancy_likes_limit", "10", "Дневной лимит исходящих откликов студента на вакансии (без Premium)"),
                ]
                for key, val, desc in default_settings:
                    sync_conn.exec_driver_sql(
                        "INSERT OR IGNORE INTO system_settings (key, value, description) VALUES (?, ?, ?);",
                        (key, val, desc),
                    )

            await conn.run_sync(seed_sqlite_settings)

        local_session_factory = async_sessionmaker(
            bind=engine,
            class_=AsyncSession,
            expire_on_commit=False,
            autoflush=False,
        )
        async with local_session_factory() as session:
            # Посев каталога товаров
            items_count = (await session.execute(select(ShopItem))).scalars().first()
            if not items_count:
                default_items = [
                    ShopItem(code="superlike_1", title="⭐️ Суперлайк", description="Мгновенное уведомление с вашим сообщением прямо на экран", category="consumable", price_credits=15, icon="⭐️", bonus_type="superlike", bonus_value=1, sort_order=10),
                    ShopItem(code="superlike_5", title="⭐️ Пакет 5 суперлайков", description="Выгодный пакет из 5 суперлайков", category="consumable", price_credits=65, icon="⭐️", bonus_type="superlike", bonus_value=5, sort_order=20),
                    ShopItem(code="rewind", title="🔄 «Шпора» (Откат свайпа)", description="Возможность отменить последний случайный дизлайк или пропуск", category="consumable", price_credits=10, icon="🔄", bonus_type="rewind", bonus_value=1, sort_order=30),
                    ShopItem(code="boost_24h", title="⚡️ Буст анкеты 24ч", description="Показ анкеты первым в ленте на 24 часа", category="consumable", price_credits=80, price_rub=99, icon="⚡️", bonus_type="boost", bonus_value=24, sort_order=40),
                    ShopItem(code="freeze_streak", title="🩺 «Справка от врача»", description="Защита серии посещений: спасает стрик при пропуске одного дня", category="insurance", price_credits=25, icon="🩺", bonus_type="freeze", bonus_value=1, sort_order=50),
                    ShopItem(code="premium_7d", title="💎 Премиум 7 дней", description="Неделя безлимитных лайков, фильтров и режима инкогнито", category="subscription", price_credits=120, icon="💎", bonus_type="premium", bonus_value=7, duration_days=7, sort_order=70),
                    ShopItem(code="premium_30d", title="💎 Премиум 30 дней", description="Месяц максимального комфорта и привилегий", category="subscription", price_credits=250, price_rub=199, icon="💎", bonus_type="premium", bonus_value=30, duration_days=30, sort_order=80),
                    ShopItem(code="frame_gold", title="🥇 Рамка «Отличник»", description="Золотая статусная рамка профиля на 30 дней", category="cosmetic", price_credits=150, icon="🥇", bonus_type="frame", bonus_value=1, duration_days=30, sort_order=90),
                    ShopItem(code="frame_headman", title="👔 Рамка «Староста»", description="Официальный бейдж лидера на 30 дней", category="cosmetic", price_credits=150, icon="👔", bonus_type="frame", bonus_value=1, duration_days=30, sort_order=100),
                    ShopItem(code="frame_neon", title="🌌 Неоновый стиль", description="Яркий киберпанк градиент карточки на 30 дней", category="cosmetic", price_credits=200, icon="🌌", bonus_type="frame", bonus_value=1, duration_days=30, sort_order=110),
                ]
                session.add_all(default_items)
                await session.commit()
            else:
                # Синхронизация цен и деактивация 1-дневного премиума во избежание фарма x3 квестов
                await session.execute(
                    update(ShopItem).where(ShopItem.code == "premium_1d").values(is_active=False)
                )

                await session.commit()

            # H12: Предсказуемый пароль по умолчанию удален во избежание уязвимости.
            # Администраторы создаются только вручную через scripts/create_admin.py
            admin_check = (await session.execute(select(Admin).limit(1))).scalars().first()
            if not admin_check:
                logger.info("ℹ️ В базе данных нет учётных записей администратора. Создайте её через: python create_admin.py")
        logger.info("✅ SQLite база данных и начальные данные успешно инициализированы!")
        return

    failed_count = 0
    for stmt in MIGRATION_STATEMENTS:
        try:
            async with engine.connect() as conn:
                await conn.execution_options(isolation_level="AUTOCOMMIT")
                await conn.execute(text(stmt))
        except Exception:
            try:
                async with engine.begin() as conn:
                    await conn.execute(text(stmt))
            except Exception as e:
                failed_count += 1
                logger.warning(f"⚠️ Ошибка выполнения миграции '{stmt[:40]}...': {e}")
    # Новые поля обязательны для ORM даже при сбое одной из старых миграций.
    async with engine.begin() as conn:
        from database.league_schema import upgrade_leagues
        await conn.run_sync(upgrade_leagues)
        await conn.run_sync(upgrade_shop)
        from database.models import WheelWin, MarketEvent, DiscoverySettings, MiniSession
        from database.models import AlertCenter, AccountBlock, AcademyProgress
        from database.models import AcademyGuide, AcademyEvent
        await conn.run_sync(AcademyEvent.__table__.create, checkfirst=True)
        await conn.run_sync(AcademyGuide.__table__.create, checkfirst=True)
        await conn.run_sync(AcademyProgress.__table__.create, checkfirst=True)
        await conn.execute(text('ALTER TABLE users ADD COLUMN IF NOT EXISTS deactivated BOOLEAN NOT NULL DEFAULT FALSE'))
        for model in (MiniSession, AlertCenter, AccountBlock):
            await conn.run_sync(model.__table__.create, checkfirst=True)
        await conn.run_sync(DiscoverySettings.__table__.create, checkfirst=True)
        for table in (WheelWin.__table__, MarketEvent.__table__):
            await conn.run_sync(table.create, checkfirst=True)
        await conn.run_sync(upgrade_campuses)
        from database.models import ProjectApplication, ProjectApplicationHistory, ProjectExposure, ScoutConsent, ScoutInvite, ProjectNoticeSettings, ProjectNotice, ProjectBoost, ProjectLink, ProjectReview, ProjectReputationOptIn, ProjectRepresentative, ProjectAffiliation
        for table in (ProjectApplication.__table__, ProjectApplicationHistory.__table__, ProjectExposure.__table__, ScoutConsent.__table__, ScoutInvite.__table__, ProjectNoticeSettings.__table__, ProjectNotice.__table__, ProjectBoost.__table__, ProjectLink.__table__, ProjectReview.__table__, ProjectReputationOptIn.__table__, ProjectRepresentative.__table__, ProjectAffiliation.__table__):
            await conn.run_sync(table.create, checkfirst=True)
    if failed_count == 0:
        try:
            async with engine.begin() as conn:
                await conn.execute(text("ALTER TYPE paymentstatus ADD VALUE IF NOT EXISTS 'refunded'"))
                await conn.run_sync(upgrade_chat)
                await conn.execute(text(ALEMBIC_SYNC_STATEMENT))
        except Exception as e:
            logger.warning(f"⚠️ Не удалось синхронизировать alembic_version: {e}")
    else:
        logger.warning(f"⚠️ Пропущена синхронизация alembic_version из-за {failed_count} ошибок DDL.")
    logger.info("✅ Схема базы данных успешно проверена и синхронизирована!")
