"""
Тесты регрессии для подтверждения устранения дефектов BUG-01 - BUG-12,
выявленных в ходе комплексного технического аудита.
"""
import os
import sys
import random

# Настраиваем окружение
os.environ.setdefault("BOT_TOKEN", "123456:TEST_TOKEN_FOR_AUDIT_RUNNER")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///test_audit.db")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

import pytest
import asyncio
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, patch, MagicMock

import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from database.models import Base

AsyncSessionLocal = None


@pytest_asyncio.fixture(autouse=True)
async def isolated_schema(monkeypatch):
    engine = create_async_engine('sqlite+aiosqlite:///:memory:')
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        monkeypatch.setattr(sys.modules[__name__], 'AsyncSessionLocal',
                            async_sessionmaker(engine, expire_on_commit=False))
        yield
    finally:
        await engine.dispose()

from database.models import (
    User, Profile, University, Match, Swipe, SwipeAction, ModeEnum,
    Achievement, AchievementType, VerifiedStatus, SupportTicket,
    UserPrivacy, ChatMessage, EconomyTransaction, UserReceivedGift
)
from database.crud import (
    get_or_create_user, get_user, approve_achievement, rewind_last_swipe,
    send_campus_gift, process_daily_streak_expiration, record_user_daily_activity,
    create_swipe, get_or_create_profile
)
from bot.handlers.browse import _safe_media_caption
from web.routers.webapp import ProjectCreateRequest


@pytest.mark.asyncio
async def test_bug01_get_or_create_user_eager_loading():
    """BUG-01: Проверка отсутствия MissingGreenlet при обращении к user.profile у нового пользователя."""
    async with AsyncSessionLocal() as db:
        test_uid = random.randint(888100, 888999)
        # Создаем нового пользователя
        user = await get_or_create_user(db, user_id=test_uid, tg_username=f"greenlet_{test_uid}")
        assert user.id == test_uid
        # Синхронный доступ к user.profile не должен выбрасывать MissingGreenlet
        prof = user.profile
        assert prof is None or hasattr(prof, "user_id")
        # Связанный privacy также доступен
        priv = user.privacy
        assert priv is None or hasattr(priv, "user_id")


@pytest.mark.asyncio
async def test_bug02_support_ticket_screenshot_url_sanitization():
    """BUG-02: Валидация протокола для screenshot_url в тикетах поддержки."""
    from web.routers.webapp import webapp_create_support_ticket
    from fastapi import HTTPException
    from starlette.requests import Request

    async with AsyncSessionLocal() as db:
        uid = random.randint(888100, 888999)
        user = await get_or_create_user(db, user_id=uid, tg_username=f"support_xss_{uid}")
        
        # 1. Попытка внедрения javascript:
        malicious_req = MagicMock(spec=Request)
        malicious_req.headers = {"content-type": "application/json"}
        malicious_req.json = AsyncMock(return_value={
            "category": "bug",
            "subject": "Test XSS",
            "message": "Взлом через скриншот",
            "screenshot_url": "javascript:alert(document.cookie)"
        })
        
        with pytest.raises(HTTPException) as exc:
            await webapp_create_support_ticket(request=malicious_req, student=user, db=db)
        assert exc.value.status_code == 400
        assert "Недопустимый формат ссылки на скриншот" in exc.value.detail


def test_bug03_safe_media_caption_length_and_html_balancing():
    """BUG-03: Лимит 1024 символа и балансировка незакрытых HTML тегов."""
    # Создаем длинный текст > 1500 символов с незакрытыми тегами
    long_caption = "<b>Жирный заголовок</b>\n" + "<i>Курсивная длинная строчка текста... " * 50 + "</i>"
    assert len(long_caption) > 1200
    
    safe_result = _safe_media_caption(long_caption, max_len=1024)
    assert len(safe_result) <= 1024
    assert "<i>(анкета сокращена)</i>" in safe_result
    # Проверяем, что тег <b> закрыт
    assert safe_result.count("<b>") == safe_result.count("</b>")
    # Проверяем, что тег <i> закрыт
    assert safe_result.count("<i>") == safe_result.count("</i>")


@pytest.mark.asyncio
async def test_bug04_duolingo_streak_freeze_retention_date_fix():
    """BUG-04: При ночном списании заморозки дата фиксируется на вчера, защищая стрик от сброса."""
    from database.crud import MSK_TZ
    async with AsyncSessionLocal() as db:
        uid = random.randint(888100, 888999)
        user = await get_or_create_user(db, user_id=uid, tg_username=f"streak_{uid}")
        user.streak_days = 15
        user.streak_freeze_count = 1
        user.today_swipes_count = 0
        
        # Пользователь был активен 2 дня назад
        now_msk = datetime.now(MSK_TZ)
        two_days_ago_msk = (now_msk - timedelta(days=2)).replace(hour=12, minute=0, second=0)
        user.last_streak_date = two_days_ago_msk.astimezone(timezone.utc)
        await db.commit()

        # Запуск ночной процедуры в 00:05
        res = await process_daily_streak_expiration(db)
        user = await get_user(db, uid)
        
        # Заморозка списана, но стрик сохранён (15 дней)
        assert user.streak_freeze_count == 0
        assert user.streak_days == 15
        # BUG-04 FIX: last_streak_date сдвинут на вчерашний день
        yesterday_msk = (now_msk - timedelta(days=1)).date()
        user_last_msk = user.last_streak_date.astimezone(MSK_TZ).date()
        assert user_last_msk == yesterday_msk

        # Теперь студент делает активность сегодня: стрик должен увеличиться до 16, а не сброситься до 1!
        act_res = await record_user_daily_activity(db, user_id=uid, action_type="quest")
        user = await get_user(db, uid)
        assert user.streak_days == 16


