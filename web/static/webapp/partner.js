window.bindPartner = (button, api, owner, edit) => {
  const id = owner(), url = '/api/webapp/ambassador';
  const labels = {approved:'Заявка одобрена', rejected:'Заявка отклонена', pending:'На рассмотрении', disabled:'Участие приостановлено'};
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
    async function run(submit) {
      if (!modal.open || owner()!==id || send.disabled) return;
      if (submit && text.value.trim().length<10) {status.textContent='Добавь подробности: минимум 10 символов.';return;}
      send.disabled=true;
      retry.hidden=form.hidden=true;
      status.textContent=submit?'Отправляем заявку…':'Проверяем статус…';
      try {
        const data=await api(url,submit?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({plan:text.value.trim(),accepted:form.querySelector('input').checked}),skipAuthRetry:true}:{});
        if (!modal.open || owner()!==id) return;
        if (!data?._httpOk) throw Error();
        notify(data);
        if (data.status==='new') {form.hidden=false;status.textContent='';}
        else if(data.status==='ineligible') {choose.hidden=false;status.textContent='Проверь вуз в анкете и статус аккаунта.';}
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
