"""
Утилита динамических настроек платформы с Redis-кэшированием (0ms latency).
"""
from typing import Optional
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
import redis.asyncio as aioredis

from bot.config import settings
from database.session import AsyncSessionLocal
from database.models import SystemSetting

_redis_pool: Optional[aioredis.Redis] = None
_redis_disabled_until: float = 0.0


def get_redis_client() -> Optional[aioredis.Redis]:
    global _redis_pool, _redis_disabled_until
    import time
    if time.time() < _redis_disabled_until:
        return None
    if _redis_pool is None:
        try:
            _redis_pool = aioredis.from_url(
                settings.REDIS_URL,
                decode_responses=True,
                socket_connect_timeout=0.3,
                socket_timeout=0.3,
            )
        except Exception:
            _redis_disabled_until = time.time() + 30.0
            return None
    return _redis_pool


async def get_system_setting(key: str, default: str = "") -> str:
    """
    Получить значение настройки с 0ms задержкой через Redis cache.
    Если в кэше нет — читает из БД и кэширует на 5 минут.
    """
    global _redis_disabled_until
    import time
    cache_key = f"sys_setting:{key}"
    try:
        r = get_redis_client()
        if r is not None:
            cached = await r.get(cache_key)
            if cached is not None:
                return cached
    except Exception:
        _redis_disabled_until = time.time() + 30.0

    # Читаем из БД
    async with AsyncSessionLocal() as db:
        result = await db.execute(select(SystemSetting).where(SystemSetting.key == key))
        setting = result.scalar_one_or_none()
        val = setting.value if setting else default

    try:
        r = get_redis_client()
        if r is not None:
            await r.setex(cache_key, 300, val)
    except Exception:
        _redis_disabled_until = time.time() + 30.0

    return val


async def is_email_verification_enabled() -> bool:
    """
    Проверяет, активна ли верификация по email.
    Если settings.EMAIL_VERIFICATION_ENABLED выключен в конфиге/env, возвращает False.
    Если включен в конфиге, проверяет также системную настройку require_email_verification в Redis/БД.
    """
    if not getattr(settings, "EMAIL_VERIFICATION_ENABLED", False):
        return False
    val = await get_system_setting("require_email_verification", default="false")
    return str(val).strip().lower() in ("true", "1", "yes")


async def set_system_setting(key: str, value: str, description: Optional[str] = None) -> None:
    """
    Сохранить системную настройку в БД (совместимо с PostgreSQL и SQLite) и обновить Redis cache.
    """
    async with AsyncSessionLocal() as db:
        res = await db.execute(select(SystemSetting).where(SystemSetting.key == key))
        existing = res.scalar_one_or_none()
        if existing:
            existing.value = value
            if description is not None:
                existing.description = description
        else:
            db.add(SystemSetting(key=key, value=value, description=description))
        await db.commit()

    cache_key = f"sys_setting:{key}"
    try:
        r = get_redis_client()
        if r is not None:
            await r.delete(cache_key)
            await r.setex(cache_key, 300, value)
    except Exception:
        pass


import json

DEFAULT_PAYMENT_PRODUCTS = [
    {
        "id": "premium_1m",
        "name": "Премиум-подписка 1 мес",
        "emoji": "💎",
        "price": 199,
        "bonus_type": "premium",
        "bonus_value": 30,
        "description": "Безлимитные лайки, фильтры и режим инкогнито",
        "is_active": True,
        "is_default": True,
    },
    {
        "id": "boost_24h",
        "name": "Буст анкеты 24ч",
        "emoji": "⚡️",
        "price": 99,
        "bonus_type": "boost",
        "bonus_value": 24,
        "description": "Показ анкеты первым в ленте на 24 часа",
        "is_active": True,
        "is_default": True,
    },
    {
        "id": "superlike_3",
        "name": "3 суперлайка",
        "emoji": "⭐️",
        "price": 49,
        "bonus_type": "superlikes",
        "bonus_value": 3,
        "description": "Мгновенное уведомление с вашим сообщением",
        "is_active": True,
        "is_default": True,
    },
    {
        "id": "superlike_5",
        "name": "5 суперлайков",
        "emoji": "⭐️",
        "price": 69,
        "bonus_type": "superlikes",
        "bonus_value": 5,
        "description": "Пакет из 5 суперлайков",
        "is_active": True,
        "is_default": True,
    },
    {
        "id": "superlike_10",
        "name": "10 суперлайков",
        "emoji": "⭐️",
        "price": 119,
        "bonus_type": "superlikes",
        "bonus_value": 10,
        "description": "Выгодный пакет из 10 суперлайков",
        "is_active": True,
        "is_default": True,
    },
]


