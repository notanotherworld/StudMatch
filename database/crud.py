"""
CRUD-операции для основных сущностей.
"""
from datetime import datetime, timezone, timedelta
from typing import Optional, List, Tuple, Collection, Set, Any, Union, NamedTuple
import uuid
import random
import string
import logging
import json

from .account import available_to, contact_allowed, profile_allowed
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, update, delete, and_, or_, func, case, exists, Float
from sqlalchemy.sql import expression
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import aliased, selectinload, contains_eager

logger = logging.getLogger(__name__)
MSK_TZ = timezone(timedelta(hours=3))


def _to_utc_aware(dt: Optional[datetime]) -> Optional[datetime]:
    """Приводит datetime к UTC-aware для безопасного сравнения без TypeError."""
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)

from database import visibility
from database.campuses import age_bounds, education_filters
from database.project_availability import STOPPED_RECRUITMENT, moscow_today
from database.models import (
    User, Profile, University, EmailToken, Achievement,
    Swipe, Match, ChatMessage, Admin, Employer, EmployerProfileAccess, Payment, Report,
    VerifiedStatus, SwipeAction, ModeEnum, PaymentStatus, PaymentProduct, UserPrivacy,
    Project, ShopItem, EconomyTransaction, UserDailyQuest, UserPermanentQuest, UserInventoryItem,
    UserReceivedGift,
)


class random_normalized(expression.FunctionElement):
    """Возвращает случайное число [0.0, 1.0) для PostgreSQL и SQLite."""
    type = Float()
    inherit_cache = True


@compiles(random_normalized, "postgresql")
def compile_random_pg(element, compiler, **kw):
    return "random()"


@compiles(random_normalized, "sqlite")
def compile_random_sqlite(element, compiler, **kw):
    return "(abs(random()) % 1000) / 1000.0"


@compiles(random_normalized)
def compile_random_default(element, compiler, **kw):
    return "random()"



# ─────────────────────────────────────────────────────────────
# Users
# ─────────────────────────────────────────────────────────────
async def get_user(db: AsyncSession, user_id: int) -> Optional[User]:
    result = await db.execute(
        select(User)
        .options(selectinload(User.profile), selectinload(User.university), selectinload(User.privacy))
        .where(User.id == user_id)
    )
    return result.scalar_one_or_none()


async def get_or_create_user(
    db: AsyncSession,
    user_id: int,
    tg_username: Optional[str] = None,
    source_bot_id: Optional[int] = None,
) -> User:
    user = await get_user(db, user_id)
    if not user:
        user = User(
            id=user_id,
            tg_username=tg_username,
            source_bot_id=source_bot_id,
        )
        db.add(user)
        await db.commit()
        # Загружаем через get_user для гарантированной жадной загрузки связей (profile, university, privacy)
        # Это предотвращает MissingGreenlet при обращении к user.profile в асинхронном контексте (BUG-01)
        return await get_user(db, user_id)
    else:
        updated = False
        if tg_username and user.tg_username != tg_username:
            user.tg_username = tg_username
            updated = True
        if source_bot_id is not None and user.source_bot_id != source_bot_id:
            user.source_bot_id = source_bot_id
            updated = True
        if updated:
            await db.commit()
            return await get_user(db, user_id)
    return user


async def set_user_consent(db: AsyncSession, user_id: int, *, auto_commit: bool = True) -> None:
    await db.execute(
        update(User)
        .where(User.id == user_id)
        .values(consent_given=True, consent_at=datetime.now(timezone.utc))
    )
    if auto_commit:
        await db.commit()


async def set_user_mode(db: AsyncSession, user_id: int, mode: ModeEnum) -> None:
    await db.execute(update(User).where(User.id == user_id).values(mode=mode))
    await db.commit()


async def deduct_superlike(db: AsyncSession, user_id: int, *, auto_commit: bool = True) -> bool:
    """Списать 1 суперлайк. Возвращает False если баланс 0. Атомарная операция."""
    result = await db.execute(
        update(User)
        .where(and_(User.id == user_id, User.superlike_balance > 0))
        .values(superlike_balance=User.superlike_balance - 1)
        .returning(User.superlike_balance)
    )
    if auto_commit:
        await db.commit()
    return result.scalar_one_or_none() is not None


async def add_superlikes(db: AsyncSession, user_id: int, amount: int, auto_commit: bool = True) -> None:
    await db.execute(
        update(User).where(User.id == user_id).values(superlike_balance=func.coalesce(User.superlike_balance, 0) + amount)
    )
    if auto_commit:
        await db.commit()
    else:
        await db.flush()


_user_active_cache: dict = {}


async def update_user_last_active(db: AsyncSession, user_id: int, force: bool = False) -> None:
    """
    Обновляет время последней активности пользователя (last_active_at) с троттлингом (не чаще 1 раза в 60 сек).
    """
    import time
    now_ts = time.time()
    last_ts = _user_active_cache.get(user_id, 0)
    if not force and (now_ts - last_ts < 60):
        return
    _user_active_cache[user_id] = now_ts
    try:
        now_utc = datetime.now(timezone.utc)
        await db.execute(
            update(User)
            .where(User.id == user_id)
            .values(last_active_at=now_utc)
        )
        await db.commit()
    except Exception as e:
        logger.warning(f"Failed to update last_active_at for user {user_id}: {e}")


async def transfer_superlike_rating(db: AsyncSession, from_user_id: int, to_user_id: int) -> dict:
    """
    Передать 1 суперлайк от from_user_id пользователю to_user_id в виде +1 к его Profile.rating_score.
    Атомарная операция: списывает 1 суперлайк с баланса и начисляет +1.0 к рейтингу.
    """
    if from_user_id == to_user_id:
        return {"success": False, "error": "self_transfer_forbidden"}

    sender_mode = await db.scalar(select(User.mode).where(
        User.id == from_user_id, User.is_active.is_(True), User.deactivated.is_(False)))
    if not sender_mode or not await profile_allowed(db, from_user_id, to_user_id, sender_mode):
        return {"success": False, "error": "target_not_found"}
    target_user = await get_user(db, to_user_id)
    if not target_user or not target_user.profile:
        return {"success": False, "error": "target_not_found"}

    try:
        if not await deduct_superlike(db, from_user_id, auto_commit=False):
            await db.commit()
            return {"success": False, "error": "insufficient_balance", "remaining_superlikes": 0}
        credited = await db.execute(
            update(Profile).where(Profile.id == target_user.profile.id)
            .values(rating_score=func.coalesce(Profile.rating_score, 0.0) + 1.0)
            .returning(Profile.rating_score)
        )
        rating = credited.scalar_one_or_none()
        if rating is None:
            await db.rollback()
            return {"success": False, "error": "target_not_found"}
        remaining = await db.scalar(select(User.superlike_balance).where(User.id == from_user_id))
        await db.commit()
    except Exception:
        await db.rollback()
        raise

    sender = await get_user(db, from_user_id)
    refreshed_target = await get_user(db, to_user_id)

    new_target_rating = round(rating, 1)
    remaining_superlikes = remaining

    return {
        "success": True,
        "new_target_rating": new_target_rating,
        "remaining_superlikes": remaining_superlikes,
        "target_name": (refreshed_target.profile.name if refreshed_target and refreshed_target.profile else "Студент"),
        "sender_name": (sender.profile.name if sender and sender.profile else "Студент"),
    }


# ─────────────────────────────────────────────────────────────
# Privacy Settings (UserPrivacy)
# ─────────────────────────────────────────────────────────────
def _normalize_private_photos(val) -> List[str]:
    if val is None:
        return []
    if isinstance(val, str):
        try:
            parsed = json.loads(val)
            if isinstance(parsed, list):
                return [str(x) for x in parsed]
        except Exception:
            return [val] if val else []
    return [str(x) for x in list(val)]


async def get_or_create_user_privacy(db: AsyncSession, user_id: int) -> UserPrivacy:
    """Получить или создать дефолтные настройки приватности для пользователя."""
    res = await db.execute(select(UserPrivacy).where(UserPrivacy.user_id == user_id))
    privacy = res.scalar_one_or_none()
    if not privacy:
        privacy = UserPrivacy(
            user_id=user_id,
            online_visibility="all",
            message_permission="matches",
            allow_employer_access=True,
            hide_age=False,
            hide_course=False,
            hide_email=False,
            private_photos=[],
        )
        db.add(privacy)
        try:
            await db.commit()
            await db.refresh(privacy)
        except IntegrityError:
            await db.rollback()
            res = await db.execute(select(UserPrivacy).where(UserPrivacy.user_id == user_id))
            privacy = res.scalar_one_or_none()
    if privacy:
        privacy.private_photos = _normalize_private_photos(privacy.private_photos)
    return privacy


async def update_user_privacy(db: AsyncSession, user_id: int, **fields) -> UserPrivacy:
    """Обновить настройки приватности пользователя."""
    privacy = await get_or_create_user_privacy(db, user_id)
    allowed = {
        "online_visibility", "message_permission", "allow_employer_access",
        "hide_age", "hide_course", "hide_email", "private_photos"
    }
    for key, value in fields.items():
        if key in allowed and value is not None:
            if key == "private_photos":
                value = _normalize_private_photos(value)
            setattr(privacy, key, value)
    privacy.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(privacy)
    privacy.private_photos = _normalize_private_photos(privacy.private_photos)
    return privacy


async def toggle_photo_privacy(db: AsyncSession, user_id: int, photo_id: str, *,
                               expected_private: Optional[bool] = None, index=None) -> Tuple[UserPrivacy, bool]:
    profile = await db.scalar(select(Profile).where(Profile.user_id == user_id)
                              .with_for_update().execution_options(populate_existing=True))
    photos = list(profile.photos or [profile.avatar_file_id]) if profile else []
    privacy = await db.scalar(select(UserPrivacy).where(UserPrivacy.user_id == user_id)
                              .with_for_update().execution_options(populate_existing=True))
    saved = _normalize_private_photos(privacy.private_photos) if privacy else []
    # Старый внутренний CRUD допускает настройку до создания профиля.
    # Оба клиента всегда передают ожидаемое состояние и проверяют принадлежность.
    if profile or expected_private is not None:
        if photo_id not in photos or (index is not None and photos.index(photo_id) != index):
            raise ValueError("Галерея изменилась. Открой её заново.")
        saved = [pid for pid in saved if pid in photos]
        if photo_id == next((pid for pid in photos if pid not in saved), None):
            raise ValueError("Главное фото всегда остаётся открытым")
    current = list(dict.fromkeys(saved))
    if expected_private is not None and (photo_id in current) != expected_private:
        raise ValueError("Галерея изменилась. Открой её заново.")
    if not privacy:
        privacy = UserPrivacy(user_id=user_id)
        db.add(privacy)
    is_now_private = photo_id not in current
    if is_now_private:
        current.append(photo_id)
    else:
        current.remove(photo_id)
    if photos:
        primary = next(pid for pid in photos if pid not in current)
        photos.insert(0, photos.pop(photos.index(primary)))
        profile.photos = photos
        profile.avatar_file_id = primary
    privacy.private_photos = current
    privacy.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(privacy)
    privacy.private_photos = current
    return privacy, is_now_private


def is_user_online_visible_to(viewer_id: int, target_user: User, is_mutual_match: bool = False) -> bool:
    """
    Проверяет, виден ли статус онлайн target_user для viewer_id с учётом настроек приватности.
    Односторонняя приватность:
    - Если 'nobody': никто не видит (кроме самого себя).
    - Если 'matches': видят только взаимные мэтчи (и сам пользователь).
    - Если 'all': видят все.
    """
    if viewer_id == target_user.id:
        return target_user.is_online

    privacy = getattr(target_user, "privacy", None)
    vis = privacy.online_visibility if privacy else "all"
    if vis == "nobody":
        return False
    if vis == "matches" and not is_mutual_match:
        return False
    return target_user.is_online


def get_user_online_status_text_for(viewer_id: int, target_user: User, is_mutual_match: bool = False) -> str:
    """Возвращает статус активности target_user для viewer_id с учётом настроек приватности."""
    if is_user_online_visible_to(viewer_id, target_user, is_mutual_match):
        return target_user.online_status_text
    return "был(а) недавно"


# ─────────────────────────────────────────────────────────────
# Universities
# ─────────────────────────────────────────────────────────────
async def get_active_universities(db: AsyncSession) -> List[University]:
    result = await db.execute(select(University).where(University.is_active == True))
    return list(result.scalars().all())


async def find_university_by_email(db: AsyncSession, email: str) -> Optional[University]:
    """Найти вуз по домену email. Фильтрация через SQL LIKE."""
    domain = "@" + email.split("@")[-1].lower()
    result = await db.execute(
        select(University).where(
            and_(
                University.is_active == True,
                University.email_domains.ilike(f"%{domain}%"),
            )
        )
    )
    universities = result.scalars().all()
    # Точная проверка домена (ILIKE может дать ложные совпадения при похожих доменах)
    for uni in universities:
        domains = [d.strip().lower() for d in uni.email_domains.split(",")]
        if domain in domains:
            return uni
    return None


# ─────────────────────────────────────────────────────────────
# Email Tokens
# ─────────────────────────────────────────────────────────────
async def create_email_token(db: AsyncSession, user_id: int) -> str:
    """Создать 6-значный код верификации (TTL 15 минут)."""
    token = "".join(random.choices(string.digits, k=6))
    expires_at = datetime.now(timezone.utc) + timedelta(minutes=15)

    # Инвалидируем старые токены
    await db.execute(update(EmailToken).where(EmailToken.user_id == user_id).values(used=True))

    db.add(EmailToken(user_id=user_id, token=token, expires_at=expires_at))
    await db.commit()
    return token


async def verify_email_token(db: AsyncSession, user_id: int, token: str) -> bool:
    """Проверить код. Возвращает True если верный и не истёк."""
    result = await db.execute(
        select(EmailToken).where(
            and_(
                EmailToken.user_id == user_id,
                EmailToken.token == token,
                EmailToken.used == False,
                EmailToken.expires_at > datetime.now(timezone.utc),
            )
        )
    )
    email_token = result.scalar_one_or_none()
    if not email_token:
        return False

    email_token.used = True
    await db.execute(update(User).where(User.id == user_id).values(email_verified=True))
    from services.growth import recheck
    await recheck(db,user_id)
    await db.commit()
    return True


# ─────────────────────────────────────────────────────────────
# Profiles
# ─────────────────────────────────────────────────────────────
async def get_profile(db: AsyncSession, user_id: int) -> Optional[Profile]:
    result = await db.execute(select(Profile).where(Profile.user_id == user_id))
    return result.scalar_one_or_none()


async def get_or_create_profile(db: AsyncSession, user_id: int) -> Profile:
    result = await db.execute(select(Profile).where(Profile.user_id == user_id))
    profile = result.scalar_one_or_none()
    if not profile:
        profile = Profile(user_id=user_id)
        db.add(profile)
        await db.commit()
        await db.refresh(profile)
    return profile


async def update_profile(db: AsyncSession, user_id: int, *, expected=None, on_reward=None, **kwargs) -> Profile:
    from services.profile_editor import locked_profile, refresh_readiness, valid_age

    if "age" in kwargs and not valid_age(kwargs["age"]):
        raise ValueError("Возраст должен быть от 18 до 60 лет")
    profile = await locked_profile(db, user_id)
    was_complete = profile.is_complete
    if expected is not None:
        from services.profile_editor import ProfileConflict, matches_original
        kwargs = {key: value for key, value in kwargs.items()
                  if key not in expected or value != expected[key]}
        if not matches_original(profile, {key: expected[key] for key in kwargs if key in expected}):
            raise ProfileConflict
    for key, value in kwargs.items():
        if hasattr(profile, key):
            setattr(profile, key, value)

    refresh_readiness(profile, kwargs)
    rewarded = None
    if profile.is_complete and not was_complete:
        from services.invites import complete_signup
        rewarded = await complete_signup(db, user_id)
    await db.commit()
    if rewarded and on_reward:
        await on_reward(rewarded)
    await db.refresh(profile)
    return profile


async def get_top_profiles(
    db: AsyncSession,
    viewer_id: int,
    mode: ModeEnum,
    limit: int = 6,
) -> List[Profile]:
    """
    Получить топ-6 студентов для свайпа.
    Исключаем: самого пользователя, уже свайпнутых, забаненных.
    Сортировка: буст → рейтинг.
    """
    # ID уже свайпнутых и тех, на кого отправлена жалоба
    swiped_result = await db.execute(
        select(Swipe.to_user_id).where(Swipe.from_user_id == viewer_id)
    )
    swiped_ids = {row[0] for row in swiped_result.all()}

    reported_result = await db.execute(
        select(Report.reported_id).where(Report.reporter_id == viewer_id)
    )
    for row in reported_result.all():
        swiped_ids.add(row[0])

    swiped_ids.add(viewer_id)

    viewer = await get_profile(db, viewer_id)
    education = await education_filters(db, viewer) if viewer else []
    now = datetime.now(timezone.utc)
    if mode == ModeEnum.career:
        is_complete_cond = (Profile.career_is_complete == True)
    elif mode == ModeEnum.projects:
        is_complete_cond = or_(Profile.project_is_complete == True, Profile.is_complete == True)
    else:
        is_complete_cond = (Profile.is_complete == True)

    result = await db.execute(
        select(Profile)
        .options(
            selectinload(Profile.user).selectinload(User.university),
            selectinload(Profile.user).selectinload(User.privacy),
        )
        .join(User, Profile.user_id == User.id)
        .where(
            and_(
                Profile.is_visible == True,
                visibility.permitted(mode),
                is_complete_cond,
                User.is_active == True,
                available_to(viewer_id),
                ~Profile.user_id.in_(swiped_ids),
                *education,
            )
        )
        .order_by(
            case((and_(User.premium_until.is_not(None), User.premium_until > now), 1), else_=0).desc(),
            case((and_(User.boost_until.is_not(None), User.boost_until > now), 1), else_=0).desc(),
            User.email_verified.desc(),
            Profile.rating_score.desc(),
        )
        .limit(limit)
    )
    return list(result.scalars().all())


SKIP_DELAYS = tuple(timedelta(days=d) for d in (1, 3, 7, 30))


async def get_next_profile(
    db: AsyncSession,
    viewer_id: int,
    mode: Optional[ModeEnum] = None,
    exclude_ids: Optional[Collection[int]] = None,
    *, prepared: Optional[list[int]] = None,
    skipped_only: bool = False,
    deck_offset: int = 0,
) -> Optional[Profile]:
    rows = await _select_profiles(db, viewer_id, mode, exclude_ids, prepared=prepared,
                                  skipped_only=skipped_only, deck_offset=deck_offset)
    return rows[0] if rows else None


async def get_profile_batch(db, viewer_id, mode=None, exclude_ids=None, *, skipped_only=False):
    return await _select_profiles(db, viewer_id, mode, exclude_ids, skipped_only=skipped_only, batch=True)


