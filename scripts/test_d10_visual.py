"""Offline visual gates. Set SM_VISUAL_DIR for per-screen PNG evidence."""

import os
from pathlib import Path
import pytest
from scripts.test_shop_flow_ui import Store, deck

AUDIT = r"""([root, labels, buttons])=>{
 const bad=[], box=document.querySelector(root), style=e=>getComputedStyle(e);
 if (!box || !box.clientWidth) return [root+' absent'];
 if(box.scrollWidth>box.clientWidth+1)bad.push(root+' overflow');
 const rgb=s=>s.match(/[0-9.]+/g).map(Number);
 const blend=(a,b)=>a.slice(0,3).map((v,i)=>v*(a[3]??1)+b[i]*(1-(a[3]??1)));
 const lum=a=>.05+a.reduce((v,n,i)=>v+[.2126,.7152,.0722][i]*(n<=10?n/3294.6:((n/255+.055)/1.055)**2.4),0);
 for(const sel of labels){
  const nodes=[...document.querySelectorAll(sel)].filter(e=>e.getClientRects().length);
  if(!nodes.length)bad.push(sel+' missing');
  for(const e of nodes){
   const s=style(e), r=e.getBoundingClientRect();
   if(r.left< -1||r.right>innerWidth+1||e.scrollWidth>e.clientWidth+1&&e.clientWidth)bad.push(sel+' clipped');
   let bg=[255,255,255], stack=[];
   for(let p=e;p;p=p.parentElement){stack.unshift(style(p));if(rgb(style(p).backgroundColor)[3]===undefined)break;}
   if(stack.some(x=>x.backgroundImage!=='none'))continue;
   for(const x of stack)bg=blend(rgb(x.backgroundColor),bg);
   const fg=rgb(s.color);fg[3]=(fg[3]??1)*Number(s.opacity);
   const x=lum(bg), y=lum(blend(fg,bg)), contrast=Math.max(x,y)/Math.min(x,y);
   if(contrast<4.5)bad.push(sel+' contrast '+contrast.toFixed(2));
  }
 }
 for(const e of document.querySelectorAll(buttons)){
  const r=e.getBoundingClientRect();if(!r.width||e.disabled)continue;
  if(r.height<43.9||r.width<43.9)bad.push((e.id||e.className)+' small');
  const hit=document.elementFromPoint(r.x+r.width/2,r.y+r.height/2);
  if(!hit||!e.contains(hit))bad.push((e.id||e.className)+' covered');
 }
 return bad;
}"""


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "width,height", [(320, 568), (360, 740), (390, 844), (430, 932)]
)
@pytest.mark.parametrize("theme", ["auto", "light", "dark", "amoled"])
async def test_visual(width, height, theme):
    store = Store()
    person = dict(
        name="Анна",
        age=21,
        user_id=2,
        year=3,
        university="МГУ",
        photo_url="/static/webapp/assets/mascot_hero_3d.jpg",
    )

    async def api(path, q, req):
        if path == "incoming_likes":
            return dict(likes=[dict(person, is_unlocked=True)], credits_balance=10)
        if path == "matches":
            return dict(
                matches=[
                    dict(
                        person,
                        match_id=12,
                        unread_count=3,
                        last_message={"text": "До встречи!"},
                    )
                ]
            )
        if path.startswith("economy/"):
            return await store(path, q, req)

    async with deck(api) as p:
        logo = (
            Path(__file__).resolve().parents[1]
            / "web/static/webapp/assets/studmatch_logo_full.svg"
        )
        await p.route(
            "**/studmatch_logo_full.svg*", lambda route: route.fulfill(path=logo)
        )
        await p.route(
            "**/default_avatar.jpg*",
            lambda route: route.fulfill(path=logo.parent / "default_avatar.jpg"),
        )
        await p.set_viewport_size(dict(width=width, height=height))
        await p.evaluate(
            "t=>localStorage.setItem('sm:preferences:100001',JSON.stringify({theme:t,contrast:t==='amoled',size:t==='amoled'?'large':'normal',motion:false}))",
            theme,
        )
        await p.reload()
        await p.wait_for_selector("html.app-no-motion", state="attached")
        assert await p.get_attribute("html", "data-theme") in (
            ("dark",)
            if theme == "amoled"
            else ("light", "dark")
            if theme == "auto"
            else (theme,)
        )
        errors = []

        async def check(name, root, labels, buttons):
            await p.wait_for_selector(labels[0])
            await p.evaluate("document.fonts.ready")
            await p.wait_for_timeout(120)
            if os.getenv("SM_VISUAL_DIR"):
                folder = Path(os.environ["SM_VISUAL_DIR"])
                folder.mkdir(exist_ok=True, parents=True)
                await p.screenshot(path=folder / f"{theme}-{width}-{name}.png")
            errors.extend(
                name + ": " + e
                for e in await p.evaluate(AUDIT, [root, labels, buttons])
            )

        nav = "#bottomNavWrap .nav-tab-btn"
        for tab, label in [
            ("likes", ".like-card-name"),
            ("matches", ".match-name"),
            ("profile", "#profileOptions"),
        ]:
            await p.click(f'[data-tab="{tab}"]')
            await check(tab, "#screen-" + tab, [label, ".nav-tab-btn .nav-label"], nav)
        await p.click("#profileOptions")
        await check(
            "settings",
            "#phSettings",
            ["#profileReturn", ".settings-caption", ".ph-group"],
            nav + ",#profileReturn",
        )
        await p.click("#profileReturn")
        await p.click("#btnMyEditTop")
        await check(
            "editor",
            "#profileEditModal .modal-body",
            ["#profileEditModal .profile-edit-tab-btn"],
            "#profileEditCloseBtn,#saveProfileEditBtn",
        )
        await p.click("#profileEditCloseBtn")
        await p.click("#openShopBtn")
        for name, tab in [
            ("catalog", "Catalog"),
            ("packs", "Packs"),
            ("quests", "Quests"),
        ]:
            await p.click("#tabShop" + tab)
            await check(
                name,
                "#shopModal .shop-modal-body",
                [".shop-tab-text", "#shopBalanceDisplay", ".shop-chip-streak"],
                "#shopModal .shop-tab-btn,#walletOpen,#closeShopModalBtn",
            )
        assert not errors, errors
