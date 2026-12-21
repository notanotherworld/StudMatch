"""Выбор вуза и поиск по учёбе в Mini App. Все запросы перехватываются локально."""
import os
import re
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from jinja2 import Environment, FileSystemLoader


pytestmark = pytest.mark.asyncio
FEED = re.compile(r"/api/webapp/feed(?:\?.*)?$")

CAMPUS = {"id": 37, "name": "Тестовый технический университет", "short_name": "ТТУ",
          "city": "Томск", "aliases": ["тех"]}


@asynccontextmanager
async def mini_app(filters=None, **profile):
    filters = dict(filters or {})
    pw = pytest.importorskip("playwright.async_api")
    web = Path(__file__).resolve().parents[1] / "web"
    html = Environment(loader=FileSystemLoader(web / "templates")).get_template("webapp.html").render(
        maintenance_message="", legal={}, bot_username="@campus_test_bot"
    )
    user = {"id": 100001, "mode": "dating", "is_complete": True, "name": "Анна", "age": 21,
            "year": 3, "major": "Физика", "university_id": None, "university_locked": False, **profile}
    posts, queries, errors = [], [], []

    async def route(req):
        url = urlsplit(req.request.url)
        if url.hostname != "campus.test":
            return await req.fulfill(status=204)
        if url.path == "/app":
            return await req.fulfill(content_type="text/html", body=html)
        if url.path.startswith("/static/webapp/icons/") and Path(url.path).suffix == ".svg":
            return await req.fulfill(path=web / "static/webapp/icons" / Path(url.path).name)
        if url.path in {"/static/webapp/webapp.js", "/static/webapp/webapp.css",
                        "/static/webapp/assets/mascot_hero_3d.jpg"}:
            return await req.fulfill(path=web / url.path.lstrip("/"))
        if url.path == "/api/webapp/universities":
            query = parse_qs(url.query)
            queries.append(query)
            items = [CAMPUS] if query.get("q") == ["тех"] else []
            if "q" not in query:
                if query["offset"] == ["0"]:
                    items = [dict(CAMPUS, id=i, name=f"Институт {i}", short_name=f"И{i}") for i in range(1, 11)]
                    return await req.fulfill(json={"status": "ok", "items": items, "has_more": True})
                items = [CAMPUS]
            return await req.fulfill(json={"status": "ok", "items": items, "has_more": False})
        if url.path == "/api/webapp/signup":
            posts.append(req.request.post_data_buffer)
            user.update(is_complete=True)
            return await req.fulfill(json={"status": "ok", "is_complete": True, "is_visible": False})
        if url.path == "/api/webapp/profile" and req.request.method == "POST":
            patch = req.request.post_data_json
            posts.append(patch)
            user.update(patch)
            if "university_id" in patch:
                campus = CAMPUS if patch["university_id"] == CAMPUS["id"] else {}
                user.update(university=campus.get("name", ""), university_short=campus.get("short_name", ""))
            return await req.fulfill(json={"status": "ok", "profile": user})
        if url.path == "/api/webapp/filters":
            if req.request.method == "POST":
                posts.append(req.request.post_data_json)
                filters.update(posts[-1])
                filters["university_short"] = CAMPUS["short_name"] if filters.get("university_id") == CAMPUS["id"] else ""
            return await req.fulfill(json={"status": "ok", **filters})
        if url.path.startswith("/api/"):
            return await req.fulfill(json={"status": "ok", "user": user, "token": "offline",
                                           "profiles": [], "stories": [], "items": []})
        return await req.fulfill(status=204)

    async with pw.async_playwright() as playwright:
        exe = os.getenv("CHROMIUM_EXECUTABLE")
        if not exe and not Path(playwright.chromium.executable_path).is_file():
            pytest.skip("Установите Chromium или задайте CHROMIUM_EXECUTABLE")
        browser = await playwright.chromium.launch(headless=True, executable_path=exe)
        try:
            page = await browser.new_page(viewport={"width": 390, "height": 844})
            page.set_default_timeout(5000)
            page.on("pageerror", lambda e: errors.append(str(e)))
            await page.route("**/*", route)
            await page.add_init_script("window.links=[]; window.open = url => window.links.push(url)")
            await page.goto("https://campus.test/app?dev=1")
            await page.locator("#smCookieBannerNecessary").evaluate("el => el.click()")
            await page.locator("#onboardingCloseBtn").click()
            if user["is_complete"]:
                await page.locator('.nav-tab-btn[data-tab="profile"]').click()
                await page.locator("#btnMyEditTop").wait_for()
            yield page, posts, queries
            assert not await page.evaluate("window.links")
            assert not errors
        finally:
            await browser.close()


