import json
from unittest.mock import AsyncMock
import pytest
from scripts.test_skip_cooldown import deck  # noqa: F401
from scripts.test_deck_ui import deck as browser
from database.models import User, Project
from web.routers import webapp as api


@pytest.mark.asyncio
async def test_catalog(deck, monkeypatch):
    db, _ = deck
    monkeypatch.setattr(api, "check_webapp_rate_limit", AsyncMock())
    u = await db.get(User, 1)
    for i in range(35):
        db.add(
            Project(
                user_id=2,
                title=str(i),
                pitch="x",
                description="d",
                required_roles=["Backend"],
                details={"hours": i + 1, "skills": ["Python"]},
            )
        )
    await db.commit()

    async def get(**opts):
        return (
            await api.webapp_projects_feed(
                student=u, db=db, catalog=True, filters=json.dumps(opts)
            )
        )["projects"]

    rows = await get(hours=3, skill="Питон", group="it")
    assert len(rows) == 3
    assert len(await get(ids=[rows[0]["id"]])) == 1
    assert not await get(verified=True)
    for order in ["fit", "new", "urgent", "updated", "popular"]:
        assert len(await get(sort=order)) == 30
    assert (
        len(
            (
                await api.webapp_projects_feed(
                    student=u, db=db, catalog=True, q="Python"
                )
            )["projects"]
        )
        == 30
    )
    assert not await get(skipped=True)
    from uuid import UUID
    for order in ['default','fit','urgent','updated','popular','new']:
        opts = dict(student=u,db=db,catalog=True,filters=json.dumps(dict(sort=order,group='it')))
        first = await api.webapp_projects_feed(**opts)
        ids = [row['id'] for row in first['projects']]
        anchor = await db.get(Project,UUID(ids[-1]))
        anchor.is_active = False
        await db.commit()
        second = await api.webapp_projects_feed(**opts,cursor=first['next_cursor'])
        assert len(second['projects']) == 5
        assert not set(ids).intersection(row['id'] for row in second['projects'])
        anchor.is_active = True
        await db.commit()


@pytest.mark.asyncio
async def test_saved():
    async def stub(path, query, request):
        if path == "feed":
            return {"profiles": []}
        if path == "projects/feed":
            return {
                "projects": [
                    dict(
                        id="abc",
                        title="Лаборатория воды",
                        pitch="Собираем карту качества воды в городе",
                        stage="mvp",
                        required_roles=["Backend", "Design"],
                        details={
                            "category": "Наука",
                            "hours": 8,
                            "format": "Удалённо",
                            "skills": ["Python", "Figma"],
                            "openings": {"Backend": 2},
                        },
                        founder={"name": "София", "verified": True},
                        compatibility=dict(
                            score=86, reasons=["Нужна роль: Backend"], warnings=[]
                        ),
                    )
                ]
            }

    async with browser(stub) as page:
        await page.locator("#projectsDeckBtn").click()
        await page.locator("#btnProjectsSubnavFeed").click()
        await page.locator("#pxFilters").click()
        await page.locator("#pxForm [name=hours]").fill("8")
        await page.locator("#pxForm [type=submit]").click()
        await page.locator("#pxFilters").filter(has_text="1").wait_for()
        await page.locator(".project-catalog-card .save-project").first.click()
        await page.locator("#btnProjectsSaved").click()
        await page.locator(".save-project[aria-pressed=true]:visible").first.wait_for()
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await page.locator(".project-catalog-card .save-project").first.click()
        await page.get_by_text("В избранном пока пусто").wait_for()


@pytest.mark.asyncio
async def test_unavailable_saved():
    async def stub(path,query,request):
        if path=='feed':return {'profiles':[]}
        if path=='projects/feed':
            if 'ids' in json.loads(query.get('filters',['{}'])[0]):return {'projects':[]}
            return {'projects':[dict(id='abc',title='Demo',pitch='x',stage='idea',required_roles=[],founder={'name':'Test'})]}
    async with browser(stub) as page:
        await page.locator('#projectsDeckBtn').click()
        await page.locator('#btnProjectsSubnavFeed').click()
        await page.locator('.project-catalog-card .save-project').first.click()
        await page.locator('#btnProjectsSaved').click()
        await page.locator('#resetProjectsFiltersBtn').click()
        assert await page.locator('#btnProjectsSubnavFeed.active').count()==1
        await page.locator('#btnProjectsSaved').click()
        await page.locator('#resetProjectsFiltersBtn').wait_for()
        page.on('dialog',lambda dialog:dialog.accept())
        await page.locator('#pxClearSaved').click()
        await page.get_by_text('В избранном пока пусто').wait_for()
