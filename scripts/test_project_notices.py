from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock
from uuid import UUID
import pytest
from scripts.test_skip_cooldown import deck  # noqa:F401
from scripts.test_application_domain import project
from database import applications as apps

pytestmark = pytest.mark.asyncio


async def test_delivery(deck, monkeypatch):
    from database import project_notices as n

    db, _ = deck
    p = await project(db)
    send = AsyncMock(return_value=True)
    stamp = datetime.now(timezone.utc).replace(hour=21, minute=0)
    monkeypatch.setattr(n, "now", lambda: stamp)
    await n.configure(db, 2, mode="instant", start=22, end=9)
    await apps.submit(db, 1, p.id, message="private note")
    await apps.submit(db, 1, p.id)
    await n.flush(db, 2, send)
    send.assert_not_awaited()
    stamp += timedelta(hours=9)
    await n.flush(db, 2, send)
    await n.flush(db, 2, send)
    assert (
        send.await_count == 1
        and "отклик" in send.await_args.args[1]
        and "private note" not in send.await_args.args[1]
    )
    await n.configure(db, 2, mode="off")
    await apps.submit(db, 3, p.id)
    await n.flush(db, 2, send)
    await n.configure(db, 2, mode="instant")
    stamp += timedelta(days=1)
    await n.flush(db, 2, send)
    assert send.await_count == 1


async def test_digest(deck, monkeypatch):
    from database import project_notices as n

    db, _ = deck
    p = await project(db)
    send = AsyncMock(return_value=True)
    stamp = datetime.now(timezone.utc).replace(hour=12, minute=0)
    monkeypatch.setattr(n, "now", lambda: stamp)
    await n.configure(db, 1, mode="daily")
    aid = UUID((await apps.submit(db, 1, p.id))["id"])
    for status in ("viewed", "shortlisted", "invited"):
        await apps.transition(db, 2, aid, status)
    await n.flush(db, 1, send)
    send.assert_not_awaited()
    stamp += timedelta(hours=3)
    await n.flush(db, 1, send)
    assert send.await_count == 1 and "приглаш" in send.await_args.args[1].lower()
    assert "просмотр" not in send.await_args.args[1].lower()


async def test_settings_and_smart(deck, monkeypatch):
    from database import project_notices as n
    from database.models import User, Profile
    from sqlalchemy import select
    from scripts.test_team_api import client_for

    db, _ = deck
    p = await project(db)
    me = await db.scalar(select(Profile).where(Profile.user_id == 1))
    me.project_role = "Backend"
    await db.commit()
    async with client_for(db, await db.get(User, 1), monkeypatch) as client:
        url = "project-alerts"
        assert (await client.get(url)).json()["options"]["recommend"] is False
        assert (await client.post(url, json={"start": 24})).status_code == 422
        assert (
            await client.post(
                url, json={"mode": "instant", "recommend": True, "start": 0, "end": 0}
            )
        ).status_code == 200
        assert (await client.get(url)).json()["options"]["recommend"]
    await n.collect(db, 1)
    await n.collect(db, 1)
    send = AsyncMock()
    await n.flush(db, 1, send)
    assert send.await_count == 1 and "Test" in send.await_args.args[1]


async def test_unconfirmed(deck):
    from database import project_notices as n

    db, _ = deck
    p = await project(db)
    send = AsyncMock(side_effect=TimeoutError())
    await n.configure(db, 2, start=0, end=0)
    await apps.submit(db, 1, p.id)
    await n.flush(db, 2, send)
    await n.flush(db, 2, send)
    assert send.await_count == 1


async def test_preferences_ui():
    from scripts.test_deck_ui import deck as browser

    options = dict(
        mode="instant", start=23, end=9, recommend=False, weekly=False, favorites=False
    )

    async def api(path, query, request):
        if path == "project-alerts":
            if request.method == "POST":
                options.update(request.post_data_json)
            return dict(status="ok", options=options)

    async with browser(api) as page:
        await page.click("#projectsDeckBtn")
        await page.click("#btnProjectsSubnavMy")
        await page.click("#projectAlerts")
        await page.select_option("#noticeMode", "daily")
        await page.check("#noticeRecommend")
        await page.click("#noticeSave")
        await page.get_by_text("Настройки сохранены", exact=True).wait_for()
        assert options["mode"] == "daily" and options["recommend"]


async def test_quiet_weekly(deck, monkeypatch):
    from database import project_notices as n

    db, _ = deck
    p = await project(db)
    send = AsyncMock(return_value=True)
    stamp = datetime(2026, 12, 21, 12, tzinfo=timezone.utc)
    monkeypatch.setattr(n, "now", lambda: stamp)
    await n.configure(db, 2, mode="weekly", start=17, end=8)
    await apps.submit(db, 1, p.id)
    await n.flush(db, 2, send)
    stamp += timedelta(hours=17)
    assert 2 in await n.pending(db)
    await n.flush(db, 2, send)
    assert send.await_count == 1


async def test_favorite_and_owner(deck, monkeypatch):
    from database import project_notices as n

    db, _ = deck
    p = await project(db)
    send = AsyncMock()
    stamp = datetime.now(timezone.utc).replace(hour=11)
    monkeypatch.setattr(n, "now", lambda: stamp)
    await n.configure(db, 1, favorites=True, ids=[str(p.id)], start=0, end=0)
    await n.configure(db, 2, weekly=True, start=0, end=0)
    assert set(await n.subscribers(db)) == {1, 2}
    for uid in (1, 2):
        await n.collect(db, uid)
        await n.flush(db, uid, send)
    assert "одно место" in send.await_args_list[0].args[1]
    assert "7 дней" in send.await_args_list[1].args[1]
    assert not await n.subscribers(db)


async def test_stale_seat_and_bot(deck):
    from database import project_notices as n
    from bot.handlers import applications as bot
    from types import SimpleNamespace

    db, _ = deck
    p = await project(db)
    await n.configure(db, 1, favorites=True, ids=[str(p.id)], start=0, end=0)
    await n.collect(db, 1)
    p.details = {"openings": {"Backend": 3}}
    await db.commit()
    send = AsyncMock()
    await n.flush(db, 1, send)
    send.assert_not_awaited()
    cb = SimpleNamespace(
        data="pa:mode:weekly",
        answer=AsyncMock(),
        message=SimpleNamespace(answer=AsyncMock()),
    )
    await bot.alert_change(cb, db, SimpleNamespace(id=1))
    assert (await n.settings(db, 1))["mode"] == "weekly"
    assert "По понедельникам" in str(cb.message.answer.await_args.kwargs)
