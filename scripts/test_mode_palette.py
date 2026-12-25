import os
from pathlib import Path

import pytest

from scripts.test_deck_ui import deck


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "theme,filled,width",
    [
        ("dark", False, 390),
        ("amoled", True, 320),
        ("dark", True, 390),
        ("amoled", False, 320),
    ],
)
async def test_switch_modes(theme, filled, width):
    async def api(path, q, req):
        if path == "career/feed":
            return {
                "candidates": [
                    {
                        "user_id": 77,
                        "name": "Мария",
                        "career_goal": "Ищу команду",
                        "career_skills": ["Python"],
                        "is_pending": True,
                    }
                ]
                if filled
                else []
            }
        if path == "projects/my":
            return {
                "projects": [
                    {
                        "id": "one",
                        "title": "Лаборатория",
                        "stage": "idea",
                        "pitch": "Анализ данных",
                        "lifecycle": "active",
                    }
                ]
                if filled
                else []
            }
        if path == "vacancies/feed":
            return {"items": [], "career_is_complete": True}

    async with deck(api) as page:
        await page.set_viewport_size({"width": width, "height": 810})
        await page.evaluate(
            "t=>localStorage.setItem('sm:preferences:100001',JSON.stringify({theme:t}))",
            theme,
        )
        await page.reload()
        bad = []

        async def check(button, root, selectors):
            await page.click("#" + button)
            await page.wait_for_selector(root)
            await page.wait_for_timeout(350)
            if os.getenv("MODE_SHOTS"):
                await page.screenshot(
                    path=Path(os.environ["MODE_SHOTS"])
                    / f"{button}-{theme}-{filled}.png"
                )
            bad.extend(
                await page.evaluate(
                    r"""selectors=>{
                const rgb=s=>s.match(/[0-9.]+/g).map(Number);
                const lum=a=>a.slice(0,3).reduce((t,v,i)=>t+[.2126,.7152,.0722][i]*(v<=10?v/3294.6:((v/255+.055)/1.055)**2.4),.05);
                const issues=[];
                for(const sel of selectors){
                    const e=document.querySelector(sel);if(!e){issues.push('missing '+sel);continue;}
                    let a=e,bg=[0,0,0],rest=1;
                    while(a&&rest>0){const c=rgb(getComputedStyle(a).backgroundColor),opacity=c[3]??1;bg=bg.map((v,i)=>v+c[i]*rest*opacity);rest*=1-opacity;a=a.parentElement;}
                    const style=getComputedStyle(e,e.tagName==='INPUT'?'::placeholder':null);
                    if(lum(bg)>.28||lum(rgb(style.color))/lum(bg)<4.5)issues.push(sel);
                }
                return issues;
            }""",
                    selectors,
                )
            )

        await check(
            "pillCareer",
            "#vacFilterQuery",
            [".vacancy-search-box", "#vacFilterQuery", "#btnCareerSubnavNetworking"],
        )
        await check(
            "btnCareerSubnavNetworking",
            ".career-card" if filled else "#careerFeedView .career-empty-state",
            ["#careerSearchInput", "#btnCareerNetSwipes", ".composer-prompt-title"]
            + (
                [
                    ".career-card-name",
                    ".career-card-goal",
                    ".career-card-meta",
                    ".career-skill-chip",
                    ".btn-career-connect.pending",
                ]
                if filled
                else [
                    "#careerFeedView .career-empty-title",
                    "#careerFeedView .career-empty-desc",
                ]
            ),
        )
        await page.click("#pillProjects")
        await check(
            "btnProjectsSubnavMy",
            ".project-my-card" if filled else "#projectsMyView .career-empty-state",
            [".projects-my-title", ".projects-my-subtitle"]
            + (
                [
                    ".project-my-card-title",
                    ".project-my-card-pitch",
                    ".project-my-card .btn-secondary-sm",
                ]
                if filled
                else [
                    "#projectsMyView .career-empty-title",
                    "#projectsMyView .career-empty-desc",
                ]
            ),
        )
        assert await page.evaluate(
            "getComputedStyle(document.body).getPropertyValue('--bg-card').trim()===getComputedStyle(document.documentElement).getPropertyValue('--bg-card').trim()"
        )
        assert not bad
