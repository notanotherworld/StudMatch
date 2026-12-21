"""Shared student checkout. Each action owns its transaction boundaries."""

import asyncio
import logging
import os
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import select, update

from bot.config import settings
from database import crud
from database.models import Payment, PaymentProduct, PaymentStatus, ShopItem, User
from services import shop_catalog

log = logging.getLogger(__name__)
UNAVAILABLE = "Платежи временно недоступны."
CHANGED = "Условия покупки изменились. Обновите магазин."
MESSAGES = {
    "pending": "Ожидаем оплату.",
    "succeeded": "Оплата подтверждена.",
    "canceled": "Платёж отменён.",
    "refunded": "Оплата возвращена.",
}


def _provider():
    shop = str(settings.YOOKASSA_SHOP_ID or "").strip()
    secret = str(settings.YOOKASSA_SECRET_KEY or "").strip()
    if os.getenv("TESTING", "").lower() in ("true", "1") or not all(
        v and not v.startswith("your_") for v in (shop, secret)
    ):
        return None
    from yookassa import Configuration, Payment as Gateway

    Configuration.account_id, Configuration.secret_key = shop, secret
    return Gateway


def _demo():
    return settings.DEBUG or any(
        os.getenv(k, "").lower() in ("true", "1") for k in ("DEBUG", "TESTING")
    )


def _result(p=None, error=None):
    state = p.status.value if p else None
    return dict(
        status="error" if error else "success",
        ok=not error,
        message=error or MESSAGES[state],
        payment_id=str(p.id) if p else "",
        payment_status=state,
        payment_url=p.checkout_url if state == "pending" else None,
        auto_completed=state == "succeeded",
        is_succeeded=state == "succeeded",
        pack_code=p.product_code if p else None,
        amount_rub=float(p.amount_rub) if p else None,
    )


async def _quote(db, code, item):
    if not item:
        pack = next(
            (x for x in await shop_catalog.packages(db) if x["code"] == code), None
        )
        if pack:
            terms = {
                k: pack[k]
                for k in (
                    "credits",
                    "bonus",
                    "total_credits",
                    "is_starter",
                    "title",
                    "code",
                )
            }
            terms.update(on_sale=bool(pack.get('on_sale')), regular_price=pack.get('regular_price',pack['price']))
            if pack.get("bundle"):
                terms.update(
                    bundle=pack["bundle"],
                    rewards=pack["rewards"],
                    title=pack["title"] + " · " + pack["bundle_title"],
                )
            return PaymentProduct(code), pack["price"], dict(terms, kind="pack")
        return None
    product = "premium_1m" if code in ("premium_7d", "premium_30d") else code
    if product not in (
        "superlike_1",
        "superlike_3",
        "superlike_5",
        "superlike_10",
        "boost_24h",
        "premium_1m",
    ):
        return None
    row = await db.scalar(
        select(ShopItem)
        .where(ShopItem.code == code, ShopItem.is_active.is_(True))
        .execution_options(populate_existing=True)
    )
    if (
        row
        and row.price_rub
        and row.price_rub > 0
        and row.bonus_value > 0
        and row.bonus_type == product.split("_")[0]
    ):
        return (
            PaymentProduct(product),
            row.price_rub,
            dict(
                kind="item",
                code=code,
                title=row.title,
                bonus_type=row.bonus_type,
                bonus_value=row.bonus_value,
                duration_days=row.duration_days,
            ),
        )


