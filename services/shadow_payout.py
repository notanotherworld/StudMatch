"""Simulation only. Never call a payment provider or change a student's credits."""

from datetime import datetime, UTC
from uuid import UUID
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, func, update
from database.models import (
    ShadowPayout as Pay,
    GrowthEntry,
    GrowthPartner as Partner,
    User,
)
from services.growth import eligible, utc


class Intent(BaseModel):
    model_config = ConfigDict(extra="forbid")
    amount: int = Field(strict=True, gt=0, le=9007199254740991)
    request_id: UUID


async def lock(db, uid, check=True):
    if db.get_bind().dialect.name == "sqlite":
        await db.execute(
            update(Partner)
            .where(Partner.user_id == uid)
            .values(enabled=Partner.enabled)
        )
    query = select(Partner.user_id).where(Partner.user_id == uid)
    if check:
        query = query.join(User, User.id == Partner.user_id).where(
            Partner.enabled,
            Partner.approved_at <= datetime.now(UTC),
            eligible(),
            User.consent_given,
        )
    if not await db.scalar(query.with_for_update(of=Partner)):
        raise HTTPException(403, "Кабинет недоступен")


async def wallet(db, uid):
    net = (
        select(func.coalesce(func.sum(GrowthEntry.delta), 0))
        .where(GrowthEntry.partner_id == uid)
        .scalar_subquery()
    )
    total, reserved, confirmed = (
        await db.execute(
            select(
                net,
                func.sum(Pay.amount).filter(Pay.status == "pending"),
                func.sum(Pay.amount).filter(Pay.status == "confirmed"),
            ).where(Pay.partner_id == uid)
        )
    ).one()
    reserved = int(reserved or 0)
    confirmed = int(confirmed or 0)
    rows = await db.scalars(
        select(Pay)
        .where(Pay.partner_id == uid)
        .order_by((Pay.status == "pending").desc(), Pay.created.desc(), Pay.id.desc())
        .limit(5)
    )
    return dict(
        reserved=reserved,
        confirmed=confirmed,
        available=max(0, int(total) - reserved - confirmed),
        shortfall=max(0, reserved + confirmed - int(total)),
        recent=[
            dict(amount=r.amount, status=r.status, date=utc(r.created).isoformat())
            for r in rows
        ],
    )


async def reserve(db, uid, intent):
    await lock(db, uid)
    old = await db.scalar(
        select(Pay).where(Pay.partner_id == uid, Pay.request_id == intent.request_id)
    )
    if old:
        if old.amount != intent.amount:
            raise HTTPException(409, "Сумма изменилась")
        return {"status": old.status}
    funds = await wallet(db, uid)
    if funds["reserved"] or intent.amount != funds["available"]:
        raise HTTPException(409, "Обновите кабинет")
    db.add(Pay(partner_id=uid, request_id=intent.request_id, amount=intent.amount))
    await db.commit()
    return {"status": "pending"}


async def decide(db, rid, admin, decision):
    from database.models import AdminAuditLog

    uid = await db.scalar(select(Pay.partner_id).where(Pay.id == rid))
    if uid is None:
        raise HTTPException(404, "Заявка не найдена")
    await lock(db, uid, check=decision == "confirmed")
    if decision == "confirmed" and (await wallet(db, uid))["shortfall"]:
        raise HTTPException(
            409, "После возврата недостаточно средств. Отклоните заявку."
        )
    result = await db.scalar(
        update(Pay)
        .where(Pay.id == rid, Pay.status == "pending")
        .values(status=decision, decided=datetime.now(UTC), reviewer=admin.id)
        .returning(Pay.id)
    )
    if not result:
        raise HTTPException(409, "Заявка уже обработана")
    db.add(
        AdminAuditLog(
            admin_id=admin.id,
            admin_login=admin.login,
            action="shadow_payout_" + decision,
            target_type="shadow_payout",
            target_id=str(rid),
        )
    )
    await db.commit()
