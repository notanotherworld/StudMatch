"""Academy keyboard and small-screen checks using the offline Mini App."""
import pytest
from test_deck_ui import deck

pytestmark = pytest.mark.asyncio


async def api(path, query, req):
    if path.startswith('academy'):
        return dict(status='ok', step='done', completed=[], earned=0,
                    positions={}, goals=[], seen=[])


async def test_optional_news():
    async with deck(api, academy='registered') as page:
        await page.locator('[data-tab="profile"]').first.click()
        await page.locator('#academyCard').click()
        await page.locator('#guideCenter .ac-primary').wait_for()
        news = page.get_by_role('button', name='Что нового?')
        assert await news.count() == 1
        await news.press('Enter')
        await page.locator('#academyNews[open]').wait_for()
        await page.locator('#guideCenter').wait_for(state='detached')
        await page.keyboard.press('Escape')
        await page.locator('#academyNews[open]').wait_for(state='hidden')
        # An embedding without a release callback must still omit the action.
        await page.evaluate("""() => createAcademyCenter({user:()=>({id:88,is_complete:true}),
            api:async()=>({_httpOk:true, completed:[],earned:0,positions:{},goals:[]})}).open()""")
        assert not await news.count()
        await page.keyboard.press('Escape')
        await page.locator('#guideCenter').wait_for(state='detached')
        await page.evaluate("""() => {
            window.calls = [];
            return createAcademyCenter({user:()=>({id:88,is_complete:true}),
                api:async()=>({_httpOk:true, completed:[],earned:0,positions:{},goals:[]}),
                onNews:()=>calls.push(!!document.querySelector('#guideCenter[open]'))}).open();
        }""")
        assert await news.count() == 1
        await news.press('Enter')
        assert await page.evaluate('calls') == [False]


# Compute relative luminance after compositing translucent fills over the panel.
AUDIT = """root => {
    const issues = [];
    const rgb = s => s.match(/[0-9.]+/g).map(Number);
    function lum(c) {
        const [r,g,b] = c.map(v => v/255).map(v => v <= .04045 ? v/12.92 : ((v+.055)/1.055)**2.4);
        return .2126*r + .7152*g + .0722*b;
    }
    function surface(el) {
        if (!el) return [255,255,255];
        const [r,g,b,a=1] = rgb(getComputedStyle(el).backgroundColor);
        if (a===1) return [r,g,b];
        const under = surface(el.parentElement);
        return [r,g,b].map((v,i)=>v*a + under[i]*(1-a));
    }
    for (const el of [root,...root.querySelectorAll('*')]) {
        const r = el.getBoundingClientRect(), css = getComputedStyle(el);
        if (!r.width || !r.height) continue;
        if (r.left < -1 || r.right > innerWidth+1 || el.scrollWidth > el.clientWidth+1 && el.clientWidth)
            issues.push(['overflow',el.tagName,el.className]);
        if (el.matches('button,summary,input') && (r.width < 44 || r.height < 44))
            issues.push(['target',el.innerText,r.width,r.height]);
        if (matchMedia('(prefers-reduced-motion: reduce)').matches && el.getAnimations().length)
            issues.push(['motion',el.className]);
        if (el.disabled || ![...el.childNodes].some(n=>n.nodeType===3 && n.textContent.trim())) continue;
        const fg = lum(rgb(css.color));
        const fills = css.backgroundImage.match(/rgb[(][^)]+[)]/g);
        for (const bg of fills ? fills.map(s=>lum(rgb(s))) : [lum(surface(el))]) {
            const ratio = (Math.max(fg,bg)+.05)/(Math.min(fg,bg)+.05);
            if (ratio < 4.5) issues.push(['contrast',el.innerText,ratio]);
        }
    }
    return issues;
}"""


async def audit(page, selector):
    issues = await page.locator(selector).evaluate(AUDIT)
    assert not issues, (page.viewport_size, selector, issues)


