"""
Комплексный набор регрессионных тестов по итогам полного аудита StudMatch (Этапы 1–6).
Покрывает все критические и высокие дефекты из audit_report.md и implementation_plan.md.
"""
import os
import re
import sys
import json
import uuid
import glob
import sqlite3
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
import pytest_asyncio
from fastapi import HTTPException
from fastapi.templating import Jinja2Templates
from sqlalchemy import select, case
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.types import ARRAY
from sqlalchemy.dialects.postgresql import UUID as PG_UUID

os.environ.setdefault("BOT_TOKEN", "123456:TEST_TOKEN_AUDIT_REMEDIATION")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///test_audit_remediation.db")
os.environ.setdefault("TESTING", "true")

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

sqlite3.register_adapter(list, json.dumps)
sqlite3.register_converter("JSON", json.loads)


@compiles(ARRAY, "sqlite")
def _compile_array_sqlite(type_, compiler, **kw):
    return "JSON"


@compiles(PG_UUID, "sqlite")
def _compile_uuid_sqlite(type_, compiler, **kw):
    return "VARCHAR(36)"


from database.models import (
    Base,
    User,
    Profile,
    UserPrivacy,
    University,
    Achievement,
    AchievementType,
    VerifiedStatus,
    Payment,
    PaymentProduct,
    PaymentStatus,
    Swipe,
    SwipeAction,
    Match,
    ModeEnum,
    Project,
    ShopItem,
    UserInventoryItem,
    UserReceivedGift,
    UserDailyQuest,
    Employer,
    EmployerProfileAccess,
    DataExportRequest,
    ExportStatus,
    Admin,
    AdminRole,
)
from database import crud
from web.routers import webapp
from web.routers.employer import profiles as employer_profiles_router
from web.routers.admin import users as admin_users_router
from web.dependencies import (
    create_token,
    decode_token,
    revoke_jwt_token,
    mark_password_changed,
    is_token_revoked,
    check_csrf,
    generate_csrf_token,
    require_superadmin,
)


@pytest_asyncio.fixture
async def db_session(tmp_path):
    db_file = tmp_path / "audit_remediation.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    session_factory = sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    async with session_factory() as session:
        yield session
    await engine.dispose()