def test_bug06_project_links_xss_protection():
    """BUG-06: Pydantic валидация demo_url и pitchdeck_url на запрет псевдопротоколов."""
    from fastapi import HTTPException
    
    # 1. Попытка создать проект с javascript: в demo_url
    with pytest.raises(HTTPException) as exc:
        ProjectCreateRequest(
            title="Инновационный стартап",
            pitch="Краткое описание",
            description="Полное описание проекта",
            demo_url="javascript:alert(1)",
        )
    assert exc.value.status_code == 400

    # 2. Корректный URL должен проходить и автоматически нормализоваться
    p = ProjectCreateRequest(
        title="Инновационный стартап",
        pitch="Краткое описание",
        description="Полное описание проекта",
        demo_url="github.com/test/demo",
    )
    assert p.demo_url == "https://github.com/test/demo"


@pytest.mark.asyncio
async def test_bug07_admin_cascade_delete_sql_consistency():
    """BUG-07: Проверка корректности каскадных SQL выражений удаления пользователя со всеми зависимостями."""
    from web.routers.admin.users import delete_single_user
    
    async with AsyncSessionLocal() as db:
        uid = random.randint(889000, 889999)
        user = await get_or_create_user(db, user_id=uid, tg_username=f"cascade_{uid}")
        profile = await get_or_create_profile(db, uid)
        
        # Добавляем связанные записи в новые таблицы
        ticket = SupportTicket(user_id=uid, subject="Test", message="Test message")
        db.add(ticket)
        privacy = UserPrivacy(user_id=uid)
        db.add(privacy)
        gift = UserReceivedGift(recipient_id=uid, gift_code="flower", gift_title="Цветок", gift_icon="🌸")
        db.add(gift)
        tx = EconomyTransaction(user_id=uid, amount=50, balance_after=50, tx_type="test", description="Test tx")
        db.add(tx)
        await db.commit()

        # Вызываем delete_single_user
        admin_mock = MagicMock()
        admin_mock.id = 1
        admin_mock.login = "admin_super"
        admin_mock.username = "admin"
        admin_mock.role = "superadmin"

        res = await delete_single_user(user_id=uid, admin=admin_mock, db=db)
        assert res.status_code in (302, 303)
        
        # Проверяем, что пользователь действительно удален и не произошло падения Foreign Key
        deleted_u = await get_user(db, uid)
        assert deleted_u is None


@pytest.mark.asyncio
async def test_bug08_incoming_likes_paywall_masking_and_user_endpoint_security():
    """BUG-08: Маскирование данных неразблокированных симпатий и блокировка прямого доступа к профилю."""
    from web.routers.webapp import webapp_incoming_likes, webapp_get_user_details
    from fastapi import HTTPException
    
    async with AsyncSessionLocal() as db:
        u_target = await get_or_create_user(db, user_id=random.randint(887000, 887499), tg_username="sender_u81")
        p_target = await get_or_create_profile(db, u_target.id)
        p_target.name = "Секретная Анна"
        p_target.age = 22
        
        u_recipient = await get_or_create_user(db, user_id=random.randint(887500, 887999), tg_username="recipient_u82")
        u_recipient.premium_until = None
        u_recipient.credits_balance = 0
        await db.commit()

        # u_target ставит лайк u_recipient
        await create_swipe(db, from_id=u_target.id, to_id=u_recipient.id, action=SwipeAction.like, mode=ModeEnum.dating)

        # 1. Запрос списка входящих симпатий
        likes_data = await webapp_incoming_likes(mode="dating", student=u_recipient, db=db)
        assert likes_data["status"] == "ok"
        assert len(likes_data["likes"]) >= 1
        card = [l for l in likes_data["likes"] if l["user_id"] == u_target.id][0]
        
        # Проверяем маскирование: имя "Студент", возраст скрыт, вуз скрыт
        assert card["is_unlocked"] is False
        assert card["name"] == "Студент"
        assert card["age"] is None
        assert card["university"] == "Вуз скрыт 🎓"
        assert card["photo_url"] == "/static/webapp/assets/default_avatar.jpg"

        # 2. Попытка прямого обхода через GET /api/webapp/user/{u_target.id} без оплаты/Премиума
        with pytest.raises(HTTPException) as exc:
            await webapp_get_user_details(user_id=u_target.id, student=u_recipient, db=db)
        assert exc.value.status_code == 403
        assert "Анкета заблокирована" in exc.value.detail


@pytest.mark.asyncio
async def test_bug11_approve_achievement_rewards_economy_credits():
    """BUG-11: При подтверждении диплома модератором начисляются +75 зачётов."""
    async with AsyncSessionLocal() as db:
        uid = random.randint(886000, 886999)
        user = await get_or_create_user(db, user_id=uid, tg_username=f"achiever_{uid}")
        profile = await get_or_create_profile(db, uid)
        user.credits_balance = 10
        await db.commit()

        ach = Achievement(
            user_id=uid,
            type=AchievementType.olympiad,
            title="Победитель олимпиады ВШЭ",
            verified=VerifiedStatus.pending
        )
        db.add(ach)
        await db.commit()
        await db.refresh(ach)

        # Модератор подтверждает достижение
        await approve_achievement(db, achievement_id=ach.id, admin_id=1)
        
        user_updated = await get_user(db, uid)
        # 10 + 75 = 85 зачётов
        assert user_updated.credits_balance == 85
