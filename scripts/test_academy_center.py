import asyncio
import pytest
from sqlalchemy import select
from test_academy_api import URL, client, sessions, register
from database.models import User, EconomyTransaction

pytestmark = pytest.mark.asyncio

async def test_paths(client,sessions):
    url=URL+'/guide'
    async def answer(topic,step,answer):
        return await client.post(url,json=dict(topic=topic,step=step,answer=answer))
    assert (await answer('projects',0,'role')).status_code==403
    await register(sessions)
    assert (await answer('projects',1,'apply')).status_code==409
    assert (await answer('projects',0,'incorrect')).status_code==422
    assert (await answer('projects',0,'role')).json()['awarded']==0
    assert (await client.get(url)).json()['positions']=={'projects':1}
    replies=await asyncio.gather(*(answer('projects',1,'apply') for _ in range(3)))
    assert sum(x.json().get('awarded',0) for x in replies)==5
    assert (await client.get(URL)).json()['completed']==[6]
    for key,pair in [('dating',['like','consent']),('career',['vacancies','permission']),('store',['price','confirm']),('activity',['quests','streak']),('privacy',['visibility','block'])]:
        for i,value in enumerate(pair):
            assert (await answer(key,i,value)).status_code==200
    assert (await client.get(URL)).json()['earned']==25
    async with sessions() as db:
        assert (await db.get(User,88)).premium_until is None
    assert (await client.post(URL,json={'action':'resume'})).status_code==200
    for action in ['next','goals','swipe','next','signup']+['next']*5:
        res=await client.post(URL,json=dict(action=action,goals=['projects']))
        assert res.status_code==200
    assert res.json()['earned']==50 and res.json()['balance']==57
    async with sessions() as db:
        assert (await db.get(User,88)).premium_until
        assert list(await db.scalars(select(EconomyTransaction.amount)))==[5]*10

async def test_hints(client,sessions):
    url=URL+'/guide'
    await register(sessions)
    assert (await client.post(url,json={'hint':'bogus'})).status_code==422
    for _ in range(2):
        assert (await client.post(url,json={'hint':'chat'})).json()['seen']==['chat']
    assert (await client.get(url)).json()['seen']==['chat']
    assert (await client.get(URL)).json()['earned']==0
