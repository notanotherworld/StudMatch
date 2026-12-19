"""Offline project application flows using the deck's intercepted Chromium session."""
import pytest

from test_deck_ui import TOP, deck


@pytest.mark.asyncio
async def test_project_applications():
    project = dict(id=19, title="Маяк", stage="idea", required_roles=["UX", "QA"], founder={})
    writes = []
    app = dict(id=7, project_id=19, title="Маяк", role="QA", status="pending",
               candidate={"name": "<img src=x>"}, message="Привет", share_portfolio=True,
               portfolio=["javascript:alert(1)", "https://example.test/work"])

    async def api(path, query, request):
        if path in ("projects/feed", "projects/my"):
            return {"status": "ok", "projects": [project]}
        if path == "projects/swipe":
            writes.append(request.post_data_json)
            if len(writes) == 1:
                return {"code": 409, "status": "error"}
            project.update(is_swiped=True, application_status="pending")
            return {"status": "ok", "application": app}
        if path in ("applications", "projects/19/applications"):
            return {"status": "ok", "applications": [app, dict(app, id=8, role="UX", status="pending")]}
        if path == "applications/7/status":
            app.update(request.post_data_json)
            return {"status": "ok", "application": app}

    async with deck(api) as page:
        await page.locator("#projectsDeckBtn").click()
        await page.locator(TOP + ' [data-action="like"]').click()
        form = page.locator("#projectApplication")
        await form.wait_for()
        assert not writes
        await form.locator("#applyCancel").click()
        await page.locator(TOP + ' [data-action="superlike"]').click()
        assert not await form.locator(":checked[type=checkbox]").count()
        await form.locator("select").select_option("QA")
        await form.locator("textarea").fill("Привет")
        await form.locator("#sharePortfolio").check()
        await form.locator("[type=submit]").click()
        await form.locator("[role=alert]").wait_for()
        await form.locator("[type=submit]").click()
        await form.wait_for(state="hidden")
        assert writes == [dict(project_id=19, action="superlike", role="QA", comment="Привет",
                               share_career=False, share_portfolio=True)] * 2
        await page.locator("#btnProjectsSubnavMy").click()
        await page.locator('#projectsMyList [data-action="candidates"]').first.click()
        inbox = page.locator('#founderCandidatesList')
        await inbox.locator('select').select_option('QA')
        assert await inbox.locator('article').count() == 1
        await inbox.get_by_text('Подробнее', exact=True).click()
        assert await inbox.locator('article a').count() == 1
        assert not await inbox.locator('article img').count()
        for status in ('shortlisted', 'accepted', 'invited'):
            await inbox.locator(f'[data-status="{status}"]').click()
        await inbox.get_by_text('Есть приглашение', exact=True).wait_for()
        await page.locator('#founderCandidatesCloseBtn').click()
        await page.locator('#myApplications').click()
        await inbox.locator('[data-status="joined"]').click()
        await inbox.get_by_text('История', exact=True).click()
        await inbox.get_by_text('В команде', exact=True).wait_for()
        assert app['status'] == 'joined'


@pytest.mark.asyncio
async def test_catalog_cancel_and_withdraw():
    project = dict(id=19, title="Маяк", stage="idea", required_roles="UX, QA", founder={})
    app = dict(id=7, project_id=19, title="Маяк", role="UX", status="pending")
    writes = []

    async def api(path, query, request):
        if path == "projects/feed":
            return {"status": "ok", "projects": [project]}
        if path == "projects/swipe":
            writes.append(request.post_data_json)
            project.update(is_swiped=True, application_status="pending")
            return {"status": "ok", "application": app}
        if path == "applications":
            return {"status": "ok", "applications": [app]}
        if path == "applications/7/status":
            app.update(request.post_data_json)
            project.update(application_status=app["status"])
            return {"status": "ok", "application": app}

    async with deck(api) as page:
        await page.locator("#projectsDeckBtn").click()
        await page.locator(TOP).wait_for()
        await page.locator("#btnProjectsSubnavFeed").click()
        card = page.locator(".project-catalog-card")
        await card.locator('[data-action="apply"]').click()
        await page.locator('#shareCareer').check()
        await page.keyboard.press('Escape')
        await card.locator('[data-action="details"]').click()
        await page.locator('#detailLikeBtn').click()
        await page.locator('#projectApplication [type=submit]').click()
        await page.locator('#projectApplication').wait_for(state='hidden')
        assert writes == [dict(project_id=19, action='like', role='UX', comment='',
                               share_career=False, share_portfolio=False)]
        await page.locator('#btnProjectsSubnavMy').click()
        await page.locator('#myApplications').click()
        await page.locator('[data-status="withdrawn"]').click()
        await page.locator('#founderCandidatesList').get_by_text('История', exact=True).click()
        await page.locator('#founderCandidatesList').get_by_text('Отозвано').wait_for()
        await page.locator('#founderCandidatesCloseBtn').click()
        await page.locator('#btnProjectsSubnavFeed').click()
        await card.get_by_text('Отозвано').wait_for()
        assert not await card.locator('[data-action="apply"]').count()


@pytest.mark.asyncio
async def test_cancel_drag_then_reject():
    project = dict(id=19, title="Маяк", stage="idea", required_roles="UX", founder={})
    app = dict(id=7, project_id=19, title="Маяк", role="UX", status="pending")
    writes = []

    async def api(path, query, request):
        if path in ("projects/feed", "projects/my"):
            return {"status": "ok", "projects": [project]}
        if path == "projects/19/applications":
            return {"status": "ok", "applications": [app]}
        if path in ('projects/swipe', 'applications/7/status') and request.method == 'POST':
            writes.append(request.post_data_json)
            app.update(request.post_data_json)
            return {"status": "ok", "application": app}

    async with deck(api) as page:
        await page.locator("#projectsDeckBtn").click()
        card = page.locator(TOP)
        await card.wait_for()
        await page.mouse.move(110, 380)
        await page.mouse.down()
        await page.mouse.move(270, 380, steps=10)
        await page.mouse.up()
        await page.locator('#applyCancel').click()
        await card.locator('[data-action="like"]').click()
        await page.locator('#applyCancel').click()
        assert not writes
        await page.locator('#btnProjectsSubnavMy').click()
        await page.locator('#projectsMyList [data-action="candidates"]').first.click()
        await page.locator('[data-status="rejected"]').click()
        panel = page.locator('#founderCandidatesList')
        await panel.get_by_text('История', exact=True).click()
        await panel.get_by_text('Отклонено', exact=True).wait_for()
        assert writes == [{'status': 'rejected'}]
