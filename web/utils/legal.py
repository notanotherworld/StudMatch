"""
Централизованный контекст юридических реквизитов StudMatch (Самозанятый / НПД)
и настроек аналитики для всех правовых страниц, лендинга и Telegram-бота.
"""
from __future__ import annotations

import re
from typing import Any, Dict, Optional
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import settings
from database.models import SystemSetting

LEGAL_SETTING_KEYS = (
    "legal_operator_full_name",
    "legal_operator_inn",
    "legal_operator_city",
    "legal_contact_email",
    "legal_pdn_email",
    "legal_doc_effective_date",
    "yandex_metrika_id",
)

DEFAULT_OPERATOR_STATUS = (
    "Физическое лицо, применяющее специальный налоговый режим "
    "«Налог на профессиональный доход» (самозанятый)"
)
DEFAULT_OPERATOR_STATUS_SHORT = "Самозанятый (плательщик НПД)"
LEGAL_DOC_VERSION = "2.0"


def get_public_site_url() -> str:
    """Возвращает нормализованный публичный URL сайта без завершающего слеша."""
    raw = (getattr(settings, "DOMAIN", "") or "").strip()
    if not raw or "yourdomain.com" in raw:
        raw = "https://stud-match.ru"
    if not raw.startswith(("http://", "https://")):
        raw = f"https://{raw}"
    return raw.rstrip("/")


def get_public_domain() -> str:
    """Возвращает чистое доменное имя сайта (например, stud-match.ru)."""
    site_url = get_public_site_url()
    return site_url.replace("https://", "").replace("http://", "").split("/")[0]


def get_legal_urls() -> Dict[str, str]:
    """Ссылки на все юридические документы для бота и веб-интерфейсов."""
    base = get_public_site_url()
    return {
        "site_url": base,
        "refund_url": f"{base}/refund",
        "privacy_url": f"{base}/privacy",
        "terms_url": f"{base}/terms",
        "offer_url": f"{base}/offer",
        "consent_url": f"{base}/consent",
        "cookies_url": f"{base}/privacy#cookies",
    }


def _sanitize_metrika_id(raw_value: str) -> str:
    """Допускает только числовой идентификатор счётчика Яндекс.Метрики."""
    cleaned = re.sub(r"[^0-9]", "", (raw_value or "").strip())
    return cleaned[:16]


async def get_legal_context(db: Optional[AsyncSession] = None) -> Dict[str, Any]:
    """
    Собирает единый словарь реквизитов для Jinja2-шаблонов.
    Приоритет: непустое значение в SystemSetting (админка) -> bot.config.settings -> дефолт.
    """
    db_overrides: Dict[str, str] = {}
    if db is not None:
        try:
            res = await db.execute(
                select(SystemSetting).where(SystemSetting.key.in_(LEGAL_SETTING_KEYS))
            )
            for row in res.scalars().all():
                val = (row.value or "").strip()
                if val:
                    db_overrides[row.key] = val
        except Exception:
            db_overrides = {}

    def _pick(setting_key: str, env_attr: str, fallback: str) -> str:
        val = db_overrides.get(setting_key)
        if val:
            return val
        env_val = (getattr(settings, env_attr, "") or "").strip()
        return env_val if env_val else fallback

    operator_name = _pick(
        "legal_operator_full_name",
        "LEGAL_OPERATOR_FULL_NAME",
        "[Фамилия Имя Отчество]",
    )
    operator_inn = _pick(
        "legal_operator_inn",
        "LEGAL_OPERATOR_INN",
        "[000000000000]",
    )
    operator_city = _pick(
        "legal_operator_city",
        "LEGAL_OPERATOR_CITY",
        "г. Москва, Российская Федерация",
    )
    contact_email = _pick(
        "legal_contact_email",
        "LEGAL_CONTACT_EMAIL",
        "support@stud-match.ru",
    )
    pdn_email = _pick(
        "legal_pdn_email",
        "LEGAL_PDN_EMAIL",
        contact_email,
    )
    effective_date = _pick(
        "legal_doc_effective_date",
        "LEGAL_DOC_EFFECTIVE_DATE",
        "27 ноября 2026 года",
    )
    yandex_metrika_id = _sanitize_metrika_id(
        _pick("yandex_metrika_id", "YANDEX_METRIKA_ID", "")
    )

    bot_username = (getattr(settings, "BOT_USERNAME", "edudating_bot") or "edudating_bot").lstrip("@")
    urls = get_legal_urls()
    has_placeholders = (
        "[" in operator_name
        or "]" in operator_name
        or "[" in operator_inn
        or "]" in operator_inn
    )

    return {
        "brand_name": "StudMatch",
        "brand_name_ru": "СтудМэч",
        "operator_name": operator_name,
        "operator_status": DEFAULT_OPERATOR_STATUS,
        "operator_status_short": DEFAULT_OPERATOR_STATUS_SHORT,
        "operator_inn": operator_inn,
        "operator_city": operator_city,
        "contact_email": contact_email,
        "pdn_email": pdn_email,
        "effective_date": effective_date,
        "doc_version": LEGAL_DOC_VERSION,
        "min_age": 18,
        "domain": get_public_domain(),
        "site_url": urls["site_url"],
        "bot_username": bot_username,
        "bot_url": f"https://t.me/{bot_username}",
        "yandex_metrika_id": yandex_metrika_id,
        "has_placeholders": has_placeholders,
        "urls": urls,
    }
