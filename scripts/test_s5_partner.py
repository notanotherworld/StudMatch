import pytest
from scripts.test_webapp_signup import mini  # noqa: F401
from scripts.test_partner_desk import seed
from database.models import User
from services.partner_stats import report
from services.partner_desk import overview

pytestmark = pytest.mark.asyncio


@pytest.mark.parametrize("days", [2, 3])
async def test_last_condition(mini, days):
    from datetime import UTC, datetime, timedelta
    from scripts.test_growth_activity import setup
    from services import growth

    _, sessions, _ = mini
    start = await setup(sessions)
    async with sessions() as db:
        u = await db.get(User, 401)
        u.email_verified = False
        await db.flush()
        for n in range(days):
            await growth.activity(db, 401, start + timedelta(days=n + 1))
        u.email_verified = True
        await growth.recheck(db, 401)
        await growth.recheck(db, 401)
        assert await growth.active_count(db, 402, datetime.now(UTC)) == int(days == 3)


async def test_history(mini):
    _, sessions, _ = mini
    await seed(sessions)
    async with sessions() as db:
        for inactive in [False, True]:
            (await db.get(User, 500)).deactivated = inactive
            await db.commit()
            stats = await report(db, 7)
            row = next(r for r in stats["partners"] if r["label"] == "401")
            desk = await overview(db, 401, 1)
            assert row["registered"] == 26 - int(inactive)
            assert row["active"] == 25 - int(inactive)
            assert row["commission"] == desk["net"] == 750
            assert row["buyers"] == 1 and row["refund"] == 5000


async def test_reapply(mini):
    from scripts.test_partner_apply import ready, body, url
    from web.routers.admin import partners
    from web.dependencies import get_current_admin, get_db, generate_csrf_token
    from database.models import Admin, AdminRole, AdminAuditLog, PartnerApplication
    from sqlalchemy import select
    from scripts.test_deck_ui import deck

    c, s, _ = mini
    await ready(s)
    assert (await c.post(url, json=body)).status_code == 200
    app = c._transport.app
    app.include_router(partners.router, prefix="/admin")
    path = "/admin/partners/401"
    async with s() as db:
        admin = Admin(
            login="fixture", password_hash="unused", role=AdminRole.superadmin
        )
        db.add(admin)
        await db.commit()
        app.dependency_overrides[get_current_admin] = lambda: admin
        app.dependency_overrides[get_db] = lambda: db
        c.cookies.set("admin_token", "test")
        payload = {
            "decision": "rejected",
            "reason": "Добавьте мероприятия",
            "csrf_token": generate_csrf_token("test"),
        }
        assert (await c.post(path, data=payload)).status_code == 303
        assert (await c.post(url, json=body)).status_code == 409
        data = (await c.get(url)).json()
        assert data["plan"] == body["plan"]

        async def api(route, q, req):
            if route == "ambassador":
                res = (
                    await c.post(url, json=req.post_data_json)
                    if req.method == "POST"
                    else await c.get(url + "?places=true")
                )
                return {"code": res.status_code, **res.json()}

        async with deck(api) as page:
            await page.click("[data-tab=profile]")
            await page.click("#partnerBtn")
            await page.click("#paNext")
            await page.click("#paNext")
            await page.wait_for_selector("#partnerDialog textarea")
            assert await page.input_value("#partnerDialog textarea") == body["plan"]
            assert not await page.is_checked("#partnerDialog input")
            await page.fill(
                "#partnerDialog textarea", "Встречи клуба и день карьеры в октябре"
            )
            await page.check("#partnerDialog input")
            await page.click("#partnerSend")
            await page.wait_for_selector('#partnerDialog :text("На рассмотрении")')
        payload["decision"] = "approved"
        assert (await c.post(path, data=payload)).status_code == 409
        row = await db.get(PartnerApplication, 401, populate_existing=True)
        payload["revision"] = row.submitted.isoformat()
        assert (await c.post(path, data=payload)).status_code == 303
        assert len((await db.scalars(select(AdminAuditLog))).all()) == 2