async def _select_profiles(db, viewer_id, mode, exclude_ids, *, prepared=None, skipped_only=False,
                           deck_offset=0, batch=False):
    """
    В обычной ленте пропуски возвращаются через 1/3/7/30 дней или после нового лайка.
    При ручном пересмотре показываем только пропуски без ожидания, сохраняя фильтры.
    """
    now = datetime.now(timezone.utc)
    current_mode = mode or ModeEnum.dating
    from .feed_policy import setting, decode, delays
    from sqlalchemy import literal
    # One round trip even for a missing profile.
    anchor = select(literal(viewer_id, type_=User.id.type).label('uid')).subquery()
    viewer_profile, raw = (await db.execute(select(Profile, setting().scalar_subquery())
                           .select_from(anchor).outerjoin(Profile, Profile.user_id == anchor.c.uid))).one()
    policy = decode(raw)
    rotation = tuple(policy[f'slot{i}'] for i in range(10))
    intervals = delays(policy)
    cutoff = case(
        *((Swipe.skip_count <= n, now - delay)
          for n, delay in enumerate(intervals[:-1], start=1)),
        else_=now - intervals[-1],
    )
    cooling_down = exists(select(1).where(
        Swipe.from_user_id == viewer_id,
        Swipe.to_user_id == Profile.user_id,
        Swipe.to_project_id.is_(None),
        or_(Swipe.mode == current_mode, Swipe.mode.is_(None)),
        Swipe.action == SwipeAction.skip,
        Swipe.created_at > cutoff,
    ))

    # Фильтры для режима Знакомств (гендер)
    gender_filters = []
    if current_mode == ModeEnum.dating and viewer_profile:
        if viewer_profile.target_gender == "female":
            gender_filters.append(or_(Profile.gender == "female", Profile.gender.is_(None), Profile.gender == ""))
        elif viewer_profile.target_gender == "male":
            gender_filters.append(or_(Profile.gender == "male", Profile.gender.is_(None), Profile.gender == ""))

        if viewer_profile.gender == "male":
            gender_filters.append(
                or_(
                    Profile.target_gender == "male",
                    Profile.target_gender == "all",
                    Profile.target_gender.is_(None),
                    Profile.target_gender == "",
                )
            )
        elif viewer_profile.gender == "female":
            gender_filters.append(
                or_(
                    Profile.target_gender == "female",
                    Profile.target_gender == "all",
                    Profile.target_gender.is_(None),
                    Profile.target_gender == "",
                )
            )

    # Фильтры поиска (возраст, курс, факультет)
    search_filters = []
    if viewer_profile:
        min_a, max_a = age_bounds(viewer_profile)
        if min_a and max_a:
            search_filters.append(
                or_(
                    Profile.age.is_(None),
                    and_(Profile.age >= min_a, Profile.age <= max_a),
                )
            )

        search_filters.extend(await education_filters(db, viewer_profile))

    if current_mode == ModeEnum.career:
        is_complete_cond = (Profile.career_is_complete == True)
    elif current_mode == ModeEnum.projects:
        is_complete_cond = or_(Profile.project_is_complete == True, Profile.is_complete == True)
    else:
        is_complete_cond = (Profile.is_complete == True)

    # Исключение жалоб
    reported_subq = exists(
        select(1).where(
            and_(
                Report.reporter_id == viewer_id,
                Report.reported_id == Profile.user_id,
            )
        )
    )

    # Исключение положительных свайпов (like / superlike) от смотрящего в этом режиме
    liked_subq = exists(
        select(1).where(
            and_(
                Swipe.from_user_id == viewer_id,
                Swipe.to_user_id == Profile.user_id,
                Swipe.to_project_id.is_(None),
                or_(Swipe.mode == current_mode, Swipe.mode.is_(None)),
                Swipe.action.in_([SwipeAction.like, SwipeAction.superlike]),
            )
        )
    )

    # Исключение уже существующих взаимных мэтчей в этом режиме
    matched_subq = exists(
        select(1).where(
            and_(
                Match.mode == current_mode,
                or_(
                    and_(Match.user1_id == viewer_id, Match.user2_id == Profile.user_id),
                    and_(Match.user1_id == Profile.user_id, Match.user2_id == viewer_id),
                ),
            )
        )
    )

    # Подзапрос входящих симпатий кандидата к смотрящему
    incoming_action = (
        select(Swipe.action)
        .where(
            Swipe.from_user_id == Profile.user_id,
            Swipe.to_user_id == viewer_id,
            Swipe.to_project_id.is_(None),
            or_(Swipe.mode == current_mode, Swipe.mode.is_(None)),
            Swipe.action.in_([SwipeAction.superlike, SwipeAction.like]),
        )
        .order_by(Swipe.created_at.desc())
        .limit(1)
        .correlate(Profile)
        .scalar_subquery()
    )
    incoming_time = (
        select(Swipe.created_at)
        .where(
            Swipe.from_user_id == Profile.user_id,
            Swipe.to_user_id == viewer_id,
            Swipe.to_project_id.is_(None),
            or_(Swipe.mode == current_mode, Swipe.mode.is_(None)),
            Swipe.action.in_([SwipeAction.superlike, SwipeAction.like]),
        )
        .order_by(Swipe.created_at.desc())
        .limit(1)
        .correlate(Profile)
        .scalar_subquery()
    )

    # Подзапрос действия и времени свайпа смотрящего к кандидату
    viewer_swipe_action = (
        select(Swipe.action)
        .where(
            Swipe.from_user_id == viewer_id,
            Swipe.to_user_id == Profile.user_id,
            Swipe.to_project_id.is_(None),
            or_(Swipe.mode == current_mode, Swipe.mode.is_(None)),
        )
        .order_by(Swipe.created_at.desc())
        .limit(1)
        .correlate(Profile)
        .scalar_subquery()
    )
    viewer_swipe_time = (
        select(Swipe.created_at)
        .where(
            Swipe.from_user_id == viewer_id,
            Swipe.to_user_id == Profile.user_id,
            Swipe.to_project_id.is_(None),
            or_(Swipe.mode == current_mode, Swipe.mode.is_(None)),
        )
        .order_by(Swipe.created_at.desc())
        .limit(1)
        .correlate(Profile)
        .scalar_subquery()
    )

    # Входящий лайк считается АКТИВНЫМ, если смотрящий его еще не видел/не скипал
    # (viewer_swipe_time is NULL) либо если кандидат поставил новый лайк ПОСЛЕ того, как смотрящий скипнул (incoming_time > viewer_swipe_time)
    is_active_incoming = and_(
        incoming_action.isnot(None),
        or_(viewer_swipe_time.is_(None), incoming_time > viewer_swipe_time),
    )

    # Вычисление уровней приоритета (Priority Tiers):
    # Tier 1: Активный входящий superlike (4) / like (3)
    # Tier 2: Свежие непросмотренные анкеты (2)
    # Tier 3: Доступные для повторного просмотра пропуски (1)
    priority = case(
        (and_(is_active_incoming, incoming_action == SwipeAction.superlike), 4),
        (and_(is_active_incoming, incoming_action == SwipeAction.like), 3),
        (viewer_swipe_action.is_(None), 2),
        else_=1,
    )

    # Базовые условия выборки (исключаем анкеты-пустышки без фото, без имени или с дефолтным "Студент")
    base_conditions = [
        Profile.is_visible == True,
        visibility.permitted(current_mode),
        is_complete_cond,
        User.is_active == True,
        available_to(viewer_id),
        Profile.user_id != viewer_id,
        Profile.name.isnot(None),
        Profile.name != "",
        Profile.name != "Студент",
        or_(
            Profile.avatar_file_id.isnot(None),
            Profile.career_avatar_file_id.isnot(None),
        ),
        ~reported_subq,
        ~liked_subq,
        ~matched_subq,
        viewer_swipe_action == SwipeAction.skip if skipped_only else or_(is_active_incoming, ~cooling_down),
        *gender_filters,
        *search_filters,
    ]

    # Hints affect only tie-breaking. Eligibility, incoming likes and paid
    # priority are recomputed on every request; no profile data is cached.
    hints = []
    if prepared:
        hints.append(case({uid: rank for rank, uid in enumerate(prepared[:2])},
                          value=Profile.user_id, else_=2))
        prepared.clear()
    from .feed_rank import personal_score, rotation_order, delivery_count
    ordering = [priority.desc()]
    if not skipped_only and current_mode != ModeEnum.projects:
        position = await delivery_count(db, viewer_id, current_mode) + deck_offset
        ordering = rotation_order(position, current_mode, now, priority, random_normalized(), rotation)
    relevance = await personal_score(db, viewer_profile, now, policy)
    # Keep popularity bounded: no total rating can outweigh a strong match.
    rating = func.coalesce(Profile.rating_score, 0)
    popularity = case((rating <= 0, 0), (rating >= 100, 100), else_=rating) * (policy['rating'] / 100)
    base_query = (
        select(Profile)
        .options(
            contains_eager(Profile.user).joinedload(User.university),
            contains_eager(Profile.user).joinedload(User.privacy),
        )
        .join(User, Profile.user_id == User.id)
        .order_by(
            *ordering,
            (relevance + popularity).desc(),
            User.email_verified.desc(),
            *hints,
            random_normalized().desc(),
            Profile.rating_score.desc(),
        )
        .limit(1)
    )

    if exclude_ids:
        base_conditions.append(Profile.user_id.not_in(set(exclude_ids)))
    query = base_query.where(*base_conditions)
    if batch:
        if skipped_only or current_mode == ModeEnum.projects:
            return (await db.execute(query.limit(10))).scalars().all()
        from .feed_rank import batch_ids
        ids = await batch_ids(db, viewer_id, current_mode, now, position, priority,
                              relevance + popularity, base_conditions, random_normalized(), rotation)
        if not ids:
            return []
        # Revalidate filters, privacy and exclusions after ranking, including on cache hits.
        select_rows = query.order_by(None).limit(None).where(Profile.user_id.in_(ids))
        rows = (await db.execute(select_rows)).scalars().all()
        by_id = {p.user_id: p for p in rows}
        return [by_id[uid] for uid in ids if uid in by_id]
    if prepared is None:
        return (await db.execute(query)).scalars().all()
    rows = (await db.execute(query.limit(3))).scalars().all()
    prepared.extend(row.user_id for row in rows[1:])
    return rows


async def update_career_profile(
    db: AsyncSession, user_id: int, **kwargs
) -> Optional[Profile]:
    return await update_profile(db, user_id, **kwargs)


# ─────────────────────────────────────────────────────────────
# Swipes & Matches
# ─────────────────────────────────────────────────────────────
class InsufficientSuperlikes(Exception):
    pass


class SwipeEffects:
    """Only the transaction that changed the card may advance progress or notify."""
    changed = False
    created = False
    streak_event = None


async def _lock_swipe_pair(db, from_id, to_id):
    # Lock even when no swipe exists. Stable order also serializes reciprocal likes.
    if db.bind.dialect.name == 'sqlite':
        # Begin a real write transaction before reading (SQLite ignores FOR UPDATE).
        await db.execute(update(User).where(False).values(id=User.id))
    else:
        await db.execute(select(User.id).where(User.id.in_([from_id, to_id]))
                         .order_by(User.id).with_for_update())


async def create_swipe(
    db: AsyncSession,
    from_id: int,
    to_id: int,
    action: SwipeAction,
    mode: ModeEnum = ModeEnum.dating,
    comment: Optional[str] = None,
    to_project_id: Optional[uuid.UUID] = None,
    *, effects: Optional[SwipeEffects] = None, charge: bool = False,
    protect_positive: bool = False,
) -> bool:
    """
    Сохранить свайп с учётом режима (Dating / Career / Projects).
    Возвращает True если это взаимный лайк (мэтч).
    Повторный пропуск во время ожидания без нового лайка не меняет таймер.
    """
    if effects is None:
        effects = SwipeEffects()
    effects.changed = effects.created = False
    effects.streak_event = None
    try:
        if to_project_id:
            from . import applications as apps
            project = await apps._lock(db, to_project_id)
            if project.user_id != to_id or from_id == to_id or mode != ModeEnum.projects:
                raise apps.ApplicationError('Неверные участники отклика')
            if action in apps.POSITIVE:
                result = await apps.submit(db, from_id, to_project_id, message=comment,
                                           superlike=action == SwipeAction.superlike)
                effects.changed = bool(result.get('changed'))
                effects.created = effects.changed and result.get('new_swipe', True)
                return False
            if await apps._ensure(db, project, from_id):
                await db.commit()
                return False
        else:
            await _lock_swipe_pair(db, from_id, to_id)
        now = datetime.now(timezone.utc)
        current_mode = mode or ModeEnum.dating
        # Проверяем, не было ли уже свайпа в этом режиме
        if to_project_id:
            match_cond = and_(
                Swipe.from_user_id == from_id,
                Swipe.to_user_id == to_id,
                Swipe.to_project_id == to_project_id,
            )
        else:
            match_cond = and_(
                Swipe.from_user_id == from_id,
                Swipe.to_user_id == to_id,
                Swipe.to_project_id.is_(None),
                or_(Swipe.mode == current_mode, Swipe.mode.is_(None)),
            )

        existing = await db.execute(
            select(Swipe).where(match_cond).order_by(Swipe.created_at.desc()).limit(1).execution_options(populate_existing=True)
        )
        existing_swipe = existing.scalar_one_or_none()
        if existing_swipe:
            if protect_positive and existing_swipe.action in (SwipeAction.like, SwipeAction.superlike):
                await db.commit()
                return False
            existing_swipe.mode = current_mode
            if to_project_id:
                existing_swipe.to_project_id = to_project_id
            if existing_swipe.action == action and action in (SwipeAction.like, SwipeAction.superlike):
                await db.commit()
                return False
            if existing_swipe.action == action == SwipeAction.skip:
                count = min(max(existing_swipe.skip_count, 1), len(SKIP_DELAYS))
                # SQLite returns naive UTC; PostgreSQL preserves the timezone.
                last = existing_swipe.created_at
                if last.tzinfo is None:
                    last = last.replace(tzinfo=timezone.utc)
                from .feed_policy import setting, decode, delays
                intervals = SKIP_DELAYS if to_project_id else delays(decode(await db.scalar(setting())))
                if not to_project_id and now < last + intervals[count - 1]:
                    newer_like = exists(select(1).where(
                        Swipe.from_user_id == to_id,
                        Swipe.to_user_id == from_id,
                        Swipe.to_project_id.is_(None),
                        or_(Swipe.mode == current_mode, Swipe.mode.is_(None)),
                        Swipe.action.in_([SwipeAction.like, SwipeAction.superlike]),
                        Swipe.created_at > last,
                    ))
                    if not await db.scalar(select(newer_like)):
                        await db.commit()
                        return False
                existing_swipe.skip_count = min(count + 1, len(SKIP_DELAYS))
            else:
                existing_swipe.skip_count = int(action == SwipeAction.skip)
            existing_swipe.action = action
            existing_swipe.created_at = now
            if comment is not None:
                existing_swipe.comment = comment
        else:
            values = dict(from_user_id=from_id, to_user_id=to_id, to_project_id=to_project_id,
                          mode=current_mode, action=action, skip_count=int(action == SwipeAction.skip),
                          comment=comment, created_at=now)
            if db.bind.dialect.name == 'sqlite' and not to_project_id:
                # In-memory SQLite sessions can share one physical transaction.
                from sqlalchemy.dialects.sqlite import insert
                claim = insert(Swipe).values(**values).on_conflict_do_nothing(
                    index_elements=[Swipe.from_user_id, Swipe.to_user_id, Swipe.mode],
                    index_where=Swipe.to_project_id.is_(None))
                if not (await db.execute(claim)).rowcount:
                    await db.commit()
                    return False
            else:
                db.add(Swipe(**values))

        if action == SwipeAction.superlike:
            if charge and not await deduct_superlike(db, from_id, auto_commit=False):
                raise InsufficientSuperlikes
            credit = await db.execute(
                update(Profile).where(Profile.user_id == to_id)
                .values(rating_score=func.coalesce(Profile.rating_score, 0.0) + 1.0)
            )
            if charge and credit.rowcount != 1:
                raise ValueError('Missing superlike recipient')
        await db.flush()
        matched = False
        if to_project_id is None and action in (SwipeAction.like, SwipeAction.superlike):
            matched = await _match_profile_swipe(db, from_id, to_id, current_mode, now)
        if existing_swipe is None:
            effects.streak_event = await record_new_swipe_progress(db, from_id, action)
        await db.commit()
        effects.created = existing_swipe is None
        effects.changed = True
        return matched
    except Exception:
        await db.rollback()
        raise


async def _match_profile_swipe(db, from_id, to_id, current_mode, now):
    target = await get_user(db, to_id)
    instant = target and target.is_fake and target.auto_match_mode == 'instant'
    reverse = await db.scalar(select(Swipe.action).where(
        Swipe.from_user_id == to_id, Swipe.to_user_id == from_id,
        Swipe.mode == current_mode, Swipe.to_project_id.is_(None)).limit(1))
    if instant and reverse is None:
        db.add(Swipe(from_user_id=to_id, to_user_id=from_id, mode=current_mode,
                     action=SwipeAction.like, created_at=now))
        await db.flush()
    if not instant and reverse not in (SwipeAction.like, SwipeAction.superlike):
        return False
    u1, u2 = sorted((from_id, to_id))
    if await db.scalar(select(Match.id).where(
            Match.mode == current_mode, Match.project_id.is_(None),
            or_(and_(Match.user1_id == u1, Match.user2_id == u2),
                and_(Match.user1_id == u2, Match.user2_id == u1))).limit(1)):
        return False
    db.add(Match(user1_id=u1, user2_id=u2, mode=current_mode))
    await db.flush()
    return True


async def get_user_matches(
    db: AsyncSession, user_id: int, mode: Optional[ModeEnum] = None
) -> List[Tuple[Match, User]]:
    """Получить список всех мэтчей пользователя с деталями о партнере (с фильтрацией по режиму)."""
    if not await db.scalar(select(User.id).where(
            User.id == user_id, User.is_active.is_(True), User.deactivated.is_(False))):
        return []
    # Lock the lower-ID sender's swipe first regardless of who opens the list.
    try:
        reverse = aliased(Swipe)
        positive = (SwipeAction.like, SwipeAction.superlike)
        pairs = (select(Swipe.from_user_id, Swipe.to_user_id, Swipe.mode)
                 .join(reverse, and_(reverse.from_user_id == Swipe.to_user_id,
                                     reverse.to_user_id == Swipe.from_user_id,
                                     reverse.mode == Swipe.mode))
                 .join(User, User.id == case((Swipe.from_user_id == user_id, Swipe.to_user_id),
                                             else_=Swipe.from_user_id))
                 .where(Swipe.from_user_id < Swipe.to_user_id,
                        or_(Swipe.from_user_id == user_id, Swipe.to_user_id == user_id),
                        Swipe.to_project_id.is_(None), reverse.to_project_id.is_(None),
                        Swipe.action.in_(positive), reverse.action.in_(positive),
                        User.is_active.is_(True), available_to(user_id))
                 .order_by(Swipe.id).with_for_update(of=Swipe))
        if mode:
            pairs = pairs.where(Swipe.mode == mode)
        mutual = (await db.execute(pairs)).all()
        if mutual:
            rows = await db.execute(select(Match.user1_id, Match.user2_id, Match.mode).where(
                Match.project_id.is_(None), or_(Match.user1_id == user_id, Match.user2_id == user_id)))
            existing = {(min(a,b), max(a,b), m) for a,b,m in rows}
            for a, b, current_mode in set(mutual) - existing:
                db.add(Match(user1_id=a, user2_id=b, mode=current_mode))
            await db.commit()
    except Exception as e:
        await db.rollback()
        logger.warning(f"Failed to auto-heal matches for user {user_id}: {e}")

    # 2. Выбираем все актуальные мэтчи с пакетной загрузкой партнеров (устранение N+1)
    try:
        query = (
            select(Match)
            .options(selectinload(Match.project))
            .where(or_(Match.user1_id == user_id, Match.user2_id == user_id))
        )
        if mode:
            query = query.where(Match.mode == mode)
        query = query.order_by(Match.created_at.desc())

        result = await db.execute(query)
        matches = list(result.scalars().all())

        if not matches:
            return []

        # Собираем уникальные ID партнеров
        seen_pids = set()
        partner_ids = []
        for m in matches:
            pid = m.user2_id if m.user1_id == user_id else m.user1_id
            if pid not in seen_pids and pid != user_id:
                seen_pids.add(pid)
                partner_ids.append(pid)

        # Пакетная загрузка всех партнеров одним SQL-запросом с жадной загрузкой профиля и ВУЗа
        partners_map = {}
        if partner_ids:
            partners_res = await db.execute(
                select(User)
                .options(
                    selectinload(User.profile),
                    selectinload(User.university),
                    selectinload(User.privacy),
                )
                .where(User.id.in_(partner_ids), available_to(user_id))
            )
            for u in partners_res.scalars().all():
                partners_map[u.id] = u

        partner_matches = []
        added_keys = set()
        for m in matches:
            partner_id = m.user2_id if m.user1_id == user_id else m.user1_id
            if partner_id == user_id:
                continue
            # Составной ключ: разделяет диалоги одного партнёра по режимам и проектам
            match_key = (partner_id, m.mode, m.project_id)
            if match_key in added_keys:
                continue
            partner = partners_map.get(partner_id)
            if partner and getattr(partner, "is_active", True):
                added_keys.add(match_key)
                partner_matches.append((m, partner))
        return partner_matches
    except Exception as e:
        await db.rollback()
        logger.error(f"Error querying matches for user {user_id}: {e}", exc_info=True)
        return []


# ─────────────────────────────────────────────────────────────
# Chat & Telegram Reveal
# ─────────────────────────────────────────────────────────────
async def get_match_by_id(db: AsyncSession, match_id: uuid.UUID) -> Optional[Match]:
    """Получить матч по его UUID."""
    res = await db.execute(select(Match).where(Match.id == match_id))
    return res.scalar_one_or_none()


async def get_match_between_users(
    db: AsyncSession,
    user1_id: int,
    user2_id: int,
    mode: Optional[ModeEnum] = None,
    project_id: Optional[uuid.UUID] = None,
) -> Optional[Match]:
    """Найти существующий матч между двумя пользователями."""
    query = (
        select(Match)
        .options(selectinload(Match.project))
        .where(
            or_(
                and_(Match.user1_id == user1_id, Match.user2_id == user2_id),
                and_(Match.user1_id == user2_id, Match.user2_id == user1_id),
            )
        )
    )
    if mode:
        query = query.where(Match.mode == mode)
    if project_id is not None:
        query = query.where(Match.project_id == project_id)
    res = await db.execute(query.order_by(Match.created_at.desc()).limit(1))
    return res.scalar_one_or_none()


async def get_chat_message_page(
    db: AsyncSession, match_id: uuid.UUID, limit: int = 50, offset: int = 0,
    *, before_id: Optional[uuid.UUID] = None, after_id: Optional[uuid.UUID] = None,
) -> tuple[List[ChatMessage], bool]:
    from sqlalchemy import tuple_
    from sqlalchemy.orm import aliased

    if before_id and after_id:
        raise ValueError("Only one chat cursor is allowed")
    query = select(ChatMessage).where(ChatMessage.match_id == match_id)
    cursor_id = before_id or after_id
    if cursor_id:
        anchor = aliased(ChatMessage)
        same_chat = and_(anchor.match_id == match_id, anchor.id == cursor_id)
        if await db.scalar(select(anchor.id).where(same_chat)) is None:
            raise LookupError("Unknown chat cursor")
        # Compare stored timestamps directly, including SQLite server defaults.
        key = tuple_(ChatMessage.created_at, ChatMessage.id)
        cursor = tuple_(anchor.created_at, anchor.id)
        query = query.join(anchor, same_chat).where(key > cursor if after_id else key < cursor)
    ordering = (ChatMessage.created_at, ChatMessage.id)
    if not after_id:
        ordering = tuple(column.desc() for column in ordering)
    rows = list(await db.scalars(query.order_by(*ordering).offset(offset).limit(limit + 1)))
    page = rows[:limit]
    return (page if after_id else page[::-1]), len(rows) > limit


