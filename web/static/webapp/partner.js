window.bindPartner = (button, api, owner, edit) => {
  const id = owner(), url = '/api/webapp/ambassador';
  const labels = {approved:'Личный кабинет', rejected:'Заявка отклонена', pending:'На рассмотрении', disabled:'Участие приостановлено'};
  const alive = () => button.isConnected && id === owner();
  function notify(data) {
    if (alive() && data?._httpOk && labels[data.status]) button.textContent = `Амбассадор · ${labels[data.status]}`;
  }
  if (id) api(url).then(notify).catch(()=>{});
  button.onclick = () => {
    if (!alive() || document.querySelector('#partnerDialog')) return;
    const modal = document.createElement('dialog');
    modal.id = 'partnerDialog';
    modal.setAttribute('aria-labelledby','partnerTitle');
    modal.innerHTML=`<style>
    #partnerDialog[open]{display:flex;flex-direction:column;width:min(94vw,440px);max-width:96vw;max-height:90dvh;box-sizing:border-box;overflow-wrap:anywhere;margin:auto;padding:0;border:0;border-radius:24px;background:var(--bg-card);color:var(--text-main);font:inherit;font-size:15px;line-height:1.45;text-align:left;--pa:#6435bc;--tint:color-mix(in srgb,#966aff 12%,var(--bg-card))}
    #partnerDialog::backdrop{background:#140b308f}
    #partnerDialog [hidden]{display:none!important}
    #partnerDialog :is(button,select,textarea){font:inherit;color:inherit;min-height:44px;border:0;border-radius:14px;background:var(--tint);padding:10px;box-sizing:border-box}
    #partnerDialog button{font-weight:650;cursor:pointer}
    #partnerDialog :is(#paNext,#partnerSend,#paRetry,#paEdit){background:linear-gradient(115deg,#6135bb,#99328c);color:white;flex:1}
    #partnerDialog button:disabled{opacity:.55;cursor:default}
    #partnerDialog .paRow{display:flex;align-items:center;gap:10px}
    #partnerDialog header{padding:10px 12px 8px 18px}
    #partnerDialog h2{font-size:17px;margin:0;flex:1;letter-spacing:-.3px}
    #partnerDialog #paClose{font-size:24px;line-height:1;width:44px}
    #partnerDialog .paBody{overflow:auto;overscroll-behavior:contain;padding:0 18px 12px;min-height:0}
    #partnerDialog .paFoot{padding:12px 16px max(14px,env(safe-area-inset-bottom));border-top:1px solid var(--tint)}
    #partnerDialog .paBanner{background:linear-gradient(120deg,#48219d,#942e86);color:white;padding:16px;border-radius:18px;position:relative;overflow:hidden}
    #partnerDialog .paBanner b{display:block;font-size:23px;line-height:1.12;letter-spacing:-.6px;max-width:70%;color:white}
    #partnerDialog .paBanner img{position:absolute;width:27%;aspect-ratio:1;object-fit:cover;border-radius:50%;right:4%;top:50%;transform:translateY(-50%) rotate(7deg)}
    #partnerDialog :is(p,details){color:inherit;margin:10px 0;font-size:14px}
    #partnerDialog summary{cursor:pointer;min-height:44px;padding:10px 0;font-weight:650;box-sizing:border-box}
    #partnerDialog .paBox{padding:14px;border-radius:16px;background:var(--tint);margin:10px 0}
    #partnerDialog :is(textarea,select){width:100%;font-size:16px;border:1px solid #9176c2;margin:6px 0}
    #partnerDialog option{background:var(--bg-card);color:var(--text-main)}
    #partnerDialog input{accent-color:var(--pa);width:21px;height:21px;flex:none}
    #partnerDialog #paDots{display:flex;gap:6px;margin:8px 0}
    #partnerDialog #paDots i{height:7px;background:#a698ba55;flex:1;border-radius:6px}
    #partnerDialog #paDots .free{background:#9973f9}
    #partnerDialog [role=status]:empty{display:none}
    #partnerDialog #paStep{font-weight:650;font-size:13px;letter-spacing:.3px;margin:0 0 10px}
    </style>
    <header class="paRow"><h2 id="partnerTitle">Амбассадор StudMatch</h2><button id="paClose" aria-label="Закрыть">×</button></header>
    <div class="paBody"><p role="status" aria-live="polite"></p>
    <section hidden id="paFlow"><div id="paStep" aria-live="polite"></div>
    <section class="paPage"><div class="paBanner"><b>Собери своё сообщество в вузе</b><img alt="" src="/static/webapp/assets/mascot_hero_3d.jpg"></div>
    <p>Покажи однокурсникам, как найти друзей и команду для проекта. Проведи встречу клуба или поделись личной ссылкой в чате с разрешения модератора.</p>
    <div class="paBox"><strong>Что ты получишь</strong><p>Личный кабинет, ссылку и QR-код. Ты увидишь, сколько студентов пришло и сколько из них стали активными.</p>
    <strong>15–25% · тестовый расчёт</strong><p>Например, при ставке 15% покупка на 100 ₽ даёт 15 ₽ в расчёте. Это не заработок: реальные выплаты отключены.</p></div>
    <details><summary>Как растёт ставка?</summary>Активных студентов → ставка<br>0–24 → 15% · 25–49 → 17%<br>50–99 → 20% · 100–249 → 22%<br>250 и больше → 25%<p>Для активности нужны заполненная анкета, верификация и действия в три разных дня. Учитываются подтверждённые покупки напрямую приглашённых студентов за вычетом возвратов, не регистрации.</p></details></section>
    <section class="paPage" hidden><label for="paSchool"><strong>Какой вуз ты будешь представлять?</strong></label><select id="paSchool"></select>
    <div class="paBox" aria-live="polite"><b id="paName"></b><div id="paDots" aria-hidden="true"></div><strong id="paFree"></strong></div>
    <p>В каждом вузе до трёх амбассадоров. Заявка не бронирует место: оно закрепится за тобой после одобрения.</p><p>Выбор не изменит вуз в твоей анкете.</p></section>
    <form class="paPage" id="paPlan" hidden><strong id="paSummary"></strong><p>Где ты расскажешь о StudMatch? Кого пригласишь и что сделаешь в первую неделю?</p>
    <label>Твой план<textarea required minlength="10" maxlength="600" rows="4" placeholder="Например, покажу QR-код на встрече клуба и помогу новичкам найти команду."></textarea></label>
    <small id="paCount"></small><p>Не указывай контакты, документы и реквизиты.</p>
    <label class="paRow"><input required type="checkbox">Передать план и выбранный вуз администрации. Я понимаю, что выплаты отключены.</label></form></section>
    <div id="paDesk"></div></div>
    <div class="paRow paFoot"><button hidden id="paBack">Назад</button><button hidden id="paNext"></button><button form="paPlan" hidden id="partnerSend">Отправить заявку</button><button hidden id="paRetry">Проверить статус</button><button hidden id="paEdit">Указать вуз</button><button hidden id="paDone">Понятно</button></div>`;
    const el=s=>modal.querySelector(s), form=el('form'), text=el('textarea'), status=el('[role=status]');
    const send=el('#partnerSend'),retry=el('#paRetry'),choose=el('#paEdit'),close=el('#paClose'),flow=el('#paFlow'),next=el('#paNext'),back=el('#paBack'),school=el('select'),done=el('#paDone');
    done.onclick=close.onclick=()=>modal.close(); modal.onclose=()=>modal.remove();
    choose.onclick=()=>{modal.close();edit();};
    let step=0,rows=[],revision,previousPlan,original,notice='';
    const selected=()=>rows.find(u=>u.id===Number(school.value));
    text.oninput=()=>el('#paCount').textContent=`${text.value.length} / 600 · минимум 10 символов`;
    function show(n){
      step=n;flow.hidden=false;status.textContent=notice;
      modal.querySelectorAll('.paPage').forEach((page,i)=>page.hidden=i!==n);
      back.hidden=!n; next.hidden=n===2;send.hidden=n!==2;
      next.textContent=n?'Перейти к плану':'Выбрать вуз';
      el('#paStep').textContent=`Шаг ${n+1} из 3 · ${['О программе','Выбор вуза','План и отправка'][n]}`;
      const u=selected(), free=u?.free||0;
      next.disabled=n===1&&!u;
      el('#paName').textContent=u?.name||'Нет доступных вузов';
      el('#paFree').textContent=`Свободно: ${free} из 3`+(!free?' · Нет мест':'');
      el('#paDots').innerHTML=[0,1,2].map(i=>`<i class="${i<free?'free':''}"></i>`).join('');
      el('#paSummary').textContent=`${u?.name} · свободно ${free} из 3`;
      if(n===1&&!free)next.textContent=u?'В лист ожидания':'Набор закрыт';
      send.textContent=free?'Отправить заявку':'Встать в очередь';
      if(n===2&&!free)status.textContent='Когда место освободится, первая заявка из очереди перейдёт на рассмотрение. Одобрение не гарантировано.';
      text.oninput();el('.paBody').scrollTop=0;
    }
    school.onchange=()=>{el('input').checked=false;show(1);};
    next.onclick=()=>show(step+1);back.onclick=()=>show(step-1);
    async function run(submit){
      if(!modal.open||owner()!==id||send.disabled)return;
      if(submit && (step!==2||!selected()))return;
      if(submit && (text.value.trim().length<10||(revision&&text.value.trim()===previousPlan&&original===selected().id))){status.textContent='Уточни план: добавь подробности о первой встрече.';el('.paBody').scrollTop=0;return;}
      send.disabled=true;flow.hidden=retry.hidden=choose.hidden=next.hidden=back.hidden=send.hidden=true;
      status.textContent=submit?'Отправляем заявку…':'Проверяем статус…';
      try {
        const data=await api(submit?url:url+'?places=true',submit?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({revision,wait:selected().free?undefined:true,campus:selected().id,plan:text.value.trim(),accepted:el('input').checked}),skipAuthRetry:true}:{});
        if(!modal.open||owner()!==id)return;
        if(!data?._httpOk)throw Error(typeof data?.detail==='string'?data.detail:'');
        notify(data);
        if(['new','rejected'].includes(data.status)&&Array.isArray(data.schools)){
          const keep=Number(school.value);rows=data.schools;original=data.selected;
          school.replaceChildren(...rows.map(u=>new Option(`${u.short||u.name} · ${u.city||''} · ${u.free}/3`,u.id)));
          school.value=String(rows.find(u=>u.id===(keep||original))?.id||rows[0]?.id);
          if(data.revision&&revision!==data.revision)text.value=data.plan;
          previousPlan=data.plan?.trim();revision=data.revision;el('input').checked=false;
          notice=revision?`Причина отказа: ${data.reason}. Исправь план или выбери другой вуз.`:'';
          show(keep?1:0);
        }else if(data.status==='ineligible'||data.status==='rejected'){
          choose.hidden=false;status.textContent='Проверь вуз в анкете и статус аккаунта.';
        }else if(data.status==='approved'){
          el('h2').textContent='Кабинет амбассадора';status.textContent='';
          partnerDashboard(modal,el('#paDesk'),api,url,()=>modal.open&&modal.isConnected&&owner()===id,id);
        }else if(data.status==='waiting'){
          if(submit){send.disabled=false;return run(false);}
          status.textContent=`Лист ожидания · ${data.school}. Когда освободится место, заявки рассмотрят по очереди.`;
          const leave=document.createElement('button');leave.id='paLeave';leave.textContent='Выйти из очереди';status.append(leave);
          leave.onclick=async()=>{
            if(leave.id==='paLeave'){leave.id='paConfirmLeave';leave.textContent='Подтвердить выход';return;}
            if(owner()!==id||!modal.open)return;
            leave.disabled=true;
            try{await api(url+'/leave?revision='+encodeURIComponent(data.revision),{method:'POST',skipAuthRetry:true});}catch{}
            await run(false);
          };
        }else if(labels[data.status]){
          done.hidden=false;status.textContent=[labels[data.status],data.school||selected()?.name,data.status==='pending'?'Администрация проверит план. Вернись сюда, чтобы узнать решение.':''].filter(Boolean).join(' · ');
        }else throw Error();
      }catch(e){status.textContent=submit?(e.message?.includes('места')?e.message:'Проверь статус перед повторной отправкой. План сохранён в этом окне.'):'Не удалось проверить статус.';retry.hidden=false;}
      finally{send.disabled=false;}
    }
    form.onsubmit=e=>{e.preventDefault();run(true);}; retry.onclick=()=>run(false);
    document.body.append(modal); modal.showModal(); run(false);
  };
};


