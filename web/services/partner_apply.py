from fastapi import Depends, HTTPException, Response
from pydantic import BaseModel, ConfigDict, Field, StrictBool
from datetime import datetime, timezone
from sqlalchemy import select, update
from database.models import PartnerApplication as App, User, University, GrowthPartner
from database.project_notices import insert


class Submission(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    plan: str = Field(min_length=10, max_length=600)
    accepted: StrictBool
    revision: str | None = Field(default=None, max_length=64)


async def campus(db, uid, lock=False):
    query = (
        select(User.university_id)
        .join(University, University.id == User.university_id)
        .where(
            User.id == uid,
            User.consent_given,
            User.is_active,
            ~User.is_fake,
            ~User.deactivated,
            University.is_active,
        )
    )
    return await db.scalar(query.with_for_update(of=User) if lock else query)


def install(router, student, session):
    path = "/api/webapp/ambassador"

    from fastapi import Query
    from services.partner_desk import overview

    from services.shadow_payout import Intent, reserve

    @router.post(path + "/payout")
    async def simulate_payout(data: Intent, user=Depends(student), db=Depends(session)):
        return await reserve(db, user.id, data)

    @router.get(path + "/desk")
    async def partner_desk(
        response: Response,
        page: int = Query(1, ge=1, le=1000000),
        user=Depends(student),
        db=Depends(session),
    ):
        response.headers["Cache-Control"] = "private, no-store"
        data = await overview(db, user.id, page)
        if data is None:
            raise HTTPException(403, "Кабинет недоступен")
        return data

    @router.get(path)
    async def partner_status(
        response: Response, user=Depends(student), db=Depends(session)
    ):
        response.headers["Cache-Control"] = "private, no-store"
        partner = await db.get(GrowthPartner, user.id)
        if partner:
            return {"status": "approved" if partner.enabled else "disabled"}
        app = await db.get(App, user.id)
        if app and app.status == "rejected":
            return {
                "status": app.status,
                "reason": app.reason,
                "plan": app.plan,
                "revision": app.submitted.isoformat(),
            }
        if app:
            return {"status": app.status, "reason": app.reason}
        return {"status": "new" if await campus(db, user.id) else "ineligible"}

    @router.post(path)
    async def apply_partner(
        data: Submission, user=Depends(student), db=Depends(session)
    ):
        if not data.accepted:
            raise HTTPException(422, "Подтверди отправку")
        school = await campus(db, user.id, True)
        if not school:
            raise HTTPException(403, "Проверь данные вуза и статус аккаунта")
        if await db.get(GrowthPartner, user.id):
            raise HTTPException(409, "Статус изменился")
        if data.revision:
            previous = await db.get(
                App, user.id, populate_existing=True, with_for_update=True
            )
            if (
                not previous
                or previous.status != "rejected"
                or previous.submitted.isoformat() != data.revision
            ):
                raise HTTPException(409, "Статус изменился")
            if previous.plan.strip() == data.plan:
                raise HTTPException(422, "Обновите план с учётом замечаний")
            changed = await db.scalar(
                update(App)
                .where(
                    App.user_id == user.id,
                    App.status == "rejected",
                    App.decided == previous.decided,
                )
                .values(
                    plan=data.plan,
                    campus=school,
                    status="pending",
                    submitted=datetime.now(timezone.utc),
                    reason=None,
                    reviewer=None,
                    decided=None,
                )
                .returning(App.user_id)
            )
            if changed is None:
                raise HTTPException(409, "Статус изменился")
            await db.commit()
            return {"status": "pending"}
        created = await db.scalar(
            insert(db)(App)
            .values(user_id=user.id, campus=school, plan=data.plan)
            .on_conflict_do_nothing()
            .returning(App.user_id)
        )
        if created is None:
            raise HTTPException(409, "Заявка уже существует")
        await db.commit()
        return {"status": "pending"}