async def _lock(db, model, where):
    # SQLite ignores FOR UPDATE; reserve the writer before reading in local/test runs.
    if db.get_bind().dialect.name == "sqlite":
        await db.execute(
            update(model)
            .where(where)
            .values(id=model.id)
            .execution_options(synchronize_session=False)
        )
    return await db.scalar(
        select(model)
        .where(where)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


async def _by_request(db, orders, request_id):
    p = (
        await db.scalar(orders.where(Payment.request_id == request_id))
        if request_id
        else None
    )
    if p is None and request_id:
        p = await db.scalar(
            orders.where(Payment.snapshot["aliases"][request_id.hex].as_string() == "1")
        )
    return p


async def lookup(db, uid, request_id):
    """Local records only: even a status sync can create a provider order."""
    from database.models import ShopReceipt

    orders = select(Payment).where(Payment.user_id == uid)
    payment = await _by_request(db, orders, request_id)
    if payment and payment.snapshot:
        return dict(_result(payment), found=True, request_id=str(request_id))
    receipt = await db.get(ShopReceipt, (uid, request_id))
    if receipt:
        return dict(status="success", found=True, request_id=str(request_id),
                    item_code=receipt.code, price=receipt.price)
    return dict(status="success", found=False)


async def create(
    db,
    uid,
    code,
    expected_price,
    request_id,
    expected_credits=None,
    item=False,
    expected_bundle="",
):
    user = await _lock(db, User, User.id == uid)
    if not user or not user.is_active:
        await db.commit()
        return _result(error="Аккаунт недоступен.")
    orders = (
        select(Payment)
        .where(Payment.user_id == uid)
        .execution_options(populate_existing=True)
    )
    p = await _by_request(db, orders, request_id)
    if p is None:
        quote = await _quote(db, code, item)
        if not quote:
            await db.commit()
            return _result(error="Товар недоступен.")
        product, price, terms = quote
        if terms.get("is_starter") and not await crud.check_user_can_buy_starter_pack(
            db, uid
        ):
            await db.commit()
            return _result(error="Стартовый набор уже был приобретён.")
        provider = _provider()
        if not provider and not _demo():
            await db.commit()
            return _result(error=UNAVAILABLE)
        terms.update(
            shop_id=str(settings.YOOKASSA_SHOP_ID) if provider else None,
            return_url=settings.YOOKASSA_RETURN_URL,
        )
        p = await db.scalar(
            orders.where(
                Payment.product_code == code,
                Payment.status == PaymentStatus.pending,
                Payment.snapshot.is_not(None),
            ).order_by(Payment.created_at.desc())
        )
        if p is None:
            p = Payment(
                id=uuid4(),
                user_id=uid,
                product=product,
                product_code=code,
                amount_rub=price,
                request_id=request_id,
                snapshot=terms,
                status=PaymentStatus.pending,
            )
        elif (
            request_id
            and (expected_price is None or expected_price == p.amount_rub)
            and (
                expected_credits is None
                or expected_credits == p.snapshot.get("total_credits")
            )
        ):
            # Never acquire a payment lock while holding the account lock (webhook takes them in reverse).
            pid = p.id
            await db.commit()
            p = await _lock(db, Payment, Payment.id == pid)
            aliases = dict(p.snapshot.get("aliases", {}))
            aliases[request_id.hex] = "1"
            p.snapshot = dict(p.snapshot, aliases=aliases)
    if (
        p.product_code != code
        or p.snapshot.get("bundle", "") != expected_bundle
        or p.snapshot["kind"] != ("item" if item else "pack")
        or expected_price is not None
        and expected_price != p.amount_rub
        or expected_credits is not None
        and expected_credits != p.snapshot.get("total_credits")
    ):
        await db.commit()
        return _result(error=CHANGED)
    pid = p.id
    db.add(p)
    await db.commit()  # Durable idempotency key before any provider I/O.
    return await _sync(db, uid, pid, creating=True)


def _payload(p):
    return {
        "amount": {"value": f"{p.amount_rub:.2f}", "currency": "RUB"},
        "capture": True,
        "confirmation": {"type": "redirect", "return_url": p.snapshot["return_url"]},
        "description": f"StudMatch: {p.snapshot['title']} (user_id={p.user_id})"[:128],
        "metadata": {
            "payment_id": str(p.id),
            "user_id": str(p.user_id),
            "product": p.product_code,
        },
    }


async def _sync(db, uid, pid, creating=False):
    p = await _lock(db, Payment, (Payment.id == pid) & (Payment.user_id == uid))
    if not p:
        await db.commit()
        return _result(error="Платёж не найден.")
    if p.status != PaymentStatus.pending or (creating and p.checkout_url):
        result = _result(p)
        await db.commit()
        return result
    provider = _provider()
    try:
        if (
            p.snapshot
            and p.snapshot.get("shop_id") is None
            and _demo()
            and not provider
        ):
            p.yookassa_payment_id = "demo-" + str(pid)
            status = "succeeded"
        else:
            if not provider or (
                p.snapshot
                and p.snapshot.get("shop_id") != str(settings.YOOKASSA_SHOP_ID)
            ):
                raise ValueError("Provider unavailable")
            if p.yookassa_payment_id:
                remote = await asyncio.to_thread(
                    provider.find_one, p.yookassa_payment_id
                )
            else:
                age = datetime.now(timezone.utc) - crud._to_utc_aware(p.created_at)
                if not p.snapshot or not timedelta(minutes=-1) <= age < timedelta(
                    hours=23
                ):
                    raise ValueError("Reconciliation required")
                remote = await asyncio.to_thread(
                    provider.create, _payload(p), idempotency_key=str(pid)
                )
            metadata = getattr(remote, "metadata", None) or {}
            if (
                not remote.id
                or (p.yookassa_payment_id and p.yookassa_payment_id != remote.id)
                or remote.amount.currency != "RUB"
                or Decimal(str(remote.amount.value)) != Decimal(str(p.amount_rub))
                or str(metadata.get("payment_id", pid)) != str(pid)
                or str(metadata.get("user_id", uid)) != str(uid)
            ):
                raise ValueError("Unexpected order")
            status = remote.status
            p.yookassa_payment_id = remote.id
            p.checkout_url = (
                getattr(getattr(remote, "confirmation", None), "confirmation_url", None)
                if status == "pending"
                else None
            )
        if status == "succeeded":
            await db.flush()
            await crud.confirm_payment(db, p.yookassa_payment_id)
            await db.refresh(p)
        elif status == "canceled":
            p.status = PaymentStatus.canceled
        result = _result(p)
        await db.commit()
        return result
    except Exception as exc:
        log.warning("Checkout reconciliation %s: %s", pid, type(exc).__name__)
        await db.rollback()
        p = await db.get(Payment, pid)
        return dict(
            _result(
                p,
                "Не удалось проверить оплату. Повторите проверку, не оплачивая заново.",
            ),
            payment_url=None,
        )


async def check(db, uid, payment_id):
    try:
        pid = UUID(str(payment_id))
    except ValueError:
        return _result(error="Неверный номер платежа.")
    return await _sync(db, uid, pid)


async def pending(db, uid):
    rows = await db.scalars(
        select(Payment)
        .where(
            Payment.user_id == uid,
            Payment.status == PaymentStatus.pending,
            Payment.snapshot.is_not(None),
        )
        .order_by(Payment.created_at.desc())
        .execution_options(populate_existing=True)
    )
    return [_result(row) for row in rows if row.snapshot]