async function partnerMaterials(parent,api,campus,current){
  parent.textContent='Готовим приглашение…';
  try{
    const data=await api('/api/webapp/invite',{method:'POST'});
    if(!current())return;
    if(!data?._httpOk||!data.url||!data.matrix)throw Error();
    parent.innerHTML=`<label>Для кого приглашение<select id="ambTemplate"><option>Чат курса</option><option>Команда проекта</option><option>Студенческий клуб</option></select></label>
      <textarea aria-label="Текст приглашения" rows="6" readonly></textarea><button id="ambCopy">Скопировать</button> <button id="ambShare">Поделиться</button><p role="status"></p>`;
    const field=parent.querySelector('textarea'),select=parent.querySelector('select'),note=parent.querySelector('p');
    const texts=['Познакомимся с ребятами с других курсов? Заглядывай в StudMatch!','Ищешь команду для проекта? Найди единомышленников в StudMatch.','Собираем сообщество нашего клуба в StudMatch. Присоединяйся!'];
    const message=()=>`${campus||'Наш кампус'} · ${texts[select.selectedIndex]}`;
    select.onchange=()=>{field.value=message()+'\n'+data.url;note.textContent='';};select.onchange();
    parent.querySelector('#ambCopy').onclick=async()=>{
      try{await navigator.clipboard.writeText(field.value);note.textContent='Скопировано';}
      catch{if(current()){field.focus();field.select();note.textContent='Скопируй выделенный текст.';}}
    };
    parent.querySelector('#ambShare').onclick=()=>{
      const link='https://t.me/share/url?'+new URLSearchParams({url:data.url,text:message()});
      if(window.Telegram?.WebApp?.openTelegramLink)window.Telegram.WebApp.openTelegramLink(link);
      else window.open(link,'_blank','noopener');
    };
    window.inviteCards(note,data.matrix,current,campus);
  }catch{
    if(!current())return;
    parent.innerHTML='<p>Не удалось подготовить материалы.</p><button>Повторить</button>';
    parent.querySelector('button').onclick=()=>partnerMaterials(parent,api,campus,current);
  }
}