async def get_chat_messages(
    db: AsyncSession, match_id: uuid.UUID, limit: int = 50, offset: int = 0
) -> List[ChatMessage]:
    page, _ = await get_chat_message_page(db, match_id, limit, offset)
    return page


async def create_chat_message(
    db: AsyncSession,
    match_id: uuid.UUID,
    sender_id: int,
    text: str,
    msg_type: str = "text",
) -> ChatMessage:
    """Создать новое сообщение во внутреннем чате."""
    msg = ChatMessage(
        id=uuid.uuid4(),
        match_id=match_id,
        sender_id=sender_id,
        text=text.strip()[:2000],
        msg_type=msg_type,
        is_read=False,
    )
    db.add(msg)
    await db.commit()
    await db.refresh(msg)
    return msg


async def mark_chat_messages_as_read(
    db: AsyncSession, match_id: uuid.UUID, reader_id: int
) -> int:
    """Пометить входящие сообщения как прочитанные."""
    res = await db.execute(
        update(ChatMessage)
        .where(
            and_(
                ChatMessage.match_id == match_id,
                ChatMessage.sender_id != reader_id,
                ChatMessage.is_read == False,
            )
        )
        .values(is_read=True)
    )
    await db.commit()
    return res.rowcount or 0


async def get_unread_messages_count(
    db: AsyncSession, match_id: uuid.UUID, reader_id: int
) -> int:
    """Получить количество непрочитанных сообщений в данном чате."""
    res = await db.scalar(
        select(func.count(ChatMessage.id)).where(
            and_(
                ChatMessage.match_id == match_id,
                ChatMessage.sender_id != reader_id,
                ChatMessage.is_read == False,
            )
        )
    )
    return res or 0


async def get_last_chat_message(
    db: AsyncSession, match_id: uuid.UUID
) -> Optional[ChatMessage]:
    """Получить самое последнее сообщение в диалоге."""
    res = await db.execute(
        select(ChatMessage)
        .where(ChatMessage.match_id == match_id)
        .order_by(ChatMessage.created_at.desc())
        .limit(1)
    )
    return res.scalar_one_or_none()


async def approve_match_telegram(
    db: AsyncSession, match_id: uuid.UUID, user_id: int
) -> Tuple[Optional[Match], bool]:
    """
    Дать разрешение на открытие Telegram для указанного участника.
    Возвращает (match, is_now_unlocked): True если оба теперь одобрили контакт.
    """
    match, message = await record_telegram_consent(db, match_id, user_id, "Собеседник")
    return match, bool(message and message.msg_type == "tg_approved")


async def record_telegram_consent(
    db: AsyncSession, match_id: uuid.UUID, user_id: int, name: str,
) -> Tuple[Optional[Match], Optional[ChatMessage]]:
    # The conditional write serializes concurrent participants and rejects retries.
    first = Match.user1_id == user_id
    second = Match.user2_id == user_id
    eligible = select(User.id).where(User.is_active.is_(True), available_to(user_id))
    permitted = and_(Match.id == match_id, or_(first, second),
                     Match.user1_id.in_(eligible), Match.user2_id.in_(eligible))
    changed = await db.scalar(
        update(Match).where(
            permitted,
            or_(and_(first, Match.user1_tg_approved.is_(False)),
                and_(second, Match.user2_tg_approved.is_(False))),
        ).values(
            user1_tg_approved=or_(first, Match.user1_tg_approved),
            user2_tg_approved=or_(second, Match.user2_tg_approved),
        ).returning(Match.id).execution_options(synchronize_session=False)
    )
    match = await db.scalar(select(Match).where(permitted).execution_options(populate_existing=True))
    if not match:
        await db.rollback()
        return None, None
    message = None
    if changed:
        if match.is_tg_unlocked:
            match.tg_unlocked_at = datetime.now(timezone.utc)
            text = "🎉 Взаимное согласие получено! Теперь вы можете перейти в Telegram."
        else:
            text = f"✨ {name} предлагает перейти в Telegram! Нажми кнопку выше, чтобы открыть контакты взаимно."
        message = ChatMessage(match_id=match_id, sender_id=user_id, text=text[:2000],
                              msg_type="tg_approved" if match.is_tg_unlocked else "tg_request")
        db.add(message)
    await db.commit()
    return match, message


async def delete_match_by_id(
    db: AsyncSession, match_id: uuid.UUID, user_id: int
) -> bool:
    """Удалить мэтч и связанный чат (доступно только участнику матча)."""
    res = await db.execute(select(Match).where(Match.id == match_id))
    match = res.scalar_one_or_none()
    if not match:
        return False
    if match.user1_id != user_id and match.user2_id != user_id:
        return False
    if match.project_id is None:
        a, b = match.user1_id, match.user2_id
        await db.execute(delete(Swipe).where(
            Swipe.mode == match.mode, Swipe.to_project_id.is_(None),
            Swipe.action.in_((SwipeAction.like, SwipeAction.superlike)),
            or_(and_(Swipe.from_user_id == a, Swipe.to_user_id == b),
                and_(Swipe.from_user_id == b, Swipe.to_user_id == a)),
        ))
    await db.delete(match)
    await db.commit()
    return True



# ─────────────────────────────────────────────────────────────
# Achievements
# ─────────────────────────────────────────────────────────────
ACHIEVEMENT_SCORES = {
    "case_participant": 25.0,
    "place_3": 50.0,
    "place_2": 75.0,
    "place_1": 100.0,
    "volunteer": 20.0,
    "internship": 60.0,
    "forum_attender": 15.0,
    "forum_speaker": 40.0,
    # Fallback/compatibility
    "gpa": 10.0,
    "competition": 15.0,
    "case": 25.0,
    "olympiad": 20.0,
    "diploma": 30.0,
    "publication": 20.0,
    "participation": 5.0,
}

ACHIEVEMENT_LABELS = {
    "case_participant": "💼 Участие в хакатоне / кейс-чемпионате",
    "place_3": "🥉 Призовое 3-е место",
    "place_2": "🥈 Призовое 2-е место",
    "place_1": "🥇 Победа / 1-е место",
    "volunteer": "🤝 Участие в волонтёрском проекте",
    "internship": "👔 Прохождение стажировки",
    "forum_attender": "🏛 Посещение форума / конференции",
    "forum_speaker": "🎤 Выступление на форуме / конференции",
    # Дополнительные / устаревшие типы
    "gpa": "📊 GPA / Успеваемость",
    "competition": "🥇 Соревнования",
    "case": "💼 Кейс-чемпионат",
    "olympiad": "🏆 Победа в олимпиаде",
    "diploma": "🎓 Диплом с отличием",
    "publication": "📝 Публикация",
    "participation": "🎯 Участие",
}


async def approve_achievement(db: AsyncSession, achievement_id, admin_id: int) -> None:
    """Подтвердить достижение и аддитивно начислить очки к рейтингу (сохраняя остальные бонусы)."""
    result = await db.execute(
        select(Achievement).where(Achievement.id == achievement_id).with_for_update()
    )
    achievement = result.scalar_one_or_none()
    if not achievement or achievement.verified == VerifiedStatus.approved:
        return

    score = ACHIEVEMENT_SCORES.get(achievement.type.value, 5.0)
    achievement.verified = VerifiedStatus.approved
    achievement.verified_by = admin_id
    achievement.verified_at = datetime.now(timezone.utc)
    achievement.score = score

    # Аддитивно прибавляем баллы за достижение, не затирая рейтинг за email, суперлайки и промокоды
    await db.execute(
        update(Profile)
        .where(Profile.user_id == achievement.user_id)
        .values(rating_score=func.coalesce(Profile.rating_score, 0.0) + score)
    )

    # BUG-11 FIX: Начисляем студенту +75 зачётов за подтвержденное модератором достижение (в той же транзакции)
    try:
        from bot.services.economy_service import reward_achievement_approved
        await reward_achievement_approved(db, achievement.user_id, achievement.id, auto_commit=False)
    except Exception as e:
        logger.warning(f"Failed to grant reward for approved achievement {achievement.id}: {e}")

    await db.commit()


async def reject_achievement(
    db: AsyncSession, achievement_id, admin_id: int, reason: str
) -> None:
    await db.execute(
        update(Achievement)
        .where(Achievement.id == achievement_id)
        .values(
            verified=VerifiedStatus.rejected,
            verified_by=admin_id,
            reject_reason=reason,
            verified_at=datetime.now(timezone.utc),
        )
    )
    await db.commit()


# ─────────────────────────────────────────────────────────────
# Payments
# ─────────────────────────────────────────────────────────────
async def create_payment(
    db: AsyncSession,
    user_id: int,
    product: PaymentProduct,
    amount_rub: float,
    product_code: Optional[str] = None,
) -> Payment:
    code = product_code or (product.value if hasattr(product, "value") else str(product))
    payment = Payment(user_id=user_id, product=product, product_code=code, amount_rub=amount_rub)
    db.add(payment)
    await db.commit()
    await db.refresh(payment)
    return payment


_TIMED_FIELDS = ('premium', 'boost')


def _expiries(user):
    return {k: _to_utc_aware(getattr(user, k + '_until')) for k in _TIMED_FIELDS}


async def _grant_history(db, uid):
    # Account lock serializes settlements. Include refunded rows: they may
    # contain the only record of an intervening non-payment grant.
    rows = await db.execute(select(Payment.id, Payment.status, Payment.snapshot).where(
        Payment.user_id == uid, Payment.status != PaymentStatus.pending))
    history = [(data['_grant'], pid, status) for pid, status, data in rows
               if data and '_grant' in data]
    return sorted(history, key=lambda row: row[0]['seq'])


def _replay(history, omit=None):
    expiry = dict.fromkeys(_TIMED_FIELDS)
    for event, pid, status in history:
        at = datetime.fromisoformat(event['at'])
        for kind, stamp in event['baseline'].items():
            expiry[kind] = datetime.fromisoformat(stamp) if stamp else None
        for kind, seconds in event['extensions'].items():
            expiry[kind] = (expiry[kind] or at) + timedelta(seconds=seconds)
        if pid == omit or status != PaymentStatus.succeeded:
            continue
        for kind, seconds in event['durations'].items():
            expiry[kind] = max(expiry[kind] or at, at) + timedelta(seconds=seconds)
        if event.get('premium_boost'):
            expiry['boost'] = max(expiry['boost'] or at, expiry['premium'])
    return expiry


async def _grant_time(db, payment, user, rewards, premium_boost=False):
    durations = {}
    for kind, value in rewards:
        if kind in _TIMED_FIELDS:
            delta = timedelta(days=value) if kind == 'premium' else timedelta(hours=value)
            if delta <= timedelta(0):
                raise ValueError('Invalid entitlement duration')
            durations[kind] = durations.get(kind, 0) + delta.total_seconds()
    if not durations:
        return
    history = await _grant_history(db, user.id)
    expected = _replay(history)
    at = datetime.now(timezone.utc)
    baseline, extensions = {}, {}
    for kind, current in _expiries(user).items():
        prior = expected[kind]
        if prior == current:
            continue
        if prior and prior > at and current and current > prior:
            extensions[kind] = (current - prior).total_seconds()
        else:
            # New independent period, pre-existing access or an explicit reset.
            baseline[kind] = current.isoformat() if current else None
    event = dict(seq=len(history), at=at.isoformat(), baseline=baseline,
                 extensions=extensions, durations=durations, premium_boost=premium_boost)
    payment.snapshot = {**payment.snapshot, '_grant': event}
    for kind, seconds in durations.items():
        field = kind + '_until'
        current = _to_utc_aware(getattr(user, field))
        setattr(user, field, max(current or at, at) + timedelta(seconds=seconds))
    if premium_boost:
        user.boost_until = max(_to_utc_aware(user.boost_until) or at, user.premium_until)


async def _refund_time(db, payment, user):
    if not (payment.snapshot or {}).get('_grant'):
        logger.warning('No grant provenance; reconcile timed benefits for payment %s', payment.id)
        return
    history = await _grant_history(db, user.id)
    expected = _replay(history)
    remaining = _replay(history, omit=payment.id)
    now = datetime.now(timezone.utc)
    for kind, current in _expiries(user).items():
        prior = expected[kind]
        if not prior or prior == remaining[kind] or not current or current < prior:
            continue
        if prior <= now and current > prior:
            continue  # A separate grant after expiry cannot be attributed to this order.
        anchor = datetime.fromisoformat(payment.snapshot['_grant']['at'])
        revised = max(remaining[kind] or anchor, anchor) + (current - prior) if current > prior else remaining[kind]
        setattr(user, kind + '_until', revised if revised and revised > now else None)


async def _settle_shop_order(db, payment, refund=False):
    """Apply immutable checkout terms under the payment and account locks."""
    from types import SimpleNamespace
    data = payment.snapshot
    uid = payment.user_id
    user = await db.scalar(select(User).where(User.id == uid).with_for_update().execution_options(populate_existing=True))
    code = data['code']
    if data['kind'] == 'pack':
        total = int(data['total_credits'])
        if total <= 0:
            raise ValueError('Invalid order credits')
        starter = code == 'starter_pack_99'
        if starter and not refund and user.has_bought_starter_pack:
            raise ValueError('Starter already granted; reconcile duplicate payment')
        operation = deduct_user_credits_forced if refund else add_user_credits
        await operation(db, uid, total, tx_type='refund' if refund else 'donate',
                        description=('Возврат' if refund else 'Пополнение') + f' · {payment.amount_rub} ₽',
                        reference_id=str(payment.id), auto_commit=False)
        rewards = data.get('rewards', [])
        if starter:
            user.has_bought_starter_pack = not refund
            rewards = [('boost',24), ('rewind',3), ('freeze',1)]
    elif data['kind'] == 'item':
        rewards = [(data['bonus_type'], data.get('bonus_value') or 1)]
        if data.get('extra_likes'):
            rewards.append(('superlike', data['extra_likes']))
    else:
        raise ValueError('Invalid checkout kind')
    if not refund:
        await _grant_time(db, payment, user, rewards, premium_boost=data.get('premium_boost', False))
    elif any(kind in _TIMED_FIELDS for kind, _ in rewards):
        await _refund_time(db, payment, user)
    for kind, value in rewards:
        if kind in _TIMED_FIELDS:
            continue
        days = data.get('duration_days') or 30
        if not refund:
            await _apply_shop_reward(db, user, SimpleNamespace(code=code, bonus_type=kind, bonus_value=value, duration_days=days))
        elif kind in ('superlike', 'freeze'):
            field = 'superlike_balance' if kind == 'superlike' else 'streak_freeze_count'
            setattr(user, field, max(0, (getattr(user, field) or 0) - value))
        elif kind in ('rewind', 'frame'):
            inv = await db.scalar(select(UserInventoryItem).where(UserInventoryItem.user_id == uid,
                UserInventoryItem.item_code == ('rewind' if kind == 'rewind' else code)).with_for_update())
            if inv and kind == 'rewind':
                inv.quantity = max(0, inv.quantity - value)
            elif inv and inv.expires_at:
                inv.expires_at = _to_utc_aware(inv.expires_at) - timedelta(days=days)
                if inv.expires_at <= datetime.now(timezone.utc):
                    inv.is_equipped = False
                    if user.equipped_frame == code:
                        user.equipped_frame = None


async def _legacy_time(db, payment, code, kind, value, likes=0):
    payment.snapshot = dict(kind='item', code=code, bonus_type=kind, bonus_value=value,
                            premium_boost=kind == 'premium', extra_likes=likes)
    await _settle_shop_order(db, payment)


async def confirm_payment(db: AsyncSession, yookassa_payment_id: str) -> Optional[Payment]:
    """Подтвердить платёж и начислить товар в единой атомарной транзакции."""
    result = await db.execute(
        select(Payment).where(Payment.yookassa_payment_id == yookassa_payment_id).with_for_update().execution_options(populate_existing=True)
    )
    payment = result.scalar_one_or_none()
    if not payment or payment.status != PaymentStatus.pending:
        return None

    payment.status = PaymentStatus.succeeded
    payment.updated_at = datetime.now(timezone.utc)

    if payment.snapshot:
        try:
            await _settle_shop_order(db, payment)
            payment.checkout_url = None
            from services.growth import capture
            await capture(db, payment)
            await db.commit()
            return payment
        except Exception:
            await db.rollback()
            raise

    # Начисляем товар динамически на основе каталога (без промежуточных commit!)
    try:
        from bot.utils.dynamic_settings import get_payment_products_catalog
        catalog = await get_payment_products_catalog()
        catalog_map = {p["id"]: p for p in catalog}
        prod_val = (
            getattr(payment, "product_code", None)
            or (payment.product.value if hasattr(payment.product, "value") else str(payment.product))
        )
        prod_meta = catalog_map.get(prod_val)
        now = datetime.now(timezone.utc)
        if prod_meta:
            btype = prod_meta.get("bonus_type")
            bval = int(prod_meta.get("bonus_value", 1))
            if btype == "superlikes":
                await add_superlikes(db, payment.user_id, bval, auto_commit=False)
            elif btype in ('boost', 'premium'):
                await _legacy_time(db, payment, prod_val, btype, bval)
            elif btype == "credits":
                await add_user_credits(
                    db,
                    payment.user_id,
                    bval,
                    tx_type="donate",
                    description=f"Покупка зачётов ({payment.amount_rub} ₽)",
                    reference_id=prod_val,
                    auto_commit=False,
                )
        else:
            if prod_val == "starter_pack_99" or payment.product == PaymentProduct.starter_pack_99:
                u_res = await db.execute(select(User).where(User.id == payment.user_id).with_for_update())
                user = u_res.scalar_one_or_none()
                if user and user.has_bought_starter_pack:
                    await add_user_credits(
                        db,
                        payment.user_id,
                        100,
                        tx_type="donate",
                        description="Повторная покупка стартового набора (компенсация 100 🎓)",
                        reference_id=f"starter_pack_repeat_{payment.id}",
                        auto_commit=False,
                    )
                else:
                    await add_user_credits(
                        db,
                        payment.user_id,
                        300,
                        tx_type="donate",
                        description="Стартовый набор первокурсника (99 ₽)",
                        reference_id="starter_pack_99",
                        auto_commit=False,
                    )
                    if user:
                        user.has_bought_starter_pack = True
                        payment.snapshot = dict(kind='pack', code='starter_pack_99', total_credits=300)
                        await _grant_time(db, payment, user, [('boost', 24)])
                        user.streak_freeze_count = (user.streak_freeze_count or 0) + 1
                        inv_res = await db.execute(
                            select(UserInventoryItem).where(
                                and_(
                                    UserInventoryItem.user_id == user.id,
                                    UserInventoryItem.item_code == "rewind",
                                )
                            ).with_for_update()
                        )
                        rewind_item = inv_res.scalar_one_or_none()
                        if rewind_item:
                            rewind_item.quantity += 3
                        else:
                            db.add(UserInventoryItem(user_id=user.id, item_code="rewind", quantity=3))
            elif prod_val == "credits_100":
                await add_user_credits(db, payment.user_id, 100, tx_type="donate", description="Пакет «Шпаргалка» (100 🎓)", reference_id=prod_val, auto_commit=False)
            elif prod_val == "credits_300":
                await add_user_credits(db, payment.user_id, 330, tx_type="donate", description="Пакет «Студенческий» (330 🎓)", reference_id=prod_val, auto_commit=False)
            elif prod_val == "credits_700":
                await add_user_credits(db, payment.user_id, 800, tx_type="donate", description="Пакет «Сессия закрыта» (800 🎓)", reference_id=prod_val, auto_commit=False)
            elif prod_val == "credits_1500":
                await add_user_credits(db, payment.user_id, 1800, tx_type="donate", description="Пакет «Красный диплом» (1800 🎓)", reference_id=prod_val, auto_commit=False)
            elif prod_val == "credits_3000":
                await add_user_credits(db, payment.user_id, 3800, tx_type="donate", description="Пакет «Грант ректора» (3800 🎓)", reference_id=prod_val, auto_commit=False)
            elif prod_val == "credits_6000":
                await add_user_credits(db, payment.user_id, 8000, tx_type="donate", description="Пакет «Кампусный инвестор» (8000 🎓)", reference_id=prod_val, auto_commit=False)
            elif prod_val == "superlike_1" or payment.product == PaymentProduct.superlike_1:
                await add_superlikes(db, payment.user_id, 1, auto_commit=False)
            elif prod_val == "superlike_3" or payment.product == PaymentProduct.superlike_3:
                await add_superlikes(db, payment.user_id, 3, auto_commit=False)
            elif prod_val == "superlike_5" or payment.product == PaymentProduct.superlike_5:
                await add_superlikes(db, payment.user_id, 5, auto_commit=False)
            elif prod_val == "superlike_10" or payment.product == PaymentProduct.superlike_10:
                await add_superlikes(db, payment.user_id, 10, auto_commit=False)
            elif prod_val == "boost_24h" or payment.product == PaymentProduct.boost_24h:
                await _legacy_time(db, payment, prod_val, 'boost', 24)
            elif prod_val == "premium_7d":
                await _legacy_time(db, payment, prod_val, 'premium', 7)
            elif prod_val in ("premium_1m", "premium_30d") or payment.product == PaymentProduct.premium_1m:
                await _legacy_time(db, payment, prod_val, 'premium', 30, 10)
    except Exception as exc:
        logger.error(
            f"[SECURITY] Fulfillment failed for payment {payment.id} (user {payment.user_id}, product {payment.product}): {exc}",
            exc_info=True,
        )
        await db.rollback()
        raise

    from services.growth import capture
    await capture(db, payment)
    await db.commit()
    return payment


