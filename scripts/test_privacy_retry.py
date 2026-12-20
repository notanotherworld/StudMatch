import pytest
from scripts.test_deck_ui import deck

@pytest.mark.asyncio
async def test_privacy_retry():
    writes=[]
    reads=[]
    async def api(path,q,req):
        if path in ('profile','auth'):
            return dict(status='ok', user=dict(id=100001,name='Test',age=21,year=3,mode='dating',is_complete=True),token='offline')
        if path=='privacy':
            if req.method=='POST':
                writes.append(req.post_data_json)
                return dict(status='error' if len(writes)==1 else 'ok')
            reads.append(1)
            if len(reads)==1:
                return dict(status='error')
            return dict(status='ok',photos=[],privacy=dict(online_visibility='nobody',message_permission='matches',allow_employer_access=False,hide_age=False,hide_course=True,hide_email=True))
    async with deck(api) as page:
        await page.click('[data-tab="profile"]')
        await page.click('#profileOptions')
        await page.click('#btnOpenPrivacySettings')
        await page.wait_for_selector('#privacyModal.active')
        assert await page.is_disabled('#savePrivacyBtn')
        await page.click('#privacyRetry')
        await page.wait_for_selector('#savePrivacyBtn:enabled')
        await page.eval_on_selector('#privacyToggleHideAge','el=>el.click()')
        await page.click('#savePrivacyBtn')
        await page.wait_for_selector('#privacyNotice:has-text("Не удалось")')
        await page.click('#savePrivacyBtn')
        await page.wait_for_selector('#privacyModal.active',state='hidden')
        assert writes==[{'hide_age':True}]*2
