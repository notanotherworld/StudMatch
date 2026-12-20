import os
from pathlib import Path
import pytest
from scripts.test_deck_ui import deck


@pytest.mark.asyncio
@pytest.mark.parametrize('width', [320, 360, 390, 430])
@pytest.mark.parametrize('theme', ['dark', 'light'])
async def test_readability(width, theme):
    async def api(path, query, req):
        if path == 'profile':
            return dict(status='ok', user=dict(id=100001, name='Алина', age=21, year=3,
                major='Дизайн', mode='dating', is_complete=True, is_verified=True,
                photos=['/static/webapp/icons/profile.svg']))

    async with deck(api) as page:
        logo = Path(__file__).resolve().parents[1] / 'web/static/webapp/assets/studmatch_logo_full.svg'
        await page.route('**/studmatch_logo_full.svg*', lambda route: route.fulfill(path=logo))
        await page.evaluate("document.querySelector('.brand-header-full-logo').src+='&reload=1'")
        await page.set_viewport_size(dict(width=width, height=800))
        await page.click('[data-tab="profile"]')
        await page.wait_for_selector('#profileOptions')
        await page.evaluate('t=>document.documentElement.dataset.theme=t', theme)
        failures = []

        async def check(name, selectors):
            await page.wait_for_timeout(450)
            if os.getenv('SM_SCREEN') and width in (320,390):
                await page.screenshot(path=f'{name}-{theme}-{width}.png')
            failures.extend(await page.evaluate(r"""([items,dark])=>{
                let errors=[];
                const rgb=s=>s.match(/[0-9.]+/g).map(Number);
                const lum=a=>a.slice(0,3).reduce((sum,n,i)=>sum+[.2126,.7152,.0722][i]*(n<=10?n/3294.6:((n/255+.055)/1.055)**2.4),0);
                const blend=(a,b)=>a.slice(0,3).map((v,i)=>v*(a[3]??1)+b[i]*(1-(a[3]??1)));
                for(const [key,min] of items){
                    const [sel,pseudo]=key.split('::');
                    const els=[...document.querySelectorAll(sel)].filter(e=>e.getClientRects().length);
                    if(!els.length)errors.push('missing '+sel);
                    for(const e of els){
                        const s=getComputedStyle(e,pseudo?'::'+pseudo:null), stack=[];
                        for(let n=e;n;n=n.parentElement)stack.unshift(rgb(getComputedStyle(n).backgroundColor));
                        const bg=stack.reduce((b,a)=>blend(a,b),[255,255,255]);
                        const fg=rgb(s.color);fg[3]=(fg[3]??1)*Number(s.opacity);
                        const a=lum(bg),b=lum(blend(fg,bg)),ratio=(Math.max(a,b)+.05)/(Math.min(a,b)+.05);
                        if(ratio<4.5||parseFloat(s.fontSize)<min||(dark&&a>.45)||e.getBoundingClientRect().right>innerWidth+1)
                            errors.push([key,ratio.toFixed(2),s.fontSize,bg]);
                    }
                }
                return errors;
            }""", [selectors, theme=='dark']))

        await check('home', [('.nav-tab-btn .nav-label',12),('.profile-stat .stat-label',13),('#profileOptions',14)])
        await page.click('#profileOptions')
        await check('settings', [('#btnOpenPrivacySettings .settings-caption',14)])
        await page.click('#profileReturn')
        await page.click('#btnMyEditTop')
        await check('edit', [('[placeholder="Название или сокращение"]::placeholder',14),
                            ('#profileEditModal .profile-edit-tab-btn',14), ('#editDatingAge',16)])
        assert not failures, failures