async def choose_campus(page, field):
    await page.locator(field).fill("тех")
    option = page.locator(field + "Results").get_by_role("button", name="ТТУ", exact=False)
    assert "Томск" in await option.inner_text()
    await option.click()
    assert await page.locator(field).input_value() == "ТТУ"


@pytest.mark.parametrize("skip", [False, True])
async def test_signup_uses_selected_university_or_explicit_skip(skip):
    async with mini_app(is_complete=False, signup_photo_url="/mock-photo.jpg") as (page, posts, queries):
        await page.locator("#signupDialog").wait_for()
        field = page.locator("#signupUniversity")
        assert await field.is_visible() and not await field.input_value()
        await choose_campus(page, "#signupUniversity")
        assert queries[-1] == {"q": ["тех"], "limit": ["10"], "offset": ["0"]}
        submit = page.locator("#signupSubmit")
        await submit.click()
        assert "ТТУ" in await page.locator("#signupSummary").inner_text()
        await page.locator("#signupBack").click()
        assert await field.input_value() == "ТТУ"
        if skip:
            await field.fill("Другой вуз")
            await page.get_by_text("Вуз не найден", exact=False).wait_for()
            await submit.click()
            assert await field.is_visible() and not posts
            await page.locator("#signupUniversityClear").click()
        await submit.click()
        await page.locator("#signupConsent").check()
        await submit.click()
        await page.locator("#signupDialog").wait_for(state="hidden")
        assert len(posts) == 1 and "Другой вуз".encode() not in posts[0]
        if skip:
            assert b'university_id' not in posts[0]
        else:
            assert b'name="university_id"\r\n\r\n37\r\n' in posts[0]


async def test_profile_university_change_clear_and_unchanged():
    async with mini_app(university_id=11, university="Первый университет", university_short="ПУ") as (page, posts, _):
        edit = page.locator("#btnMyEditTop")
        save = page.locator("#saveProfileEditBtn")
        field = page.locator("#editDatingUniversity")
        await edit.click()
        assert await field.is_visible() and await field.input_value() == "ПУ"
        await field.fill("Другой вуз")
        await save.click()
        assert await field.get_attribute("aria-invalid") == "true" and not posts
        await choose_campus(page, "#editDatingUniversity")
        await page.locator("#editDatingMajor").fill("Механика")
        await page.locator("#editDatingYear").select_option("6")
        await save.click()
        modal = page.locator("#profileEditModal")
        await modal.wait_for(state="hidden")
        assert posts[-1]["university_id"] == 37 and posts[-1]["major"] == "Механика" and posts[-1]["year"] == 6
        assert "university" not in posts[-1]
        await page.locator("#profileContainer .profile-role-subtitle").filter(has_text="ТТУ").wait_for()
        assert "Москва" not in await page.locator("#profileContainer .profile-location-text").inner_text()
        await edit.click()
        assert await field.input_value() == "ТТУ"
        await save.click()
        await modal.wait_for(state="hidden")
        assert len(posts) == 1  # Неизменённая форма не отправляется.
        await edit.click()
        await page.locator("#editDatingUniversityClear").click()
        await save.click()
        await modal.wait_for(state="hidden")
        assert len(posts) == 2 and posts[-1]["university_id"] is None
        await edit.click()
        assert await field.input_value() == ""


@pytest.mark.parametrize("clear", [False, True])
async def test_signup_existing_university(clear):
    async with mini_app(is_complete=False, signup_photo_url="/mock-photo.jpg", university_id=11,
                        university="Первый университет") as (page, posts, queries):
        if clear:
            await page.locator("#signupUniversityClear").click()
        await page.locator("#signupSubmit").click()
        await page.locator("#signupConsent").check()
        await page.locator("#signupSubmit").click()
        await page.locator("#signupDialog").wait_for(state="hidden")
        assert b'university_id' not in posts[-1]
        assert (b'name="clear_university"\r\n\r\ntrue\r\n' in posts[-1]) == clear


