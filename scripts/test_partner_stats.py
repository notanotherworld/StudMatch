from datetime import datetime, UTC, timedelta
import pytest
from sqlalchemy import select
from scripts.test_webapp_signup import mini  # noqa: F401
from scripts.test_partner_desk import seed
from database.models import (
    GrowthEntry,
    University,
    User,
    GrowthReferral,
    Admin,
    AdminRole,
)

pytestmark = pytest.mark.asyncio


async def test_report(mini):
    from services.partner_stats import report
    from services.growth import reverse

    c, s, _ = mini
    await seed(s)
    async with s() as db:
        db.add(University(id=1, name="College", short_name="College", city="City"))
        await db.flush()
        for uid in (500, 501):
            (await db.get(User, uid)).university_id = 1
        (await db.get(GrowthReferral, 501)).joined = datetime.now(UTC) - timedelta(
            days=12
        )
        pid = await db.scalar(
            select(GrowthEntry.payment_id).where(GrowthEntry.partner_id == 401)
        )
        await reverse(db, pid, 8000)
        await db.commit()
        data = await report(db, 7)
        t = data["total"]
        assert (t["registered"], t["active"], t["buyers"]) == (25, 24, 1)
        assert (t["gross"], t["refund"], t["net"], t["commission"], t["reversal"]) == (
            10000,
            8000,
            2000,
            300,
            1200,
        )
        assert (
            data["partners"][0]["label"] == "401"
            and data["partners"][0]["conversion"] == "96.0%"
        )
        assert (
            data["schools"][0]["label"] == "College"
            and data["schools"][0]["buyers"] == 1
        )
        assert (
            len(data["daily"]) == 7
            and sum(r["registered"] for r in data["daily"]) == 25
        )
        assert (await report(db, 30))["total"]["registered"] == 26


async def test_admin(mini):
    from web.routers.admin import partners
    from web.dependencies import get_current_admin, get_db

    c, s, _ = mini
    app = c._transport.app
    app.include_router(partners.router, prefix="/admin")
    path = "/admin/partners/analytics"
    assert (await c.get(path)).headers.get("location") == "/admin/login"
    async with s() as db:
        admin = Admin(login="fixture", role=AdminRole.moderator)
        app.dependency_overrides[get_current_admin] = lambda: admin
        app.dependency_overrides[get_db] = lambda: db
        assert (await c.get(path)).status_code == 403
        admin.role = AdminRole.superadmin
        c.cookies.set("admin_token", "test")
        assert (await c.get(path + "?days=8")).status_code == 422
        assert "Пока нет данных" in (await c.get(path)).text
        await seed(s)
        page = await c.get(path + "?days=7")
        assert page.status_code == 200 and "no-store" in page.headers["cache-control"]
        assert (
            "96.2%" in page.text and "Secret" not in page.text and "50,00" in page.text
        )
        assert path in (await c.get("/admin/partners")).text
