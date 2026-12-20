"""Offline project profile editor regression using the deck Chromium fixture."""
import pytest

from test_deck_ui import deck


@pytest.mark.asyncio
async def test_project_profile_editor():
    prefs = {"roles": ["Автор", "Редактор"], "experience": "Год", "hours": 8,
             "conditions": ["Доля"], "categories": ["Медиа"]}
    user = dict(id=100001, name="Анна", age=21, year=3, mode="dating", is_complete=True,
                project_role="Автор", project_skills="SQL", project_bio="",
                project_preferences=prefs, career_custom_skills="Python", career_goal="Пишу",
                career_work_format="Удалённо", career_portfolio_url="https://example.org/a")
    writes = []

    async def api(path, query, request):
        if path == "profile" and request.method == "POST":
            writes.append(request.post_data_json)
            user.update(writes[-1])
            return {"status": "ok", "profile": user}
        if path in ("auth", "profile"):
            return {"status": "ok", "user": user, "token": "offline"}
        if path == "projects/directory" and request.method == "GET":
            return {"roles": ["Автор"], "skills": ["SQL"], "categories": ["Медиа"]}

    async with deck(api) as page:
        await page.click('[data-tab="profile"]')

        async def edit():
            await page.locator("#btnMyEditTop").evaluate("el => el.click()")
            await page.locator('[data-edit-tab="projects"]').click()
            assert await page.input_value("#editProjectRole") == "Автор"

        await edit()
        assert await page.input_value("#editProjectRoles") == "Автор, Редактор"
        assert await page.input_value("#editProjectPortfolio") == ""
        for field in ("Role", "Skills", "Categories"):
            await page.wait_for_function("id => document.getElementById(id).list?.options.length", arg="editProject" + field)
        await page.click("#copyProjectCareer")
        assert await page.input_value("#editProjectSkills") == "SQL"
        assert await page.input_value("#editProjectBio") == "Пишу"
        assert await page.input_value("#editProjectPortfolio") == user["career_portfolio_url"]
        await page.fill("#editProjectHours", "169")
        await page.click("#saveProfileEditBtn")
        await page.fill("#editProjectHours", "12")
        await page.fill("#editProjectPortfolio", "http://example.org")
        await page.click("#saveProfileEditBtn")
        assert not writes
        await page.fill("#editProjectPortfolio", "https://example.org/b")
        await page.fill("#editProjectExperience", " ")
        await page.click("#saveProfileEditBtn")
        await page.locator("#paneEditProjects").wait_for(state="hidden")
        assert len(writes) == 1
        expected = dict(prefs, hours=12, format="Удалённо", portfolio=["https://example.org/b"])
        del expected["experience"]
        assert writes[0]["project_preferences"] == expected
        assert set(writes[0]) == {"project_preferences", "project_bio", "expected"}
        assert writes[0]["expected"] == {"project_preferences": prefs, "project_bio": ""}
        assert writes[0]["project_bio"] == "Пишу"
        await edit()
        assert await page.input_value("#editProjectHours") == "12"


@pytest.mark.asyncio
async def test_career_clear_ignores_legacy_fields():
    user = dict(id=100002, name="Анна", age=17, year=3, mode="dating", is_complete=True,
                project_preferences={"portfolio": ["http://legacy.test"]}, career_goal="QA",
                career_work_format="🌐 Удалённо")
    writes = []

    async def api(path, query, request):
        if path == "profile" and request.method == "POST":
            writes.append(request.post_data_json)
            user.update(writes[-1])
            return {"status": "ok", "profile": user}
        if path in ("auth", "profile"):
            return {"status": "ok", "user": user, "token": "offline"}

    async with deck(api) as page:
        await page.click('[data-tab="profile"]')
        await page.locator("#btnMyEditTop").evaluate("el => el.click()")
        await page.click('[data-edit-tab="career"]')
        assert await page.input_value("#editCareerFormat") == user["career_work_format"]
        await page.fill("#editCareerGoal", "")
        await page.click("#saveProfileEditBtn")
        await page.locator("#profileEditModal").wait_for(state="hidden", timeout=2500)
        assert writes == [{"career_goal": "", "expected": {"career_goal": "QA"}}]