@pytest.mark.parametrize("complete", [True, False])
async def test_verified_university_cannot_be_edited(complete):
    async with mini_app(is_complete=complete, signup_photo_url="/mock-photo.jpg", university_id=11,
                        university="Первый университет", university_locked=True) as (page, posts, queries):
        if complete:
            await page.locator("#btnMyEditTop").click()
        field = "#editDatingUniversity" if complete else "#signupUniversity"
        assert await page.locator(field).is_visible() and await page.locator(field).is_disabled()
        assert await page.locator(field).input_value() == "Первый университет"
        assert not await page.locator(field + "Clear").is_visible()
        assert "подтверждён" in await page.locator(field + "Hint").inner_text()
        if complete:
            await page.locator("#editDatingMajor").fill("Астрономия")
            await page.locator("#saveProfileEditBtn").click()
            await page.locator("#profileEditModal").wait_for(state="hidden")
            assert "university_id" not in posts[-1] and posts[-1]["major"] == "Астрономия"
        else:
            await page.locator("#signupSubmit").click()
            await page.locator("#signupConsent").check()
            await page.locator("#signupSubmit").click()
            await page.locator("#signupDialog").wait_for(state="hidden")
            assert b'university_id' not in posts[-1]
        assert not queries


async def selected_years(page):
    return await page.locator('#coursePills button[aria-pressed="true"]').evaluate_all(
        "buttons => buttons.map(button => Number(button.dataset.year))"
    )


async def test_filters_keep_nonconsecutive_years_across_reload_and_reset():
    initial = {"years": [], "min_year": 2, "max_year": 4, "min_age": 19, "max_age": 27, "gender": "male"}
    async with mini_app(filters=initial, university_id=11, university_short="ПУ", university_locked=True) as (page, posts, _):
        open_filters = page.locator("#btnMyFiltersTop")
        modal = page.locator("#filtersModal")
        field = page.locator("#filterUniversity")
        major = page.locator("#filterMajor")
        save = page.locator("#saveFiltersBtn")
        await open_filters.click()
        await modal.wait_for()
        low, high = page.locator("#filterMinAge"), page.locator("#filterMaxAge")
        for a, b in [("28", "27"), ("17", "27"), ("18", "61"), ("18.5", "27"), ("", "27")]:
            await low.fill(a)
            await high.fill(b)
            await save.click()
            assert await modal.is_visible() and not posts
        await low.fill("19")
        await high.fill("27")
        assert await field.is_visible() and not await field.input_value()
        assert await selected_years(page) == [0]
        assert await page.locator("#coursePills button").count() == 7
        await choose_campus(page, "#filterUniversity")
        await major.fill("стомат")
        await page.locator('#coursePills [data-year="4"]').click()
        await page.locator('#coursePills [data-year="2"]').click()
        assert await selected_years(page) == [2, 4]
        async with page.expect_request(FEED):
            await save.click()
        await modal.wait_for(state="hidden")
        assert posts == [{"university_id": 37, "major": "стомат", "years": [2, 4], "min_year": 2,
                          "max_year": 4, "min_age": 19, "max_age": 27, "gender": "male"}]
        await page.reload()
        await page.locator('.nav-tab-btn[data-tab="profile"]').click()
        await open_filters.click()
        await modal.wait_for()
        assert await selected_years(page) == [2, 4]
        assert await field.input_value() == "ТТУ" and await major.input_value() == "стомат"
        await field.fill("Другой вуз")
        await save.click()
        assert await field.get_attribute("aria-invalid") == "true" and len(posts) == 1
        async with page.expect_request(FEED):
            await page.locator("#resetFiltersBtn").click()
        await modal.wait_for(state="hidden")
        assert posts[-1] == {"university_id": None, "major": "all", "years": [], "min_year": 1,
                             "max_year": 6, "min_age": 18, "max_age": 60, "gender": "all"}
        await open_filters.click()
        await modal.wait_for()
        assert await selected_years(page) == [0]
        assert not await field.input_value() and not await major.input_value()
        await page.locator("#closeFiltersBtn").click()
        await page.locator("#btnMyEditTop").click()
        assert await page.locator("#editDatingUniversity").input_value() == "ПУ"
        assert await page.locator("#editDatingMajor").input_value() == "Физика"


