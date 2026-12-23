import pytest
from scripts.test_skip_cooldown import deck
from scripts.test_application_domain import project
from scripts.test_team_api import client_for
from database.models import User, Project

pytestmark = pytest.mark.asyncio


async def test_referral(deck):
    from database import project_links as links

    db, _ = deck
    p = await project(db)
    owner = await db.get(User, 2)
    owner.consent_given = True
    await db.commit()
    token = await links.create(db, 2, str(p.id))
    assert token == await links.create(db, 2, str(p.id))
    assert len(token) <= 64 and token.startswith("px_")
    await links.visit(db, 2, token)
    assert not owner.referrer_id
    await links.visit(db, 1, token)
    assert not (await db.get(User, 1)).referrer_id
    for _ in range(2):
        await links.visit(db, 3, token)
    u = await db.get(User, 3)
    assert u.referrer_id == 2 and not u.referral_rewarded
    p.is_active = False
    await db.commit()
    assert not await links.resolve(db, token)
    with pytest.raises(ValueError):
        await links.create(db, 2, str(p.id))


async def test_lists(deck, monkeypatch):
    db, _ = deck
    p = await project(db)
    owner = await db.get(User, 2)
    owner.consent_given = True
    db.add(
        Project(
            user_id=2, title="UX", pitch="x", description="x", required_roles=["Design"]
        )
    )
    await db.commit()
    async with client_for(db, owner, monkeypatch) as api:
        res = (await api.post("projects/share", json={"target": "it"})).json()
        token = res["token"]
        assert res["url"].endswith("?startapp=" + token)
        assert (
            await api.post("projects/share", json={"target": "saved"})
        ).status_code == 422
        cards = (
            await api.get("projects/feed", params={"catalog": True, "collection": "it"})
        ).json()["projects"]
        assert [x["id"] for x in cards] == [str(p.id)]
        assert (await api.get("projects/shared/" + token)).json()["target"] == "it"
        assert (await api.get("projects/shared/px_bad")).status_code == 404


from scripts.test_webapp_signup import mini, URL, FIELDS, photo


async def test_signup_link(mini):
    from database import project_links as links

    client, sessions, _ = mini
    async with sessions() as db:
        db.add(User(id=402, consent_given=True, superlike_balance=0))
        await db.commit()
        token = await links.create(db, 402, "light")
        for _ in range(2):
            await links.visit(db, 401, token)
    for status in (200, 409):
        assert (
            await client.post(URL, data=FIELDS, files=photo())
        ).status_code == status
    async with sessions() as db:
        u = await db.get(User, 402)
        assert u.credits_balance == 50 and u.superlike_balance == 3
        assert (await db.get(User, 401)).credits_balance == 30


async def test_bot_link(deck, monkeypatch):
    from bot.handlers import start
    from unittest.mock import AsyncMock
    from types import SimpleNamespace
    from database import project_links as links

    db, _ = deck
    p = await project(db)
    u = await db.get(User, 1)
    u.consent_given = True
    owner = await db.get(User, 2)
    owner.consent_given = True
    await db.commit()
    token = await links.create(db, 2, str(p.id))
    msg = SimpleNamespace(answer=AsyncMock(), from_user=SimpleNamespace(id=1))
    monkeypatch.setattr(start, "_after_consent", AsyncMock())
    await start.cmd_start(msg, SimpleNamespace(args=token), AsyncMock(), u, db)
    msg.answer.assert_awaited()
    assert "Test" in msg.answer.await_args.args[0]
    assert "pswipe:like:" in str(msg.answer.await_args.kwargs)


async def test_ui_links():
    from scripts.test_deck_ui import deck as browser

    calls = []
    token = "px_" + "a" * 24
    pid = "a3f19c03-76df-436a-84ff-b1281b3fa995"

    async def api(path, query, request):
        if path == "projects/share":
            calls.append(request.post_data_json["target"])
            return dict(status="ok", url="https://t.me/test?startapp=" + token)
        if path == "projects/shared/" + token:
            return dict(status="ok", target=pid)
        if path == "projects/feed":
            if "shared" in query:
                assert query["shared"] == [token]
            return dict(
                status="ok",
                projects=[
                    dict(
                        id=pid,
                        title="Маяк",
                        stage="idea",
                        pitch="Тест",
                        required_roles=["Backend"],
                        founder={"name": "Тест"},
                    )
                ]
                if "collection" in query or "shared" in query
                else [],
            )

    async with browser(api) as page:
        await page.click("#pillProjects")
        await page.click("#btnProjectsSubnavFeed")
        await page.select_option("#pxCollection", "it")
        await page.click("#pxShareList")
        await page.locator("#pxShareUrl").wait_for()
        assert token in await page.input_value("#pxShareUrl")
        await page.click("#pxShareClose")
        await page.click('#projectsFeedList [aria-label="Поделиться проектом"]')
        await page.locator("#pxShareUrl").wait_for()
        assert calls == ["it", pid]
        await page.goto("https://deck.test/app?dev=1&startapp=" + token)
        await page.locator("#projectDetailsModal").wait_for()
        assert "Маяк" in await page.inner_text("#projectDetailsModal")


