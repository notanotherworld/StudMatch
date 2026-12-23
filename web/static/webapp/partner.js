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
    modal.style.cssText='width:min(92vw,400px);max-height:86dvh;box-sizing:border-box;overflow-wrap:anywhere;margin:auto;padding:20px;border:0;border-radius:22px;background:var(--bg-card,#fff);color:var(--text-main,#201737)';
    modal.innerHTML=`<h2 id="partnerTitle">Амбассадор StudMatch</h2>
      <p>Помоги студентам своего вуза найти друзей и команды. Программа работает в тестовом режиме, выплат нет.</p>
      <p role="status" aria-live="polite"></p>
      <form hidden><label>Как ты расскажешь о StudMatch в своём вузе?
      <textarea required minlength="10" maxlength="600" rows="4" style="font:inherit;width:100%;box-sizing:border-box;padding:10px;border-radius:12px" placeholder="От 10 до 600 символов"></textarea></label>
      <p>Не указывай контакты, документы и реквизиты.</p>
      <label><input required type="checkbox"> Подтверждаю отправку плана и данных о вузе на рассмотрение администрации.</label>
      <button id="partnerSend">Отправить заявку</button></form>
      <button hidden>Проверить статус</button><button hidden>Указать вуз</button><button>Закрыть</button>`;
    const [send,retry,choose,close]=modal.querySelectorAll('button');
    const form=modal.querySelector('form'), text=form.querySelector('textarea'), status=modal.querySelector('[role=status]');
    for (const b of [send,retry,choose,close]) b.style.cssText='width:100%;min-height:46px;margin-top:12px;padding:8px;border:0;border-radius:14px;background:#6435bc;color:white;font:inherit';
    close.style.background='transparent'; close.style.color='inherit';
    close.onclick=()=>modal.close(); modal.onclose=()=>modal.remove();
    choose.onclick=()=>{modal.close();edit();};
    let revision, previousPlan;
    async function run(submit) {
      if (!modal.open || owner()!==id || send.disabled) return;
      if (submit && text.value.trim().length<10) {status.textContent='Добавь подробности: минимум 10 символов.';return;}
      if (submit && revision && text.value.trim()===previousPlan) {status.textContent='Обнови план с учётом замечаний.';return;}
      send.disabled=true;
      retry.hidden=form.hidden=true;
      status.textContent=submit?'Отправляем заявку…':'Проверяем статус…';
      try {
        const data=await api(url,submit?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({revision,plan:text.value.trim(),accepted:form.querySelector('input').checked}),skipAuthRetry:true}:{});
        if (!modal.open || owner()!==id) return;
        if (!data?._httpOk) throw Error();
        notify(data);
        if (data.status==='new') {form.hidden=false;status.textContent='';}
        else if(data.status==='rejected' && data.revision) {
          if (revision!==data.revision) text.value=data.plan;
          previousPlan=data.plan.trim();revision=data.revision;
          form.querySelector('input').checked=false;
          status.textContent=`Причина отказа: ${data.reason}. Исправь план и отправь его повторно.`;
          send.textContent='Отправить исправленную заявку';form.hidden=false;
        }
        else if(data.status==='ineligible') {choose.hidden=false;status.textContent='Проверь вуз в анкете и статус аккаунта.';}
        else if(data.status==='approved') {
          modal.querySelector('h2').textContent='Кабинет амбассадора';
          modal.querySelector('p').textContent='Только прямые приглашения. Регистрация сама по себе не приносит комиссию.';
          status.textContent='';
          partnerDashboard(modal,close,api,url,()=>modal.open && modal.isConnected && owner()===id);
        }
        else if(labels[data.status]) status.textContent=[labels[data.status],data.reason].filter(Boolean).join(': ');
        else throw Error();
      } catch {
        status.textContent=submit?'Ответ не получен. Проверь статус перед повторной отправкой.':'Не удалось проверить статус.';
        retry.hidden=false;
      } finally {send.disabled=false;}
    }
    form.onsubmit=e=>{e.preventDefault();run(true);}; retry.onclick=()=>run(false);
    document.body.append(modal); modal.showModal(); run(false);
  };
};


function partnerDashboard(modal, close, api, url, current) {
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
      panel.replaceChildren(view);notice.textContent='';modal.scrollTop=0;
    } catch {
      if (!current()) return;
      notice.textContent='Не удалось обновить кабинет.';
      action(notice,'Повторить',()=>load(page)).id='deskRetry';
      modal.scrollTop=0;
    } finally { busy=false;panel.setAttribute('aria-busy','false'); }
  }
  load(1);
}