async def test_legacy_course_range_and_single_courses():
    async with mini_app(filters={"min_year": 5, "max_year": 6}) as (page, posts, _):
        await page.locator("#btnMyFiltersTop").click()
        await page.locator("#filtersModal").wait_for()
        assert await selected_years(page) == [5, 6]
        pills = page.locator("#coursePills")
        await pills.get_by_role("button", name="5 курс").click()
        assert await selected_years(page) == [6]
        await pills.get_by_role("button", name="6 курс").click()
        assert await selected_years(page) == [0]
        await pills.get_by_role("button", name="1 курс").click()
        await pills.get_by_role("button", name="Все курсы").click()
        assert await selected_years(page) == [0]
        await pills.get_by_role("button", name="5 курс").click()
        await page.locator("#saveFiltersBtn").click()
        await page.locator("#filtersModal").wait_for(state="hidden")
        assert posts[-1]["years"] == [5] and posts[-1]["min_year"] == posts[-1]["max_year"] == 5
        assert posts[-1]["university_id"] is None and posts[-1]["major"] == "all"


async def test_browse_directory_before_typing_and_select_second_page():
    async with mini_app(is_complete=False) as (page, posts, queries):
        field = page.locator("#signupUniversity")
        await field.click()
        more = page.locator("#signupUniversityResults").get_by_role("button", name="Показать ещё")
        await more.click(timeout=2000)
        await page.locator("#signupUniversityResults").get_by_role("button", name="ТТУ", exact=False).click()
        assert await field.input_value() == "ТТУ"
        assert [q["offset"] for q in queries] == [["0"], ["10"]]
        assert not await page.locator("#signupUniversityResults button").count()
        assert not posts


async def test_profile_search_on_narrow_screen():
    async with mini_app(target_gender="male") as (page, posts, _):
        await page.set_viewport_size({"width": 320, "height": 568})
        await page.locator("#btnMyEditTop").click()
        await page.locator("#editDatingUniversity").fill("тех")
        option = page.locator("#editDatingUniversityResults button").first
        await option.wait_for()
        body = page.locator("#profileEditModal .modal-body")
        assert await body.evaluate("el => el.scrollWidth <= el.clientWidth")
        await option.click()
        await page.click('[data-edit-tab="dating"]')
        await page.locator('#editDatingTargetGenderPills [data-target="all"]').click()
        await page.locator("#saveProfileEditBtn").click()
        await page.locator("#profileEditModal").wait_for(state="hidden")
        assert posts[-1]["university_id"] == 37 and posts[-1]["target_gender"] == "all"


async def test_networking_filters_reload_the_visible_catalog():
    async with mini_app(mode="career") as (page, posts, _):
        await page.locator('.nav-tab-btn[data-tab="explore"]').click()
        await page.locator("#btnCareerSubnavNetworking").click()
        await page.locator("#careerFilterBtn").click()
        await page.locator('#coursePills [data-year="2"]').click()
        async with page.expect_request("**/api/webapp/career/feed?**", timeout=2300):
            await page.locator("#saveFiltersBtn").click()
        assert posts[-1]["years"] == [2]


async def test_filters_available_directly_above_dating_cards():
    async with mini_app() as (page, _, _):
        await page.locator('.nav-tab-btn[data-tab="explore"]').click()
        await page.locator("#storiesRow #openFiltersBtn").click(timeout=1900)
        await page.locator("#filterUniversity").wait_for()
        await page.locator("#coursePills").wait_for()
        await page.locator("#closeFiltersBtn").click()
        await page.locator('.nav-tab-btn[data-tab="profile"]').click()
        assert not await page.locator("#openFiltersBtn").is_visible()