async def process_payment_refund(
    db: AsyncSession, yookassa_payment_id: str, reason: str = "refund"
) -> Optional[Payment]:
    """
    Обработка отмены/возврата платежа (refund/chargeback) в единой атомарной транзакции.
    Переводит статус платежа в refunded/canceled и отзывает начисленные блага.
    """
    result = await db.execute(
        select(Payment).where(Payment.yookassa_payment_id == yookassa_payment_id).with_for_update().execution_options(populate_existing=True)
    )
    payment = result.scalar_one_or_none()
    if not payment:
        return None

    if payment.status in (PaymentStatus.refunded, PaymentStatus.canceled):
        return payment

    # Если платёж был успешно подтверждён ранее, отзываем начисленные товары
    if payment.status == PaymentStatus.succeeded and payment.snapshot:
        await _settle_shop_order(db, payment, refund=True)
    elif payment.status == PaymentStatus.succeeded:
        user = await get_user(db, payment.user_id)
        if user:
            prod_val = (
                getattr(payment, "product_code", None)
                or (payment.product.value if hasattr(payment.product, "value") else str(payment.product))
            )
            try:
                from bot.utils.dynamic_settings import get_payment_products_catalog
                catalog = await get_payment_products_catalog()
                catalog_map = {p["id"]: p for p in catalog}
            except Exception:
                catalog_map = {}

            prod_meta = catalog_map.get(prod_val)
            if prod_meta:
                btype = prod_meta.get("bonus_type")
                bval = int(prod_meta.get("bonus_value", 1))
                if btype == "superlikes":
                    user.superlike_balance = max(0, (user.superlike_balance or 0) - bval)
                elif btype in ('boost', 'premium'):
                    await _refund_time(db, payment, user)
                elif btype == "credits":
                    await deduct_user_credits_forced(
                        db, payment.user_id, bval,
                        tx_type="refund",
                        description=f"Отзыв зачётов (возврат {payment.amount_rub} ₽)",
                        reference_id=prod_val,
                        auto_commit=False,
                    )
            else:
                if prod_val == "starter_pack_99" or payment.product == PaymentProduct.starter_pack_99:
                    await deduct_user_credits_forced(
                        db, payment.user_id, 300,
                        tx_type="refund",
                        description="Отзыв стартового набора (возврат 99 ₽)",
                        reference_id="starter_pack_99",
                        auto_commit=False,
                    )
                    user.has_bought_starter_pack = False
                    await _refund_time(db, payment, user)
                    user.streak_freeze_count = max(0, (user.streak_freeze_count or 0) - 1)
                    inv_res = await db.execute(
                        select(UserInventoryItem).where(
                            and_(
                                UserInventoryItem.user_id == user.id,
                                UserInventoryItem.item_code == "rewind",
                            )
                        )
                    )
                    rewind_item = inv_res.scalar_one_or_none()
                    if rewind_item:
                        rewind_item.quantity = max(0, rewind_item.quantity - 3)
                elif prod_val == "credits_100":
                    await deduct_user_credits_forced(db, payment.user_id, 100, tx_type="refund", description="Отзыв пакета «Шпаргалка»", reference_id=prod_val, auto_commit=False)
                elif prod_val == "credits_300":
                    await deduct_user_credits_forced(db, payment.user_id, 330, tx_type="refund", description="Отзыв пакета «Студенческий»", reference_id=prod_val, auto_commit=False)
                elif prod_val == "credits_700":
                    await deduct_user_credits_forced(db, payment.user_id, 800, tx_type="refund", description="Отзыв пакета «Сессия закрыта»", reference_id=prod_val, auto_commit=False)
                elif prod_val == "credits_1500":
                    await deduct_user_credits_forced(db, payment.user_id, 1800, tx_type="refund", description="Отзыв пакета «Красный диплом»", reference_id=prod_val, auto_commit=False)
                elif prod_val == "credits_3000":
                    await deduct_user_credits_forced(db, payment.user_id, 3800, tx_type="refund", description="Отзыв пакета «Грант ректора»", reference_id=prod_val, auto_commit=False)
                elif prod_val == "credits_6000":
                    await deduct_user_credits_forced(db, payment.user_id, 8000, tx_type="refund", description="Отзыв пакета «Кампусный инвестор»", reference_id=prod_val, auto_commit=False)
                elif prod_val == "superlike_1" or payment.product == PaymentProduct.superlike_1:
                    user.superlike_balance = max(0, (user.superlike_balance or 0) - 1)
                elif prod_val == "superlike_3" or payment.product == PaymentProduct.superlike_3:
                    user.superlike_balance = max(0, (user.superlike_balance or 0) - 3)
                elif prod_val == "superlike_5" or payment.product == PaymentProduct.superlike_5:
                    user.superlike_balance = max(0, (user.superlike_balance or 0) - 5)
                elif prod_val == "superlike_10" or payment.product == PaymentProduct.superlike_10:
                    user.superlike_balance = max(0, (user.superlike_balance or 0) - 10)
                elif prod_val in ('boost_24h', 'premium_1m', 'premium_30d', 'premium_7d') or payment.product in (PaymentProduct.boost_24h, PaymentProduct.premium_1m):
                    await _refund_time(db, payment, user)

    if payment.status == PaymentStatus.succeeded:
        from decimal import Decimal
        from services.growth import reverse
        await reverse(db, payment.id, int(Decimal(str(payment.amount_rub)) * 100))
    payment.status = PaymentStatus.refunded if reason == "refund" else PaymentStatus.canceled
    payment.updated_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(payment)
    return payment


async def check_user_can_buy_starter_pack(db: AsyncSession, user_id: int) -> bool:
    """Проверяет, может ли пользователь купить стартовый набор (не более 1 раза на аккаунт)."""
    user = await get_user(db, user_id)
    if not user:
        return False
    if getattr(user, "has_bought_starter_pack", False):
        return False

    res = await db.execute(
        select(func.count(Payment.id)).where(
            and_(
                Payment.user_id == user_id,
                Payment.product == PaymentProduct.starter_pack_99,
                Payment.status == PaymentStatus.succeeded,
            )
        )
    )
    count = res.scalar() or 0
    if count > 0:
        user.has_bought_starter_pack = True
        await db.commit()
        return False
    return True


# ─────────────────────────────────────────────────────────────
# Премиум и Входящие лайки
# ─────────────────────────────────────────────────────────────
async def set_user_premium(
    db: AsyncSession,
    user_id: int,
    days: Optional[int] = 30,
    until: Optional[datetime] = None,
    auto_commit: bool = True,
) -> datetime:
    """Устанавливает или продлевает Premium-статус пользователя."""
    user = await get_user(db, user_id)
    now = datetime.now(timezone.utc)
    if until:
        new_premium_until = _to_utc_aware(until)
    else:
        current_until = _to_utc_aware(user.premium_until) if user else None
        base_time = current_until if (current_until and current_until > now) else now
        new_premium_until = base_time + timedelta(days=days or 30)

    current_boost = _to_utc_aware(user.boost_until) if user else None
    new_boost = max(current_boost or now, new_premium_until)

    await db.execute(
        update(User)
        .where(User.id == user_id)
        .values(premium_until=new_premium_until, boost_until=new_boost)
    )
    if auto_commit:
        await db.commit()
    else:
        await db.flush()
    return new_premium_until


async def revoke_user_premium(db: AsyncSession, user_id: int) -> bool:
    """Снимает Premium-статус пользователя."""
    await db.execute(
        update(User)
        .where(User.id == user_id)
        .values(premium_until=None)
    )
    await db.commit()
    return True


async def get_incoming_likes(
    db: AsyncSession,
    user_id: int,
    limit: int = 30,
    mode: Optional[ModeEnum] = None,
) -> List[Swipe]:
    """
    Возвращает список входящих лайков/суперлайков для user_id от пользователей,
    которым user_id ещё не поставил ответный свайп (like/superlike/skip).
    """
    swiped_conds = [
        Swipe.from_user_id == user_id,
    ]
    if mode:
        swiped_conds.append(Swipe.mode == mode)

    swiped_subq = select(Swipe.to_user_id).where(and_(*swiped_conds))

    query_conds = [
        Swipe.to_user_id == user_id,
        Swipe.action.in_([SwipeAction.like, SwipeAction.superlike]),
        User.is_active == True,
        Profile.is_visible == True,
        visibility.permitted('incoming'),
        available_to(user_id),
        ~Swipe.from_user_id.in_(swiped_subq),
    ]
    if mode:
        query_conds.append(Swipe.mode == mode)

    result = await db.execute(
        select(Swipe)
        .options(
            selectinload(Swipe.from_user).selectinload(User.profile),
            selectinload(Swipe.from_user).selectinload(User.university),
        )
        .join(User, Swipe.from_user_id == User.id)
        .join(Profile, Profile.user_id == User.id)
        .where(and_(*query_conds))
        .order_by(
            case((Swipe.action == SwipeAction.superlike, 1), else_=0).desc(),
            Swipe.created_at.desc(),
        )
        .limit(limit)
    )
    return list(result.scalars().all())


async def get_incoming_likes_count(
    db: AsyncSession,
    user_id: int,
    mode: Optional[ModeEnum] = None,
) -> int:
    """Количество непросмотренных входящих лайков."""
    swiped_conds = [
        Swipe.from_user_id == user_id,
    ]
    if mode:
        swiped_conds.append(Swipe.mode == mode)

    swiped_subq = select(Swipe.to_user_id).where(and_(*swiped_conds))

    query_conds = [
        Swipe.to_user_id == user_id,
        Swipe.action.in_([SwipeAction.like, SwipeAction.superlike]),
        User.is_active == True,
        Profile.is_visible == True,
        visibility.permitted('incoming'),
        available_to(user_id),
        ~Swipe.from_user_id.in_(swiped_subq),
    ]
    if mode:
        query_conds.append(Swipe.mode == mode)

    result = await db.scalar(
        select(func.count(Swipe.id))
        .join(User, Swipe.from_user_id == User.id)
        .join(Profile, Profile.user_id == User.id)
        .where(and_(*query_conds))
    )
    return result or 0


async def get_unlocked_like_target_ids(db: AsyncSession, user_id: int) -> Set[int]:
    """Возвращает множество ID пользователей, чьи симпатии разблокированы текущим пользователем за зачёты."""
    result = await db.execute(
        select(EconomyTransaction.reference_id).where(
            and_(
                EconomyTransaction.user_id == user_id,
                EconomyTransaction.tx_type == "like_unlock",
            )
        )
    )
    unlocked = set()
    for row in result.scalars().all():
        if row and str(row).isdigit():
            unlocked.add(int(row))
    return unlocked


# ─────────────────────────────────────────────────────────────
# Employer Access
# ─────────────────────────────────────────────────────────────
async def get_employer_profiles(
    db: AsyncSession,
    employer_id: int,
    status: Optional[str] = None,
    vacancy_id: Optional[uuid.UUID] = None,
) -> List[EmployerProfileAccess]:
    query = (
        select(EmployerProfileAccess)
        .join(Profile, EmployerProfileAccess.profile_id == Profile.id)
        .join(User, Profile.user_id == User.id)
        .outerjoin(UserPrivacy, UserPrivacy.user_id == User.id)
        .options(
            selectinload(EmployerProfileAccess.profile)
            .selectinload(Profile.user)
            .selectinload(User.university),
            selectinload(EmployerProfileAccess.profile)
            .selectinload(Profile.user)
            .selectinload(User.privacy),
            selectinload(EmployerProfileAccess.vacancy),
            selectinload(EmployerProfileAccess.vacancy_match),
        )
        .where(
            EmployerProfileAccess.employer_id == employer_id,
            User.is_active == True,
            Profile.is_visible == True,
            visibility.permitted('employers'), User.deactivated.is_(False),
            or_(UserPrivacy.allow_employer_access.is_(None), UserPrivacy.allow_employer_access == True),
        )
    )

    if vacancy_id is not None:
        query = query.where(EmployerProfileAccess.vacancy_id == vacancy_id)

    if status and status != "all":
        if status == "suitable":
            query = query.where(EmployerProfileAccess.status == "suitable")
        elif status == "archived":
            query = query.where(EmployerProfileAccess.status.in_(["archived", "rejected"]))
        elif status == "active":
            query = query.where(EmployerProfileAccess.status.in_(["active", "new", "screening", "interview", "offer", "hired", None]))
        else:
            query = query.where(EmployerProfileAccess.status == status)

    query = query.order_by(EmployerProfileAccess.granted_at.desc())
    result = await db.execute(query)
    return list(result.scalars().all())


async def get_employer_profile_counts(
    db: AsyncSession,
    employer_id: int,
    vacancy_id: Optional[uuid.UUID] = None,
) -> dict:
    """Возвращает количество кандидатов по категориям и этапам воронки (с учётом приватности и активности)."""
    conditions = [
        EmployerProfileAccess.employer_id == employer_id,
        User.is_active == True,
        Profile.is_visible == True,
        visibility.permitted('employers'), User.deactivated.is_(False),
        or_(UserPrivacy.allow_employer_access.is_(None), UserPrivacy.allow_employer_access == True),
    ]
    if vacancy_id is not None:
        conditions.append(EmployerProfileAccess.vacancy_id == vacancy_id)

    all_res = await db.execute(
        select(EmployerProfileAccess.status, func.count(EmployerProfileAccess.id))
        .join(Profile, EmployerProfileAccess.profile_id == Profile.id)
        .join(User, Profile.user_id == User.id)
        .outerjoin(UserPrivacy, UserPrivacy.user_id == User.id)
        .where(*conditions)
        .group_by(EmployerProfileAccess.status)
    )
    counts = {
        "all": 0,
        "new": 0,
        "screening": 0,
        "interview": 0,
        "offer": 0,
        "hired": 0,
        "archived": 0,
        "rejected": 0,
        "suitable": 0,
        "active": 0,
    }
    for st, cnt in all_res.all():
        st_clean = st or "new"
        if st_clean in counts:
            counts[st_clean] += cnt
        else:
            counts["new"] += cnt
        counts["all"] += cnt
        if st_clean in ("new", "screening", "interview", "offer", "hired", "active", None):
            counts["active"] += cnt
    return counts


async def mark_profile_viewed(db: AsyncSession, access_id) -> None:
    await db.execute(
        update(EmployerProfileAccess)
        .where(EmployerProfileAccess.id == access_id)
        .values(viewed_at=datetime.now(timezone.utc))
    )
    await db.commit()


async def update_employer_candidate_status(
    db: AsyncSession,
    access_id,
    employer_id: int,
    new_status: Optional[str] = None,
    hr_comment: Optional[str] = None,
    hr_rating: Optional[int] = None,
    hr_recommendation: Optional[str] = None,
    hr_tags: Optional[str] = None,
) -> Optional[EmployerProfileAccess]:
    result = await db.execute(
        select(EmployerProfileAccess).where(
            EmployerProfileAccess.id == access_id,
            EmployerProfileAccess.employer_id == employer_id,
        )
    )
    access = result.scalar_one_or_none()
    if access:
        if new_status:
            access.status = new_status
        if hr_comment is not None:
            access.hr_comment = hr_comment
        if hr_rating is not None:
            access.hr_rating = hr_rating
        if hr_recommendation is not None:
            access.hr_recommendation = hr_recommendation
        if hr_tags is not None:
            access.hr_tags = hr_tags
        await db.commit()
        await db.refresh(access)
    return access


# ─────────────────────────────────────────────────────────────
# Projects CRUD
# ─────────────────────────────────────────────────────────────
async def create_project(
    db: AsyncSession,
    user_id: int,
    title: str,
    pitch: str,
    description: str,
    stage: str = "idea",
    required_roles: Optional[List[str]] = None,
    conditions: Optional[str] = None,
    demo_url: Optional[str] = None,
    pitchdeck_url: Optional[str] = None,
    cover_url: Optional[str] = None,
    details: Optional[dict] = None,
    publication: Optional[str] = None,
) -> Project:
    project = Project(
        id=uuid.uuid4(),
        user_id=user_id,
        title=title.strip(),
        pitch=pitch.strip(),
        description=description.strip(),
        stage=stage or "idea",
        required_roles=required_roles or [],
        conditions=conditions,
        demo_url=demo_url,
        pitchdeck_url=pitchdeck_url,
        cover_url=cover_url,
        details=details,
        is_active=True,
    )
    if publication is not None:
        from . import project_lifecycle as life
        await db.scalar(select(User.id).where(User.id==user_id).with_for_update())
        await life.validate(db,project)
        life.stamp(project, 'draft' if publication=='draft' else 'review',_requested=life.state(project))
    db.add(project)
    await db.commit()
    await db.refresh(project)
    return project


async def get_project(db: AsyncSession, project_id: uuid.UUID) -> Optional[Project]:
    result = await db.execute(
        select(Project)
        .options(
            selectinload(Project.user).selectinload(User.profile),
            selectinload(Project.user).selectinload(User.university),
        )
        .where(Project.id == project_id)
    )
    return result.scalar_one_or_none()


async def get_user_projects(db: AsyncSession, user_id: int, only_active: bool = False) -> List[Project]:
    stmt = select(Project).where(Project.user_id == user_id)
    if only_active:
        stmt = stmt.where(Project.is_active.is_(True))
    stmt = stmt.order_by(Project.created_at.desc())
    result = await db.execute(stmt)
    return list(result.scalars().all())


async def update_project(
    db: AsyncSession,
    project_id: uuid.UUID,
    user_id: int,
    **kwargs,
) -> Optional[Project]:
    from . import project_lifecycle as life
    await db.scalar(select(User.id).where(User.id==user_id).with_for_update())
    project = await life.locked(db,project_id)
    if project.user_id != user_id or life.state(project)=='blocked':
        return None
    publication=kwargs.pop('publication',None)
    from .project_organizations import detach
    await detach(db,project_id)
    old=project.details or {}
    for k, v in kwargs.items():
        if hasattr(project, k):
            setattr(project, k, v)
    if publication:
        await life.validate(db,project)
        requested={'closed':'filled','paused':'paused'}.get((project.details or {}).get('recruitment'),'open')
        project.details=dict(life.public(project),_reports=old.get('_reports',{}),_team=old.get('_team',{}))
        life.stamp(project,'draft' if publication=='draft' else 'review',_requested=requested)
        await life.capacity(db,project)
    await db.commit()
    await db.refresh(project)
    return project


async def delete_project(db: AsyncSession, project_id: uuid.UUID, user_id: int) -> bool:
    project = await get_project(db, project_id)
    if not project or project.user_id != user_id:
        return False
    from . import project_lifecycle as life
    project = await life.locked(db,project_id)
    if life.state(project)=='blocked':
        return False
    life.stamp(project,'archived')
    await db.commit()
    return True


async def get_projects_feed(
    db: AsyncSession,
    viewer_user_id: int,
    q: Optional[str] = None,
    stage: Optional[str] = None,
    role: Optional[str] = None,
    limit: int = 30,
    offset: int = 0,
    exclude_swiped: bool = True,
    exclude_own: bool = True,
    before=None,
    catalog_options=None,
) -> List[Project]:
    # ISO dates sort chronologically; legacy cards have no deadline or status.
    from . import project_lifecycle as life
    fresh, priority = life.activity(await life.policy(db))
    deadline = Project.details["deadline"].as_string()
    where_conditions = [
        Project.is_active.is_(True), User.is_active.is_(True), fresh,
        available_to(viewer_user_id),
        func.coalesce(Project.details['_state'].as_string(),'open')=='open',
        func.coalesce(Project.details['_full'].as_boolean(),False).is_(False),
        func.coalesce(Project.details["recruitment"].as_string(), "").not_in(STOPPED_RECRUITMENT),
        or_(deadline.is_(None), deadline == "", deadline >= moscow_today()),
    ]
    if exclude_own:
        where_conditions.append(Project.user_id != viewer_user_id)

    if exclude_swiped:
        where_conditions.append(~select(Swipe.id).where(
            Swipe.from_user_id == viewer_user_id, Swipe.to_project_id == Project.id).exists())
    cursor_condition = None
    if before:
        stamp, pid = before[:2]
        tier = before[2] if len(before)>2 else 0
        created = Project.created_at
        if db.get_bind().dialect.name == 'sqlite':
            from sqlalchemy import DateTime, cast, literal, String
            # Normalize SQLite CURRENT_TIMESTAMP and bound datetimes to six decimals.
            created = func.substr(cast(created, String) + '.000000', 1, 26)
            stamp = literal(stamp, type_=DateTime())
        cursor_condition = or_(priority>tier,and_(priority==tier,or_(created < stamp, and_(created == stamp, Project.id < pid))))

    stmt = (
        select(Project,priority).join(User,Project.user_id==User.id)
        .options(selectinload(Project.user).selectinload(User.profile),selectinload(Project.user).selectinload(User.university))
        .where(and_(*where_conditions))
    )

    if q and q.strip():
        q_term = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Project.title.ilike(q_term),
                Project.pitch.ilike(q_term),
                Project.description.ilike(q_term),
                func.lower(Project.details['skills'].as_string()).like(q_term.lower()),
            )
        )

    if stage and stage != "all":
        stmt = stmt.where(Project.stage == stage)

    if role and role.strip() and role != 'all':
        if db.get_bind().dialect.name == 'sqlite':
            roles = func.json_each(Project.required_roles).table_valued('value')
            value = roles.c.value
            occupied = func.json_each(Project.details['_taken']).table_valued('value')
            free = ~select(1).select_from(occupied).where(occupied.c.value==value).correlate(Project,roles).exists()
        else:
            value = func.unnest(Project.required_roles).column_valued('project_role')
            from sqlalchemy.dialects.postgresql import JSONB
            from sqlalchemy import cast as json_cast
            free = ~func.coalesce(json_cast(Project.details['_taken'],JSONB).has_key(value),False)
        stmt = stmt.where(select(1).where(free,value.icontains(role.strip(), autoescape=True)).correlate(Project).exists())
    from .project_rank import rank
    options = catalog_options or {}
    if options.get("organization"):
        from .project_organizations import project_ids
        stmt = stmt.where(Project.id.in_(project_ids(options["organization"])))
    if 'ids' in options:
        stmt=stmt.where(Project.id.in_(options['ids']))
    if options.get('verified'):
        stmt=stmt.where(User.email_verified.is_(True))
    if options.get('skipped'):
        stmt=stmt.where(select(Swipe.id).where(Swipe.to_project_id==Project.id,Swipe.from_user_id==viewer_user_id,
            Swipe.to_user_id==Project.user_id,Swipe.action==SwipeAction.skip,Swipe.mode==ModeEnum.projects).exists())
    if before and not exclude_swiped and not options:
        stmt=stmt.where(cursor_condition)
    ranked=await rank(db,stmt,priority,viewer_user_id,exclude_swiped,before,offset,limit,options)
    if ranked is not None:
        return ranked
    if before and exclude_swiped:
        stmt=stmt.where(cursor_condition)
    stmt = stmt.order_by(priority,Project.created_at.desc(), Project.id.desc()).offset(offset).limit(limit)
    result=[]
    for p,tier in await db.execute(stmt):
        p.compatibility=None
        p.feed_priority=tier
        result.append(p)
    return result


