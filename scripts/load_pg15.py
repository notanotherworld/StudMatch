"""Run from a clean offline copy: python -E scripts/load_pg15.py PG_BIN."""

import asyncio, json, math, time
from collections import Counter
from pathlib import Path
from unittest.mock import AsyncMock, patch


def stats(values):
    a = sorted(values)
    if not a:
        return {}
    return {
        **{f"p{p}": round(a[math.ceil(p * len(a) / 100) - 1], 1) for p in (50, 95, 99)},
        "max": round(a[-1], 1),
    }


async def bench(engine, data):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from sqlalchemy import text, select, func, event
    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
    from database.models import User, Profile, Swipe, SwipeAction
    from database import crud
    from database.migrations import ensure_database_schema
    from web.routers import webapp as api

    async with engine.connect() as conn:
        pg15.guard(Path(await conn.scalar(text("show data_directory"))), data)
    await ensure_database_schema(engine)
    async with async_sessionmaker(engine)() as db:
        ids = range(1000, 2000)
        db.add_all(User(id=i) for i in ids)
        await db.flush()
        db.add_all(
            Profile(
                user_id=i,
                name="Fixture",
                age=21,
                is_complete=True,
                is_visible=True,
                avatar_file_id="photo",
            )
            for i in ids
        )
        await db.commit()
    app = FastAPI()
    app.include_router(api.router)
    errors = 0
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="https://test/api/webapp/"
    ) as client:
        for label, pool in [
            ("4+6", engine),
            (
                "10+20",
                create_async_engine(
                    engine.url, pool_pre_ping=True, pool_size=10, max_overflow=20
                ),
            ),
        ]:
            session = async_sessionmaker(pool, expire_on_commit=False)

            async def dep():
                async with session() as db:
                    yield db

            app.dependency_overrides[api.get_db] = dep
            peak = 0

            @event.listens_for(pool.sync_engine, "checkout")
            def checkout(*_):
                nonlocal peak
                peak = max(peak, pool.pool.checkedout())

            headers = [
                {"Authorization": "Bearer " + api.create_student_token(i)}
                for i in range(1000, 1050)
            ]
            for h in headers:
                assert (await client.get("sessions", headers=h)).status_code == 200
            for stage, n in enumerate([1, 5, 10, 25, 50]):
                times = {k: [] for k in ("feed", "swipe", "sessions")}
                fail = Counter()
                peak = 0

                async def worker(i):
                    for j in range(i, 100, n):
                        for op in list(times)[i % 3 :] + list(times)[: i % 3]:
                            start = time.perf_counter()
                            try:
                                async with asyncio.timeout(20):
                                    if op == "swipe":
                                        async with session() as db:
                                            fx = crud.SwipeEffects()
                                            await crud.create_swipe(
                                                db,
                                                1000 + i,
                                                1100 + 100 * stage + j,
                                                SwipeAction.skip,
                                                effects=fx,
                                            )
                                            assert fx.changed
                                    else:
                                        response = await client.get(
                                            op, headers=headers[i]
                                        )
                                        response.raise_for_status()
                                        assert response.json()[
                                            "profiles" if op == "feed" else "sessions"
                                        ]
                                times[op].append((time.perf_counter() - start) * 1000)
                            except Exception as exc:
                                import traceback
                                traceback.print_exc()
                                fail[op + ":" + type(exc).__name__] += 1

                with patch.object(api, "check_webapp_rate_limit", AsyncMock()):
                    start = time.perf_counter()
                    await asyncio.gather(*(worker(i) for i in range(n)))
                    elapsed = time.perf_counter() - start
                errors += sum(fail.values())
                print(
                    "LOAD",
                    json.dumps(
                        dict(
                            pool=label,
                            n=n,
                            peak=peak,
                            errors=fail,
                            ops_s=round(sum(map(len, times.values())) / elapsed, 2),
                            ms={k: stats(v) for k, v in times.items()},
                        )
                    ),
                    flush=True,
                )
                if fail:
                    raise RuntimeError("invalid workload")
            async with session() as db:
                assert await db.scalar(select(func.count()).select_from(Swipe)) == 500
                await db.execute(Swipe.__table__.delete())
                await db.commit()
            await pool.dispose()
    assert not errors


if __name__ == "__main__":
    import pg15

    pg15.checks = bench
    pg15.main()