async def test_old_prefetch_cannot_add_cards_after_course_change():
    import asyncio

    async with mini_app() as (page, posts, _):
        waiting, release = asyncio.Event(), asyncio.Event()
        calls = 0

        async def feed(route):
            nonlocal calls
            calls += 1
            uid = calls
            if uid == 2:  # подгрузка по старому фильтру придёт последней
                waiting.set()
                await release.wait()
            profile = {"user_id": uid, "name": "Тест", "age": 21, "year": uid, "photos": []}
            await route.fulfill(json={"status": "ok", "profiles": [profile]})

        await page.route(FEED, feed)
        await page.locator('.nav-tab-btn[data-tab="explore"]').click()
        await page.locator("#openFiltersBtn").click()
        await page.locator('#coursePills [data-year="1"]').click()
        await page.locator("#saveFiltersBtn").click()
        await page.locator('#cardDeck [data-user-id="1"] .action-btn.dislike').click()
        try:
            await asyncio.wait_for(waiting.wait(), 4)
            await page.locator("#openFiltersBtn").click()
            await page.locator('#coursePills [data-year="1"]').click()
            await page.locator('#coursePills [data-year="3"]').click()
            await page.locator("#saveFiltersBtn").click()
            await page.locator('#cardDeck [data-user-id="3"]').wait_for()
            assert posts[-1]["years"] == [3]
            async with page.expect_response(FEED) as late:
                release.set()
            await (await late.value).finished()
            await page.evaluate("() => new Promise(done => requestAnimationFrame(() => requestAnimationFrame(done)))")
            assert await page.locator("#cardDeck .swipe-card").evaluate_all(
                "cards => cards.map(c => c.dataset.userId)"
            ) == ["3"]
            # A stale append can sit in the queue without repainting the live card.
            async with page.expect_request(FEED) as refill:
                await page.locator('#cardDeck [data-user-id="3"] .action-btn.dislike').click()
            query = parse_qs(urlsplit((await refill.value).url).query)
            assert query["exclude_ids"] == ["3"]
            await page.locator('#cardDeck .swipe-card:last-child[data-user-id="4"]').wait_for()
            assert calls == 4
        finally:
            release.set()


async def test_fast_course_change_never_keeps_stale_card_after_rate_limit():
    async with mini_app() as (page, _, _):
        calls = 0

        async def feed(route):
            nonlocal calls
            calls += 1
            if calls == 2:
                return await route.fulfill(status=429, json={"detail": "Слишком часто"})
            profile = {"user_id": calls, "year": calls, "name": "Тест", "photos": []}
            await route.fulfill(json={"status": "ok", "profiles": [profile]})

        await page.route(FEED, feed)
        await page.locator('.nav-tab-btn[data-tab="explore"]').click()
        for year in (1, 3):
            await page.locator("#openFiltersBtn").click()
            await page.locator('#coursePills [data-year="0"]').click()
            await page.locator(f'#coursePills [data-year="{year}"]').click()
            async with page.expect_response(FEED):
                await page.locator("#saveFiltersBtn").click()
            if year == 3:
                assert not await page.locator('#cardDeck [data-user-id="1"]').count()
            await page.locator(f'#cardDeck [data-user-id="{year}"]').wait_for(timeout=3600)
        assert calls == 3


@pytest.mark.parametrize("width, theme", [(320, "dark"), (390, "light")])
async def test_campus_icons(width, theme):
    async with mini_app(is_verified=True) as (page, _, _):
        await page.set_viewport_size({"width": width, "height": 844})
        await page.evaluate("theme => document.documentElement.dataset.theme = theme", theme)
        for selector in (".profile-manage-btn", ".brand-header-full-logo", ".header-mode-toggle", ".header-actions"):
            assert await page.locator(selector).evaluate_all(
                "els => els.every(el => el.getBoundingClientRect().left >= 0 && el.getBoundingClientRect().right <= innerWidth)"
            ), selector
        tabs = page.locator(".nav-tab-btn img")
        assert await tabs.count() == 4
        assert await tabs.evaluate_all("items => items.map(i => i.src.split('/').pop())") == [
            "feed.svg", "likes.svg", "matches.svg", "profile.svg"
        ]
        await page.locator('#btnMyFiltersTop').click()
        await page.locator('#filterUniversity').wait_for()
        assert await page.locator('#filtersModal img[src*="/icons/"]').count() >= 4
        await page.locator('#closeFiltersBtn').click()
        await page.locator('.nav-tab-btn[data-tab="explore"]').click()
        icons = page.locator('img[src*="/webapp/icons/"]')
        await icons.evaluate_all("els => Promise.all(els.map(i => i.decode()))")
        loaded = await icons.evaluate_all("els => Array.from(new Set(els.map(i => i.src.split('/').pop())))")
        assert {"feed.svg", "likes.svg", "matches.svg", "profile.svg", "filters.svg", "gift.svg",
                "career.svg", "projects.svg", "faculty.svg", "rating.svg", "verified.svg", "streak.svg",
                "search.svg", "university.svg", "course.svg", "chat.svg"}.issubset(loaded)
        assert {"premium.svg", "woman.svg", "man.svg", "lock.svg", "ticket.svg", "shield.svg"}.issubset(loaded)
        assert await page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        await page.locator('#openFiltersBtn').click()
        await page.locator('#filterMajor').wait_for()