async def get_project_candidates(db: AsyncSession, project_id: uuid.UUID) -> List[Tuple[User, Swipe]]:
    """Студенты, которые лайкнули проект и ожидают решения фаундера."""
    from sqlalchemy.orm import aliased
    from database.applications import App as Application, PENDING
    decision = aliased(Swipe)
    stmt = (
        select(User, Swipe)
        .join(Swipe, Swipe.from_user_id == User.id)
        .join(Project, Project.id == Swipe.to_project_id)
        .options(selectinload(User.profile), selectinload(User.university))
        .where(
            and_(
                Swipe.to_project_id == project_id,
                Swipe.mode == ModeEnum.projects,
                Swipe.to_user_id == Project.user_id,
                ~select(Application.id).where(Application.project_id == project_id,
                    Application.candidate_id == User.id, Application.status.not_in(PENDING)).exists(),
                Swipe.from_user_id != Project.user_id,
                ~select(decision.id).where(decision.from_user_id == Project.user_id,
                    decision.to_user_id == User.id, decision.to_project_id == project_id).exists(),
                ~select(Match.id).where(Match.project_id == project_id,
                    or_(Match.user1_id == User.id, Match.user2_id == User.id)).exists(),
                Swipe.action.in_([SwipeAction.like, SwipeAction.superlike]),
            )
        )
        .order_by(Swipe.created_at.desc())
    )
    result = await db.execute(stmt)
    return list(result.all())


async def founder_swipe_candidate(
    db: AsyncSession,
    founder_id: int,
    candidate_id: int,
    project_id: uuid.UUID,
    action: SwipeAction,
) -> bool:
    """
    Фаундер свайпает кандидата. Если action in (like, superlike), создается мэтч по проекту!
    """
    from . import applications as apps
    if await db.scalar(select(Project.user_id).where(Project.id == project_id)) != founder_id:
        return False
    row = await apps.find_application(db, candidate_id, project_id)
    if not row or row['status'] not in apps.PENDING:
        return False
    status = 'accepted' if action in apps.POSITIVE else 'rejected'
    result = await apps.transition(db, founder_id, uuid.UUID(row['id']), status)
    return bool(result['changed'] and result['match_id'])




# ─────────────────────────────────────────────────────────────
# Внутренняя экономика: Баланс «Зачётов» 🎓 и Транзакции
# ─────────────────────────────────────────────────────────────
async def add_user_credits(
    db: AsyncSession,
    user_id: int,
    amount: int,
    tx_type: str,
    description: str,
    reference_id: Optional[str] = None,
    auto_commit: bool = True,
) -> int:
    """
    Начисление «Зачётов» с записью в аудит-лог транзакций.
    Возвращает актуальный баланс пользователя.
    """
    if amount <= 0:
        res = await db.execute(select(User.credits_balance).where(User.id == user_id))
        return res.scalar_one_or_none() or 0

    # Атомарный инкремент
    result = await db.execute(
        update(User)
        .where(User.id == user_id)
        .values(credits_balance=User.credits_balance + amount)
        .returning(User.credits_balance)
    )
    new_balance = result.scalar_one_or_none()
    if new_balance is None:
        return 0

    tx = EconomyTransaction(
        user_id=user_id,
        amount=amount,
        balance_after=new_balance,
        tx_type=tx_type,
        reference_id=reference_id,
        description=description,
    )
    db.add(tx)
    if auto_commit:
        await db.commit()
    else:
        await db.flush()
    return new_balance


async def spend_user_credits(
    db: AsyncSession,
    user_id: int,
    amount: int,
    tx_type: str,
    description: str,
    reference_id: Optional[str] = None,
    auto_commit: bool = True,
) -> Tuple[bool, int]:
    """
    Атомарное списание «Зачётов».
    Возвращает (успех: bool, новый_баланс: int).
    Если средств недостаточно — списание не происходит, возвращается текущий баланс.
    """
    if amount <= 0:
        res = await db.execute(select(User.credits_balance).where(User.id == user_id))
        return True, res.scalar_one_or_none() or 0

    result = await db.execute(
        update(User)
        .where(and_(User.id == user_id, User.credits_balance >= amount))
        .values(credits_balance=User.credits_balance - amount)
        .returning(User.credits_balance)
    )
    new_balance = result.scalar_one_or_none()
    if new_balance is None:
        # Узнаем текущий баланс для информативного ответа
        res = await db.execute(select(User.credits_balance).where(User.id == user_id))
        current = res.scalar_one_or_none() or 0
        return False, current

    tx = EconomyTransaction(
        user_id=user_id,
        amount=-amount,
        balance_after=new_balance,
        tx_type=tx_type,
        reference_id=reference_id,
        description=description,
    )
    db.add(tx)
    if auto_commit:
        await db.commit()
    else:
        await db.flush()
    return True, new_balance


async def deduct_user_credits_forced(
    db: AsyncSession,
    user_id: int,
    amount: int,
    tx_type: str = "refund",
    description: str = "Списание зачётов (возврат платежа)",
    reference_id: Optional[str] = None,
    auto_commit: bool = True,
) -> int:
    """
    Принудительное списание зачётов (например, при chargeback или возврате средств).
    Баланс пользователя может уйти в минус.
    """
    if amount <= 0:
        res = await db.execute(select(User.credits_balance).where(User.id == user_id))
        return res.scalar_one_or_none() or 0

    result = await db.execute(
        update(User)
        .where(User.id == user_id)
        .values(credits_balance=User.credits_balance - amount)
        .returning(User.credits_balance)
    )
    new_balance = result.scalar_one_or_none()
    if new_balance is None:
        return 0

    tx = EconomyTransaction(
        user_id=user_id,
        amount=-amount,
        balance_after=new_balance,
        tx_type=tx_type,
        reference_id=reference_id,
        description=description,
    )
    db.add(tx)
    if auto_commit:
        await db.commit()
    else:
        await db.flush()
    return new_balance


async def get_user_credits_balance(db: AsyncSession, user_id: int) -> int:
    """Получить текущий баланс зачётов пользователя."""
    res = await db.execute(select(User.credits_balance).where(User.id == user_id))
    val = res.scalar_one_or_none()
    return val if val is not None else 0


