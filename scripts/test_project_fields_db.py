"""Database-only project regressions; never connect to the configured engine."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from database import crud
from database.migrations import ensure_database_schema
from database.models import Base, User


@pytest.mark.asyncio
async def test_project_fields():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    sessions = async_sessionmaker(engine, expire_on_commit=False)
    try:
        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
            for table, field in (("projects", "details"), ("profiles", "project_preferences")):
                columns = await conn.exec_driver_sql(f"PRAGMA table_info({table})")
                if field in {row[1] for row in columns}:
                    await conn.exec_driver_sql(f"ALTER TABLE {table} DROP COLUMN {field}")
        await ensure_database_schema(engine)
        async with sessions() as db:
            db.add(User(id=1))
            await db.commit()
            legacy = await crud.create_project(db, 1, "old", "pitch", "description")
            assert legacy.details is None
            prefs = {"roles": ["design"]}
            profile = await crud.update_profile(db, 1, project_preferences=prefs)
            assert not profile.is_complete
            p = await crud.create_project(db, 1, "new", "pitch", "description", details={"team": 3})
            assert p.details == {"team": 3}
            await crud.update_project(db, p.id, 1, details={"team": 4})
        await ensure_database_schema(engine)
        async with sessions() as db:
            saved = await crud.get_project(db, p.id)
            assert saved is not None
            assert saved.details == {"team": 4}
            assert saved.user.profile.project_preferences == prefs
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_recruitment_before_pagination():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    try:
        await ensure_database_schema(engine)
        async with async_sessionmaker(engine, expire_on_commit=False)() as db:
            db.add(User(id=1))
            await db.commit()
            now = datetime.now(timezone(timedelta(hours=3)))
            rows = [None, {"deadline": now.date().isoformat()},
                    {"deadline": (now.date() - timedelta(days=1)).isoformat()},
                    {"recruitment": "paused"}, {"recruitment": "closed"}, {}]
            for i, details in enumerate(rows):
                project = await crud.create_project(db, 1, str(i), "pitch", "desc", details=details)
                project.created_at = now + timedelta(seconds=i)
                project.is_active = i != 5
            await db.commit()
            for offset, title in enumerate(["1", "0"]):
                page = await crud.get_projects_feed(db, 2, limit=1, offset=offset)
                assert [p.title for p in page] == [title]
            from database.project_availability import is_recruiting
            owned = await crud.get_user_projects(db, 1)
            assert len(owned) == len(rows)
            assert [p.title for p in owned if is_recruiting(p)] == ["1", "0"]
    finally:
        await engine.dispose()
