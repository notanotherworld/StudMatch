from datetime import datetime, timezone
from typing import Literal
from uuid import UUID
from database.models import ShadowPayout as Pay
from fastapi import APIRouter, Depends, Form, HTTPException, Request, Query
from fastapi.responses import RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import select, update, func, cast, String
from database.models import (
    PartnerApplication as App,
    University,
    AdminAuditLog,
    GrowthPartner,
)
from web.dependencies import require_superadmin, check_csrf, get_db
from web.services.partner_apply import campus, check_place, schools

router = APIRouter()
templates = Jinja2Templates(directory="web/templates")


def versions():
    return select(func.count(AdminAuditLog.id)).where(
        AdminAuditLog.target_type == "partner_application",
        AdminAuditLog.action.in_(["partner_pause", "partner_resume"]),
    )


@router.post("/partners/{uid}/state", dependencies=[Depends(check_csrf)])
async def change(
    uid: int,
    action: Literal["pause", "resume"] = Form(...),
    version: int = Form(...),
    admin=Depends(require_superadmin),
    db=Depends(get_db),
):
    app = await db.get(App, uid, with_for_update=True, populate_existing=True)
    partner = await db.get(
        GrowthPartner, uid, with_for_update=True, populate_existing=True
    )
    resume = action == "resume"
    if (
        not app
        or app.status != "approved"
        or not partner
        or partner.enabled == resume
        or version
        != await db.scalar(versions().where(AdminAuditLog.target_id == str(uid)))
    ):
        raise HTTPException(409, "Обновите список")
    if resume:
        if not await campus(db, uid):
            raise HTTPException(409, "Участие недоступно")
        await check_place(db, app.campus)
    else:
        await db.get(University, app.campus, with_for_update=True)
        first = await db.scalar(
            select(App)
            .where(App.campus == app.campus, App.status == "waiting")
            .order_by(App.submitted, App.user_id)
            .limit(1)
            .with_for_update()
        )
        if first:
            first.status = "pending"
    partner.enabled = resume
    db.add(
        AdminAuditLog(
            admin_id=admin.id,
            admin_login=admin.login,
            action="partner_" + action,
            target_type="partner_application",
            target_id=str(uid),
        )
    )
    await db.commit()
    return RedirectResponse("/admin/partners", status_code=303)


@router.get("/partners")
async def queue(
    request: Request,
    page: int = Query(1, ge=1),
    admin=Depends(require_superadmin),
    db=Depends(get_db),
):
    rows = (
        await db.execute(
            select(
                App,
                University.name,
                GrowthPartner.enabled,
                versions()
                .where(AdminAuditLog.target_id == cast(App.user_id, String))
                .scalar_subquery(),
            )
            .select_from(App)
            .outerjoin(GrowthPartner, GrowthPartner.user_id == App.user_id)
            .join(University, University.id == App.campus)
            .order_by(
                (App.status == "pending").desc(), App.submitted.desc(), App.user_id
            )
            .offset((page - 1) * 30)
            .limit(31)
        )
    ).all()
    return templates.TemplateResponse(
        request=request,
        name="admin/partners.html",
        context={
            "rows": rows[:30],
            "free": {u["id"]: u["free"] for u in await schools(db)},
            "more": len(rows) > 30,
            "page": page,
            "admin": admin,
        },
        headers={"Cache-Control": "private, no-store"},
    )


@router.post("/partners/{uid}", dependencies=[Depends(check_csrf)])
async def review(
    uid: int,
    decision: Literal["approved", "rejected"] = Form(...),
    reason: str = Form("", max_length=300),
    admin=Depends(require_superadmin),
    db=Depends(get_db),
    revision: str = Form("", max_length=64),
):
    approved = decision == "approved"
    if not approved and not reason.strip():
        raise HTTPException(422, "Укажите причину отказа")
    school = await campus(db, uid, True)
    if approved and not school:
        raise HTTPException(409, "Аккаунт или вуз недоступен")
    now = datetime.now(timezone.utc)
    current = await db.get(App, uid, populate_existing=True, with_for_update=True)
    if not current or current.status != "pending":
        raise HTTPException(409, "Заявка уже обработана")
    if isinstance(revision, str) and revision:
        if current.submitted.isoformat() != revision:
            raise HTTPException(409, "Заявка обновлена")
    elif await db.scalar(
        select(AdminAuditLog.id)
        .where(
            AdminAuditLog.target_type == "partner_application",
            AdminAuditLog.target_id == str(uid),
            AdminAuditLog.action == "partner_rejected",
        )
        .limit(1)
    ):
        raise HTTPException(409, "Обновите список заявок")
    guard = [App.user_id == uid, App.status == "pending"]
    if approved:
        await check_place(db, current.campus)
        guard.append(App.campus == current.campus)
    claimed = await db.scalar(
        update(App)
        .where(*guard)
        .values(
            status=decision,
            reviewer=admin.id,
            decided=now,
            reason=None if approved else reason.strip(),
        )
        .returning(App.user_id)
    )
    if claimed is None:
        raise HTTPException(409, "Заявка уже обработана или вуз изменился")
    if approved:
        if await db.get(GrowthPartner, uid):
            await db.rollback()
            raise HTTPException(409, "Участник уже существует")
        db.add(GrowthPartner(user_id=uid, approved_at=now, enabled=True))
    db.add(
        AdminAuditLog(
            admin_id=admin.id,
            admin_login=admin.login,
            action="partner_" + decision,
            target_type="partner_application",
            target_id=str(uid),
        )
    )
    await db.commit()
    return RedirectResponse("/admin/partners", status_code=303)


@router.get("/partners/payouts")
async def payouts(
    request: Request,
    page: int = Query(1, ge=1),
    admin=Depends(require_superadmin),
    db=Depends(get_db),
):
    rows = (
        await db.scalars(
            select(Pay)
            .order_by(
                (Pay.status == "pending").desc(), Pay.created.desc(), Pay.id.desc()
            )
            .offset((page - 1) * 30)
            .limit(31)
        )
    ).all()
    return templates.TemplateResponse(
        request=request,
        name="admin/shadow_payouts.html",
        context={
            "rows": rows[:30],
            "more": len(rows) > 30,
            "page": page,
            "admin": admin,
        },
        headers={"Cache-Control": "private, no-store"},
    )


@router.post("/partners/payouts/{rid}", dependencies=[Depends(check_csrf)])
async def payout_review(
    rid: UUID,
    decision: Literal["confirmed", "rejected"] = Form(...),
    admin=Depends(require_superadmin),
    db=Depends(get_db),
):
    from services.shadow_payout import decide

    await decide(db, rid, admin, decision)
    return RedirectResponse("/admin/partners/payouts", status_code=303)


@router.get("/partners/analytics")
async def analytics(
    request: Request,
    days: int = 30,
    admin=Depends(require_superadmin),
    db=Depends(get_db),
):
    from services.partner_stats import report

    if days not in (7, 30, 90):
        raise HTTPException(422, "Выберите 7, 30 или 90 дней")
    return templates.TemplateResponse(
        request=request,
        name="admin/partner_stats.html",
        context={"days": days, "admin": admin, **await report(db, days)},
        headers={"Cache-Control": "private, no-store"},
    )
