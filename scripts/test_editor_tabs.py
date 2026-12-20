import asyncio

import pytest
from test_deck_ui import deck


@pytest.mark.asyncio
@pytest.mark.parametrize("width", [320, 390])
@pytest.mark.parametrize("theme", ["dark", "light"])
async def test_editor_tabs(width, theme):
    writes = []
    release = asyncio.Event()

    async def api(path, query, request):
        if path == "profile" and request.method == "POST":
            writes.append(request.post_data_json)
            await release.wait()
            return {"code": 409, "detail": "Анкета уже изменена"}

    async with deck(api) as page:
        await page.set_viewport_size(dict(width=width, height=640))
        await page.evaluate("theme => document.documentElement.dataset.theme = theme", theme)
        await page.click('[data-tab="profile"]')
        await page.locator("#btnMyEditTop").evaluate("el => el.click()")
        tabs = page.locator("[data-edit-tab]")
        assert await tabs.all_inner_texts() == ["Основное", "Знакомства", "Карьера", "Проекты"]
        for i, field in enumerate(["DatingAge", "DatingGoal", "CareerGoal", "ProjectRole"]):
            await tabs.nth(i).click()
            assert await page.is_visible("#edit" + field)
            assert await page.locator(".profile-edit-pane.active .editor-hint").inner_text()
            assert await page.locator("#profileEditModal .modal-body").evaluate("e => e.scrollWidth <= e.clientWidth")
        await page.fill('#editProjectRole','Дизайнер')
        assert 'несохранённые' in await page.inner_text('#draftStatus')
        await page.click('#profileEditCloseBtn')
        assert await page.is_visible('#profileEditModal.active')
        await page.click('#saveProfileEditBtn')
        try:
            await page.wait_for_selector('#saveProfileEditBtn:disabled')
        finally:
            release.set()
        await page.wait_for_selector('#saveProfileEditBtn:enabled')
        assert len(writes)==1 and set(writes[0])=={'project_role','expected'}
        assert await page.input_value('#editProjectRole')=='Дизайнер'
        assert await page.is_visible('#profileEditModal.active')
