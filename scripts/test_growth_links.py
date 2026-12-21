import pytest
from scripts.test_webapp_signup import mini
from database.models import User, GrowthPartner, GrowthReferral
from datetime import datetime, UTC

pytestmark = pytest.mark.asyncio


async def test_issue(mini):
    client, sessions, _ = mini
    async with sessions() as db:
        (await db.get(User, 401)).consent_given = True
        await db.commit()
    a = await client.post("/api/webapp/invite")
    assert a.status_code == 200
    assert a.json() == (await client.post("/api/webapp/invite")).json()
    assert a.json()["url"].split("?start=")[1].startswith("iv_")


async def test_auth_with_link(mini, monkeypatch):
    import hmac, json, time
    from urllib.parse import urlencode
    from services import invites as links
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
        db.add(GrowthPartner(user_id=402, approved_at=datetime(2024, 1, 1, tzinfo=UTC)))
        token = await links.issue(db, 402)
        await db.commit()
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
        assert (await db.get(GrowthReferral, 401)).partner_id == 402


async def test_rules(mini):
    from services.invites import bind, issue

    _, sessions, _ = mini
    async with sessions() as db:
        db.add_all([User(id=i, consent_given=True) for i in (402, 403)])
        await db.flush()
        token = await issue(db, 402)
        assert not await bind(db, 402, token)
        assert not await bind(db, 403, token)
        assert not await bind(db, 401, "iv_bad")
        assert await bind(db, 401, token)
        assert not await bind(db, 401, "ref_403")
        await db.commit()
    async with sessions() as db:
        assert (await db.get(User, 401)).referrer_id == 402
        assert not await db.get(GrowthReferral, 401)


async def test_mirror(mini):
    from bot.handlers import settings, start
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from urllib.parse import parse_qs, urlsplit

    _, sessions, _ = mini
    async with sessions() as db:
        owner = User(id=404, consent_given=True)
        db.add(owner)
        await db.commit()
        tokens = []
        for name in ("StudOneBot", "StudTwoBot"):
            event = SimpleNamespace(
                bot=SimpleNamespace(
                    get_me=AsyncMock(return_value=SimpleNamespace(username=name))
                ),
                answer=AsyncMock(),
            )
            await settings.show_referral_link(event, owner, db)
            link = (
                event.answer.await_args.kwargs["reply_markup"].inline_keyboard[0][0].url
            )
            url = parse_qs(urlsplit(link).query)["url"][0]
            assert url.startswith("https://t.me/" + name + "?start=iv_")
            tokens.append(url.split("=")[1])
        assert tokens[0] == tokens[1]
        buyer = await db.get(User, 401)
        await start.cmd_start(
            SimpleNamespace(answer=AsyncMock(), from_user=SimpleNamespace(id=401)),
            SimpleNamespace(args=tokens[0]),
            AsyncMock(),
            buyer,
            db,
        )
    async with sessions() as db:
        assert (await db.get(User, 401)).referrer_id == 404


async def test_invite_summary(mini):
    from database.models import EconomyTransaction

    client, sessions, _ = mini
    async with sessions() as db:
        (await db.get(User, 401)).consent_given = True
        db.add_all(
            [
                User(id=402, referrer_id=401, consent_given=True),
                User(id=403, referrer_id=401),
                User(id=404, referrer_id=401, is_fake=True),
            ]
        )
        await db.flush()
        for uid, key in [
            (401, "referral_402"),
            (401, "referred_by_999"),
            (402, "referral_990"),
        ]:
            db.add(
                EconomyTransaction(
                    user_id=uid,
                    amount=50,
                    balance_after=55,
                    tx_type="referral",
                    description="private",
                    reference_id=key,
                )
            )
        await db.commit()
    res = await client.get("/api/webapp/invite/stats")
    assert res.status_code == 200
    data = res.json()
    assert data["invited"] == 2 and data["registered"] == 1 and data["credits"] == 50
    assert len(data["history"]) == 1 and set(data["history"][0]) == {"amount", "date"}
    assert "private" not in res.text and "referral_" not in res.text


@pytest.mark.parametrize(
    "count,next_goal",
    [
        (0, 1),
        (1, 3),
        (3, 5),
        (5, 10),
        (10, 25),
        (25, 50),
        (50, 100),
        (100, None),
        (101, None),
    ],
)
async def test_badges(count, next_goal):
    from services.invites import badges

    result = badges(count)
    assert result["next"] == next_goal
    assert result["remaining"] == (next_goal - count if next_goal else 0)
    assert [b["goal"] for b in result["items"] if b["earned"]] == [
        i for i in [1, 3, 5, 10, 25, 50, 100] if i <= count
    ]
