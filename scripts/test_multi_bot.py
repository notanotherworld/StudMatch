"""
Тесты поддержки нескольких Telegram-ботов (зеркал) с единой базой, Mini App и умной доставкой.
"""
from __future__ import annotations

import hashlib
import hmac
import io
import json
import os
import sqlite3
import sys
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch
from urllib.parse import urlencode

import pytest
import pytest_asyncio
from PIL import Image
from aiogram.exceptions import TelegramForbiddenError
from aiogram.methods import SendMessage
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine
from sqlalchemy.ext.compiler import compiles
from sqlalchemy.orm import sessionmaker
from sqlalchemy.types import ARRAY

os.environ.setdefault("BOT_TOKEN", "111111:TEST_PRIMARY_TOKEN")
os.environ.setdefault("DATABASE_URL", "sqlite+aiosqlite:///:memory:")
os.environ.setdefault("TESTING", "true")

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR))

sqlite3.register_adapter(list, json.dumps)
sqlite3.register_converter("JSON", json.loads)


@compiles(ARRAY, "sqlite")
def _compile_array_sqlite(type_, compiler, **kw):
    return "JSON"


@compiles(PG_UUID, "sqlite")
def _compile_uuid_sqlite(type_, compiler, **kw):
    return "VARCHAR(36)"


from bot.config import Settings
from bot.services import health_checker
from bot.utils import multi_bot
from database import crud
from database.models import Base, University, User
from web.routers import webapp


def _sign_init_data(bot_token: str, user_dict: dict, auth_date: int | None = None) -> str:
    ts = auth_date or int(datetime.now(timezone.utc).timestamp())
    params = {
        "auth_date": str(ts),
        "query_id": "AAHdF6IQAAAAAN0XohDhrOrc",
        "user": json.dumps(user_dict, separators=(",", ":"), ensure_ascii=False),
    }
    data_check_string = "\n".join(f"{k}={v}" for k, v in sorted(params.items()))
    secret_key = hmac.new(b"WebAppData", bot_token.encode("utf-8"), hashlib.sha256).digest()
    params["hash"] = hmac.new(secret_key, data_check_string.encode("utf-8"), hashlib.sha256).hexdigest()
    return urlencode(params)


@pytest_asyncio.fixture
async def db_session(tmp_path: Path):
    db_file = tmp_path / "test_multi_bot.db"
    engine = create_async_engine(f"sqlite+aiosqlite:///{db_file}", future=True)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)

    async_sess = sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with async_sess() as session:
        uni = University(
            id=1,
            name="Российский университет дружбы народов",
            short_name="РУДН",
            email_domains="@rudn.ru",
            city="Москва",
            is_active=True,
        )
        session.add(uni)
        await session.commit()
        yield session

    await engine.dispose()


def test_settings_multi_bot_parsing():
    cfg = Settings(
        BOT_TOKEN="111111:MAIN_SECRET",
        EXTRA_BOT_TOKENS=' 222222:MIRROR_TWO, "111111:MAIN_SECRET"\n333333:MIRROR_THREE; 222222:MIRROR_TWO ',
        DATABASE_URL="sqlite+aiosqlite:///:memory:",
    )
    assert cfg.extra_bot_tokens == ["222222:MIRROR_TWO", "333333:MIRROR_THREE"]
    assert cfg.all_bot_tokens == [
        "111111:MAIN_SECRET",
        "222222:MIRROR_TWO",
        "333333:MIRROR_THREE",
    ]
    assert cfg.bot_tokens_by_id == {
        111111: "111111:MAIN_SECRET",
        222222: "222222:MIRROR_TWO",
        333333: "333333:MIRROR_THREE",
    }


def test_verify_telegram_init_data_multi_all_bots():
    tok1 = "111111:PRIMARY_SECRET"
    tok2 = "222222:MIRROR_SECRET_2"
    tok3 = "333333:MIRROR_SECRET_3"

    init1 = _sign_init_data(tok1, {"id": 101, "username": "u1"})
    init2 = _sign_init_data(tok2, {"id": 102, "username": "u2"})
    init3 = _sign_init_data(tok3, {"id": 103, "username": "u3"})
    init_bad = _sign_init_data("999999:UNKNOWN_BOT", {"id": 104, "username": "u4"})
    init_tampered = init2.replace("102", "999")
    assert init_tampered != init2

    with patch.object(multi_bot.settings, "BOT_TOKEN", tok1), \
         patch.object(multi_bot.settings, "EXTRA_BOT_TOKENS", f"{tok2},{tok3}"):
        u1, bid1 = multi_bot.verify_telegram_init_data_multi(init1, webapp.verify_telegram_init_data)
        assert u1["id"] == 101 and bid1 == 111111

        u2, bid2 = multi_bot.verify_telegram_init_data_multi(init2, webapp.verify_telegram_init_data)
        assert u2["id"] == 102 and bid2 == 222222

        u3, bid3 = multi_bot.verify_telegram_init_data_multi(init3, webapp.verify_telegram_init_data)
        assert u3["id"] == 103 and bid3 == 333333

        u_bad, bid_bad = multi_bot.verify_telegram_init_data_multi(init_bad, webapp.verify_telegram_init_data)
        assert u_bad is None and bid_bad is None

        u_tamp, bid_tamp = multi_bot.verify_telegram_init_data_multi(init_tampered, webapp.verify_telegram_init_data)
        assert u_tamp is None and bid_tamp is None


