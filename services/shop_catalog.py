"""Credit catalog. Overrides are per package; the caller owns the transaction."""

from copy import deepcopy
from datetime import datetime, timedelta, timezone

MSK = timezone(timedelta(hours=3))
import json
import logging
import re

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from database.models import SystemSetting


CREDIT_PACKAGES = [
    {
        "code": "starter_pack_99",
        "credits": 300,
        "bonus": 0,
        "price": 99,
        "title": "🚀 Стартовый набор первокурсника",
        "icon": "🚀",
        "is_starter": True,
        "one_time": True,
        "badge": "ВЫГОДА 500%",
        "short_desc": "300 🎓 + Буст 24ч + 3 Шпоры + 1 Справка",
        "perks": [
            "300 Зачётов 🎓 (в 3 раза больше стандарта!)",
            "Буст анкеты ⚡️ в топ на 24 часа",
            "3 «Шпоры» 🔄 (откат свайпа в ленте)",
            "1 «Справка» 🩺 (защита стрика)",
        ],
    },
    {
        "code": "credits_100",
        "credits": 100,
        "bonus": 0,
        "price": 99,
        "title": "«Шпаргалка» (100 🎓)",
        "icon": "🎒",
        "is_starter": False,
        "one_time": False,
        "badge": None,
        "short_desc": "100 Зачётов на баланс",
        "perks": ["100 Зачётов 🎓"],
    },
    {
        "code": "credits_300",
        "credits": 300,
        "bonus": 30,
        "price": 249,
        "title": "«Студенческий» (330 🎓)",
        "icon": "📚",
        "is_starter": False,
        "one_time": False,
        "badge": "+10% Бонус",
        "short_desc": "330 🎓 (300 + 30 бонус)",
        "perks": ["300 Зачётов 🎓", "Бонус +30 🎓"],
    },
    {
        "code": "credits_700",
        "credits": 700,
        "bonus": 100,
        "price": 499,
        "title": "«Сессия закрыта» (800 🎓)",
        "icon": "⚡️",
        "is_starter": False,
        "one_time": False,
        "badge": "🔥 ХИТ",
        "short_desc": "800 🎓 (700 + 100 бонус)",
        "perks": ["700 Зачётов 🎓", "Бонус +100 🎓"],
    },
    {
        "code": "credits_1500",
        "credits": 1500,
        "bonus": 300,
        "price": 899,
        "title": "«Красный диплом» (1800 🎓)",
        "icon": "👑",
        "is_starter": False,
        "one_time": False,
        "badge": "Выгода 20%",
        "short_desc": "1800 🎓 (1500 + 300 бонус)",
        "perks": ["1500 Зачётов 🎓", "Бонус +300 🎓"],
    },
    {
        "code": "credits_3000",
        "credits": 3000,
        "bonus": 800,
        "price": 1499,
        "title": "«Грант ректора» (3800 🎓)",
        "icon": "🏛",
        "is_starter": False,
        "one_time": False,
        "badge": "Выгода 25%",
        "short_desc": "3800 🎓 (3000 + 800 бонус)",
        "perks": ["3000 Зачётов 🎓", "Бонус +800 🎓"],
    },
    {
        "code": "credits_6000",
        "credits": 6000,
        "bonus": 2000,
        "price": 2799,
        "title": "💎 «Кампусный инвестор» (8000 🎓)",
        "icon": "💎",
        "is_starter": False,
        "one_time": False,
        "badge": "VIP ВЫГОДА 35%",
        "short_desc": "8000 🎓 (6000 + 2000 бонус)",
        "perks": ["6000 Зачётов 🎓", "Бонус +2000 🎓"],
    },
]


_PREFIX = "shop.package."
_CODES = frozenset(p["code"] for p in CREDIT_PACKAGES)


BUNDLES = {
    "likes": ("3 суперлайка", [["superlike", 3]]),
    "care": ("3 отката и защита серии", [["rewind", 3], ["freeze", 1]]),
}


def _validate_package(
    code,
    *,
    title,
    price,
    credits,
    bonus,
    is_active,
    sale_price=None,
    sale_start=None,
    sale_end=None,
    bundle="",
):
    if code not in _CODES:
        raise ValueError("Неизвестный пакет")
    if (
        not isinstance(title, str)
        or not 1 <= len(title.strip()) <= 100
        or not title.isprintable()
    ):
        raise ValueError("Укажите название пакета (до 100 символов)")
    for value, minimum in ((price, 1), (credits, 1), (bonus, 0)):
        if type(value) is not int or not minimum <= value <= 1_000_000:
            raise ValueError("Проверьте цену, зачёты и бонус пакета")
    if type(is_active) is not bool:
        raise ValueError("Неверный статус пакета")
    values = dict(
        title=title.strip(),
        price=price,
        credits=credits,
        bonus=bonus,
        is_active=is_active,
    )
    if bundle:
        if code == "starter_pack_99" or bundle not in BUNDLES:
            raise ValueError("Недоступный набор")
        values["bundle"] = bundle
    if sale_price is not None or sale_start or sale_end:

        def local(value):
            dt = datetime.fromisoformat(value)
            return dt.astimezone(MSK) if dt.tzinfo else dt.replace(tzinfo=MSK)

        try:
            start, end = local(sale_start), local(sale_end)
        except (TypeError, ValueError, OverflowError):
            raise ValueError("Укажите начало и конец акции по Москве") from None
        if type(sale_price) is not int or not 0 < sale_price < price or end <= start:
            raise ValueError("Проверьте период акции и цену ниже обычной")
        values.update(
            sale_price=sale_price,
            sale_start=start.isoformat(),
            sale_end=end.isoformat(),
        )
    return values