@pytest.mark.parametrize('theme', ['light', 'dark', 'amoled'])
async def test_mobile_academy(theme):
    async with deck(api, academy='registered') as page:
        await page.locator('[data-tab="profile"]').first.click()
        await page.locator('#academyCard').wait_for()
        await page.evaluate("""theme => {
            document.documentElement.dataset.theme = theme==='light'?'light':'dark';
            document.documentElement.classList.toggle('app-amoled',theme==='amoled');
            window.guideTest = createAcademyCenter({user:()=>({id:88,is_complete:true}),
                api:async()=>({_httpOk:true, completed:[],earned:0,positions:{},goals:[],seen:[]})});
        }""", theme)
        for width, height in [(320, 320), (360, 640), (390, 844), (430, 932)]:
            await page.set_viewport_size(dict(width=width, height=height))
            await page.emulate_media(reduced_motion='no-preference' if width==390 else 'reduce')
            await page.locator('#academyCard').click()
            await page.locator('#guideCenter .ac-primary').wait_for()
            await audit(page, '#guideCenter')
            await page.locator('[data-topic=projects]').first.click()
            assert await page.locator('#guideCenter h2:focus').count()
            await audit(page, '#guideCenter')
            await page.get_by_role('button', name='Справочник').click()
            await audit(page, '#guideCenter')
            await page.keyboard.press('Tab')
            assert await page.locator('#guideCenter input:focus').count()
            assert await page.locator('#guideCenter input').evaluate(
                'el=>parseFloat(getComputedStyle(el).outlineWidth)>=2')
            await page.keyboard.press('Escape')
            await page.locator('#guideCenter').wait_for(state='detached')
            assert await page.locator('#academyCard:focus').count()
            await page.evaluate("document.documentElement.style.setProperty('--safe-top','52px')")
            await page.evaluate("guideTest.hint('chat')")
            await page.locator('#academyHint').wait_for()
            await audit(page, '#academyHint')
            assert (await page.locator('#academyHint').bounding_box())['y'] >= 52
            await page.evaluate("document.documentElement.style.removeProperty('--safe-top')")
            await page.locator('#academyHint button').focus()
            assert await page.locator('#academyHint button').evaluate(
                'el=>parseFloat(getComputedStyle(el).outlineWidth)>=2')
            await page.keyboard.press('Enter')
            for step in ['welcome', 'goals', 'swipe', 'match', 'signup']:
                await page.evaluate("""step=>{
                    const root=document.querySelector('#onboardingScreen');
                    root.classList.add('active');
                    academyIntro.render(root,{step,goals:['career'],earned:25},()=>false);
                }""", step)
                await audit(page, '.ai-panel')
                await page.keyboard.press('Shift+Tab')
                assert await page.locator('#onboardingSkipBtn:focus').count()
                await page.keyboard.press('Shift+Tab')
                assert await page.locator('.ai-foot button:last-child:focus').count()
                await page.keyboard.press('Tab')
                assert await page.locator('#onboardingSkipBtn:focus').count()
                assert await page.locator('#onboardingSkipBtn').evaluate(
                    'el=>parseFloat(getComputedStyle(el).outlineWidth)>=2')
            await page.evaluate("document.querySelector('#onboardingScreen').classList.remove('active')")
            for step in ['tour_modes','tour_card','tour_actions','tour_filters','tour_nav']:
                await page.evaluate("""step=>academyTour.render({step,goals:['career','projects','dating']},
                    action=>{window.action=action;academyTour.close()})""", step)
                await audit(page, '.tour-panel')
                assert await page.locator('.tour-panel').evaluate('el=>el.scrollTop===0')
                if await page.locator('.tour-panel:focus').count():
                    assert await page.locator('.tour-panel').evaluate(
                        'el=>parseFloat(getComputedStyle(el).outlineWidth)>=2')
                    await page.keyboard.press('Tab')
                    assert await page.locator('.tour-controls button:first-child:focus').count()
                    await page.keyboard.press('Tab')
                    assert await page.locator('.tour-controls button:last-child:focus').count()
                await page.keyboard.press('Escape')
                assert await page.evaluate('window.action') == 'skip'
                assert not await page.locator('.academy-tour').count()


async def test_hint_blockers():
    async with deck(api, academy='registered') as page:
        await page.locator('[data-tab="profile"]').first.click()
        await page.evaluate("""() => {
            window.guideTest=createAcademyCenter({user:()=>({id:88,is_complete:true}),
                api:async()=>({_httpOk:true, seen:[],completed:[]})});
            guideTest.hint('chat');
        }""")
        hint = page.locator('#academyHint')
        await hint.wait_for()
        await page.evaluate("document.querySelector('#spendConfirmModal').classList.add('active')")
        assert not await hint.is_visible()
        await page.evaluate("guideTest.hint('profile')")
        await page.wait_for_timeout(600)
        assert not await hint.count()


async def test_reduced_swipe_keyboard_skip_and_hint_timeout():
    async with deck(api, academy='registered') as page:
        await page.locator('[data-tab="profile"]').first.click()
        await page.emulate_media(reduced_motion='reduce')
        await page.evaluate("""() => {
            const root=document.querySelector('#onboardingScreen');
            root.classList.add('active');
            academyIntro.render(root,{step:'swipe'},action=>{window.action=action});
        }""")
        card = page.locator('.ai-card')
        await card.hover()
        await page.mouse.down()
        box = await card.bounding_box()
        await page.mouse.move(box['x']+box['width']/2+60, box['y']+50)
        assert await card.evaluate('el=>getComputedStyle(el).transform') == 'none'
        await page.mouse.up()
        assert await page.evaluate('window.action') == 'swipe'
        await page.locator('.ai-primary').focus()
        await page.keyboard.press('Escape')
        assert await page.evaluate('window.action') == 'skip'
        await page.clock.install()
        await page.evaluate("""() => {
            document.querySelector('#onboardingScreen').classList.remove('active');
            createAcademyCenter({user:()=>({id:88,is_complete:true}),
                api:async()=>({_httpOk:true, seen:[],completed:[]})}).hint('chat');
        }""")
        await page.clock.fast_forward(500)
        await page.locator('#academyHint button').focus()
        await page.clock.fast_forward(10000)
        assert await page.locator('#academyHint button:focus').count()