async def get_payment_products_catalog() -> list[dict]:
    """
    Получить полный динамический каталог услуг и тарифов с ценами.
    """
    raw = await get_system_setting("payment_products_catalog", "")
    catalog = []
    if raw:
        try:
            catalog = json.loads(raw)
        except Exception:
            catalog = []

    if not catalog:
        catalog = [dict(p) for p in DEFAULT_PAYMENT_PRODUCTS]
        # Подтягиваем индивидуальные оверрайды только если каталог ещё не был сохранён
        for item in catalog:
            pid = item.get("id")
            if pid in ("premium_1m", "boost_24h", "superlike_3", "superlike_5", "superlike_10"):
                try:
                    val = await get_system_setting(f"price_{pid}", "")
                    if val and val.isdigit():
                        item["price"] = int(val)
                except Exception:
                    pass

    return catalog


async def save_payment_products_catalog(catalog: list[dict]) -> None:
    """
    Сохраняет каталог услуг и синхронизирует отдельные ключи цен.
    """
    await set_system_setting("payment_products_catalog", json.dumps(catalog, ensure_ascii=False))

    # Синхронизируем базовые ключи для обратной совместимости
    for item in catalog:
        pid = item.get("id")
        price_val = str(item.get("price", 0))
        if pid in ("premium_1m", "boost_24h", "superlike_3", "superlike_5", "superlike_10"):
            await set_system_setting(f"price_{pid}", price_val)


async def get_dynamic_pricing() -> dict:
    """
    Возвращает словарь актуальных цен тарифов и услуг (ЮКасса).
    """
    catalog = await get_payment_products_catalog()
    pricing = {}
    for p in catalog:
        pricing[f"price_{p['id']}"] = int(p.get("price", 0))
        pricing[p["id"]] = int(p.get("price", 0))

    # Дефолтные ключи
    pricing.setdefault("price_premium_1m", 199)
    pricing.setdefault("price_boost_24h", 99)
    pricing.setdefault("price_superlike_3", 49)
    pricing.setdefault("price_superlike_5", 69)
    pricing.setdefault("price_superlike_10", 119)
    return pricing


DEFAULT_HR_TARIFFS = [
    {
        "code": "hr_free",
        "name": "Free",
        "tariff_name": "free",
        "tariff_type": "free",
        "emoji": "🌱",
        "price": 0,
        "duration_days": 0,
        "max_active_vacancies": 3,
        "daily_likes_limit": 30,
        "bonus_likes": 0,
        "description": "Базовый бесплатный доступ: до 3 активных вакансий и 30 лайков в день",
        "is_active": True,
        "is_default": True,
    },
    {
        "code": "hr_pro_30d",
        "name": "HR Pro (30 дней)",
        "tariff_name": "pro",
        "tariff_type": "subscription",
        "emoji": "🚀",
        "price": 4990,
        "duration_days": 30,
        "max_active_vacancies": 10,
        "daily_likes_limit": 100,
        "bonus_likes": 0,
        "description": "До 10 активных вакансий и 100 исходящих лайков в день на 30 дней",
        "is_active": True,
        "is_default": True,
    },
    {
        "code": "hr_business_30d",
        "name": "HR Business (30 дней)",
        "tariff_name": "business",
        "tariff_type": "subscription",
        "emoji": "👑",
        "price": 12990,
        "duration_days": 30,
        "max_active_vacancies": 30,
        "daily_likes_limit": 300,
        "bonus_likes": 0,
        "description": "Максимум для активного найма: до 30 вакансий и 300 лайков в день на 30 дней",
        "is_active": True,
        "is_default": True,
    },
    {
        "code": "hr_likes_boost_50",
        "name": "+50 лайков на сегодня",
        "tariff_name": "likes_boost",
        "tariff_type": "likes_boost",
        "emoji": "⚡",
        "price": 990,
        "duration_days": 1,
        "max_active_vacancies": 0,
        "daily_likes_limit": 0,
        "bonus_likes": 50,
        "description": "Разовое увеличение дневного лимита лайков на +50 до конца суток (00:00 МСК)",
        "is_active": True,
        "is_default": True,
    },
]


async def get_hr_tariffs_catalog() -> list[dict]:
    """Возвращает каталог B2B-тарифов для HR (редактируется в /admin/tariffs)."""
    raw = await get_system_setting("hr_tariffs_catalog", "")
    catalog = []
    if raw:
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                catalog = [dict(item) for item in parsed if isinstance(item, dict) and item.get("code")]
        except Exception:
            catalog = []

    if not catalog:
        return [dict(t) for t in DEFAULT_HR_TARIFFS]

    existing_codes = {item.get("code") for item in catalog}
    for default_item in DEFAULT_HR_TARIFFS:
        if default_item["code"] not in existing_codes:
            catalog.append(dict(default_item))
    return catalog


async def save_hr_tariffs_catalog(catalog: list[dict]) -> None:
    """Сохраняет каталог B2B-тарифов для HR в SystemSetting и Redis."""
    await set_system_setting("hr_tariffs_catalog", json.dumps(catalog, ensure_ascii=False))