function ambassadorTools(view,d,id,api,current,add,modal){
  const p=d.progress;
  if(!p)return;
  const key='sm:ambassador:v2:'+id;
  const get=part=>{try{return JSON.parse(localStorage.getItem(key+part))}catch{return null}};
  const save=(part,v)=>{try{if(current())localStorage.setItem(key+part,JSON.stringify(v))}catch{}};
  const button=(to,name,label,click)=>{
    const b=add(to,'button',label);b.type='button';b.id=name;b.onclick=()=>{if(current())click()};return b;
  };
  const awards=p.badges.filter(b=>b.earned);
  const before=get(':seen'), now={count:d.registered,badges:awards.map(b=>b.name)};
  const latest=awards.filter(b=>!before?.badges?.includes(b.name));
  if(!before)save(':seen',now);
  else if(d.registered>before.count||latest.length){
    const news=add(view,'div','');news.className='paBox';news.id='ambNews';news.setAttribute('role','status');
    add(news,'strong','С прошлого просмотра');
    if(d.registered>before.count)add(news,'p',`Регистрации: +${d.registered-before.count}`);
    for(const b of latest)add(news,'p','Новое достижение: '+b.name);
    button(news,'ambNewsRead','Прочитано',()=>{save(':seen',now);news.remove()});
  }else if(d.registered<before.count)save(':seen',now);
  const nav=add(view,'nav','');nav.setAttribute('aria-label','Разделы кабинета');
  nav.style.cssText='display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:7px;margin:12px 0';
  const box=add(view,'section','');box.id='ambContent';box.className='paBox';
  const heading=s=>add(box,'strong',s);
  const line=s=>add(box,'p',s);
  function pick(name){
    if(!current())return;
    box.replaceChildren();
    for(const b of nav.children){const on=b.id===name;b.setAttribute('aria-pressed',String(on));b.style.background=on?'#6534b6':'';b.style.color=on?'white':'';}
  }
  const tab=(name,label,fn)=>button(nav,name,label,()=>{pick(name);fn();});
  let lesson=get(':lesson')||0;
  const steps=[['Познакомься с группой','Выбери один студенческий клуб. Спроси организатора, можно ли рассказать о StudMatch. Не рассылай ссылки незнакомым людям.'],['Поделись приглашением','В разделе «Материалы» выбери карточку своего вуза. Для встречи подойдёт QR-код, а для чата — короткий текст с личной ссылкой.'],['Проверь результат','Открой «Неделю». Регистрация и активность — разные показатели. Для активности нужны анкета, верификация и действия в три разных дня.']];
  function learn(){
    if(lesson>=steps.length){pick('ambWeek');week();return;}
    heading(`${lesson+1} / 3 · ${steps[lesson][0]}`);line(steps[lesson][1]);
    button(box,'ambLearn',lesson===2?'К заданиям':'Дальше',()=>{
      lesson++;save(':lesson',lesson);box.replaceChildren();
      if(lesson===3){guide.textContent='Повторить';mark();}learn();
    });
  }
  function mark(){if(!nav.querySelector('#ambGuideDone'))add(guide,'span',' ✓').id='ambGuideDone';}
  const guide=tab('ambGuide',lesson>=3?'Повторить':'Старт',()=>{if(lesson>=3)lesson=0;learn()});
  if(lesson>=3)mark();
  function week(){
    heading('Задания недели');line(`С ${p.weekly.start} · до понедельника, МСК`);
    for(const [label,n,total] of [['Привлеки 10 регистраций',p.weekly.registered,10],['Помоги 5 студентам стать активными',p.weekly.active,5]]){
      line(`${n>=total?'✓ ':''}${label} · ${n}/${total}`);
      const bar=add(box,'progress','');bar.max=total;bar.value=n;bar.style.cssText='width:100%;accent-color:#925de6';bar.setAttribute('aria-label',label);
    }
    line('Помоги новичкам заполнить анкету и пройти верификацию. За задания нет автоматических начислений.');
  }
  tab('ambWeek','Неделя',week);
  tab('ambMaterials','Материалы',()=>{
    const section=add(box,'section','');section.id='ambLibrary';partnerMaterials(section,api,p.campus,()=>current()&&section.isConnected);
  });
  tab('ambRanks','Рейтинги',()=>{
    heading('Активные приглашённые');line('По всей программе. При равном результате место общее.');
    for(const [label,rows] of [['Амбассадоры',p.people],['Команды вузов',p.teams]]){
      add(box,'h4',label);if(!rows.length)line('Пока нет участников.');
      for(const row of rows)add(box,row.me?'strong':'div',`${row.rank}. ${row.label} · ${row.score}`).style.cssText='display:block;padding:5px 0';
    }
  });
  tab('ambAwards','Значки',()=>{
    heading('Мои достижения');line('Личные значки в профиле амбассадора. Видны только тебе.');
    for(const b of p.badges)line(`${b.earned?'◆':'◇'} ${b.name} · ${b.goal}`);
  });
  tab('ambStats','Статистика',()=>{
    heading('Из регистраций в активность');line(d.registered?`${d.active} из ${d.registered} · ${Math.round(100*d.active/d.registered)}%`:'Пока нет регистраций');
    line(`Покупатели: ${p.analytics.buyers}`);
    heading('Дата · регистрации · активации');
    for(const day of p.analytics.days)line(`${day.date} · ${day.registered} · ${day.active}`);
  });
  if(lesson>=3){pick('ambWeek');week()}else{pick('ambGuide');learn()}
}

