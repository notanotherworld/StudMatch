import pytest

from scripts.test_dark_surfaces import api, deck


@pytest.mark.asyncio
@pytest.mark.parametrize("theme", ["dark", "amoled"])
async def test_dynamic_surfaces(theme):
    async with deck(api) as page:
        await page.emulate_media(color_scheme="light")
        await page.evaluate(
            "t=>localStorage.setItem('sm:preferences:100001',JSON.stringify({theme:t}))",
            theme,
        )
        await page.reload()
        await page.click("[data-tab=profile]")
        await page.wait_for_selector("#galleryUploadCell")
        await page.wait_for_timeout(400)
        bad = await page.evaluate(r"""()=>{
            const rgb=c=>c.match(/[0-9.]+/g).map(Number);
            const lum=c=>rgb(c).slice(0,3).reduce((a,v,i)=>a+[.2126,.7152,.0722][i]*(v<=10?v/3294.6:((v/255+.055)/1.055)**2.4),.05);
            const bad=[];
            for(const sel of ['#galleryUploadCell','#btnHeaderUploadPhoto','.report-option','.career-category-chip:not(.active)','#likesFilterSuperCount','.career-modal-subtitle','.profile-menu-item[data-legal-link]','[data-hr-link-tab].active','textarea[name=comment]']){
                const e=document.querySelector(sel);
                if(!e){bad.push('missing '+sel);continue;}
                const s=getComputedStyle(e), fg=getComputedStyle(e.querySelector('.gallery-upload-text')||e).color;
                if(lum(s.backgroundColor)>.32 || lum(fg)/lum(s.backgroundColor)<4.5)bad.push([sel,fg,s.backgroundColor]);
            }
            for(const e of document.querySelectorAll('.send-gift-header,#sendGiftFooter,.streak-hub-header,#academyCard,.career-modal-subtitle')){
                const s=getComputedStyle(e);
                for(const k of ['Top','Bottom']){
                    const color=s['border'+k+'Color'];
                    if(parseFloat(s['border'+k+'Width'])&&lum(color)>.55&&(rgb(color)[3]??1)>.55)bad.push([e.className,k,color]);
                }
            }
            for(const sel of ['#btnLegalCookieSettings','#projectApplication [role=alert]']){
                if(lum(getComputedStyle(document.querySelector(sel)).color)/lum(getComputedStyle(document.body).backgroundColor)<4.5)bad.push(sel);
            }
            return bad;
        }""")
        assert not bad


@pytest.mark.asyncio
async def test_host_colors():
    async with deck(api) as page:
        await page.add_init_script("""window.bars={}; window.Telegram={WebApp:{initDataUnsafe:{user:{id:100001}},
          themeParams:{bg_color:'#ffffff'},colorScheme:'light',ready(){},expand(){},onEvent(){},isVersionAtLeast(){return true},
          setHeaderColor(c){bars.top=c},setBackgroundColor(c){bars.bg=c},setBottomBarColor(c){bars.bottom=c}}}""")
        for theme, color in [
            ("dark", "#101018"),
            ("amoled", "#000000"),
            ("light", "#f8f9fe"),
        ]:
            await page.evaluate(
                "t=>localStorage.setItem('sm:preferences:100001',JSON.stringify({theme:t}))",
                theme,
            )
            await page.reload()
            await page.wait_for_selector("[data-tab=profile]")
            assert await page.evaluate("bars") == dict.fromkeys(
                ["top", "bg", "bottom"], color
            )
