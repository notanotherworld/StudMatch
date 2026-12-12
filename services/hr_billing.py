"""
Доменный сервис B2B-биллинга HR (ЮКасса):
- тарифы Pro / Business на 30 дней;
- разовый суточный буст "+50 лайков на сегодня" (по времени МСК);
- идемпотентное подтверждение и безопасный откат по previous_snapshot_json при refund/cancel.
"""
from __future__ import annotations

import asyncio
import functools
import json
import logging
import os
import uuid
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from itertools import groupby
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from bot.config import settings
from bot.utils.dynamic_settings import get_hr_tariffs_catalog
from database.crud import _to_utc_aware
from database.models import Employer, EmployerPayment, PaymentStatus
from database.vacancy_crud import get_active_recruiters_for_employer
from services.vacancy_matching import (
    ConflictError,
    NotFoundError,
    ValidationError,
    _get_domain_lock,
    _send_tg_safe,
)

logger = logging.getLogger(__name__)

MSK_TZ = timezone(timedelta(hours=3))


def today_msk_str(now_utc: Optional[datetime] = None) -> str:
    now = now_utc or datetime.now(timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return now.astimezone(MSK_TZ).strftime("%Y-%m-%d")


def get_active_bonus_likes(employer: Employer, now_utc: Optional[datetime] = None) -> int:
    """Возвращает активный суточный буст лайков HR, если дата совпадает с текущим днём МСК."""
    bonus = int(getattr(employer, "bonus_likes_today", 0) or 0)
    bdate = getattr(employer, "bonus_likes_date", None)
    if bonus <= 0 or not bdate:
        return 0
    if str(bdate).strip() != today_msk_str(now_utc):
        return 0
    return bonus


def _is_dev_or_test_env() -> bool:
    return bool(
        getattr(settings, "DEBUG", False)
        or os.getenv("DEBUG", "false").lower() == "true"
        or os.getenv("TESTING", "false").lower() == "true"
        or str(settings.DATABASE_URL).startswith("sqlite")
    )


def _has_yookassa_credentials() -> Tuple[bool, str, str]:
    shop_id = str(getattr(settings, "YOOKASSA_SHOP_ID", "") or "").strip()
    secret_key = str(getattr(settings, "YOOKASSA_SECRET_KEY", "") or "").strip()
    configured = bool(
        shop_id
        and secret_key
        and not shop_id.startswith("your_")
        and not secret_key.startswith("your_")
    )
    return configured, shop_id, secret_key


async def get_purchasable_hr_tariffs() -> List[Dict[str, Any]]:
    catalog = await get_hr_tariffs_catalog()
    return [
        t for t in catalog
        if t.get("is_active", True) and int(t.get("price") or 0) > 0
    ]


async def list_employer_payments(
    db: AsyncSession, employer_id: int, limit: int = 30
) -> List[EmployerPayment]:
    res = await db.execute(
        select(EmployerPayment)
        .where(EmployerPayment.employer_id == employer_id)
        .order_by(EmployerPayment.created_at.desc())
        .limit(limit)
    )
    return list(res.scalars().all())


async def get_hr_tariff_sales_stats(db: AsyncSession) -> Dict[str, Dict[str, Any]]:
    res = await db.execute(
        select(
            EmployerPayment.tariff_code,
            func.count(EmployerPayment.id),
            func.sum(EmployerPayment.amount_rub),
        )
        .where(EmployerPayment.status == PaymentStatus.succeeded)
        .group_by(EmployerPayment.tariff_code)
    )
    stats: Dict[str, Dict[str, Any]] = {}
    for code, cnt, rev in res.all():
        stats[str(code)] = {
            "count": int(cnt or 0),
            "revenue": float(rev or 0.0),
        }
    return stats


def _serialize_hr_payment(p: EmployerPayment) -> Dict[str, Any]:
    return {
        "id": str(p.id),
        "employer_id": p.employer_id,
        "tariff_code": p.tariff_code,
        "tariff_type": p.tariff_type,
        "tariff_title": p.tariff_title,
        "amount_rub": float(p.amount_rub or 0),
        "duration_days": p.duration_days,
        "granted_max_vacancies": p.granted_max_vacancies,
        "granted_daily_likes": p.granted_daily_likes,
        "granted_bonus_likes": p.granted_bonus_likes,
        "status": p.status.value if hasattr(p.status, "value") else str(p.status),
        "yookassa_payment_id": p.yookassa_payment_id,
        "created_at": p.created_at.isoformat() if p.created_at else None,
        "paid_at": p.paid_at.isoformat() if p.paid_at else None,
    }


@dataclass(frozen=True)
class _Plan:
    """Только подписка: дневные бусты учитываются независимо от неё."""

    tariff_name: str
    tariff_until: Optional[datetime]
    max_active_vacancies: int
    daily_likes_limit: int

    @classmethod
    def current(cls, employer: Employer) -> _Plan:
        return cls(
            employer.tariff_name or "free", _to_utc_aware(employer.tariff_until),
            employer.max_active_vacancies, employer.daily_likes_limit,
        )

    @classmethod
    def before(cls, payment: EmployerPayment) -> _Plan:
        try:
            data = json.loads(payment.previous_snapshot_json or "{}")
            until = data.get("tariff_until")
            return cls(
                data["tariff_name"],
                _to_utc_aware(datetime.fromisoformat(until)) if until else None,
                int(data["max_active_vacancies"]), int(data["daily_likes_limit"]),
            )
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            # Не заменяем неизвестный тариф на Free и не подтверждаем неполный откат.
            raise ConflictError(f"Не удалось прочитать снимок тарифа для {payment.id}") from exc

    def snapshot(self, **extra: Any) -> str:
        return json.dumps({
            **extra,
            "tariff_name": self.tariff_name,
            "tariff_until": self.tariff_until.isoformat() if self.tariff_until else None,
            "max_active_vacancies": self.max_active_vacancies,
            "daily_likes_limit": self.daily_likes_limit,
        }, ensure_ascii=False)

    def grant(self, payment: EmployerPayment, paid_at: datetime) -> _Plan:
        # Повторный расчёт использует исходные дату и условия покупки, а не текущий каталог.
        code = payment.tariff_code.lower()
        name = "business" if "business" in code else ("pro" if "pro" in code else payment.tariff_code[:30])
        active = self.tariff_until is not None and self.tariff_until > paid_at
        start = self.tariff_until if active and self.tariff_name.lower() == name else paid_at
        return _Plan(
            name,
            start + timedelta(days=max(1, int(payment.duration_days or 30))),
            max(self.max_active_vacancies if active else 0, int(payment.granted_max_vacancies or 10)),
            max(self.daily_likes_limit if active else 0, int(payment.granted_daily_likes or 100)),
        )

    def apply(self, employer: Employer) -> None:
        employer.tariff_name = self.tariff_name
        employer.tariff_until = self.tariff_until
        employer.max_active_vacancies = self.max_active_vacancies
        employer.daily_likes_limit = self.daily_likes_limit

    def preserve_edits(self, expected: _Plan, actual: _Plan) -> _Plan:
        # Смена тарифа администратором начинает новую цепочку; изменения отдельных
        # квот сохраняем, не оставляя при этом срок отменённой подписки.
        if (actual.tariff_name, actual.tariff_until) != (expected.tariff_name, expected.tariff_until):
            return actual
        return _Plan(
            self.tariff_name, self.tariff_until,
            actual.max_active_vacancies if actual.max_active_vacancies != expected.max_active_vacancies
            else self.max_active_vacancies,
            actual.daily_likes_limit if actual.daily_likes_limit != expected.daily_likes_limit
            else self.daily_likes_limit,
        )


@asynccontextmanager
async def _locked_payment(db: AsyncSession, gateway_id: str):
    """Один порядок блокировок для webhook и проверки статуса: компания → платёж."""
    lookup = EmployerPayment.yookassa_payment_id == gateway_id
    employer_id = await db.scalar(select(EmployerPayment.employer_id).where(lookup))
    if employer_id is None:
        yield None, None
        return
    async with _get_domain_lock(f"hr_billing:{employer_id}"):
        employer = await db.scalar(
            select(Employer).where(Employer.id == employer_id)
            .with_for_update().execution_options(populate_existing=True)
        )
        payment = await db.scalar(
            select(EmployerPayment).where(lookup, EmployerPayment.employer_id == employer_id)
            .with_for_update().execution_options(populate_existing=True)
        )
        yield payment, employer


def _order_same_time(payments: List[EmployerPayment]) -> List[EmployerPayment]:
    """Для старых оплат с одинаковым временем восстанавливаем порядок по снимкам, не по UUID."""
    if len(payments) < 2:
        return payments
    at = _to_utc_aware(payments[0].paid_at)
    if at is None:
        raise ConflictError("Не указана дата оплаты подписки")
    by_before = {_Plan.before(p): p for p in payments}
    after = {plan.grant(p, at) for plan, p in by_before.items()}
    starts = by_before.keys() - after
    if len(starts) != 1 or len(by_before) != len(payments):
        raise ConflictError("Неоднозначный порядок одновременных оплат подписки")
    plan = starts.pop()
    ordered = []
    while plan in by_before:
        item = by_before.pop(plan)
        ordered.append(item)
        plan = plan.grant(item, at)
    if by_before:
        raise ConflictError("Не удалось связать снимки одновременных оплат подписки")
    return ordered


async def _revoke_subscription(db: AsyncSession, employer: Employer, payment: EmployerPayment) -> None:
    """Исключаем покупку и заново применяем только следующие оплаченные подписки."""
    paid_at = _to_utc_aware(payment.paid_at)
    if paid_at is None:
        raise ConflictError(f"Не указана дата оплаты для {payment.id}")
    corrected = _Plan.before(payment)
    expected = corrected.grant(payment, paid_at)
    subscriptions = await db.scalars(
        select(EmployerPayment).where(
            EmployerPayment.employer_id == employer.id,
            EmployerPayment.status == PaymentStatus.succeeded,
            EmployerPayment.tariff_type != "likes_boost",
            EmployerPayment.paid_at >= payment.paid_at,
        ).order_by(EmployerPayment.paid_at, EmployerPayment.id)
        .with_for_update().execution_options(populate_existing=True)
    )
    ordered = []
    for _, group in groupby(subscriptions, key=lambda p: p.paid_at):
        ordered.extend(_order_same_time(list(group)))
    # Запрос включает возвращаемую покупку и, возможно, более ранние оплаты той же секунды.
    for other in ordered[ordered.index(payment) + 1:]:
        original = _Plan.before(other)
        corrected = corrected.preserve_edits(expected, original)
        # При следующем возврате нельзя восстановить уже отменённую покупку.
        other.previous_snapshot_json = corrected.snapshot(**json.loads(other.previous_snapshot_json))
        paid_at = _to_utc_aware(other.paid_at)
        assert paid_at is not None  # WHERE paid_at >= ...
        expected = original.grant(other, paid_at)
        corrected = corrected.grant(other, paid_at)
    corrected.preserve_edits(expected, _Plan.current(employer)).apply(employer)


async def confirm_hr_payment(
    db: AsyncSession, yookassa_payment_id: str
) -> Optional[EmployerPayment]:
    """
    Идемпотентно подтверждает B2B-платёж HR и применяет тариф или суточный буст лайков.
    Сохраняет previous_snapshot_json для точного отката при refund/cancel.
    """
    clean_yk_id = str(yookassa_payment_id or "").strip()
    if not clean_yk_id:
        return None

    async with _locked_payment(db, clean_yk_id) as (payment, employer):
        if payment is None or employer is None:
            return None

        if payment.status == PaymentStatus.succeeded:
            return payment
        if payment.status in (PaymentStatus.refunded, PaymentStatus.canceled):
            logger.warning(f"Attempt to confirm {payment.status.value} HR payment {clean_yk_id}")
            return None

        now_utc = datetime.now(timezone.utc)
        # Даже при одинаковом времени системных часов порядок выдачи прав однозначен.
        latest = await db.scalar(select(func.max(EmployerPayment.paid_at)).where(
            EmployerPayment.employer_id == employer.id,
        ))
        last_paid_at = _to_utc_aware(latest)
        if last_paid_at is not None and last_paid_at >= now_utc:
            now_utc = last_paid_at + timedelta(microseconds=1)
        plan = _Plan.current(employer)
        snapshot_json = plan.snapshot(
            bonus_likes_today=employer.bonus_likes_today, bonus_likes_date=employer.bonus_likes_date,
        )

        if payment.tariff_type == "likes_boost":
            inc = max(1, int(payment.granted_bonus_likes or 50))
            current_active_bonus = get_active_bonus_likes(employer, now_utc)
            employer.bonus_likes_today = current_active_bonus + inc
            employer.bonus_likes_date = today_msk_str(now_utc)
        else:
            plan.grant(payment, now_utc).apply(employer)

        payment.previous_snapshot_json = snapshot_json
        payment.status = PaymentStatus.succeeded
        payment.paid_at = now_utc
        payment.updated_at = now_utc

        await db.commit()
        await db.refresh(payment)
        await db.refresh(employer)

    # Best-effort уведомления рекрутерам компании и суперадмину
    try:
        recs = await get_active_recruiters_for_employer(db, employer.id)
        msg_hr = (
            f"💳 <b>Тариф HR успешно оплачен и активирован!</b>\n\n"
            f"🏢 Компания: <b>{employer.company_name}</b>\n"
            f"📦 Услуга: <b>{payment.tariff_title}</b> ({float(payment.amount_rub):.0f} ₽)\n"
            f"📌 Лимит вакансий: <b>{employer.max_active_vacancies}</b>\n"
            f"❤️ Лайков в день: <b>{employer.daily_likes_limit + get_active_bonus_likes(employer)}</b>"
        )
        for r in recs:
            await _send_tg_safe(
                r.tg_user_id,
                msg_hr,
                db=db,
                startapp="hr_home",
                btn_text="💼 Открыть HR-кабинет",
            )
        if settings.SUPERADMIN_ID:
            await _send_tg_safe(
                settings.SUPERADMIN_ID,
                f"💰 <b>B2B-оплата HR ({float(payment.amount_rub):.0f} ₽)</b>\n"
                f"🏢 {employer.company_name} (#{employer.id})\n"
                f"📦 {payment.tariff_title}",
                db=db,
            )
    except Exception as exc:
        logger.debug(f"HR payment notification skipped: {exc}")

    return payment


async def refund_hr_payment(
    db: AsyncSession, yookassa_payment_id: str, reason: str = "refund"
) -> Optional[EmployerPayment]:
    """Идемпотентный откат B2B-тарифа/буста HR по сохранённому previous_snapshot_json."""
    clean_yk_id = str(yookassa_payment_id or "").strip()
    if not clean_yk_id:
        return None

    async with _locked_payment(db, clean_yk_id) as (payment, employer):
        if payment is None:
            return None
        target_status = PaymentStatus.canceled if reason == "canceled" else PaymentStatus.refunded
        if payment.status in (PaymentStatus.refunded, PaymentStatus.canceled):
            return payment

        if payment.status == PaymentStatus.succeeded and employer is not None:
            if payment.tariff_type == "likes_boost":
                if payment.paid_at and employer.bonus_likes_date == today_msk_str(payment.paid_at):
                    inc = max(1, int(payment.granted_bonus_likes or 50))
                    employer.bonus_likes_today = max(0, int(employer.bonus_likes_today or 0) - inc)
            else:
                await _revoke_subscription(db, employer, payment)

        payment.status = target_status
        payment.updated_at = datetime.now(timezone.utc)
        await db.commit()
        await db.refresh(payment)
        return payment


async def create_hr_payment(
    db: AsyncSession,
    *,
    employer: Employer,
    tariff_code: str,
    return_url: Optional[str] = None,
    recruiter_id: Optional[uuid.UUID] = None,
) -> Dict[str, Any]:
    """Создаёт B2B-платёж HR в ЮКассе (или автоподтверждает в dev/test без ключей)."""
    clean_code = str(tariff_code or "").strip()
    catalog = await get_hr_tariffs_catalog()
    tariff = next((t for t in catalog if t.get("code") == clean_code), None)
    if not tariff or not tariff.get("is_active", True):
        raise NotFoundError("Выбранный тариф не найден или отключён")

    price = int(tariff.get("price") or 0)
    tariff_type = str(tariff.get("tariff_type") or "subscription")
    if tariff_type == "free" or price <= 0:
        raise ValidationError("Бесплатный тариф не требует оплаты")

    payment = EmployerPayment(
        id=uuid.uuid4(),
        employer_id=employer.id,
        initiated_by_recruiter_id=recruiter_id,
        tariff_code=clean_code,
        tariff_type=tariff_type,
        tariff_title=str(tariff.get("name") or clean_code)[:120],
        amount_rub=float(price),
        duration_days=int(tariff.get("duration_days") or 30) if tariff_type == "subscription" else 1,
        granted_max_vacancies=int(tariff.get("max_active_vacancies") or 0) or None,
        granted_daily_likes=int(tariff.get("daily_likes_limit") or 0) or None,
        granted_bonus_likes=int(tariff.get("bonus_likes") or 0) or None,
        status=PaymentStatus.pending,
    )
    db.add(payment)
    await db.commit()
    await db.refresh(payment)

    has_yk, shop_id, secret_key = _has_yookassa_credentials()
    is_dev_or_test = _is_dev_or_test_env()

    if has_yk:
        from yookassa import Configuration, Payment as YKPayment

        Configuration.account_id = shop_id
        Configuration.secret_key = secret_key

        effective_return_url = return_url or f"{settings.DOMAIN.rstrip('/')}/employer/billing?payment_id={payment.id}"
        payment_data = {
            "amount": {"value": f"{price}.00", "currency": "RUB"},
            "confirmation": {"type": "redirect", "return_url": effective_return_url},
            "capture": True,
            "description": f"StudMatch HR: {payment.tariff_title} (employer_id={employer.id})",
            "metadata": {
                "hr_payment_id": str(payment.id),
                "employer_id": str(employer.id),
                "tariff_code": clean_code,
            },
        }
        try:
            loop = asyncio.get_running_loop()
            yk_payment = await loop.run_in_executor(
                None,
                functools.partial(YKPayment.create, payment_data, idempotency_key=str(payment.id)),
            )
            payment.yookassa_payment_id = yk_payment.id
            await db.commit()
            return {
                "status": "ok",
                "payment": _serialize_hr_payment(payment),
                "payment_url": yk_payment.confirmation.confirmation_url,
                "confirmation_url": yk_payment.confirmation.confirmation_url,
                "auto_completed": False,
            }
        except Exception as exc:
            logger.error(f"Error creating HR YooKassa payment: {exc}", exc_info=True)
            if not is_dev_or_test:
                raise ValidationError("Ошибка связи с платёжным шлюзом ЮКасса. Попробуйте позже.")

    if not is_dev_or_test:
        raise ValidationError("Платёжный шлюз ЮКасса временно недоступен")

    # Dev / test демо-подтверждение
    demo_yk_id = f"demo_hr_yk_{payment.id}"
    payment.yookassa_payment_id = demo_yk_id
    await db.commit()
    confirmed = await confirm_hr_payment(db, demo_yk_id)
    return {
        "status": "ok",
        "payment": _serialize_hr_payment(confirmed or payment),
        "payment_url": None,
        "confirmation_url": None,
        "auto_completed": True,
    }


async def check_hr_payment_status(
    db: AsyncSession,
    *,
    employer_id: int,
    payment_id: uuid.UUID,
) -> Dict[str, Any]:
    """Проверяет статус платежа HR и при необходимости подтягивает статус из ЮКассы."""
    res = await db.execute(
        select(EmployerPayment).where(
            EmployerPayment.id == payment_id,
            EmployerPayment.employer_id == employer_id,
        )
    )
    payment = res.scalar_one_or_none()
    if payment is None:
        raise NotFoundError("Платёж не найден")

    if payment.status == PaymentStatus.pending and payment.yookassa_payment_id:
        has_yk, shop_id, secret_key = _has_yookassa_credentials()
        if has_yk:
            try:
                from yookassa import Configuration, Payment as YKPayment

                Configuration.account_id = shop_id
                Configuration.secret_key = secret_key
                loop = asyncio.get_running_loop()
                yk_obj = await loop.run_in_executor(
                    None, functools.partial(YKPayment.find_one, payment.yookassa_payment_id)
                )
                if yk_obj and getattr(yk_obj, "status", None) == "succeeded" and getattr(yk_obj, "paid", False):
                    updated = await confirm_hr_payment(db, payment.yookassa_payment_id)
                    if updated:
                        payment = updated
                elif yk_obj and getattr(yk_obj, "status", None) == "canceled":
                    updated = await refund_hr_payment(db, payment.yookassa_payment_id, reason="canceled")
                    if updated:
                        payment = updated
            except Exception as exc:
                logger.warning(f"Failed checking HR payment status {payment.id}: {exc}")

    return _serialize_hr_payment(payment)
