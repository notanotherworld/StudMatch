import uuid
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from database import models as m
from web.dependencies import get_current_admin, get_db


@pytest.mark.asyncio
async def test_academy_admin():
    from web.routers.admin import academy

    app = FastAPI()
    app.include_router(academy.router, prefix="/admin")
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        async with engine.begin() as conn:
            await conn.run_sync(m.Base.metadata.create_all)
        async with AsyncSession(engine) as db, httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="https://test"
        ) as client:
            app.dependency_overrides[get_db] = lambda: db
            path = "/admin/academy"
            assert (await client.get(path)).headers["location"] == "/admin/login"
            app.dependency_overrides[get_current_admin] = lambda: object()
            client.cookies.set("admin_token", "test")
            assert "Нет запусков" in (await client.get(path)).text
            assert (await client.get(path + "?start=2025-03-02&end=2025-03-01")).status_code == 422

            t = datetime(2025, 1, 1, 23, 55, tzinfo=timezone.utc)
            uid = 987654321
            for user, kind, minutes in [
                (uid, "launch", 0), (uid, "welcome", 1), (uid, "goals", 2),
                (uid, "signup_start", 3), (uid, "signup_complete", 4),
                (uid, "skip", 5), (uid, "resume", 6), (uid, "lesson", 7),
                (uid, "complete", 10), (uid, "complete", 11), (uid, "active", 15),
                (uid, "active", 7*1440), (uid, "active", 30*1440),
                (2, "launch", 1440), (2, "swipe", 1441),
                (3, "launch", -1440), (3, "launch", 1), (3, "goals", 2),
            ]:
                db.add(m.AcademyEvent(user_id=user, kind=kind, channel="mini", step="1",
                                      created_at=t + timedelta(minutes=minutes)))
            db.add(m.AcademyProgress(user_id=uid, goals=["dating", "projects"], paid=[1, 2]))
            match = uuid.uuid4()
            db.add_all([
                m.Match(id=match, user1_id=4, user2_id=uid, mode=m.ModeEnum.dating, created_at=t),
                m.ChatMessage(match_id=match, sender_id=uid, text="PRIVATE_TEXT", created_at=t),
                m.Swipe(from_user_id=uid, to_user_id=4, action=m.SwipeAction.like, created_at=t),
                m.VacancySwipe(vacancy_id=uuid.uuid4(), candidate_user_id=uid, employer_id=1,
                               actor_side='candidate', action='like', created_at=t),
                m.ProjectApplication(project_id=uuid.uuid4(), candidate_id=uid, role="dev",
                                     status="pending", created_at=t, updated_at=t),
                m.Payment(user_id=uid, product=m.PaymentProduct.boost_24h, amount_rub=99,
                          status=m.PaymentStatus.succeeded, created_at=t),
                m.Payment(user_id=2, product=m.PaymentProduct.boost_24h, amount_rub=99,
                          status=m.PaymentStatus.pending, created_at=t + timedelta(days=2)),
                m.Swipe(from_user_id=2, to_user_id=4, action=m.SwipeAction.like, created_at=t),
            ])
            await db.commit()
            result = await academy.analytics(db, t.date(), (t + timedelta(days=1)).date(),
                                             t + timedelta(days=31))
            assert result["total"] == 2
            assert result["retention"] == {1: (1, 2), 7: (1, 2), 30: (1, 1)}
            assert result["seconds"] == 600
            assert result["paid"] == 2
            assert result["goals"]["dating"] == result["goals"]["projects"] == 1
            assert result["lessons"][1] == 1
            for key in ("signup_complete", "skip", "resume", "complete", "goals"):
                assert result["counts"][key] == 1
            assert result["outcomes"] == dict(swipe=1, like=1, vacancy=1, match=1, message=1, application=1, payment=1)
            page = await client.get(path + "?start=2025-01-01&end=2025-01-01")
            assert page.status_code == 200 and 'href="/admin/academy"' in page.text
            assert "D30" in page.text and "600" in page.text
            assert str(uid) not in page.text and "PRIVATE_TEXT" not in page.text
    finally:
        await engine.dispose()