@pytest.mark.asyncio
async def test_get_or_create_user_tracks_and_updates_source_bot_id(db_session: AsyncSession):
    u = await crud.get_or_create_user(db_session, user_id=70001, tg_username="alice", source_bot_id=222222)
    assert u.source_bot_id == 222222

    # Повторный заход через того же бота не ломает значение
    u_same = await crud.get_or_create_user(db_session, user_id=70001, tg_username="alice", source_bot_id=222222)
    assert u_same.source_bot_id == 222222

    # Переключение на третьего бота-зеркало обновляет source_bot_id
    u_switched = await crud.get_or_create_user(db_session, user_id=70001, tg_username="alice", source_bot_id=333333)
    assert u_switched.source_bot_id == 333333

    # None не затирает существующий source_bot_id
    u_none = await crud.get_or_create_user(db_session, user_id=70001, tg_username="alice", source_bot_id=None)
    assert u_none.source_bot_id == 333333


@pytest.mark.asyncio
async def test_send_message_to_user_running_bots_routing_and_fallback(db_session: AsyncSession):
    user = User(id=80001, tg_username="mirror_user", is_active=True, source_bot_id=222222)
    db_session.add(user)
    await db_session.commit()

    bot1 = MagicMock()
    bot1.id = 111111
    bot1.token = "111111:MAIN"
    bot1.send_message = AsyncMock(return_value=SimpleNamespace(message_id=1))

    bot2 = MagicMock()
    bot2.id = 222222
    bot2.token = "222222:MIRROR2"
    bot2.send_message = AsyncMock(return_value=SimpleNamespace(message_id=2))

    bot3 = MagicMock()
    bot3.id = 333333
    bot3.token = "333333:MIRROR3"
    bot3.send_message = AsyncMock(return_value=SimpleNamespace(message_id=3))

    multi_bot.register_running_bots([bot1, bot2, bot3])
    try:
        # 1. Прямая доставка в source_bot_id=222222 с первой попытки
        res = await multi_bot.send_message_to_user(80001, "Hello mirror", db=db_session)
        assert res.message_id == 2
        bot2.send_message.assert_awaited_once()
        bot1.send_message.assert_not_awaited()
        bot3.send_message.assert_not_awaited()

        # 2. Если пользователь заблокировал bot2 -> fallback на bot1 + обновление source_bot_id в БД
        bot2.send_message.reset_mock()
        bot2.send_message.side_effect = TelegramForbiddenError(
            method=SendMessage(chat_id=80001, text="Hello"),
            message="Forbidden: bot was blocked by the user",
        )
        res_fb = await multi_bot.send_message_to_user(80001, "Hello fallback", db=db_session)
        assert res_fb.message_id == 1
        bot2.send_message.assert_awaited_once()
        bot1.send_message.assert_awaited_once()

        refreshed = (await db_session.execute(select(User.source_bot_id).where(User.id == 80001))).scalar_one()
        assert refreshed == 111111
    finally:
        multi_bot.clear_running_bots()


@pytest.mark.asyncio
async def test_send_message_to_user_web_mode_temp_sessions_and_fallback(db_session: AsyncSession):
    user = User(id=80002, tg_username="web_user", is_active=True, source_bot_id=222222)
    db_session.add(user)
    await db_session.commit()

    multi_bot.clear_running_bots()
    created_bots: list = []

    def fake_bot_factory(token: str, *, session):
        assert session is not None
        b = MagicMock()
        b.token = token
        b.id = int(token.split(":")[0])
        b.session = MagicMock()
        b.session.close = AsyncMock()
        if b.id == 222222:
            b.send_message = AsyncMock(
                side_effect=TelegramForbiddenError(
                    method=SendMessage(chat_id=80002, text="hi"),
                    message="Forbidden: chat not found",
                )
            )
        else:
            b.send_message = AsyncMock(return_value=SimpleNamespace(message_id=99))
        created_bots.append(b)
        return b

    with patch.object(multi_bot.settings, "BOT_TOKEN", "111111:MAIN"), \
         patch.object(multi_bot.settings, "EXTRA_BOT_TOKENS", "222222:MIRROR2"), \
         patch.object(multi_bot, "Bot", side_effect=fake_bot_factory):
        res = await multi_bot.send_message_to_user(80002, "Web notification", db=db_session)

    assert res.message_id == 99
    assert [b.id for b in created_bots] == [222222, 111111]
    for b in created_bots:
        b.session.close.assert_awaited_once()

    updated_bot_id = (await db_session.execute(select(User.source_bot_id).where(User.id == 80002))).scalar_one()
    assert updated_bot_id == 111111


