import pytest

from scripts.test_deck_ui import deck


async def open_hall(p):
    await p.click('[data-tab=profile]')
    await p.click('#openHallOfFameBtn')
    await p.wait_for_selector('#hallMyRankDisplay')


@pytest.mark.asyncio
async def test_history_and_promotion():
    level = 2
    rank = 4

    async def api(path, q, req):
        if path == 'hall_of_fame':
            return dict(status='ok', scope='all', my_score=77, my_rank=rank,
                        my_history={'1': None, '7': 9, '30': 2},
                        league=dict(level=level, title='Серебро', peak=90, next=120),
                        leaderboard=[dict(user_id=8, name='Оля', rank=1, rating_score=100,
                                          history={'1': 3, '7': None, '30': 10})])

    async with deck(api) as p:
        await open_hall(p)
        assert 'Серебро' in await p.inner_text('#leagueMe')
        assert '↑2' in await p.inner_text('#hallPodiumContainer')
        assert not await p.locator('.league .confetti').count()
        await p.click('[data-days="7"]')
        assert '↑5' in await p.inner_text('#leagueMe')
        await p.click('[data-days="30"]')
        assert '↓2' in await p.inner_text('#leagueMe')
        rank = 1
        await p.click('#hallTabAll')
        await p.wait_for_selector('#hallMyRankDisplay')
        assert '↑' not in await p.inner_text('#leagueMe')
        assert not await p.locator('.league .confetti').count()
        level = 3
        await p.reload()
        await open_hall(p)
        await p.wait_for_selector('.league .confetti', state='attached', timeout=1500)
        await p.reload()
        await open_hall(p)
        assert not await p.locator('.league .confetti').count()


@pytest.mark.asyncio
async def test_season_navigation():
    async def api(path, q, req):
        if path == 'hall_of_fame':
            return {'status':'ok','scope':'all','leaderboard':[], 'my_score':0}
        if path=='league':
            row={'name':'Аня','gain':15,'rank':1,'kind':'week','start':'2026-12-14','days':0,'credits':0,'superlikes':0}
            period={'start':'2026-12-21','end':'2026-12-28','items':[row]}
            return {'status':'ok','week':period,'month':period,'schools':[{'name':'МГУ','score':111,'count':9,'rank':1}], 'winners':[row],'prizes':[row]}
    async with deck(api) as p:
        await open_hall(p)
        await p.click('#hallPrizes')
        for key,text in [('week','Аня'),('month','Аня'),('schools','МГУ'),('winners','2026-12-14'),('prizes','2026-12-14')]:
            await p.click(f'[data-season={key}]',timeout=2000)
            assert text in await p.inner_text('#seasonTable')