function partnerDashboard(modal, close, api, url, current, studentId) {
  const panel = document.createElement('section');
  panel.id = 'partnerDesk';
  close.before(panel);
  const notice = modal.querySelector('[role=status]');
  const money = n => (n/100).toLocaleString('ru-RU',{minimumFractionDigits:2,maximumFractionDigits:2})+' ₽';
  const add = (parent,tag,text) => {
    const el = document.createElement(tag);
    el.textContent = text;
    parent.append(el);
    return el;
  };
  function action(parent,label,fn) {
    const btn = add(parent,'button',label);
    btn.style.cssText='display:block;width:100%;margin:8px 0;padding:10px;min-height:44px;background:#6032b3;color:white;border:0;border-radius:14px;font:inherit';
    btn.onclick=fn;
    return btn;
  }
  let busy=false;
  async function load(page) {
    if (!current() || busy) return;
    busy=true;
    notice.textContent='Загружаем кабинет…';
    panel.setAttribute('aria-busy','true');
    try {
      const d=await api(`${url}/desk?page=${page}`);
      if (!current()) return;
      if (d?.httpStatus===403) {
        panel.replaceChildren(); notice.textContent='Доступ к кабинету приостановлен.';return;
      }
      if (!d?._httpOk || !Array.isArray(d.history) || !Array.isArray(d.tiers)) throw Error();
      const view=document.createDocumentFragment();
      const hero=add(view,'div','');
      hero.style.cssText='padding:16px;border-radius:18px;background:linear-gradient(120deg,#5428ac,#932978);color:white;line-height:1.55';
      if(d.progress?.campus)add(hero,'div',d.progress.campus);
      const level=d.tiers.findIndex(t=>t[1]===d.rate)+1;
      add(hero,'strong',`Уровень ${level} · ${d.rate}%`).style.fontSize='22px';
      add(hero,'div',`Зарегистрировались: ${d.registered}`);
      add(hero,'small','Здесь учтены только действующие участники партнёрской программы. Общая статистика приглашений считает всех друзей, принявших условия.');
      add(hero,'div',`Активные студенты: ${d.active}`);
      if (d.next) {
        const bar=add(hero,'progress','');
        bar.style.cssText='width:100%;accent-color:#ffc4e5';
        bar.max=d.next;bar.value=d.active;
        bar.setAttribute('aria-label','Активные приглашённые');
        add(hero,'div',`До ставки ${d.tiers[level][1]}% осталось: ${d.next-d.active}`);
      } else add(hero,'div','Максимальная ставка');
      if(page===1)ambassadorTools(view,d,studentId,api,current,add,modal);
      const info=add(view,'details','');
      add(info,'summary','Как рассчитывается ставка?').style.cssText='padding:14px 0;cursor:pointer';
      add(info,'p','Нужны заполненная анкета, верификация и активность в три разных дня. Новая ставка применяется только к следующим покупкам.');
      for (const [n,p] of d.tiers) add(info,'div',`От ${n} активных · ${p}%`);
      action(view,'Пригласить друзей',()=>{
        if (current()) { modal.close();document.getElementById('profileInvite')?.click(); }
      }).id='deskInvite';
      add(view,'h3','Тестовый расчёт');
      add(view,'p','Это симуляция, не баланс к выплате. Вывод денег отключён.');
      for (const [title,value] of [['Начислено',d.credited],['Возвраты',d.reversed],['Итого',d.net]]) {
        const row=add(view,'div',title);
        row.style.cssText='display:flex;justify-content:space-between;gap:8px;flex-wrap:wrap;padding:6px 0';
        add(row,'strong',money(value));
      }
      const wallet=d.wallet;
      if (wallet) {
        const box=add(view,'section','');
        box.style.cssText='padding:14px;border-radius:16px;background:#9862d51c;line-height:1.55;margin-top:12px';
        add(box,'strong','Тестовая заявка на вывод');
        add(box,'div',`Для симуляции: ${money(wallet.available)}`);
        add(box,'div',`Подтверждено в тесте: ${money(wallet.confirmed)}`);
        if (wallet.reserved) add(box,'div',`В резерве: ${money(wallet.reserved)}`).id='pendingSimulation';
        if (wallet.shortfall) add(box,'div',`Недостаток после возврата: ${money(wallet.shortfall)}`);
        if (wallet.available>0 && !wallet.reserved) {
          const ask=action(box,'Создать тестовую заявку',()=>{
            if (!current() || busy) return;
            ask.hidden=true;
            ask.style.display='none';
            const prompt=add(box,'div',`Зарезервировать ${money(wallet.available)} в симуляции? Реального перевода не будет.`);
            const ok=action(prompt,'Подтвердить резерв',async()=>{
              if (!current() || busy || ok.disabled) return;
              busy=true;ok.disabled=cancel.disabled=true;
              try {
                await api(`${url}/payout`,{method:'POST',headers:{'Content-Type':'application/json'},skipAuthRetry:true,body:JSON.stringify({amount:wallet.available,request_id:crypto.randomUUID()})});
              } catch { /* Reconcile by reading only. */ }
              finally { busy=false; }
              if (!current()) return;
              prompt.remove();
              await load(1);
              if (current() && !panel.querySelector('#pendingSimulation') && !notice.textContent) notice.textContent='Резерв не подтверждён. Проверь историю заявок.';
            });
            ok.id='confirmSimulation';
            const cancel=action(prompt,'Отмена',()=>{prompt.remove();ask.hidden=false;ask.style.display='block';});
          });
          ask.id='simulatePayout';
        }
        if (wallet.recent.length) add(box,'p','Последние тестовые заявки');
        for (const row of wallet.recent) {
          const label={pending:'На рассмотрении',confirmed:'Подтверждено',rejected:'Отклонено'}[row.status];
          add(box,'div',`${new Date(row.date).toLocaleDateString('ru-RU')} · ${money(row.amount)} · ${label}`);
        }
      }
      add(view,'h3','История операций');
      if (!d.history.length) add(view,'p','На этой странице пока нет операций.');
      for (const item of d.history) {
        const row=add(view,'div','');
        row.style.cssText='border-top:1px solid #9283ae55;padding:12px 0';
        add(row,'strong',`${item.kind==='refund'?'Возврат':'Начисление'} · ${money(item.delta)}`);
        add(row,'div',`${new Date(item.date).toLocaleString('ru-RU')} · ${item.percent}%`).style.fontSize='14px';
      }
      if (page>1) action(view,'Предыдущие операции',()=>load(page-1));
      if (d.more) action(view,'Следующие операции',()=>load(page+1));
      panel.replaceChildren(view);notice.textContent='';modal.querySelector('.paBody').scrollTop=0;
    } catch {
      if (!current()) return;
      notice.textContent='Не удалось обновить кабинет.';
      action(notice,'Повторить',()=>load(page)).id='deskRetry';
      modal.querySelector('.paBody').scrollTop=0;
    } finally { busy=false;panel.setAttribute('aria-busy','false'); }
  }
  load(1);
}