@pytest.mark.asyncio
async def test_webapp_photo_proxy_multi_bot_fallback_and_cache(tmp_path: Path):
    cache_dir = tmp_path / "photo_cache"
    cache_dir.mkdir(parents=True)
    file_id = "AgACAgIAAxkBAAIB22TestFileId1234567890"
    buf = io.BytesIO()
    Image.new("RGB", (12, 12), "blue").save(buf, format="JPEG")
    jpeg_bytes = buf.getvalue()

    requested_urls: list[str] = []

    class _FakeResp:
        def __init__(self, status: int, json_data: dict | None = None, body: bytes = b"", ct: str = "image/jpeg"):
            self.status = status
            self._json = json_data
            self._body = body
            self.headers = {"Content-Type": ct, "Content-Length": str(len(body))}

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def json(self):
            return self._json

        async def read(self):
            return self._body

    class _FakeHttpSession:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        def get(self, url: str, **kwargs):
            requested_urls.append(url)
            if "/bot111111:MAIN/getFile" in url:
                return _FakeResp(400, {"ok": False, "description": "wrong file_id"})
            if "/bot222222:MIRROR2/getFile" in url:
                return _FakeResp(200, {"ok": True, "result": {"file_path": "photos/pic_1.jpg"}})
            if "/file/bot222222:MIRROR2/photos/pic_1.jpg" in url:
                return _FakeResp(200, body=jpeg_bytes, ct="image/jpeg")
            raise AssertionError(f"Unexpected URL: {url}")

    fake_req = SimpleNamespace(client=SimpleNamespace(host="127.0.0.1"))

    with patch.object(webapp, "PHOTO_CACHE_DIR", str(cache_dir)), \
         patch.object(webapp.settings, "BOT_TOKEN", "111111:MAIN"), \
         patch.object(webapp.settings, "EXTRA_BOT_TOKENS", "222222:MIRROR2"), \
         patch.object(webapp.aiohttp, "ClientSession", return_value=_FakeHttpSession()):
        resp = await webapp.webapp_photo_proxy(file_id=file_id, request=fake_req)

    assert resp.status_code == 200
    assert resp.body == jpeg_bytes
    assert any("/bot111111:MAIN/getFile" in u for u in requested_urls)
    assert any("/bot222222:MIRROR2/getFile" in u for u in requested_urls)
    assert any("/file/bot222222:MIRROR2/photos/pic_1.jpg" in u for u in requested_urls)

    file_hash = hashlib.md5(file_id.encode("utf-8")).hexdigest()
    assert (cache_dir / f"{file_hash}.jpg").read_bytes() == jpeg_bytes


@pytest.mark.asyncio
async def test_health_check_telegram_bot_with_mirrors():
    primary_bot = MagicMock()
    primary_bot.get_me = AsyncMock(return_value=SimpleNamespace(username="studmatch_main_bot", id=111111, first_name="StudMatch"))

    # 1. Все зеркала живы -> OK
    mirror_ok = MagicMock()
    mirror_ok.get_me = AsyncMock(return_value=SimpleNamespace(username="studmatch_mirror_bot", id=222222))
    mirror_ok.session = MagicMock()
    mirror_ok.session.close = AsyncMock()

    with patch.object(health_checker.settings, "BOT_TOKEN", "111111:MAIN"), \
         patch.object(health_checker.settings, "EXTRA_BOT_TOKENS", "222222:MIRROR2"), \
         patch("aiogram.Bot", return_value=mirror_ok):
        res_ok = await health_checker.check_telegram_bot(primary_bot)

    assert res_ok["status"] == "OK"
    assert "@studmatch_main_bot" in res_ok["details"]
    assert "@studmatch_mirror_bot" in res_ok["details"]
    mirror_ok.session.close.assert_awaited_once()

    # 2. Зеркало недоступно -> WARN
    mirror_bad = MagicMock()
    mirror_bad.get_me = AsyncMock(side_effect=RuntimeError("Unauthorized"))
    mirror_bad.session = MagicMock()
    mirror_bad.session.close = AsyncMock()

    with patch.object(health_checker.settings, "BOT_TOKEN", "111111:MAIN"), \
         patch.object(health_checker.settings, "EXTRA_BOT_TOKENS", "333333:BAD_MIRROR"), \
         patch("aiogram.Bot", return_value=mirror_bad):
        res_warn = await health_checker.check_telegram_bot(primary_bot)

    assert res_warn["status"] == "WARN"
    assert "bot#333333" in (res_warn["error"] or "")
    mirror_bad.session.close.assert_awaited_once()
