import pytest
from test_deck_ui import deck

pytestmark = pytest.mark.asyncio
PROFILE = '.nav-tab-btn[data-tab="profile"]'


def photo(name):
    return dict(name=name, mimeType='image/jpeg', buffer=b'photo')


async def test_gallery_partial_retry():
    sent = []

    async def api(path, query, req):
        if path == 'profile/photos':
            sent.append(req.post_data_buffer.split(b'filename="')[1].split(b'"')[0])
            if len(sent) == 2:
                return {'code': 429, 'detail': 'Попробуйте позже'}
            return {'status': 'ok'}

    async with deck(api) as p:
        await p.click(PROFILE)
        await p.wait_for_selector('#galleryUploadCell')
        await p.set_input_files('#profilePhotoFileInput', [photo('a.jpg'), photo('b.jpg')])
        await p.wait_for_selector('#galleryRecovery img[src^="blob:"]', timeout=2000)
        await p.click('#galleryRecovery [data-retry]')
        await p.wait_for_selector('#galleryRecovery', state='detached')
        assert sent == [b'a.jpg', b'b.jpg', b'b.jpg']


async def test_unknown_gallery():
    sent=[]
    async def api(path,q,req):
        if path=='profile/photos':
            sent.append(req.method)
            return {'code':503}
    async with deck(api) as p:
        await p.click(PROFILE)
        await p.wait_for_selector('#galleryUploadCell')
        await p.set_input_files('#profilePhotoFileInput',photo('one.jpg'))
        await p.wait_for_selector('#galleryRecovery')
        assert not await p.locator('#galleryRecovery [data-retry]').count()
        await p.keyboard.press('Escape')
        await p.wait_for_selector('#galleryRecovery',state='detached')
        assert sent==['POST']


@pytest.mark.parametrize('proof',[True,False])
async def test_documents(proof):
    calls=[]
    async def api(path,q,req):
        if path in ('verification','achievements/upload'):
            calls.append(path)
            return {'code':429,'detail':'Позже'} if len(calls)==1 else {'code':503}
    async with deck(api) as p:
        await p.click(PROFILE)
        await p.wait_for_selector('#galleryUploadCell')
        if proof:
            await p.click('#btnStartVerification')
        else:
            await p.evaluate("document.querySelector('#diplomaForm').closest('.modal-overlay').style.display='flex'")
        file,send=('#proofFile','#sendProof') if proof else ('#diplomaFile','#submitDiplomaBtn')
        await p.set_input_files(file,photo('one.jpg'))
        if not proof:
            await p.fill('#diplomaTitle','Олимпиада')
            await p.select_option('#diplomaType','diploma')
        await p.click(send)
        await p.wait_for_selector(send+':has-text("Повторить")',timeout=2000)
        assert await p.locator(file).evaluate('e=>e.files.length')==1
        await p.click(send)
        await p.wait_for_selector(send+':disabled')
        await p.wait_for_timeout(200)
        assert await p.is_disabled(send) and len(calls)==2
