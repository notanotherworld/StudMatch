"""Offline shared component checks against the real filter dialog."""
import os
import pytest
from scripts.test_deck_ui import deck


@pytest.mark.asyncio
async def test_common_controls():
    async def api(*args):
        return None

    async with deck(api) as page:
        await page.locator('#openFiltersBtn').click()
        modal = page.locator('#filtersModal')
        await modal.wait_for()
        await page.emulate_media(reduced_motion='reduce')
        await page.wait_for_timeout(400)
        for theme in ('light', 'dark'):
            await page.evaluate('t => document.body.dataset.theme = document.documentElement.dataset.theme = t', theme)
            for width in (320, 360, 390, 430):
                await page.set_viewport_size({'width': width, 'height': 740})
                await page.locator('#closeFiltersBtn').focus()
                await page.keyboard.press('Tab')
                await page.wait_for_timeout(300)
                issues = await modal.evaluate('''m => {
                    const issues = [];
                    for (const el of m.querySelectorAll('.modal-card,.modal-body,.modal-title,.modal-footer,button,.filter-input')) {
                        if (!el.offsetWidth) continue;
                        const r = el.getBoundingClientRect();
                        if (r.left < 0 || r.right > innerWidth || el.scrollWidth > el.clientWidth+1) issues.push('overflow '+el.className);
                        if (el.matches('.modal-close,.filter-input,.btn-primary,.btn-secondary,.gender-pill') && r.height < 44) issues.push('size '+el.className);
                    }
                    const field = m.querySelector('#filterMinAge');
                    if (!field.matches(':focus-visible') || parseFloat(getComputedStyle(field).outlineWidth)<2) issues.push('field focus');
                    const lum = c => c.match(/[0-9.]+/g).slice(0,3).map(v=>v/255).map(v=>v<=.04045?v/12.92:((v+.055)/1.055)**2.4).reduce((s,v,i)=>s+v*[.2126,.7152,.0722][i],.05);
                    for (const el of m.querySelectorAll('.btn-primary,.btn-secondary,.gender-pill.active,.course-pill.active,#filterMajor')) {
                        const s=getComputedStyle(el), fg=lum(el.matches('input')?getComputedStyle(el,'::placeholder').color:s.color), bg=lum(s.backgroundColor);
                        if(s.backgroundImage!=='none'||Math.max(fg/bg,bg/fg)<4.5) issues.push('contrast '+el.className);
                    }
                    return issues;
                }''')
                assert not issues, (theme, width, issues)
                if os.getenv('CONTROL_SHOTS'):
                    await page.screenshot(path=f'controls-{theme}-{width}.png')
        await modal.evaluate('''m => {
            m.querySelector('.modal-title').textContent='Заголовок'.repeat(5);
            m.querySelector('.btn-primary').textContent='Подтвердить'.repeat(5);
            m.querySelector('.modal-body').replaceChildren(document.querySelector('.ios-toggle').cloneNode(true));
        }''')
        await page.set_viewport_size({'width':320,'height':640})
        await page.locator('#closeFiltersBtn').focus()
        await page.keyboard.press('Tab')
        switch = modal.locator('.ios-toggle input')
        before = await switch.is_checked()
        await page.keyboard.press('Space')
        assert await switch.is_checked() != before
        assert await modal.locator('.toggle-slider').evaluate('el => parseFloat(getComputedStyle(el).outlineWidth)>=2')
        assert await modal.evaluate("m => [...m.querySelectorAll('.modal-title,.btn-primary,.modal-header,.modal-footer')].every(e=>e.scrollWidth<=e.clientWidth+1 && e.scrollHeight<=e.clientHeight+1)")
        await page.locator('#closeFiltersBtn').click()
        await modal.wait_for(state='hidden')
