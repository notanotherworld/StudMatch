from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select

from database.models import (
    GrowthReferral,
    GrowthPartner,
    PartnerApplication,
    University,
    User,
)
from scripts.test_partner_desk import seed, url
from scripts.test_webapp_signup import mini  # noqa: F401

pytestmark = pytest.mark.asyncio


async def test_progress(mini):
    client, sessions, _ = mini
    await seed(sessions)
    data = (await client.get(url)).json()
    progress = data["progress"]
    assert progress["campus"] is None
    assert progress["analytics"]["buyers"] == 1
    assert progress["analytics"]["conversion"] == 96.2
    assert all(b["earned"] == (b["goal"] <= 25) for b in progress["badges"])
    assert any(b["goal"] == 25 for b in progress["badges"])


async def test_moscow_week_and_ranks(mini):
    from services.partner_progress import overview

    _, sessions, _ = mini
    await seed(sessions)
    monday = datetime(2026, 12, 20, 21, tzinfo=UTC)
    before = monday - timedelta(seconds=1)
    now = monday + timedelta(days=1)
    async with sessions() as db:
        db.add_all(
            [
                University(id=i, name=n, short_name=n, city="Москва")
                for i, n in [(17, "Alpha"), (18, "Beta")]
            ]
        )
        db.add_all([User(id=i, consent_given=True) for i in (528, 529)])
        await db.flush()
        (await db.get(User, 401)).university_id = 18
        for i, campus in [(401, 17), (527, 18), (528, 17), (529, 18)]:
            db.add(
                PartnerApplication(
                    user_id=i, plan="План по вузу", campus=campus, status="approved"
                )
            )
            await db.merge(
                GrowthPartner(user_id=i, approved_at=before, enabled=i != 529)
            )
        for ref in await db.scalars(select(GrowthReferral)):
            ref.joined = before if ref.buyer_id == 500 else monday
            ref.activated_at = monday if ref.buyer_id == 500 else now
            if ref.buyer_id in (501, 502):
                ref.partner_id = 527 if ref.buyer_id == 501 else 528
                (await db.get(User, ref.buyer_id)).referrer_id = ref.partner_id
            if ref.buyer_id == 525:
                ref.activated_at = now + timedelta(seconds=1)
        await db.flush()
        data = await overview(db, 401, now=now)
        assert data["weekly"] == dict(start="2026-12-21", registered=23, active=23)
        assert data["analytics"]["days"] == [
            dict(date="2026-12-21", registered=23, active=1),
            dict(date="2026-12-22", registered=0, active=22),
        ]
        assert data["campus"] == "Alpha"
        assert data["teams"] == [
            dict(label="Alpha", score=24, rank=1, me=True),
            dict(label="Beta", score=1, rank=2, me=False),
        ]
        assert [(a["score"], a["rank"], a["me"]) for a in data["people"]] == [
            (23, 1, True),
            (1, 2, False),
            (1, 2, False),
        ]
        assert all(set(a) == {"label", "score", "rank", "me"} for a in data["people"])
        assert not any(token in str(data) for token in ("401", "527", "528", "Secret"))
