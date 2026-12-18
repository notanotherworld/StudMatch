import io
from unittest.mock import AsyncMock
import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient
from PIL import Image
from scripts.test_skip_cooldown import deck  # noqa: F401
from database.models import User, Admin, AdminRole
from web.routers import webapp as api
from web.routers.admin import documents as docs
from web.dependencies import generate_csrf_token


@pytest.mark.asyncio
async def test_moderation(deck, monkeypatch):
    db, _ = deck
    user = await db.get(User, 1)
    await db.refresh(user, ['profile', 'university'])
    user.consent_given = True
    admin = Admin(id=1, login='reviewer', password_hash='unused', role=AdminRole.moderator)
    db.add(admin)
    await db.commit()
    app = FastAPI()
    app.include_router(api.router)
    app.include_router(docs.router, prefix='/admin')
    app.dependency_overrides[api.get_db] = lambda: db
    app.dependency_overrides[api.get_current_student] = lambda: user
    monkeypatch.setattr(api, 'check_webapp_rate_limit', AsyncMock())
    buf = io.BytesIO()
    Image.new('RGB', (40, 45), 'blue').save(buf, 'JPEG')
    files = {'document': ('proof.jpg', buf.getvalue(), 'image/jpeg')}
    async with AsyncClient(transport=ASGITransport(app=app), base_url='https://test') as client:
        url = '/api/webapp/verification'
        assert (await client.post(url, files={'document': ('x.jpg', b'bad')})).status_code == 400
        for decision in ('reject', 'approve'):
            res = await client.post(url, files=files)
            assert res.json()['status'] == 'pending'
            assert (await client.post(url, files=files)).status_code == 409
            path = '/admin/student-proofs/' + res.json()['id']
            if decision == 'reject':
                assert (await client.get(path)).status_code in (401,403,302,307)
            app.dependency_overrides[docs.get_current_admin] = lambda: admin
            client.cookies.set('admin_token','demo')
            assert path in (await client.get('/admin/documents')).text
            assert (await client.get(path)).content == buf.getvalue()
            assert (await client.post(path)).status_code == 403
            resp = await client.post(path, data={'decision':decision,'csrf_token':generate_csrf_token('demo')})
            assert resp.status_code == 303
            assert (await client.get(path)).status_code == 404
            assert user.is_verified == (decision == 'approve')
        assert (await client.post(url, files=files)).status_code == 409


@pytest.mark.asyncio
async def test_native_flow():
    from scripts.test_deck_ui import deck as browser_deck
    submitted = []
    async def route(path, query, request):
        if path == 'verification':
            submitted.append(request.post_data_buffer)
            return {'status':'pending','id':'proof'}
    async with browser_deck(route) as page:
        await page.locator('[data-tab="profile"]').first.evaluate('el => el.click()')
        await page.locator('#btnStartVerification').click()
        await page.locator('#proofFile').set_input_files({'name':'test.jpg','mimeType':'image/jpeg','buffer':b'proofbytes'})
        await page.locator('#sendProof').click()
        await page.locator('#proofPending').wait_for()
        assert len(submitted)==1 and b'proofbytes' in submitted[0]
        assert not await page.evaluate('window.links.length')
        await page.route('**/api/webapp/profile', lambda req: req.fulfill(json={'status':'ok','user':{'id':100001,'is_complete':True,'mode':'dating','name':'Test','is_verified':True}}))
        await page.evaluate("document.dispatchEvent(new Event('visibilitychange'))")
        await page.locator('#proofPending').wait_for(state='detached')
        assert not await page.locator('#profileVerificationBanner').count()
