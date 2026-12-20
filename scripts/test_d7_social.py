"""Offline social screens. Set D7_SHOTS to retain Chromium captures."""
import os
from pathlib import Path

import pytest
from scripts.test_deck_ui import deck


@pytest.mark.asyncio
async def test_social_mobile():
    person = dict(name='Александра Волкова', university='Санкт-Петербургский университет',
                  year=3, photo_url='/static/webapp/assets/mascot_hero_3d.jpg')
    likes = [dict(person, user_id=1), dict(person, user_id=2, is_unlocked=True,
             is_superlike=True, comment='Вместе на выставку?', mode='projects')]
    matches = [dict(person, user_id=2, match_id=12, unread_count=12, is_online=True,
                    last_message={'text': 'Увидимся завтра после занятий?'}),
               dict(person, user_id=3, match_id=13, is_tg_unlocked=True)]

    async def api(path, query, request):
        if path == 'incoming_likes':
            return dict(likes=likes, credits_balance=75, superlikes_count=int(bool(likes)))
        if path == 'matches':
            return dict(matches=matches)

    async with deck(api) as page:
        for state in ('full', 'empty'):
            for tab in ('likes', 'matches'):
                await page.locator(f'.nav-tab-btn[data-tab="{tab}"]').click()
                root = page.locator('#screen-' + tab)
                selector = ('.like-card' if tab == 'likes' else '.match-item') if state == 'full' else 'h3:visible'
                await root.locator(f'#{tab}Container {selector}').first.wait_for()
                for theme in ('dark', 'light'):
                    await page.evaluate('t => document.documentElement.dataset.theme = t', theme)
                    for width in (320, 390, 430):
                        await page.set_viewport_size(dict(width=width, height=844))
                        await root.locator(f'#{tab}Container').evaluate("el => el.scrollIntoView({block:'center', behavior:'instant'})")
                        await page.wait_for_timeout(350)
                        if folder := os.getenv('D7_SHOTS'):
                            await page.screenshot(path=Path(folder) / f'{tab}-{state}-{theme}-{width}.png')
                        assert await root.evaluate('e => e.scrollWidth <= e.clientWidth')
                        if state == 'empty':
                            assert await root.locator(f'#{tab}Container p').evaluate('e => parseFloat(getComputedStyle(e).fontSize) >= 15')
                        elif tab == 'likes':
                            assert await root.locator('.blurred .like-card-name').is_hidden()
                            assert '50' in await root.locator('.btn-unlock-credits').inner_text()
                            assert await root.locator('.btn-unlock-credits,.btn-card-action').evaluate_all('''els => els.length === 3 && els.every(e => e.offsetHeight >= 44 && e.offsetWidth >= 44 && e.scrollWidth <= e.clientWidth + 1)''')
                        else:
                            assert await root.locator('.match-last-msg').first.evaluate('e => parseFloat(getComputedStyle(e).fontSize) >= 15')
                            assert await root.locator('.match-unread-badge').inner_text() == '12'
            likes.clear()
            matches.clear()
