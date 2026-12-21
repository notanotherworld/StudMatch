from datetime import datetime, UTC, timedelta
import pytest
from scripts.test_webapp_signup import mini  # noqa: F401
from database.models import (
    User,
    Profile,
    GrowthPartner,
    GrowthReferral,
    GrowthEntry,
    Payment,
    PaymentProduct,
)

pytestmark = pytest.mark.asyncio
url = "/api/webapp/ambassador/desk"


async def seed(s):
    now = datetime.now(UTC) - timedelta(days=1)
    async with s() as db:
        (await db.get(User, 401)).consent_given = True
        db.add_all(
            [
                User(id=i, consent_given=True, email_verified=True)
                for i in range(500, 528)
            ]
        )
        await db.flush()
        for uid in (401, 527):
            db.add(GrowthPartner(user_id=uid, approved_at=now))
        await db.flush()
        for i in range(500, 527):
            u = await db.get(User, i)
            u.referrer_id = 401
            u.deactivated = i == 526
            db.add(Profile(user_id=i, name="Secret", is_complete=True))
            db.add(
                GrowthReferral(
                    buyer_id=i,
                    partner_id=401,
                    joined=now,
                    activated_at=None if i == 525 else now,
                )
            )
        for uid, percent in [(401, 15), (527, 25)]:
            p = Payment(user_id=500, product=PaymentProduct.premium_1m, amount_rub=100)
            db.add(p)
            await db.flush()
            for refund, delta in [(0, percent * 100), (5000, -percent * 50)]:
                db.add(
                    GrowthEntry(
                        payment_id=p.id,
                        partner_id=uid,
                        percent=percent,
                        paid=now,
                        gross=10000,
                        refunded=refund,
                        delta=delta,
                    )
                )
        await db.commit()


async def test_desk(mini):
    c, s, _ = mini
    assert (await c.get(url)).status_code == 403
    await seed(s)
    response = await c.get(url + "?partner_id=527")
    assert "no-store" in response.headers["cache-control"]
    data = response.json()
    assert (data["registered"], data["active"], data["rate"], data["next"]) == (
        26,
        25,
        17,
        50,
    )
    assert (data["credited"], data["reversed"], data["net"]) == (1500, 750, 750)
    assert [r["delta"] for r in data["history"]] == [-750, 1500]
    assert all(
        set(r) == {"date", "delta", "percent", "kind"} and r["percent"] == 15
        for r in data["history"]
    )
    assert (
        "Secret" not in response.text
        and not (await c.get(url + "?page=2")).json()["history"]
    )
    async with s() as db:
        (await db.get(GrowthPartner, 401)).enabled = False
        await db.commit()
    assert (await c.get(url)).status_code == 403


async def test_ui_desk(mini):
    from scripts.test_deck_ui import deck

    c, s, _ = mini
    await seed(s)
    calls = []

    async def api(path, q, req):
        if path == "ambassador":
            return (await c.get("/api/webapp/ambassador")).json()
        if path == "ambassador/desk":
            calls.append(req.method)
            if len(calls) == 1:
                return {"code": 503}
            return (await c.get(url)).json()

    async with deck(api) as p:
        await p.set_viewport_size(dict(width=320, height=568))
        await p.click(".nav-tab-btn[data-tab=profile]")
        await p.click("#partnerBtn")
        await p.click("#deskRetry", timeout=2000)
        await p.wait_for_selector("#partnerDesk progress")
        text = await p.inner_text("#partnerDesk")
        for label in ["17%", "15%", "7,50", "Возврат", "Начисление", "Тестовый расчёт"]:
            assert label in text
        assert await p.locator("#partnerDialog").evaluate(
            "e=>e.scrollWidth<=e.clientWidth"
        )
        assert calls == ["GET", "GET"]
        await p.click("#deskInvite")
        await p.wait_for_selector("#inviteSheet[open]")
