"""Проверка отправки дипломов из Mini App без реальных Telegram и MinIO."""
import io
from unittest.mock import AsyncMock

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from PIL import Image
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from bot.utils import minio_client
from database.models import Achievement, Base, Profile, User, VerifiedStatus
from web.routers import webapp


@pytest.mark.asyncio
async def test_diploma_upload_requires_real_file_and_saved_application(tmp_path, monkeypatch):
    engine = create_async_engine(f"sqlite+aiosqlite:///{(tmp_path / 'diploma.db').as_posix()}")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    user = User(id=123, consent_given=True, profile=Profile(name="Test", is_complete=True))
    async with sessions() as db:
        db.add(user)
        await db.commit()
    app = FastAPI()
    app.include_router(webapp.router)
    app.dependency_overrides[webapp.get_current_student] = lambda: user
    async def get_db():
        async with sessions() as db:
            yield db
    app.dependency_overrides[webapp.get_db] = get_db
    store = AsyncMock(return_value="documents/123/test.jpg")
    monkeypatch.setattr(minio_client, "upload_document", store)
    buf = io.BytesIO()
    Image.new("RGB", (40, 45), "blue").save(buf, "JPEG")
    body = buf.getvalue()
    url = "/api/webapp/achievements/upload"
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        async def submit(content=body, kind="place_1", title="Победа в олимпиаде"):
            return await client.post(url, data={"ach_type": kind, "title": title},
                                     files={"document": ("test.jpg", content, "image/jpeg")})
        assert (await client.post(url)).status_code == 422
        for bad in (b"", b"not an image", body[:-12]):
            assert (await submit(bad)).status_code == 400
        assert (await submit(kind="unknown")).status_code == 400
        assert (await submit(title="   ")).status_code == 400
        user.profile.is_complete = False
        assert (await submit()).status_code == 400
        user.profile.is_complete = True
        store.assert_not_awaited()
        store.side_effect = OSError("offline")
        assert (await submit()).status_code == 503
        store.side_effect = None
        with monkeypatch.context() as broken:
            broken.setattr(sessions.class_, "commit", AsyncMock(side_effect=OSError("offline")))
            assert (await submit()).status_code == 503
        key = "97963cba-8174-4159-8292-e616fa5a4323"
        status_url = f"{url}/{key}"
        assert (await client.get(status_url)).json() == {"status": "missing"}
        client.headers["X-Submission-ID"] = key
        response = await submit()
        assert (await client.get(status_url)).json() == response.json()
        before = store.await_count
        assert (await submit()).json() == response.json()
        assert store.await_count == before
        app.dependency_overrides[webapp.get_current_student] = lambda: User(id=456)
        assert (await client.get(status_url)).json() == {"status": "missing"}
        app.dependency_overrides[webapp.get_current_student] = lambda: user
        del client.headers["X-Submission-ID"]
        assert response.status_code == 200 and response.json()["status"] == "pending"
        store.assert_awaited_with(body, "diploma.jpg", user.id)
        async with sessions() as db:
            saved = (await db.scalars(select(Achievement))).one()
            assert saved.verified == VerifiedStatus.pending and str(saved.id) == response.json()["id"]
            assert saved.user_id == 123 and saved.title == "Победа в олимпиаде"
            assert saved.type.value == "place_1" and saved.score == 100
            assert saved.document_url == store.return_value
        for fmt in ("PNG", "PDF"):
            buf = io.BytesIO()
            Image.new("RGB", (40, 45), "blue").save(buf, fmt)
            result = await submit(buf.getvalue())
            assert result.status_code == 200 and result.json()["status"] == "pending"
            store.assert_awaited_with(buf.getvalue(), f"diploma.{fmt.lower()}", user.id)
        assert (await submit(b"x" * (15 * 1024 * 1024 + 1))).status_code == 413
    await engine.dispose()
