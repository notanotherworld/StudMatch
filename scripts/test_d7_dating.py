"""Offline mobile dating card and end-of-deck checks."""
import os
from pathlib import Path

import pytest

from scripts.test_deck_ui import TOP, deck, profile, skip


@pytest.mark.asyncio
@pytest.mark.parametrize('theme', ['dark', 'light'])
async def test_dating_mobile(theme):
    async def api(path, query, request):
        if path == 'feed':
            return {'profiles': [] if query.get('exclude_ids') else [dict(
                profile(7), name='Александра', year=3, goal='Ищу компанию для прогулок по городу',
                photos=['data:image/svg+xml,<svg xmlns="http://www.w3.org/2000/svg" width="400" height="700"><rect width="400" height="700" fill="white"/></svg>'.replace('"', '%22')],
                tags=[{'name': tag} for tag in ('Музыка', 'Кино', 'Танцы')])]}
        if path == 'swipe':
            return {'status': 'ok'}

    async with deck(api) as page:
        card = page.locator(TOP)
        await card.wait_for()
        await page.evaluate('t => document.documentElement.dataset.theme = document.body.dataset.theme = t', theme)
        for state in ('feed', 'empty'):
            if state == 'empty':
                await skip(page, 7)
                await page.locator('#deckEmpty').wait_for()
            for width in (320, 390, 430):
                await page.set_viewport_size({'width': width, 'height': 700 if width == 320 else 844})
                if os.getenv('D7_SHOTS'):
                    await page.screenshot(path=Path(os.environ['D7_SHOTS']) / f'{theme}-{width}-{state}.png', animations='disabled')
                assert await page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                if state == 'feed':
                    assert await card.locator('.card-photo-bg').evaluate('e => e.naturalWidth > 0')
                    assert await card.locator('.card-tag').count() == 3
                    buttons = card.locator('.action-btn')
                    assert await buttons.count() == 5
                else:
                    buttons = page.locator('#deckEmpty button:visible')
                    assert await buttons.count() > 0
                for button in await buttons.all():
                    box = await button.bounding_box()
                    assert box and min(box['width'], box['height']) >= 44, box
                    assert box['x'] >= 0 and box['x'] + box['width'] <= width
                    await button.click(trial=True)
