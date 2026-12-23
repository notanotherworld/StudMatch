import pytest
from scripts.test_webapp_signup import mini  # noqa: F401
from scripts.test_partner_apply import ready, body, url
from database.models import User, University, PartnerApplication as App, GrowthPartner
from datetime import datetime, UTC

pytestmark = pytest.mark.asyncio


async def test_wait(mini):
    from scripts.test_deck_ui import deck

    c, s, _ = mini
    await ready(s)
    async with s() as db:
        for uid in range(901, 904):
            db.add(User(id=uid, consent_given=True, university_id=1))
            await db.flush()
            db.add(App(user_id=uid, plan="План по вузу", campus=1, status="approved"))
            db.add(GrowthPartner(user_id=uid, approved_at=datetime.now(UTC)))
        await db.commit()

    async def api(path, q, req):
        if path.startswith("ambassador"):
            response = await c.request(
                req.method,
                "/api/webapp/" + path,
                params=q,
                json=req.post_data_json if req.post_data else None,
            )
            return {"code": response.status_code, **response.json()}

    async with deck(api) as page:
        await page.click("[data-tab=profile]")
        await page.click("#partnerBtn")
        await page.click("#paNext")
        assert "ожидания" in await page.inner_text("#paNext")
        await page.click("#paNext")
        await page.fill("#partnerDialog textarea", body["plan"])
        await page.check("#partnerDialog input")
        await page.click("#partnerSend")
        await page.wait_for_selector("#paLeave", timeout=2000)
        assert (await c.get(url)).json()["status"] == "waiting"
        await page.click("#paLeave")
        await page.click("#paConfirmLeave")
        await page.wait_for_selector("#paNext")
        assert (await c.get(url)).json()["status"] == "new"


async def test_management(mini):
    from web.routers.admin import partners
    from web.dependencies import get_current_admin, get_db, generate_csrf_token
    from database.models import Admin, AdminRole, AdminAuditLog
    from sqlalchemy import select
    import re

    c, s, _ = mini
    await ready(s)
    assert (await c.post(url, json=body)).status_code == 200
    app = c._transport.app
    app.include_router(partners.router, prefix="/admin")
    path = "/admin/partners/401/state"
    async with s() as db:
        admin = Admin(
            login="fixture", password_hash="unused", role=AdminRole.superadmin
        )
        db.add(admin)
        await db.commit()
        app.dependency_overrides[get_current_admin] = lambda: admin
        app.dependency_overrides[get_db] = lambda: db
        c.cookies.set("admin_token", "test")
        token = generate_csrf_token("test")
        assert (
            await c.post(
                "/admin/partners/401", data=dict(decision="approved", csrf_token=token)
            )
        ).status_code == 303
        payload = dict(action="pause", version=0, csrf_token=token)
        assert (await db.scalars(select(AdminAuditLog.action))).all() == [
            "partner_approved"
        ]
        for uid in (901, 902):
            db.add(User(id=uid, consent_given=True, university_id=1))
            await db.flush()
            db.add(App(user_id=uid, plan="План по вузу", campus=1, status="waiting"))
        await db.commit()
        admin.role = AdminRole.moderator
        assert (await c.post(path, data=payload)).status_code == 403
        admin.role = AdminRole.superadmin
        assert (
            await c.post(path, data=dict(action="pause", version=0))
        ).status_code == 403
        assert (await c.post(path, data=payload)).status_code == 303
        assert (await c.get(url)).json()["status"] == "disabled"
        assert (await db.get(App, 901)).status == "pending"
        assert (await db.get(App, 902)).status == "waiting"
        assert sorted((await db.scalars(select(AdminAuditLog.action))).all()) == [
            "partner_approved",
            "partner_pause",
        ]
        html = (await c.get("/admin/partners")).text
        assert "Возобновить" in html
        version = re.search(r'name="version" value="(\d+)"', html)[1]
        assert (
            await c.post(
                path, data=dict(action="resume", version=version, csrf_token=token)
            )
        ).status_code == 303
        assert (await c.post(path, data=payload)).status_code == 409
        assert (await c.get(url)).json()["status"] == "approved"
        assert sorted((await db.scalars(select(AdminAuditLog.action))).all()) == [
            "partner_approved",
            "partner_pause",
            "partner_resume",
        ]