# ─────────────────────────────────────────────────────────────────────────────
# 1. DB-C1 / API-M2: PostgreSQL CASE ... ELSE 0 sorting for Premium / Boost
# ─────────────────────────────────────────────────────────────────────────────
def test_db_c1_postgres_case_sorting_has_explicit_else_zero():
    """Проверяем, что сортировка Premium/Boost использует CASE WHEN ... THEN 1 ELSE 0 (без NULLS FIRST)."""
    now = datetime.now(timezone.utc)
    boost_expr = case((User.boost_until > now, 1), else_=0)
    premium_expr = case((User.premium_until > now, 1), else_=0)
    stmt = (
        select(Profile)
        .join(User, Profile.user_id == User.id)
        .order_by(boost_expr.desc(), premium_expr.desc())
    )
    compiled = str(stmt.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
    assert "CASE WHEN" in compiled
    assert "ELSE 0 END DESC" in compiled

    # Дополнительно проверяем реальный исходник crud.py и webapp.py (нет сырого (User.boost_until > now).desc())
    with open("database/crud.py", encoding="utf-8") as f:
        crud_src = f.read()
    with open("web/routers/webapp.py", encoding="utf-8") as f:
        webapp_src = f.read()
    assert "(User.boost_until > now).desc()" not in crud_src
    assert "(User.premium_until > now).desc()" not in crud_src
    assert "(User.boost_until > now).desc()" not in webapp_src
    assert "(User.premium_until > now).desc()" not in webapp_src


# ─────────────────────────────────────────────────────────────────────────────
# 2. DB-C2: process_payment_refund on real ORM User (no AttributeError)
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_db_c2_process_payment_refund_real_orm_user(db_session: AsyncSession):
    """process_payment_refund корректно списывает superlike_balance, premium_until и credits_balance на реальной модели User."""
    now = datetime.now(timezone.utc)
    user = User(
        id=1001,
        tg_username="refund_user",
        is_active=True,
        superlike_balance=5,
        credits_balance=500,
        premium_until=None,
    )
    p_sl = Payment(
        id=uuid.uuid4(),
        user_id=1001,
        yookassa_payment_id="yk_sl_1",
        product=PaymentProduct.superlike_1,
        amount_rub=49.0,
        status=PaymentStatus.succeeded,
    )
    p_prem = Payment(
        id=uuid.uuid4(),
        user_id=1001,
        yookassa_payment_id="yk_prem_1",
        product=PaymentProduct.premium_1m,
        amount_rub=299.0,
        status=PaymentStatus.pending,
        snapshot=dict(kind='item', code='premium_30d', bonus_type='premium', bonus_value=30),
    )
    p_cred = Payment(
        id=uuid.uuid4(),
        user_id=1001,
        yookassa_payment_id="yk_cred_1",
        product=PaymentProduct.credits_300,
        amount_rub=249.0,
        status=PaymentStatus.succeeded,
    )
    db_session.add_all([user, p_sl, p_prem, p_cred])
    await db_session.commit()

    await crud.confirm_payment(db_session, 'yk_prem_1')
    await db_session.refresh(user)
    assert user.premium_until is not None
    res1 = await crud.process_payment_refund(db_session, "yk_sl_1", reason="refund")
    assert res1 is not None and res1.status == PaymentStatus.refunded
    await db_session.refresh(user)
    assert user.superlike_balance == 4

    res2 = await crud.process_payment_refund(db_session, "yk_prem_1", reason="refund")
    assert res2 is not None and res2.status == PaymentStatus.refunded
    await db_session.refresh(user)
    assert user.premium_until is None

    res3 = await crud.process_payment_refund(db_session, "yk_cred_1", reason="canceled")
    assert res3 is not None and res3.status == PaymentStatus.canceled
    await db_session.refresh(user)
    # Пакет credits_300 начисляет 330 зачётов (300 + 30 бонус), 500 - 330 = 170
    assert user.credits_balance == 170


# ─────────────────────────────────────────────────────────────────────────────
# 3. DB-C3: approve_achievement additive +score & idempotent
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_db_c3_approve_achievement_additive_and_idempotent(db_session: AsyncSession):
    """approve_achievement прибавляет +score к существующему rating_score и идемпотентен при повторном вызове."""
    user = User(id=2001, tg_username="ach_student", is_active=True)
    prof = Profile(user_id=2001, name="Алиса", rating_score=100.0, is_complete=True, is_visible=True)
    ach_id = uuid.uuid4()
    ach = Achievement(
        id=ach_id,
        user_id=2001,
        type=AchievementType.olympiad,
        title="Всерос",
        score=50.0,
        verified=VerifiedStatus.pending,
    )
    db_session.add_all([user, prof, ach])
    await db_session.commit()

    # Первое одобрение: ACHIEVEMENT_SCORES["olympiad"] == 20.0 -> 100 + 20 = 120 (не затирает существующие 100!)
    expected_score = 100.0 + crud.ACHIEVEMENT_SCORES["olympiad"]
    await crud.approve_achievement(db_session, ach_id, admin_id=1)
    await db_session.refresh(prof)
    await db_session.refresh(ach)
    assert ach.verified == VerifiedStatus.approved
    assert prof.rating_score == expected_score

    # Повторное одобрение: не должно начислить повторно
    await crud.approve_achievement(db_session, ach_id, admin_id=1)
    await db_session.refresh(prof)
    assert prof.rating_score == expected_score


# ─────────────────────────────────────────────────────────────────────────────
# 4. DB-C4: spin_fortune_wheel gift_bear -> ONLY UserInventoryItem (no duplicate UserReceivedGift)
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_db_c4_fortune_wheel_gift_bear_no_duplicate_received_gift(db_session: AsyncSession):
    """При выпадении gift_bear в Колесе Фортуны приз кладётся только в UserInventoryItem, без дубля в UserReceivedGift."""
    user = User(id=3001, tg_username="wheel_user", is_active=True, credits_balance=200)
    bear_item = ShopItem(
        code="gift_bear",
        title="Плюшевый мишка",
        category="gift",
        price_credits=50,
        icon="🧸",
        is_active=True,
    )
    db_session.add_all([user, bear_item])
    await db_session.commit()

    bear_sector = next(s for s in crud.FORTUNE_WHEEL_SECTORS if s.get("gift_code") == "gift_bear")
    with patch("secrets.SystemRandom.choices", return_value=[bear_sector]):
        ok, msg, prize = await crud.spin_fortune_wheel(db_session, user_id=3001, use_paid=False)

    assert ok is True
    assert prize is not None and prize.get("sector_code") == "gift_bear"

    inv_items = (await db_session.execute(select(UserInventoryItem).where(UserInventoryItem.user_id == 3001))).scalars().all()
    rec_gifts = (await db_session.execute(select(UserReceivedGift).where(UserReceivedGift.recipient_id == 3001))).scalars().all()
    assert len(inv_items) == 1
    assert inv_items[0].item_code == "gift_bear"
    assert len(rec_gifts) == 0


# ─────────────────────────────────────────────────────────────────────────────
# 5. API-C1: webapp_get_user_gifts works without dynamic .first_name attribute
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_api_c1_webapp_get_user_gifts_no_first_name_crash(db_session: AsyncSession):
    """webapp_get_user_gifts не падает с AttributeError на свежей DB-сессии без .first_name у User."""
    sender = User(id=4001, tg_username="gift_sender", is_active=True)
    sender_prof = Profile(user_id=4001, name="Даниил", is_complete=True, is_visible=True)
    recipient = User(id=4002, tg_username="gift_recipient", is_active=True)
    item = ShopItem(code="gift_coffee", title="Кофе", category="gift", price_credits=30, icon="☕", is_active=True)
    gift = UserReceivedGift(
        id=uuid.uuid4(),
        sender_id=4001,
        recipient_id=4002,
        gift_code="gift_coffee",
        gift_title="Кофе",
        gift_icon="☕",
        message="Удачи на сессии!",
        is_anonymous=False,
    )
    db_session.add_all([sender, sender_prof, recipient, item, gift])
    await db_session.commit()

    # Очищаем identity map, чтобы User был загружен начисто из БД
    db_session.expunge_all()
    viewer = await crud.get_user(db_session, 4002)
    resp = await webapp.webapp_get_user_gifts(user_id=4002, student=viewer, db=db_session)
    assert resp["status"] == "success"
    assert len(resp["gifts"]) == 1
    assert resp["gifts"][0]["sender_name"] == "Даниил"


# ─────────────────────────────────────────────────────────────────────────────
# 6. API-C2: Daily quest tracking in WebApp (swipes_15, likes_5, chat_1)
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_api_c2_webapp_daily_quest_tracking(db_session: AsyncSession, monkeypatch):
    """Свайпы, лайки и сообщения в WebApp обновляют прогресс ежедневных квестов."""
    u1 = User(id=5001, tg_username="quest_u1", is_active=True, mode=ModeEnum.dating)
    p1 = Profile(user_id=5001, name="Иван", gender="male", target_gender="female", is_complete=True, is_visible=True, avatar_file_id="ph1")
    u2 = User(id=5002, tg_username="quest_u2", is_active=True, mode=ModeEnum.dating)
    p2 = Profile(user_id=5002, name="Мария", gender="female", target_gender="male", is_complete=True, is_visible=True, avatar_file_id="ph2")
    match_id = uuid.uuid4()
    m = Match(id=match_id, user1_id=5001, user2_id=5002, mode=ModeEnum.dating)
    db_session.add_all([u1, p1, u2, p2, m])
    await db_session.commit()

    await webapp.webapp_swipe(
        payload=webapp.WebAppSwipeRequest(target_id=5002, action="like", mode="dating"),
        student=u1,
        db=db_session,
    )
    u1 = await crud.get_user(db_session, 5001)
    monkeypatch.setattr(webapp, 'notify_partner_about_message', AsyncMock())
    await webapp.webapp_send_message(
        match_id=str(match_id),
        payload=webapp.ChatSendMessageRequest(text="Привет!"),
        student=u1,
        db=db_session,
    )

    quests = (await db_session.execute(select(UserDailyQuest).where(UserDailyQuest.user_id == 5001))).scalars().all()
    q_map = {q.quest_key: q.current_progress for q in quests}
    assert q_map.get("swipes_15", 0) >= 1
    assert q_map.get("likes_5", 0) >= 1
    assert q_map.get("chat_1", 0) >= 1


# ─────────────────────────────────────────────────────────────────────────────
# 7. API-C3 / API-H2 / ADM-C7: Privacy enforcement across WebApp & Employer Portal
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_privacy_enforced_across_webapp_and_employer(db_session: AsyncSession):
    """Приватные фото, hide_age, hide_course, hide_email и allow_employer_access соблюдаются во всех эндпоинтах."""
    viewer = User(id=6001, tg_username="viewer_priv", is_active=True, mode=ModeEnum.dating)
    viewer_p = Profile(user_id=6001, name="Viewer", is_complete=True, is_visible=True, avatar_file_id="v_pub.jpg")

    target = User(id=6002, tg_username="secret_student", email="secret@rudn.ru", is_active=True, mode=ModeEnum.dating)
    target_p = Profile(
        id=uuid.uuid4(),
        user_id=6002,
        name="Тайная Анна",
        age=21,
        year=4,
        rating_score=250.0,
        avatar_file_id="pub_1.jpg",
        photos=["pub_1.jpg", "secret_2.jpg"],
        career_avatar_file_id="secret_2.jpg",
        is_complete=True,
        career_is_complete=True,
        is_visible=True,
    )
    target_priv = UserPrivacy(
        user_id=6002,
        hide_age=True,
        hide_course=True,
        hide_email=True,
        allow_employer_access=False,
        private_photos=["secret_2.jpg"],
    )

    hidden_user = User(id=6003, tg_username="hidden_u", is_active=True)
    hidden_p = Profile(user_id=6003, name="Скрытый", is_complete=True, is_visible=False, avatar_file_id="hid.jpg")

    proj = Project(
        id=uuid.uuid4(),
        user_id=6001,
        title="AI Helper",
        pitch="Smart bot",
        description="Desc",
        is_active=True,
    )
    swipe_proj = Swipe(
        from_user_id=6002,
        to_user_id=6001,
        to_project_id=proj.id,
        mode=ModeEnum.projects,
        action=SwipeAction.like,
    )

    emp = Employer(
        id=1,
        company_name="TechCorp",
        contact_name="HR",
        login="techcorp",
        password_hash="hash",
        is_active=True,
    )
    access_blocked = EmployerProfileAccess(
        id=uuid.uuid4(),
        employer_id=1,
        profile_id=target_p.id,
        status="new",
    )

    db_session.add_all([viewer, viewer_p, target, target_p, target_priv, hidden_user, hidden_p, proj, swipe_proj, emp, access_blocked])
    await db_session.commit()

    # 7.1 webapp_get_user_details: career_photos не должен содержать secret_2.jpg / secret_3.jpg
    with pytest.raises(HTTPException) as locked:
        await webapp.webapp_get_user_details(user_id=6002, student=viewer, db=db_session)
    assert locked.value.status_code == 403
    viewer.premium_until = datetime.now(timezone.utc) + timedelta(days=1)
    await db_session.commit()
    details = await webapp.webapp_get_user_details(user_id=6002, student=viewer, db=db_session)
    details = details['user']
    assert all("secret_2.jpg" not in u and "secret_3.jpg" not in u for u in details["career_photos"])
    assert details["age"] is None
    assert details["year"] is None

    # 7.2 webapp_get_user_details для скрытого профиля без мэтча -> 404
    with pytest.raises(HTTPException) as exc_404:
        await webapp.webapp_get_user_details(user_id=6003, student=viewer, db=db_session)
    assert exc_404.value.status_code == 404

    # 7.3 webapp_stories не возвращает скрытый профиль
    stories = await webapp.webapp_stories(student=viewer, db=db_session)
    story_ids = [s["user_id"] for s in stories["stories"]]
    assert 6003 not in story_ids

    # 7.4 webapp_get_project_candidates скрывает age/course и приватные фото
    cands = await webapp.webapp_get_project_candidates(project_id=str(proj.id), student=viewer, db=db_session)
    assert len(cands["candidates"]) == 1
    c = cands["candidates"][0]
    assert c["age"] is None and c["year"] is None
    assert all("secret_2.jpg" not in p and "secret_3.jpg" not in p for p in c["photos"])

    # 7.5 webapp_get_hall_of_fame скрывает course при hide_course=True
    hof = await webapp.webapp_get_hall_of_fame(scope="all", student=viewer, db=db_session)
    target_hof = [l for l in hof["leaderboard"] if l["user_id"] == 6002]
    assert len(target_hof) == 1 and all(target_hof[0].get(key) is None for key in ('year', 'course'))

    # 7.6 Employer portal скрывает кандидата с allow_employer_access=False
    emp_list = await crud.get_employer_profiles(db_session, employer_id=1)
    assert len(emp_list) == 0
    json_blocked = await employer_profiles_router.profile_detail_json(
        access_id=str(access_blocked.id), employer=emp, db=db_session
    )
    assert json_blocked.get("success") is False

    # Разрешаем allow_employer_access=True, но оставляем hide_email=True и hide_course=True
    target_priv.allow_employer_access = True
    await db_session.commit()
    json_allowed = await employer_profiles_router.profile_detail_json(
        access_id=str(access_blocked.id), employer=emp, db=db_session
    )
    assert json_allowed["success"] is True
    assert json_allowed["year"] is None
    assert json_allowed["email"] is None


# ─────────────────────────────────────────────────────────────────────────────
# 8. API-C4: webapp_economy_rewind in projects mode returns project card
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_api_c4_rewind_in_projects_mode(db_session: AsyncSession):
    """Rewind в режиме projects возвращает полную карточку проекта (is_project=True, cover_url, stage)."""
    founder = User(id=7001, tg_username="founder1", is_active=True, mode=ModeEnum.projects)
    founder_p = Profile(user_id=7001, name="Основатель", is_complete=True, is_visible=True)
    student = User(
        id=7002,
        tg_username="rewinder",
        is_active=True,
        mode=ModeEnum.projects,
        credits_balance=200,
    )
    proj = Project(
        id=uuid.uuid4(),
        user_id=7001,
        title="NeuroStudy",
        pitch="AI tutor",
        description="Full desc",
        stage="MVP",
        cover_url="/static/uploads/avatars/neuro.jpg",
        demo_url="https://neuro.example.com",
        pitchdeck_url="/static/uploads/projects/deck.pdf",
        is_active=True,
    )
    sw = Swipe(
        from_user_id=7002,
        to_user_id=7001,
        to_project_id=proj.id,
        mode=ModeEnum.projects,
        action=SwipeAction.skip,
    )
    db_session.add_all([founder, founder_p, student, proj, sw, UserInventoryItem(user_id=7002, item_code='rewind', quantity=1)])
    await db_session.commit()

    resp = await webapp.webapp_economy_rewind(student=student, db=db_session)
    assert resp['status'] == 'success' and resp['rewind_count'] == 0
    card = resp['reverted_profile']
    assert card['is_project'] is True
    assert card['id'] == str(proj.id)
    assert card['cover_url'] == '/static/uploads/avatars/neuro.jpg'
    assert card['stage'] == 'MVP'
    assert card['demo_url'] == 'https://neuro.example.com'


# ─────────────────────────────────────────────────────────────────────────────
# 9. BOT-C1..C6 & BOT-H7: Bot routing order, throttling, report & health checks
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_bot_fixes_routing_throttling_and_health():
    """Проверяем порядок prompt_letter до swipe_callback, блокировку при ошибке answer в throttling, и защиту /health."""
    from bot.handlers import browse
    from bot.middlewares.throttling import CallbackThrottlingMiddleware

    # BOT-C5: prompt_letter зарегистрирован РАНЬШЕ swipe_callback в browse.router
    cb_handlers = [h.callback.__name__ for h in browse.router.callback_query.handlers]
    assert "prompt_letter" in cb_handlers and "swipe_callback" in cb_handlers
    assert cb_handlers.index("prompt_letter") < cb_handlers.index("swipe_callback")

    # BOT-H7: CallbackThrottlingMiddleware НЕ вызывает handler при флуде, даже если event.answer бросает ошибку
    from aiogram.types import CallbackQuery
    mw = CallbackThrottlingMiddleware(rate_limit=10.0)
    handler = AsyncMock()
    cb = MagicMock(spec=CallbackQuery)
    cb.from_user = MagicMock(id=999111)
    cb.answer = AsyncMock(side_effect=RuntimeError("Telegram timeout"))

    fake_redis = MagicMock()
    fake_redis.ttl = AsyncMock(return_value=-2)
    fake_redis.set = AsyncMock(side_effect=lambda key, *a, **kw: (handler.call_count == 0) if key.startswith("cb_throttle:") else True)
    fake_redis.setex = AsyncMock()
    fake_redis.incr = AsyncMock(return_value=1)
    fake_redis.expire = AsyncMock()

    with patch("bot.middlewares.throttling.get_redis", return_value=fake_redis), \
         patch("bot.middlewares.throttling.get_system_setting", AsyncMock(return_value="false")):
        await mw(handler, cb, {})
        assert handler.call_count == 1
        # Второй вызов сразу же -> флуд -> event.answer падает, но handler НЕ должен вызваться!
        await mw(handler, cb, {})
        assert handler.call_count == 1

    # BOT-C1: Проверяем, что /health в bot/main.py не слушает публично без проверки loopback/token
    with open("bot/main.py", encoding="utf-8") as f:
        bot_main_src = f.read()
    assert '_spawn(hourly_health_monitor(primary_bot))' in bot_main_src
    assert 'TCPSite(' not in bot_main_src and 'start_server(' not in bot_main_src

    # BOT-C2: MASTER_VERIFY_CODE выставляет email_verified=True (проверяем в bot/handlers/auth.py)
    with open("bot/handlers/auth.py", encoding="utf-8") as f:
        auth_src = f.read()
    assert 'locked_user.email_verified = True' in auth_src


# ─────────────────────────────────────────────────────────────────────────────
# 10. ADM-C1, C2, C5, C6, H1, H6 & FE-C1..C3: Templates & webapp.js audits
# ─────────────────────────────────────────────────────────────────────────────
def test_templates_and_frontend_security_and_rendering():
    """Рендер admin/payments.html, employer/settings.html, employer/profile_detail.html + аудит XSS и webapp.js."""
    templates = Jinja2Templates(directory="web/templates")

    # ADM-C5 & ADM-H1: admin/payments.html рендерится с реальным Payment и правильным action ФЗ-152
    mock_req = MagicMock()
    mock_req.url.path = "/admin/payments"
    mock_req.state.csrf_token = "tok123"
    mock_req.query_params = {}

    u = User(id=12345, tg_username="payer", email="payer@rudn.ru")
    p = Payment(
        id=uuid.uuid4(),
        user_id=12345,
        yookassa_payment_id="yk_test_999",
        product=PaymentProduct.premium_1m,
        amount_rub=299.0,
        status=PaymentStatus.succeeded,
        created_at=datetime.now(timezone.utc),
    )
    p.user = u
    exp_req = DataExportRequest(
        id=uuid.uuid4(),
        user_id=12345,
        status=ExportStatus.pending,
        created_at=datetime.now(timezone.utc),
    )
    exp_req.user = u

    rendered_payments = templates.get_template("admin/payments.html").render(
        request=mock_req,
        admin=Admin(id=1, login="super", role=AdminRole.superadmin, is_active=True),
        payments=[p],
        hr_payments_revenue=0, hr_payments=[], hr_payments_count=0,
        product_stats=[],
        products_catalog=[],
        catalog_map={"premium_1m": {"emoji": "💎", "name": "Премиум"}},
        daily_revenue=[],
        current_product="",
        current_status="succeeded",
        page=1,
        export_requests=[exp_req],
        csrf_token="tok123",
    )
    assert f'/admin/payments/export-data/{exp_req.id}/send' in rendered_payments
    assert "/admin/data-export/" not in rendered_payments

    # ADM-C6: employer/settings.html использует current_password и minlength="8"
    with open("web/templates/employer/settings.html", encoding="utf-8") as f:
        emp_settings_html = f.read()
    assert 'name="current_password"' in emp_settings_html
    assert 'name="old_password"' not in emp_settings_html
    assert 'minlength="8"' in emp_settings_html

    # ADM-H6: employer/profile_detail.html не падает при profile.year=None и скрывает email/course по privacy
    emp = Employer(id=1, company_name="Acme", contact_name="HR", login="acme", password_hash="x")
    cand_u = User(id=555, tg_username="cand", email="hidden@rudn.ru", email_verified=True, is_active=True)
    cand_u.privacy = UserPrivacy(user_id=555, hide_email=True, hide_course=True)
    cand_p = Profile(id=uuid.uuid4(), user_id=555, name="Студент", year=None, rating_score=50.0)
    acc = EmployerProfileAccess(id=uuid.uuid4(), employer_id=1, profile_id=cand_p.id, status="new")
    mock_req_emp = MagicMock()
    mock_req_emp.url.path = f"/employer/profiles/{acc.id}"
    mock_req_emp.query_params = {}
    mock_req_emp.state.csrf_token = "etok"
    rendered_detail = templates.get_template("employer/profile_detail.html").render(
        request=mock_req_emp,
        employer=emp,
        access=acc,
        profile=cand_p,
        user=cand_u,
        achievements=[],
        saved=False,
        csrf_token="etok",
    )
    assert "hidden@rudn.ru" not in rendered_detail
    assert "Курс скрыт" in rendered_detail

    # ADM-C1: employer/profiles.html экранирует поля в openQuickDrawer
    with open("web/templates/employer/profiles.html", encoding="utf-8") as f:
        emp_profiles_html = f.read()
    assert "function escapeHtml(" in emp_profiles_html
    assert "sanitizeTgUsername(" in emp_profiles_html

    # ADM-C2: отсутствие Jinja-интерполяции пользовательских полей в inline onclick/onsubmit в admin шаблонах
    for path in glob.glob("web/templates/admin/*.html"):
        with open(path, encoding="utf-8") as f:
            txt = f.read()
        assert "openEdit({{" not in txt, f"Inline XSS in {path}"
        assert "openReplyModal('{{ t.id }}'" not in txt, f"Inline XSS in {path}"
        assert re.search(r'onsubmit="[^"]*confirm\([^"]*\{\{', txt) is None, f"Inline confirm XSS in {path}"

    # FE-C1 / FE-C2 / FE-C3: проверки webapp.js
    with open("web/static/webapp/webapp.js", encoding="utf-8") as f:
        js = f.read()
    assert re.search(r'(?<!App)showToast\s*\(', js) is None, "Undefined showToast() call left in webapp.js"
    assert not re.search(r'onclick\s*=\s*[^>]*replyAdminSupportTicket', js, re.I)
    assert 'window.replyAdminSupportTicket(btn.dataset.ticketId, btn.dataset.userName)' in js
    assert "function safeUrl(" in js
    assert "function isElementVisible(" in js


# ─────────────────────────────────────────────────────────────────────────────
# 11. ADM-C4: delete_single_user deletes UserInventoryItem from user_inventory
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_adm_c4_delete_single_user_real_db_with_inventory(db_session: AsyncSession):
    """delete_single_user успешно удаляет пользователя вместе с записями в user_inventory (таблица user_inventory)."""
    admin = Admin(id=1, login="super", password_hash="x", role=AdminRole.superadmin, is_active=True)
    u = User(id=8001, tg_username="to_delete", is_active=True)
    p = Profile(user_id=8001, name="Удаляемый", is_complete=True, is_visible=True)
    inv = UserInventoryItem(id=uuid.uuid4(), user_id=8001, item_code="gift_bear", quantity=2)
    db_session.add_all([admin, u, p, inv])
    await db_session.commit()

    resp = await admin_users_router.delete_single_user(user_id=8001, admin=admin, db=db_session)
    assert resp.status_code == 302

    db_session.expunge_all()
    assert await db_session.get(User, 8001) is None
    inv_left = (await db_session.execute(select(UserInventoryItem).where(UserInventoryItem.user_id == 8001))).scalars().all()
    assert len(inv_left) == 0


# ─────────────────────────────────────────────────────────────────────────────
# 12. ADM-H2, H3, H11, M2: JWT revocation, CSRF cookie isolation, Open Redirect, RBAC
# ─────────────────────────────────────────────────────────────────────────────
@pytest.mark.asyncio
async def test_auth_csrf_revocation_open_redirect_and_rbac():
    """Проверяем отзыв JWT (logout/password change), разделение CSRF cookies по пути, защиту Referer и RBAC."""
    from web.main import _safe_csrf_redirect_target

    # 12.1 JWT revocation по jti и по смене пароля
    tok = create_token({"admin_id": 77, "role": "superadmin"})
    payload = decode_token(tok)
    assert payload is not None and "jti" in payload and "iat" in payload
    assert await is_token_revoked(payload, "admin", 77) is False

    await revoke_jwt_token(tok)
    assert await is_token_revoked(payload, "admin", 77) is True

    tok2 = create_token({"employer_id": 88})
    payload2 = decode_token(tok2)
    assert await is_token_revoked(payload2, "employer", 88) is False
    await mark_password_changed("employer", 88)
    assert await is_token_revoked(payload2, "employer", 88) is True

    # 12.2 ADM-M2: /employer использует строго employer_token, игнорируя admin_token
    admin_tok = create_token({"admin_id": 1})
    emp_tok = create_token({"employer_id": 2})
    admin_csrf = generate_csrf_token(admin_tok)
    emp_csrf = generate_csrf_token(emp_tok)

    req_emp = MagicMock()
    req_emp.method = "POST"
    req_emp.url.path = "/employer/settings/profile"
    req_emp.headers = {"X-CSRF-Token": emp_csrf}
    req_emp.cookies = {"admin_token": admin_tok, "employer_token": emp_tok}
    await check_csrf(req_emp)  # должен пройти с employer CSRF

    req_emp_wrong = MagicMock()
    req_emp_wrong.method = "POST"
    req_emp_wrong.url.path = "/employer/settings/profile"
    req_emp_wrong.headers = {"X-CSRF-Token": admin_csrf}
    req_emp_wrong.cookies = {"admin_token": admin_tok, "employer_token": emp_tok}
    with pytest.raises(HTTPException) as exc_csrf:
        await check_csrf(req_emp_wrong)
    assert exc_csrf.value.status_code == 403

    # 12.3 ADM-H3: Open redirect через внешний Referer блокируется
    evil_req = MagicMock()
    evil_req.url.path = "/employer/settings/profile"
    evil_req.url.netloc = "hr.stud-match.ru"
    evil_req.headers = {"referer": "https://evil.com/phish", "host": "hr.stud-match.ru"}
    assert _safe_csrf_redirect_target(evil_req) == "/employer/dashboard"

    same_req = MagicMock()
    same_req.url.path = "/employer/settings/profile"
    same_req.url.netloc = "hr.stud-match.ru"
    same_req.headers = {"referer": "https://hr.stud-match.ru/employer/settings?tab=1", "host": "hr.stud-match.ru"}
    assert _safe_csrf_redirect_target(same_req) == "/employer/settings?tab=1"

    # 12.4 ADM-H2: require_superadmin отклоняет обычного модератора с 403
    mod = Admin(id=2, login="mod", role=AdminRole.moderator, is_active=True)
    with pytest.raises(HTTPException) as exc_rbac:
        await require_superadmin(admin=mod)
    assert exc_rbac.value.status_code == 403
