from types import SimpleNamespace
import pytest
from sqlalchemy import select
from test_academy_api import URL, client, sessions, register

pytestmark=pytest.mark.asyncio

async def test_events(client,sessions):
    url=URL+'/visit'
    for _ in range(2):
        res=await client.post(url,json={'kind':'launch'})
        assert res.status_code==200 and not res.json()['news']
    assert (await client.post(url,json={'kind':'complete'})).status_code==422
    assert (await client.post(url,json={'kind':'signup_complete'})).status_code==422
    await client.post(url,json={'kind':'welcome'})
    await client.post(url,json={'kind':'signup_start'})
    await register(sessions)
    from services.academy_core import Action, academy_action, record_visit
    from database.models import AcademyEvent
    async with sessions() as db:
        await record_visit(db,88,'mini','signup_complete')
        for _ in range(2):
            await academy_action(Action(action='signup'),SimpleNamespace(id=88),db)
        rows=list(await db.scalars(select(AcademyEvent)))
        kinds=[e.kind for e in rows]
        for k in ('launch','active','welcome','signup_start','signup_complete','lesson'):
            assert kinds.count(k)==1,(k,kinds)
        assert [(e.step,e.channel) for e in rows if e.kind=='lesson']==[('2','bot')]
    assert not (await client.post(url,json={'kind':'launch'})).json()['news']
    assert (await client.get(URL)).json()['earned']==5

async def test_news(client,sessions):
    await register(sessions)
    url=URL+'/visit'
    state=(await client.post(url,json={'kind':'launch'})).json()
    assert state['news'] and state['version']
    assert (await client.post(url,json={'kind':'seen','version':'old'})).status_code==409
    for _ in range(2):
        assert (await client.post(url,json={'kind':'seen','version':state['version']})).status_code==200
    assert not (await client.post(url,json={'kind':'launch'})).json()['news']
    assert not (await client.get(URL)).json()['started']
