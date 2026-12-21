import pytest
from test_deck_ui import deck


@pytest.mark.asyncio
async def test_empty_mobile():
    async def api(path,q,req):
        if path=='feed':return {'profiles':[], 'campus_filter':True,'can_review':True}
        if path=='incoming_likes':return {'likes':[]}
        if path=='matches':return {'matches':[]}
        if path=='projects/feed':return {'projects':[]}
        if path=='vacancies/feed':return {'items':[], 'career_is_complete':False}
    async with deck(api) as p:
        await p.emulate_media(reduced_motion='reduce')
        for click,root in [(None,'#deckEmpty'),('#pillCareer','#vacancyDeckEmpty'),
                           ('#pillProjects','#emptyCatalogBtn'),('#btnProjectsSubnavFeed','#resetProjectsFiltersBtn'),
                           ('.nav-tab-btn[data-tab=likes]','#likesContainer .social-empty'),
                           ('.nav-tab-btn[data-tab=matches]','#matchesContainer .social-empty')]:
            if click:await p.click(click)
            await p.wait_for_selector(root)
            root={'#emptyCatalogBtn':'#deckEmpty','#resetProjectsFiltersBtn':'#projectsFeedList .ux-project-empty'}.get(root,root)
            for w,h,theme in [(320,568,'dark'),(360,640,'amoled'),(390,844,'light'),(430,932,'dark')]:
                await p.set_viewport_size(dict(width=w,height=h))
                await p.evaluate('t=>document.documentElement.dataset.theme=t',theme)
                controls=p.locator(root+':is(button), '+root+' button:visible')
                assert await controls.count()
                for b in await controls.all():
                    await b.scroll_into_view_if_needed()
                    info=await b.evaluate("""el=>{const r=el.getBoundingClientRect();return [el.id,r.height,el.scrollWidth-el.clientWidth,
                      el.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2)),r.x,r.right]}""")
                    assert info[1]>=44 and info[2]<=1 and info[3] and info[4]>=0 and info[5]<=w,(root,w,info)
                assert await p.locator(root).evaluate("el=>!!el.closest('[aria-live]')||!!el.querySelector('[role=status],[aria-live]')"),root


@pytest.mark.asyncio
async def test_keyboard_retry_and_reduced_motion():
    async def api(path,q,req):
        if path=='incoming_likes':return {'code':503}
    async with deck(api) as p:
        await p.emulate_media(reduced_motion='reduce')
        await p.click('.nav-tab-btn[data-tab=likes]')
        retry=p.locator('#likesContainer .ux-panel button')
        await retry.focus()
        await retry.press('Enter')
        await p.wait_for_timeout(400)
        assert await retry.evaluate('e=>document.activeElement===e')
        await p.click('.nav-tab-btn[data-tab=explore]')
        await p.wait_for_selector('#deckEmpty')
        assert await p.locator('#deckEmpty').evaluate('e=>!e.getAnimations({subtree:true}).some(a=>a.effect.getTiming().iterations===Infinity)')
