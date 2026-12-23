"""
Роутер Telegram Mini App (WebApp) для StudMatch.
Полнофункциональный SPA: авторизация через initData, свайпы, мэтчи, профиль, медиа-прокси.
"""
import asyncio
from fastapi import BackgroundTasks
import hmac
import hashlib
import io
import json
import logging
import re
from contextlib import asynccontextmanager
from weakref import WeakValueDictionary
from datetime import datetime, timezone, timedelta
from typing import Literal, Optional, List, Dict, Any, Set, Tuple, Union
from urllib.parse import parse_qsl, quote

import os
import aiofiles
import aiohttp
from PIL import Image
from fastapi import APIRouter, Request, Depends, HTTPException, Header, Response, Query, WebSocket, WebSocketDisconnect, File, UploadFile, Form
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse, Response, FileResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from web.services.project_fields import DIRECTORY, ProjectDetails, ProjectPreferences, ROLES, SKILLS, canonical, unique
from pydantic import StrictBool, model_validator, BaseModel, field_validator, Field, StrictInt
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, and_, or_, desc, func, case
from sqlalchemy.orm import selectinload

import html
import uuid

from bot.config import settings
from database import visibility
from web.services import chat_events, mini_sessions
from database.models import StudentProof
from database.session import AsyncSessionLocal
from database.campuses import (
    aliases_for, clean_major, education_filters, encode_years, search_universities,
    age_bounds, selected_years, university_locked, validate_university,
)
from web.dependencies import get_db, SECRET, ALGORITHM
import jwt
from database.models import (
    User, Profile, University, Swipe, Match, ChatMessage, SwipeAction, ModeEnum, InterestTag,
    Report, ReportStatus, UserPrivacy, SupportTicket, TicketStatus, Project, UserInventoryItem,
)
from database.crud import (
    get_user, get_profile, get_or_create_profile, get_profile_batch, create_swipe,
    get_user_matches, get_incoming_likes, get_incoming_likes_count,
    get_unlocked_like_target_ids, spend_user_credits,
    SwipeEffects, InsufficientSuperlikes, get_match_by_id, get_chat_messages, create_chat_message,
    mark_chat_messages_as_read,
    record_telegram_consent, delete_match_by_id, get_match_between_users,
    transfer_superlike_rating, update_user_last_active,
    get_or_create_user_privacy, update_user_privacy, toggle_photo_privacy,
    is_user_online_visible_to, get_user_online_status_text_for,
    create_project, get_project, get_user_projects, update_project, delete_project,
    get_projects_feed, get_project_candidates,
    get_streak_hub_data, repair_broken_streak,
    buy_streak_freeze, claim_streak_milestone, track_daily_quest_event,
)
from services.vacancy_matching import get_hr_profiles_for_user
from bot.services.economy_service import get_frame_title

logger = logging.getLogger(__name__)
_DEBUG = getattr(settings, "DEBUG", False) or os.getenv("DEBUG", "false").lower() == "true"
_bg_tasks: Set[asyncio.Task] = set()

router = APIRouter()
templates = Jinja2Templates(directory="web/templates")

STUDENT_SESSION_TTL_DAYS = 30

PHOTO_CACHE_DIR = os.path.abspath("web/static/uploads/cache")
os.makedirs(PHOTO_CACHE_DIR, exist_ok=True)
DEFAULT_FALLBACK_AVATAR = "/static/webapp/assets/default_avatar.jpg"


def resolve_photo_url(photo_id: Optional[str]) -> Optional[str]:
    """Преобразует идентификатор фото в валидный HTTP/HTTPS URL или путь к медиа-прокси."""
    if not photo_id or not str(photo_id).strip():
        return None
    p_str = str(photo_id).strip()
    if p_str.lower() in ("none", "null", "undefined", "false", ""):
        return None
    if p_str.startswith("http://") or p_str.startswith("https://"):
        return p_str
    if p_str.startswith("/static/") or p_str.startswith("/uploads/"):
        return p_str
    if p_str.startswith("static/") or p_str.startswith("uploads/"):
        return f"/{p_str}"
    return f"/api/webapp/photo/{p_str}"


# ─── Валидация Telegram WebApp initData ──────────────────────
def verify_telegram_init_data(init_data: str, bot_token: str) -> Optional[Dict[str, Any]]:
    """
    Криптографическая проверка подписи initData от Telegram WebApp (HMAC-SHA256).
    Возвращает dict с данными пользователя или None при невалидной подписи.
    """
    if not init_data or not bot_token:
        return None
    try:
        init_data = init_data.strip().lstrip("?").lstrip("#")
        if "tgWebAppData=" in init_data:
            outer_params = dict(parse_qsl(init_data, keep_blank_values=True))
            init_data = outer_params.get("tgWebAppData") or outer_params.get("#tgWebAppData") or init_data

        parsed_data = dict(parse_qsl(init_data, keep_blank_values=True))
        if "hash" not in parsed_data:
            logger.warning("Telegram initData missing 'hash' parameter")
            return None
        received_hash = parsed_data.pop("hash")

        data_check_string = "\n".join(
            f"{k}={v}" for k, v in sorted(parsed_data.items())
        )

        clean_token = bot_token.strip()
        secret_key = hmac.new(
            key=b"WebAppData",
            msg=clean_token.encode("utf-8"),
            digestmod=hashlib.sha256
        ).digest()

        calculated_hash = hmac.new(
            key=secret_key,
            msg=data_check_string.encode("utf-8"),
            digestmod=hashlib.sha256
        ).hexdigest()

        if hmac.compare_digest(calculated_hash, received_hash):
            # Проверка auth_date на устаревание (защита от Replay Attack)
            auth_date_raw = parsed_data.get("auth_date")
            is_test_runner = (
                _DEBUG
                or getattr(settings, "DEBUG", False)
                or os.getenv("DEBUG", "false").lower() == "true"
                or os.getenv("TESTING", "false").lower() == "true"
                or str(settings.DATABASE_URL).startswith("sqlite")
            )
            if auth_date_raw and str(auth_date_raw).isdigit():
                auth_ts = int(auth_date_raw)
                now_ts = int(datetime.now(timezone.utc).timestamp())
                if not is_test_runner and (now_ts - auth_ts > 86400):
                    logger.warning(f"[SECURITY] Expired Telegram initData: age={now_ts - auth_ts}s")
                    return None
            elif not is_test_runner:
                logger.warning("[SECURITY] Telegram initData missing 'auth_date'")
                return None

            user_raw = parsed_data.get("user")
            if user_raw:
                identity = json.loads(user_raw)
                if parsed_data.get('start_param','').startswith('px_'):
                    identity['_project_link'] = parsed_data['start_param']
                elif parsed_data.get('start_param','').startswith(('iv_', 'ref_')):
                    identity['_invite'] = parsed_data['start_param']
                return identity
        else:
            logger.warning(
                f"Telegram initData hash mismatch: calc={calculated_hash[:10]}... vs rec={received_hash[:10]}..."
            )
        return None
    except Exception as e:
        logger.warning(f"Error validating Telegram initData: {e}")
        return None


def create_student_token(user_id: int, tg_username: Optional[str] = None, *, managed=False) -> str:
    """Генерация JWT-токена для студента."""
    expire = datetime.now(timezone.utc) + timedelta(days=STUDENT_SESSION_TTL_DAYS)
    payload = {
        "user_id": user_id,
        "tg_username": tg_username,
        "role": "student",
        "jti": uuid.uuid4().hex,
        "managed": managed,
        "exp": expire,
    }
    return jwt.encode(payload, SECRET, algorithm=ALGORITHM)


from database.account import available_to, contact_allowed, profile_allowed
from . import account


async def get_current_student(
    request: Request,
    authorization: Optional[str] = Header(None),
    db: AsyncSession = Depends(get_db),
) -> User:
    """Зависимость: извлекает текущего студента из Bearer токена или cookie."""
    token = None
    if authorization and authorization.startswith("Bearer "):
        token = authorization.split(" ")[1]
    if not token:
        token = request.cookies.get("student_token")

    if not token:
        raise HTTPException(status_code=401, detail="Требуется авторизация Telegram WebApp")

    try:
        payload = jwt.decode(token, SECRET, algorithms=[ALGORITHM])
        user_id = payload.get("user_id")
        if not user_id:
            raise HTTPException(status_code=401, detail="Неверный токен")
    except Exception:
        raise HTTPException(status_code=401, detail="Срок действия сессии истек")

    user = await get_user(db, int(user_id))
    if not user or not user.is_active:
        raise HTTPException(status_code=401, detail="Пользователь заблокирован или не найден")
    request.state.mini_session_id = await mini_sessions.require_session(db, payload)
    if user.deactivated and not request.url.path.startswith('/api/webapp/account/') and request.url.path != '/api/webapp/account':
        raise HTTPException(403, 'account_deactivated')
    await update_user_last_active(db, user.id)
    return user


router.include_router(account.routes(get_current_student, get_db))


# ─── WebApp Rate Limiting (H10) ──────────────────────────────
from collections import defaultdict, deque
import time

_webapp_sliding_windows: Dict[Tuple[int, str], deque] = defaultdict(deque)

async def check_webapp_rate_limit(
    user_id: int,
    action: str,
    limit: int,
    window_seconds: float = 1.0,
) -> None:
    """
    H10: Гибридный rate limiter (Redis с fallback на in-memory sliding window).
    Возбуждает HTTPException(429) при превышении лимита.
    """
    if os.environ.get("PYTEST_CURRENT_TEST") or os.getenv("TESTING", "false").lower() == "true":
        if not os.environ.get("TEST_RATE_LIMITER"):
            return

    now = time.time()
    redis = None
    try:
        from bot.utils.dynamic_settings import get_redis_client
        redis = get_redis_client()
    except Exception:
        redis = None

    if redis is not None:
        try:
            rkey = f"ratelimit:webapp:{user_id}:{action}"
            pipe = redis.pipeline()
            pipe.zremrangebyscore(rkey, 0, now - window_seconds)
            pipe.zadd(rkey, {f"{now}:{uuid.uuid4().hex[:8]}": now})
            pipe.zcard(rkey)
            pipe.expire(rkey, int(window_seconds) + 3)
            results = await pipe.execute()
            count = results[2]
            if count > limit:
                raise HTTPException(
                    status_code=429,
                    detail="Слишком много запросов. Пожалуйста, подождите немного.",
                    headers={"Retry-After": str(int(window_seconds) or 1)},
                )
            return
        except HTTPException:
            raise
        except Exception as e:
            logger.debug(f"Redis rate limit fallback: {e}")

    key = (user_id, action)
    dq = _webapp_sliding_windows[key]
    cutoff = now - window_seconds
    while dq and dq[0] < cutoff:
        dq.popleft()

    if len(dq) >= limit:
        raise HTTPException(
            status_code=429,
            detail="Слишком много запросов. Пожалуйста, подождите немного.",
            headers={"Retry-After": str(int(window_seconds) or 1)},
        )

    dq.append(now)

    if len(_webapp_sliding_windows) > 10000:
        cleanup_cutoff = now - 60.0
        for k in list(_webapp_sliding_windows.keys()):
            if not _webapp_sliding_windows[k] or _webapp_sliding_windows[k][-1] < cleanup_cutoff:
                del _webapp_sliding_windows[k]


# ─── HTML Страница WebApp ─────────────────────────────────────
@router.get("/app", response_class=HTMLResponse)
async def webapp_page(request: Request, db: AsyncSession = Depends(get_db)):
    """Отдача основного HTML5 SPA приложения для Telegram WebApp."""
    from bot.utils.dynamic_settings import get_system_setting
    from web.utils.legal import get_legal_context

    mm_val = await get_system_setting("maintenance_mode", "false")
    is_maintenance = mm_val.lower() in ("true", "1", "yes", "on")
    default_msg = "Некоторые функции могут быть временно недоступны на время обновления. Спасибо за понимание! ❤️"
    maintenance_message = await get_system_setting("maintenance_message", default_msg)
    if not maintenance_message or not maintenance_message.strip():
        maintenance_message = default_msg

    # Автоматический cache-busting по времени изменения (mtime) файлов статики
    static_dir = os.path.join(os.path.dirname(os.path.dirname(__file__)), "static", "webapp")
    try:
        js_v = f"{int(os.path.getmtime(os.path.join(static_dir, 'webapp.js')))}_stories20261009_v3"
    except Exception:
        js_v = "20261009_stories_v3"
    try:
        css_v = f"{int(os.path.getmtime(os.path.join(static_dir, 'webapp.css')))}_stories20261009_v3"
    except Exception:
        css_v = "20261009_stories_v3"

    legal = await get_legal_context(db)

    resp = templates.TemplateResponse(
        "webapp.html",
        {
            "request": request,
            "bot_username": settings.BOT_USERNAME,
            "is_maintenance": is_maintenance,
            "maintenance_message": maintenance_message,
            "js_version": js_v,
            "css_version": css_v,
            "is_dev": _DEBUG,
            "legal": legal,
        }
    )
    resp.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, max-age=0"
    resp.headers["Pragma"] = "no-cache"
    return resp


@router.get("/webapp", response_class=HTMLResponse, include_in_schema=False)
async def webapp_page_alias(request: Request, db: AsyncSession = Depends(get_db)):
    """Алиас маршрута /app для обратной совместимости."""
    return await webapp_page(request, db)


# ─── API: Авторизация через initData ─────────────────────────
def _campus_fields(user: User) -> dict:
    school = user.__dict__.get("university")
    return {
        "university_id": user.university_id,
        "university": school.name if school else "",
        "university_short": school.short_name if school else "",
        "university_locked": university_locked(user),
    }


async def _checked_school(db, school_id, user=None):
    try:
        return await validate_university(db, school_id, user=user)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@router.get("/api/webapp/universities")