async def get_user_transactions(
    db: AsyncSession,
    user_id: int,
    limit: int = 20,
    offset: int = 0,
) -> List[EconomyTransaction]:
    """Получить историю транзакций пользователя."""
    res = await db.execute(
        select(EconomyTransaction)
        .where(EconomyTransaction.user_id == user_id)
        .order_by(EconomyTransaction.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    return list(res.scalars().all())


# ─────────────────────────────────────────────────────────────
# Ежедневные стрики посещаемости («Стипендия»)
# ─────────────────────────────────────────────────────────────
STREAK_REWARDS_MAP = {
    1: 4,
    2: 6,
    3: 8,
    4: 10,
    5: 12,
    6: 16,
    7: 24,
}


class StipendDay(NamedTuple):
    now: datetime
    streak: int
    can_claim: bool
    use_freeze: bool
    cycle_day: int
    reward: int


def stipend_day(user: User, now=None) -> StipendDay:
    now = now or datetime.now(timezone.utc)
    today = now.astimezone(MSK_TZ).date()
    last = _to_utc_aware(user.last_streak_date)
    gap = (today - last.astimezone(MSK_TZ).date()).days if last else None
    freeze = gap == 2 and (user.streak_freeze_count or 0) > 0
    streak = (user.streak_days or 0) if gap in (0, 1) or freeze else 0
    day = max(1, streak + int(gap != 0))
    cycle = (day - 1) % 7 + 1
    return StipendDay(now, streak, gap != 0, freeze, cycle, STREAK_REWARDS_MAP[cycle])


async def _lock_reward_user(db, user_id):
    if db.bind.dialect.name == 'sqlite':
        await db.execute(update(User).where(False).values(id=User.id))
    user = await db.get(User, user_id)
    if user is not None:
        # Do not expire the caller's loaded profile while refreshing wallet state.
        await db.refresh(user, ['credits_balance', 'superlike_balance', 'premium_until',
                                'streak_days', 'last_streak_date', 'streak_freeze_count',
                                'streak_repair_available', 'streak_broken_at',
                                'today_swipes_count', 'last_activity_date'], with_for_update=True)
    return user


async def claim_daily_streak(db: AsyncSession, user_id: int) -> Tuple[bool, str, int, int]:
    user = await _lock_reward_user(db, user_id)
    if not user:
        return False, "Пользователь не найден", 0, 0
    result = _award_stipend(db, user, stipend_day(user))
    await db.commit()
    return result


def _award_stipend(db, user, day):
    """Caller holds the user lock and commits the triggering action with its reward."""
    if not day.can_claim:
        return False, "Ты уже забрал(а) стипендию за сегодня! Приходи завтра ⏳", day.streak, 0
    new_streak = day.streak + 1
    used_freeze = day.use_freeze
    if used_freeze:
        user.streak_freeze_count -= 1
    user.streak_repair_available = False
    user.streak_broken_at = None
    bonus_superlike = day.cycle_day == 7
    if bonus_superlike:
        user.superlike_balance = (user.superlike_balance or 0) + 1
    reward = day.reward
    user.streak_days = new_streak
    user.last_streak_date = day.now
    user.credits_balance = (user.credits_balance or 0) + reward

    desc = f"Стипендия за день {new_streak} стрика"
    if used_freeze:
        desc += " (спасён справкой от врача)"
    if bonus_superlike:
        desc += " + 1 Суперлайк за неделю!"

    tx = EconomyTransaction(
        user_id=user.id,
        amount=reward,
        balance_after=user.credits_balance,
        tx_type="streak",
        reference_id=f"streak_{new_streak}",
        description=desc,
    )
    db.add(tx)

    msg = f"🎓 <b>+{reward} Зачётов!</b>\n🔥 Серия входа: <b>{new_streak} дн.</b>"
    if used_freeze:
        msg = f"🩺 <i>«Справка от врача» спасла твою серию!</i>\n" + msg
    if bonus_superlike:
        msg += "\n🎉 <b>Неделя закрыта! Начислен +1 ⭐️ Суперлайк в подарок!</b>"

    return True, msg, new_streak, reward


async def swipe_activity_snapshot(db: AsyncSession, user_id: int) -> dict:
    """Return current progress without touching timestamps or granting rewards."""
    row = (await db.execute(select(User.last_activity_date, User.last_streak_date,
                                   User.today_swipes_count, User.streak_days).where(User.id == user_id))).one()
    today = datetime.now(timezone.utc).astimezone(MSK_TZ).date()

    def is_today(value):
        return value is not None and _to_utc_aware(value).astimezone(MSK_TZ).date() == today

    return {'today_swipes': (row.today_swipes_count or 0) if is_today(row.last_activity_date) else 0,
            'newly_ignited': False, 'streak_days': row.streak_days or 0,
            'reward_credits': 0, 'already_ignited': is_today(row.last_streak_date)}


async def record_user_daily_activity(db: AsyncSession, user_id: int, action_type: str = "swipe") -> dict:
    user = await _lock_reward_user(db, user_id)
    if not user:
        return dict(today_swipes=0, newly_ignited=False, streak_days=0,
                    reward_credits=0, already_ignited=False)
    event = _daily_activity(db, user, action_type, datetime.now(timezone.utc))
    await db.commit()
    return event


def _daily_activity(db, user, action_type, now):
    last = _to_utc_aware(user.last_activity_date)
    if not last or last.astimezone(MSK_TZ).date() != now.astimezone(MSK_TZ).date():
        user.today_swipes_count = 0
    user.last_activity_date = now
    if action_type == 'swipe':
        user.today_swipes_count = (user.today_swipes_count or 0) + 1
    day = stipend_day(user, now)
    reward = 0
    if action_type == 'quest' or user.today_swipes_count >= 5:
        reward = _award_stipend(db, user, day)[3]
    return dict(today_swipes=user.today_swipes_count, newly_ignited=bool(reward),
                streak_days=user.streak_days, reward_credits=reward,
                already_ignited=not day.can_claim or bool(reward))


async def record_new_swipe_progress(db, user_id, action):
    """Only for a newly inserted card, before committing the swipe."""
    user = await _lock_reward_user(db, user_id)
    now = datetime.now(timezone.utc)
    if user.referrer_id:
        from services.growth import activity
        await activity(db, user_id, now)
    event = _daily_activity(db, user, 'swipe', now)
    await _advance_quest(db, user, now, 'swipes_15', 1)
    if action in (SwipeAction.like, SwipeAction.superlike):
        await _advance_quest(db, user, now, 'likes_5', 1)
    return event


def _normalize_claimed_milestones(val) -> List[int]:
    if val is None:
        return []
    if isinstance(val, str):
        try:
            parsed = json.loads(val)
            if isinstance(parsed, list):
                return [int(x) for x in parsed]
        except Exception:
            return []
    if isinstance(val, (list, set, tuple)):
        return [int(x) for x in val]
    return []


async def get_streak_hub_data(db: AsyncSession, user_id: int) -> dict:
    """
    Формирует полные данные для Streak Hub (виджет, модалка, календарь, заморозка, вехи).
    """
    res = await db.execute(select(User).where(User.id == user_id))
    user = res.scalar_one_or_none()
    if not user:
        return {}

    now_utc = datetime.now(timezone.utc)
    today_msk = now_utc.astimezone(MSK_TZ).date()

    # Сверка текущего дня
    last_act_msk = None
    if user.last_activity_date:
        last_act_msk = (
            user.last_activity_date.astimezone(MSK_TZ).date()
            if user.last_activity_date.tzinfo
            else user.last_activity_date.replace(tzinfo=timezone.utc).astimezone(MSK_TZ).date()
        )
    today_swipes = user.today_swipes_count or 0 if (last_act_msk == today_msk) else 0

    streak_diff = 999
    if user.last_streak_date:
        last_streak_msk = (
            user.last_streak_date.astimezone(MSK_TZ).date()
            if user.last_streak_date.tzinfo
            else user.last_streak_date.replace(tzinfo=timezone.utc).astimezone(MSK_TZ).date()
        )
        streak_diff = (today_msk - last_streak_msk).days

    is_ignited_today = (streak_diff == 0)

    # Ремонт серии (48 часов)
    repair_hours_left = 0.0
    repair_available = False
    if user.streak_repair_available and user.streak_broken_at:
        broken_at_aware = user.streak_broken_at if user.streak_broken_at.tzinfo else user.streak_broken_at.replace(tzinfo=timezone.utc)
        elapsed_hrs = (now_utc - broken_at_aware).total_seconds() / 3600.0
        if elapsed_hrs <= 48.0:
            repair_available = True
            repair_hours_left = max(0.0, round(48.0 - elapsed_hrs, 1))

    # Статус пламени
    if repair_available:
        flame_state = "broken_repair"
    elif is_ignited_today:
        flame_state = "ignited"
    elif streak_diff == 2 and (user.streak_freeze_count or 0) > 0:
        flame_state = "frozen"
    else:
        flame_state = "pending"

    # 7-дневный календарь текущей недели (ПН-ВС)
    weekday = today_msk.weekday()  # 0 = Monday, 6 = Sunday
    monday = today_msk - timedelta(days=weekday)
    week_calendar = []
    day_names = ["ПН", "ВТ", "СР", "ЧТ", "ПТ", "СБ", "ВС"]
    for i in range(7):
        d = monday + timedelta(days=i)
        d_str = d.strftime("%d.%m")
        is_today = (d == today_msk)
        if d > today_msk:
            d_status = "future"
        elif d == today_msk:
            d_status = "completed" if is_ignited_today else "pending"
        else:
            days_ago = (today_msk - d).days
            if (user.streak_days or 0) >= days_ago and streak_diff <= 1:
                d_status = "completed"
            elif days_ago == 1 and flame_state == "frozen":
                d_status = "frozen"
            else:
                d_status = "missed"

        week_calendar.append({
            "day_name": day_names[i],
            "date_str": d_str,
            "is_today": is_today,
            "status": d_status,
        })

    # Вехи «Клуба ударников»
    claimed_set = set(_normalize_claimed_milestones(user.streak_milestones_claimed))
    milestones = [
        {
            "day": 3,
            "title": "Первая искра",
            "reward_text": "+15 🎓 Зачётов",
            "icon": "🥉",
            "status": "claimed" if 3 in claimed_set else ("claimable" if (user.streak_days or 0) >= 3 else "locked"),
            "progress": min(1.0, (user.streak_days or 0) / 3.0),
        },
        {
            "day": 7,
            "title": "Клуб ударников",
            "reward_text": "🔥 Бейдж в ленте + 1 ⭐️",
            "icon": "🥈",
            "status": "claimed" if 7 in claimed_set else ("claimable" if (user.streak_days or 0) >= 7 else "locked"),
            "progress": min(1.0, (user.streak_days or 0) / 7.0),
        },
        {
            "day": 14,
            "title": "Зачётный марафон",
            "reward_text": "+50 🎓 + 1 🩺 Справка",
            "icon": "🥇",
            "status": "claimed" if 14 in claimed_set else ("claimable" if (user.streak_days or 0) >= 14 else "locked"),
            "progress": min(1.0, (user.streak_days or 0) / 14.0),
        },
        {
            "day": 30,
            "title": "Пламя стрика",
            "reward_text": "👑 Рамка «Пламя стрика»",
            "icon": "👑",
            "status": "claimed" if 30 in claimed_set else ("claimable" if (user.streak_days or 0) >= 30 else "locked"),
            "progress": min(1.0, (user.streak_days or 0) / 30.0),
        },
    ]

    return {
        "streak_days": user.streak_days or 0,
        "flame_state": flame_state,
        "is_ignited_today": is_ignited_today,
        "today_swipes": today_swipes,
        "today_target": 5,
        "freeze_count": user.streak_freeze_count or 0,
        "freeze_max": 2,
        "freeze_price": 15,
        "repair_price": 25,
        "streak_repair_available": repair_available,
        "streak_repair_hours_left": repair_hours_left,
        "credits_balance": user.credits_balance or 0,
        "week_calendar": week_calendar,
        "milestones": milestones,
        "is_streak_society": bool((user.streak_days or 0) >= 7),
    }


async def repair_broken_streak(db: AsyncSession, user_id: int) -> Tuple[bool, str, int]:
    """
    Восстановление сгоревшей серии в течение 48 часов за 25 🎓 («Отработка долга»).
    """
    res = await db.execute(
        select(User).where(User.id == user_id).with_for_update()
    )
    user = res.scalar_one_or_none()
    if not user:
        return False, "Пользователь не найден", 0

    if not user.streak_repair_available:
        return False, "Восстановление серии недоступно", 0

    now_utc = datetime.now(timezone.utc)
    if user.streak_broken_at:
        broken_at_aware = user.streak_broken_at if user.streak_broken_at.tzinfo else user.streak_broken_at.replace(tzinfo=timezone.utc)
        elapsed_hrs = (now_utc - broken_at_aware).total_seconds() / 3600.0
        if elapsed_hrs > 48.0:
            user.streak_repair_available = False
            user.streak_broken_at = None
            user.streak_days = 0
            await db.commit()
            return False, "Время на отработку пропуска (48 часов) истекло ⏳", 0

    if (user.credits_balance or 0) < 25:
        return False, "Недостаточно зачётов (нужно 25 🎓)", 0

    user.credits_balance -= 25
    user.streak_repair_available = False
    user.streak_broken_at = None
    user.last_streak_date = now_utc

    tx = EconomyTransaction(
        user_id=user_id,
        amount=-25,
        balance_after=user.credits_balance,
        tx_type="streak_repair",
        reference_id=f"streak_repair_{user.streak_days}",
        description=f"Отработка пропуска серии {user.streak_days} дн. 🩹",
    )
    db.add(tx)
    await db.commit()
    return True, f"🔥 Серия {user.streak_days} дн. успешно восстановлена!", user.streak_days


async def buy_streak_freeze(db: AsyncSession, user_id: int) -> Tuple[bool, str, int]:
    """
    Покупка «Справки от врача» 🩺 в слот защиты стрика (макс 2 шт., стоимость 15 🎓).
    """
    res = await db.execute(
        select(User).where(User.id == user_id).with_for_update()
    )
    user = res.scalar_one_or_none()
    if not user:
        return False, "Пользователь не найден", 0

    if (user.streak_freeze_count or 0) >= 2:
        return False, "У тебя уже максимальный запас справок от врача (2/2) 🩺", user.streak_freeze_count

    if (user.credits_balance or 0) < 15:
        return False, "Недостаточно зачётов (нужно 15 🎓)", user.streak_freeze_count or 0

    user.credits_balance -= 15
    user.streak_freeze_count = (user.streak_freeze_count or 0) + 1

    tx = EconomyTransaction(
        user_id=user_id,
        amount=-15,
        balance_after=user.credits_balance,
        tx_type="shop_buy",
        reference_id="streak_freeze_slot",
        description=f"Покупка «Справки от врача» 🩺 в слот защиты ({user.streak_freeze_count}/2)",
    )
    db.add(tx)
    await db.commit()
    return True, f"🩺 «Справка от врача» добавлена в слот защиты ({user.streak_freeze_count}/2)!", user.streak_freeze_count


async def claim_streak_milestone(
    db: AsyncSession,
    user_id: int,
    milestone_day: int,
) -> Tuple[bool, str, dict]:
    """
    Получение награды за веху Клуба ударников (3, 7, 14, 30 дней).
    """
    res = await db.execute(
        select(User).where(User.id == user_id).with_for_update()
    )
    user = res.scalar_one_or_none()
    if not user:
        return False, "Пользователь не найден", {}

    if milestone_day not in [3, 7, 14, 30]:
        return False, "Неизвестная награда вехи", {}

    claimed = _normalize_claimed_milestones(user.streak_milestones_claimed)
    if milestone_day in claimed:
        return False, "Награда за эту веху уже получена!", {}

    if user.streak_repair_available:
        return False, "Сначала восстанови прерванную серию, чтобы забрать награду вехи 🩹", {}

    if (user.streak_days or 0) < milestone_day:
        return False, f"Нужна серия минимум {milestone_day} дн.", {}

    reward_desc = ""
    reward_data = {}

    if milestone_day == 3:
        user.credits_balance = (user.credits_balance or 0) + 15
        reward_desc = "+15 🎓 Зачётов"
        reward_data = {"credits": 15}
    elif milestone_day == 7:
        user.superlike_balance = (user.superlike_balance or 0) + 1
        reward_desc = "Членство в Клубе ударников + 1 ⭐️ Суперлайк"
        reward_data = {"superlikes": 1, "badge": True}
    elif milestone_day == 14:
        user.credits_balance = (user.credits_balance or 0) + 50
        user.streak_freeze_count = min(2, (user.streak_freeze_count or 0) + 1)
        reward_desc = "+50 🎓 Зачётов + 1 🩺 «Справка от врача»"
        reward_data = {"credits": 50, "freeze": 1}
    elif milestone_day == 30:
        # Снимаем is_equipped с других рамок пользователя
        await db.execute(
            update(UserInventoryItem)
            .where(
                and_(
                    UserInventoryItem.user_id == user_id,
                    UserInventoryItem.item_code.like("frame_%"),
                    UserInventoryItem.item_code != "frame_fire",
                )
            )
            .values(is_equipped=False)
        )
        inv_res = await db.execute(
            select(UserInventoryItem).where(
                and_(
                    UserInventoryItem.user_id == user_id,
                    UserInventoryItem.item_code == "frame_fire",
                )
            )
        )
        inv_item = inv_res.scalar_one_or_none()
        if not inv_item:
            db.add(
                UserInventoryItem(
                    user_id=user_id,
                    item_code="frame_fire",
                    quantity=1,
                    expires_at=None,
                    is_equipped=True,
                )
            )
        else:
            inv_item.is_equipped = True
        user.equipped_frame = "frame_fire"
        reward_desc = "Эксклюзивная рамка профиля 🔥 «Пламя стрика»"
        reward_data = {"frame": "frame_fire"}

    claimed.append(milestone_day)
    user.streak_milestones_claimed = claimed

    if reward_data.get("credits", 0) > 0:
        tx = EconomyTransaction(
            user_id=user_id,
            amount=reward_data["credits"],
            balance_after=user.credits_balance,
            tx_type="milestone",
            reference_id=f"milestone_{milestone_day}",
            description=f"Награда за веху стрика {milestone_day} дн.: {reward_desc}",
        )
        db.add(tx)

    await db.commit()
    return True, f"🎉 Получена награда: {reward_desc}!", reward_data


async def process_daily_streak_expiration(db: AsyncSession) -> dict:
    """
    Вызывается в 00:05 по МСК для обработки пропусков за вчерашний день.
    Обрабатывает пользователей батчами (по 100), избегая блокировки всей таблицы в одной транзакции.
    """
    now_utc = datetime.now(timezone.utc)
    today_msk = now_utc.astimezone(MSK_TZ).date()
    yesterday_msk = today_msk - timedelta(days=1)

    ids_res = await db.execute(
        select(User.id).where(User.streak_days > 0).order_by(User.id.asc())
    )
    all_user_ids = list(ids_res.scalars().all())

    frozen_users = []
    broken_users = []
    reset_users = []

    BATCH_SIZE = 100
    for i in range(0, len(all_user_ids), BATCH_SIZE):
        batch_ids = all_user_ids[i:i + BATCH_SIZE]
        res = await db.execute(
            select(User).where(User.id.in_(batch_ids)).order_by(User.id.asc()).with_for_update()
            .execution_options(populate_existing=True)
        )
        users = res.scalars().all()

        for user in users:
            # The 00:05 job must not erase swipes made after midnight.
            last_activity = _to_utc_aware(user.last_activity_date)
            if not last_activity or last_activity.astimezone(MSK_TZ).date() < today_msk:
                user.today_swipes_count = 0

            # Проверяем последний стрик
            last_streak_msk = None
            if user.last_streak_date:
                last_streak_msk = _to_utc_aware(user.last_streak_date).astimezone(MSK_TZ).date()

            if last_streak_msk and last_streak_msk < yesterday_msk:
                # Пропустил вчера
                if stipend_day(user, now_utc).use_freeze:
                    user.streak_freeze_count -= 1
                    yesterday_dt_msk = datetime.combine(yesterday_msk, datetime.min.time(), tzinfo=MSK_TZ)
                    user.last_streak_date = yesterday_dt_msk.astimezone(timezone.utc)
                    frozen_users.append((user.id, user.streak_days))
                else:
                    if not user.streak_repair_available:
                        user.streak_broken_at = now_utc
                        user.streak_repair_available = True
                        broken_users.append((user.id, user.streak_days))

            # Проверка истечения 48 часов на ремонт
            if user.streak_repair_available and user.streak_broken_at:
                broken_at_aware = _to_utc_aware(user.streak_broken_at)
                if (now_utc - broken_at_aware).total_seconds() > 48 * 3600:
                    user.streak_days = 0
                    user.streak_repair_available = False
                    user.streak_broken_at = None
                    reset_users.append(user.id)

        await db.commit()

    return {"frozen": frozen_users, "broken": broken_users, "reset": reset_users}


# ─────────────────────────────────────────────────────────────
# Ежедневные задания (Дейлики)
# ─────────────────────────────────────────────────────────────
DEFAULT_DAILY_QUESTS_CONFIG = [
    {
        "key": "swipes_15",
        "title": "👀 Разведка в ленте",
        "description": "Просмотреть 15 анкет студентов",
        "target": 15,
        "reward": 6,
    },
    {
        "key": "likes_5",
        "title": "❤️ Первый шаг",
        "description": "Поставить 5 лайков или 1 суперлайк",
        "target": 5,
        "reward": 6,
    },
    {
        "key": "chat_1",
        "title": "💬 Студенческий контакт",
        "description": "Отправить сообщение взаимному мэтчу",
        "target": 1,
        "reward": 8,
    },
]


def _today_start_msk_utc(now=None) -> datetime:
    """Начало текущих суток по МСК (UTC+3), приведённое к UTC-aware datetime."""
    today_msk = (now or datetime.now(timezone.utc)).astimezone(MSK_TZ).date()
    return datetime.combine(today_msk, datetime.min.time(), tzinfo=MSK_TZ).astimezone(timezone.utc)


async def get_or_create_daily_quests(db: AsyncSession, user_id: int) -> List[UserDailyQuest]:
    """
    Возвращает актуальный список дейликов пользователя на сегодня по МСК (создаёт при отсутствии).
    Для пользователей с активным Премиумом награда умножается на 3 (x3 🎓).
    """
    today_start = _today_start_msk_utc()

    user = await get_user(db, user_id)
    multiplier = 3 if (user and user.is_premium) else 1

    # Ищем существующие квесты на сегодня
    res = await db.execute(
        select(UserDailyQuest).where(
            and_(
                UserDailyQuest.user_id == user_id,
                UserDailyQuest.quest_date == today_start,
            )
        )
    )
    existing_quests = {q.quest_key: q for q in res.scalars().all()}

    quests_list = []
    created_any = False
    for cfg in DEFAULT_DAILY_QUESTS_CONFIG:
        q_key = cfg["key"]
        expected_reward = cfg["reward"] * multiplier
        if q_key in existing_quests:
            eq = existing_quests[q_key]
            if not eq.is_claimed and eq.reward_credits != expected_reward:
                eq.reward_credits = expected_reward
                created_any = True
            quests_list.append(eq)
        else:
            new_q = UserDailyQuest(
                user_id=user_id,
                quest_date=today_start,
                quest_key=q_key,
                current_progress=0,
                target_progress=cfg["target"],
                reward_credits=expected_reward,
                is_claimed=False,
            )
            try:
                async with db.begin_nested():
                    db.add(new_q)
                    await db.flush()
                quests_list.append(new_q)
                created_any = True
            except IntegrityError:
                dup_res = await db.execute(
                    select(UserDailyQuest).where(
                        and_(
                            UserDailyQuest.user_id == user_id,
                            UserDailyQuest.quest_date == today_start,
                            UserDailyQuest.quest_key == q_key,
                        )
                    )
                )
                dup_q = dup_res.scalar_one_or_none()
                if dup_q:
                    quests_list.append(dup_q)

    if created_any:
        await db.commit()

    return quests_list


async def track_daily_quest_event(
    db: AsyncSession,
    user_id: int,
    quest_key: str,
    increment: int = 1,
) -> Optional[UserDailyQuest]:
    """
    Инкрементирует прогресс конкретного дейлика пользователя на текущий день (МСК).
    """
    user = await _lock_reward_user(db, user_id)
    if not user:
        return None
    quest = await _advance_quest(db, user, datetime.now(timezone.utc), quest_key, increment)
    await db.commit()
    return quest


async def _advance_quest(db, user, now, quest_key, increment):
    user_id = user.id
    today_start = _today_start_msk_utc(now)

    res = await db.execute(
        select(UserDailyQuest).where(
            and_(
                UserDailyQuest.user_id == user_id,
                UserDailyQuest.quest_date == today_start,
                UserDailyQuest.quest_key == quest_key,
            )
        ).execution_options(populate_existing=True)
    )
    quest = res.scalar_one_or_none()
    if not quest:
        # Создаем если ещё нет (с защитой от гонки uq_user_daily_quest)
        cfg = next((c for c in DEFAULT_DAILY_QUESTS_CONFIG if c["key"] == quest_key), None)
        if not cfg:
            return None
        multiplier = 3 if user.is_premium else 1
        quest = UserDailyQuest(
            user_id=user_id,
            quest_date=today_start,
            quest_key=quest_key,
            current_progress=0,
            target_progress=cfg["target"],
            reward_credits=cfg["reward"] * multiplier,
            is_claimed=False,
        )
        try:
            async with db.begin_nested():
                db.add(quest)
                await db.flush()
        except IntegrityError:
            res2 = await db.execute(
                select(UserDailyQuest).where(
                    and_(
                        UserDailyQuest.user_id == user_id,
                        UserDailyQuest.quest_date == today_start,
                        UserDailyQuest.quest_key == quest_key,
                    )
                )
            )
            quest = res2.scalar_one_or_none()
            if not quest:
                return None

    if quest.current_progress < quest.target_progress:
        quest.current_progress = min(quest.target_progress, quest.current_progress + increment)
        if quest.current_progress == quest.target_progress:
            _daily_activity(db, user, 'quest', now)

    return quest


async def claim_daily_quest(
    db: AsyncSession,
    user_id: int,
    quest_key: str,
) -> Tuple[bool, str, int]:
    """
    Забрать награду за выполненный дейлик (x3 для пользователей с Премиум).
    Возвращает (success: bool, message: str, reward_credits: int).
    """
    user = await _lock_reward_user(db, user_id)
    if not user:
        return False, "Пользователь не найден", 0
    now = datetime.now(timezone.utc)
    today_start = _today_start_msk_utc(now)

    res = await db.execute(
        select(UserDailyQuest).where(
            and_(
                UserDailyQuest.user_id == user_id,
                UserDailyQuest.quest_date == today_start,
                UserDailyQuest.quest_key == quest_key,
            )
        ).with_for_update().execution_options(populate_existing=True)
    )
    quest = res.scalar_one_or_none()
    if not quest:
        return False, "Задание не найдено", 0

    if quest.is_claimed:
        return False, "Награда за это задание уже получена сегодня ✅", 0

    if quest.current_progress < quest.target_progress:
        return False, f"Задание ещё не выполнено ({quest.current_progress}/{quest.target_progress})", 0

    quest.is_claimed = True
    quest.claimed_at = now

    # Also handle quests completed before automatic stipend credit was enabled.
    _daily_activity(db, user, 'quest', now)
    await db.flush()
    is_premium = bool(user.is_premium)
    multiplier = 3 if is_premium else 1

    cfg = next((c for c in DEFAULT_DAILY_QUESTS_CONFIG if c["key"] == quest_key), None)
    base_reward = cfg["reward"] if cfg else quest.reward_credits
    reward = base_reward * multiplier
    quest.reward_credits = reward

    prem_suffix = " (👑 Премиум x3)" if is_premium else ""
    await add_user_credits(
        db,
        user_id=user_id,
        amount=reward,
        tx_type="quest",
        description=f"Награда за дейлик: {quest_key}{prem_suffix}",
        reference_id=quest_key,
        auto_commit=False,
    )
    await db.commit()

    prem_notice = " <i>(👑 Премиум x3!)</i>" if is_premium else ""
    return True, f"🎉 <b>+{reward} Зачётов начислено!{prem_notice}</b>", reward


# ─────────────────────────────────────────────────────────────
# Постоянные задания и Достижения кампуса (Permanent Quests)
# ─────────────────────────────────────────────────────────────
DEFAULT_PERMANENT_QUESTS_CONFIG = [
    {
        "key": "onboarding_profile",
        "title": "🎓 Академический профиль",
        "description": "Заполнить все ключевые разделы анкеты",
        "icon": "🎓",
        "target": 1,
        "reward_credits": 20,
        "reward_badge": None,
        "ref_check": ["onboarding_profile_complete"],
    },
    {
        "key": "onboarding_email",
        "title": "🏛 Студенческий статус",
        "description": "Подтвердить университетскую корпоративную почту",
        "icon": "🏛",
        "target": 1,
        "reward_credits": 40,
        "reward_badge": "Верифицирован 🎓",
        "ref_check": ["onboarding_email_verified"],
    },
    {
        "key": "onboarding_gallery",
        "title": "📸 Портфолио в сборе",
        "description": "Загрузить 3 или более фото в анкету",
        "icon": "📸",
        "target": 3,
        "reward_credits": 12,
        "reward_badge": None,
        "ref_check": ["onboarding_gallery_3_photos"],
    },
    {
        "key": "invite_friend_1",
        "title": "🤝 Кампусный нетворк",
        "description": "Пригласить 1 друга по реферальной ссылке",
        "icon": "🤝",
        "target": 1,
        "reward_credits": 20,
        "reward_badge": None,
        "ref_check": [],
    },
    {
        "key": "invite_friend_3",
        "title": "👥 Душа компании",
        "description": "Пригласить 3 друзей в StudMatch",
        "icon": "👥",
        "target": 3,
        "reward_credits": 60,
        "reward_badge": "Амбассадор 🌟",
        "ref_check": [],
    },
    {
        "key": "matches_5",
        "title": "💬 Первый коннект",
        "description": "Найти 5 взаимных симпатий в ленте знакомств",
        "icon": "❤️",
        "target": 5,
        "reward_credits": 16,
        "reward_badge": None,
        "ref_check": [],
    },
    {
        "key": "streak_7",
        "title": "🔥 Железная дисциплина",
        "description": "Собрать серию посещений 7 дней подряд",
        "icon": "🔥",
        "target": 7,
        "reward_credits": 40,
        "reward_badge": "Активист ⚡️",
        "ref_check": [],
    },
    {
        "key": "academic_diploma",
        "title": "📜 Отличник учёбы",
        "description": "Подтвердить академический диплом или олимпиаду",
        "icon": "📜",
        "target": 1,
        "reward_credits": 30,
        "reward_badge": "Отличник 🥇",
        "ref_check": [],
    },
    {
        "key": "gift_sent_1",
        "title": "🎁 Щедрая душа",
        "description": "Подарить 1 подарок другому студенту",
        "icon": "🎁",
        "target": 1,
        "reward_credits": 20,
        "reward_badge": "Меценат 🎁",
        "ref_check": [],
    },
    {
        "key": "gifts_received_3",
        "title": "👑 Любимчик кампуса",
        "description": "Получить 3 любых подарка в профиль",
        "icon": "👑",
        "target": 3,
        "reward_credits": 40,
        "reward_badge": "Звезда ⭐️",
        "ref_check": [],
    },
]


async def get_or_create_permanent_quests(db: AsyncSession, user_id: int) -> List[UserPermanentQuest]:
    """
    Возвращает актуальный список постоянных заданий студента с ретроспективным расчетом прогресса.
    """
    user = await get_user(db, user_id)
    if not user:
        return []

    # 1. Считаем фактический прогресс пользователя по базе
    p = user.profile
    profile_complete = 1 if (p and (p.is_complete or (p.goal and len(p.goal.strip()) > 3) or (p.name and len(p.name.strip()) > 1))) else 0
    email_verified = 1 if user.email_verified else 0

    photos_count = 0
    if p and p.photos:
        photos_count = len(p.photos)
    elif p and p.avatar_file_id:
        photos_count = 1

    ref_count = (await db.execute(select(func.count(User.id)).where(User.referrer_id == user_id))).scalar() or 0
    match_count = (await db.execute(select(func.count(Match.id)).where(or_(Match.user1_id == user_id, Match.user2_id == user_id)))).scalar() or 0
    streak_count = user.streak_days or 0
    ach_count = (await db.execute(select(func.count(Achievement.id)).where(and_(Achievement.user_id == user_id, Achievement.verified == VerifiedStatus.approved)))).scalar() or 0
    sent_gifts_count = (await db.execute(select(func.count(EconomyTransaction.id)).where(and_(EconomyTransaction.user_id == user_id, EconomyTransaction.tx_type == "gift")))).scalar() or 0
    received_gifts_count = (await db.execute(select(func.count(UserReceivedGift.id)).where(UserReceivedGift.recipient_id == user_id))).scalar() or 0

    # 2. Получаем историю транзакций, чтобы знать, какие награды уже выплачивались ранее
    tx_res = await db.execute(
        select(EconomyTransaction.reference_id).where(EconomyTransaction.user_id == user_id)
    )
    existing_tx_refs = {r for r in tx_res.scalars().all() if r}

    # 3. Получаем сохранённые записи UserPermanentQuest
    pq_res = await db.execute(
        select(UserPermanentQuest).where(UserPermanentQuest.user_id == user_id)
    )
    existing_quests = {q.quest_key: q for q in pq_res.scalars().all()}

    progress_map = {
        "onboarding_profile": min(1, profile_complete),
        "onboarding_email": min(1, email_verified),
        "onboarding_gallery": min(3, photos_count),
        "invite_friend_1": min(1, ref_count),
        "invite_friend_3": min(3, ref_count),
        "matches_5": min(5, match_count),
        "streak_7": min(7, streak_count),
        "academic_diploma": min(1, ach_count),
        "gift_sent_1": min(1, sent_gifts_count),
        "gifts_received_3": min(3, received_gifts_count),
    }

    result_list = []
    has_changes = False

    is_premium = bool(user and user.is_premium)
    multiplier = 3 if is_premium else 1

    for cfg in DEFAULT_PERMANENT_QUESTS_CONFIG:
        q_key = cfg["key"]
        calc_progress = progress_map.get(q_key, 0)
        target = cfg["target"]
        reward = cfg["reward_credits"] * multiplier
        badge = cfg.get("reward_badge")

        was_previously_rewarded = (
            f"perm_quest_{q_key}" in existing_tx_refs
            or any(ref in existing_tx_refs for ref in cfg.get("ref_check", []))
        )

        if q_key in existing_quests:
            quest = existing_quests[q_key]
            if calc_progress > quest.current_progress:
                quest.current_progress = calc_progress
                has_changes = True
            if not quest.is_claimed and quest.reward_credits != reward:
                quest.reward_credits = reward
                has_changes = True
            if not quest.is_claimed and was_previously_rewarded:
                quest.is_claimed = True
                has_changes = True
            result_list.append(quest)
        else:
            new_quest = UserPermanentQuest(
                user_id=user_id,
                quest_key=q_key,
                current_progress=calc_progress,
                target_progress=target,
                reward_credits=reward,
                reward_badge=badge,
                is_claimed=was_previously_rewarded,
                claimed_at=datetime.now(timezone.utc) if was_previously_rewarded else None,
            )
            db.add(new_quest)
            result_list.append(new_quest)
            has_changes = True

    if has_changes:
        try:
            await db.commit()
        except Exception as e:
            logger.warning("Error saving permanent quests: %s", e)
            await db.rollback()

    return result_list


async def claim_permanent_quest(
    db: AsyncSession,
    user_id: int,
    quest_key: str,
) -> Tuple[bool, str, int, Optional[str], int]:
    """
    Забрать награду за выполненное постоянное задание (x3 для пользователей с Премиум).
    Возвращает (success: bool, message: str, reward_credits: int, reward_badge: Optional[str], new_balance: int).
    """
    res = await db.execute(
        select(UserPermanentQuest).where(
            and_(
                UserPermanentQuest.user_id == user_id,
                UserPermanentQuest.quest_key == quest_key,
            )
        ).with_for_update().execution_options(populate_existing=True)
    )
    quest = res.scalar_one_or_none()
    if not quest:
        return False, "Задание не найдено", 0, None, 0

    if quest.is_claimed:
        return False, "Награда за это задание уже получена ✅", 0, None, 0

    if quest.current_progress < quest.target_progress:
        return False, f"Задание ещё не выполнено ({quest.current_progress}/{quest.target_progress})", 0, None, 0

    quest.is_claimed = True
    quest.claimed_at = datetime.now(timezone.utc)

    user = await get_user(db, user_id)
    is_premium = bool(user and user.is_premium)
    multiplier = 3 if is_premium else 1

    cfg = next((c for c in DEFAULT_PERMANENT_QUESTS_CONFIG if c["key"] == quest_key), None)
    base_reward = cfg["reward_credits"] if cfg else (quest.reward_credits or 0)
    reward = base_reward * multiplier
    quest.reward_credits = reward
    badge = quest.reward_badge
    ref_id = f"perm_quest_{quest_key}"

    prem_suffix = " (👑 Премиум x3)" if is_premium else ""
    new_bal = await add_user_credits(
        db,
        user_id=user_id,
        amount=reward,
        tx_type="quest",
        description=f"Награда за достижение: {quest_key}{prem_suffix}",
        reference_id=ref_id,
        auto_commit=False,
    )
    await db.commit()

    prem_notice = " <i>(👑 Премиум x3!)</i>" if is_premium else ""
    msg = f"🎉 <b>+{reward} Зачётов начислено!{prem_notice}</b>"
    if badge:
        msg += f"\n🏆 <i>Разблокирован титул: {badge}</i>"

    return True, msg, reward, badge, new_bal


async def track_permanent_quest_event(
    db: AsyncSession,
    user_id: int,
    quest_key: str,
    increment: int = 1,
) -> Optional[UserPermanentQuest]:
    """
    Инкрементирует прогресс постоянного задания пользователя.
    """
    res = await db.execute(
        select(UserPermanentQuest).where(
            and_(
                UserPermanentQuest.user_id == user_id,
                UserPermanentQuest.quest_key == quest_key,
            )
        )
    )
    quest = res.scalar_one_or_none()
    if not quest:
        cfg = next((c for c in DEFAULT_PERMANENT_QUESTS_CONFIG if c["key"] == quest_key), None)
        if not cfg:
            return None
        quest = UserPermanentQuest(
            user_id=user_id,
            quest_key=quest_key,
            current_progress=min(cfg["target"], increment),
            target_progress=cfg["target"],
            reward_credits=cfg["reward_credits"],
            reward_badge=cfg.get("reward_badge"),
        )
        try:
            async with db.begin_nested():
                db.add(quest)
                await db.flush()
            await db.commit()
            return quest
        except IntegrityError:
            res2 = await db.execute(
                select(UserPermanentQuest).where(
                    and_(
                        UserPermanentQuest.user_id == user_id,
                        UserPermanentQuest.quest_key == quest_key,
                    )
                )
            )
            quest = res2.scalar_one_or_none()
            if not quest:
                return None

    if quest.current_progress < quest.target_progress:
        quest.current_progress = min(quest.target_progress, quest.current_progress + increment)
        await db.commit()

    return quest


# ─────────────────────────────────────────────────────────────
# Каталог магазина и покупки
# ─────────────────────────────────────────────────────────────
async def get_shop_catalog(
    db: AsyncSession,
    category: Optional[str] = None,
    only_active: bool = True,
) -> List[ShopItem]:
    """Получить список товаров магазина, отсортированных по sort_order."""
    stmt = select(ShopItem)
    if only_active:
        stmt = stmt.where(ShopItem.is_active == True)
    if category:
        stmt = stmt.where(ShopItem.category == category)
    stmt = stmt.order_by(ShopItem.sort_order.asc(), ShopItem.id.asc())

    res = await db.execute(stmt)
    return list(res.scalars().all())


async def get_shop_item(db: AsyncSession, item_code: str) -> Optional[ShopItem]:
    """Получить товар магазина по уникальному коду."""
    res = await db.execute(select(ShopItem).where(ShopItem.code == item_code))
    return res.scalar_one_or_none()


async def buy_shop_item_with_credits(
    db: AsyncSession, user_id: int, item_code: str, *,
    expected_price: int | None = None, request_id: uuid.UUID | None = None,
) -> Tuple[bool, str]:
    from .models import ShopReceipt
    user = await db.scalar(select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True))
    if not user:
        return False, 'Пользователь не найден.'
    if request_id:
        receipt = await db.get(ShopReceipt, (user_id, request_id))
        if receipt:
            if receipt.code != item_code or expected_price not in (None, receipt.price):
                return False, 'Параметры покупки изменились. Обновите каталог.'
            return True, 'Покупка уже выполнена.'
    item = await db.scalar(select(ShopItem).where(ShopItem.code == item_code).with_for_update(read=True).execution_options(populate_existing=True))
    if not item or not item.is_active or item.price_credits <= 0 or item.bonus_type not in SHOP_REWARDS:
        return False, 'Товар недоступен.'
    if expected_price is not None and item.price_credits != expected_price:
        return False, 'Цена изменилась. Обновите каталог и подтвердите покупку заново.'
    if (user.credits_balance or 0) < item.price_credits:
        diff = item.price_credits - (user.credits_balance or 0)
        return False, f"⚠️ Недостаточно зачётов. Не хватает: <b>{diff} 🎓</b>."

    # Списываем зачёты без промежуточного commit (удерживаем FOR UPDATE до выдачи товара)
    success, new_bal = await spend_user_credits(
        db,
        user_id=user_id,
        amount=item.price_credits,
        tx_type="purchase",
        description=f"Покупка товара: {item.title}",
        reference_id=item.code,
        auto_commit=False,
    )
    if not success:
        await db.rollback()
        return False, "⚠️ Не удалось списать зачёты. Попробуй позже."

    # Синхронизируем баланс в ORM-объекте после SQL UPDATE
    user.credits_balance = new_bal

    await _apply_shop_reward(db, user, item)
    if request_id:
        db.add(ShopReceipt(user_id=user_id, request_id=request_id, code=item_code, price=item.price_credits))
    reward_text = item.title
    await db.commit()
    return True, f"🎉 <b>Успешно куплено: {reward_text}!</b>\nОстаток на балансе: <b>{new_bal} 🎓</b>"


SHOP_REWARDS = {'superlike', 'rewind', 'freeze', 'boost', 'premium', 'frame'}


async def _apply_shop_reward(db, user, item):
    user_id = user.id
    if item.bonus_type not in SHOP_REWARDS:
        raise ValueError('Unsupported shop reward')
    # Начисляем купленный товар
    now = datetime.now(timezone.utc)
    b_type = item.bonus_type
    b_val = item.bonus_value or 1


    if b_type == "superlike":
        user.superlike_balance = (user.superlike_balance or 0) + b_val

    elif b_type == "rewind":
        inv_res = await db.execute(
            select(UserInventoryItem).where(
                and_(UserInventoryItem.user_id == user_id, UserInventoryItem.item_code == "rewind")
            ).with_for_update()
        )
        inv_item = inv_res.scalar_one_or_none()
        if inv_item:
            inv_item.quantity += b_val
        else:
            db.add(UserInventoryItem(user_id=user_id, item_code="rewind", quantity=b_val))

    elif b_type == "freeze":
        user.streak_freeze_count = (user.streak_freeze_count or 0) + b_val

    elif b_type == "boost":
        hours = b_val
        cur_boost = _to_utc_aware(user.boost_until)
        base_time = cur_boost if (cur_boost and cur_boost > now) else now
        user.boost_until = base_time + timedelta(hours=hours)

    elif b_type == "premium":
        days = b_val
        cur_prem = _to_utc_aware(user.premium_until)
        base_time = cur_prem if (cur_prem and cur_prem > now) else now
        user.premium_until = base_time + timedelta(days=days)

    elif b_type == "frame":
        duration = item.duration_days or 30
        exp_at = now + timedelta(days=duration)
        # Снимаем is_equipped с других рамок пользователя
        await db.execute(
            update(UserInventoryItem)
            .where(
                and_(
                    UserInventoryItem.user_id == user_id,
                    UserInventoryItem.item_code.like("frame_%"),
                    UserInventoryItem.item_code != item.code,
                )
            )
            .values(is_equipped=False)
        )
        inv_res = await db.execute(
            select(UserInventoryItem).where(
                and_(UserInventoryItem.user_id == user_id, UserInventoryItem.item_code == item.code)
            ).with_for_update()
        )
        inv_item = inv_res.scalar_one_or_none()
        if inv_item:
            cur_exp = _to_utc_aware(inv_item.expires_at)
            base_exp = cur_exp if (cur_exp and cur_exp > now) else now
            inv_item.expires_at = base_exp + timedelta(days=duration)
            inv_item.is_equipped = True
        else:
            db.add(
                UserInventoryItem(
                    user_id=user_id,
                    item_code=item.code,
                    quantity=1,
                    expires_at=exp_at,
                    is_equipped=True,
                )
            )
        user.equipped_frame = item.code




# ─────────────────────────────────────────────────────────────
# Инвентарь и Откат свайпа («Шпора»)
# ─────────────────────────────────────────────────────────────
async def get_user_inventory(db: AsyncSession, user_id: int) -> List[UserInventoryItem]:
    """Получить предметы из инвентаря пользователя."""
    res = await db.execute(
        select(UserInventoryItem).where(UserInventoryItem.user_id == user_id)
    )
    return list(res.scalars().all())


async def equip_profile_frame(db: AsyncSession, user_id: int, frame_code: Optional[str]) -> bool:
    """Надеть или снять рамку профиля."""
    user = await get_user(db, user_id)
    if not user:
        return False

    # Получаем все рамки в инвентаре пользователя
    inv_res = await db.execute(
        select(UserInventoryItem).where(
            and_(
                UserInventoryItem.user_id == user_id,
                UserInventoryItem.item_code.like("frame_%"),
            )
        )
    )
    frame_items = list(inv_res.scalars().all())

    if frame_code is None or frame_code == "none":
        user.equipped_frame = None
        for it in frame_items:
            it.is_equipped = False
        await db.commit()
        return True

    # Проверяем наличие активной рамки в инвентаре
    now = datetime.now(timezone.utc)
    target_item = next((it for it in frame_items if it.item_code == frame_code), None)
    if not target_item:
        return False

    if target_item.expires_at:
        exp = target_item.expires_at
        if exp.tzinfo is None:
            exp = exp.replace(tzinfo=timezone.utc)
        if exp < now:
            return False

    user.equipped_frame = frame_code
    for it in frame_items:
        it.is_equipped = (it.item_code == frame_code)

    await db.commit()
    return True


class RewindResult(tuple):
    """3-tuple compatible result for rewind_last_swipe with optional project_id attribute."""
    missing_item = False

    def __new__(cls, success: bool, message: str, reverted_id: Optional[int], project_id: Optional[str] = None):
        return super().__new__(cls, (success, message, reverted_id))

    def __init__(self, success: bool, message: str, reverted_id: Optional[int], project_id: Optional[str] = None):
        self.project_id = project_id


async def rewind_last_swipe(
    db: AsyncSession,
    user_id: int,
    mode: Optional[ModeEnum] = None,
    *, commit: bool = True,
) -> RewindResult:
    """
    Откат последнего свайпа («Шпора» 🔄).
    Списывает 1 предмет 'rewind' из инвентаря и удаляет последний свайп (skip/like/superlike).
    Откатывает взаимный мэтч при необходимости и возвращает суперлайк.
    Возвращает 3-tuple (success: bool, message: str, reverted_user_id: Optional[int]) с атрибутом project_id.
    """
    # 1. Проверяем наличие 'rewind' в инвентаре с блокировкой строки (защита от race condition)
    res = await db.execute(
        select(UserInventoryItem).where(
            and_(
                UserInventoryItem.user_id == user_id,
                UserInventoryItem.item_code == "rewind",
                UserInventoryItem.quantity > 0,
            )
        ).with_for_update()
    )
    inv_item = res.scalar_one_or_none()
    if not inv_item:
        result = RewindResult(False, "❌ У тебя нет «Шпоры» (отката свайпа). Загляни в магазин.", None)
        result.missing_item = True
        return result

    current = await db.scalar(select(User.mode).where(User.id == user_id)) or ModeEnum.dating
    if mode and mode != current:
        return RewindResult(False, 'Режим изменился. Обновите ленту.', None)
    mode = current
    scope = Swipe.mode == mode
    if mode == ModeEnum.dating:
        scope = or_(scope, Swipe.mode.is_(None))
    swipe_stmt = (select(Swipe).where(Swipe.from_user_id == user_id, scope)
                  .order_by(Swipe.created_at.desc(), Swipe.id.desc()).limit(1).with_for_update())

    swipe_res = await db.execute(swipe_stmt)
    last_swipe = swipe_res.scalar_one_or_none()
    if not last_swipe:
        return RewindResult(False, "ℹ️ Нет предыдущих свайпов для отмены.", None)

    reverted_target_id = last_swipe.to_user_id
    if mode == ModeEnum.projects:
        from . import project_lifecycle as life
        if last_swipe.action != SwipeAction.skip or not last_swipe.to_project_id:
            return RewindResult(False, 'Управляйте заявками в разделе «Мои отклики».', None)
        project = await db.scalar(select(Project).where(Project.id == last_swipe.to_project_id)
                                  .with_for_update().execution_options(populate_existing=True))
        if (not project or project.user_id == user_id or reverted_target_id not in (None, project.user_id)
                or not await contact_allowed(db, user_id, project.user_id)
                or not await life.available(db, project) or (project.details or {}).get('_full')):
            return RewindResult(False, 'Проект недоступен или набор закрыт. Шпора не списана.', None)
        if project.required_roles:
            # Recount reservations without updating the founder's cached metadata on a rejected rewind.
            snapshot = Project(id=project.id, details=project.details, required_roles=project.required_roles)
            await life.capacity(db, snapshot)
            if not life.roles(project) or not life.roles(snapshot):
                return RewindResult(False, 'В проекте нет свободных мест. Шпора не списана.', None)
    else:
        if (last_swipe.to_project_id or not reverted_target_id or reverted_target_id == user_id
                or not await contact_allowed(db, user_id, reverted_target_id)
                or not await db.scalar(select(Profile.is_visible).where(Profile.user_id == reverted_target_id))
                or not await visibility.allowed(db, reverted_target_id, mode)):
            return RewindResult(False, 'Анкета недоступна. Шпора не списана.', None)
    reverted_project_id = str(last_swipe.to_project_id) if last_swipe.to_project_id else None

    # 3. Если свайп создал взаимный Match — удаляем его, чтобы избежать битого мэтча
    if last_swipe.to_user_id and last_swipe.action in (SwipeAction.like, SwipeAction.superlike):
        match_stmt = select(Match).where(
            and_(
                Match.mode == last_swipe.mode,
                or_(
                    and_(Match.user1_id == user_id, Match.user2_id == last_swipe.to_user_id),
                    and_(Match.user1_id == last_swipe.to_user_id, Match.user2_id == user_id),
                ),
            )
        )
        if last_swipe.to_project_id:
            match_stmt = match_stmt.where(Match.project_id == last_swipe.to_project_id)
        match_stmt = match_stmt.limit(1)
        match_res = await db.execute(match_stmt)
        m = match_res.scalar_one_or_none()
        if m:
            await db.delete(m)

    # 4. Если был суперлайк — возвращаем суперлайк студенту и корректируем рейтинг
    if last_swipe.action == SwipeAction.superlike:
        user_res = await db.execute(select(User).where(User.id == user_id).with_for_update())
        cur_user = user_res.scalar_one_or_none()
        if cur_user:
            cur_user.superlike_balance = (cur_user.superlike_balance or 0) + 1
        if last_swipe.to_user_id:
            target_p = await get_profile(db, last_swipe.to_user_id)
            if target_p:
                target_p.rating_score = max(0.0, round((target_p.rating_score or 0.0) - 1.0, 1))

    # 5. Списываем 1 штуку «Шпора» из инвентаря
    inv_item.quantity -= 1
    if inv_item.quantity <= 0:
        await db.delete(inv_item)

    # 6. Удаляем сам свайп
    await db.delete(last_swipe)
    if commit:
        await db.commit()
    else:
        await db.flush()

    return RewindResult(
        True,
        "🔄 Свайп успешно отменён! Анкета возвращена в просмотр.",
        reverted_target_id,
        reverted_project_id,
    )


def get_gift_image_url(gift_code: str) -> str:
    """Возвращает URL реального веб-изображения подарка Telegram."""
    aliases = {
        "gift_coffee": "gift_bear",
        "gift_pizza": "gift_cake",
        "gift_flowers": "gift_bouquet",
        "gift_avtozachet": "gift_trophy",
        "gift_diamond": "gift_gem",
        "gift_heart_box": "gift_valentine_box",
    }
    code = aliases.get(gift_code, gift_code)
    return f"/static/webapp/gifts/{code}.webp"


# ─────────────────────────────────────────────────────────────
# Подарки Telegram (Telegram Classic & Collectible Gifts)
# ─────────────────────────────────────────────────────────────
DEFAULT_CAMPUS_GIFTS = [
    # ── 11 Классических неколлекционных подарков Telegram ──
    {
        "code": "gift_heart",
        "title": "Сердце (Heart)",
        "icon": "💝",
        "image_url": "/static/webapp/gifts/gift_heart.webp",
        "price_credits": 50,
        "exchange_credits": 35,
        "description": "Классическое розовое сияющее сердце Telegram — тёплый знак внимания.",
        "category": "telegram_classic",
        "badge": None,
        "is_collectible": False,
    },
    {
        "code": "gift_bear",
        "title": "Плюшевый мишка (Toy Bear)",
        "icon": "🧸",
        "image_url": "/static/webapp/gifts/gift_bear.webp",
        "price_credits": 50,
        "exchange_credits": 35,
        "description": "Официальный плюшевый мишка Telegram — тепло, забота и уют.",
        "category": "telegram_classic",
        "badge": None,
        "is_collectible": False,
    },
    {
        "code": "gift_box",
        "title": "Коробка подарка (Gift Box)",
        "icon": "🎁",
        "image_url": "/static/webapp/gifts/gift_box.webp",
        "price_credits": 80,
        "exchange_credits": 60,
        "description": "Праздничная коробка с лентой — универсальный сюрприз для любого повода.",
        "category": "telegram_classic",
        "badge": None,
        "is_collectible": False,
    },
    {
        "code": "gift_rose",
        "title": "Красная роза (Red Rose)",
        "icon": "🌹",
        "image_url": "/static/webapp/gifts/gift_rose.webp",
        "price_credits": 80,
        "exchange_credits": 60,
        "description": "Элегантная красная роза — символ романтической симпатии.",
        "category": "telegram_classic",
        "badge": None,
        "is_collectible": False,
    },
    {
        "code": "gift_cake",
        "title": "Праздничный торт (Cake)",
        "icon": "🎂",
        "image_url": "/static/webapp/gifts/gift_cake.webp",
        "price_credits": 160,
        "exchange_credits": 120,
        "description": "Праздничный торт с клубникой и тремя свечами из Telegram.",
        "category": "telegram_classic",
        "badge": None,
        "is_collectible": False,
    },
    {
        "code": "gift_bouquet",
        "title": "Букет тюльпанов (Bouquet)",
        "icon": "💐",
        "image_url": "/static/webapp/gifts/gift_bouquet.webp",
        "price_credits": 160,
        "exchange_credits": 120,
        "description": "Нежный букет весенних тюльпанов из Telegram.",
        "category": "telegram_classic",
        "badge": None,
        "is_collectible": False,
    },
    {
        "code": "gift_rocket",
        "title": "Космическая ракета (Rocket)",
        "icon": "🚀",
        "image_url": "/static/webapp/gifts/gift_rocket.webp",
        "price_credits": 160,
        "exchange_credits": 120,
        "description": "Стремительная ракета в полёте с огненным соплом из Telegram.",
        "category": "telegram_classic",
        "badge": None,
        "is_collectible": False,
    },
    {
        "code": "gift_trophy",
        "title": "Золотой кубок (Golden Trophy)",
        "icon": "🏆",
        "image_url": "/static/webapp/gifts/gift_trophy.webp",
        "price_credits": 320,
        "exchange_credits": 240,
        "description": "Золотой кубок победителя из Telegram.",
        "category": "telegram_classic",
        "badge": None,
        "is_collectible": False,
    },
    {
        "code": "gift_ring",
        "title": "Кольцо с бриллиантом (Diamond Ring)",
        "icon": "💍",
        "image_url": "/static/webapp/gifts/gift_ring.webp",
        "price_credits": 320,
        "exchange_credits": 240,
        "description": "Драгоценное кольцо с бриллиантом чистейшей огранки из Telegram.",
        "category": "telegram_classic",
        "badge": None,
        "is_collectible": False,
    },
    {
        "code": "gift_champagne",
        "title": "Шампанское (Holiday Drink)",
        "icon": "🍾",
        "image_url": "/static/webapp/gifts/gift_champagne.webp",
        "price_credits": 160,
        "exchange_credits": 120,
        "description": "Игристый праздничный напиток в честь долгожданного знакомства.",
        "category": "telegram_classic",
        "badge": None,
        "is_collectible": False,
    },
    {
        "code": "gift_gem",
        "title": "Кристалл (Ion Gem)",
        "icon": "💎",
        "image_url": "/static/webapp/gifts/gift_gem.webp",
        "price_credits": 320,
        "exchange_credits": 240,
        "description": "Сияющий драгоценный сапфир из коллекции редких Telegram-самоцветов.",
        "category": "telegram_classic",
        "badge": None,
        "is_collectible": False,
    },

    # ── 4 Коллекционных редких подарка Telegram (NFT) ──
    {
        "code": "gift_lollipop",
        "title": "Леденец Lol Pop",
        "icon": "🍭",
        "image_url": "/static/webapp/gifts/gift_lollipop.webp",
        "price_credits": 2000,
        "exchange_credits": 1600,
        "description": "Коллекционный артефакт Lol Pop — эксклюзивная сладость.",
        "category": "telegram_collectible",
        "badge": None,
        "is_collectible": True,
    },
    {
        "code": "gift_lush_bouquet",
        "title": "Lush Bouquet",
        "icon": "💐",
        "image_url": "/static/webapp/gifts/gift_lush_bouquet.webp",
        "price_credits": 2000,
        "exchange_credits": 1600,
        "description": "Премиальный коллекционный букет из ограниченного тиража Telegram.",
        "category": "telegram_collectible",
        "badge": None,
        "is_collectible": True,
    },
    {
        "code": "gift_stellar_rocket",
        "title": "Звёздная ракета (Stellar Rocket)",
        "icon": "🚀",
        "image_url": "/static/webapp/gifts/gift_stellar_rocket.webp",
        "price_credits": 2000,
        "exchange_credits": 1600,
        "description": "Редкий коллекционный раритет Telegram. Космический статус для лучших.",
        "category": "telegram_collectible",
        "badge": None,
        "is_collectible": True,
    },
    {
        "code": "gift_valentine_box",
        "title": "Valentine Box",
        "icon": "💝",
        "image_url": "/static/webapp/gifts/gift_valentine_box.webp",
        "price_credits": 5000,
        "exchange_credits": 4000,
        "description": "Редкая коллекционная шкатулка чувств — высший знак признания.",
        "category": "telegram_collectible",
        "badge": None,
        "is_collectible": True,
    },
]

LEGACY_GIFTS_MAP = {
    "gift_heart_box": {"code": "gift_heart_box", "title": "Валентинка (Valentine Box)", "icon": "💝", "price_credits": 25, "exchange_credits": 20, "category": "telegram_classic", "is_collectible": False},
    "gift_coffee": {"code": "gift_coffee", "title": "«Кофе на перерыве»", "icon": "☕️", "price_credits": 15, "exchange_credits": 12, "category": "drink", "is_collectible": False},
    "gift_pizza": {"code": "gift_pizza", "title": "«Кусочек пиццы»", "icon": "🍕", "price_credits": 25, "exchange_credits": 20, "category": "food", "is_collectible": False},
    "gift_flowers": {"code": "gift_flowers", "title": "Букет роз", "icon": "💐", "price_credits": 25, "exchange_credits": 20, "category": "telegram_classic", "is_collectible": False},
    "gift_avtozachet": {"code": "gift_avtozachet", "title": "Золотой кубок", "icon": "🏆", "price_credits": 100, "exchange_credits": 85, "category": "telegram_classic", "is_collectible": False},
    "gift_diamond": {"code": "gift_diamond", "title": "Ионный кристалл", "icon": "💎", "price_credits": 100, "exchange_credits": 85, "category": "telegram_classic", "is_collectible": False},
    "gift_crown": {"code": "gift_crown", "title": "Цилиндр аристократа", "icon": "🎩", "price_credits": 2000, "exchange_credits": 1600, "category": "telegram_collectible", "is_collectible": True},
    "gift_duck": {"code": "gift_duck", "title": "Плюшевый Пепе", "icon": "🐸", "price_credits": 2000, "exchange_credits": 1600, "category": "telegram_collectible", "is_collectible": True},
}


async def get_campus_gifts_catalog(db: Optional[AsyncSession] = None) -> List[dict]:
    """Возвращает каталог подарков Telegram."""
    return DEFAULT_CAMPUS_GIFTS


async def send_campus_gift(
    db: AsyncSession,
    sender_id: int,
    recipient_id: int,
    gift_code: str,
    message: Optional[str] = None,
    is_anonymous: bool = False,
) -> Tuple[bool, str, Optional[UserReceivedGift]]:
    """
    Отправить подарок другому студенту за «Зачёты» 🎓.
    Списывает валюту с отправителя и сохраняет подарок получателю.
    """
    if sender_id == recipient_id:
        return False, "Нельзя отправлять подарки самому себе.", None

    gift_meta = next((g for g in DEFAULT_CAMPUS_GIFTS if g["code"] == gift_code), None) or LEGACY_GIFTS_MAP.get(gift_code)
    if not gift_meta:
        return False, "Подарок не найден в каталоге.", None

    sender = await get_user(db, sender_id)
    if not sender:
        return False, "Отправитель не найден.", None

    recipient = await get_user(db, recipient_id)
    if not recipient or not await contact_allowed(db, sender_id, recipient_id):
        return False, "Получатель подарка не найден.", None

    # 1. Проверяем, есть ли подарок в личном инвентаре пользователя
    inv_res = await db.execute(
        select(UserInventoryItem).where(
            and_(
                UserInventoryItem.user_id == sender_id,
                UserInventoryItem.item_code == gift_code,
                UserInventoryItem.quantity > 0,
            )
        ).with_for_update()
    )
    inv_item = inv_res.scalars().first()

    used_inventory = False
    if inv_item:
        inv_item.quantity -= 1
        if inv_item.quantity <= 0:
            await db.delete(inv_item)
        used_inventory = True
    else:
        price = gift_meta["price_credits"]
        if (sender.credits_balance or 0) < price:
            diff = price - (sender.credits_balance or 0)
            return False, f"Недостаточно зачётов. Не хватает: {diff} 🎓.", None

        # Списываем зачёты с отправителя в той же транзакции
        success, _ = await spend_user_credits(
            db,
            user_id=sender_id,
            amount=price,
            tx_type="gift",
            description=f"Отправка подарка: {gift_meta['title']}",
            reference_id=gift_code,
            auto_commit=False,
        )
        if not success:
            await db.rollback()
            return False, "Не удалось списать зачёты. Попробуйте позже.", None

    # Создаём запись полученного подарка
    gift_record = UserReceivedGift(
        sender_id=None if is_anonymous else sender_id,
        recipient_id=recipient_id,
        gift_code=gift_code,
        gift_title=gift_meta["title"],
        gift_icon=gift_meta["icon"],
        message=(message or "").strip()[:200] if message else None,
        is_anonymous=is_anonymous,
        is_pinned=False,
    )
    db.add(gift_record)
    await db.commit()
    await db.refresh(gift_record)

    # Прогресс постоянных заданий
    try:
        await track_permanent_quest_event(db, sender_id, "gift_sent_1", 1)
        await track_permanent_quest_event(db, recipient_id, "gifts_received_3", 1)
    except Exception as e:
        logger.warning(f"Failed to track gift quests: {e}")

    # Создаём карточку подарка во внутреннем чате, если мэтч уже существует
    try:
        import json
        # BUG-12 FIX: limit(1) для защиты от MultipleResultsFound при отправке подарка
        match_res = await db.execute(
            select(Match).where(
                or_(
                    and_(Match.user1_id == sender_id, Match.user2_id == recipient_id),
                    and_(Match.user1_id == recipient_id, Match.user2_id == sender_id),
                )
            ).order_by(Match.created_at.desc()).limit(1)
        )
        match = match_res.scalar_one_or_none()
        if match:
            fallback_sender_name = getattr(sender, "first_name", None) or sender.tg_username or "Студент"
            sender_name = "Скрытый отправитель 🤫" if is_anonymous else (
                sender.profile.name if (sender.profile and sender.profile.name) else fallback_sender_name
            )
            chat_payload = {
                "gift_code": gift_code,
                "gift_title": gift_meta["title"],
                "gift_icon": gift_meta["icon"],
                "image_url": get_gift_image_url(gift_code),
                "message": (message or "").strip()[:200] if message else None,
                "is_anonymous": is_anonymous,
                "sender_name": sender_name,
            }
            await create_chat_message(
                db,
                match_id=match.id,
                sender_id=sender_id,
                text=json.dumps(chat_payload, ensure_ascii=False),
                msg_type="gift",
            )
    except Exception as e:
        logger.warning(f"Failed to post gift card in match chat: {e}")

    return True, f"🎁 Подарок «{gift_meta['title']}» успешно отправлен!", gift_record


async def get_user_received_gifts(db: AsyncSession, user_id: int) -> List[UserReceivedGift]:
    """Получить список полученных подарков пользователя."""
    res = await db.execute(
        select(UserReceivedGift)
        .options(selectinload(UserReceivedGift.sender).selectinload(User.profile))
        .where(UserReceivedGift.recipient_id == user_id)
        .order_by(UserReceivedGift.is_pinned.desc(), UserReceivedGift.created_at.desc())
    )
    return list(res.scalars().all())


async def toggle_pin_user_gift(db: AsyncSession, user_id: int, gift_id: Any) -> Tuple[bool, str, bool]:
    """Закрепить или открепить подарок в профиле (макс. 3 закрепленных)."""
    if isinstance(gift_id, str):
        try:
            gift_id = uuid.UUID(gift_id)
        except Exception:
            return False, "Неверный идентификатор подарка.", False

    res = await db.execute(
        select(UserReceivedGift).where(
            and_(UserReceivedGift.id == gift_id, UserReceivedGift.recipient_id == user_id)
        )
    )
    gift = res.scalar_one_or_none()
    if not gift:
        return False, "Подарок не найден.", False

    if not gift.is_pinned:
        count_res = await db.execute(
            select(func.count(UserReceivedGift.id)).where(
                and_(UserReceivedGift.recipient_id == user_id, UserReceivedGift.is_pinned == True)
            )
        )
        pinned_count = count_res.scalar() or 0
        if pinned_count >= 3:
            return False, "Можно закрепить не более 3 подарков в профиле.", False
        gift.is_pinned = True
        msg = "Подарок закреплён в витрине профиля! ✨"
    else:
        gift.is_pinned = False
        msg = "Подарок откреплён."

    await db.commit()
    return True, msg, gift.is_pinned


async def convert_user_gift_to_credits(
    db: AsyncSession,
    user_id: int,
    gift_id: Any,
) -> Tuple[bool, str, int]:
    """
    Обменять полученный подарок на зачёты 🎓 (кэшаут 80-85%).
    Закреплённые подарки конвертировать нельзя (их сначала нужно открепить).
    """
    if isinstance(gift_id, str):
        try:
            gift_id = uuid.UUID(gift_id)
        except Exception:
            return False, "Неверный идентификатор подарка.", 0

    res = await db.execute(
        select(UserReceivedGift).where(
            and_(UserReceivedGift.id == gift_id, UserReceivedGift.recipient_id == user_id)
        ).with_for_update()
    )
    gift = res.scalar_one_or_none()
    if not gift:
        return False, "Подарок не найден в вашем профиле.", 0

    if gift.is_pinned:
        return False, "Нельзя обменять закреплённый подарок. Сначала открепите его из витрины.", 0

    gift_meta = next((g for g in DEFAULT_CAMPUS_GIFTS if g["code"] == gift.gift_code), None) or LEGACY_GIFTS_MAP.get(gift.gift_code)
    if gift_meta and "exchange_credits" in gift_meta:
        exchange_amount = gift_meta["exchange_credits"]
    elif gift_meta and "price_credits" in gift_meta:
        exchange_amount = max(10, int(gift_meta["price_credits"] * 0.8))
    else:
        exchange_amount = 20

    # Начисляем зачёты за конвертацию без промежуточного commit (удерживаем блокировку строки подарка)
    await add_user_credits(
        db,
        user_id=user_id,
        amount=exchange_amount,
        tx_type="gift_convert",
        description=f"Обмен подарка: {gift.gift_title}",
        reference_id=str(gift.id),
        auto_commit=False,
    )

    # Удаляем подарок из профиля
    await db.delete(gift)
    await db.commit()

    return True, f"Подарок «{gift.gift_title}» успешно обменян на +{exchange_amount} 🎓!", exchange_amount


# ─────────────────────────────────────────────────────────────
# Колесо Фортуны («Счастливый билет» 🎲)
# ─────────────────────────────────────────────────────────────
FORTUNE_WHEEL_SECTORS = [
    {"id": 0, "code": "credits_5", "icon": "🎓", "title": "+5 Зачётов", "type": "credits", "value": 5, "weight": 30, "color": "#3B82F6"},
    {"id": 1, "code": "credits_10", "icon": "🎓", "title": "+10 Зачётов", "type": "credits", "value": 10, "weight": 24, "color": "#F59E0B"},
    {"id": 2, "code": "rewind", "icon": "🔄", "title": "1 «Шпора»", "type": "item", "item_code": "rewind", "weight": 16, "color": "#8B5CF6"},
    {"id": 3, "code": "credits_25", "icon": "💰", "title": "+25 Зачётов", "type": "credits", "value": 25, "weight": 10, "color": "#EF4444"},
    {"id": 4, "code": "superlike", "icon": "⭐️", "title": "1 Суперлайк", "type": "superlike", "value": 1, "weight": 8, "color": "#EC4899"},
    {"id": 5, "code": "boost_6h", "icon": "⚡️", "title": "Буст 6 часов", "type": "boost", "value": 6, "weight": 5, "color": "#F97316"},
    {"id": 6, "code": "freeze", "icon": "🩺", "title": "1 «Справка»", "type": "freeze", "value": 1, "weight": 4, "color": "#10B981"},
    {"id": 7, "code": "gift_bear", "icon": "🧸", "title": "Мишка Telegram", "type": "gift_item", "gift_code": "gift_bear", "weight": 3, "color": "#6366F1"},
]

FORTUNE_PAID_SPIN_PRICE = 25  # Зачётов за платное вращение


async def get_fortune_wheel_status(db: AsyncSession, user_id: int) -> dict:
    """Проверяет доступность вращения Колеса Фортуны для студента."""
    user = await get_user(db, user_id)
    if not user:
        return {
            "can_spin_free": False,
            "seconds_left": 86400,
            "paid_price": FORTUNE_PAID_SPIN_PRICE,
            "sectors": FORTUNE_WHEEL_SECTORS,
        }

    now = datetime.now(timezone.utc)
    last_spin = user.last_fortune_spin_at
    if last_spin and last_spin.tzinfo is None:
        last_spin = last_spin.replace(tzinfo=timezone.utc)

    can_spin_free = False
    seconds_left = 0

    if not last_spin:
        can_spin_free = True
    else:
        diff_sec = (now - last_spin).total_seconds()
        if diff_sec >= 86400:
            can_spin_free = True
        else:
            seconds_left = int(86400 - diff_sec)

    return {
        "can_spin_free": can_spin_free,
        "seconds_left": max(0, seconds_left),
        "paid_price": FORTUNE_PAID_SPIN_PRICE,
        "credits_balance": user.credits_balance or 0,
        "can_spin_paid": (user.credits_balance or 0) >= FORTUNE_PAID_SPIN_PRICE,
        "spins_count": user.fortune_spins_count or 0,
        "sectors": [
            {
                "id": s["id"],
                "code": s["code"],
                "icon": s["icon"],
                "title": s["title"],
                "color": s["color"],
                "probability": 100 * s['weight'] / sum(x['weight'] for x in FORTUNE_WHEEL_SECTORS),
            }
            for s in FORTUNE_WHEEL_SECTORS
        ],
    }


async def spin_fortune_wheel(
    db: AsyncSession,
    user_id: int,
    use_paid: bool = False,
) -> Tuple[bool, str, Optional[dict]]:
    """
    Вращение Колеса Фортуны.
    Списывает валюту (если платно) или фиксирует дату (если бесплатно).
    Выдаёт выигранный приз и возвращает данные сектора.
    """
    res = await db.execute(
        select(User).where(User.id == user_id).with_for_update().execution_options(populate_existing=True)
    )
    user = res.scalar_one_or_none()
    if not user:
        return False, "Пользователь не найден.", None

    now = datetime.now(timezone.utc)
    last_spin = user.last_fortune_spin_at
    if last_spin and last_spin.tzinfo is None:
        last_spin = last_spin.replace(tzinfo=timezone.utc)

    is_free = False
    if not use_paid:
        if not last_spin or (now - last_spin).total_seconds() >= 86400:
            is_free = True
        else:
            return False, f"Бесплатное вращение ещё не доступно. Попробуйте платное вращение за {FORTUNE_PAID_SPIN_PRICE} 🎓!", None
    else:
        if (user.credits_balance or 0) < FORTUNE_PAID_SPIN_PRICE:
            return False, f"Недостаточно зачётов для вращения (требуется {FORTUNE_PAID_SPIN_PRICE} 🎓).", None
        ok_spend, new_bal = await spend_user_credits(
            db,
            user_id=user_id,
            amount=FORTUNE_PAID_SPIN_PRICE,
            tx_type="wheel_spin",
            description="Вращение Колеса Фортуны 🎲",
            auto_commit=False,
        )
        if not ok_spend:
            await db.rollback()
            return False, "Не удалось списать зачёты за вращение.", None
        user.credits_balance = new_bal

    if is_free:
        user.last_fortune_spin_at = now

    user.fortune_spins_count = (user.fortune_spins_count or 0) + 1

    import secrets
    # Случайный сектор с учётом весов (CSPRNG)
    weights = [s["weight"] for s in FORTUNE_WHEEL_SECTORS]
    chosen_sector = secrets.SystemRandom().choices(FORTUNE_WHEEL_SECTORS, weights=weights, k=1)[0]

    # Начисляем награду (всё в той же транзакции под FOR UPDATE)
    r_type = chosen_sector["type"]

    if r_type == "credits":
        new_bal_win = await add_user_credits(
            db,
            user_id=user_id,
            amount=chosen_sector["value"],
            tx_type="wheel_win",
            description=f"Приз в Колесе Фортуны: {chosen_sector['title']}",
            auto_commit=False,
        )
        user.credits_balance = new_bal_win
    elif r_type == "item":
        item_code = chosen_sector["item_code"]
        res = await db.execute(
            select(UserInventoryItem).where(
                and_(UserInventoryItem.user_id == user_id, UserInventoryItem.item_code == item_code)
            ).with_for_update()
        )
        inv_item = res.scalar_one_or_none()
        if inv_item:
            inv_item.quantity += 1
        else:
            db.add(UserInventoryItem(user_id=user_id, item_code=item_code, quantity=1))
    elif r_type == "superlike":
        user.superlike_balance = (user.superlike_balance or 0) + chosen_sector["value"]
    elif r_type == "boost":
        cur_boost = _to_utc_aware(user.boost_until)
        base_boost = cur_boost if (cur_boost and cur_boost > now) else now
        user.boost_until = base_boost + timedelta(hours=chosen_sector["value"])
    elif r_type == "freeze":
        user.streak_freeze_count = (user.streak_freeze_count or 0) + chosen_sector["value"]
    elif r_type == "gift_item":
        # Подарок начисляется ТОЛЬКО в инвентарь (можно подарить другому студенту, без дюпа на витрину)
        gift_code = chosen_sector["gift_code"]
        res = await db.execute(
            select(UserInventoryItem).where(
                and_(UserInventoryItem.user_id == user_id, UserInventoryItem.item_code == gift_code)
            ).with_for_update()
        )
        inv_item = res.scalar_one_or_none()
        if inv_item:
            inv_item.quantity += 1
        else:
            db.add(UserInventoryItem(user_id=user_id, item_code=gift_code, quantity=1))

    from .models import WheelWin
    db.add(WheelWin(user_id=user_id, code=chosen_sector['code'], title=chosen_sector['title'],
                    cost=0 if is_free else FORTUNE_PAID_SPIN_PRICE))
    await db.commit()
    await db.refresh(user)

    result_data = {
        "sector_id": chosen_sector["id"],
        "sector_code": chosen_sector["code"],
        "sector_title": chosen_sector["title"],
        "sector_icon": chosen_sector["icon"],
        "reward_type": r_type,
        "new_balance": user.credits_balance or 0,
        "is_free": is_free,
    }

    return True, f"🎉 Вы выиграли: {chosen_sector['title']}!", result_data