async def save_package(db: AsyncSession, code: str, **fields) -> dict:
    values = _validate_package(code, **fields)
    key = _PREFIX + code
    row = await db.get(SystemSetting, key)
    if row is None:
        row = SystemSetting(key=key)
        db.add(row)
    row.value = json.dumps(values, ensure_ascii=False)
    await db.flush()
    return values


async def packages(db: AsyncSession, include_inactive: bool = False) -> list[dict]:
    keys = [_PREFIX + code for code in _CODES]
    result = await db.execute(
        select(SystemSetting.key, SystemSetting.value).where(
            SystemSetting.key.in_(keys)
        )
    )
    overrides = dict(result.all())
    rows = []
    now = datetime.now(MSK)
    for default in CREDIT_PACKAGES:
        p = deepcopy(default)
        p["is_active"] = True
        key = _PREFIX + p["code"]
        if key in overrides:
            try:
                p.update(_validate_package(p["code"], **json.loads(overrides[key])))
            except (TypeError, ValueError):
                logging.getLogger(__name__).warning("Invalid package override: %s", key)
                p["is_active"] = False  # Never sell at a guessed price.
        if not include_inactive and not p["is_active"]:
            continue
        total = p["total_credits"] = p["credits"] + p["bonus"]
        if any(p[field] != default[field] for field in ("credits", "bonus", "price")):
            p["badge"] = None
            p["title"] = re.sub(r"\(\d+ 🎓\)$", f"({total} 🎓)", p["title"])
            if p["is_starter"]:
                p["short_desc"] = f"{total} 🎓 + Буст 24ч + 3 Шпоры + 1 Справка"
                p["perks"][0] = f"{total} Зачётов 🎓"
            else:
                p["short_desc"] = f"{total} 🎓"
                p["perks"] = [f"{p['credits']} Зачётов 🎓"]
                if p["bonus"]:
                    p["short_desc"] += f" ({p['credits']} + {p['bonus']} бонус)"
                    p["perks"].append(f"Бонус +{p['bonus']} 🎓")
        if p.get("sale_price"):
            p["regular_price"] = p["price"]
            p["on_sale"] = False
            start, end = (
                datetime.fromisoformat(p["sale_start"]),
                datetime.fromisoformat(p["sale_end"]),
            )
            if start <= now < end:
                p.update(price=p["sale_price"], on_sale=True, change_at=end.isoformat())
            elif now < start:
                p["change_at"] = start.isoformat()
        if p.get("bundle"):
            p["bundle_title"], p["rewards"] = deepcopy(BUNDLES[p["bundle"]])
            p["short_desc"] = f"{total} зачётов + {p['bundle_title']}"
        rows.append(p)
    return rows


_REWARD_CATEGORY = {
    "superlike": "consumable",
    "rewind": "consumable",
    "boost": "consumable",
    "freeze": "insurance",
    "premium": "subscription",
    "frame": "cosmetic",
}


def _optional_number(value):
    if value is None or not str(value).strip():
        return None
    if not re.fullmatch(r"[0-9]{1,7}", str(value).strip()):
        raise ValueError("Ожидается целое положительное число")
    return int(value)


def item_fields(
    code,
    title,
    description,
    category,
    price_credits,
    price_rub,
    icon,
    bonus_type,
    bonus_value,
    duration_days,
    sort_order,
):
    """Normalize admin input before touching the ORM object, including reactivation."""
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", code) or code in _CODES:
        raise ValueError(
            "Укажите незанятый код товара (до 40 символов: a-z, 0-9, _ и -)"
        )
    if not title.strip() or len(title.strip()) > 100 or len(icon.strip()) > 20:
        raise ValueError("Проверьте название и иконку товара")
    if not bonus_type or _REWARD_CATEGORY.get(bonus_type) != category:
        raise ValueError("Выберите поддерживаемый бонус и соответствующую категорию")
    rub = _optional_number(price_rub)
    days = _optional_number(duration_days)
    if not 1 <= price_credits <= 1_000_000 or (
        rub is not None and not 1 <= rub <= 1_000_000
    ):
        raise ValueError("Цена должна быть от 1 до 1 000 000")
    if not 1 <= bonus_value <= 1_000_000 or not -(2**31) <= sort_order < 2**31:
        raise ValueError("Проверьте количество бонусов и порядок сортировки")
    if days is not None and not 1 <= days <= 3650:
        raise ValueError("Срок должен быть от 1 до 3650 дней")
    if bonus_type == "frame":
        if not code.startswith("frame_") or code == "frame_" or bonus_value != 1:
            raise ValueError("Код рамки должен начинаться с frame_, количество — 1")
        days = days or 30
    elif bonus_type == "premium":
        if bonus_value > 3650 or days not in (None, bonus_value):
            raise ValueError(
                "Для премиума укажите одинаковое число дней в обоих полях (до 3650)"
            )
        days = bonus_value
    elif days is not None:
        raise ValueError("Срок в днях применяется только к рамкам и премиуму")
    return dict(
        title=title.strip(),
        description=description.strip() if description else None,
        category=category,
        price_credits=price_credits,
        price_rub=rub,
        icon=icon.strip() or "🛍",
        bonus_type=bonus_type,
        bonus_value=bonus_value,
        duration_days=days,
        sort_order=sort_order,
    )