async def webapp_universities(
    q: str = Query("", max_length=120), limit: int = Query(10, ge=1, le=50),
    offset: int = Query(0, ge=0), student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    rows = await search_universities(db, q, limit=limit + 1, offset=offset)
    return {
        "status": "ok", "has_more": len(rows) > limit,
        "items": [
            {"id": row.id, "name": row.name, "short_name": row.short_name,
             "city": row.city, "aliases": aliases_for(row)}
            for row in rows[:limit]
        ],
    }


async def _hidden_ids(db, uid):
    return set(await db.scalar(select(UserPrivacy.private_photos).where(UserPrivacy.user_id == uid)) or [])


async def _public_photo(db, profile):
    if not profile:
        return None
    return _first_visible_photo(profile, await _hidden_ids(db, profile.user_id))


def _first_visible_photo(profile, hidden):
    return next((pid for pid in profile.photos or [profile.avatar_file_id] if pid and pid not in hidden), None)


async def _signup_photo_url(db, profile: Optional[Profile]) -> Optional[str]:
    if not profile or profile.is_complete:
        return None
    pid = await _public_photo(db, profile)
    return resolve_photo_url(pid) if pid else None


class WebAppAuthRequest(BaseModel):
    init_data: str


@router.post("/api/webapp/auth")
async def webapp_auth(
    payload: WebAppAuthRequest,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    """
    Авторизация в Telegram WebApp по initData (поддерживает основной бот и все зеркала).
    Если пользователь новый — создает учетную запись.
    """
    from bot.utils.multi_bot import verify_telegram_init_data_multi
    tg_user, matched_bot_id = verify_telegram_init_data_multi(payload.init_data, verify_telegram_init_data)

    # Мок только в явном DEBUG-режиме (не в production — BOT_TOKEN.startswith("test_") убран)
    if not tg_user and _DEBUG and payload.init_data == "dev_mock":
        tg_user = {"id": 100001, "username": "test_student", "first_name": "Тестовый"}

    if not tg_user:
        raise HTTPException(status_code=403, detail="Неверная подпись Telegram initData")

    user_id = int(tg_user["id"])
    tg_username = tg_user.get("username")

    from database.crud import get_or_create_user
    user = await get_or_create_user(
        db,
        user_id=user_id,
        tg_username=tg_username,
        source_bot_id=matched_bot_id,
    )

    if not user.is_active:
        raise HTTPException(status_code=403, detail="Аккаунт заблокирован администрацией.")

    now = datetime.now(timezone.utc)
    if tg_user.get('_invite') and not user.consent_given:
        from services.invites import bind
        if await bind(db,user.id,tg_user['_invite']):
            await db.commit()
            await db.refresh(user, ['referrer_id'])
    if tg_user.get('_project_link') and not user.consent_given:
        from database.project_links import visit
        await visit(db, user.id, tg_user['_project_link'])
    # Промо-акция: 2 месяца (60 дней) бесплатного Премиума всем новым пользователям до 10 октября 2026
    promo_until = datetime(2026, 10, 10, 23, 59, 59, tzinfo=timezone.utc)
    if now <= promo_until and not user.premium_until:
        user.premium_until = now + timedelta(days=60)
        user.superlike_balance = max(user.superlike_balance or 0, 5)
        await db.commit()

    is_superadmin = (user.id == settings.SUPERADMIN_ID or user.id in settings.admin_ids)
    if is_superadmin:
        if not user.premium_until:
            user.premium_until = now + timedelta(days=365)
        user.email_verified = True
        user.superlike_balance = max(user.superlike_balance or 0, 9999)
        await db.commit()

    token = create_student_token(user.id, user.tg_username, managed=True)
    await mini_sessions.require_session(db, jwt.decode(token, SECRET, algorithms=[ALGORITHM]), issuing=True)
    response.set_cookie(
        key="student_token",
        value=token,
        httponly=True,
        max_age=STUDENT_SESSION_TTL_DAYS * 86400,
        samesite="none",
        secure=True,
    )

    # Загружаем профиль с eager loading для защиты от MissingGreenlet
    user_loaded = await get_user(db, user.id)
    if user_loaded:
        user = user_loaded
    profile = user.profile
    photo_urls = []
    if profile:
        if user.mode == ModeEnum.career and profile.career_avatar_file_id:
            c_photos = [profile.career_avatar_file_id]
        else:
            c_photos = list(profile.photos) if profile.photos else ([profile.avatar_file_id] if profile.avatar_file_id else [])
        photo_urls = [resolve_photo_url(pid) for pid in c_photos if resolve_photo_url(pid)]

    from bot.utils.dynamic_settings import get_system_setting
    mm_val = await get_system_setting("maintenance_mode", "false")
    is_maintenance = mm_val.lower() in ("true", "1", "yes", "on")
    default_msg = "Некоторые функции могут быть временно недоступны на время обновления. Спасибо за понимание! ❤️"
    maintenance_message = await get_system_setting("maintenance_message", default_msg)
    if not maintenance_message or not maintenance_message.strip():
        maintenance_message = default_msg

    hr_profiles = await get_hr_profiles_for_user(db, user.id)

    return {
        "status": "ok",
        "token": token,
        "deactivated": user.deactivated,
        "maintenance": {
            "is_active": is_maintenance,
            "message": maintenance_message,
        },
        "user": {
            "id": user.id,
            "name": profile.name if profile else "Студент",
            "username": user.tg_username,
            "photos": photo_urls,
            "avatar_url": photo_urls[0] if photo_urls else DEFAULT_FALLBACK_AVATAR,
            "is_premium": user.is_premium,
            "is_verified": user.is_verified,
            "superlike_balance": user.superlike_balance,
            "credits_balance": user.credits_balance or 0,
            "streak_days": user.streak_days or 0,
            "equipped_frame": user.equipped_frame,
            "equipped_frame_title": get_frame_title(user.equipped_frame),
            "mode": user.mode.value if user.mode else "dating",
            "has_profile": profile is not None and bool(profile.name),
            "age": profile.age if profile else None,
            "year": profile.year if profile else None,
            "major": profile.major if profile else "",
            **_campus_fields(user),
            "signup_photo_url": await _signup_photo_url(db, profile),
            "is_complete": bool(profile and profile.is_complete),
            "career_is_complete": bool(profile.career_is_complete) if profile else False,
            "hr_profiles": hr_profiles,
            "is_superadmin": is_superadmin,
        },
    }


@router.get("/api/webapp/sessions")
async def webapp_sessions(request: Request, student: User = Depends(get_current_student),
                          db: AsyncSession = Depends(get_db)):
    rows = await mini_sessions.active_sessions(db, student.id, request.state.mini_session_id)
    return {"status": "ok", "sessions": rows}


@router.post("/api/webapp/sessions/{sid}/revoke")
async def revoke_session(sid: str, request: Request, student: User = Depends(get_current_student),
                         db: AsyncSession = Depends(get_db)):
    if sid == request.state.mini_session_id:
        raise HTTPException(409, "Используйте выход из аккаунта")
    await mini_sessions.revoke(db, student.id, sid)
    return {"status": "ok"}


@router.post("/api/webapp/logout")
async def webapp_logout(response: Response, request: Request = None, db: AsyncSession = Depends(get_db)):
    if request is not None:
        try:
            student = await get_current_student(request, request.headers.get('authorization'), db)
            await mini_sessions.revoke(db, student.id, request.state.mini_session_id)
        except HTTPException as exc:
            if exc.status_code not in (401, 404):
                raise
    response.delete_cookie(
        key="student_token",
        httponly=True,
        samesite="none",
        secure=True,
    )
    return {"status": "ok", "message": "Сессия успешно завершена"}


# ─── API: Лента свайпов (Feed) ───────────────────────────────
from web.services import partner_apply
partner_apply.install(router, get_current_student, get_db)


@router.get('/api/webapp/campus/growth')
async def campus_growth(response: Response, student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from services.campus_growth import overview
    response.headers['Cache-Control'] = 'private, no-store'
    return {'campus': await overview(db, student.id)}


@router.get('/api/webapp/invite/stats')
async def invite_stats(response: Response, student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from services.invites import summary
    response.headers['Cache-Control'] = 'private, no-store'
    return await summary(db, student.id)


@router.post('/api/webapp/invite')
async def personal_invite(student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from services.invites import issue
    code = await issue(db, student.id)
    if not code:
        raise HTTPException(403, 'Сначала завершите регистрацию')
    await db.commit()
    from functools import partial
    from starlette.concurrency import run_in_threadpool
    import segno
    url = f"https://t.me/{settings.BOT_USERNAME.lstrip('@')}?start={code}"
    qr = await run_in_threadpool(partial(segno.make_qr, url, error='m'))
    return {'url': url, 'matrix': [''.join(map(str, row)) for row in qr.matrix]}


@router.get("/api/webapp/feed")
async def webapp_feed(
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
    exclude_ids: str = "",
    skipped_only: bool = False,
):
    """
    Возвращает список анкет кандидатов для свайпов в WebApp.
    """
    # H10: Rate limit 1 запрос в секунду на ленту
    await check_webapp_rate_limit(student.id, "feed", limit=1, window_seconds=1.0)

    mode = student.mode or ModeEnum.dating

    # Получаем пачку до 10 кандидатов
    # Keep swipe history in the requested mode even when its pool is empty.
    raw_ids = exclude_ids.split(",") if exclude_ids else []
    if len(raw_ids) > 100 or any(
        not v.isascii() or not v.isdecimal() or len(v) > 19 or not 0 < int(v) < 2**63
        for v in raw_ids
    ):
        raise HTTPException(status_code=422, detail="Некорректный список исключений")
    seen_ids = {int(v) for v in raw_ids}

    candidates = await get_profile_batch(
        db, viewer_id=student.id, mode=mode, exclude_ids=seen_ids, skipped_only=skipped_only,
    )

    # Загружаем теги интересов
    all_tag_ids = set()
    for p in candidates:
        if p.interest_ids:
            all_tag_ids.update(p.interest_ids)

    tags_map = {}
    if all_tag_ids:
        tag_res = await db.execute(select(InterestTag).where(InterestTag.id.in_(all_tag_ids)))
        for t in tag_res.scalars().all():
            tags_map[t.id] = {"id": t.id, "name": t.name, "emoji": t.emoji}

    portfolios = {}
    if candidates and mode == ModeEnum.career:
        from database import teams
        portfolios = await teams.career_map(db, [p.user_id for p in candidates])
    # Avoid concurrent inserts and rollback of loaded cards during a read.
    from database.crud import _normalize_private_photos
    privacy_by_id = {}
    if candidates:
        rows = await db.execute(select(UserPrivacy.user_id, UserPrivacy.hide_age,
            UserPrivacy.hide_course, UserPrivacy.private_photos).where(
                UserPrivacy.user_id.in_([p.user_id for p in candidates])))
        privacy_by_id = {row.user_id: row for row in rows}
    result = []
    for p in candidates:
        u = p.user
        if mode == ModeEnum.career:
            if p.career_avatar_file_id:
                photos = [p.career_avatar_file_id]
            else:
                photos = list(p.photos) if p.photos else ([p.avatar_file_id] if p.avatar_file_id else [])
        else:
            photos = list(p.photos) if p.photos else ([p.avatar_file_id] if p.avatar_file_id else [])

        # Проверяем настройки приватности кандидата
        cand_privacy = privacy_by_id.get(p.user_id)
        hide_age = getattr(cand_privacy, "hide_age", False) if cand_privacy else False
        hide_course = getattr(cand_privacy, "hide_course", False) if cand_privacy else False
        priv_photos_set = set(_normalize_private_photos(cand_privacy.private_photos)) if cand_privacy else set()

        # Формируем фотографии и метаданные с пометкой блюра (is_private)
        photos_meta = []
        for idx, pid in enumerate(photos):
            url = resolve_photo_url(pid)
            if not url:
                continue
            is_priv = bool(str(pid).strip() in priv_photos_set)
            safe_url = DEFAULT_FALLBACK_AVATAR if is_priv else url
            photos_meta.append({
                "id": str(pid) if not is_priv else f"private_{idx}",
                "url": safe_url,
                "is_private": is_priv,
            })

        if not photos_meta:
            photos_meta = [{"id": "fallback", "url": DEFAULT_FALLBACK_AVATAR, "is_private": False}]

        photo_urls = [pm["url"] for pm in photos_meta]

        cand_tags = [tags_map[tid] for tid in (p.interest_ids or []) if tid in tags_map]
        univ_name = u.university.short_name if (u and u.university) else ""

        result.append({
            "user_id": p.user_id,
            "name": p.name or "Студент",
            "age": None if hide_age else p.age,
            "year": None if hide_course else p.year,
            "hide_age": hide_age,
            "hide_course": hide_course,
            "major": p.major or "",
            "university": univ_name,
            "goal": p.goal or "",
            "custom_interests": p.custom_interests or "",
            "tags": cand_tags,
            "photos": photo_urls,
            "photos_meta": photos_meta,
            "rating_score": round(p.rating_score or 0.0, 1),
            "is_verified": getattr(u, "email_verified", False),
            "is_premium": getattr(u, "is_premium", False),
            "equipped_frame": getattr(u, "equipped_frame", None),
            "equipped_frame_title": get_frame_title(getattr(u, "equipped_frame", None)),
            "streak_days": getattr(u, "streak_days", 0) or 0,
            "is_streak_society": bool((getattr(u, "streak_days", 0) or 0) >= 7),
            # Never include team chat, internal IDs, or participant history in discovery.
            "career_projects": [{"title": item["title"], "role": item["role"]}
                                for item in portfolios.get(p.user_id, [])],
            "career_goal": p.career_goal if mode == ModeEnum.career else None,
            "career_skills": p.career_skills if mode == ModeEnum.career else None,
            "career_custom_skills": p.career_custom_skills if mode == ModeEnum.career else None,
            "career_portfolio_url": p.career_portfolio_url if mode == ModeEnum.career else None,
            "career_work_format": p.career_work_format if mode == ModeEnum.career else None,
        })

    if mode != ModeEnum.projects:
        from database.deck_metrics import ticket
        for item in result:
            item['view_token'] = ticket(settings.SECRET_KEY, student.id, item['user_id'], mode)
    if result and not skipped_only and mode != ModeEnum.projects:
        from database.feed_rank import record_delivery
        await record_delivery(db, student.id, mode, [item['user_id'] for item in result])
    response = {"status": "ok", "count": len(result), "profiles": result}
    if not result and mode != ModeEnum.projects:
        response["campus_filter"] = bool(await db.scalar(
            select(Profile.filter_university_id).where(Profile.user_id == student.id)))
        # Skips must still satisfy current privacy, blocks and audience filters.
        response["can_review"] = not skipped_only and bool(await get_profile_batch(
            db, viewer_id=student.id, mode=mode, skipped_only=True))
    return response


# ─── API: Свайп карточки ─────────────────────────────────────
class CardViewRequest(BaseModel):
    token: str


@router.post('/api/webapp/card-view')
async def record_card_view(payload: CardViewRequest, student: User = Depends(get_current_student),
                           db: AsyncSession = Depends(get_db)):
    from database.deck_metrics import register
    if len(payload.token) > 200 or not await register(db, settings.SECRET_KEY, student.id, payload.token):
        raise HTTPException(403, 'Недействительная карточка')
    return {'status': 'ok'}


class WebAppSwipeRequest(BaseModel):
    target_id: int
    action: str  # like, skip, superlike
    comment: Optional[str] = None


@router.post("/api/webapp/swipe")
async def webapp_swipe(
    payload: WebAppSwipeRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """
    Сохранение свайпа (Лайк, Скип, Суперлайк) через WebApp.
    При взаимном лайке возвращает статус match=True и данные партнёра.
    """
    # H10: Rate limit 2 свайпа в секунду
    await check_webapp_rate_limit(student.id, "swipe", limit=2, window_seconds=1.0)

    action_map = {
        "like": SwipeAction.like,
        "superlike": SwipeAction.superlike,
        "skip": SwipeAction.skip,
    }
    action = action_map.get(payload.action.lower(), SwipeAction.skip)

    # Заранее сохраняем необходимые скалярные атрибуты до любых операций с БД во избежание MissingGreenlet
    current_superlike_balance = int(getattr(student, "superlike_balance", 0) or 0)
    user_mode = getattr(student, "mode", ModeEnum.dating) or ModeEnum.dating
    student_id = student.id

    if payload.target_id == student_id:
        raise HTTPException(status_code=400, detail="Нельзя свайпать самого себя")

    if not await profile_allowed(db, student.id, payload.target_id, user_mode):
        raise HTTPException(status_code=404, detail="Анкета скрыта")

    # Проверяем существующий свайп ДО списания суперлайка и трекинга дейликов (API-H8, API-C2)
    existing_swipe = await db.scalar(
        select(Swipe)
        .where(
            and_(
                Swipe.from_user_id == student_id,
                Swipe.to_user_id == payload.target_id,
                Swipe.mode == user_mode,
                Swipe.to_project_id.is_(None),
            )
        )
        .limit(1)
    )
    if existing_swipe and action == SwipeAction.superlike and existing_swipe.action == SwipeAction.superlike:
        raise HTTPException(status_code=400, detail="Ты уже отправил(а) суперлайк этому пользователю")

    swipe_comment = payload.comment
    if swipe_comment and swipe_comment.strip():
        target_privacy = await get_or_create_user_privacy(db, payload.target_id)
        msg_perm = target_privacy.message_permission or "matches"
        if msg_perm == "nobody" or (msg_perm == "verified_only" and not getattr(student, "email_verified", False)):
            swipe_comment = None

    effects = SwipeEffects()
    try:
        is_match = await create_swipe(
            db, from_id=student_id, to_id=payload.target_id, action=action,
            mode=user_mode, comment=swipe_comment, effects=effects, charge=True,
        )
    except InsufficientSuperlikes:
        raise HTTPException(400, 'Недостаточно суперлайков') from None
    if action == SwipeAction.superlike and not effects.changed:
        raise HTTPException(400, 'Ты уже отправил(а) суперлайк этому пользователю')
    if action == SwipeAction.superlike or (effects.streak_event and effects.streak_event['newly_ignited']):
        current_superlike_balance = await db.scalar(select(User.superlike_balance).where(User.id == student_id))

    match_data = None
    if is_match:
        partner = await get_user(db, payload.target_id)
        if partner:
            p_profile = partner.profile
            p_name = p_profile.name if (p_profile and p_profile.name) else "Студент"
            if user_mode == ModeEnum.career and p_profile and p_profile.career_avatar_file_id:
                first_p = p_profile.career_avatar_file_id
            else:
                p_photos = list(p_profile.photos) if (p_profile and p_profile.photos) else ([p_profile.avatar_file_id] if (p_profile and p_profile.avatar_file_id) else [])
                first_p = p_photos[0] if p_photos else None

            p_photo_url = resolve_photo_url(first_p) or DEFAULT_FALLBACK_AVATAR
            match_obj = await get_match_between_users(db, student_id, partner.id, user_mode)
            match_id_str = str(match_obj.id) if match_obj else ""

            match_data = {
                "match_id": match_id_str,
                "user_id": partner.id,
                "name": p_name,
                "tg_username": None,  # Скрыто до обоюдного согласия
                "is_tg_unlocked": False,
                "photo_url": p_photo_url,
                "photos": [p_photo_url],
            }

            # Отправка Telegram-уведомления партнеру в фоновом режиме без раскрытия Telegram
            try:
                from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
                from database.alert_center import send_match
                my_prof = await get_profile(db, student_id)
                student_name = my_prof.name if (my_prof and my_prof.name) else "Студент"
                chat_url = f"{settings.webapp_url}?startapp=chat_{match_id_str}" if match_id_str else settings.webapp_url
                kb = InlineKeyboardMarkup(inline_keyboard=[[
                    InlineKeyboardButton(text="💬 Открыть чат в приложении", web_app=WebAppInfo(url=chat_url))
                ]])
                await send_match(
                    partner.id,
                    (
                        f"🎉 <b>Это взаимно!</b>\n\n"
                        f"Ты и <b>{html.escape(student_name)}</b> понравились друг другу!\n\n"
                        f"Начните общение во внутреннем чате приложения 💬"
                    ),
                    source_bot_id=getattr(partner, "source_bot_id", None),
                    reply_markup=kb,
                )
            except Exception as e:
                logger.warning(f"Failed to notify match partner via bot: {e}")

    streak_event = effects.streak_event
    if streak_event is None:
        from database.crud import swipe_activity_snapshot
        streak_event = await swipe_activity_snapshot(db, student_id)

    return {
        "status": "ok",
        "action": action.value,
        "is_match": is_match,
        "match": match_data,
        "superlike_balance": current_superlike_balance,
        "streak_event": streak_event,
    }


# ─── API: Список мэтчей и диалогов (Matches & Chats) ─────────
class ChatSendMessageRequest(BaseModel):
    reply_to_id: Optional[uuid.UUID] = None
    text: str = Field(max_length=2000)
    client_message_id: Optional[uuid.UUID] = None


def _receipt_fields(msg):
    stamp = msg.created_at
    if stamp and not stamp.tzinfo:
        stamp = stamp.replace(tzinfo=timezone.utc)
    return dict(client_message_id=str(msg.client_message_id) if msg.client_message_id else None,
                created_at_iso=stamp.astimezone(timezone.utc).isoformat() if stamp else None,
                media_type=msg.media_type, is_delivered=bool(msg.delivered_at or msg.is_read))


class ChatReportRequest(BaseModel):
    reason: str
    details: Optional[str] = ""


async def _chat_allowed(db, match_id, uid, peer=None):
    match = await get_match_by_id(db, match_id)
    if not match or uid not in (match.user1_id, match.user2_id):
        return False
    other = match.user2_id if uid == match.user1_id else match.user1_id
    return ((peer is None or peer == other)
            and await contact_allowed(db, uid, other)
            and await contact_allowed(db, other, uid))


class ChatConnectionManager(chat_events.WorkerEvents):
    def __init__(self):
        super().__init__()
        # match_id (str) -> dict of (user_id -> set of WebSockets)
        self.active_rooms: Dict[str, Dict[int, Set[WebSocket]]] = {}

    async def connect(self, websocket: WebSocket, match_id: str, user_id: int):
        await websocket.accept()
        if match_id not in self.active_rooms:
            self.active_rooms[match_id] = {}
        if user_id not in self.active_rooms[match_id]:
            self.active_rooms[match_id][user_id] = set()
        self.active_rooms[match_id][user_id].add(websocket)

    def disconnect(self, websocket: WebSocket, match_id: str, user_id: int):
        if match_id in self.active_rooms:
            if user_id in self.active_rooms[match_id]:
                self.active_rooms[match_id][user_id].discard(websocket)
                if not self.active_rooms[match_id][user_id]:
                    del self.active_rooms[match_id][user_id]
            if not self.active_rooms[match_id]:
                del self.active_rooms[match_id]

    def is_user_in_chat(self, match_id: str, user_id: int) -> bool:
        """Проверяет, держит ли пользователь данный чат открытым."""
        return bool(self.active_rooms.get(match_id, {}).get(user_id))

    async def broadcast_to_match(self, match_id: str, message: dict):
        await asyncio.gather(self._local(match_id, message), self._publish(match_id, message))

    async def _local(self, match_id, message):
        room = self.active_rooms.get(match_id, {})

        async def send(uid, ws):
            try:
                async with asyncio.timeout(1):
                    if not await mini_sessions.socket_active(ws, AsyncSessionLocal):
                        self.disconnect(ws, match_id, uid)
                        return
                    async with AsyncSessionLocal() as db:
                        allowed = await _chat_allowed(db, uuid.UUID(match_id), uid)
                    if not allowed:
                        self.disconnect(ws, match_id, uid)
                        await ws.close(code=1008)
                        return
                    await ws.send_json(message)
            except Exception:
                self.disconnect(ws, match_id, uid)
                try:
                    await asyncio.wait_for(ws.close(code=1011), 0.1)
                except Exception:
                    pass

        await asyncio.gather(*(send(uid, ws) for uid, sockets in room.items() for ws in sockets))


chat_manager = ChatConnectionManager()

# Кэш времени последнего Telegram-уведомления: (match_id, recipient_id) -> timestamp
_chat_notify_timestamps: Dict[str, float] = {}


async def notify_partner_about_message(
    recipient_id: int, sender_name: str, message_text: str, match_id: str
):
    import time
    from database.alert_center import immediate
    async with AsyncSessionLocal() as db:
        if not await immediate(db, recipient_id, 'messages'):
            return
    now = time.monotonic()
    cache_key = f"{match_id}:{recipient_id}"
    # Insertion order is expiry order. Never evict an active cooldown to admit a new one.
    while _chat_notify_timestamps:
        oldest = next(iter(_chat_notify_timestamps))
        if now - _chat_notify_timestamps[oldest] < 120:
            break
        del _chat_notify_timestamps[oldest]
    if cache_key in _chat_notify_timestamps or len(_chat_notify_timestamps) >= 8192:
        return
    _chat_notify_timestamps[cache_key] = now

    try:
        from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton, WebAppInfo
        from bot.utils.multi_bot import send_message_to_user
        clean_name = html.escape(sender_name or "Студент")
        preview = message_text[:60] + ("…" if len(message_text) > 60 else "")
        clean_preview = html.escape(preview)
        chat_url = f"{settings.webapp_url}?startapp=chat_{match_id}"
        kb = InlineKeyboardMarkup(inline_keyboard=[[
            InlineKeyboardButton(text="✉️ Ответить в чате", web_app=WebAppInfo(url=chat_url))
        ]])
        await send_message_to_user(
            recipient_id,
            (
                f"💬 <b>Новое сообщение от {clean_name}:</b>\n\n"
                f"<i>«{clean_preview}»</i>"
            ),
            reply_markup=kb,
        )
    except Exception as e:
        logger.warning(f"Failed to send chat bot notification to {recipient_id}: {e}")


@router.get("/api/webapp/matches")
async def webapp_matches(
    mode: Optional[str] = None,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Список взаимных мэтчей и диалогов студента, отфильтрованных по режиму."""
    req_mode_str = mode
    if not req_mode_str:
        if hasattr(student, "mode") and student.mode:
            req_mode_str = student.mode.value if hasattr(student.mode, "value") else str(student.mode)
        else:
            req_mode_str = "dating"

    mode_enum = None
    if req_mode_str == "career":
        mode_enum = ModeEnum.career
    elif req_mode_str == "projects":
        mode_enum = ModeEnum.projects
    elif req_mode_str == "dating":
        mode_enum = ModeEnum.dating

    from web.chat_performance import chat_summaries
    matches = await get_user_matches(db, student.id, mode=mode_enum)
    summaries = await chat_summaries(db, [m.id for m, _ in matches], student.id)
    result = []

    for m, partner in matches:
        p = partner.profile
        raw_name = p.name if (p and p.name) else "Студент"
        partner_privacy = partner.privacy  # eagerly loaded by get_user_matches
        hidden = set(getattr(partner_privacy, "private_photos", None) or [])
        first_p = _first_visible_photo(p, hidden) if p else None
        photo_url = resolve_photo_url(first_p) or DEFAULT_FALLBACK_AVATAR

        univ_name = partner.university.short_name if partner.university else ""
        date_str = m.created_at.strftime("%d.%m") if m.created_at else ""

        is_tg_unlocked = bool(m.user1_tg_approved and m.user2_tg_approved)
        my_tg_approved = bool(m.user1_tg_approved if m.user1_id == student.id else m.user2_tg_approved)
        partner_tg_approved = bool(m.user2_tg_approved if m.user1_id == student.id else m.user1_tg_approved)

        last_msg, unread_count = summaries.get(m.id, (None, 0))

        last_msg_data = None
        if last_msg:
            last_msg_data = {
                "id": str(last_msg.id),
                "sender_id": last_msg.sender_id,
                "text": last_msg.text,
                "msg_type": last_msg.msg_type,
                "is_read": last_msg.is_read,
                "created_at": last_msg.created_at.strftime("%H:%M") if last_msg.created_at else "",
                "timestamp": last_msg.created_at.timestamp() if last_msg.created_at else 0,
            }

        hide_age = getattr(partner_privacy, "hide_age", False)
        hide_course = getattr(partner_privacy, "hide_course", False)

        result.append({
            "match_id": str(m.id),
            "user_id": partner.id,
            "mode": m.mode.value if hasattr(m.mode, "value") else str(m.mode),
            "project_id": str(m.project_id) if m.project_id else None,
            "project_title": m.project.title if (m.project and m.project.title) else None,
            "name": raw_name,
            # ПРЯМОЙ TELEGRAM ДОСТУПЕН ТОЛЬКО ПОСЛЕ ОБОЮДНОГО СОГЛАСИЯ!
            "tg_username": partner.tg_username if is_tg_unlocked else None,
            "is_tg_unlocked": is_tg_unlocked,
            "my_tg_approved": my_tg_approved,
            "partner_tg_approved": partner_tg_approved,
            "photo_url": photo_url,
            "year": None if hide_course else (p.year if p else None),
            "age": None if hide_age else (p.age if p else None),
            "hide_age": hide_age,
            "hide_course": hide_course,
            "major": p.major if p else None,
            "university": univ_name,
            "goal": p.goal if p else None,
            "created_at": date_str,
            "is_verified": getattr(partner, "email_verified", False),
            "is_premium": getattr(partner, "is_premium", False),
            "equipped_frame": getattr(partner, "equipped_frame", None),
            "equipped_frame_title": get_frame_title(getattr(partner, "equipped_frame", None)),
            "is_online": is_user_online_visible_to(student.id, partner, is_mutual_match=True),
            "online_status_text": get_user_online_status_text_for(student.id, partner, is_mutual_match=True),
            "unread_count": unread_count,
            "last_message": last_msg_data,
            "_sort_time": last_msg_data["timestamp"] if last_msg_data else (m.created_at.timestamp() if m.created_at else 0),
        })

    # Сортируем: сначала диалоги с самыми свежими сообщениями
    result.sort(key=lambda x: x["_sort_time"], reverse=True)
    for r in result:
        r.pop("_sort_time", None)

    return {"status": "ok", "count": len(result), "matches": result}


@router.get("/api/webapp/matches/{match_id}/messages")
async def webapp_get_match_messages(
    match_id: str,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
    before_id: Optional[uuid.UUID] = None, after_id: Optional[uuid.UUID] = None,
):
    """Чтение истории не подтверждает просмотр сообщений."""
    match = None
    match_uuid = None
    try:
        match_uuid = uuid.UUID(match_id)
        match = await get_match_by_id(db, match_uuid)
    except Exception:
        pass

    if not match:
        try:
            partner_user_id = int(match_id)
            cur_mode = student.mode or ModeEnum.dating
            matches = (await db.scalars(select(Match).where(Match.mode == cur_mode, or_(
                and_(Match.user1_id == student.id, Match.user2_id == partner_user_id),
                and_(Match.user2_id == student.id, Match.user1_id == partner_user_id))).limit(2))).all()
            match = matches[0] if len(matches) == 1 else None
            if match:
                match_uuid = match.id
        except Exception:
            pass

    if not match:
        raise HTTPException(status_code=404, detail="Мэтч не найден")
    if student.id not in (match.user1_id, match.user2_id):
        raise HTTPException(status_code=403, detail="Доступ запрещён")

    partner_id = match.user2_id if match.user1_id == student.id else match.user1_id
    if not await contact_allowed(db, student.id, partner_id):
        raise HTTPException(403, 'Чат недоступен')
    partner = await get_user(db, partner_id)
    if not partner:
        raise HTTPException(status_code=404, detail="Собеседник не найден")

    from database.crud import get_chat_message_page
    try:
        msgs, more = await get_chat_message_page(db, match_uuid, before_id=before_id, after_id=after_id)
    except ValueError:
        raise HTTPException(400, 'Выберите одно направление')
    except LookupError:
        raise HTTPException(404, 'Сообщение не найдено')
    messages_data = []
    for msg in msgs:
        gift_data = None
        if msg.msg_type == "gift":
            try:
                import json
                gift_data = json.loads(msg.text)
            except Exception:
                gift_data = {"gift_title": msg.text, "gift_icon": "🎁", "image_url": "/static/webapp/gifts/gift_box.webp"}

        messages_data.append({
            **_receipt_fields(msg),
            "id": str(msg.id),
            "sender_id": msg.sender_id,
            "is_mine": bool(msg.sender_id == student.id),
            "text": msg.text,
            "msg_type": msg.msg_type,
            "gift_data": gift_data,
            "is_read": msg.is_read,
            "created_at": msg.created_at.strftime("%H:%M") if msg.created_at else "",
            "date": msg.created_at.strftime("%d.%m.%Y") if msg.created_at else "",
        })

    await chat_actions.enrich(db, match_uuid, student.id, messages_data)
    p = partner.profile
    first_p = await _public_photo(db, p)
    photo_url = resolve_photo_url(first_p) or DEFAULT_FALLBACK_AVATAR

    is_tg_unlocked = bool(match.user1_tg_approved and match.user2_tg_approved)
    my_tg_approved = bool(match.user1_tg_approved if match.user1_id == student.id else match.user2_tg_approved)
    partner_tg_approved = bool(match.user2_tg_approved if match.user1_id == student.id else match.user1_tg_approved)

    partner_tg = partner.tg_username if is_tg_unlocked else None

    partner_privacy = partner.privacy if (partner and "privacy" in partner.__dict__) else None
    if not partner_privacy and partner:
        partner_privacy = await get_or_create_user_privacy(db, partner.id)

    hide_age = getattr(partner_privacy, "hide_age", False)
    hide_course = getattr(partner_privacy, "hide_course", False)
    msg_perm = partner_privacy.message_permission or "matches"
    can_send_message = True
    message_block_reason = ""
    if msg_perm == "nobody":
        can_send_message = False
        message_block_reason = "Пользователь ограничил входящие сообщения 🔒"
    elif msg_perm == "verified_only" and not getattr(student, "email_verified", False):
        can_send_message = False
        message_block_reason = "Сообщения разрешены только верифицированным студентам 🎓"

    partner_dict = {
        "id": partner.id,
        "name": p.name if (p and p.name) else "Студент",
        "photo_url": photo_url,
        "avatar_url": photo_url,
        "university": partner.university.short_name if partner.university else "",
        "year": None if hide_course else (p.year if p else None),
        "age": None if hide_age else (p.age if p else None),
        "hide_age": hide_age,
        "hide_course": hide_course,
        "is_verified": getattr(partner, "email_verified", False),
        "is_premium": getattr(partner, "is_premium", False),
        "is_online": is_user_online_visible_to(student.id, partner, is_mutual_match=True),
        "online_status_text": get_user_online_status_text_for(student.id, partner, is_mutual_match=True),
        # Скрыт до обоюдного согласия!
        "tg_username": partner_tg,
        "can_send_message": can_send_message,
        "message_block_reason": message_block_reason,
    }

    match_dict = {
        "id": str(match.id),
        "match_id": str(match.id),
        "partner": partner_dict,
        "is_tg_unlocked": is_tg_unlocked,
        "my_tg_approved": my_tg_approved,
        "partner_tg_approved": partner_tg_approved,
        "partner_tg_username": partner_tg,
        "can_send_message": can_send_message,
        "message_block_reason": message_block_reason,
    }

    return {
        "status": "ok",
        "match": match_dict,
        "match_id": str(match.id),
        "partner": partner_dict,
        "is_tg_unlocked": is_tg_unlocked,
        "my_tg_approved": my_tg_approved,
        "partner_tg_approved": partner_tg_approved,
        "partner_tg_username": partner_tg,
        "can_send_message": can_send_message,
        "message_block_reason": message_block_reason,
        "messages": messages_data,
        "has_more": more,
    }



@router.post("/api/webapp/matches/{match_id}/messages")
async def webapp_send_message(
    match_id: str,
    payload: ChatSendMessageRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Отправка текстового сообщения во внутренний чат."""
    # H10: Rate limit 2 сообщения в секунду
    await check_webapp_rate_limit(student.id, "chat_msg", limit=2, window_seconds=1.0)

    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="Сообщение не может быть пустым")

    match = None
    match_uuid = None
    try:
        match_uuid = uuid.UUID(match_id)
        match = await get_match_by_id(db, match_uuid)
    except Exception:
        pass

    if not match:
        try:
            partner_user_id = int(match_id)
            cur_mode = student.mode or ModeEnum.dating
            matches = (await db.scalars(select(Match).where(Match.mode == cur_mode, or_(
                and_(Match.user1_id == student.id, Match.user2_id == partner_user_id),
                and_(Match.user2_id == student.id, Match.user1_id == partner_user_id))).limit(2))).all()
            match = matches[0] if len(matches) == 1 else None
            if match:
                match_uuid = match.id
        except Exception:
            pass

    if not match:
        raise HTTPException(status_code=404, detail="Мэтч не найден")
    if student.id not in (match.user1_id, match.user2_id):
        raise HTTPException(status_code=403, detail="Доступ запрещён")

    partner_id = match.user2_id if match.user1_id == student.id else match.user1_id
    if not await contact_allowed(db, student.id, partner_id):
        raise HTTPException(403, 'Чат недоступен')
    partner_privacy = await get_or_create_user_privacy(db, partner_id)
    msg_perm = partner_privacy.message_permission or "matches"
    if msg_perm == "nobody":
        raise HTTPException(status_code=403, detail="Пользователь ограничил входящие сообщения 🔒")
    if msg_perm == "verified_only" and not getattr(student, "email_verified", False):
        raise HTTPException(status_code=403, detail="Сообщения разрешены только верифицированным студентам 🎓")

    from sqlalchemy.exc import IntegrityError
    sender_id = student.id
    key = payload.client_message_id
    if key or payload.reply_to_id:
        extra = await chat_actions.prepare(db, match_uuid, sender_id, payload)
        msg = ChatMessage(match_id=match_uuid, sender_id=sender_id, text=text,
                          msg_type='text', client_message_id=key, **extra)
        try:
            async with db.begin_nested():
                db.add(msg)
                await db.flush()
            await db.commit()
        except IntegrityError:
            if not key:
                raise
            msg = await db.scalar(select(ChatMessage).where(ChatMessage.match_id == match_uuid,
                ChatMessage.sender_id == sender_id, ChatMessage.client_message_id == key))
            if not msg:
                raise
            if msg.text != text or msg.reply_to_id != payload.reply_to_id or msg.msg_type != 'text':
                raise HTTPException(409, 'Идентификатор сообщения уже использован')
            result = _sent_message(msg)
            await chat_actions.decorate(db, msg, result)
            return {'status':'ok','message':result}
    else:
        msg = await create_chat_message(db, match_uuid, student.id, text, msg_type="text")

    # API-C2: Трекинг ежедневного задания "Написать в чат"
    try:
        await track_daily_quest_event(db, student.id, "chat_1")
    except Exception as qe:
        logger.debug(f"Failed to track daily chat quest: {qe}")

    # Транслируем новое сообщение через WebSocket
    msg_data = _sent_message(msg)
    await chat_actions.decorate(db, msg, msg_data)

    await chat_manager.broadcast_to_match(str(match_uuid), {
        "type": "new_message",
        "message": msg_data,
    })

    # Если получатель не держит данный чат открытым в WebApp прямо сейчас — отправляем уведомление через бота
    if not chat_manager.is_user_in_chat(str(match_uuid), partner_id):
        my_name = student.profile.name if (student.profile and student.profile.name) else "Собеседник"
        from web.chat_performance import schedule_notification
        schedule_notification(notify_partner_about_message, partner_id, my_name, text, str(match_uuid))

    return {
        "status": "ok",
        "message": msg_data,
    }


from web.services import academy, chat_actions, chat_media
academy.install(router)
chat_actions.install(router)
chat_media.install(router)


def _sent_message(msg):
    return dict(**_receipt_fields(msg), id=str(msg.id), sender_id=msg.sender_id, text=msg.text,
                msg_type=msg.msg_type, is_read=msg.is_read, created_at=msg.created_at.strftime('%H:%M'),
                date=msg.created_at.strftime('%d.%m.%Y'))


@router.post("/api/webapp/matches/{match_id}/request_telegram")
async def webapp_request_telegram(
    match_id: str,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Пользователь выражает согласие на открытие своего Telegram."""
    try:
        match_uuid = uuid.UUID(match_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Неверный ID матча")

    match = await get_match_by_id(db, match_uuid)
    if not match:
        raise HTTPException(status_code=404, detail="Мэтч не найден")
    if student.id not in (match.user1_id, match.user2_id):
        raise HTTPException(status_code=403, detail="Доступ запрещён")

    partner_id = match.user2_id if match.user1_id == student.id else match.user1_id
    if not await contact_allowed(db, student.id, partner_id):
        raise HTTPException(403, 'Чат недоступен')
    partner = await get_user(db, partner_id)
    if not partner:
        raise HTTPException(status_code=404, detail="Собеседник не найден")

    student_name = student.profile.name if (student.profile and student.profile.name) else "Собеседник"
    partner_name = partner.profile.name if (partner and partner.profile and partner.profile.name) else "Собеседник"

    updated_match, sys_msg = await record_telegram_consent(db, match_uuid, student.id, student_name)
    if not updated_match:
        raise HTTPException(status_code=400, detail="Не удалось обновить статус")

    my_tg_approved = updated_match.user1_tg_approved if updated_match.user1_id == student.id else updated_match.user2_tg_approved
    partner_tg_approved = updated_match.user2_tg_approved if updated_match.user1_id == student.id else updated_match.user1_tg_approved

    response = {
        "status": "ok",
        "is_tg_unlocked": updated_match.is_tg_unlocked,
        "my_tg_approved": my_tg_approved,
        "partner_tg_approved": partner_tg_approved,
        "partner_tg_username": partner.tg_username if updated_match.is_tg_unlocked else None,
    }
    if sys_msg is None:
        return response

    # Транслируем в WebSocket
    await chat_manager.broadcast_to_match(str(match_uuid), {
        "type": "tg_approval_update",
        "user1_id": updated_match.user1_id,
        "user2_id": updated_match.user2_id,
        "is_tg_unlocked": updated_match.is_tg_unlocked,
        "user1_tg_approved": updated_match.user1_tg_approved,
        "user2_tg_approved": updated_match.user2_tg_approved,
        "system_message": {
            "id": str(sys_msg.id),
            "text": sys_msg.text,
            "msg_type": sys_msg.msg_type,
            "created_at": sys_msg.created_at.strftime("%H:%M") if sys_msg.created_at else "",
        }
    })

    if updated_match.is_tg_unlocked:
        # Уведомляем обоих участников через бота о разблокировке Telegram!
        try:
            from aiogram.types import InlineKeyboardMarkup, InlineKeyboardButton
            from bot.utils.multi_bot import send_message_to_user

            # Уведомляем собеседника
            from database.alert_center import immediate
            if student.tg_username and await immediate(db, partner.id, 'messages'):
                clean_my_tg = student.tg_username.lstrip("@").strip()
                kb_partner = InlineKeyboardMarkup(inline_keyboard=[[
                    InlineKeyboardButton(text="💬 Написать в Telegram", url=f"https://t.me/{clean_my_tg}")
                ]])
                await send_message_to_user(
                    partner.id,
                    (
                        f"🎉 <b>Взаимное согласие получено!</b>\n\n"
                        f"Вы с <b>{html.escape(student_name)}</b> открыли контакты в Telegram!\n"
                        f"Telegram: <b>@{html.escape(clean_my_tg)}</b>"
                    ),
                    source_bot_id=getattr(partner, "source_bot_id", None),
                    db=db,
                    reply_markup=kb_partner,
                )

            # Уведомляем инициатора
            if partner.tg_username and await immediate(db, student.id, 'messages'):
                clean_partner_tg = partner.tg_username.lstrip("@").strip()
                kb_me = InlineKeyboardMarkup(inline_keyboard=[[
                    InlineKeyboardButton(text="💬 Написать в Telegram", url=f"https://t.me/{clean_partner_tg}")
                ]])
                await send_message_to_user(
                    student.id,
                    (
                        f"🎉 <b>Взаимное согласие получено!</b>\n\n"
                        f"Вы с <b>{html.escape(partner_name)}</b> открыли контакты в Telegram!\n"
                        f"Telegram: <b>@{html.escape(clean_partner_tg)}</b>"
                    ),
                    source_bot_id=getattr(student, "source_bot_id", None),
                    db=db,
                    reply_markup=kb_me,
                )
        except Exception as e:
            logger.warning(f"Failed to send unlock bot notifications: {e}")
    return response


@router.post("/api/webapp/matches/{match_id}/unmatch")
async def webapp_unmatch(
    match_id: str,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Удаление мэтча и закрытие диалога."""
    try:
        match_uuid = uuid.UUID(match_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Неверный ID матча")

    ok = await delete_match_by_id(db, match_uuid, student.id)
    if not ok:
        raise HTTPException(status_code=400, detail="Не удалось удалить мэтч")

    await chat_manager.broadcast_to_match(str(match_uuid), {
        "type": "unmatched",
    })

    return {"status": "ok"}


@router.post("/api/webapp/matches/{match_id}/report")
async def webapp_report_from_chat(
    match_id: str,
    payload: ChatReportRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Отправка жалобы модераторам из чата с последующим удалением пары."""
    try:
        match_uuid = uuid.UUID(match_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Неверный ID матча")

    match = await get_match_by_id(db, match_uuid)
    if not match:
        raise HTTPException(status_code=404, detail="Мэтч не найден")
    if student.id not in (match.user1_id, match.user2_id):
        raise HTTPException(status_code=403, detail="Доступ запрещён")

    partner_id = match.user2_id if match.user1_id == student.id else match.user1_id

    # Фиксируем жалобу (без краша на повторной жалобе — API-H5)
    report_reason = f"[Чат {match_id}] {payload.reason}"
    if payload.details:
        report_reason += f": {payload.details}"

    from sqlalchemy.exc import IntegrityError
    existing_rep = await db.scalar(
        select(Report)
        .where(and_(Report.reporter_id == student.id, Report.reported_id == partner_id))
        .limit(1)
    )
    if existing_rep:
        existing_rep.reason = report_reason[:500]
        existing_rep.status = ReportStatus.pending
        await db.commit()
    else:
        try:
            async with db.begin_nested():
                db.add(
                    Report(
                        id=uuid.uuid4(),
                        reporter_id=student.id,
                        reported_id=partner_id,
                        reason=report_reason[:500],
                        status=ReportStatus.pending,
                    )
                )
                await db.flush()
            await db.commit()
        except IntegrityError:
            await db.rollback()

    # Удаляем мэтч
    await delete_match_by_id(db, match_uuid, student.id)
    await chat_manager.broadcast_to_match(str(match_uuid), {
        "type": "unmatched",
    })

    return {"status": "ok"}


@router.websocket("/api/webapp/ws/chat/{match_id}")
async def websocket_chat_endpoint(websocket: WebSocket, match_id: str):
    """WebSocket для real-time обмена сообщениями и статусами диалога."""
    # C9: Защита от Cross-Site WebSocket Hijacking (CSWSH)
    origin = websocket.headers.get("origin")
    if origin:
        from urllib.parse import urlparse
        parsed = urlparse(origin)
        origin_host = (parsed.hostname or "").lower()
        is_dev = (
            getattr(settings, "DEBUG", False)
            or os.getenv("DEBUG", "false").lower() == "true"
            or os.getenv("TESTING") == "true"
            or str(settings.DATABASE_URL).startswith("sqlite")
        )
        domain_host = urlparse(settings.DOMAIN).hostname if settings.DOMAIN else "stud-match.ru"
        allowed_hosts = {
            "stud-match.ru", "www.stud-match.ru", "landing.stud-match.ru",
            "web.telegram.org", "t.me",
        }
        if domain_host:
            allowed_hosts.add(domain_host.lower())
        if is_dev:
            allowed_hosts.update({"localhost", "127.0.0.1", "0.0.0.0"})

        is_allowed = (
            origin_host in allowed_hosts
            or origin_host.endswith(".stud-match.ru")
            or origin_host.endswith(".telegram.org")
        )
        if not is_allowed:
            logger.warning(f"[SECURITY] CSWSH rejected: WebSocket from unauthorized origin: {origin!r}")
            await websocket.close(code=1008)
            return

    token = websocket.query_params.get("token")
    if not token:
        token = websocket.cookies.get("student_token")
    if not token:
        await websocket.close(code=1008)
        return

    try:
        payload = jwt.decode(token, SECRET, algorithms=[ALGORITHM])
        user_id = int(payload.get("user_id"))
    except Exception:
        await websocket.close(code=1008)
        return

    try:
        match_uuid = uuid.UUID(match_id)
    except Exception:
        await websocket.close(code=1003)
        return

    async with AsyncSessionLocal() as db:
        ws_user = await get_user(db, user_id)
        if not ws_user or not ws_user.is_active or ws_user.deactivated:
            await websocket.close(code=1008)
            return
        try:
            websocket.mini_session_id = await mini_sessions.require_session(db, payload)
        except HTTPException:
            await websocket.close(code=1008)
            return
        match = await get_match_by_id(db, match_uuid)
        if not match or user_id not in (match.user1_id, match.user2_id):
            await websocket.close(code=1008)
            return

        peer = match.user2_id if match.user1_id == user_id else match.user1_id
        if not await contact_allowed(db, user_id, peer) or not await contact_allowed(db, peer, user_id):
            await websocket.close(code=1008)
            return
    match_id = str(match_uuid)
    await chat_manager.connect(websocket, match_id, user_id)
    # Оповещаем собеседника в этой комнате о входе в сеть
    await chat_manager.broadcast_to_match(match_id, {
        "type": "user_online",
        "user_id": user_id,
    })
    try:
        while True:
            data = await websocket.receive_json()
            if not await mini_sessions.socket_active(websocket, AsyncSessionLocal):
                return
            if not isinstance(data, dict):
                continue
            event_type = data.get('type')
            async with AsyncSessionLocal() as db:
                if not await _chat_allowed(db, match_uuid, user_id, peer):
                    await websocket.close(code=1008)
                    return
                if event_type in ('read', 'delivered'):
                    ids = await chat_events.receipt(db, match_uuid, peer, event_type, data.get('message_ids'))
                    if not ids:
                        continue
            if event_type == 'ping':
                await websocket.send_json({'type': 'pong'})
            elif event_type == 'typing':
                await chat_manager.broadcast_to_match(match_id, {'type': 'typing', 'user_id': user_id})
            elif event_type in ('read', 'delivered'):
                await chat_manager.broadcast_to_match(match_id, {
                    'type': event_type, 'reader_id': user_id, 'message_ids': ids,
                })
    except (WebSocketDisconnect, Exception):
        pass
    finally:
        chat_manager.disconnect(websocket, match_id, user_id)
        if not chat_manager.is_user_in_chat(match_id, user_id):
            await chat_manager.broadcast_to_match(match_id, {
                "type": "user_offline",
                "user_id": user_id,
            })


# ─── API: Входящие симпатии (Incoming Likes) ─────────────────
class UnlockLikeRequest(BaseModel):
    target_user_id: int


@router.get("/api/webapp/incoming_likes")
async def webapp_incoming_likes(
    mode: Optional[str] = None,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """
    Входящие лайки (для Премиум пользователей — полный список, для обычных — тизер с заблюренными карточками и возможностью разблокировки за зачёты).
    """
    filter_mode = None
    if mode and mode.lower() in [m.value for m in ModeEnum]:
        filter_mode = ModeEnum(mode.lower())

    count = await get_incoming_likes_count(db, student.id, mode=filter_mode)
    is_prem = bool(student.is_premium)
    unlocked_ids = await get_unlocked_like_target_ids(db, student.id)

    raw_likes = await get_incoming_likes(db, student.id, limit=60, mode=filter_mode)
    likes_list = []
    superlikes_count = 0

    for lk in raw_likes:
        c = lk.from_user
        if not c:
            continue
        p = c.profile
        first_p = await _public_photo(db, p)

        is_super = lk.action == SwipeAction.superlike
        if is_super:
            superlikes_count += 1

        is_unlocked = is_prem or (c.id in unlocked_ids)
        # BUG-08 FIX: Надежное серверное маскирование для пользователей без разблокировки/Premium
        masked_name = (p.name if (p and p.name) else "Студент") if is_unlocked else "Студент"
        masked_uni = (c.university.short_name if c.university else (c.university.name if c.university else "")) if is_unlocked else "Вуз скрыт 🎓"
        masked_photo = (resolve_photo_url(first_p) or DEFAULT_FALLBACK_AVATAR) if is_unlocked else "/static/webapp/assets/default_avatar.jpg"

        likes_list.append({
            "user_id": c.id,
            "name": masked_name,
            "age": p.age if (p and is_unlocked) else None,
            "year": p.year if (p and is_unlocked) else None,
            "university": masked_uni,
            "major": p.major if (p and is_unlocked) else None,
            "faculty": getattr(p, "faculty", None) if is_unlocked else None,
            "is_verified": bool(c.is_verified) if is_unlocked else False,
            "is_premium": bool(c.is_premium) if is_unlocked else False,
            "photo_url": masked_photo,
            "is_superlike": is_super,
            "comment": lk.comment if is_unlocked else (lk.comment[:12] + "..." if lk.comment else None),
            "has_comment": bool(lk.comment),
            "mode": lk.mode.value if hasattr(lk.mode, "value") else str(lk.mode or "dating"),
            "created_at": lk.created_at.isoformat() if lk.created_at else None,
            "is_unlocked": is_unlocked,
        })

    return {
        "status": "ok",
        "is_premium": is_prem,
        "credits_balance": getattr(student, "credits_balance", 0) or 0,
        "count": count,
        "superlikes_count": superlikes_count,
        "likes": likes_list,
    }


@router.post("/api/webapp/incoming_likes/unlock")
async def webapp_incoming_likes_unlock(
    payload: UnlockLikeRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """
    Разблокировка конкретной входящей симпатии за 50 зачётов (с блокировкой и проверкой реального лайка).
    """
    await check_webapp_rate_limit(student.id, "like_unlock", limit=2, window_seconds=2.0)

    target_id = payload.target_user_id
    if target_id == student.id:
        raise HTTPException(status_code=400, detail="Нельзя разблокировать самого себя")

    # Проверяем, что реальный входящий лайк от target_id к student.id существует (API-H4)
    incoming_exists = await db.scalar(
        select(Swipe.id)
        .where(
            and_(
                Swipe.from_user_id == target_id,
                Swipe.to_user_id == student.id,
                Swipe.action.in_([SwipeAction.like, SwipeAction.superlike]),
            )
        )
        .limit(1)
    )
    if not incoming_exists:
        raise HTTPException(status_code=404, detail="Входящая симпатия не найдена")

    # Атомарная блокировка пользователя для защиты от двойного списания (API-H4)
    locked_user = (
        await db.execute(select(User).where(User.id == student.id).with_for_update())
    ).scalar_one_or_none()
    if not locked_user or not locked_user.is_active:
        raise HTTPException(status_code=403, detail="Аккаунт недоступен")

    if bool(locked_user.is_premium):
        return {
            "status": "ok",
            "is_unlocked": True,
            "message": "У вас активен Премиум!",
            "credits_balance": locked_user.credits_balance or 0,
            "target_user_id": target_id,
        }

    unlocked_ids = await get_unlocked_like_target_ids(db, student.id)
    if target_id in unlocked_ids:
        return {
            "status": "ok",
            "is_unlocked": True,
            "message": "Уже разблокировано",
            "credits_balance": locked_user.credits_balance or 0,
            "target_user_id": target_id,
        }

    COST = 50
    ok, new_balance = await spend_user_credits(
        db,
        user_id=student.id,
        amount=COST,
        tx_type="like_unlock",
        description="Разблокировка входящей симпатии",
        reference_id=str(target_id),
        auto_commit=False,
    )
    if not ok:
        await db.rollback()
        raise HTTPException(
            status_code=400,
            detail=f"Недостаточно зачётов (требуется {COST} 🎓, у вас {new_balance})"
        )

    await db.commit()
    return {
        "status": "ok",
        "is_unlocked": True,
        "credits_balance": new_balance,
        "target_user_id": target_id,
    }


CURATED_DEMO_STORIES = [
    {
        "user_id": 999101,
        "name": "Полина",
        "full_name": "Полина Васильева",
        "avatar_url": "/static/webapp/assets/avatar_story_default.svg",
        "is_premium": True,
        "is_verified": True,
        "equipped_frame": "frame_gold",
        "equipped_frame_title": "Золотая рамка",
        "university": "НИУ ВШЭ",
        "faculty": "Медиакоммуникации",
        "age": 20,
        "bio": "Учусь на 3 курсе ВШЭ, обожаю дизайн, выставки и хороший спешелти кофе ☕✨",
    },
    {
        "user_id": 999102,
        "name": "Артем",
        "full_name": "Артем Смирнов",
        "avatar_url": "/static/webapp/assets/avatar_story_variant2.svg",
        "is_premium": False,
        "is_verified": True,
        "equipped_frame": "frame_headman",
        "equipped_frame_title": "Староста",
        "university": "МГТУ им. Баумана",
        "faculty": "Информатика и системы управления",
        "age": 21,
        "bio": "Бауманка, пишу код на Python и Go. В свободное время катаюсь на сноуборде 🏂",
    },
    {
        "user_id": 999103,
        "name": "София",
        "full_name": "София Морозова",
        "avatar_url": "/static/webapp/assets/mascot_avatar.jpg",
        "is_premium": True,
        "is_verified": False,
        "equipped_frame": "frame_fire",
        "equipped_frame_title": "Огонь",
        "university": "МГУ им. Ломоносова",
        "faculty": "Журналистика",
        "age": 19,
        "bio": "Журфак МГУ! Пишу статьи, слушаю инди-рок и изучаю французский 🇫🇷",
    },
    {
        "user_id": 999104,
        "name": "Даниил",
        "full_name": "Даниил Ковалев",
        "avatar_url": "/static/webapp/assets/default_avatar.jpg",
        "is_premium": True,
        "is_verified": True,
        "equipped_frame": "frame_neon",
        "equipped_frame_title": "Неон",
        "university": "МФТИ",
        "faculty": "ФПМИ",
        "age": 22,
        "bio": "Физтех. ML и нейросети, люблю сложные задачи и ночные хакатоны 💻🚀",
    },
    {
        "user_id": 999105,
        "name": "Алиса",
        "full_name": "Алиса Романова",
        "avatar_url": "/static/webapp/assets/avatar_story_default.svg",
        "is_premium": False,
        "is_verified": True,
        "equipped_frame": None,
        "equipped_frame_title": None,
        "university": "РАНХиГС",
        "faculty": "Дизайн и медиа",
        "age": 20,
        "bio": "UX/UI дизайнер и фотограф. Люблю плёночные снимки и прогулки по центру 📷",
    },
    {
        "user_id": 999106,
        "name": "Марк",
        "full_name": "Марк Волков",
        "avatar_url": "/static/webapp/assets/avatar_story_variant2.svg",
        "is_premium": True,
        "is_verified": False,
        "equipped_frame": "frame_gold",
        "equipped_frame_title": "Золотая рамка",
        "university": "СПбГУ",
        "faculty": "Экономический факультет",
        "age": 21,
        "bio": "Финансы и стартапы, люблю теннис и путешествия по городам России 🎾",
    },
    {
        "user_id": 999107,
        "name": "Виктория",
        "full_name": "Виктория Лебедева",
        "avatar_url": "/static/webapp/assets/mascot_avatar.jpg",
        "is_premium": True,
        "is_verified": True,
        "equipped_frame": "frame_fire",
        "equipped_frame_title": "Огонь",
        "university": "МГИМО",
        "faculty": "Международные отношения",
        "age": 20,
        "bio": "Изучаю дипломатию, свободно говорю на английском и испанском 🌍✨",
    },
    {
        "user_id": 999108,
        "name": "Илья",
        "full_name": "Илья Кузнецов",
        "avatar_url": "/static/webapp/assets/default_avatar.jpg",
        "is_premium": False,
        "is_verified": True,
        "equipped_frame": "frame_headman",
        "equipped_frame_title": "Староста",
        "university": "ИТМО",
        "faculty": "Прикладная математика",
        "age": 22,
        "bio": "ИТМО, занимаюсь алгоритмами и олимпиадами. Играю на гитаре 🎸",
    },
    {
        "user_id": 999109,
        "name": "Екатерина",
        "full_name": "Екатерина Попова",
        "avatar_url": "/static/webapp/assets/avatar_story_default.svg",
        "is_premium": True,
        "is_verified": False,
        "equipped_frame": "frame_neon",
        "equipped_frame_title": "Неон",
        "university": "РУДН",
        "faculty": "Филологический факультет",
        "age": 19,
        "bio": "Лингвист, обожаю книги, театр и вкусные бранчи с друзьями 🥐🎭",
    },
    {
        "user_id": 999110,
        "name": "Максим",
        "full_name": "Максим Соколов",
        "avatar_url": "/static/webapp/assets/avatar_story_variant2.svg",
        "is_premium": True,
        "is_verified": True,
        "equipped_frame": "frame_gold",
        "equipped_frame_title": "Золотая рамка",
        "university": "МИФИ",
        "faculty": "Ядерная физика и технологии",
        "age": 21,
        "bio": "МИФИ, исследую квантовую физику. Люблю настолки и бег 🏃‍♂️",
    },
]
CURATED_DEMO_PROFILES_MAP = {d["user_id"]: d for d in CURATED_DEMO_STORIES}


# ─── API: Истории (Stories / Топ пользователей с Премиумом) ─────
@router.get("/api/webapp/stories")
async def webapp_stories(
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """
    Возвращает список пользователей для верхней ленты Stories:
    1. Находит реальных пользователей с активным премиумом (premium_until > now или супер-админов).
    2. Если их меньше 10, дополняет профилями с активным бустом и высоким рейтингом.
    3. Первым элементом возвращает профиль текущего пользователя.
    """
    now = datetime.now(timezone.utc)

    # 1. В Stories попадают пользователи с активным Премиумом
    stmt_prem = (
        select(User)
        .options(selectinload(User.profile), selectinload(User.university))
        .join(Profile, Profile.user_id == User.id)
        .where(
            and_(
                User.id != student.id,
                User.is_active.is_(True), available_to(student.id),
                Profile.is_visible.is_(True),
                visibility.permitted('dating'),
                Profile.is_complete.is_(True),
                User.premium_until.isnot(None),
                User.premium_until > now,
            )
        )
        .order_by(desc(User.premium_until), desc(User.created_at))
        .limit(30)
    )
    res_prem = await db.execute(stmt_prem)
    all_candidates = list(res_prem.scalars().all())

    # 2. Если премиум-пользователей меньше 15, дополняем активными студентами с анкетами
    if len(all_candidates) < 15:
        existing_ids = {u.id for u in all_candidates} | {student.id}
        stmt_fallback = (
            select(User)
            .options(selectinload(User.profile), selectinload(User.university))
            .join(Profile, Profile.user_id == User.id)
            .where(
                and_(
                    User.id.notin_(existing_ids),
                    User.is_active.is_(True), available_to(student.id),
                    Profile.is_visible.is_(True),
                    visibility.permitted('dating'),
                    Profile.is_complete.is_(True),
                )
            )
            .order_by(desc(User.last_active_at), desc(User.created_at))
            .limit(15 - len(all_candidates))
        )
        res_fallback = await db.execute(stmt_fallback)
        all_candidates.extend(res_fallback.scalars().all())

    stories = []
    for u in all_candidates:
        p = u.profile
        if not p:
            continue
        p_name = p.name or "Студент"
        first_name = p_name.split()[0] if p_name else "Студент"

        first_photo = await _public_photo(db, p)
        avatar_url = resolve_photo_url(first_photo) or DEFAULT_FALLBACK_AVATAR

        univ = (u.university.short_name or u.university.name) if u.university else (p.major or "")

        stories.append({
            "user_id": u.id,
            "name": first_name,
            "full_name": p_name,
            "avatar_url": avatar_url,
            "is_premium": bool(u.is_premium),
            "is_verified": bool(u.is_verified),
            "equipped_frame": getattr(u, "equipped_frame", None),
            "equipped_frame_title": get_frame_title(getattr(u, "equipped_frame", None)),
            "university": univ,
        })

    # 3. Если реальных анкет в БД меньше 10 (локальная разработка, новый сервер),
    # дополняем красивыми студенческими профилями для полноценной бесконечной ленты
    if len(stories) < 10:
        existing_ids = {s["user_id"] for s in stories}
        for demo in CURATED_DEMO_STORIES:
            if len(stories) >= 12:
                break
            if demo["user_id"] not in existing_ids:
                stories.append({
                    "user_id": demo["user_id"],
                    "name": demo["name"],
                    "full_name": demo["full_name"],
                    "avatar_url": demo["avatar_url"],
                    "is_premium": demo["is_premium"],
                    "is_verified": demo["is_verified"],
                    "equipped_frame": demo["equipped_frame"],
                    "equipped_frame_title": demo["equipped_frame_title"],
                    "university": demo["university"],
                })
                existing_ids.add(demo["user_id"])

    # Данные для своей истории
    my_p = await get_profile(db, student.id)
    my_photos = list(my_p.photos) if (my_p and my_p.photos) else ([my_p.avatar_file_id] if (my_p and my_p.avatar_file_id) else [])
    my_avatar = resolve_photo_url(my_photos[0] if my_photos else None) or DEFAULT_FALLBACK_AVATAR

    return {
        "status": "ok",
        "my_story": {
            "user_id": student.id,
            "name": "Моя анкета",
            "avatar_url": my_avatar,
            "is_premium": bool(student.is_premium),
            "equipped_frame": getattr(student, "equipped_frame", None),
            "equipped_frame_title": get_frame_title(getattr(student, "equipped_frame", None)),
        },
        "stories": stories
    }


# ─── API: Профиль текущего студента ──────────────────────────
@router.get("/api/webapp/profile/preview/{audience}")
async def audience_preview(
    audience: Literal["student", "matched", "employer", "founder"],
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Owner-only projections, without running a feed or assuming a viewer identity."""
    from database.models import ScoutConsent
    from database.project_rank import ROLE, labels
    from services.vacancy_matching import extract_candidate_skills, serialize_candidate_card

    def preview(note, **fields):
        card = {k: v for k, v in fields.items() if v not in (None, '', [])}
        return JSONResponse({'status': 'ok', 'card': card, 'note': note},
                            headers={'Cache-Control': 'private, no-store'})

    uid = student.id
    user = await db.scalar(select(User).where(User.id == uid).options(
        selectinload(User.profile), selectinload(User.privacy), selectinload(User.university)))
    if not user or not user.is_active or not user.profile:
        return preview('Анкета недоступна.')
    p, privacy = user.profile, user.privacy
    channel = {'student': 'dating', 'employer': 'employers', 'founder': 'projects'}
    if audience != 'matched' and (not p.is_visible or not await visibility.allowed(db, uid, channel[audience])):
        return preview('Анкета недоступна для нового поиска. Проверьте видимость и паузу.')

    if audience == 'founder':
        consent = await db.get(ScoutConsent, uid)
        roles = labels(p.project_role, ROLE) | labels((p.project_preferences or {}).get('roles'), ROLE)
        if user.is_fake or not p.is_complete or not consent or not consent.token or not roles:
            return preview('Анкета недоступна в поиске участников. Нужны заполненная анкета, роль и согласие на приглашения.')
        return preview('В поиске видна только подходящая роль. Совместимость зависит от проекта. '
                       'Карьера и портфолио передаются отдельно по согласию в конкретном отклике.',
                       roles=sorted(roles))

    if audience == 'employer':
        if not p.career_is_complete or (privacy and not privacy.allow_employer_access):
            return preview('Анкета недоступна в подборе. Проверьте карьерную анкету и доступ работодателей.')
        skills = await extract_candidate_skills(db, [p])
        hr = serialize_candidate_card(user, p, privacy, skills[uid])
        keys = ('name', 'age', 'year', 'major', 'university', 'career_goal', 'career_work_format',
                'skills', 'career_portfolio_url', 'rating_score', 'photos')
        return preview('Карточка подбора до мэтча. Показ зависит от вакансии. Доступ к резюме проверяется отдельно.',
                       **{k: hr[k] for k in keys})

    if audience == 'student' and not p.is_complete:
        return preview('Анкета недоступна в знакомствах. Завершите заполнение.')
    hidden = set(privacy.private_photos or []) if privacy else set()
    photos = [resolve_photo_url(pid) for pid in (p.photos or [p.avatar_file_id])
              if pid and str(pid).strip() not in hidden]
    tags = await db.scalars(select(InterestTag.name).where(InterestTag.id.in_(p.interest_ids or [])))
    note = ('После взаимного мэтча доступны и закрытые фото. Здесь только открытые. '
            'Telegram — только после взаимного открытия контактов.' if audience == 'matched' else
            'Карточка в знакомствах. Показ зависит от фильтров другого студента.')
    return preview(note, name=p.name, major=p.major, goal=p.goal, custom_interests=p.custom_interests,
                   tags=list(tags), university=user.university.short_name if user.university else None,
                   age=None if privacy and privacy.hide_age else p.age,
                   year=None if privacy and privacy.hide_course else p.year,
                   rating_score=round(p.rating_score or 0, 1), photos=list(filter(None, photos)))


@router.get("/api/webapp/profile")
async def webapp_profile(
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Данные текущего профиля для вкладки Profile."""
    from database import teams
    p = student.profile
    photos = list(p.photos) if (p and p.photos) else ([p.avatar_file_id] if (p and p.avatar_file_id) else [])
    photo_urls = [resolve_photo_url(pid) for pid in photos if resolve_photo_url(pid)]
    if not photo_urls:
        photo_urls = [DEFAULT_FALLBACK_AVATAR]

    career_avatar_url = resolve_photo_url(p.career_avatar_file_id) if (p and p.career_avatar_file_id) else None

    tags = []
    tag_ids = p.interest_ids if (p and p.interest_ids) else []
    if isinstance(tag_ids, str):
        try:
            tag_ids = json.loads(tag_ids)
        except Exception:
            tag_ids = []
    if tag_ids:
        tag_res = await db.execute(select(InterestTag).where(InterestTag.id.in_(tag_ids)))
        for t in tag_res.scalars().all():
            tags.append({"id": t.id, "name": t.name, "emoji": t.emoji})

    is_superadmin = (student.id == settings.SUPERADMIN_ID or student.id in settings.admin_ids)
    if is_superadmin:
        student.email_verified = True
        student.superlike_balance = max(student.superlike_balance or 0, 9999)
        await db.commit()

    from bot.utils.dynamic_settings import get_system_setting
    mm_val = await get_system_setting("maintenance_mode", "false")
    is_maintenance = mm_val.lower() in ("true", "1", "yes", "on")
    default_msg = "Некоторые функции могут быть временно недоступны на время обновления. Спасибо за понимание! ❤️"
    maintenance_message = await get_system_setting("maintenance_message", default_msg)
    if not maintenance_message or not maintenance_message.strip():
        maintenance_message = default_msg

    privacy = await get_or_create_user_privacy(db, student.id)
    priv_photos_set = set(privacy.private_photos or [])

    raw_photos = []
    for idx, pid in enumerate(photos):
        u_url = resolve_photo_url(pid)
        if not u_url:
            continue
        raw_photos.append({
            "id": str(pid),
            "url": u_url,
            "is_main": (idx == 0 and str(pid).strip() not in priv_photos_set),
            "is_private": bool(str(pid).strip() in priv_photos_set),
        })

    rewind_res = await db.execute(
        select(UserInventoryItem.quantity).where(
            and_(UserInventoryItem.user_id == student.id, UserInventoryItem.item_code == "rewind")
        )
    )
    rewind_count = rewind_res.scalar_one_or_none() or 0
    hr_profiles = await get_hr_profiles_for_user(db, student.id)

    return {
        "status": "ok",
        "maintenance": {
            "is_active": is_maintenance,
            "message": maintenance_message,
        },
        "user": {
            "id": student.id,
            "username": student.tg_username,
            "is_verified": student.is_verified,
            "verification_pending": not student.is_verified and bool(await db.scalar(
                select(StudentProof.id).where(StudentProof.user_id == student.id))),
            "is_premium": student.is_premium,
            "superlike_balance": student.superlike_balance,
            "mode": student.mode.value if student.mode else "dating",
            "is_complete": bool(p and p.is_complete),
            "signup_photo_url": await _signup_photo_url(db, p),
            "name": p.name if p else "",
            "age": p.age if p else None,
            "year": p.year if p else None,
            "major": p.major if p else "",
            **_campus_fields(student),
            "goal": p.goal if p else "",
            "custom_interests": p.custom_interests if p else "",
            "tags": tags,
            "interest_ids": (
                json.loads(p.interest_ids) if (p and isinstance(p.interest_ids, str)) else (list(p.interest_ids) if (p and p.interest_ids) else [])
            ),
            "gender": p.gender if p else None,
            "target_gender": p.target_gender if p else "all",
            "photos": photo_urls,
            "raw_photos": raw_photos,
            "career_avatar_url": career_avatar_url,
            "career_projects": await teams.career_projects(db, student.id),
            "career_goal": p.career_goal if p else "",
            "career_custom_skills": p.career_custom_skills if p else "",
            "career_work_format": p.career_work_format if p else "",
            "career_portfolio_url": p.career_portfolio_url if p else "",
            "career_is_complete": p.career_is_complete if p else False,
            "has_career_resume": bool(p and p.career_resume_url),
            "career_resume_filename": p.career_resume_filename if (p and p.career_resume_url) else None,
            "career_resume_url": f"/api/vacancies/resume/{student.id}" if (p and p.career_resume_url) else None,
            "project_preferences": (p.project_preferences or {}) if p else {},
            "project_role": p.project_role if p else "",
            "project_skills": p.project_skills if p else "",
            "project_bio": p.project_bio if p else "",
            "project_is_complete": p.project_is_complete if p else False,
            "rating_score": round(p.rating_score or 0.0, 1) if p else 0.0,
            "is_superadmin": is_superadmin,
            "credits_balance": student.credits_balance or 0,
            "streak_days": student.streak_days or 0,
            "equipped_frame": student.equipped_frame,
            "equipped_frame_title": get_frame_title(student.equipped_frame),
            "rewind_count": rewind_count,
            "hr_profiles": hr_profiles,
            "privacy": {
                "online_visibility": privacy.online_visibility or "all",
                "message_permission": privacy.message_permission or "matches",
                "allow_employer_access": bool(privacy.allow_employer_access),
                "hide_age": bool(privacy.hide_age),
                "hide_course": bool(privacy.hide_course),
                "hide_email": bool(privacy.hide_email),
                "private_photos": privacy.private_photos or [],
            },
        }
    }


# ─── API: Редактирование профиля студента ───────────────────
def sanitize_portfolio_url(url: Optional[str]) -> Optional[str]:
    """
    Валидирует и нормализует URL портфолио/резюме для защиты от Stored XSS (javascript: и т.д.).
    Разрешает только протоколы http:// и https://.
    Автоматически добавляет https://, если передан чистый домен.
    """
    if not url:
        return None
    cleaned = str(url).strip()
    if not cleaned:
        return None
    lower = cleaned.lower()
    # Защита от опасных псевдо-протоколов
    if lower.startswith(("javascript:", "data:", "vbscript:", "file:", "blob:")):
        raise HTTPException(
            status_code=400,
            detail="Недопустимый формат ссылки. Разрешены только протоколы http:// и https://",
        )
    if lower.startswith("http://") or lower.startswith("https://"):
        return cleaned[:500]
    if "." in cleaned and not cleaned.startswith("/"):
        return f"https://{cleaned}"[:500]
    raise HTTPException(
        status_code=400,
        detail="Некорректная ссылка на портфолио. Ссылка должна начинаться с https://",
    )


def _apply_career_fields(p, data):
    for key, limit in (("career_goal", 2000), ("career_custom_skills", 500),
                       ("career_work_format", 100), ("career_portfolio_url", 500)):
        if key in data.model_fields_set:
            setattr(p, key, (getattr(data, key) or "").strip()[:limit] or None)


def _apply_project_fields(p, data):
    if data.project_bio is not None:
        p.project_bio = data.project_bio.strip()[:2000]
    if data.project_preferences is not None:
        p.project_preferences = data.project_preferences.stored()
    if data.project_role is not None:
        p.project_role = canonical(data.project_role, ROLES)[:100]
    if data.project_skills is not None:
        items = [s for s in data.project_skills.split(',') if s.strip()]
        p.project_skills = ', '.join(unique(items, SKILLS))[:1000]


from services.profile_editor import locked_profile, matches_original, refresh_readiness, valid_age


class SectionUpdate(BaseModel):
    expected: Optional[dict] = None


async def _edit_student_fields(db, student, body):
    fields = body.model_fields_set - {"expected"}
    if body.expected is not None and set(body.expected) != fields:
        raise HTTPException(400, "Проверьте исходные значения полей.")
    p = await locked_profile(db, student.id)
    locked = None
    if "university_id" in fields:
        locked = await db.scalar(select(User).where(User.id == student.id).with_for_update()
                                 .execution_options(populate_existing=True))
        if not locked or not locked.is_active:
            raise HTTPException(403, "Аккаунт недоступен.")
    if not matches_original(p, body.expected or {}, locked.university_id if locked else None):
        raise HTTPException(409, "Анкета изменилась. Откройте её заново и повторите правку.")
    if locked:
        locked.university = await _checked_school(db, body.university_id, locked)
    for key in fields - {"university_id"}:
        if getattr(body, key) is None:
            if key in {"name", "age", "year"}:
                raise HTTPException(400, "Имя, возраст и курс не могут быть пустыми.")
            setattr(p, key, None)
    return p


class ProfileUpdateRequest(SectionUpdate):
    university_id: Optional[StrictInt] = None
    name: Optional[str] = None
    age: Optional[int] = None
    year: Optional[int] = None
    major: Optional[str] = None
    goal: Optional[str] = None
    custom_interests: Optional[str] = None
    interest_ids: Optional[List[int]] = None
    gender: Optional[str] = None
    target_gender: Optional[str] = None
    career_goal: Optional[str] = None
    career_custom_skills: Optional[str] = None
    career_work_format: Optional[str] = None
    career_portfolio_url: Optional[str] = None
    project_preferences: Optional[ProjectPreferences] = None
    project_role: Optional[str] = None
    project_skills: Optional[str] = None
    project_bio: Optional[str] = None

    @field_validator("career_portfolio_url")
    @classmethod
    def validate_career_portfolio_url(cls, v: Optional[str]) -> Optional[str]:
        return sanitize_portfolio_url(v)


@router.get("/api/webapp/tags")
async def webapp_get_tags(
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Список всех доступных тегов интересов."""
    res = await db.execute(select(InterestTag).order_by(InterestTag.id))
    tags = [{"id": t.id, "name": t.name, "emoji": t.emoji} for t in res.scalars().all()]
    return {"status": "ok", "tags": tags}


@router.post("/api/webapp/profile")
@router.put("/api/webapp/profile")
async def webapp_update_profile(
    body: ProfileUpdateRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Обновление личных данных анкеты студента из миниаппа."""
    p = await _edit_student_fields(db, student, body)

    if body.name is not None:
        clean_name = body.name.strip()
        if not clean_name:
            raise HTTPException(status_code=400, detail="Имя не может быть пустым")
        if len(clean_name) > 100:
            raise HTTPException(status_code=400, detail="Имя слишком длинное (макс. 100 символов)")
        p.name = clean_name

    if body.age is not None:
        if not valid_age(body.age):
            raise HTTPException(status_code=400, detail="Возраст должен быть от 18 до 60 лет")
        p.age = body.age

    if body.year is not None:
        if body.year < 1 or body.year > 6:
            raise HTTPException(status_code=400, detail="Курс должен быть от 1 до 6")
        p.year = body.year

    if body.major is not None:
        p.major = clean_major(body.major)[:200]

    if body.goal is not None:
        p.goal = body.goal.strip()[:2000]

    if body.custom_interests is not None:
        p.custom_interests = body.custom_interests.strip()[:500]

    if body.gender is not None:
        if body.gender in ("male", "female"):
            p.gender = body.gender

    if body.target_gender is not None:
        if body.target_gender in ("male", "female", "all"):
            p.target_gender = body.target_gender

    if body.interest_ids is not None:
        if body.interest_ids:
            res_tags = await db.execute(select(InterestTag.id).where(InterestTag.id.in_(body.interest_ids)))
            p.interest_ids = list(res_tags.scalars().all())
        else:
            p.interest_ids = []

    _apply_career_fields(p, body)
    _apply_project_fields(p, body)
    refresh_readiness(p, body.model_fields_set)
    if not await _public_photo(db, p):
        p.is_complete = False
    await db.commit()
    await db.refresh(p)

    raw_interest_ids = p.interest_ids
    if isinstance(raw_interest_ids, str):
        try:
            raw_interest_ids = json.loads(raw_interest_ids)
        except Exception:
            raw_interest_ids = []
    elif not isinstance(raw_interest_ids, list):
        raw_interest_ids = list(raw_interest_ids) if raw_interest_ids else []

    return {
        "status": "ok",
        "message": "Анкета успешно сохранена",
        "profile": {
            "name": p.name,
            "age": p.age,
            "year": p.year,
            "major": p.major,
            "goal": p.goal,
            "custom_interests": p.custom_interests,
            "interest_ids": raw_interest_ids,
            "gender": p.gender,
            "target_gender": p.target_gender,
            "career_goal": p.career_goal,
            "career_custom_skills": p.career_custom_skills,
            "career_work_format": p.career_work_format,
            "career_portfolio_url": p.career_portfolio_url,
            "career_is_complete": p.career_is_complete,
            "project_role": p.project_role,
            "project_skills": p.project_skills,
            "project_bio": p.project_bio,
            "project_preferences": p.project_preferences or {},
            "project_is_complete": p.project_is_complete,
            "is_complete": p.is_complete,
        }
    }



# ─── API: Загрузка и удаление фото профиля ──────────────────
class PhotoDeleteRequest(BaseModel):
    index: Optional[StrictInt] = None
    photo_url: Optional[str] = None


def _photo_index(photos, payload):
    if not photos:
        raise HTTPException(404, 'Фотография не найдена')
    url = payload.photo_url
    for i, pid in enumerate(photos):
        if url and (payload.index is None or payload.index == i) and url in (pid, resolve_photo_url(pid)):
            return i
    raise HTTPException(409, "Фото изменилось. Обнови галерею.")

_gallery_locks: WeakValueDictionary[int, asyncio.Lock] = WeakValueDictionary()


@asynccontextmanager
async def _edit_gallery(db: AsyncSession, user_id: int):
    # Анкета в student загружена до ожидания блокировки и может быть устаревшей.
    # FOR UPDATE сериализует воркеры PostgreSQL, локальная блокировка — запросы SQLite.
    lock = _gallery_locks.setdefault(user_id, asyncio.Lock())
    async with lock:
        profile = await db.scalar(
            select(Profile).where(Profile.user_id == user_id)
            .with_for_update().execution_options(populate_existing=True)
        )
        if profile is None:
            raise HTTPException(status_code=404, detail="Профиль не найден")
        photos = [pid for pid in (profile.photos or [profile.avatar_file_id]) if pid]
        privacy = await db.scalar(select(UserPrivacy).where(UserPrivacy.user_id == user_id)
                                  .with_for_update().execution_options(populate_existing=True))
        hidden = set(privacy.private_photos or []) if privacy else set()
        yield photos, hidden
        if profile.career_avatar_file_id in hidden and profile.career_avatar_file_id not in photos:
            profile.career_avatar_file_id = None
        if privacy:
            privacy.private_photos = list(dict.fromkeys(pid for pid in photos if pid in hidden))
        primary = next((pid for pid in photos if pid not in hidden), None)
        if primary:
            photos.insert(0, photos.pop(photos.index(primary)))
        else:
            profile.is_visible = profile.is_complete = False
        profile.photos = photos
        profile.avatar_file_id = primary
        if primary and not profile.is_complete:
            refresh_readiness(profile, {'photos'})
        await db.commit()


@router.post("/api/webapp/signup")
async def webapp_signup(
    name: str = Form(...), age: int = Form(..., ge=18, le=60),
    year: int = Form(..., ge=1, le=6), major: str = Form(...),
    university_id: Optional[int] = Form(None, ge=1, le=2147483647),
    clear_university: bool = Form(False),
    preference: str = Form(...), consent: bool = Form(...),
    photo: Optional[UploadFile] = File(None),
    student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db),
):
    """Первая анкета: согласие, фотография и видимость сохраняются вместе, без чата."""
    from bot.services.signup import PREFERENCES
    from web.utils import uploads

    name, major = name.strip(), clean_major(major)
    choice = PREFERENCES.get(f"signup:{preference}")
    if not consent:
        raise HTTPException(400, "Подтверди совершеннолетие и согласие на обработку данных.")
    if not 2 <= len(name) <= 50 or name == "Студент":
        raise HTTPException(400, "Укажи своё имя длиной от 2 до 50 символов.")
    if not 2 <= len(major) <= 100 or not choice:
        raise HTTPException(400, "Проверь направление учёбы и настройки знакомств.")
    _, gender, target = choice
    visible = preference != "private"
    uid = student.id
    lock = _gallery_locks.setdefault(uid, asyncio.Lock())
    async with lock:
        # У нового аккаунта строки профиля ещё нет. Блокируем и сам аккаунт.
        owner = await db.scalar(select(User).where(User.id == uid).with_for_update()
                                .execution_options(populate_existing=True))
        if not owner or not owner.is_active:
            raise HTTPException(403, "Аккаунт недоступен.")
        profile = await db.scalar(select(Profile).where(Profile.user_id == uid).with_for_update()
                                  .execution_options(populate_existing=True))
        if profile and profile.is_complete:
            raise HTTPException(409, "Анкета уже заполнена. Обнови профиль.")
        if clear_university:
            owner.university = await _checked_school(db, None, owner)
        elif university_id is not None:
            owner.university = await _checked_school(db, university_id, owner)
        if profile is None:
            profile = Profile(user_id=uid)
        gallery = [pid for pid in (profile.photos or [profile.avatar_file_id]) if pid]
        hidden = await _hidden_ids(db, uid)
        primary = next((pid for pid in gallery if pid not in hidden), None)
        if primary:
            gallery.insert(0, gallery.pop(gallery.index(primary)))
        if not primary and not photo:
            raise HTTPException(400, "Добавь фотографию для анкеты.")
        if photo and len(gallery) >= 6:
            raise HTTPException(400, "В галерее уже шесть фото. Оставь текущее фото или удали лишнее в профиле.")
        uploaded = None
        try:
            if photo:
                uploaded = await uploads.save_avatar_upload(photo)
                if not uploaded:
                    raise HTTPException(400, "Не удалось сохранить фото. Выбери JPG, PNG или WebP до 10 МБ.")
                gallery.insert(0, uploaded)
            profile.name, profile.age, profile.year, profile.major = name, age, year, major
            profile.gender, profile.target_gender = gender, target
            profile.photos, profile.avatar_file_id = gallery, gallery[0]
            profile.is_visible, profile.is_complete = visible, True
            db.add(profile)
            if not owner.consent_given:
                owner.consent_given = True
                owner.consent_at = datetime.now(timezone.utc)
            from services.invites import complete_signup
            await complete_signup(db, uid)
            from services.academy_core import milestones, RELEASE
            await milestones(db, uid, 'mini', ('signup_complete',''), ('new', RELEASE))
            await db.commit()
        except Exception:
            await db.rollback()
            if uploaded:
                try:
                    os.remove(os.path.join(uploads.UPLOAD_DIR, os.path.basename(uploaded)))
                except OSError:
                    logger.warning("Не удалось удалить несохранённое фото анкеты", exc_info=True)
            raise
    return {"status": "ok", "is_complete": True, "is_visible": visible}


@router.post("/api/webapp/profile/photos")
async def webapp_upload_profile_photo(
    photo: UploadFile = File(...),
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Загрузка новой фотографии в галерею профиля студента (максимум 6 фото)."""
    async with _edit_gallery(db, student.id) as (current_photos, hidden):
        if len(current_photos) >= 6:
            raise HTTPException(status_code=400, detail="Достигнут лимит: максимум 6 фотографий в профиле")

        from web.utils.uploads import save_avatar_upload
        photo_url = await save_avatar_upload(photo, sanitize=True)
        if not photo_url:
            raise HTTPException(status_code=400, detail="Неверный формат или размер файла (поддерживаются JPG, PNG, WEBP до 10MB)")

        current_photos.append(photo_url)

    resolved_photos = [url for pid in current_photos if (url := resolve_photo_url(pid))]
    return {
        "status": "ok",
        "photos": resolved_photos,
        "photo_url": resolve_photo_url(photo_url),
    }


class GallerySnapshot(BaseModel):
    photos: list[str]
    private: list[StrictBool]

    def check(self, photos, hidden):
        if (self.photos != list(map(resolve_photo_url, photos)) or
                self.private != [pid in hidden for pid in photos]):
            raise HTTPException(409, "Галерея изменилась. Обнови профиль.")


class GalleryOrder(GallerySnapshot):
    order: list[StrictInt]


@router.post("/api/webapp/profile/photos/reorder")
async def reorder_gallery(payload: GalleryOrder, student: User = Depends(get_current_student),
                          db: AsyncSession = Depends(get_db)):
    async with _edit_gallery(db, student.id) as (photos, hidden):
        payload.check(photos, hidden)
        if sorted(payload.order) != list(range(len(photos))):
            raise HTTPException(409, "Неверный порядок фотографий")
        photos[:] = [photos[i] for i in payload.order]
        if any(pid not in hidden for pid in photos) and photos[0] in hidden:
            raise HTTPException(409, "Скрытое фото нельзя сделать главным перестановкой")
    return {"status": "ok", "photos": list(map(resolve_photo_url, photos))}


@router.post("/api/webapp/profile/photos/replace")
async def replace_gallery_photo(snapshot: str = Form(...), index: int = Form(...),
                                photo: UploadFile = File(...), student: User = Depends(get_current_student),
                                db: AsyncSession = Depends(get_db)):
    from web.utils import uploads
    try:
        expected = GallerySnapshot.model_validate_json(snapshot)
    except ValueError:
        raise HTTPException(400, "Неверные данные галереи")
    uploaded = None
    try:
        async with _edit_gallery(db, student.id) as (photos, hidden):
            expected.check(photos, hidden)
            if not 0 <= index < len(photos):
                raise HTTPException(409, "Фотография не найдена")
            uploaded = await uploads.save_avatar_upload(photo, sanitize=True)
            if not uploaded:
                raise HTTPException(400, "Выбери JPG, PNG или WebP до 10 МБ и 25 Мп")
            if photos[index] in hidden:
                hidden.add(uploaded)
            photos[index] = uploaded
    except Exception:
        if uploaded:
            try:
                os.remove(os.path.join(uploads.UPLOAD_DIR, os.path.basename(uploaded)))
            except OSError:
                logger.warning("Не удалось удалить несохранённое фото", exc_info=True)
        raise
    return {"status": "ok", "photos": list(map(resolve_photo_url, photos))}


@router.delete("/api/webapp/profile/photos")
async def webapp_delete_profile_photo(
    payload: PhotoDeleteRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Удаление фотографии из профиля студента."""
    async with _edit_gallery(db, student.id) as (current_photos, hidden):
        current_photos.pop(_photo_index(current_photos, payload))

    resolved_photos = [url for pid in current_photos if (url := resolve_photo_url(pid))]
    return {
        "status": "ok",
        "photos": resolved_photos,
        "no_public_photo": not any(pid not in hidden for pid in current_photos),
    }


class PhotoSetPrimaryRequest(BaseModel):
    index: StrictInt
    photo_url: Optional[str] = None
    confirm_public: StrictBool = False


@router.post("/api/webapp/profile/photos/set-primary")
async def webapp_set_primary_photo(
    payload: PhotoSetPrimaryRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Сделать выбранную фотографию главной в профиле (переместить на 0 позицию)."""
    async with _edit_gallery(db, student.id) as (current_photos, hidden):
        index = _photo_index(current_photos, payload)
        target_photo = current_photos.pop(index)
        if target_photo in hidden and not payload.confirm_public:
            raise HTTPException(409, "Подтверди, что это фото будет видно всем.")
        hidden.discard(target_photo)
        current_photos.insert(0, target_photo)

    resolved_photos = [url for pid in current_photos if (url := resolve_photo_url(pid))]
    return {
        "status": "ok",
        "photos": resolved_photos,
    }


# ─── API: Настройки приватности профиля ──────────────────────
@router.get('/api/webapp/visibility')
async def get_visibility(student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    return await visibility.settings(db, student.id)


@router.post('/api/webapp/visibility')
async def set_visibility(payload: visibility.Change, student: User = Depends(get_current_student),
                         db: AsyncSession = Depends(get_db)):
    try:
        return await visibility.settings(db, student.id, payload)
    except visibility.NotReady as exc:
        raise HTTPException(409, str(exc)) from exc


class PrivacyUpdateRequest(BaseModel):
    online_visibility: Optional[str] = None
    message_permission: Optional[str] = None
    allow_employer_access: Optional[bool] = None
    hide_age: Optional[bool] = None
    hide_course: Optional[bool] = None
    hide_email: Optional[bool] = None


class PhotoToggleRequest(BaseModel):
    photo_id: str
    expected_private: StrictBool = False

@router.get("/api/webapp/privacy")
async def webapp_get_privacy(
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Получить текущие настройки приватности профиля."""
    privacy = await get_or_create_user_privacy(db, student.id)
    p = student.profile if "profile" in student.__dict__ else None
    if p is None:
        u_full = await get_user(db, student.id)
        p = u_full.profile if u_full else None
    photos = list(p.photos) if (p and p.photos) else ([p.avatar_file_id] if (p and p.avatar_file_id) else [])
    photos = [x for x in photos if x]
    priv_photos_set = set(privacy.private_photos or [])

    photos_meta = []
    for idx, pid in enumerate(photos):
        url = resolve_photo_url(pid)
        if not url:
            continue
        photos_meta.append({
            "id": str(pid),
            "url": url,
            "is_main": (idx == 0 and str(pid).strip() not in priv_photos_set),
            "is_private": bool(str(pid).strip() in priv_photos_set),
        })

    return {
        "status": "ok",
        "privacy": {
            "online_visibility": privacy.online_visibility or "all",
            "message_permission": privacy.message_permission or "matches",
            "allow_employer_access": bool(privacy.allow_employer_access),
            "hide_age": bool(privacy.hide_age),
            "hide_course": bool(privacy.hide_course),
            "hide_email": bool(privacy.hide_email),
            "private_photos": privacy.private_photos or [],
        },
        "photos": photos_meta,
    }


@router.post("/api/webapp/privacy")
async def webapp_update_privacy(
    payload: PrivacyUpdateRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Обновить настройки приватности профиля."""
    update_data = {}
    if payload.online_visibility in ("all", "matches", "nobody"):
        update_data["online_visibility"] = payload.online_visibility
    if payload.message_permission in ("matches", "verified_only", "nobody"):
        update_data["message_permission"] = payload.message_permission
    if payload.allow_employer_access is not None:
        update_data["allow_employer_access"] = payload.allow_employer_access
    if payload.hide_age is not None:
        update_data["hide_age"] = payload.hide_age
    if payload.hide_course is not None:
        update_data["hide_course"] = payload.hide_course
    if payload.hide_email is not None:
        update_data["hide_email"] = payload.hide_email

    privacy = await update_user_privacy(db, student.id, **update_data)
    return {
        "status": "ok",
        "message": "Настройки приватности успешно сохранены",
        "privacy": {
            "online_visibility": privacy.online_visibility or "all",
            "message_permission": privacy.message_permission or "matches",
            "allow_employer_access": bool(privacy.allow_employer_access),
            "hide_age": bool(privacy.hide_age),
            "hide_course": bool(privacy.hide_course),
            "hide_email": bool(privacy.hide_email),
            "private_photos": privacy.private_photos or [],
        },
    }


@router.post("/api/webapp/privacy/photo-toggle")
async def webapp_toggle_photo_privacy(
    payload: PhotoToggleRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Переключить приватность конкретного дополнительного фото."""
    clean_id = payload.photo_id.strip()
    if not clean_id:
        raise HTTPException(status_code=400, detail="Не указан ID фото")

    try:
        privacy, is_now_private = await toggle_photo_privacy(
            db, student.id, clean_id, expected_private=payload.expected_private)
    except ValueError as exc:
        raise HTTPException(400 if str(exc).startswith("Главное фото") else 409, str(exc)) from None
    return {
        "status": "ok",
        "photo_id": clean_id,
        "is_private": is_now_private,
        "private_photos": privacy.private_photos or [],
    }


# ─── API: Переключение режима (Знакомства / Карьера) ─────────
class ToggleModeRequest(BaseModel):
    mode: str  # dating или career


@router.post("/api/webapp/profile/mode")
async def webapp_toggle_mode(
    payload: ToggleModeRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    if payload.mode == "career":
        new_mode = ModeEnum.career
    elif payload.mode == "projects":
        new_mode = ModeEnum.projects
    else:
        new_mode = ModeEnum.dating
    student.mode = new_mode
    await db.commit()
    return {"status": "ok", "mode": new_mode.value}


# ─── API: Отправка рейтинга из суперлайков ────────────────────
class SendRatingRequest(BaseModel):
    target_user_id: int


@router.post("/api/webapp/profile/send_rating")
async def webapp_send_rating(
    payload: SendRatingRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """
    Отправить 1 балл рейтинга из имеющихся суперлайков студента другому пользователю.
    Списывает 1 суперлайк у student, прибавляет +1.0 к Profile.rating_score получателя
    и отправляет ему уведомление в Telegram.
    """
    if payload.target_user_id == student.id:
        raise HTTPException(status_code=400, detail="Нельзя отправить рейтинг самому себе")

    result = await transfer_superlike_rating(db, student.id, payload.target_user_id)
    if not result.get("success"):
        error = result.get("error")
        if error == "insufficient_balance":
            raise HTTPException(status_code=400, detail="Недостаточно суперлайков на балансе")
        elif error == "target_not_found":
            raise HTTPException(status_code=404, detail="Пользователь не найден")
        elif error == "self_transfer_forbidden":
            raise HTTPException(status_code=400, detail="Нельзя отправить рейтинг самому себе")
        else:
            raise HTTPException(status_code=400, detail="Не удалось отправить рейтинг")

    # Отправляем уведомление получателю в Telegram
    try:
        from bot.utils.multi_bot import send_message_to_user
        sender_name = html.escape(result.get("sender_name") or "Студент")
        from database.alert_center import immediate
        if await immediate(db, payload.target_user_id, 'gifts'):
            await send_message_to_user(
                payload.target_user_id,
                f"⭐ <b>{sender_name}</b> отправил(а) тебе суперлайк (+1 к рейтингу)!",
                db=db,
            )
    except Exception as e:
        logger.warning(f"Failed to notify recipient of superlike rating gift: {e}")

    return {
        "status": "ok",
        "new_target_rating": result.get("new_target_rating"),
        "remaining_superlikes": result.get("remaining_superlikes"),
        "target_name": result.get("target_name"),
    }


# ─── API: StudMatch Career Networking ───────────────────────
class CareerProfileUpdateRequest(SectionUpdate):
    career_goal: Optional[str] = None
    career_custom_skills: Optional[str] = None
    career_portfolio_url: Optional[str] = None
    career_work_format: Optional[str] = None
    career_avatar_file_id: Optional[str] = None

    @field_validator("career_portfolio_url")
    @classmethod
    def validate_career_portfolio_url(cls, v: Optional[str]) -> Optional[str]:
        return sanitize_portfolio_url(v)


@router.post("/api/webapp/profile/career")
async def webapp_update_career_profile(
    payload: CareerProfileUpdateRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    p = await _edit_student_fields(db, student, payload)
    _apply_career_fields(p, payload)
    if payload.career_avatar_file_id is not None:
        p.career_avatar_file_id = payload.career_avatar_file_id.strip() if payload.career_avatar_file_id else None

    refresh_readiness(p, {"career_is_complete"})
    await db.commit()
    await db.refresh(p)

    return {
        "status": "ok",
        "message": "Карьерный профиль StudMatch обновлен!",
        "profile": {
            "career_goal": p.career_goal,
            "career_custom_skills": p.career_custom_skills,
            "career_portfolio_url": p.career_portfolio_url,
            "career_work_format": p.career_work_format,
            "career_avatar_file_id": p.career_avatar_file_id,
            "career_avatar_url": resolve_photo_url(p.career_avatar_file_id) if p.career_avatar_file_id else None,
            "career_is_complete": p.career_is_complete,
            "has_career_resume": bool(p.career_resume_url),
            "career_resume_filename": p.career_resume_filename if p.career_resume_url else None,
            "career_resume_url": f"/api/vacancies/resume/{student.id}" if p.career_resume_url else None,
        },
    }


PRIVATE_RESUME_DIR = os.path.abspath("uploads/resumes")


@router.post("/api/webapp/profile/career/resume")
async def webapp_upload_career_resume(
    file: UploadFile = File(...),
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Загрузка PDF-резюме студента (до 10 МБ, проверка magic bytes %PDF-, MinIO + приватный fallback)."""
    await check_webapp_rate_limit(student.id, "upload_resume", limit=5, window_seconds=60.0)

    raw_name = (file.filename or "resume.pdf").strip()
    base_name = os.path.basename(raw_name) or "resume.pdf"
    ext = base_name.rsplit(".", 1)[-1].lower() if "." in base_name else ""
    if ext != "pdf":
        raise HTTPException(status_code=400, detail="Допускаются только файлы формата PDF (.pdf)")

    max_resume_bytes = 10 * 1024 * 1024
    chunks = []
    total_size = 0
    while True:
        chunk = await file.read(64 * 1024)
        if not chunk:
            break
        total_size += len(chunk)
        if total_size > max_resume_bytes:
            raise HTTPException(status_code=400, detail="Максимальный размер PDF-резюме — 10 МБ")
        chunks.append(chunk)

    if total_size == 0:
        raise HTTPException(status_code=400, detail="Файл резюме пуст")

    file_bytes = b"".join(chunks)
    if file_bytes[:5] != b"%PDF-":
        raise HTTPException(status_code=400, detail="Содержимое файла не является корректным PDF")

    stored_ref: Optional[str] = None
    try:
        from bot.utils.minio_client import upload_document

        stored_ref = await upload_document(file_bytes, base_name, student.id)
    except Exception as exc:
        logger.warning(f"MinIO resume upload fallback to private local storage: {exc}")
        os.makedirs(PRIVATE_RESUME_DIR, exist_ok=True)
        fname = f"{student.id}_{uuid.uuid4().hex[:8]}.pdf"
        local_path = os.path.join(PRIVATE_RESUME_DIR, fname)
        async with aiofiles.open(local_path, "wb") as f_out:
            await f_out.write(file_bytes)
        stored_ref = f"local_resume:{fname}"

    p = await get_or_create_profile(db, student.id)
    old_ref = p.career_resume_url
    p.career_resume_url = stored_ref
    p.career_resume_filename = base_name[:255]
    p.career_resume_uploaded_at = datetime.now(timezone.utc)
    await db.commit()
    await db.refresh(p)

    # Удаляем старый локальный файл при перезаписи (best-effort)
    if old_ref and old_ref.startswith("local_resume:"):
        old_fname = os.path.basename(old_ref.split("local_resume:", 1)[1])
        old_path = os.path.abspath(os.path.join(PRIVATE_RESUME_DIR, old_fname))
        if old_path.startswith(PRIVATE_RESUME_DIR + os.sep) and os.path.exists(old_path):
            try:
                os.remove(old_path)
            except Exception:
                pass

    return {
        "status": "ok",
        "has_career_resume": True,
        "career_resume_filename": p.career_resume_filename,
        "career_resume_url": f"/api/vacancies/resume/{student.id}",
    }


@router.delete("/api/webapp/profile/career/resume")
async def webapp_delete_career_resume(
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Удаление загруженного PDF-резюме студента."""
    p = await get_profile(db, student.id)
    if p:
        old_ref = p.career_resume_url
        p.career_resume_url = None
        p.career_resume_filename = None
        p.career_resume_uploaded_at = None
        await db.commit()
        if old_ref and old_ref.startswith("local_resume:"):
            old_fname = os.path.basename(old_ref.split("local_resume:", 1)[1])
            old_path = os.path.abspath(os.path.join(PRIVATE_RESUME_DIR, old_fname))
            if old_path.startswith(PRIVATE_RESUME_DIR + os.sep) and os.path.exists(old_path):
                try:
                    os.remove(old_path)
                except Exception:
                    pass
    return {"status": "ok", "has_career_resume": False}


@router.get("/api/webapp/career/feed")
async def webapp_career_feed(
    q: Optional[str] = None,
    category: Optional[str] = "all",
    work_format: Optional[str] = "all",
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """
    Профессиональная лента нетворкинга StudMatch:
    Возвращает карточки специалистов/студентов с навыками, целями и портфолио.
    """
    # H10: Rate limit 1 запрос в секунду на ленту
    await check_webapp_rate_limit(student.id, "feed", limit=1, window_seconds=1.0)

    query = (
        select(User)
        .options(selectinload(User.profile), selectinload(User.university), selectinload(User.privacy))
        .join(Profile, Profile.user_id == User.id)
        .where(
            and_(
                User.id != student.id,
                User.is_active.is_(True), available_to(student.id),
                Profile.is_visible.is_(True),
                visibility.permitted('career'),
                or_(
                    Profile.career_is_complete.is_(True),
                    Profile.career_custom_skills.isnot(None),
                    Profile.career_goal.isnot(None),
                    Profile.is_complete.is_(True),
                ),
            )
        )
    )

    # В каталоге и свайпах действует одна и та же аудитория поиска людей.
    if student.profile:
        query = query.where(*await education_filters(db, student.profile))

    # 1. Текстовый поиск по q (имя, вуз, навыки, цель)
    if q and q.strip():
        q_clean = q.strip()
        # Для каталога важны все подходящие вузы, а не только первая страница подсказок.
        schools = await search_universities(db, q_clean, limit=None)
        query = query.where(
            or_(
                Profile.name.ilike(f"%{q_clean}%"),
                Profile.career_custom_skills.ilike(f"%{q_clean}%"),
                Profile.career_goal.ilike(f"%{q_clean}%"),
                User.university_id.in_([school.id for school in schools]),
            )
        )

    # 2. Фильтрация по категориям
    category_keywords = {
        "it": ["python", "java", "c++", "c#", "frontend", "backend", "fullstack", "react", "vue", "docker", "devops", "sql", "код", "разраб", "web dev", "web-dev", "flutter", "ios", "android", "разработ"],
        "design": ["дизайн", "design", "ux", "ui", "figma", "иллюстра", "3d", "blender", "photoshop", "графич", "моушн"],
        "marketing": ["маркетинг", "marketing", "smm", "target", "реклама", "pr", "контент", "копирайт", "трафик", "seo", "бренд"],
        "management": ["менеджмент", "management", "pm", "управлен", "продакт", "проджект", "лидер", "бизнес", "sales", "продаж"],
        "data": ["data", "данн", "аналит", "ml", "ai", "machine learning", "datascience", "sql", "pandas", "bi", "нейросет"],
    }

    if category and category.lower() in category_keywords:
        kw_list = category_keywords[category.lower()]
        conds = [
            or_(
                Profile.career_custom_skills.ilike(f"%{kw}%"),
                Profile.career_goal.ilike(f"%{kw}%"),
                Profile.major.ilike(f"%{kw}%"),
            )
            for kw in kw_list
        ]
        query = query.where(or_(*conds))

    # 3. Фильтрация по формату работы
    if work_format and work_format != "all":
        query = query.where(Profile.career_work_format.ilike(f"%{work_format}%"))

    # Сортировка: сначала активный премиум, затем активный буст, затем рейтинг (API-M2)
    now = datetime.now(timezone.utc)
    is_prem_expr = case(
        (and_(User.premium_until.is_not(None), User.premium_until > now), 1),
        else_=0,
    )
    is_boost_expr = case(
        (and_(User.boost_until.is_not(None), User.boost_until > now), 1),
        else_=0,
    )
    query = query.order_by(
        is_prem_expr.desc(),
        is_boost_expr.desc(),
        Profile.rating_score.desc().nullslast(),
        User.created_at.desc(),
    ).limit(35)

    res = await db.execute(query)
    candidates = list(res.scalars().all())

    cand_ids = [c.id for c in candidates]
    connected_ids = set()
    unlocked_ids = set()
    pending_ids = set()

    if cand_ids:
        # Взаимные мэтчи (уже подключены)
        m_stmt = select(Match).where(
            or_(
                and_(Match.user1_id == student.id, Match.user2_id.in_(cand_ids)),
                and_(Match.user2_id == student.id, Match.user1_id.in_(cand_ids)),
            )
        )
        m_res = await db.execute(m_stmt)
        for m in m_res.scalars().all():
            other_id = m.user2_id if m.user1_id == student.id else m.user1_id
            connected_ids.add(other_id)
            if m.is_tg_unlocked:
                unlocked_ids.add(other_id)

        # Отправленные свайпы / запросы
        s_stmt = select(Swipe.to_user_id).where(
            and_(
                Swipe.from_user_id == student.id,
                Swipe.to_user_id.in_(cand_ids),
                Swipe.action.in_([SwipeAction.like, SwipeAction.superlike]),
            )
        )
        s_res = await db.execute(s_stmt)
        for sid in s_res.scalars().all():
            if sid not in connected_ids:
                pending_ids.add(sid)

    cards = []
    for u in candidates:
        p = u.profile
        if not p:
            continue

        if p.career_avatar_file_id:
            photos = [p.career_avatar_file_id]
        else:
            photos = list(p.photos) if p.photos else ([p.avatar_file_id] if p.avatar_file_id else [])

        hidden = await _hidden_ids(db, p.user_id)
        photo_urls = [url for pid in photos if pid not in hidden and (url := resolve_photo_url(pid))]
        if not photo_urls:
            photo_urls = [DEFAULT_FALLBACK_AVATAR]

        # Парсим навыки
        skills = []
        if p.career_custom_skills:
            for s in p.career_custom_skills.replace(";", ",").split(","):
                s_clean = s.strip()
                if s_clean and len(s_clean) < 30:
                    skills.append(s_clean)
        elif p.career_skills:
            skills = [f"Навык #{sid}" for sid in list(p.career_skills)[:6]]

        # Если явных карьерных навыков нет — берем интересы
        if not skills and p.interest_ids:
            tag_res = await db.execute(select(InterestTag.name).where(InterestTag.id.in_(p.interest_ids[:5])))
            skills = list(tag_res.scalars().all())

        is_connected = u.id in connected_ids
        is_pending = u.id in pending_ids

        u_priv = u.privacy if (u and "privacy" in u.__dict__) else None
        if not u_priv and u:
            u_priv = await get_or_create_user_privacy(db, u.id)
        hide_age = getattr(u_priv, "hide_age", False)
        hide_course = getattr(u_priv, "hide_course", False)

        cards.append({
            "user_id": u.id,
            "name": p.name or "Студент",
            "age": None if hide_age else p.age,
            "year": None if hide_course else p.year,
            "hide_age": hide_age,
            "hide_course": hide_course,
            "major": p.major or "",
            "university": (u.university.short_name or u.university.name) if u.university else "",
            "photos": photo_urls,
            "avatar_url": photo_urls[0],
            "career_goal": p.career_goal or "Открыт к вакансиям и стажировкам в компаниях 💼",
            "career_skills": skills[:8],
            "career_work_format": p.career_work_format or "Удалённо / Офис",
            "career_portfolio_url": p.career_portfolio_url,
            "rating_score": round(p.rating_score or 0.0, 1),
            "is_verified": bool(u.is_verified),
            "is_premium": bool(u.is_premium),
            "is_connected": is_connected,
            "is_pending": is_pending,
            "tg_username": u.tg_username if (u.id in unlocked_ids) else None,
        })

    return {
        "status": "ok",
        "count": len(cards),
        "candidates": cards,
    }


# ─── API: Проекты и стартапы (Желтая лента «Проекты») ───
from database import project_lifecycle as life


class TeamAction(BaseModel):
    model_config = {"extra": "forbid", "str_strip_whitespace": True}
    action: str
    target: Optional[StrictInt] = Field(None, gt=0)
    role: Optional[str] = Field(None, min_length=1, max_length=100)
    openings: Optional[dict[str, StrictInt]] = Field(None, max_length=40)
    chat: Optional[str] = Field(None, max_length=300)
    enabled: Optional[StrictBool] = None

    @model_validator(mode="after")
    def validate_intent(self):
        required = {
            "leave": set(), "complete": set(), "remove": {"target"},
            "promote": {"target"}, "demote": {"target"}, "role": {"target", "role"},
            "openings": {"openings"}, "chat": {"chat"}, "portfolio": {"enabled"},
        }.get(self.action)
        if required is None or self.model_fields_set != required | {"action"} or any(
            getattr(self, field) is None for field in required
        ):
            raise ValueError("Проверьте параметры действия с командой")
        for role, count in (self.openings or {}).items():
            if not role.strip() or len(role) > 100 or not 1 <= count <= 10000:
                raise ValueError("Проверьте название роли и количество мест")
        return self


@router.get("/api/webapp/teams")
async def webapp_teams(student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database import teams
    rows = await teams.list_teams(db, student.id)
    ids = {m["id"] for row in rows for m in row["members"]}
    avatars = {}
    if ids:
        query = (select(Profile.user_id, Profile.photos, Profile.avatar_file_id, UserPrivacy.private_photos)
                 .join(User, User.id == Profile.user_id)
                 .outerjoin(UserPrivacy, UserPrivacy.user_id == Profile.user_id)
                 .where(Profile.user_id.in_(ids), User.is_active.is_(True), available_to(student.id)))
        for uid, photos, avatar, hidden in await db.execute(query):
            first = (photos or [avatar])[0]
            if first and str(first) not in {str(item) for item in hidden or []}:
                avatars[uid] = resolve_photo_url(first)
    for row in rows:
        for member in row["members"]:
            member["avatar_url"] = avatars.get(member["id"])
    return {"status": "ok", "teams": rows}


@router.post("/api/webapp/projects/{project_id}/team")
async def webapp_manage_team(project_id: uuid.UUID, payload: TeamAction,
                             student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database import teams
    await check_webapp_rate_limit(student.id, "team_action", limit=15, window_seconds=10.0)
    try:
        await teams.change(db, student.id, project_id, payload.action,
                           **payload.model_dump(exclude={"action"}, exclude_none=True))
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    return {"status": "ok"}


class ProjectAction(BaseModel):
    action: str
    reason: str = Field('',max_length=500)


@router.post('/api/webapp/projects/{project_id}/action')
async def project_action(project_id: uuid.UUID, payload: ProjectAction, student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    await check_webapp_rate_limit(student.id,'project_action',limit=10,window_seconds=60.0)
    try:
        status = await life.act(db,student.id,project_id,payload.action,payload.reason)
    except ValueError as exc:
        raise HTTPException(409,str(exc)) from None
    return {'status':'ok','lifecycle':status}


class ProjectCreateRequest(BaseModel):
    draft: StrictBool = False
    details: Optional[ProjectDetails] = None

    @model_validator(mode='after')
    def validate_positions(self):
        if self.details and self.details.openings:
            if not set(self.details.openings).issubset(self.required_roles or []):
                raise ValueError('Укажите роли для всех свободных мест')
        return self

    title: str
    pitch: str
    description: str
    stage: Optional[str] = "idea"
    required_roles: Optional[Union[List[str], str]] = []
    conditions: Optional[str] = None
    demo_url: Optional[str] = None
    pitchdeck_url: Optional[str] = None
    cover_url: Optional[str] = None

    @field_validator("required_roles", mode="before")
    @classmethod
    def parse_required_roles(cls, v):
        items = v.split(',') if isinstance(v, str) else v or []
        if not isinstance(items, list) or not all(isinstance(role, str) for role in items):
            raise ValueError('Некорректный список ролей')
        return unique([role for role in items if role.strip()], ROLES)

    @field_validator("cover_url", "conditions", mode="before")
    @classmethod
    def clean_empty_strings(cls, v):
        if isinstance(v, str) and not v.strip():
            return None
        return v

    @field_validator("demo_url", "pitchdeck_url", mode="before")
    @classmethod
    def validate_project_links(cls, v):
        if not v or not isinstance(v, str) or not v.strip():
            return None
        v = v.strip()
        lower = v.lower()
        if lower.startswith(("javascript:", "data:", "vbscript:", "file:", "blob:")):
            raise HTTPException(status_code=400, detail="Недопустимый формат ссылки (разрешены только http:// и https://)")
        # Разрешаем внутренние загруженные презентации/файлы проектов (API-H6)
        if v.startswith("/api/webapp/project-materials/"):
            life.check_link(v)
            return v
        if v.startswith("/static/uploads/projects/") and ".." not in v and not any(ch.isspace() for ch in v):
            return v[:500]
        if not (lower.startswith("http://") or lower.startswith("https://")):
            v = f"https://{v}"
        return v[:500]


class ProjectSwipeRequest(BaseModel):
    project_id: str
    action: str
    comment: Optional[str] = Field(None, max_length=1000)
    role: Optional[str] = Field(None, max_length=100)
    share_career: StrictBool = False
    share_portfolio: StrictBool = False


class ApplicationDecision(BaseModel):
    status: str = Field(pattern='^(viewed|shortlisted|accepted|rejected|invited|joined|withdrawn)$')


class FounderCandidateSwipeRequest(BaseModel):
    candidate_id: Optional[int] = None
    candidate_user_id: Optional[int] = None
    action: str  # "like", "skip"


class ProjectProfileUpdateRequest(SectionUpdate):
    project_preferences: Optional[ProjectPreferences] = None
    project_role: Optional[str] = None
    project_skills: Optional[str] = None
    project_bio: Optional[str] = None


@router.get("/api/webapp/projects/directory")
async def project_directory(student: User = Depends(get_current_student)):
    return {"status": "ok", **DIRECTORY}


@router.get("/api/webapp/projects/feed")
async def webapp_projects_feed(
    q: Optional[str] = None,
    stage: Optional[str] = "all",
    role: Optional[str] = "all",
    catalog: bool = False,
    cursor: Optional[str] = None,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
    filters: Optional[str] = None,
    collection: Optional[str] = None,
    shared: Optional[str] = None,
):
    """
    Лента студенческих проектов и стартапов:
    Возвращает карточки проектов для свайп-колоды и каталога с фильтрацией.
    При catalog=True возвращаются все проекты (включая свои и те, на которые уже был свайп).
    """
    # H10: Rate limit 1 запрос в секунду на ленту
    await check_webapp_rate_limit(student.id, "feed", limit=1, window_seconds=1.0)

    before = None
    if cursor is not None:
        try:
            stamp, pid, *tail = cursor.split('|')
            if len(tail)>2 or (tail and tail[0] not in ('0','1')):
                raise ValueError
            before = datetime.fromisoformat(stamp), uuid.UUID(pid), int(tail[0]) if tail else 0
            if len(tail)==2:
                before += (int(tail[1]),)
            if not before[0].tzinfo and db.get_bind().dialect.name != 'sqlite':
                raise ValueError
        except ValueError:
            raise HTTPException(422, 'Некорректный курсор') from None
    options = {}
    if catalog and filters:
        from database.project_rank import Catalog
        try:
            if len(filters)>6000:
                raise ValueError
            options=Catalog.model_validate_json(filters).model_dump(exclude_defaults=True)
        except ValueError:
            raise HTTPException(422,'Проверьте параметры поиска') from None
    if shared:
        from database import project_links as links
        if not catalog or filters or collection:
            raise HTTPException(422, 'Откройте ссылку отдельно')
        link = await links.resolve(db, shared)
        if not link:
            raise HTTPException(404, 'Ссылка недоступна или набор завершён')
        options = links.filters(link.target)
    if collection:
        from database.project_links import LISTS
        if not catalog or collection not in LISTS or filters:
            raise HTTPException(422, 'Подборка недоступна')
        options = dict(LISTS[collection][1])
    exclude_swiped = not catalog
    exclude_own = not catalog

    projects = await get_projects_feed(
        db=db,
        viewer_user_id=student.id,
        q=q,
        stage=stage,
        role=role,
        exclude_swiped=exclude_swiped,
        exclude_own=exclude_own, before=before, limit=31, catalog_options=options,
    )
    more = len(projects) > 30
    projects = projects[:30]
    next_cursor = f'{projects[-1].created_at.isoformat()}|{projects[-1].id}|{projects[-1].feed_priority}' if more else None
    if more and getattr(projects[-1], 'feed_sort_key', None) is not None:
        next_cursor += f'|{projects[-1].feed_sort_key}'

    from database import applications
    page_ids = [p.id for p in projects]
    states = await applications.page_statuses(db, student.id, page_ids) if page_ids else {}
    swiped_pids = set(await db.scalars(select(Swipe.to_project_id).where(
        Swipe.from_user_id == student.id, Swipe.mode == ModeEnum.projects,
        Swipe.action.in_([SwipeAction.like, SwipeAction.superlike]),
        Swipe.to_project_id.in_(page_ids),
    )))

    # Получаем список ID проектов, по которым уже есть взаимный Match
    matched_stmt = select(Match.project_id).where(
        and_(
            Match.mode == ModeEnum.projects,
            or_(Match.user1_id == student.id, Match.user2_id == student.id),
            Match.project_id.in_(page_ids),
        )
    )
    matched_res = await db.execute(matched_stmt)
    matched_pids = set(matched_res.scalars().all())

    from database.models import ProjectApplication as PA
    from sqlalchemy import func as count_sql
    occupied = {(pid,role):n for pid,role,n in await db.execute(select(PA.project_id,PA.role,count_sql.count()).where(
        PA.project_id.in_(page_ids), PA.status.in_(['joined','invited'])).group_by(PA.project_id,PA.role))} if page_ids else {}
    from database.project_reputation import public as public_reputation
    reputation = await public_reputation(db, {proj.user_id for proj in projects})
    from database.project_organizations import labels as org_labels
    organizations = await org_labels(db, page_ids)
    cards = []
    for proj in projects:
        u = proj.user
        p = u.profile if u else None
        avatar_url = resolve_photo_url(await _public_photo(db, p)) or DEFAULT_FALLBACK_AVATAR
        uni_name = (u.university.short_name or u.university.name) if (u and u.university) else ""
        is_my_proj = proj.user_id == student.id
        is_swiped = proj.id in swiped_pids or proj.id in states
        is_matched = proj.id in matched_pids

        cards.append({
            "id": str(proj.id),
            "user_id": proj.user_id,
            "founder_id": proj.user_id,
            "is_my_project": is_my_proj,
            "recent_founder": proj.feed_priority == 0,
            "remaining": {role:max(0,n-occupied.get((proj.id,role),0)) for role,n in ((proj.details or {}).get('openings') or {}).items()},
            "organization": organizations.get(proj.id),
            "promoted": not catalog and getattr(proj,"promoted",False),
            "compatibility": getattr(proj,"compatibility",None),
            "is_swiped": is_swiped,
            "application_status": states.get(proj.id),
            "is_matched": is_matched,
            "founder_name": p.name if (p and p.name) else "Фаундер",
            "founder_university": uni_name,
            "founder_avatar": avatar_url,
            "founder_role": p.project_role if p else None,
            "founder_rating": round(p.rating_score or 0.0, 1) if p else 0.0,
            "founder_verified": bool(u.is_verified) if u else False,
            "founder": {
                "id": proj.user_id,
                "reputation": reputation.get(proj.user_id),
                "name": p.name if (p and p.name) else "Фаундер",
                "university": uni_name,
                "avatar_url": avatar_url,
                "role": p.project_role if p else None,
                "rating": round(p.rating_score or 0.0, 1) if p else 0.0,
                "verified": bool(u.is_verified) if u else False,
            },
            "title": proj.title,
            "pitch": proj.pitch,
            "description": proj.description,
            "stage": proj.stage,
            "required_roles": life.roles(proj),
            "details": life.public(proj),
            "conditions": proj.conditions or "По договорённости",
            "demo_url": proj.demo_url,
            "pitchdeck_url": proj.pitchdeck_url,
            "cover_url": proj.cover_url or avatar_url,
            "created_at": proj.created_at.isoformat() if proj.created_at else None,
        })

    from database.founder_stats import issue
    await issue(db, student, cards, 'shared' if shared else 'collection' if collection else 'saved' if 'ids' in options else 'catalog' if catalog else 'deck')
    return {
        "status": "ok",
        "count": len(cards),
        "projects": cards,
        "has_more": more, "next_cursor": next_cursor,
    }


class ExposureEvent(BaseModel):
    token: uuid.UUID
    event: str = Field(pattern='^(view|detail|save)$')


@router.post('/api/webapp/projects/event')
async def project_event(payload: ExposureEvent, student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database.founder_stats import record
    await check_webapp_rate_limit(student.id, 'project_events', limit=30, window_seconds=1.0)
    if not await record(db, student.id, payload.token, payload.event):
        raise HTTPException(404, 'Событие недоступно')
    return {'status':'ok'}


@router.get('/api/webapp/projects/{project_id}/stats')
async def founder_report(project_id: uuid.UUID, days: int = 14, student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database.founder_stats import stats
    if days not in (7,14,30):
        raise HTTPException(422,'Выберите период')
    try:
        return {'status':'ok','stats':await stats(db,student.id,project_id,days)}
    except PermissionError:
        raise HTTPException(403,'Только для основателя') from None


async def _notify_project_founder(uid):
    from database.session import AsyncSessionLocal
    from database.project_notices import flush
    try:
        async with AsyncSessionLocal() as db:
            await flush(db,uid)
    except Exception as exc:
        logger.warning('Project queue deferred: %s',type(exc).__name__)


@router.post("/api/webapp/projects/swipe")
async def webapp_projects_swipe(
    payload: ProjectSwipeRequest,
    background_tasks: BackgroundTasks,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Свайп проекта кандидатом (Хочу в команду / Скип / Суперлайк)."""
    # H10: Rate limit 2 свайпа в секунду
    await check_webapp_rate_limit(student.id, "swipe", limit=2, window_seconds=1.0)

    try:
        p_uuid = uuid.UUID(payload.project_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Неверный ID проекта")

    project = await get_project(db, p_uuid)
    from database.project_availability import is_recruiting
    if not project or not is_recruiting(project):
        raise HTTPException(status_code=404, detail="Проект не найден или скрыт")

    if project.user_id == student.id:
        raise HTTPException(status_code=400, detail="Нельзя свайпать собственный проект")

    action_map = {
        "like": SwipeAction.like,
        "superlike": SwipeAction.superlike,
        "skip": SwipeAction.skip,
    }
    action = action_map.get(payload.action.lower())
    if action is None:
        raise HTTPException(422, 'Некорректное действие')
    from database import applications
    existing_proj_swipe = await db.scalar(select(Swipe.action).where(
        Swipe.from_user_id == student.id, Swipe.to_project_id == p_uuid,
        Swipe.mode == ModeEnum.projects).limit(1))
    application = None
    if action == SwipeAction.skip:
        if existing_proj_swipe in (SwipeAction.like, SwipeAction.superlike):
            return {'status': 'ok', 'action': existing_proj_swipe.value, 'already_applied': True}
        effects = SwipeEffects()
        await create_swipe(db, from_id=student.id, to_id=project.user_id, action=action,
                           mode=ModeEnum.projects, to_project_id=p_uuid, effects=effects)
    else:
        try:
            application = await applications.submit(
                db, student.id, p_uuid, role=canonical(payload.role, ROLES) if payload.role else None,
                message=(payload.comment or '').strip() or None, superlike=action == SwipeAction.superlike,
                share_career=payload.share_career, share_portfolio=payload.share_portfolio)
        except applications.ApplicationError as exc:
            raise HTTPException(409, str(exc)) from None
        if not application.get('changed'):
            return {'status': 'ok', 'application': application, 'action': action.value, 'already_applied': True}

        application.pop('new_swipe', None)

    if action in (SwipeAction.like, SwipeAction.superlike):
        background_tasks.add_task(_notify_project_founder, project.user_id)

    return {"status": "ok", "action": action.value, "application": application}


@router.get('/api/webapp/applications')
async def my_applications(student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database import applications
    return {'status': 'ok', 'applications': await applications.list_mine(db, student.id)}


def _application_profile(row, profile, private_photos):
    from urllib.parse import urlsplit
    item = dict(row, career=None, portfolio=[], candidate={})
    if not profile:
        return item
    item['candidate'] = {'name': profile.name or 'Студент', 'avatar_url': DEFAULT_FALLBACK_AVATAR}
    if row['status'] in ('withdrawn', 'rejected', 'expired'):
        return item
    photo = (profile.photos or [profile.avatar_file_id])[0]
    avatar = resolve_photo_url(photo) if photo and str(photo) not in private_photos else None
    item['candidate'].update(avatar_url=avatar or DEFAULT_FALLBACK_AVATAR,
        project_role=profile.project_role or '', project_skills=profile.project_skills or '',
        project_bio=profile.project_bio or '')
    if row.get('share_career'):
        item['career'] = {'goal': profile.career_goal or '', 'skills': profile.career_custom_skills or '',
                          'format': profile.career_work_format or ''}
    if row.get('share_portfolio'):
        links = (profile.project_preferences or {}).get('portfolio') or [profile.career_portfolio_url]
        for link in links:
            if not isinstance(link, str):
                continue
            try:
                url = urlsplit(link)
                if (url.scheme == 'https' and url.hostname and url.username is None and chr(92) not in link
                        and not any(ch.isspace() or ord(ch) < 32 for ch in link)):
                    item['portfolio'].append(link)
            except ValueError:
                continue
    return item


@router.get('/api/webapp/projects/{project_id}/applications')
async def project_applications(project_id: uuid.UUID, student: User = Depends(get_current_student),
                               db: AsyncSession = Depends(get_db)):
    from database import applications
    if await db.scalar(select(Project.user_id).where(Project.id == project_id)) != student.id:
        raise HTTPException(403, 'Доступ только для автора проекта')
    try:
        rows = await applications.list_for_project(db, student.id, project_id)
    except applications.ApplicationError as exc:
        raise HTTPException(403, str(exc)) from None
    ids = {row['candidate_id'] for row in rows}
    profiles = {p.user_id: (p, set(hidden or [])) for p, hidden in await db.execute(
        select(Profile, UserPrivacy.private_photos).outerjoin(UserPrivacy, UserPrivacy.user_id == Profile.user_id)
        .where(Profile.user_id.in_(ids)))} if ids else {}
    return {'status': 'ok', 'applications': [
        _application_profile(row, *profiles.get(row['candidate_id'], (None, set()))) for row in rows]}


_APPLICATION_MESSAGES = {
    'viewed': 'Основатель посмотрел вашу заявку', 'shortlisted': 'Ваша заявка на рассмотрении',
    'accepted': 'Взаимный интерес! Можно обсудить участие в проекте',
    'rejected': 'Ваша заявка отклонена', 'invited': 'Вас приглашают в команду. Подтвердите участие в «Моих откликах»',
    'joined': 'Кандидат принял приглашение в команду', 'withdrawn': 'Кандидат отозвал заявку',
}


@router.post('/api/webapp/applications/{application_id}/status')
async def application_decision(application_id: uuid.UUID, payload: ApplicationDecision, background_tasks: BackgroundTasks,
                               student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database import applications
    await check_webapp_rate_limit(student.id, 'application_decision', limit=10, window_seconds=2.0)
    try:
        row = await applications.transition(db, student.id, application_id, payload.status)
    except applications.ApplicationError as exc:
        raise HTTPException(409, str(exc)) from None
    if row.get('changed') and row['status'] in _APPLICATION_MESSAGES:
        recipient = row['owner_id'] if student.id == row['candidate_id'] else row['candidate_id']
        background_tasks.add_task(_notify_project_founder, recipient)
    return {'status': 'ok', 'application': row}


@router.get("/api/webapp/projects/my")
async def webapp_get_my_projects(
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Список проектов текущего пользователя с количеством откликов."""
    projects = await get_user_projects(db, student.id, only_active=False)
    data = []
    for proj in projects:
        candidates = await get_project_candidates(db, proj.id)
        data.append({
            "id": str(proj.id),
            "title": proj.title,
            "pitch": proj.pitch,
            "description": proj.description,
            "stage": proj.stage,
            "required_roles": proj.required_roles or [],
            "lifecycle": life.state(proj),
            "moderation_reason": (proj.details or {}).get('_reason',''),
            "details": life.public(proj),
            "conditions": proj.conditions,
            "demo_url": proj.demo_url,
            "pitchdeck_url": proj.pitchdeck_url,
            "cover_url": proj.cover_url,
            "is_active": proj.is_active,
            "candidates_count": len(candidates),
            "created_at": proj.created_at.isoformat() if proj.created_at else None,
        })
    return {"status": "ok", "projects": data}


@router.post("/api/webapp/projects")
async def webapp_create_project(
    payload: ProjectCreateRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Создать новый проект (максимум 3 активных проекта на пользователя)."""
    my_active = await get_user_projects(db, student.id, only_active=True)
    if len(my_active) >= 3:
        raise HTTPException(status_code=400, detail="Вы можете создать максимум 3 активных проекта")

    if not payload.title.strip() or not payload.pitch.strip() or not payload.description.strip():
        raise HTTPException(status_code=400, detail="Заполните название, краткий питч и описание проекта")

    try:
        project = await create_project(
            db=db,
            publication='draft' if payload.draft else 'review',
            user_id=student.id,
            title=payload.title,
            pitch=payload.pitch,
            description=payload.description,
            stage=payload.stage or "idea",
            required_roles=payload.required_roles or [],
            **({"details": payload.details.stored()} if payload.details is not None else {}),
            conditions=payload.conditions,
            demo_url=payload.demo_url,
            pitchdeck_url=payload.pitchdeck_url,
            cover_url=payload.cover_url,
        )
    except ValueError as exc:
        raise HTTPException(409,str(exc)) from None
    return {"status": "ok", "project_id": str(project.id)}


@router.put("/api/webapp/projects/{project_id}")
async def webapp_update_project(
    project_id: str,
    payload: ProjectCreateRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Редактировать существующий проект."""
    try:
        p_uuid = uuid.UUID(project_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Неверный ID проекта")

    try:
        updated = await update_project(
            db=db,
            publication='draft' if payload.draft else 'review',
            project_id=p_uuid,
            user_id=student.id,
            title=payload.title.strip(),
            pitch=payload.pitch.strip(),
            description=payload.description.strip(),
            stage=payload.stage or "idea",
            required_roles=payload.required_roles or [],
            **({"details": payload.details.stored()} if payload.details is not None else {}),
            conditions=payload.conditions,
            demo_url=payload.demo_url,
            pitchdeck_url=payload.pitchdeck_url,
            cover_url=payload.cover_url,
        )
    except ValueError as exc:
        raise HTTPException(409,str(exc)) from None
    if not updated:
        raise HTTPException(status_code=404, detail="Проект не найден или нет прав")
    return {"status": "ok", "project_id": str(updated.id)}


@router.delete("/api/webapp/projects/{project_id}")
async def webapp_delete_project(
    project_id: str,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Удалить проект."""
    try:
        p_uuid = uuid.UUID(project_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Неверный ID проекта")

    deleted = await delete_project(db, p_uuid, student.id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Проект не найден или нет прав")
    return {"status": "ok"}


@router.get('/api/webapp/project-materials/{owner}/{name}')
async def project_material(owner: int, name: str, db: AsyncSession = Depends(get_db)):
    import asyncio
    import re
    from fastapi.responses import Response
    from bot.utils.minio_client import get_object_data
    from bot.config import settings
    if not re.fullmatch(r'[a-f0-9-]{36}[.](pdf|jpe?g|png)',name):
        raise HTTPException(404)
    key=f'project-materials/{owner}/{name}'
    p=await db.scalar(select(Project).where(Project.user_id==owner,Project.pitchdeck_url=='/api/webapp/'+key,
        Project.is_active.is_(True),Project.details['_state'].as_string()=='open'))
    if not p or not await life.available(db,p):
        raise HTTPException(404)
    try:
        data,mime=await asyncio.to_thread(get_object_data,settings.MINIO_BUCKET_DOCUMENTS+'/'+key)
    except Exception:
        raise HTTPException(503) from None
    return Response(data,media_type=mime,headers={'X-Content-Type-Options':'nosniff','Content-Disposition':'attachment; filename="'+name+'"','Cache-Control':'no-store'})


@router.post("/api/webapp/projects/upload_deck")
async def webapp_upload_project_deck(
    file: UploadFile = File(...),
    student: User = Depends(get_current_student),
):
    """Загрузка PDF-питчдека или презентации для проекта (чанками + проверка magic bytes)."""
    await check_webapp_rate_limit(student.id,'project_deck',limit=6,window_seconds=60.0)
    raw_ext = file.filename.rsplit(".", 1)[-1].lower() if file.filename and "." in file.filename else "pdf"
    if raw_ext not in ("pdf", "png", "jpg", "jpeg"):
        raise HTTPException(status_code=400, detail="Поддерживаются форматы PDF, PNG, JPG")

    max_deck_bytes = 20 * 1024 * 1024
    chunks = []
    total_size = 0
    while True:
        chunk = await file.read(64 * 1024)
        if not chunk:
            break
        total_size += len(chunk)
        if total_size > max_deck_bytes:
            raise HTTPException(status_code=400, detail="Максимальный размер файла — 20 МБ")
        chunks.append(chunk)

    if total_size == 0:
        raise HTTPException(status_code=400, detail="Пустой файл")

    file_bytes = b"".join(chunks)

    # Проверка magic bytes (API-H6)
    is_valid_magic = False
    if raw_ext == "pdf":
        is_valid_magic = file_bytes[:5] == b"%PDF-"
    elif raw_ext == "png":
        is_valid_magic = file_bytes[:8] == b"\x89PNG\r\n\x1a\n"
    elif raw_ext in ("jpg", "jpeg"):
        is_valid_magic = file_bytes[:3] == b"\xff\xd8\xff"

    if raw_ext=='pdf':
        import re
        is_valid_magic = is_valid_magic and file_bytes.rstrip().endswith(b'%%EOF') and b'startxref' in file_bytes and not re.search(
            rb'/(JavaScript|JS|Launch|OpenAction|EmbeddedFile|RichMedia|AA)\b',file_bytes,re.I)
    elif is_valid_magic:
        from PIL import Image
        from io import BytesIO
        try:
            with Image.open(BytesIO(file_bytes)) as image:
                if image.width*image.height>24000000 or image.format not in ('JPEG','PNG'):
                    raise ValueError
                image.load()
                clean=BytesIO()
                image.convert('RGB' if image.format=='JPEG' else 'RGBA').save(clean,format=image.format)
                file_bytes=clean.getvalue()
                is_valid_magic=len(file_bytes)<=max_deck_bytes
        except Exception:
            is_valid_magic=False
    if not is_valid_magic:
        raise HTTPException(status_code=400, detail="Файл повреждён или содержит неподдерживаемые материалы")

    try:
        from bot.utils.minio_client import upload_document
        path = await upload_document(file_bytes, f'deck.{raw_ext}', student.id, project_material=True)
        url = '/api/webapp/' + path.split('/',1)[1]
        return {"status": "ok", "url": url}
    except Exception as exc:
        logger.warning('Project storage: %s',type(exc).__name__)
        raise HTTPException(503,'Хранилище недоступно. Повторите загрузку позже.') from None


@router.get("/api/webapp/projects/{project_id}/candidates")
async def webapp_get_project_candidates(
    project_id: str,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Кандидаты, откликнувшиеся на проект (колода для фаундера)."""
    try:
        p_uuid = uuid.UUID(project_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Неверный ID проекта")

    project = await get_project(db, p_uuid)
    if not project or project.user_id != student.id:
        raise HTTPException(status_code=403, detail="Доступ запрещён: вы не автор проекта")

    candidates_with_swipes = await get_project_candidates(db, p_uuid)
    data = []
    for cand_user, swipe in candidates_with_swipes:
        p = cand_user.profile
        if not p:
            continue
        cand_privacy = await get_or_create_user_privacy(db, cand_user.id)
        hide_age = bool(getattr(cand_privacy, "hide_age", False))
        hide_course = bool(getattr(cand_privacy, "hide_course", False))
        priv_photos_set = set(cand_privacy.private_photos or [])

        c_photos = list(p.photos) if p.photos else ([p.avatar_file_id] if p.avatar_file_id else [])
        photo_urls = []
        for idx, pid in enumerate(c_photos):
            u_url = resolve_photo_url(pid)
            if not u_url:
                continue
            if str(pid).strip() in priv_photos_set:
                continue
            photo_urls.append(u_url)
        if not photo_urls:
            photo_urls = [DEFAULT_FALLBACK_AVATAR]
        uni_name = (cand_user.university.short_name or cand_user.university.name) if cand_user.university else ""

        data.append({
            "user_id": cand_user.id,
            "name": p.name or "Студент",
            "age": None if hide_age else p.age,
            "year": None if hide_course else p.year,
            "hide_age": hide_age,
            "hide_course": hide_course,
            "major": p.major or "",
            "university": uni_name,
            "avatar_url": photo_urls[0],
            "photos": photo_urls,
            "project_role": p.project_role or p.major,
            "project_skills": p.project_skills or "",
            "project_bio": p.project_bio or "",
            "comment": swipe.comment,
            "action": swipe.action.value,
            "swiped_at": swipe.created_at.isoformat() if swipe.created_at else None,
            "rating_score": round(p.rating_score or 0.0, 1),
            "is_verified": bool(cand_user.is_verified),
        })

    return {"status": "ok", "candidates": data}


@router.post("/api/webapp/projects/{project_id}/swipe_candidate")
async def webapp_founder_swipe_candidate(
    project_id: str,
    payload: FounderCandidateSwipeRequest,
    background_tasks: BackgroundTasks,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Фаундер одобряет (лайкает) или пропускает кандидата."""
    try:
        p_uuid = uuid.UUID(project_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Неверный ID проекта")

    cand_id = payload.candidate_id or payload.candidate_user_id
    if not cand_id:
        raise HTTPException(status_code=400, detail="Не указан ID кандидата")

    project = await get_project(db, p_uuid)
    if not project or project.user_id != student.id:
        raise HTTPException(status_code=403, detail="Доступ запрещён: вы не автор проекта")

    from database import applications
    target = {'like': 'accepted', 'skip': 'rejected'}.get(payload.action.lower())
    if not target:
        raise HTTPException(422, 'Неизвестное действие')
    row = await applications.find_application(db, cand_id, p_uuid)
    if not row:
        raise HTTPException(404, 'Отклик не найден')
    result = await application_decision(uuid.UUID(str(row['id'])), ApplicationDecision(status=target),
                                        background_tasks, student, db)
    match_id = result['application'].get('match_id')
    return {**result, 'is_match': bool(match_id), 'match_id': match_id,
            'match': {'id': match_id, 'match_id': match_id} if match_id else None}


@router.post("/api/webapp/profile/project")
async def webapp_update_project_profile(
    payload: ProjectProfileUpdateRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Обновление проектной анкеты студента."""
    p = await _edit_student_fields(db, student, payload)
    _apply_project_fields(p, payload)

    refresh_readiness(p, {"project_is_complete"})
    await db.commit()
    return {
        "status": "ok",
        "project_preferences": p.project_preferences or {},
        "project_role": p.project_role,
        "project_skills": p.project_skills,
        "project_bio": p.project_bio,
        "project_is_complete": p.project_is_complete,
    }


# ─── API: Поисковые фильтры (Возраст, Курс, Факультет, Пол) ───
class WebAppFiltersRequest(BaseModel):
    min_age: StrictInt = Field(18, ge=18, le=60)
    max_age: StrictInt = Field(60, ge=18, le=60)
    min_year: int = Field(1, ge=1, le=6)
    max_year: int = Field(6, ge=1, le=6)
    university_id: Optional[StrictInt] = None
    years: Optional[List[StrictInt]] = Field(None, max_length=6)
    major: Optional[str] = Field("all", max_length=200)
    gender: Optional[str] = "all"

    @model_validator(mode="after")
    def validate_age_range(self):
        if self.min_age > self.max_age:
            raise ValueError("Проверь диапазон возраста.")
        return self


@router.get("/api/webapp/filters")
async def webapp_get_filters(
    student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db),
):
    """Текущая аудитория поиска, не место учёбы владельца."""
    p = student.profile
    low, high = age_bounds(p)
    school = await db.get(University, p.filter_university_id) if p and p.filter_university_id else None
    return {
        "status": "ok",
        "min_age": low,
        "max_age": high,
        "min_year": p.filter_min_year if (p and p.filter_min_year) else 1,
        "max_year": p.filter_max_year if (p and p.filter_max_year) else 6,
        "years": selected_years(p),
        "university_id": school.id if school else None,
        "university_short": school.short_name if school else "",
        "major": p.filter_major if (p and p.filter_major) else "all",
        "gender": p.target_gender if (p and p.target_gender) else "all",
    }


@router.post("/api/webapp/filters")
async def webapp_save_filters(
    payload: WebAppFiltersRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    p = student.profile
    if not p:
        raise HTTPException(409, "Сначала заполни анкету.")
    fields = payload.model_fields_set
    changes = {}
    if fields.intersection({"min_age", "max_age"}):
        low, high = age_bounds(p)
        low = payload.min_age if "min_age" in fields else low
        high = payload.max_age if "max_age" in fields else high
        if low > high:
            raise HTTPException(422, "Проверь диапазон возраста.")
        changes.update(filter_min_age=low, filter_max_age=high)
    if "university_id" in fields:
        await _checked_school(db, payload.university_id)
        changes["filter_university_id"] = payload.university_id
    if "years" in fields:
        years = payload.years or []
        try:
            changes["filter_years"] = encode_years(years)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        changes.update(filter_min_year=min(years, default=1), filter_max_year=max(years, default=6))
    elif fields.intersection({"min_year", "max_year"}):
        low = payload.min_year if "min_year" in fields else (p.filter_min_year or 1)
        high = payload.max_year if "max_year" in fields else (p.filter_max_year or 6)
        if low > high:
            raise HTTPException(422, "Проверь диапазон курсов.")
        changes.update(filter_years=None, filter_min_year=low, filter_max_year=high)
    for key, value in changes.items():
        setattr(p, key, value)
    if "major" in fields:
        major = clean_major(payload.major or "")
        p.filter_major = None if major in ("all", "") else major
    if "gender" in fields and payload.gender in ("all", "female", "male"):
        p.target_gender = payload.gender
    await db.commit()
    return {"status": "ok"}


# ─── API: Жалоба на анкету (Report) ──────────────────────────
class WebAppReportRequest(BaseModel):
    reported_id: int
    reason: str


@router.post("/api/webapp/report")
async def webapp_report_user(
    payload: WebAppReportRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Отправить жалобу на пользователя и исключить его из выдачи."""
    if payload.reported_id == student.id:
        raise HTTPException(status_code=400, detail="Нельзя пожаловаться на самого себя")

    exist_report = await db.scalar(
        select(Report).where(
            Report.reporter_id == student.id,
            Report.reported_id == payload.reported_id,
        )
    )
    if not exist_report:
        import uuid
        db.add(
            Report(
                id=uuid.uuid4(),
                reporter_id=student.id,
                reported_id=payload.reported_id,
                reason=payload.reason[:500],
                status=ReportStatus.pending,
            )
        )
        await db.commit()
    return {"status": "ok"}


# ─── API: Детальная анкета пользователя (для листа и мэтчей) ─
@router.get("/api/webapp/user/{user_id}")
async def webapp_get_user_details(
    user_id: int,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    if user_id in CURATED_DEMO_PROFILES_MAP:
        demo = CURATED_DEMO_PROFILES_MAP[user_id]
        photo_url = demo["avatar_url"]
        return {
            "status": "ok",
            "user": {
                "id": demo["user_id"],
                "user_id": demo["user_id"],
                "is_me": False,
                "has_match": False,
                "match_id": None,
                "is_tg_unlocked": False,
                "name": demo["name"],
                "age": demo.get("age", 20),
                "year": 2,
                "hide_age": False,
                "hide_course": False,
                "is_online": True,
                "online_status_text": "в сети",
                "major": demo.get("faculty", ""),
                "university": demo.get("university", ""),
                "goal": "Общение и совместные проекты ✨",
                "custom_interests": "Кофе, учеба, технологии",
                "tags": [
                    {"id": 1, "name": "Студент", "emoji": "🎓"},
                    {"id": 2, "name": "Кофе", "emoji": "☕"},
                    {"id": 3, "name": "Путешествия", "emoji": "✈️"},
                ],
                "photos": [photo_url],
                "photos_meta": [{"id": "p1", "url": photo_url, "is_main": True, "is_private": False}],
                "can_send_message": True,
                "message_block_reason": "",
                "career_avatar_url": photo_url,
                "career_photos": [photo_url],
                "rating_score": 4.9,
                "is_verified": demo.get("is_verified", True),
                "is_premium": demo.get("is_premium", False),
                "equipped_frame": demo.get("equipped_frame", None),
                "equipped_frame_title": demo.get("equipped_frame_title", None),
                "tg_username": None,
                "career_goal": None,
                "career_skills": None,
                "career_custom_skills": None,
                "career_portfolio_url": None,
                "career_work_format": None,
                "bio": demo.get("bio", "Студент университета StudMatch"),
            }
        }

    target = await get_user(db, user_id)
    if not target or not await contact_allowed(db, student.id, user_id):
        raise HTTPException(status_code=404, detail="Пользователь не найден")

    # BUG-08 FIX: Защита от прямого обхода пейвола через GET /api/webapp/user/{user_id}
    # Если запрашивается профиль пользователя, который поставил студенту лайк, но студент еще не разблокировал
    # симпатию и не имеет Premium, блокируем прямой просмотр детального профиля
    if target.id != student.id and not getattr(student, "is_premium", False):
        from database.models import Match, Swipe, SwipeAction
        # Проверяем наличие взаимного мэтча
        m_check = await db.execute(
            select(Match.id).where(
                or_(
                    and_(Match.user1_id == student.id, Match.user2_id == target.id),
                    and_(Match.user1_id == target.id, Match.user2_id == student.id),
                )
            ).limit(1)
        )
        if not m_check.scalar_one_or_none():
            # Проверяем, есть ли входящий лайк
            in_like = await db.execute(
                select(Swipe.id).where(
                    Swipe.from_user_id == target.id,
                    Swipe.to_user_id == student.id,
                    Swipe.action.in_([SwipeAction.like, SwipeAction.superlike]),
                ).limit(1)
            )
            if in_like.scalar_one_or_none():
                # Проверяем, разблокирован ли он
                unlocked_ids = await get_unlocked_like_target_ids(db, student.id)
                if target.id not in unlocked_ids:
                    # Проверяем, свайпал ли студент в ответ
                    my_swipe = await db.execute(
                        select(Swipe.id).where(
                            Swipe.from_user_id == student.id,
                            Swipe.to_user_id == target.id,
                        ).limit(1)
                    )
                    if not my_swipe.scalar_one_or_none():
                        raise HTTPException(
                            status_code=403,
                            detail="Анкета заблокирована. Разблокируйте входящую симпатию за 50 зачётов или оформите Premium."
                        )

    p = target.profile
    if not p:
        p = await get_profile(db, target.id)

    # Проверяем обоюдное открытие контактов и наличие мэтча
    is_me = (student.id == target.id)
    m = None
    has_match = False
    match_id = None
    is_tg_unlocked = False

    if not is_me:
        cur_mode = student.mode if hasattr(student, "mode") else None
        m = await get_match_between_users(db, student.id, target.id, mode=cur_mode)
        if not m:
            m = await get_match_between_users(db, student.id, target.id)
        if m:
            has_match = True
            match_id = str(m.id)
            if m.is_tg_unlocked:
                is_tg_unlocked = True

    # API-H2: скрытый профиль недоступен по прямому ID, если это не сам пользователь и нет взаимного мэтча
    if not is_me and not has_match and (not p or not p.is_visible or not await visibility.allowed(db, target.id, cur_mode)):
        raise HTTPException(status_code=404, detail="Анкета скрыта или не найдена")

    raw_photos = p.photos if p else None
    if isinstance(raw_photos, str):
        try:
            import json
            parsed = json.loads(raw_photos)
            photos = list(parsed) if isinstance(parsed, (list, tuple)) else [parsed]
        except Exception:
            photos = [raw_photos]
    elif isinstance(raw_photos, (list, tuple)):
        photos = list(raw_photos)
    elif p and p.avatar_file_id:
        photos = [p.avatar_file_id]
    else:
        photos = []
    photos = [x for x in photos if x]

    tags = []
    tag_ids = p.interest_ids if (p and p.interest_ids) else []
    if isinstance(tag_ids, str):
        try:
            tag_ids = json.loads(tag_ids)
        except Exception:
            tag_ids = []
    if tag_ids:
        tag_res = await db.execute(select(InterestTag).where(InterestTag.id.in_(tag_ids)))
        for t in tag_res.scalars().all():
            tags.append({"id": t.id, "name": t.name, "emoji": t.emoji})

    target_privacy = target.privacy if (target and "privacy" in target.__dict__) else None
    if not target_privacy and target:
        target_privacy = await get_or_create_user_privacy(db, target.id)

    hide_age = getattr(target_privacy, "hide_age", False) if not is_me else False
    hide_course = getattr(target_privacy, "hide_course", False) if not is_me else False
    priv_photos_set = set(target_privacy.private_photos or [])

    photos_meta = []
    for idx, pid in enumerate(photos):
        url = resolve_photo_url(pid)
        if not url:
            continue
        is_priv = bool(str(pid).strip() in priv_photos_set and not has_match and not is_me)
        safe_url = DEFAULT_FALLBACK_AVATAR if is_priv else url
        photos_meta.append({
            "id": str(pid) if not is_priv else f"private_{idx}",
            "url": safe_url,
            "is_main": (idx == 0 and str(pid).strip() not in priv_photos_set),
            "is_private": is_priv,
        })
    if not photos_meta:
        photos_meta = [{"id": "fallback", "url": DEFAULT_FALLBACK_AVATAR, "is_main": True, "is_private": False}]
    photo_urls = [pm["url"] for pm in photos_meta]

    # API-C3: career_photos формируются только из career_avatar_url или НЕ-приватных фото!
    career_avatar_url = resolve_photo_url(p.career_avatar_file_id) if (p and p.career_avatar_file_id and p.career_avatar_file_id not in priv_photos_set) else None
    career_photos = (
        [career_avatar_url]
        if career_avatar_url
        else [pm["url"] for pm in photos_meta if not pm["is_private"]]
    )
    career_photos = [u for u in career_photos if u]
    if not career_photos:
        career_photos = [DEFAULT_FALLBACK_AVATAR]

    msg_perm = target_privacy.message_permission or "matches"
    can_send_message = True
    message_block_reason = ""
    if msg_perm == "nobody":
        can_send_message = False
        message_block_reason = "Пользователь ограничил входящие сообщения 🔒"
    elif msg_perm == "verified_only" and not getattr(student, "email_verified", False):
        can_send_message = False
        message_block_reason = "Сообщения разрешены только верифицированным студентам 🎓"

    return {
        "status": "ok",
        "user": {
            "id": target.id,
            "user_id": target.id,
            "is_me": is_me,
            "has_match": has_match,
            "match_id": match_id,
            "is_tg_unlocked": is_tg_unlocked,
            "name": p.name if p else "Студент",
            "age": None if hide_age else (p.age if p else None),
            "year": None if hide_course else (p.year if p else None),
            "hide_age": hide_age,
            "hide_course": hide_course,
            "is_online": is_user_online_visible_to(student.id, target, is_mutual_match=has_match),
            "online_status_text": get_user_online_status_text_for(student.id, target, is_mutual_match=has_match),
            "major": p.major if p else "",
            "university": (target.university.short_name or target.university.name) if target.university else "",
            "goal": p.goal if p else "",
            "custom_interests": p.custom_interests if p else "",
            "tags": tags,
            "photos": photo_urls,
            "photos_meta": photos_meta,
            "can_send_message": can_send_message,
            "message_block_reason": message_block_reason,
            "career_avatar_url": career_avatar_url,
            "career_photos": career_photos,
            "rating_score": round(p.rating_score or 0.0, 1) if p else 0.0,
            "is_verified": getattr(target, "email_verified", False),
            "is_premium": getattr(target, "is_premium", False),
            "equipped_frame": getattr(target, "equipped_frame", None),
            "equipped_frame_title": get_frame_title(getattr(target, "equipped_frame", None)),
            "tg_username": target.tg_username if (is_tg_unlocked and not is_me) else None,
            # Карьерные параметры
            "career_goal": p.career_goal if p else None,
            "career_skills": p.career_skills if p else None,
            "career_custom_skills": p.career_custom_skills if p else None,
            "career_portfolio_url": p.career_portfolio_url if p else None,
            "career_work_format": p.career_work_format if p else None,
            # Проектные параметры (API-H2 / FE-M4)
            "project_role": p.project_role if p else None,
            "project_skills": p.project_skills if p else None,
            "project_bio": p.project_bio if p else None,
        }
    }


# ─── API: Зал Славы (Рейтинг / Лидерборд) ──────────────────────
@router.get("/api/webapp/hall_of_fame")
async def webapp_get_hall_of_fame(
    scope: str = Query("all", pattern="^(all|university)$"),
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """
    Возвращает топ-50 студентов в Зале Славы:
    - scope: 'all' (Все ВУЗы) или 'university' (Мой ВУЗ)
    - Позицию текущего пользователя (my_rank) и его рейтинг (my_score)
    """
    has_univ = bool(student.university_id and student.university)
    univ_name = (student.university.short_name or student.university.name) if has_univ else None

    # Если запрошен фильтр по ВУЗу, но у студента нет ВУЗа
    if scope == "university" and not student.university_id:
        my_score = round(student.profile.rating_score or 0.0, 1) if student.profile else 0.0
        return {
            "status": "ok",
            "scope": "university",
            "has_university": False,
            "university_name": None,
            "my_rank": None,
            "my_score": my_score,
            "leaderboard": [],
        }

    # Запрос топ-50 пользователей
    query = (
        select(Profile, User)
        .join(User, Profile.user_id == User.id)
        .options(selectinload(User.university), selectinload(User.privacy))
        .where(
            User.is_active.is_(True), available_to(student.id),
            Profile.is_complete.is_(True),
            Profile.is_visible.is_(True),
            visibility.permitted('dating'),
        )
    )

    if scope == "university":
        query = query.where(User.university_id == student.university_id)

    query = query.order_by(
        desc(func.coalesce(Profile.rating_score, 0.0)),
        desc(User.email_verified),
        User.created_at.asc(),
    ).limit(50)

    result = await db.execute(query)
    rows = result.all()

    leaderboard = []
    my_rank = None
    my_score = round(student.profile.rating_score or 0.0, 1) if student.profile else 0.0

    for idx, (p, u) in enumerate(rows):
        rank = idx + 1
        is_me = (u.id == student.id)
        if is_me:
            my_rank = rank

        photo_url = resolve_photo_url(await _public_photo(db, p))
        if not photo_url:
            photo_url = DEFAULT_FALLBACK_AVATAR

        u_univ_name = ""
        if u.university:
            u_univ_name = u.university.short_name or u.university.name or ""

        u_priv = u.privacy if (u and "privacy" in u.__dict__) else None
        hide_age = bool(getattr(u_priv, "hide_age", False)) if (u_priv and not is_me) else False
        hide_course = bool(getattr(u_priv, "hide_course", False)) if (u_priv and not is_me) else False

        leaderboard.append({
            "rank": rank,
            "user_id": u.id,
            "name": p.name or "Студент",
            "age": None if hide_age else p.age,
            "university_name": u_univ_name,
            "faculty": p.major,
            "course": None if hide_course else p.year,
            "hide_age": hide_age,
            "hide_course": hide_course,
            "avatar_url": photo_url,
            "rating_score": round(p.rating_score or 0.0, 1),
            "is_verified": bool(u.email_verified),
            "is_premium": bool(u.is_premium),
            "equipped_frame": getattr(u, "equipped_frame", None),
            "equipped_frame_title": get_frame_title(getattr(u, "equipped_frame", None)),
            "is_me": is_me,
        })

    # Если текущий пользователь не попал в топ-50, вычисляем его реальный ранг
    if my_rank is None and student.profile and student.profile.is_complete and student.profile.is_visible:
        my_raw_score = float(student.profile.rating_score or 0.0)
        my_verified = bool(student.email_verified)
        my_created = student.created_at or datetime.now(timezone.utc)

        rank_query = (
            select(func.count())
            .select_from(Profile)
            .join(User, Profile.user_id == User.id)
            .where(
                User.is_active.is_(True), available_to(student.id),
                Profile.is_complete.is_(True),
                Profile.is_visible.is_(True),
                visibility.permitted('dating'),
            )
        )
        if scope == "university":
            rank_query = rank_query.where(User.university_id == student.university_id)

        rank_query = rank_query.where(
            or_(
                func.coalesce(Profile.rating_score, 0.0) > my_raw_score,
                and_(
                    func.coalesce(Profile.rating_score, 0.0) == my_raw_score,
                    User.email_verified > my_verified,
                ),
                and_(
                    func.coalesce(Profile.rating_score, 0.0) == my_raw_score,
                    User.email_verified == my_verified,
                    User.created_at < my_created,
                ),
            )
        )
        ahead_count = await db.scalar(rank_query)
        my_rank = (ahead_count or 0) + 1

    return {
        "status": "ok",
        "scope": scope,
        "has_university": has_univ,
        "university_name": univ_name,
        "my_rank": my_rank,
        "my_score": my_score,
        "leaderboard": leaderboard,
    }


def _diploma_extension(data: bytes) -> Optional[str]:
    if data.startswith(b"%PDF-") and b"%%EOF" in data[-1024:]:
        return "pdf"
    try:
        with Image.open(io.BytesIO(data), formats=("JPEG", "PNG")) as image:
            if image.width * image.height > 32_000_000:
                return None
            image.load()
            return "jpg" if image.format == "JPEG" else "png"
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


@router.post('/api/webapp/verification')
async def submit_student_proof(document: UploadFile = File(...), student: User = Depends(get_current_student),
                               db: AsyncSession = Depends(get_db)):
    from sqlalchemy.exc import IntegrityError
    if not student.consent_given or not student.profile or not student.profile.is_complete:
        raise HTTPException(403, 'Сначала заполните анкету в приложении.')
    if student.is_verified:
        raise HTTPException(409, 'Статус уже подтверждён.')
    await check_webapp_rate_limit(student.id, 'student_proof', limit=5, window_seconds=60)
    limit = 10 * 1024 * 1024
    data = await document.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, 'Максимальный размер — 10 МБ.')
    ext = await asyncio.to_thread(_diploma_extension, data)
    if not ext:
        raise HTTPException(400, 'Выберите читаемый JPG, PNG или PDF.')
    verified, school = (await db.execute(select(User.email_verified, User.university_id)
        .where(User.id == student.id).with_for_update())).one()
    if verified or await db.scalar(select(StudentProof.id).where(StudentProof.user_id == student.id)):
        raise HTTPException(409, 'Статус уже подтверждён или заявка на проверке.')
    proof = StudentProof(user_id=student.id, university_id=school, ext=ext, content=data)
    db.add(proof)
    try:
        await db.flush()
        proof_id = proof.id
        await db.commit()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(409, 'Обновите профиль и проверьте статус заявки.') from None
    return {'status': 'pending', 'id': proof_id}


def _submission_id(user_id: int, key: uuid.UUID) -> uuid.UUID:
    # The existing primary key fences concurrent retries, including late commits.
    return uuid.uuid5(uuid.NAMESPACE_URL, f"studmatch:diploma:{user_id}:{key}")


@router.get("/api/webapp/achievements/upload/{key}")
async def achievement_upload_status(
    key: uuid.UUID, response: Response,
    student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db),
):
    from database.models import Achievement

    response.headers["Cache-Control"] = "no-store"
    saved = await db.get(Achievement, _submission_id(student.id, key))
    if saved is None or saved.user_id != student.id:
        return {"status": "missing"}
    return {"status": saved.verified.value, "id": str(saved.id)}


@router.post("/api/webapp/achievements/upload")
async def upload_achievement(
    document: UploadFile = File(...),
    title: str = Form(...),
    ach_type: str = Form(...),
    submission: uuid.UUID | None = Header(None, alias="X-Submission-ID"),
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Принимает документ в ту же очередь проверки, что и Telegram-бот."""
    from bot.utils.minio_client import upload_document
    from database.crud import ACHIEVEMENT_SCORES
    from database.models import Achievement, AchievementType, VerifiedStatus

    if not student.profile or not student.profile.is_complete:
        raise HTTPException(400, "Сначала заполни анкету в боте.")
    title = title.strip()
    if not 5 <= len(title) <= 300:
        raise HTTPException(400, "Название должно содержать от 5 до 300 символов.")
    if ach_type not in ACHIEVEMENT_SCORES:
        raise HTTPException(400, "Выбери тип достижения.")
    limit = 15 * 1024 * 1024
    data = await document.read(limit + 1)
    if len(data) > limit:
        raise HTTPException(413, "Документ должен быть не больше 15 МБ.")
    ext = await asyncio.to_thread(_diploma_extension, data)
    if not ext:
        raise HTTPException(400, "Выбери неповреждённое фото JPG, PNG или документ PDF.")
    application_key = _submission_id(student.id, submission) if submission else uuid.uuid4()
    if submission:
        saved = await db.get(Achievement, application_key)
        if saved is not None:
            if saved.user_id != student.id or saved.title != title or saved.type.value != ach_type:
                raise HTTPException(409, "Заявка уже существует.")
            return {"status": saved.verified.value, "id": str(saved.id)}
    try:
        path = await upload_document(data, f"diploma.{ext}", student.id)
        if not path:
            raise ValueError("Missing document path")
    except Exception:
        logger.exception("Не удалось загрузить документ достижения")
        raise HTTPException(503, "Не удалось загрузить файл. Попробуй ещё раз.") from None
    achievement = Achievement(
        id=application_key, user_id=student.id, title=title, type=AchievementType(ach_type),
        document_url=path, score=ACHIEVEMENT_SCORES[ach_type], verified=VerifiedStatus.pending,
    )
    try:
        db.add(achievement)
        await db.flush()
        application_id = str(achievement.id)
        await db.commit()
    except Exception:
        await db.rollback()
        logger.exception("Не удалось сохранить заявку на проверку достижения")
        raise HTTPException(503, "Не удалось сохранить заявку. Попробуй ещё раз.") from None
    return {"status": "pending", "id": application_id}


@router.post("/api/webapp/achievements/request-bot-upload")
async def request_bot_achievement_upload(
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """
    Отправляет студенту в Telegram диалог загрузки диплома/достижения,
    чтобы обойти блокировки deep-link ссылок внутри Telegram WebView.
    """
    if not student.profile or not student.profile.is_complete:
        return {
            "status": "need_profile",
            "message": "Сначала заполни анкету в боте, чтобы прикреплять дипломы и повышать рейтинг!",
        }
    try:
        from bot.keyboards.swipe import achievement_type_keyboard
        from bot.utils.multi_bot import send_message_to_user

        text = (
            "📋 <b>Добавление достижения и диплома</b>\n\n"
            "Выбери тип достижения для подтверждения модератором:"
        )
        sent = await send_message_to_user(
            student.id,
            text,
            source_bot_id=getattr(student, "source_bot_id", None),
            db=db,
            reply_markup=achievement_type_keyboard(),
        )
        if sent is None:
            return {"status": "error", "message": "Не удалось отправить диалог в Telegram. Попробуйте позже."}
        return {"status": "ok"}
    except Exception as e:
        logger.error(f"Failed to send achievement prompt to student {student.id}: {e}")
        return {"status": "error", "message": "Не удалось отправить диалог в Telegram. Попробуйте позже."}


@router.post("/api/webapp/reset_swipes")
async def webapp_reset_swipes(
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Сбросить историю свайпов в текущем режиме для повторного просмотра анкет (пары и чаты сохраняются!)."""
    from sqlalchemy import delete, select, or_, and_, case
    mode = student.mode or ModeEnum.dating

    # Находим ID партнеров, с которыми у пользователя уже есть пара (мэтч)
    matched_partners_subq = select(
        case(
            (Match.user1_id == student.id, Match.user2_id),
            else_=Match.user1_id,
        )
    ).where(
        or_(Match.user1_id == student.id, Match.user2_id == student.id)
    )

    # Удаляем только те свайпы, по которым НЕТ активного мэтча,
    # чтобы вернуть пропущенные анкеты в ленту, но сохранить существующие чаты и взаимные лайки
    await db.execute(
        delete(Swipe).where(
            and_(
                Swipe.from_user_id == student.id,
                or_(Swipe.mode == mode, Swipe.mode.is_(None)),
                ~Swipe.to_user_id.in_(matched_partners_subq),
                or_(Swipe.to_project_id.is_(None), and_(Swipe.action == SwipeAction.skip,
                    ~Swipe.to_project_id.in_(select(Project.id).where(Project.user_id == student.id)))),
            )
        )
    )
    # Match и ChatMessage НЕ удаляются ни в коем случае, чтобы не уничтожать переписку!
    await db.commit()
    logger.info(f"User {student.id} reset non-matched swipes in mode {mode} (matches & chats preserved)")
    return {"status": "ok"}


# ─── API: Админ-панель для Главного Администратора (ID: 149620234) ───
async def require_superadmin(student: User = Depends(get_current_student)) -> User:
    if student.id != settings.SUPERADMIN_ID and student.id not in settings.admin_ids:
        raise HTTPException(status_code=403, detail="Доступ только для главного администратора")
    return student


@router.get("/api/webapp/admin/stats")
async def webapp_admin_stats(
    admin: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    """Живая статистика сервиса."""
    now = datetime.now(timezone.utc)
    yesterday = now - timedelta(days=1)

    total_users = await db.scalar(select(func.count(User.id))) or 0
    active_24h = await db.scalar(
        select(func.count(User.id)).where(User.last_active_at >= yesterday)
    ) or 0
    total_matches = await db.scalar(select(func.count(Match.id))) or 0
    total_swipes = await db.scalar(select(func.count(Swipe.id))) or 0
    pending_reports = await db.scalar(
        select(func.count(Report.id)).where(Report.status == ReportStatus.pending)
    ) or 0

    return {
        "status": "ok",
        "stats": {
            "total_users": total_users,
            "active_24h": active_24h,
            "total_matches": total_matches,
            "total_swipes": total_swipes,
            "pending_reports": pending_reports,
        },
    }


@router.get("/api/webapp/admin/users/search")
async def webapp_admin_search_user(
    q: Optional[str] = "",
    admin: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    """Поиск пользователя по ID или @username, либо последние 25 пользователей."""
    query = select(User).options(selectinload(User.profile), selectinload(User.university))

    if q and q.strip():
        q_clean = q.strip().lstrip("@")
        if q_clean.isdigit():
            query = query.where(or_(User.id == int(q_clean), User.tg_username.ilike(f"%{q_clean}%")))
        else:
            query = query.where(User.tg_username.ilike(f"%{q_clean}%"))
    else:
        query = query.order_by(desc(User.created_at))

    result = await db.execute(query.limit(25))
    users = result.scalars().all()

    found = []
    for u in users:
        p = u.profile
        found.append({
            "id": u.id,
            "username": u.tg_username,
            "name": p.name if p else "Без имени",
            "age": p.age if p else None,
            "university": u.university.name if u.university else "",
            "is_active": u.is_active,
            "is_banned": not u.is_active,
            "is_premium": u.is_premium,
            "is_verified": getattr(u, "email_verified", False),
            "superlike_balance": u.superlike_balance,
            "created_at": u.created_at.strftime("%d.%m.%Y") if u.created_at else "",
        })
    return {"status": "ok", "users": found}


class AdminUserActionRequest(BaseModel):
    action: str  # toggle_ban, grant_premium, grant_verified, add_superlikes


@router.post("/api/webapp/admin/users/{user_id}/action")
async def webapp_admin_user_action(
    user_id: int,
    payload: AdminUserActionRequest,
    admin: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    """Быстрые административные действия над пользователем."""
    target = await get_user(db, user_id)
    if not target:
        raise HTTPException(status_code=404, detail="Пользователь не найден")

    action = payload.action.lower()
    msg = "Действие выполнено"

    if action == "toggle_ban":
        if target.id == settings.SUPERADMIN_ID:
            raise HTTPException(status_code=400, detail="Нельзя заблокировать главного администратора")
        target.is_active = not target.is_active
        msg = "Пользователь заблокирован" if not target.is_active else "Пользователь разблокирован"

    elif action == "grant_premium":
        if target.is_premium:
            target.premium_until = None
            msg = "Премиум отключен"
        else:
            target.premium_until = datetime.now(timezone.utc) + timedelta(days=365)
            msg = "Премиум активирован на 1 год"

    elif action == "grant_verified":
        target.email_verified = not target.email_verified
        msg = "Статус студента верифицирован" if target.email_verified else "Верификация снята"

    elif action == "add_superlikes":
        target.superlike_balance = (target.superlike_balance or 0) + 10
        msg = f"Начислено +10 суперлайков. Баланс: {target.superlike_balance}"

    await db.commit()
    await db.refresh(target)
    return {
        "status": "ok",
        "message": msg,
        "user": {
            "id": target.id,
            "is_active": target.is_active,
            "is_premium": target.is_premium,
            "is_verified": target.email_verified,
            "superlike_balance": target.superlike_balance,
        }
    }


@router.get("/api/webapp/admin/reports")
async def webapp_admin_get_reports(
    admin: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    """Список активных жалоб для модерации."""
    res = await db.execute(
        select(Report)
        .options(
            selectinload(Report.reporter).selectinload(User.profile),
            selectinload(Report.reported).selectinload(User.profile),
        )
        .where(Report.status == ReportStatus.pending)
        .order_by(Report.created_at.desc())
        .limit(20)
    )
    reports = res.scalars().all()

    items = []
    for r in reports:
        reporter_p = r.reporter.profile if (r.reporter and r.reporter.profile) else None
        reported_p = r.reported.profile if (r.reported and r.reported.profile) else None

        items.append({
            "id": str(r.id),
            "reporter_id": r.reporter_id,
            "reporter_name": reporter_p.name if reporter_p else f"ID {r.reporter_id}",
            "reported_id": r.reported_id,
            "reported_name": reported_p.name if reported_p else f"ID {r.reported_id}",
            "reason": r.reason,
            "created_at": r.created_at.strftime("%d.%m.%Y %H:%M") if r.created_at else "",
        })
    return {"status": "ok", "reports": items}


class ResolveReportRequest(BaseModel):
    action: str  # ban_reported, dismiss


@router.post("/api/webapp/admin/reports/{report_id}/resolve")
async def webapp_admin_resolve_report(
    report_id: str,
    payload: ResolveReportRequest,
    admin: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    """Модерация жалобы: бан нарушителя или отклонение."""
    try:
        rep_uuid = uuid.UUID(report_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="Неверный ID жалобы")
    report = await db.get(Report, rep_uuid)
    if not report:
        raise HTTPException(status_code=404, detail="Жалоба не найдена")

    if payload.action == "ban_reported":
        reported_user = await get_user(db, report.reported_id)
        if reported_user and reported_user.id != settings.SUPERADMIN_ID:
            reported_user.is_active = False
        report.status = ReportStatus.resolved
        report.resolution_note = f"Заблокирован супер-админом {admin.id}"
    else:
        report.status = ReportStatus.dismissed
        report.resolution_note = "Отклонено администратором"

    report.resolved_at = datetime.now(timezone.utc)
    await db.commit()
    return {"status": "ok"}


# ─── API: Служба поддержки (Support Deck) ──────────────────────
@router.get("/api/webapp/support/tickets")
async def webapp_get_support_tickets(
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Возвращает историю тикетов поддержки текущего пользователя."""
    res = await db.execute(
        select(SupportTicket)
        .where(SupportTicket.user_id == student.id)
        .order_by(SupportTicket.created_at.desc())
    )
    tickets = res.scalars().all()
    items = []
    for t in tickets:
        items.append({
            "id": str(t.id),
            "category": t.category,
            "subject": t.subject,
            "message": t.message,
            "screenshot_url": t.screenshot_url,
            "status": t.status.value if hasattr(t.status, "value") else str(t.status),
            "admin_reply": t.admin_reply,
            "created_at": t.created_at.strftime("%d.%m.%Y %H:%M") if t.created_at else "",
            "resolved_at": t.resolved_at.strftime("%d.%m.%Y %H:%M") if t.resolved_at else None,
        })
    return {"status": "ok", "tickets": items}


@router.post("/api/webapp/support/tickets")
async def webapp_create_support_ticket(
    request: Request,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """
    Создает обращение в поддержку (поддерживает multipart/form-data со скриншотом и application/json).
    Отправляет мгновенное уведомление администраторам в Telegram.
    """
    from web.utils.uploads import save_avatar_upload

    category = "other"
    subject = None
    message = ""
    device_info = None
    screenshot_url = None

    ALLOWED_SUPPORT_CATEGORIES = {"bug", "feature", "question", "account", "other"}

    content_type = request.headers.get("content-type", "")
    if "multipart/form-data" in content_type:
        form = await request.form()
        category = str(form.get("category", "other") or "other").strip().lower()
        subject = str(form.get("subject", "") or "") or None
        message = str(form.get("message", "") or "").strip()
        device_info = str(form.get("device_info", "") or "") or None

        screenshot_file = form.get("screenshot")
        if screenshot_file and hasattr(screenshot_file, "filename") and screenshot_file.filename:
            screenshot_url = await save_avatar_upload(screenshot_file)
    else:
        try:
            body = await request.json()
            category = str(body.get("category", "other") or "other").strip().lower()
            subject = body.get("subject")
            message = str(body.get("message", "") or "").strip()
            device_info = body.get("device_info")
            if isinstance(device_info, dict):
                device_info = json.dumps(device_info, ensure_ascii=False)
            raw_screenshot = body.get("screenshot_url")
            if raw_screenshot:
                s_url = str(raw_screenshot).strip()
                s_lower = s_url.lower()
                if (
                    not (s_lower.startswith("http://") or s_lower.startswith("https://") or s_lower.startswith("/static/"))
                    or any(ch in s_url for ch in ('"', "'", "<", ">"))
                    or any(ch.isspace() for ch in s_url)
                ):
                    raise HTTPException(status_code=400, detail="Недопустимый формат ссылки на скриншот (разрешены только http://, https:// и /static/)")
                screenshot_url = s_url[:500]
            else:
                screenshot_url = None
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(status_code=400, detail="Некорректный формат запроса")

    if category not in ALLOWED_SUPPORT_CATEGORIES:
        raise HTTPException(status_code=400, detail="Недопустимая категория обращения")

    if not message or len(message) < 5:
        raise HTTPException(status_code=400, detail="Сообщение должно содержать не менее 5 символов")

    user_id = student.id
    user_tg_username = student.tg_username

    ticket = SupportTicket(
        user_id=user_id,
        category=category,
        subject=subject,
        message=message,
        screenshot_url=screenshot_url,
        device_info=device_info,
        status=TicketStatus.open,
    )
    db.add(ticket)
    await db.commit()
    await db.refresh(ticket)

    # Мгновенный алерт администраторам в Telegram
    try:
        prof_res = await db.execute(select(Profile).where(Profile.user_id == user_id))
        user_p = prof_res.scalar_one_or_none()

        from bot.utils.multi_bot import send_message_to_user
        cat_names = {
            "bug": "🐛 Ошибка / Баг",
            "feature": "💡 Идея / Предложение",
            "question": "❓ Вопрос по работе",
            "account": "👤 Профиль / ВУЗ",
            "other": "💬 Другое обращение",
        }
        cat_title = html.escape(cat_names.get(ticket.category, ticket.category or "other"))
        user_name = user_p.name if (user_p and user_p.name) else f"Студент {user_id}"
        username_part = f" (@{html.escape(str(user_tg_username))})" if user_tg_username else ""
        univer_part = f"\n🏫 ВУЗ: {html.escape(user_p.major or 'Не указан')}" if user_p else ""

        dev_text = "Не определено"
        if device_info:
            try:
                dev_data = json.loads(device_info) if isinstance(device_info, str) else device_info
                platform = dev_data.get("platform", "web")
                res = f"{dev_data.get('screen_width', '?')}x{dev_data.get('screen_height', '?')}"
                tg_v = dev_data.get("tg_version", "")
                dev_text = f"{platform.upper()} (Экран {res}, TG: {tg_v})"
            except Exception:
                dev_text = str(device_info)[:60]

        domain = (settings.DOMAIN or "https://stud-match.ru").rstrip("/")
        alert_text = (
            f"📩 <b>Новое обращение в поддержку #{str(ticket.id)[:8]}</b>\n\n"
            f"👤 <b>Пользователь:</b> {html.escape(user_name)}{username_part} (<code>{student.id}</code>){univer_part}\n"
            f"🏷️ <b>Категория:</b> {cat_title}\n"
            f"📱 <b>Девайс:</b> {html.escape(dev_text)}\n\n"
            f"📝 <b>Сообщение:</b>\n{html.escape(ticket.message)}\n\n"
            f"🔗 <a href='{domain}/admin/support'>Открыть в веб-админке</a>"
        )

        for adm_id in settings.admin_ids:
            try:
                await send_message_to_user(adm_id, alert_text, db=db, disable_web_page_preview=True)
            except Exception as send_err:
                logger.warning(f"Failed to send support alert to admin {adm_id}: {send_err}")
    except Exception as e:
        logger.warning(f"Error in support ticket notification: {e}")

    return {
        "status": "ok",
        "ticket": {
            "id": str(ticket.id),
            "category": ticket.category,
            "message": ticket.message,
            "screenshot_url": ticket.screenshot_url,
            "status": ticket.status.value,
            "created_at": ticket.created_at.strftime("%d.%m.%Y %H:%M") if ticket.created_at else "",
        }
    }


# ─── API: Администрирование поддержки в Superadmin Hub ─────────
@router.get("/api/webapp/admin/support/tickets")
async def webapp_admin_get_support_tickets(
    admin: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
    status: Optional[str] = Query(None),
):
    """Список тикетов для мобильного Superadmin Hub."""
    query = (
        select(SupportTicket)
        .options(
            selectinload(SupportTicket.user).selectinload(User.profile),
        )
        .order_by(SupportTicket.created_at.desc())
        .limit(50)
    )
    if status and status in ("open", "in_progress", "resolved", "closed"):
        query = query.where(SupportTicket.status == TicketStatus(status))

    res = await db.execute(query)
    tickets = res.scalars().all()
    items = []
    for t in tickets:
        u_name = t.user.profile.name if (t.user and t.user.profile) else f"ID {t.user_id}"
        items.append({
            "id": str(t.id),
            "user_id": t.user_id,
            "user_name": u_name,
            "user_username": t.user.tg_username if t.user else None,
            "category": t.category,
            "message": t.message,
            "screenshot_url": t.screenshot_url,
            "device_info": t.device_info,
            "status": t.status.value if hasattr(t.status, "value") else str(t.status),
            "admin_reply": t.admin_reply,
            "created_at": t.created_at.strftime("%d.%m %H:%M") if t.created_at else "",
        })
    return {"status": "ok", "tickets": items}


class AdminTicketReplyRequest(BaseModel):
    reply: str
    status: str = "resolved"  # open, in_progress, resolved, closed


@router.post("/api/webapp/admin/support/tickets/{ticket_id}/reply")
async def webapp_admin_reply_support_ticket(
    ticket_id: str,
    payload: AdminTicketReplyRequest,
    admin: User = Depends(require_superadmin),
    db: AsyncSession = Depends(get_db),
):
    """Ответ на тикет из Superadmin Hub с отправкой в Telegram пользователю."""
    try:
        rep_uuid = uuid.UUID(ticket_id)
    except Exception:
        raise HTTPException(status_code=400, detail="Неверный ID тикета")

    ticket = await db.get(SupportTicket, rep_uuid)
    if not ticket:
        raise HTTPException(status_code=404, detail="Тикет не найден")

    ticket.admin_reply = payload.reply.strip()
    if payload.status in ("open", "in_progress", "resolved", "closed"):
        ticket.status = TicketStatus(payload.status)
    if ticket.status in (TicketStatus.resolved, TicketStatus.closed):
        ticket.resolved_at = datetime.now(timezone.utc)
    ticket.updated_at = datetime.now(timezone.utc)
    await db.commit()

    if payload.reply.strip():
        try:
            from bot.utils.multi_bot import send_message_to_user
            cat_names = {
                "bug": "🐛 Ошибка / Баг",
                "feature": "💡 Идея / Предложение",
                "question": "❓ Вопрос по работе",
                "account": "👤 Профиль / ВУЗ",
                "other": "💬 Другое обращение",
            }
            cat_title = html.escape(cat_names.get(ticket.category, ticket.category or "other"))
            status_labels = {
                "open": "🟡 Открыто",
                "in_progress": "🔵 В работе",
                "resolved": "🟢 Решено",
                "closed": "⚫ Закрыто",
            }
            st_text = status_labels.get(ticket.status.value, ticket.status.value)
            msg_text = (
                f"💬 <b>Ответ службы заботы StudMatch</b>\n\n"
                f"<i>По вашему обращению #{str(ticket.id)[:8]} ({cat_title}):</i>\n\n"
                f"{html.escape(payload.reply.strip())}\n\n"
                f"Статус: <b>{st_text}</b>"
            )
            await send_message_to_user(ticket.user_id, msg_text, db=db)
        except Exception as send_err:
            logger.warning(f"Failed to send ticket reply to student {ticket.user_id}: {send_err}")

    return {"status": "ok"}





# ─── Хосты, разрешённые для редиректа медиа-прокси ──────────
# (SSRF-защита: только Telegram CDN, никаких произвольных URL)
_ALLOWED_PHOTO_HOSTS: frozenset = frozenset({
    "api.telegram.org",
    "cdn.telegram.org",
    "cdn1.telegram.org",
    "cdn2.telegram.org",
    "cdn3.telegram.org",
    "cdn4.telegram.org",
    "cdn5.telegram.org",
})

# Белый список content-type для изображений (Content-Type sniffing защита)
_SAFE_IMAGE_TYPES: frozenset = frozenset({
    "image/jpeg", "image/png", "image/webp", "image/gif", "image/avif",
})

# Максимальный размер файла для скачивания через прокси (OOM-защита)
_MAX_PHOTO_BYTES: int = 10 * 1024 * 1024  # 10 MB

# Базовая директория для статики — Path Traversal защита
_STATIC_BASE: str = os.path.abspath("web/static")


_TG_FILE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{16,256}$")


# ─── Медиа-прокси: отдача фото из Telegram Bot API ───────────
@router.get("/api/webapp/photo/{file_id:path}")
async def webapp_photo_proxy(file_id: str, request: Request):
    """
    Безопасный медиа-прокси с дисковым кэшированием и rate limiting (API-H3).
    Исправлены: SSRF, Path Traversal, Content-Type sniffing, OOM, URL injection.
    """
    if not file_id or file_id.strip().lower() in ("none", "null", "undefined", ""):
        return RedirectResponse(DEFAULT_FALLBACK_AVATAR, status_code=307)

    # Rate limit по IP (60 запросов за 10 секунд)
    client_ip = (request.client.host if request.client else "unknown")
    ip_bucket = int(hashlib.md5(client_ip.encode("utf-8")).hexdigest()[:8], 16)
    await check_webapp_rate_limit(ip_bucket, "photo_proxy", limit=60, window_seconds=10.0)

    # ── 1. Внешняя ссылка: строгий allowlist хостов (SSRF-защита) ──
    if file_id.startswith(("http://", "https://")):
        from urllib.parse import urlparse
        try:
            parsed = urlparse(file_id)
            hostname = (parsed.hostname or "").lower()
            if hostname in _ALLOWED_PHOTO_HOSTS:
                return RedirectResponse(file_id, status_code=307)
            # Неизвестный хост — блокируем
            logger.warning(f"[SECURITY] Blocked SSRF attempt via photo proxy: host={hostname!r} file_id={file_id[:80]!r}")
        except Exception:
            pass
        return RedirectResponse(DEFAULT_FALLBACK_AVATAR, status_code=307)

    # ── 2. Локальный путь: Path Traversal защита ──────────────────
    if file_id.startswith(("static/", "uploads/", "web/")):
        # Убираем ведущие слэши и префикс «web/»
        relative = file_id.lstrip("/")
        if not relative.startswith("web/"):
            relative = os.path.join("web", relative)
        # Канонизируем и проверяем, что путь остаётся ВНУТРИ web/static/
        full_path = os.path.abspath(relative)
        if not full_path.startswith(_STATIC_BASE + os.sep) and full_path != _STATIC_BASE:
            logger.warning(f"[SECURITY] Blocked Path Traversal attempt: file_id={file_id!r} resolved={full_path!r}")
            return RedirectResponse(DEFAULT_FALLBACK_AVATAR, status_code=307)
        if os.path.isfile(full_path):
            return FileResponse(full_path, media_type="image/jpeg",
                                headers={"Cache-Control": "public, max-age=604800"})
        return RedirectResponse(DEFAULT_FALLBACK_AVATAR, status_code=307)

    # ── 3. Валидация формата Telegram file_id (отсеиваем мусор до обращения к Telegram API) ──
    clean_file_id = file_id.strip()
    if not _TG_FILE_ID_RE.match(clean_file_id):
        return RedirectResponse(DEFAULT_FALLBACK_AVATAR, status_code=307)

    # Проверяем дисковый кэш
    file_hash = hashlib.md5(clean_file_id.encode("utf-8")).hexdigest()
    cached_file = os.path.join(PHOTO_CACHE_DIR, f"{file_hash}.jpg")

    # Обложка, миниатюра и просмотр одного фото могут запрашиваться одновременно.
    lock = _photo_fetch_locks.setdefault(file_hash, asyncio.Lock())
    async with lock:
        cache_headers = {"Cache-Control": "public, max-age=604800"}
        cached_type = await asyncio.to_thread(_gallery_image_type, cached_file)
        if cached_type:
            return FileResponse(cached_file, media_type=cached_type, headers=cache_headers)

        encoded_file_id = quote(clean_file_id, safe="")
        async with aiohttp.ClientSession() as session:
            for token in settings.all_bot_tokens:
                lookup = f"https://api.telegram.org/bot{token}/getFile?file_id={encoded_file_id}"
                path = await _telegram_photo_get(session, lookup, download=False)
                if not path:
                    continue
                url = f"https://api.telegram.org/file/bot{token}/{path}"
                image = await _telegram_photo_get(session, url, download=True)
                if not image:
                    continue
                content, media_type = image
                await _cache_gallery_photo(cached_file, content)
                return Response(content=content, media_type=media_type, headers=cache_headers)

    # Редирект на маскота выглядит для <img> как успех и не даёт повторить загрузку.
    return Response(status_code=503, headers={"Cache-Control": "no-store", "Retry-After": "1"})


_photo_fetch_locks: WeakValueDictionary[str, asyncio.Lock] = WeakValueDictionary()


def _gallery_image_type(source: Union[str, bytes]) -> Optional[str]:
    """Проверяем и новые ответы, и старый кэш: ненулевой файл может быть оборван."""
    try:
        with (open(source, "rb") if isinstance(source, str) else io.BytesIO(source)) as stream:
            size = stream.seek(0, os.SEEK_END)
            if not 0 < size <= _MAX_PHOTO_BYTES:
                return None
            stream.seek(0)
            # В некоторых сборках Pillow отсутствует декодер AVIF.
            if stream.read(12)[4:] in (b"ftypavif", b"ftypavis"):
                return "image/avif"
            stream.seek(0)
            with Image.open(stream) as image:
                mime = image.get_format_mimetype()
                if mime not in _SAFE_IMAGE_TYPES:
                    return None
                if mime == "image/jpeg":
                    # Pillow.verify() у JPEG не проверяет маркер конца изображения.
                    stream.seek(-2, os.SEEK_END)
                    if stream.read(2) != b"\xff\xd9":
                        image.load()
                else:
                    image.verify()
                return mime
    except (OSError, ValueError, SyntaxError, Image.DecompressionBombError):
        return None


async def _telegram_photo_get(session: aiohttp.ClientSession, url: str, *, download: bool):
    """Повторяем только сбойный этап один раз. Не повторяем постоянные ошибки file_id."""
    timeout = aiohttp.ClientTimeout(total=8 if download else 5)
    for attempt in range(2):
        delay = 0.25
        try:
            async with session.get(url, timeout=timeout) as resp:
                if resp.status == 200:
                    if not download:
                        data = await resp.json()
                        return (data.get("result") or {}).get("file_path") if data.get("ok") else None
                    if int(resp.headers.get("Content-Length", 0)) > _MAX_PHOTO_BYTES:
                        return None
                    content = await resp.read()
                    if len(content) > _MAX_PHOTO_BYTES:
                        return None
                    if content:
                        raw_ct = resp.headers.get("Content-Type", "image/jpeg").split(";")[0].strip().lower()
                        if raw_ct != "application/octet-stream" and raw_ct not in _SAFE_IMAGE_TYPES:
                            return None
                        mime = await asyncio.to_thread(_gallery_image_type, content)
                        if mime:
                            return content, mime
                elif resp.status == 429:
                    retry = resp.headers.get("Retry-After")
                    if not retry and not download:
                        data = await resp.json()
                        retry = (data.get("parameters") or {}).get("retry_after")
                    delay = max(1, int(retry or 1))
                    if delay > 2:
                        return None
                elif resp.status != 408 and resp.status < 500:
                    return None
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError, OSError) as exc:
            logger.debug("Telegram photo %s: %s", "download" if download else "lookup", type(exc).__name__)
        if not attempt:
            await asyncio.sleep(delay)
    return None


async def _cache_gallery_photo(path: str, content: bytes) -> None:
    # Другие процессы не должны читать недописанную фотографию.
    temp = f"{path}.{uuid.uuid4().hex}.tmp"
    try:
        async with aiofiles.open(temp, "wb") as f:
            await f.write(content)
        os.replace(temp, path)
    except OSError as exc:
        logger.warning("Не удалось записать кэш фото: %s", type(exc).__name__)
    finally:
        try:
            os.unlink(temp)
        except OSError:
            pass


# ═════════════════════════════════════════════════════════════════
# ВНУТРЕННЯЯ ЭКОНОМИКА И МАГАЗИН (Telegram Mini App API)
# ═════════════════════════════════════════════════════════════════
import time

_economy_rate_limiter: Dict[Tuple[int, str], float] = {}

def check_economy_rate_limit(user_id: int, action: str, min_interval: float = 0.5) -> bool:
    """
    Проверяет частоту запросов пользователя для экономических действий (in-memory fallback / unit tests).
    Возвращает True если запрос разрешен, False если слишком частый.
    """
    if os.environ.get("PYTEST_CURRENT_TEST") or os.getenv("TESTING", "false").lower() == "true":
        return True
    now = time.monotonic()
    key = (user_id, action)
    last_time = _economy_rate_limiter.get(key, 0.0)
    if now - last_time < min_interval:
        return False
    _economy_rate_limiter[key] = now
    if len(_economy_rate_limiter) > 10000:
        cutoff = now - 60.0
        for k in list(_economy_rate_limiter.keys()):
            if _economy_rate_limiter[k] < cutoff:
                del _economy_rate_limiter[k]
    return True


async def check_economy_rate_limit_async(user_id: int, action: str, min_interval: float = 0.5) -> bool:
    """
    API-M4: Распределённый Redis rate limiter для экономических эндпоинтов с fallback на in-memory.
    """
    if os.environ.get("PYTEST_CURRENT_TEST") or os.getenv("TESTING", "false").lower() == "true":
        return True
    try:
        from bot.utils.dynamic_settings import get_redis_client
        r = get_redis_client()
        if r is not None:
            px_ms = max(100, int(min_interval * 1000))
            acquired = await r.set(f"ratelimit:econ:{user_id}:{action}", "1", px=px_ms, nx=True)
            return bool(acquired)
    except Exception:
        pass
    return check_economy_rate_limit(user_id, action, min_interval)


class ShopQuote(BaseModel):
    expected_price: StrictInt | None = Field(None, gt=0)
    request_id: uuid.UUID | None = None


class BuyShopItemRequest(ShopQuote):
    item_code: str = Field(..., max_length=64)


class ClaimQuestRequest(BaseModel):
    quest_key: str = Field(..., max_length=64)


class EquipFrameRequest(BaseModel):
    frame_code: Optional[str] = Field(None, max_length=64)


class CreatePackPaymentRequest(ShopQuote):
    expected_bundle: str = Field("", max_length=12)
    expected_credits: StrictInt | None = Field(None, gt=0)
    pack_code: str = Field(..., max_length=64)


class CheckPaymentStatusRequest(BaseModel):
    payment_id: str = Field(..., max_length=64)


class SpinWheelRequest(BaseModel):
    use_paid: bool = False


class SendGiftRequest(BaseModel):
    recipient_id: int
    gift_code: str = Field(..., max_length=64)
    message: Optional[str] = Field(None, max_length=200)
    is_anonymous: bool = False


@router.get("/api/webapp/economy/overview")
async def webapp_economy_overview(
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """
    Сводная информация по экономике: баланс 🎓, стрик 🔥, дейлики, инвентарь.
    """
    from database.crud import (
        get_user,
        get_or_create_daily_quests,
        get_user_inventory,
        DEFAULT_DAILY_QUESTS_CONFIG,
        STREAK_REWARDS_MAP, stipend_day,
        check_user_can_buy_starter_pack,
    )
    from bot.services.economy_service import get_frame_title
    from services.shop_catalog import packages
    from database.crud import MSK_TZ, _to_utc_aware

    user = await get_user(db, student.id) or student
    day = stipend_day(user)
    streak, can_claim_streak = day.streak, day.can_claim
    now = day.now
    local_now = now.astimezone(MSK_TZ)
    reset = local_now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=1)
    cycle_day, today_reward = day.cycle_day, day.reward

    is_premium = bool(user.is_premium)
    quest_multiplier = 3 if is_premium else 1

    # Задания (Дейлики)
    quests = await get_or_create_daily_quests(db, user.id)
    cfg_map = {c["key"]: c for c in DEFAULT_DAILY_QUESTS_CONFIG}

    quests_data = []
    for q in quests:
        cfg = cfg_map.get(q.quest_key, {})
        is_completed = (q.current_progress >= q.target_progress)
        base_rew = cfg.get("reward", q.reward_credits)
        quests_data.append({
            "key": q.quest_key,
            "quest_key": q.quest_key,
            "title": cfg.get("title", q.quest_key),
            "description": cfg.get("description", ""),
            "icon": cfg.get("icon", "📋"),
            "current_progress": q.current_progress,
            "target_progress": q.target_progress,
            "target_count": q.target_progress,
            "reward_credits": q.reward_credits,
            "base_reward": base_rew,
            "is_premium_boosted": is_premium,
            "reward_multiplier": quest_multiplier,
            "is_claimed": q.is_claimed,
            "is_completed": is_completed,
            "is_ready": (is_completed and not q.is_claimed),
        })

    # Постоянные задания (Ачивки и вехи)
    from database.crud import get_or_create_permanent_quests, DEFAULT_PERMANENT_QUESTS_CONFIG
    perm_quests = await get_or_create_permanent_quests(db, user.id)
    perm_cfg_map = {c["key"]: c for c in DEFAULT_PERMANENT_QUESTS_CONFIG}

    perm_quests_data = []
    for pq in perm_quests:
        cfg = perm_cfg_map.get(pq.quest_key, {})
        is_completed = (pq.current_progress >= pq.target_progress)
        base_rew = cfg.get("reward_credits", pq.reward_credits)
        perm_quests_data.append({
            "key": pq.quest_key,
            "quest_key": pq.quest_key,
            "title": cfg.get("title", pq.quest_key),
            "description": cfg.get("description", ""),
            "icon": cfg.get("icon", "🏆"),
            "current_progress": pq.current_progress,
            "target_progress": pq.target_progress,
            "reward_credits": pq.reward_credits,
            "base_reward": base_rew,
            "is_premium_boosted": is_premium,
            "reward_multiplier": quest_multiplier,
            "reward_badge": pq.reward_badge,
            "is_claimed": pq.is_claimed,
            "is_completed": is_completed,
            "is_ready": (is_completed and not pq.is_claimed),
        })

    # Инвентарь
    inventory_items = await get_user_inventory(db, user.id)
    from database.crud import get_shop_catalog, DEFAULT_CAMPUS_GIFTS, LEGACY_GIFTS_MAP, get_gift_image_url
    catalog_items = await get_shop_catalog(db, only_active=False)
    catalog_map = {it.code: it for it in catalog_items}

    inv_data = []
    for item in inventory_items:
        it_info = catalog_map.get(item.item_code)
        gift_meta = next((g for g in DEFAULT_CAMPUS_GIFTS if g["code"] == item.item_code), None) or LEGACY_GIFTS_MAP.get(item.item_code)

        if gift_meta:
            item_title = gift_meta.get("title", item.item_code)
            item_icon = gift_meta.get("icon", "🎁")
            item_type = "gift"
            image_url = get_gift_image_url(item.item_code)
            is_collectible = bool(gift_meta.get("is_collectible", False))
            badge = gift_meta.get("badge")
            desc = gift_meta.get("description", "Подарок Telegram — можно подарить другу или мэтчу")
            exchange_credits = gift_meta.get("exchange_credits", 20)
            is_gift = True
        elif it_info:
            item_title = it_info.title
            item_icon = it_info.icon
            item_type = it_info.category
            image_url = getattr(it_info, "image_url", None)
            is_collectible = False
            badge = None
            desc = it_info.description or ""
            exchange_credits = None
            is_gift = False
        else:
            is_frame = item.item_code.startswith("frame_")
            item_title = get_frame_title(item.item_code) or item.item_code
            item_icon = "🖼️" if is_frame else "🎒"
            item_type = "cosmetic" if is_frame else "consumable"
            image_url = None
            is_collectible = False
            badge = None
            desc = ""
            exchange_credits = None
            is_gift = False

        inv_data.append({
            "item_code": item.item_code,
            "title": item_title,
            "icon": item_icon,
            "item_type": item_type,
            "quantity": item.quantity,
            "is_equipped": bool(user.equipped_frame == item.item_code) if item.item_code.startswith("frame_") else bool(item.is_equipped),
            "expires_at": item.expires_at.isoformat() if item.expires_at else None,
            "image_url": image_url,
            "is_gift": is_gift,
            "is_collectible": is_collectible,
            "badge": badge,
            "description": desc,
            "exchange_credits": exchange_credits,
        })

    # Пакеты зачётов за рубли и проверка доступности стартового набора
    can_buy_starter = await check_user_can_buy_starter_pack(db, user.id)
    packages_data = []
    for p in await packages(db):
        is_starter = p.get("is_starter", False)
        is_avail = can_buy_starter if is_starter else True
        packages_data.append({
            "code": p["code"],
            "title": p["title"],
            "credits": p["credits"],
            "bonus": p["bonus"],
            "total_credits": p["credits"] + p["bonus"],
            "price": p["price"],
            "bundle": p.get("bundle", ""), "bundle_title": p.get("bundle_title", ""),
            "regular_price": p.get("regular_price", p["price"]), "on_sale": p.get("on_sale", False), "change_at": p.get("change_at"),
            "icon": p.get("icon", "🎓"),
            "badge": p.get("badge"),
            "short_desc": p.get("short_desc", ""),
            "perks": p.get("perks", []),
            "is_starter": is_starter,
            "one_time": p.get("one_time", False),
            "is_available": is_avail,
        })

    from database.crud import get_fortune_wheel_status
    wheel_status = await get_fortune_wheel_status(db, user.id)
    from database.project_boost import PLANS

    return {
        "status": "success",
        "ok": True,
        "is_premium": is_premium,
        "server_time": now.isoformat(),
        "next_quest_reset_at": reset.astimezone(timezone.utc).isoformat(),
        "premium_expires": _to_utc_aware(user.premium_until).isoformat() if is_premium and user.premium_until else None,
        "project_rates": {k: list(PLANS[k]) for k in ('three','plus','bonus')},
        "quest_multiplier": quest_multiplier,
        "credits_balance": user.credits_balance or 0,
        "superlike_balance": user.superlike_balance or 0,
        "streak_days": streak,
        "streak_freeze_count": user.streak_freeze_count or 0,
        "equipped_frame": user.equipped_frame,
        "equipped_frame_title": get_frame_title(user.equipped_frame),
        "can_claim_streak": can_claim_streak,
        "streak_day": cycle_day,
        "streak_rewards": list(STREAK_REWARDS_MAP.values()),
        "boost_expires": _to_utc_aware(user.boost_until).isoformat() if user.boost_until else None,
        "today_streak_reward": today_reward,
        "daily_quests": quests_data,
        "quests": quests_data,
        "permanent_quests": perm_quests_data,
        "inventory": inv_data,
        "has_bought_starter_pack": bool(getattr(user, "has_bought_starter_pack", False)),
        "can_buy_starter": can_buy_starter,
        "credit_packages": packages_data,
        "packages": packages_data,
        "wheel_status": wheel_status,
        "rewind_count": next((it.quantity for it in inventory_items if it.item_code == "rewind"), 0),
    }


@router.post("/api/webapp/economy/streak/claim")
async def webapp_claim_streak(
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Забрать ежедневную стипендию."""
    if not await check_economy_rate_limit_async(student.id, "streak_claim", 1.0):
        return {"status": "error", "ok": False, "message": "Слишком много запросов. Попробуйте через секунду.", "detail": "Rate limit exceeded"}

    from database.crud import claim_daily_streak
    success, msg, new_streak, reward = await claim_daily_streak(db, student.id)
    if not success:
        return {"status": "error", "ok": False, "message": msg, "detail": msg}

    return {
        "status": "success",
        "ok": True,
        "message": msg,
        "new_streak": new_streak,
        "streak_days": new_streak,
        "reward_credits": reward,
    }


class ClaimStreakMilestoneRequest(BaseModel):
    milestone_day: int


@router.get("/api/webapp/streak/status")
async def webapp_streak_status(
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Возвращает актуальный статус для виджета и модалки Streak Hub."""
    data = await get_streak_hub_data(db, student.id)
    return {"status": "success", "ok": True, **data}


@router.post("/api/webapp/streak/repair")
async def webapp_streak_repair(
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Отработка долга: восстановление сгоревшей серии за 25 🎓 в течение 48ч."""
    if not await check_economy_rate_limit_async(student.id, "streak_repair", 1.0):
        return {"status": "error", "ok": False, "message": "Слишком много запросов. Попробуйте через секунду.", "detail": "Rate limit exceeded"}

    success, msg, streak_days = await repair_broken_streak(db, student.id)
    if not success:
        return {"status": "error", "ok": False, "message": msg, "detail": msg}

    return {"status": "success", "ok": True, "message": msg, "streak_days": streak_days}


@router.post("/api/webapp/streak/freeze/buy")
async def webapp_streak_freeze_buy(
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Покупка «Справки от врача» 🩺 в слот защиты (макс 2 шт., 15 🎓)."""
    if not await check_economy_rate_limit_async(student.id, "streak_freeze_buy", 1.0):
        return {"status": "error", "ok": False, "message": "Слишком много запросов. Попробуйте через секунду.", "detail": "Rate limit exceeded"}

    success, msg, freeze_count = await buy_streak_freeze(db, student.id)
    if not success:
        return {"status": "error", "ok": False, "message": msg, "detail": msg}

    return {"status": "success", "ok": True, "message": msg, "freeze_count": freeze_count}


@router.post("/api/webapp/streak/milestone/claim")
async def webapp_streak_milestone_claim(
    req: ClaimStreakMilestoneRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Получение награды за веху Клуба ударников (3, 7, 14, 30 дней)."""
    if not await check_economy_rate_limit_async(student.id, f"streak_milestone_{req.milestone_day}", 1.0):
        return {"status": "error", "ok": False, "message": "Слишком много запросов. Попробуйте через секунду.", "detail": "Rate limit exceeded"}

    success, msg, reward_data = await claim_streak_milestone(db, student.id, req.milestone_day)
    if not success:
        return {"status": "error", "ok": False, "message": msg, "detail": msg}

    return {"status": "success", "ok": True, "message": msg, "reward_data": reward_data}


@router.post("/api/webapp/economy/quests/claim")
async def webapp_claim_quest(
    req: ClaimQuestRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Забрать награду за выполненный дейлик."""
    if not await check_economy_rate_limit_async(student.id, f"quest_{req.quest_key}", 0.5):
        return {"status": "error", "ok": False, "message": "Слишком много запросов. Попробуйте через секунду.", "detail": "Rate limit exceeded"}

    from database.crud import claim_daily_quest, get_user
    success, msg, reward = await claim_daily_quest(db, student.id, req.quest_key)
    if not success:
        return {"status": "error", "ok": False, "message": msg, "detail": msg}

    u = await get_user(db, student.id)
    return {
        "status": "success",
        "ok": True,
        "message": msg,
        "reward_credits": reward,
        "new_balance": u.credits_balance or 0 if u else 0,
    }


@router.post("/api/webapp/economy/permanent-quests/claim")
async def webapp_claim_permanent_quest(
    req: ClaimQuestRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Забрать награду за выполненное постоянное задание (ачивку)."""
    if not await check_economy_rate_limit_async(student.id, f"perm_quest_{req.quest_key}", 0.5):
        return {"status": "error", "ok": False, "message": "Слишком много запросов. Попробуйте через секунду.", "detail": "Rate limit exceeded"}

    from database.crud import claim_permanent_quest, get_user
    success, msg, reward, badge, new_bal = await claim_permanent_quest(db, student.id, req.quest_key)
    if not success:
        return {"status": "error", "ok": False, "message": msg, "detail": msg}

    return {
        "status": "success",
        "ok": True,
        "message": msg,
        "reward_credits": reward,
        "reward_badge": badge,
        "new_balance": new_bal,
    }


@router.get('/api/webapp/economy/wallet')
async def shop_wallet(mode: str = Query('credits', pattern='^(payments|credits)$'), offset: int = Query(0, ge=0),
                      student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from services.shop_wallet import history
    return await history(db, student, mode, offset)


@router.get("/api/webapp/economy/shop/catalog")
async def webapp_shop_catalog(
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Каталог товаров магазина для WebApp витрины."""
    from database.crud import get_shop_catalog
    items = await get_shop_catalog(db, only_active=True)

    catalog_data = []
    for it in items:
        catalog_data.append({
            "id": it.id,
            "code": it.code,
            "title": it.title,
            "description": it.description,
            "category": it.category,
            "price_credits": it.price_credits,
            "price_rub": it.price_rub,
            "icon": it.icon,
            "bonus_type": it.bonus_type,
            "bonus_value": it.bonus_value,
            "duration_days": it.duration_days,
            "can_afford": (student.credits_balance or 0) >= it.price_credits,
        })

    return {
        "status": "success",
        "ok": True,
        "user_credits": student.credits_balance or 0,
        "items": catalog_data,
    }


@router.post("/api/webapp/economy/shop/buy")
async def webapp_shop_buy(
    req: BuyShopItemRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Покупка товара в магазине через WebApp за «Зачёты» 🎓."""
    if not await check_economy_rate_limit_async(student.id, "shop_buy", 0.5):
        return {"status": "error", "ok": False, "message": "Слишком много запросов. Попробуйте через секунду.", "detail": "Rate limit exceeded"}

    from database.crud import buy_shop_item_with_credits, get_user, get_shop_item
    item = await get_shop_item(db, req.item_code)
    item_title = item.title if item else req.item_code
    if req.expected_price is None or req.request_id is None:
        return {'status': 'error', 'ok': False, 'message': 'Обновите магазин и подтвердите стоимость заново.'}
    success, msg = await buy_shop_item_with_credits(db, student.id, req.item_code,
        expected_price=req.expected_price, request_id=req.request_id)
    if not success:
        return {"status": "error", "ok": False, "message": msg, "detail": msg}

    u = await get_user(db, student.id)
    return {
        "status": "success",
        "ok": True,
        "message": msg,
        "item_title": item_title,
        "new_balance": u.credits_balance or 0 if u else 0,
    }


@router.post("/api/webapp/economy/inventory/frame")
async def webapp_equip_frame(
    req: EquipFrameRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Надеть/снять рамку профиля."""
    from database.crud import equip_profile_frame
    success = await equip_profile_frame(db, student.id, req.frame_code)
    if not success:
        return {"status": "error", "ok": False, "message": "Не удалось применить оформление."}

    return {"status": "success", "ok": True, "equipped_frame": req.frame_code}


async def _notify_gift_recipient_bg(
    recipient_id: int,
    text: str,
    source_bot_id: Optional[int] = None,
) -> None:
    """Отправляет Telegram-уведомление о подарке в фоне через бота-источника получателя."""
    try:
        from bot.utils.multi_bot import send_message_to_user
        from database.alert_center import immediate
        async with AsyncSessionLocal() as db:
            if await immediate(db, recipient_id, 'gifts'):
                await send_message_to_user(recipient_id, text, source_bot_id=source_bot_id, db=db)
    except Exception as e:
        logger.warning(f"Failed to send gift Telegram notification to {recipient_id}: {e}")


@router.post("/api/webapp/economy/payments/create-pack")
async def webapp_create_pack_payment(
    req: CreatePackPaymentRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """
    Создать ссылку на оплату пакета зачётов за рубли через ЮКассу.
    Строго валидирует лимит на покупку стартового набора (не более 1 раза).
    """
    await check_webapp_rate_limit(student.id, "create_pack_payment", limit=3, window_seconds=10.0)

    from services.shop_checkout import create
    if None in (req.expected_price, req.request_id, req.expected_credits):
        return {'status': 'error', 'ok': False, 'message': 'Старый тариф недоступен. Обновите магазин.'}
    return await create(db, student.id, req.pack_code, req.expected_price, req.request_id, req.expected_credits, expected_bundle=req.expected_bundle)


@router.get('/api/webapp/economy/shop/lookup')
async def webapp_shop_lookup(request_id: uuid.UUID, response: Response,
                             student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from services.shop_checkout import lookup
    response.headers['Cache-Control'] = 'private, no-store'
    return await lookup(db, student.id, request_id)


@router.get('/api/webapp/economy/payments/pending')
async def webapp_pending_payments(student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from services.shop_checkout import pending
    return {'status': 'success', 'ok': True, 'payments': await pending(db, student.id)}


@router.post('/api/webapp/economy/payments/check-status')
async def webapp_check_payment_status(req: CheckPaymentStatusRequest, student: User = Depends(get_current_student),
                                      db: AsyncSession = Depends(get_db)):
    from services.shop_checkout import check
    await check_webapp_rate_limit(student.id, 'shop_status', limit=30, window_seconds=30.0)
    try:
        key = uuid.UUID(req.payment_id)
    except ValueError:
        return {'status': 'error', 'ok': False, 'message': 'Неверный номер платежа'}
    return await check(db, student.id, str(key))


# ═════════════════════════════════════════════════════════════════
# 🎲 КОЛЕСО ФОРТУНЫ («СЧАСТЛИВЫЙ БИЛЕТ») И 🎁 ПОДАРКИ КАМПУСА
# ═════════════════════════════════════════════════════════════════

from services.market_growth import Touch, track


@router.post('/api/webapp/economy/market-events')
async def record_market_event(event: Touch, student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    await check_webapp_rate_limit(student.id, 'market_events', limit=90, window_seconds=60.0)
    await track(db, student, event)
    return {'status': 'success'}


@router.get('/api/webapp/economy/wheel/history')
async def wheel_history(before: int | None = Query(None, gt=0), student: User = Depends(get_current_student),
                        db: AsyncSession = Depends(get_db)):
    from database.models import WheelWin
    from database.project_boost import utc
    from sqlalchemy import select
    query = select(WheelWin).where(WheelWin.user_id == student.id)
    if before:
        query = query.where(WheelWin.id < before)
    rows = (await db.scalars(query.order_by(WheelWin.id.desc()).limit(13))).all()
    return dict(status='success', more=len(rows)>12, rows=[dict(id=x.id, code=x.code, title=x.title,
                cost=x.cost, date=utc(x.created_at).isoformat()) for x in rows[:12]])


@router.get("/api/webapp/economy/wheel/status")
async def webapp_wheel_status(
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Статус Колеса Фортуны (Счастливый билет)."""
    from database.crud import get_fortune_wheel_status
    st = await get_fortune_wheel_status(db, student.id)
    return {
        "status": "success",
        "ok": True,
        **st,
    }


@router.post("/api/webapp/economy/wheel/spin")
async def webapp_wheel_spin(
    req: SpinWheelRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Крутить Колесо Фортуны."""
    if not await check_economy_rate_limit_async(student.id, "wheel_spin", 1.0):
        return {"status": "error", "ok": False, "message": "Слишком много запросов. Попробуйте через секунду.", "detail": "Rate limit exceeded"}

    from database.crud import spin_fortune_wheel, get_user
    success, msg, sector_data = await spin_fortune_wheel(db, student.id, use_paid=req.use_paid)
    if not success:
        return {"status": "error", "ok": False, "message": msg, "detail": msg}

    u = await get_user(db, student.id)
    return {
        "status": "success",
        "ok": True,
        "message": msg,
        "sector": sector_data,
        "new_balance": u.credits_balance or 0 if u else 0,
        "superlike_balance": u.superlike_balance or 0 if u else 0,
        "streak_freeze_count": u.streak_freeze_count or 0 if u else 0,
    }


@router.get("/api/webapp/gifts/catalog")
async def webapp_gifts_catalog(
    response: Response = None,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Каталог подарков кампуса."""
    if response:
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
    from database.crud import get_campus_gifts_catalog
    catalog = await get_campus_gifts_catalog(db)
    return {
        "status": "success",
        "ok": True,
        "user_credits": student.credits_balance or 0,
        "gifts": catalog,
    }


@router.post("/api/webapp/gifts/send")
async def webapp_send_gift(
    req: SendGiftRequest,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Отправить подарок другому студенту."""
    if not await check_economy_rate_limit_async(student.id, "send_gift", 0.5):
        return {"status": "error", "ok": False, "message": "Слишком много запросов. Попробуйте через секунду.", "detail": "Rate limit exceeded"}

    from database.crud import send_campus_gift, get_user, get_gift_image_url
    success, msg, gift = await send_campus_gift(
        db,
        sender_id=student.id,
        recipient_id=req.recipient_id,
        gift_code=req.gift_code,
        message=req.message,
        is_anonymous=req.is_anonymous,
    )
    if not success:
        return {"status": "error", "ok": False, "message": msg, "detail": msg}

    # API-C1 & FE-H8: транслируем карточку подарка в открытый WebSocket чат, если есть мэтч
    chat_message_payload = None
    match_id_str = None
    try:
        match_res = await db.execute(
            select(Match)
            .where(
                or_(
                    and_(Match.user1_id == student.id, Match.user2_id == req.recipient_id),
                    and_(Match.user1_id == req.recipient_id, Match.user2_id == student.id),
                )
            )
            .order_by(Match.created_at.desc())
            .limit(1)
        )
        match_obj = match_res.scalar_one_or_none()
        if match_obj:
            match_id_str = str(match_obj.id)
            chat_msg_res = await db.execute(
                select(ChatMessage)
                .where(
                    and_(
                        ChatMessage.match_id == match_obj.id,
                        ChatMessage.sender_id == student.id,
                        ChatMessage.msg_type == "gift",
                    )
                )
                .order_by(ChatMessage.created_at.desc())
                .limit(1)
            )
            chat_msg = chat_msg_res.scalar_one_or_none()
            if chat_msg:
                parsed_gift_data = None
                try:
                    parsed_gift_data = json.loads(chat_msg.text)
                except Exception:
                    pass
                chat_message_payload = {
                    "id": str(chat_msg.id),
                    "sender_id": chat_msg.sender_id,
                    "text": chat_msg.text,
                    "msg_type": "gift",
                    "gift_data": parsed_gift_data,
                    "is_read": False,
                    "created_at": chat_msg.created_at.strftime("%H:%M") if chat_msg.created_at else "",
                    "date": chat_msg.created_at.strftime("%d.%m.%Y") if chat_msg.created_at else "",
                }
                await chat_manager.broadcast_to_match(match_id_str, {
                    "type": "new_message",
                    "message": chat_message_payload,
                })
    except Exception as ws_err:
        logger.warning(f"Failed to broadcast gift message to chat: {ws_err}")

    # API-C1: уведомление в Telegram через Bot(token=settings.BOT_TOKEN) + recipient.id + profile.name
    try:
        recipient = await get_user(db, req.recipient_id)
        if recipient and recipient.is_active:
            raw_sender_name = (
                (student.profile.name if (getattr(student, "profile", None) and student.profile.name) else None)
                or getattr(student, "first_name", None)
                or student.tg_username
                or "Студент"
            )
            sender_display = "Скрытый отправитель 🤫" if req.is_anonymous else html.escape(raw_sender_name)
            safe_title = html.escape(gift.gift_title or "") if gift else ""
            gift_icon = gift.gift_icon if gift else "🎁"
            text = (
                f"🎁 <b>Вам пришёл подарок в StudMatch!</b>\n\n"
                f"{gift_icon} <b>{safe_title}</b> от {sender_display}\n"
            )
            if gift and gift.message:
                safe_msg = html.escape(gift.message.strip())
                text += f"💬 <i>«{safe_msg}»</i>\n\n"
            text += "Загляните в свой профиль в приложении, чтобы посмотреть подарки!"
            task = asyncio.create_task(
                _notify_gift_recipient_bg(
                    recipient.id,
                    text,
                    source_bot_id=getattr(recipient, "source_bot_id", None),
                )
            )
            _bg_tasks.add(task)
            task.add_done_callback(_bg_tasks.discard)
    except Exception as e:
        logger.warning(f"Failed to schedule recipient gift notification: {e}")

    u = await get_user(db, student.id)
    gift_code_val = gift.gift_code if gift else req.gift_code
    return {
        "status": "success",
        "ok": True,
        "message": msg,
        "match_id": match_id_str,
        "chat_message": chat_message_payload,
        "gift": {
            "id": str(gift.id) if gift else None,
            "gift_code": gift_code_val,
            "gift_title": gift.gift_title if gift else "",
            "gift_icon": gift.gift_icon if gift else "🎁",
            "image_url": get_gift_image_url(gift_code_val),
            "message": gift.message if gift else None,
            "is_anonymous": gift.is_anonymous if gift else req.is_anonymous,
            "created_at": gift.created_at.isoformat() if gift and gift.created_at else None,
        } if gift else None,
        "new_balance": u.credits_balance or 0 if u else 0,
    }


@router.get("/api/webapp/profile/{user_id}/gifts")
async def webapp_get_user_gifts(
    user_id: int,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Список полученных подарков студента для витрины профиля."""
    from database.crud import get_user_received_gifts, get_gift_image_url, DEFAULT_CAMPUS_GIFTS, LEGACY_GIFTS_MAP
    raw_gifts = await get_user_received_gifts(db, user_id=user_id)

    gifts_data = []
    for g in raw_gifts:
        sender_name = "Скрытый отправитель 🤫" if g.is_anonymous else "Студент"
        sender_avatar = None
        if not g.is_anonymous and g.sender:
            sender_prof = getattr(g.sender, "profile", None)
            sender_name = (
                (sender_prof.name if (sender_prof and getattr(sender_prof, "name", None)) else None)
                or getattr(g.sender, "first_name", None)
                or getattr(g.sender, "tg_username", None)
                or "Студент"
            )
            if sender_prof:
                sender_avatar = resolve_photo_url(await _public_photo(db, sender_prof))

        gift_meta = next((gm for gm in DEFAULT_CAMPUS_GIFTS if gm["code"] == g.gift_code), None) or LEGACY_GIFTS_MAP.get(g.gift_code)
        is_collectible = bool(gift_meta.get("is_collectible", False)) if gift_meta else False
        exchange_credits = gift_meta.get("exchange_credits", 20) if gift_meta else 20
        badge = gift_meta.get("badge") if gift_meta else None

        gifts_data.append({
            "id": str(g.id),
            "gift_code": g.gift_code,
            "gift_title": g.gift_title,
            "gift_icon": g.gift_icon,
            "image_url": get_gift_image_url(g.gift_code),
            "message": g.message,
            "is_anonymous": g.is_anonymous,
            "is_pinned": bool(g.is_pinned),
            "is_collectible": is_collectible,
            "exchange_credits": exchange_credits,
            "badge": badge,
            "sender_id": None if g.is_anonymous else g.sender_id,
            "sender_name": sender_name,
            "sender_avatar": sender_avatar,
            "created_at": g.created_at.isoformat() if g.created_at else None,
        })

    return {
        "status": "success",
        "ok": True,
        "is_own_profile": (user_id == student.id),
        "gifts": gifts_data,
        "count": len(gifts_data),
    }


@router.post("/api/webapp/profile/gifts/{gift_id}/pin")
async def webapp_toggle_pin_gift(
    gift_id: str,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Закрепить или открепить подарок в витрине профиля."""
    from database.crud import toggle_pin_user_gift
    success, msg, is_pinned = await toggle_pin_user_gift(db, student.id, gift_id)
    if not success:
        return {"status": "error", "ok": False, "message": msg, "detail": msg}
    return {
        "status": "success",
        "ok": True,
        "message": msg,
        "is_pinned": is_pinned,
    }


@router.post("/api/webapp/profile/gifts/{gift_id}/convert")
async def webapp_convert_gift(
    gift_id: str,
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Обменять подарок из профиля обратно на зачёты 🎓 (кэшаут 80-85%)."""
    if not await check_economy_rate_limit_async(student.id, f"convert_gift_{gift_id}", 0.5):
        return {"status": "error", "ok": False, "message": "Слишком много запросов. Попробуйте через секунду.", "detail": "Rate limit exceeded"}

    from database.crud import convert_user_gift_to_credits, get_user
    success, msg, credits_added = await convert_user_gift_to_credits(db, student.id, gift_id)
    if not success:
        return {"status": "error", "ok": False, "message": msg, "detail": msg}

    u = await get_user(db, student.id)
    return {
        "status": "success",
        "ok": True,
        "message": msg,
        "credits_added": credits_added,
        "new_balance": u.credits_balance or 0 if u else 0,
    }


@router.post("/api/webapp/economy/rewind")
async def webapp_economy_rewind(
    student: User = Depends(get_current_student),
    db: AsyncSession = Depends(get_db),
):
    """Откат последнего свайпа («Шпора» 🔄)."""
    if not await check_economy_rate_limit_async(student.id, "swipe_rewind", 1.0):
        return {"status": "error", "ok": False, "message": "Слишком много запросов. Подождите секунду.", "detail": "Rate limit exceeded"}

    from database.crud import rewind_last_swipe, get_user, get_project
    from database.models import UserInventoryItem, InterestTag, ModeEnum
    from bot.services.economy_service import get_frame_title

    user_mode = student.mode or ModeEnum.dating
    res = await rewind_last_swipe(db, student.id, mode=user_mode, commit=False)
    success, msg, reverted_id = res[0], res[1], res[2]
    reverted_project_id = getattr(res, "project_id", None)

    if not success:
        return {"status": "error", "ok": False, "message": msg, "detail": msg}

    reverted_profile = None
    # API-C4: проверяем reverted_project_id ПЕРВЫМ (у проектных свайпов заполнены и to_user_id, и to_project_id!)
    if reverted_project_id:
        try:
            p_uuid = uuid.UUID(str(reverted_project_id))
            proj = await get_project(db, p_uuid)
            if proj and await life.available(db,proj) and not (proj.details or {}).get('_full'):
                founder = proj.user
                f_profile = founder.profile if founder else None
                f_photo = None
                if f_profile:
                    f_photo = resolve_photo_url(await _public_photo(db, f_profile))

                cover_url = resolve_photo_url(proj.cover_url) if proj.cover_url else None
                stage_val = proj.stage.value if hasattr(proj.stage, "value") else (proj.stage or "idea")
                founder_uni = (founder.university.short_name or founder.university.name) if (founder and founder.university) else ""

                reverted_profile = {
                    "id": str(proj.id),
                    "user_id": proj.user_id,
                    "founder_id": proj.user_id,
                    "title": proj.title,
                    "pitch": proj.pitch or "",
                    "description": proj.description or "",
                    "stage": stage_val,
                    "conditions": proj.conditions or "",
                    "required_roles": life.roles(proj),
                    "details": life.public(proj),
                    "demo_url": proj.demo_url,
                    "pitchdeck_url": proj.pitchdeck_url,
                    "cover_url": cover_url or f_photo or DEFAULT_FALLBACK_AVATAR,
                    "founder_name": f_profile.name if f_profile else "Фаундер",
                    "founder_university": founder_uni,
                    "founder_avatar": f_photo or DEFAULT_FALLBACK_AVATAR,
                    "founder": {
                        "id": founder.id if founder else None,
                        "name": f_profile.name if f_profile else "Фаундер",
                        "avatar_url": f_photo or DEFAULT_FALLBACK_AVATAR,
                        "university": founder_uni,
                        "year": f_profile.year if f_profile else None,
                    },
                    "is_project": True,
                }
        except Exception as e:
            logger.warning(f"Error loading reverted project {reverted_project_id}: {e}")
    elif reverted_id:
        target_user = await get_user(db, reverted_id)
        from database.crud import get_profile
        p = (target_user.profile if target_user else None) or (await get_profile(db, reverted_id) if reverted_id else None)
        if target_user and p:
            u = target_user

            if user_mode == ModeEnum.career:
                if p.career_avatar_file_id:
                    photos = [p.career_avatar_file_id]
                else:
                    photos = list(p.photos) if p.photos else ([p.avatar_file_id] if p.avatar_file_id else [])
            else:
                photos = list(p.photos) if p.photos else ([p.avatar_file_id] if p.avatar_file_id else [])

            cand_privacy = u.privacy if (u and "privacy" in u.__dict__) else None
            if not cand_privacy and u:
                cand_privacy = await db.scalar(select(UserPrivacy).where(UserPrivacy.user_id == u.id))

            hide_age = getattr(cand_privacy, "hide_age", False) if cand_privacy else False
            hide_course = getattr(cand_privacy, "hide_course", False) if cand_privacy else False
            priv_photos_set = set(cand_privacy.private_photos or []) if cand_privacy else set()

            photos_meta = []
            for idx, pid in enumerate(photos):
                url = resolve_photo_url(pid)
                if not url:
                    continue
                is_priv = bool(str(pid).strip() in priv_photos_set)
                safe_url = DEFAULT_FALLBACK_AVATAR if is_priv else url
                photos_meta.append({
                    "id": str(pid) if not is_priv else f"private_{idx}",
                    "url": safe_url,
                    "is_private": is_priv,
                })

            if not photos_meta:
                photos_meta = [{"id": "fallback", "url": DEFAULT_FALLBACK_AVATAR, "is_private": False}]

            photo_urls = [pm["url"] for pm in photos_meta]

            tags = []
            if p.interest_ids:
                tag_res = await db.execute(select(InterestTag).where(InterestTag.id.in_(p.interest_ids)))
                for t in tag_res.scalars().all():
                    tags.append({"id": t.id, "name": t.name, "emoji": t.emoji})

            univ_name = u.university.short_name if (u and u.university) else ""

            reverted_profile = {
                "id": p.user_id,
                "user_id": p.user_id,
                "name": p.name or "Студент",
                "age": None if hide_age else p.age,
                "year": None if hide_course else p.year,
                "hide_age": hide_age,
                "hide_course": hide_course,
                "major": p.major or "",
                "university": univ_name,
                "goal": p.goal or "",
                "custom_interests": p.custom_interests or "",
                "tags": tags,
                "photos": photo_urls,
                "photos_meta": photos_meta,
                "rating_score": round(p.rating_score or 0.0, 1),
                "is_verified": getattr(u, "email_verified", False),
                "is_premium": getattr(u, "is_premium", False),
                "equipped_frame": getattr(u, "equipped_frame", None),
                "equipped_frame_title": get_frame_title(getattr(u, "equipped_frame", None)),
                "career_goal": p.career_goal if user_mode == ModeEnum.career else None,
                "career_skills": p.career_skills if user_mode == ModeEnum.career else None,
                "career_custom_skills": p.career_custom_skills if user_mode == ModeEnum.career else None,
                "career_portfolio_url": p.career_portfolio_url if user_mode == ModeEnum.career else None,
                "career_work_format": p.career_work_format if user_mode == ModeEnum.career else None,
            }

    if not reverted_profile:
        await db.rollback()
        message = 'Карточка недоступна. Шпора не списана.'
        return {"status": "error", "ok": False, "message": message, "detail": message}

    # Подсчитываем оставшиеся шпоры
    inv_res = await db.execute(
        select(UserInventoryItem.quantity).where(
            and_(UserInventoryItem.user_id == student.id, UserInventoryItem.item_code == "rewind")
        )
    )
    rem = inv_res.scalar_one_or_none() or 0
    await db.commit()

    return {
        "status": "success",
        "ok": True,
        "message": msg,
        "reverted_profile": reverted_profile,
        "rewind_count": rem,
    }


class ScoutSetting(BaseModel):
    enabled: StrictBool


class ScoutAction(BaseModel):
    key: str = Field(pattern=r'^[A-Za-z0-9_-]{16}$')
    role: str = Field(min_length=1, max_length=100)
    action: str = Field(pattern='^(invite|skip)$')


async def _scout_call(operation):
    try:
        return await operation
    except PermissionError:
        raise HTTPException(403, 'Нет доступа') from None
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None


@router.get('/api/webapp/scouting')
async def scout_inbox(student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database import scouting
    return {'status': 'ok', **await scouting.inbox(db, student.id)}


@router.post('/api/webapp/scouting')
async def scout_opt(payload: ScoutSetting, student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database import scouting
    await _scout_call(scouting.toggle(db, student.id, payload.enabled))
    return {'status': 'ok'}


@router.get('/api/webapp/projects/{pid}/scout')
async def scout_search(pid: uuid.UUID, role: Optional[str] = None, offset: int = Query(0, ge=0),
                       student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database import scouting
    await check_webapp_rate_limit(student.id, 'scout_search', limit=5, window_seconds=1.0)
    return {'status': 'ok', **await _scout_call(scouting.search(db, student.id, pid, role, offset))}


@router.post('/api/webapp/projects/{pid}/scout')
async def scout_invite(pid: uuid.UUID, payload: ScoutAction, background_tasks: BackgroundTasks,
                       student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database import scouting
    target = await _scout_call(scouting.send(db, student.id, pid, payload.key, payload.role, payload.action))
    if target:
        background_tasks.add_task(_notify_project_founder, target)
    return {'status': 'ok'}


@router.post('/api/webapp/scouting/{ident}/{action}')
async def scout_answer(ident: uuid.UUID, action: str, student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database import scouting
    await _scout_call(scouting.answer(db, student.id, ident, action))
    return {'status': 'ok'}


class PersonalAlerts(BaseModel):
    model_config = {'extra': 'forbid'}
    mode: Optional[str] = Field(None, pattern='^(instant|daily|weekly|off)$')
    start: Optional[StrictInt] = Field(None, ge=0, le=23)
    end: Optional[StrictInt] = Field(None, ge=0, le=23)
    likes: Optional[StrictBool] = None
    matches: Optional[StrictBool] = None
    messages: Optional[StrictBool] = None
    gifts: Optional[StrictBool] = None


@router.get('/api/webapp/alert-center')
async def personal_alert_options(student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database.alert_center import settings
    return {'status': 'ok', 'options': await settings(db, student.id)}


@router.post('/api/webapp/alert-center')
async def personal_alert_save(payload: PersonalAlerts, student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database.alert_center import configure
    opts = await configure(db, student.id, **payload.model_dump(exclude_none=True))
    return {'status': 'ok', 'options': opts}


class ProjectAlertOptions(BaseModel):
    model_config = {'extra': 'forbid'}
    mode: Optional[str] = Field(None, pattern='^(instant|daily|weekly|off)$')
    start: Optional[StrictInt] = Field(None,ge=0,le=23)
    end: Optional[StrictInt] = Field(None,ge=0,le=23)
    weekly: Optional[StrictBool] = None
    recommend: Optional[StrictBool] = None
    favorites: Optional[StrictBool] = None
    ids: Optional[list[uuid.UUID]] = Field(None,max_length=100)


@router.get('/api/webapp/project-alerts')
async def project_alert_options(student: User = Depends(get_current_student),db: AsyncSession = Depends(get_db)):
    from database.project_notices import settings
    return {'status':'ok','options':await settings(db,student.id)}


@router.post('/api/webapp/project-alerts')
async def project_alert_save(payload: ProjectAlertOptions,student: User = Depends(get_current_student),db: AsyncSession = Depends(get_db)):
    from database.project_notices import configure
    opts=await configure(db,student.id,**payload.model_dump(mode='json',exclude_none=True))
    return {'status':'ok','options':opts}


class ProjectBoostRequest(BaseModel):
    model_config = {'extra': 'forbid'}
    plan: str = Field(max_length=12)
    key: uuid.UUID


@router.get('/api/webapp/projects/{project_id}/boost')
async def project_boost_options(project_id: uuid.UUID, student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database.project_boost import options
    try:
        return {'status': 'ok', **await options(db, student.id, project_id)}
    except ValueError as exc:
        raise HTTPException(403, str(exc)) from None


@router.post('/api/webapp/projects/{project_id}/boost')
async def project_boost_buy(project_id: uuid.UUID, payload: ProjectBoostRequest, student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database.project_boost import buy
    try:
        await buy(db, student.id, project_id, payload.plan, payload.key)
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(409, str(exc)) from None
    return await project_boost_options(project_id, student, db)


class ShareProject(BaseModel):
    model_config = {'extra': 'forbid'}
    target: str = Field(min_length=1, max_length=36)


@router.post('/api/webapp/projects/share')
async def share_project(payload: ShareProject, student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database import project_links as links
    try:
        token = await links.create(db, student.id, payload.target)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from None
    return {'status': 'ok', 'token': token, 'url': links.url(settings.BOT_USERNAME, token, True)}


@router.get('/api/webapp/projects/shared/{token}')
async def shared_project(token: str, student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database import project_links as links
    link = await links.resolve(db, token)
    if not link:
        raise HTTPException(404, 'Ссылка недоступна или набор завершён')
    return {'status': 'ok', 'target': link.target}


class ReputationVisibility(BaseModel):
    model_config = {'extra': 'forbid'}
    visible: StrictBool


class PeerReview(BaseModel):
    model_config = {'extra': 'forbid', 'str_strip_whitespace': True}
    target: StrictInt = Field(gt=0, le=9223372036854775807)
    score: StrictInt = Field(ge=1, le=5)
    note: str = Field(default='', max_length=400)


@router.get('/api/webapp/project-reputation')
async def my_reputation(student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database.project_reputation import mine
    return {'status': 'ok', 'reputation': await mine(db, student.id)}


@router.post('/api/webapp/project-reputation')
async def reputation_visibility(payload: ReputationVisibility, student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database.project_reputation import visibility
    await visibility(db, student.id, payload.visible)
    return await my_reputation(student, db)


@router.post('/api/webapp/projects/{project_id}/reviews')
async def review_peer(project_id: uuid.UUID, payload: PeerReview, student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database.project_reputation import review
    try:
        rid = await review(db, student.id, project_id, payload.target, payload.score, payload.note)
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(409, str(exc)) from None
    return {'status': 'ok', 'id': str(rid)}


class OrganizationSubmission(BaseModel):
    model_config = {'extra': 'forbid'}
    project_id: uuid.UUID
    representative: uuid.UUID


@router.get('/api/webapp/project-organizations')
async def organization_home(student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database.project_organizations import dashboard
    return {'status': 'ok', **await dashboard(db, student.id)}


@router.post('/api/webapp/project-organizations/submit')
async def organization_submit(payload: OrganizationSubmission, student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database.project_organizations import submit
    try:
        await submit(db, student.id, payload.project_id, payload.representative)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    return await organization_home(student, db)


@router.post('/api/webapp/project-organizations/remove/{rid}')
async def organization_remove(rid: uuid.UUID, student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database.project_organizations import decide
    try:
        await decide(db, rid, 'remove', student.id)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from None
    return await organization_home(student, db)


@router.get('/api/webapp/project-organizations/{key}/stats')
async def organization_stats(key: uuid.UUID, days: int = 14, student: User = Depends(get_current_student), db: AsyncSession = Depends(get_db)):
    from database.project_organizations import stats
    try:
        return {'status': 'ok', 'stats': await stats(db, student.id, key, days)}
    except ValueError as exc:
        raise HTTPException(403, str(exc)) from None