"""
Общие утилиты для Web: аутентификация сессий (JWT), зависимости FastAPI.
"""
import logging
import re
import time
import uuid
from datetime import datetime, timezone, timedelta
from typing import Optional, Tuple, Dict, List
import jwt
import bcrypt
import redis.asyncio as aioredis
from fastapi import Request, HTTPException, Depends
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from bot.config import settings
from database.session import AsyncSessionLocal
from database.models import Admin, AdminRole, Employer

logger = logging.getLogger(__name__)

SECRET = settings.SECRET_KEY
ALGORITHM = "HS256"
SESSION_TTL_HOURS = 8

# ─── Redis + bounded in-memory fallback for JWT revocation & login throttling ──
_auth_redis: Optional[aioredis.Redis] = None
_revoked_jtis_local: Dict[str, float] = {}
_pwd_changed_local: Dict[str, float] = {}
_login_attempts_local: Dict[str, Tuple[int, float]] = {}

_LOCAL_CACHE_MAX = 10000
LOGIN_MAX_PAIR_ATTEMPTS = 5
LOGIN_MAX_IP_ATTEMPTS = 25
LOGIN_LOCKOUT_SECONDS = 900  # 15 минут


def _get_auth_redis() -> Optional[aioredis.Redis]:
    global _auth_redis
    if _auth_redis is None:
        try:
            _auth_redis = aioredis.from_url(
                settings.REDIS_URL,
                decode_responses=True,
                socket_connect_timeout=1.0,
                socket_timeout=1.0,
            )
        except Exception as e:
            logger.debug(f"Auth Redis init failed: {e}")
            return None
    return _auth_redis