async def test_ui_icons_keep_gifts_and_user_content():
    async with mini_app(name="Анна ⭐") as (page, _, _):
        assert await page.locator("#closeFiltersBtn img[src$='/close.svg']").count() == 1
        assert await page.locator("#closeFiltersBtn img").get_attribute("alt") == "Закрыть"
        assert await page.locator("#sendGiftModal .gift-anon-title").text_content() == "🤫 Скрыть моё имя (Анонимно)"
        assert await page.locator("#filtersModal .gender-pill[data-gender=female] img[src$='/woman.svg']").count() == 1
        assert await page.locator("#profileModeStat img").count() == 1
        assert await page.get_by_text("Анна ⭐", exact=False).count() > 0
        assert await page.locator("option img, textarea img").count() == 0
        direction = page.locator('#vacFilterDirection')
        await direction.evaluate("el => { el.value = 'it'; }")
        assert 'laptop.svg' in await direction.evaluate('el => getComputedStyle(el).backgroundImage')
        await page.locator('#openShopBtn').click()
        await page.locator('#shopModal').wait_for(timeout=2500)
        await page.locator('#tabShopGifts').click()
        await page.locator('#shopViewGifts').wait_for(timeout=2500)
        assert await page.locator('#shopViewGifts .gifts-soon-pill').text_content() == '⚡️ Скоро'


async def test_seeded_interest_icons():
    # Catalog entries from alembic/versions/001_seed.py, plus an unknown icon.
    interests = [
        ("IT", "💻", "laptop"), ("Бизнес", "💼", "career"), ("Спорт", "⚽", "sport"),
        ("Музыка", "🎵", "music"), ("Кино", "🎬", "cinema"), ("Игры", "🎮", "dice"),
        ("Наука", "🔬", "science"), ("Медицина", "🏥", "med"), ("Право", "⚖️", "law"),
        ("Дизайн", "🎨", "design"), ("Путешествия", "✈️", "travel"), ("Кулинария", "🍳", "cooking"),
        ("Языки", "🌍", "globe"), ("Экология", "🌿", "sprout"), ("Финансы", "📈", "growth"),
        ("Новое 🎵", "🪁", "tag"),
    ]
    tags = [dict(id=i, name=name, emoji=emoji) for i, (name, emoji, _) in enumerate(interests, 1)]
    async with mini_app(tags=tags) as (page, _, _):
        pills = page.locator(".profile-interest-pill")
        assert await pills.evaluate_all("""els => els.map(el => [
            el.textContent.trim(), el.querySelector(':scope > img.sm-symbol')?.getAttribute('src')
        ])""") == [[name, f"/static/webapp/icons/{icon}.svg"] for name, _, icon in interests]


async def test_campus_svg_library_decodes():
    icons_dir = Path(__file__).resolve().parents[1] / "web/static/webapp/icons"
    names = sorted(asset.name for asset in icons_dir.glob("*.svg"))
    assert "gift.svg" in names  # Existing navigation icon, not the gift catalog.
    async with mini_app() as (page, _, _):
        broken = await page.evaluate("""async names => {
            const failures = [];
            await Promise.all(names.map(async name => {
                const image = new Image();
                image.src = '/static/webapp/icons/' + name;
                try { await image.decode(); } catch { failures.push(name); }
            }));
            return failures;
        }""", names)
        assert not broken