async def test_bot_reward_rollback(deck, monkeypatch):
    from bot.handlers import start
    from bot.services import economy_service
    from unittest.mock import AsyncMock
    from types import SimpleNamespace
    from database import project_links as links

    db, _ = deck
    await project(db)
    owner = await db.get(User, 2)
    owner.consent_given = True
    owner.superlike_balance = 0
    await db.commit()
    token = await links.create(db, 2, "it")
    await links.visit(db, 3, token)
    state = AsyncMock()
    state.get_data.return_value = {"project_link": token}
    cb = SimpleNamespace(
        message=AsyncMock(),
        answer=AsyncMock(),
        bot=AsyncMock(),
        from_user=SimpleNamespace(id=3),
    )
    monkeypatch.setattr(
        economy_service,
        "reward_referral",
        AsyncMock(side_effect=RuntimeError("offline")),
    )
    from services.invites import complete_signup
    from database.models import Profile
    student = await db.get(User, 3)
    await start.consent_accepted(cb, state, student, db)
    economy_service.reward_referral.assert_not_awaited()
    assert student.referrer_id == 2 and not student.referral_rewarded
    from sqlalchemy import select
    profile = await db.scalar(select(Profile).where(Profile.user_id == 3))
    if profile is None:
        profile = Profile(user_id=3)
        db.add(profile)
    profile.is_complete = True
    with pytest.raises(RuntimeError, match='offline'):
        await complete_signup(db, 3)
    economy_service.reward_referral.assert_awaited_once()
    await db.rollback()
    await db.refresh(owner)
    assert not owner.superlike_balance and not (await db.get(User, 3)).referral_rewarded


async def test_shared_source(deck, monkeypatch):
    from database import project_links as links
    from database.models import ProjectExposure
    from uuid import UUID

    db, _ = deck
    p = await project(db)
    owner = await db.get(User, 2)
    owner.consent_given = True
    await db.commit()
    token = await links.create(db, 2, str(p.id))
    async with client_for(db, await db.get(User, 1), monkeypatch) as api:
        card = (
            await api.get("projects/feed", params={"catalog": True, "shared": token})
        ).json()["projects"][0]
        assert (
            await db.get(ProjectExposure, UUID(card["exposure"]))
        ).source == "shared"
        p.is_active = False
        await db.commit()
        assert (
            await api.get("projects/feed", params={"catalog": True, "shared": token})
        ).status_code == 404


async def test_auth_with_link(mini, monkeypatch):
    import hmac, json, time
    from urllib.parse import urlencode
    from database import project_links as links
    from bot.utils import dynamic_settings
    from web.routers import webapp
    from unittest.mock import AsyncMock

    client, sessions, _ = mini
    monkeypatch.setattr(
        dynamic_settings, "get_system_setting", AsyncMock(return_value="false")
    )
    monkeypatch.setattr(webapp.settings, "BOT_TOKEN", "123456:offline_fixture")
    async with sessions() as db:
        db.add(User(id=402, consent_given=True))
        await db.commit()
        token = await links.create(db, 402, "it")
    params = dict(
        user=json.dumps({"id": 401}), start_param=token, auth_date=str(int(time.time()))
    )
    payload = "\n".join(f"{k}={v}" for k, v in sorted(params.items()))
    params["hash"] = hmac.digest(
        hmac.digest(b"WebAppData", b"123456:offline_fixture", "sha256"),
        payload.encode(),
        "sha256",
    ).hex()
    res = await client.post("/api/webapp/auth", json={"init_data": urlencode(params)})
    assert res.status_code == 200
    async with sessions() as db:
        assert (await db.get(User, 401)).referrer_id == 402


async def test_cached_launch():
    from scripts.test_deck_ui import deck as browser

    calls = []
    token = "px_" + "b" * 24

    async def api(path, query, request):
        if path == "auth":
            calls.append(path)
        if path == "projects/shared/" + token:
            return dict(status="ok", target="light")
        if path == "projects/feed":
            return dict(status="ok", projects=[])

    async with browser(api) as page:
        calls.clear()
        await page.add_init_script(
            "window.Telegram={WebApp:{initData:'user=%7B%22id%22%3A100001%7D&start_param="
            + token
            + "',initDataUnsafe:{start_param:'"
            + token
            + "',user:{id:100001}},ready(){},expand(){},onEvent(){}}}"
        )
        await page.reload()
        await page.wait_for_function(
            "document.querySelector('#pxCollection').value==='light'"
        )
        assert "auth" in calls