def _prune_local_map(store: Dict[str, float], now: float) -> None:
    if len(store) > _LOCAL_CACHE_MAX:
        expired = [k for k, exp_ts in store.items() if exp_ts <= now]
        for k in expired:
            store.pop(k, None)
        if len(store) > _LOCAL_CACHE_MAX:
            # Drop oldest entries if still oversized
            for k in list(store.keys())[: len(store) // 2]:
                store.pop(k, None)


def get_client_ip(request: Request) -> str:
    """Доверенный IP клиента: X-Real-IP от Nginx или request.client.host."""
    x_real_ip = request.headers.get("x-real-ip") if hasattr(request, "headers") else None
    if x_real_ip and isinstance(x_real_ip, str) and x_real_ip.strip():
        return x_real_ip.strip()
    client = getattr(request, "client", None)
    host = getattr(client, "host", None)
    return str(host).strip() if host else "unknown"


async def check_login_rate_limit(scope: str, client_ip: str, login: str) -> None:
    """
    Защита от брутфорса и password spraying (ADM-H11):
    - лимит 5 попыток на пару (client_ip, login) за 15 мин (не даёт заблокировать чужой логин с другого IP)
    - лимит 25 попыток с одного client_ip за 15 мин (защита от перебора по разным логинам)
    С graceful fallback на bounded in-memory при недоступности Redis.
    """
    pair_key = f"login_fail:{scope}:pair:{client_ip}:{login}"
    ip_key = f"login_fail:{scope}:ip:{client_ip}"
    now = time.time()

    r = _get_auth_redis()
    if r is not None:
        try:
            pair_attempts = int(await r.get(pair_key) or 0)
            if pair_attempts >= LOGIN_MAX_PAIR_ATTEMPTS:
                ttl = max(60, int(await r.ttl(pair_key) or LOGIN_LOCKOUT_SECONDS))
                raise HTTPException(
                    status_code=429,
                    detail=f"Слишком много попыток входа. Повторите через {max(1, ttl // 60)} мин.",
                )
            ip_attempts = int(await r.get(ip_key) or 0)
            if ip_attempts >= LOGIN_MAX_IP_ATTEMPTS:
                ttl = max(60, int(await r.ttl(ip_key) or LOGIN_LOCKOUT_SECONDS))
                raise HTTPException(
                    status_code=429,
                    detail=f"Превышен лимит попыток с вашего IP. Повторите через {max(1, ttl // 60)} мин.",
                )
            return
        except HTTPException:
            raise
        except Exception as e:
            logger.debug(f"Redis unavailable for login rate limit, using local fallback: {e}")

    # Local fallback
    for key, limit in ((pair_key, LOGIN_MAX_PAIR_ATTEMPTS), (ip_key, LOGIN_MAX_IP_ATTEMPTS)):
        entry = _login_attempts_local.get(key)
        if entry:
            count, exp_ts = entry
            if exp_ts <= now:
                _login_attempts_local.pop(key, None)
            elif count >= limit:
                mins = max(1, int((exp_ts - now) // 60))
                raise HTTPException(
                    status_code=429,
                    detail=f"Слишком много попыток входа. Повторите через {mins} мин.",
                )


async def record_login_failure(scope: str, client_ip: str, login: str) -> None:
    pair_key = f"login_fail:{scope}:pair:{client_ip}:{login}"
    ip_key = f"login_fail:{scope}:ip:{client_ip}"
    now = time.time()

    r = _get_auth_redis()
    if r is not None:
        try:
            pipe = r.pipeline()
            pipe.incr(pair_key)
            pipe.expire(pair_key, LOGIN_LOCKOUT_SECONDS)
            pipe.incr(ip_key)
            pipe.expire(ip_key, LOGIN_LOCKOUT_SECONDS)
            await pipe.execute()
            return
        except Exception as e:
            logger.debug(f"Redis unavailable for recording login failure: {e}")

    if len(_login_attempts_local) > _LOCAL_CACHE_MAX:
        for k in [k for k, (_, exp) in _login_attempts_local.items() if exp <= now]:
            _login_attempts_local.pop(k, None)
        if len(_login_attempts_local) > _LOCAL_CACHE_MAX:
            for k in list(_login_attempts_local.keys())[: len(_login_attempts_local) // 2]:
                _login_attempts_local.pop(k, None)

    for key in (pair_key, ip_key):
        count, exp_ts = _login_attempts_local.get(key, (0, 0.0))
        if exp_ts <= now:
            count = 0
        _login_attempts_local[key] = (count + 1, now + LOGIN_LOCKOUT_SECONDS)


async def clear_login_failures(scope: str, client_ip: str, login: str) -> None:
    pair_key = f"login_fail:{scope}:pair:{client_ip}:{login}"
    _login_attempts_local.pop(pair_key, None)
    r = _get_auth_redis()
    if r is not None:
        try:
            await r.delete(pair_key)
        except Exception as e:
            logger.debug(f"Redis unavailable for clearing login failures: {e}")


async def revoke_jwt_token(token: Optional[str]) -> None:
    """Помещает jti токена в blacklist до истечения срока его жизни (ADM-H11)."""
    if not token:
        return
    payload = decode_token(token)
    if not payload:
        return
    jti = payload.get("jti")
    if not jti:
        return
    now = time.time()
    exp = float(payload.get("exp") or (now + SESSION_TTL_HOURS * 3600))
    ttl = max(60, int(exp - now))

    _prune_local_map(_revoked_jtis_local, now)
    _revoked_jtis_local[jti] = exp

    r = _get_auth_redis()
    if r is not None:
        try:
            await r.set(f"auth:revoked_jti:{jti}", "1", ex=ttl)
        except Exception as e:
            logger.debug(f"Redis unavailable for jti revocation: {e}")


async def mark_password_changed(subject_type: str, subject_id) -> None:
    """Фиксирует время смены пароля для инвалидации старых JWT-сессий (ADM-H11)."""
    now = time.time()
    key = f"{subject_type}:{subject_id}"
    ttl = SESSION_TTL_HOURS * 3600 + 3600

    _prune_local_map(_pwd_changed_local, now - ttl)
    _pwd_changed_local[key] = now

    r = _get_auth_redis()
    if r is not None:
        try:
            await r.set(f"auth:pwd_changed:{key}", f"{now:.6f}", ex=ttl)
        except Exception as e:
            logger.debug(f"Redis unavailable for pwd_changed marker: {e}")


async def is_token_revoked(payload: dict, subject_type: str, subject_id) -> bool:
    """Проверяет, был ли JWT отозван при logout или после смены пароля."""
    now = time.time()
    jti = payload.get("jti")
    iat = payload.get("iat")
    subj_key = f"{subject_type}:{subject_id}"

    # 1. Локальный кэш
    if jti and jti in _revoked_jtis_local:
        if _revoked_jtis_local[jti] > now:
            return True
        _revoked_jtis_local.pop(jti, None)

    local_pwd_ts = _pwd_changed_local.get(subj_key)
    if local_pwd_ts is not None and iat is not None and float(iat) < float(local_pwd_ts):
        return True

    # 2. Redis
    r = _get_auth_redis()
    if r is not None:
        try:
            if jti and await r.exists(f"auth:revoked_jti:{jti}"):
                return True
            if iat is not None:
                pwd_ts_raw = await r.get(f"auth:pwd_changed:{subj_key}")
                if pwd_ts_raw is not None and float(iat) < float(pwd_ts_raw):
                    return True
        except Exception as e:
            logger.debug(f"Redis unavailable for token revocation check: {e}")

    return False

# ─── CSRF ────────────────────────────────────────────────────
# Используем itsdangerous (уже в requirements.txt) для HMAC-токенов
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired

_csrf_signer = URLSafeTimedSerializer(SECRET, salt="csrf")


def generate_csrf_token(session_id: str) -> str:
    """Генерируем CSRF-токен привязанный к сессии."""
    return _csrf_signer.dumps(session_id)


def verify_csrf_token(token: str, session_id: str, max_age: int = 86400) -> bool:
    """Проверяем CSRF-токен (TTL 24 часа)."""
    try:
        value = _csrf_signer.loads(token, max_age=max_age)
        if value == session_id:
            return True
        # Если exact match не прошёл, сверяем id пользователя из JWT-токенов
        p1 = decode_token(value) if value else None
        p2 = decode_token(session_id) if session_id else None
        if p1 and p2:
            if p1.get("admin_id") and p1.get("admin_id") == p2.get("admin_id"):
                return True
            if p1.get("employer_id") and p1.get("employer_id") == p2.get("employer_id"):
                return True
        return False
    except (BadSignature, SignatureExpired, Exception):
        return False


async def check_csrf(request: Request) -> None:
    """Зависимость FastAPI: проверяет CSRF-токен для POST-запросов."""
    if request.method not in ("POST", "PUT", "DELETE", "PATCH"):
        return

    # Берём токен из заголовка или формы
    token = request.headers.get("X-CSRF-Token")
    if not token:
        try:
            form = await request.form()
            token = form.get("csrf_token", "")
        except Exception:
            token = ""

    url_obj = getattr(request, "url", None)
    raw_path = getattr(url_obj, "path", "")
    path = raw_path if isinstance(raw_path, str) else ""

    if path.startswith("/employer"):
        session_id = request.cookies.get("employer_token") or ""
    elif path.startswith("/admin"):
        session_id = request.cookies.get("admin_token") or ""
    else:
        session_id = request.cookies.get("admin_token") or request.cookies.get("employer_token") or ""

    if not token or not session_id or not verify_csrf_token(token, session_id):
        raise HTTPException(status_code=403, detail="Invalid CSRF token")


def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode(), bcrypt.gensalt()).decode()


def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode(), hashed.encode())


def validate_password_strength(password: str) -> Tuple[bool, Optional[str]]:
    """
    Проверка стойкости пароля (H11):
    - Не менее 8 символов;
    - Хотя бы одна буква;
    - Хотя бы одна цифра.
    """
    if not password or len(password) < 8:
        return False, "Пароль должен содержать не менее 8 символов"
    if not re.search(r"[A-Za-zА-Яа-я]", password):
        return False, "Пароль должен содержать хотя бы одну букву"
    if not re.search(r"\d", password):
        return False, "Пароль должен содержать хотя бы одну цифру"
    return True, None


def create_token(payload: dict, hours: int = SESSION_TTL_HOURS) -> str:
    now = datetime.now(timezone.utc)
    data = payload.copy()
    data["jti"] = uuid.uuid4().hex
    data["iat"] = round(now.timestamp(), 6)
    data["exp"] = now + timedelta(hours=hours)
    return jwt.encode(data, SECRET, algorithm=ALGORITHM)


def decode_token(token: str) -> Optional[dict]:
    try:
        return jwt.decode(token, SECRET, algorithms=[ALGORITHM])
    except jwt.PyJWTError:
        return None


async def get_db() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        yield session


# ─── Зависимость: текущий модератор ──────────────────────────
async def get_current_admin(request: Request, db: AsyncSession = Depends(get_db)) -> Admin:
    token = request.cookies.get("admin_token")
    if not token:
        raise HTTPException(status_code=302, headers={"Location": "/admin/login"})

    payload = decode_token(token)
    if not payload or "admin_id" not in payload:
        raise HTTPException(status_code=302, headers={"Location": "/admin/login"})

    if await is_token_revoked(payload, "admin", payload["admin_id"]):
        raise HTTPException(status_code=302, headers={"Location": "/admin/login"})

    result = await db.execute(select(Admin).where(Admin.id == payload["admin_id"]))
    admin = result.scalar_one_or_none()
    if not admin or not admin.is_active:
        raise HTTPException(status_code=302, headers={"Location": "/admin/login"})

    return admin


require_admin = get_current_admin


# ─── Зависимость: только суперадмин (#4 RBAC) ────────────────
async def require_superadmin(admin: Admin = Depends(get_current_admin)) -> Admin:
    """Разрешает доступ только администраторам с ролью superadmin."""
    if admin.role != AdminRole.superadmin:
        raise HTTPException(
            status_code=403,
            detail="Доступ запрещён: требуется роль superadmin",
        )
    return admin


# ─── Зависимость: текущий работодатель ───────────────────────
async def get_current_employer(request: Request, db: AsyncSession = Depends(get_db)) -> Employer:
    token = request.cookies.get("employer_token")
    if not token:
        raise HTTPException(status_code=302, headers={"Location": "/employer/login"})

    payload = decode_token(token)
    if not payload or "employer_id" not in payload:
        raise HTTPException(status_code=302, headers={"Location": "/employer/login"})

    if await is_token_revoked(payload, "employer", payload["employer_id"]):
        raise HTTPException(status_code=302, headers={"Location": "/employer/login"})

    result = await db.execute(select(Employer).where(Employer.id == payload["employer_id"]))
    employer = result.scalar_one_or_none()
    if not employer or not employer.is_active:
        raise HTTPException(status_code=302, headers={"Location": "/employer/login"})

    return employer
