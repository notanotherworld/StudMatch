import pytest
from scripts.test_webapp_signup import mini  # noqa: F401
from database.models import User, University, GrowthPartner

pytestmark = pytest.mark.asyncio
url = "/api/webapp/ambassador"
body = {"plan": "Встречи клуба и студенческие мероприятия <test>", "accepted": True}


async def ready(sessions):
    async with sessions() as db:
        db.add(University(id=1, name="College", short_name="College", city="City"))
        await db.flush()
        u = await db.get(User, 401)
        u.university_id = 1
        u.consent_given = True
        await db.commit()


async def test_apply(mini):
    c, s, _ = mini
    assert (await c.get(url)).json()["status"] == "ineligible"
    assert (await c.post(url, json=body)).status_code == 403
    await ready(s)
    assert (await c.get(url)).json()["status"] == "new"
    for change in [{"plan": " " * 40}, {"accepted": False}, {"status": "approved"}]:
        assert (await c.post(url, json={**body, **change})).status_code == 422
    assert (await c.post(url, json=body)).json()["status"] == "pending"
    assert (await c.post(url, json=body)).status_code == 409
    assert (await c.get(url)).json()["status"] == "pending"
    async with s() as db:
        assert await db.get(GrowthPartner, 401) is None


@pytest.mark.parametrize("decision", ["approved", "rejected"])
async def test_review(mini, decision):
    from web.routers.admin import partners
    from web.dependencies import get_current_admin, get_db, generate_csrf_token
    from database.models import Admin, AdminRole, AdminAuditLog
    from sqlalchemy import select

    c, s, _ = mini
    await ready(s)
    assert (await c.post(url, json=body)).status_code == 200
    app = c._transport.app
    app.include_router(partners.router, prefix="/admin")
    path = "/admin/partners"
    assert (await c.get(path)).headers["location"] == "/admin/login"
    async with s() as db:
        admin = Admin(login="fixture", password_hash="unused", role=AdminRole.moderator)
        db.add(admin)
        await db.commit()
        app.dependency_overrides[get_current_admin] = lambda: admin
        app.dependency_overrides[get_db] = lambda: db
        assert (await c.get(path)).status_code == 403
        admin.role = AdminRole.superadmin
        c.cookies.set("admin_token", "test")
        page = await c.get(path)
        assert "&lt;test&gt;" in page.text and 'href="/admin/partners"' in page.text
        assert "Свободно: 3 из 3" in page.text
        payload = {"decision": decision, "reason": "Нужен подробный план"}
        assert (await c.post(path + "/401", data=payload)).status_code == 403
        payload["csrf_token"] = generate_csrf_token("test")
        assert (await c.post(path + "/401", data=payload)).status_code == 303
        assert (await c.post(path + "/401", data=payload)).status_code == 409
        assert (await c.get(url)).json()["status"] == decision
        assert bool(await db.get(GrowthPartner, 401)) == (decision == "approved")
        assert len((await db.scalars(select(AdminAuditLog))).all()) == 1


async def test_ui(mini):
    from scripts.test_deck_ui import deck

    c, s, _ = mini
    await ready(s)
    posts = []

    async def api(path, q, req):
        if path != "ambassador":
            return
        if req.method == "POST":
            posts.append(req.post_data_json)
            result = await c.post(url, json=posts[-1])
        else:
            result = await c.get(url+"?places=true")
        return {"code": result.status_code, **result.json()}

    async with deck(api) as p:
        await p.set_viewport_size(dict(width=320, height=568))
        await p.click(".nav-tab-btn[data-tab=profile]")
        await p.click("#partnerBtn", timeout=2000)
        await p.click('#paNext',timeout=2000)
        assert '3 из 3' in await p.inner_text('#paFree')
        await p.click('#paNext')
        await p.fill("#partnerDialog textarea", body["plan"])
        await p.check("#partnerDialog input")
        await p.click("#partnerSend")
        await p.wait_for_selector('#partnerDialog :text("На рассмотрении")')
        await p.keyboard.press("Escape")
        await p.click("#partnerBtn")
        await p.wait_for_selector('#partnerDialog :text("На рассмотрении")')
        assert posts == [{**body,"campus":1}]
        assert await p.locator("#partnerDialog").evaluate(
            "e=>e.scrollWidth<=e.clientWidth"
        )