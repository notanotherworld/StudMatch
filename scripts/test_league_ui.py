import pytest

from scripts.test_deck_ui import deck


@pytest.mark.asyncio
async def test_league():
    rank = 5
    failure = True

    async def api(path, q, req):
        if path == "hall_of_fame":
            scope = q["scope"][0]
            if scope == "university" and failure:
                return {"code": 503}
            rows = [
                {
                    "user_id": 99 if i == rank else i,
                    "name": "Александра",
                    "rank": i,
                    "rating_score": 100 - i,
                    "is_me": i == rank,
                    "avatar_url": "/static/webapp/assets/mascot_hero_3d.jpg",
                    "university_name": "МГУ",
                }
                for i in range(1, 8)
            ]
            return {
                "status": "ok",
                "scope": scope,
                "my_rank": rank,
                "my_score": 100 - rank,
                "has_university": True,
                "university_name": "МГУ",
                "leaderboard": rows,
            }

    async with deck(api) as p:
        await p.set_viewport_size({"width": 320, "height": 568})
        await p.click("[data-tab=profile]")
        await p.click("#openHallOfFameBtn")
        await p.wait_for_selector("#hallPodiumContainer .medal", timeout=2000)
        assert await p.locator("#hallPodiumContainer .medal").count() == 3
        assert not await p.locator("#hallStickyBar svg").count()
        await p.click("#hallTabUniv")
        await p.wait_for_selector("#hallRetry", timeout=2000)
        assert not await p.locator("#hallStickyBar").is_visible()
        failure = False
        await p.click("#hallRetry")
        await p.wait_for_selector("#hallMyRankDisplay")
        assert not await p.locator("#hallStickyBar svg").count()
        rank = 2
        await p.click("#hallTabAll")
        await p.wait_for_selector("#hallStickyBar svg", timeout=2000)
        assert "↑3" in await p.inner_text("#hallStickyBar")
        assert await p.locator("#hallOfFameModal .confetti").count()
        await p.emulate_media(reduced_motion="reduce")
        await p.click("#hallTabAll")
        await p.wait_for_selector("#hallMyRankDisplay")
        assert not await p.locator("#hallOfFameModal .confetti").count()
        await p.click("#hallPrizes")
        await p.wait_for_selector("#hallAwards")
        assert await p.eval_on_selector(
            "#hallOfFameBody", "e=>e.scrollWidth<=e.clientWidth"
        )
