from uuid import uuid4
import pytest
from scripts.test_webapp_signup import mini  # noqa: F401
from scripts.test_partner_desk import seed, url

pytestmark = pytest.mark.asyncio
path = "/api/webapp/ambassador/payout"


async def test_reserve(mini):
    c, s, _ = mini
    body = {"request_id": str(uuid4()), "amount": 750}
    assert (await c.post(path, json=body)).status_code == 403
    await seed(s)
    assert (await c.post(path, json={**body, "amount": 751})).status_code == 409
    assert (await c.post(path, json={**body, "partner_id": 527})).status_code == 422
    for _ in range(2):
        assert (await c.post(path, json=body)).json()["status"] == "pending"
    assert (
        await c.post(path, json={**body, "request_id": str(uuid4())})
    ).status_code == 409
    wallet = (await c.get(url)).json()["wallet"]
    assert (
        wallet["reserved"] == 750
        and wallet["available"] == 0
        and wallet["confirmed"] == 0
    )
    assert len(wallet["recent"]) == 1


@pytest.mark.parametrize("refund", [True, False])
async def test_decide(mini, refund):
    from web.routers.admin import partners
    from web.dependencies import get_current_admin, get_db, generate_csrf_token
    from database.models import Admin, AdminRole, ShadowPayout, GrowthEntry
    from services.growth import reverse
    from sqlalchemy import select

    c, s, _ = mini
    await seed(s)
    body = {"request_id": str(uuid4()), "amount": 750}
    assert (await c.post(path, json=body)).status_code == 200
    app = c._transport.app
    app.include_router(partners.router, prefix="/admin")
    root = "/admin/partners/payouts"
    assert (await c.get(root)).headers.get("location") == "/admin/login"
    async with s() as db:
        admin = Admin(
            login="fixture", password_hash="unused", role=AdminRole.superadmin
        )
        db.add(admin)
        await db.commit()
        app.dependency_overrides[get_current_admin] = lambda: admin
        app.dependency_overrides[get_db] = lambda: db
        c.cookies.set("admin_token", "test")
        rid = await db.scalar(select(ShadowPayout.id))
        assert str(rid) in (await c.get(root)).text
        endpoint = root + "/" + str(rid)
        payload = {"decision": "confirmed"}
        assert (await c.post(endpoint, data=payload)).status_code == 403
        payload["csrf_token"] = generate_csrf_token("test")
        if refund:
            pid = await db.scalar(
                select(GrowthEntry.payment_id).where(GrowthEntry.partner_id == 401)
            )
            await reverse(db, pid, 10000)
            await db.commit()
            assert (await c.post(endpoint, data=payload)).status_code == 409
            payload["decision"] = "rejected"
        assert (await c.post(endpoint, data=payload)).status_code == 303
        assert (await c.post(endpoint, data=payload)).status_code == 409
        data = (await c.get(url)).json()["wallet"]
        assert (
            data["confirmed"] == (0 if refund else 750)
            and data["reserved"] == data["available"] == 0
        )
        assert (await c.post(path, json=body)).json()["status"] == payload["decision"]


async def test_ui(mini):
    from scripts.test_deck_ui import deck

    c, s, _ = mini
    await seed(s)
    posts = []

    async def api(route, q, req):
        if not route.startswith("ambassador"):
            return
        if req.method == "POST":
            posts.append(req.post_data_json)
            assert (await c.post(path, json=posts[-1])).status_code == 200
            return {"code": 503}
        return (await c.get("/api/webapp/" + route)).json()

    async with deck(api) as p:
        await p.set_viewport_size(dict(width=320, height=568))
        await p.click(".nav-tab-btn[data-tab=profile]")
        await p.click("#partnerBtn")
        await p.click("#simulatePayout", timeout=2000)
        assert not posts
        await p.click("#confirmSimulation")
        await p.wait_for_selector("#pendingSimulation")
        assert len(posts) == 1 and posts[0]["amount"] == 750
