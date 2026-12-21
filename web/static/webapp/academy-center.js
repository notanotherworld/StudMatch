(() => {
'use strict';
const paths={
 dating:['Знакомства',0,
  ['В ленте понравилась анкета. Как выразить симпатию?', 'Лайк отмечает интерес. Если он взаимный, откроется чат StudMatch. Не обязательно тратить суперлайк.', 'like','Лайкнуть','Отправить платный подарок'],
  ['Вы начали общаться. Как открыть Telegram?', 'Общайтесь в приложении столько, сколько удобно. Контакт открывается только при взаимном согласии.', 'consent','Дождаться согласия обоих','Достаточно одного лайка']],
 projects:['Проекты и команда',6,
  ['Хочешь собрать команду для студенческого сервиса?', 'В «Проектах» создай карточку: опиши результат, роли и нужные навыки. После публикации сможешь рассматривать заявки и приглашать участников.', 'role','Указать задачи и открытые роли','Опубликовать вакансию работодателя'],
  ['Нашёл команду, которой нужен дизайнер. Что дальше?', 'Сохрани проект в закладки или отправь заявку. Расскажи, чем поможешь. Заявка не означает вступление: проверь её статус и дождись решения.', 'apply','Откликнуться и следить за статусом','Сохранить в закладки — я уже в команде']],
 career:['Карьера и портфолио',7,
  ['С чего начать поиск стажировки?', 'Открой «Карьера» → «Вакансии». Изучи требования, условия и компанию. Для просмотра не нужно готовое резюме. После отклика следи за ответом работодателя.', 'vacancies','Посмотреть вакансии','Сначала купить Premium'],
  ['Как показать работодателю свои работы?', 'Добавь навыки и достижения в карьерный профиль. Отдельно проверь разрешения на передачу карьерных данных и портфолио. Загрузка диплома сама по себе не даёт разрешения.', 'permission','Проверить оба разрешения','Просто загрузить диплом']],
 store:['Магазин и подарки',8,
  ['Что проверить перед покупкой?', 'Зачёты — внутренняя валюта. У разных товаров могут отличаться валюта, срок и количество. Выбор в учебном примере ничего не покупает.', 'price','Цену, валюту и срок действия','Только картинку товара'],
  ['Платёж ещё обрабатывается. Что делать?', 'Ожидание не означает успешную оплату. Проверь историю и баланс. Повторный заказ может привести к новой покупке.', 'confirm','Проверить статус первого заказа','Сразу оплатить ещё раз']],
 activity:['Задания и активность',9,
  ['Где найти доступные награды?', 'Открой магазин и вкладку заданий. Проверь условие и прогресс, затем забери доступную награду. Рейтинг показывает результаты, а не список заданий.', 'quests','В заданиях','В списке мэтчей'],
  ['Как поддерживать серию?', 'Открой значок огня и проверь, засчитана ли активность сегодня. Там же видны условия и защита серии. Колесо удачи — отдельная возможность.', 'streak','Проверить сегодняшнюю активность','Обязательно крутить колесо']],
 privacy:['Приватность и безопасность',10,
  ['Хочешь сделать перерыв без удаления профиля?', 'В профиле открой настройки видимости и приостанови поиск. Переписки сохранятся. Подтверждение статуса студента — отдельная процедура, не условие этого урока.', 'visibility','Поставить поиск на паузу','Удалить все мэтчи'],
  ['Собеседник требует личные данные. Что делать?', 'Не отправляй документы и коды в чат. Прекрати общение, заблокируй пользователя и при необходимости отправь жалобу.', 'block','Заблокировать и пожаловаться','Передать код для проверки']]
};
const notes={
 dating:['Знакомства','Смахни вправо для лайка, влево — чтобы пропустить. Взаимная симпатия открывает чат.'],
 career:['Карьера','Переключись на вакансии для поиска работы. Навыки и портфолио можно дополнить позже.'],
 projects:['Проекты','В каталоге сохрани идею или подай заявку. В своих проектах управляй составом команды.'],
 vacancies:['Вакансии','Сравни требования и условия. Отклик не обязывает принимать предложение.'],
 likes:['Симпатии','Здесь виден входящий интерес. Ответный лайк создаёт мэтч. Доступность подробностей зависит от условий аккаунта.'],
 matches:['Мэтчи','Выбери собеседника для переписки. Контакты Telegram открываются по взаимному согласию.'],
 chat:['Переписка','В меню текстового сообщения можно ответить или поставить реакцию. Кнопки рядом с полем ввода отправляют фото и голосовые сообщения.'],
 profile:['Профиль','Проверь, как выглядит анкета для других. В «Первых шагах» можно продолжить обучение.'],
 gallery:['Фотографии','В своей галерее нажми плюс, чтобы добавить снимок. В анкете помещается до шести фото.'],
 verify:['Верификация','Для проверки статуса студента используй только форму в профиле. Не отправляй документы в личный чат.'],
 wallet:['Зачёты','Проверяй баланс в магазине. Зачёты можно заработать за задания и уроки Академии.'],
 stars:['Звёзды','Не путай звёзды с зачётами. Перед оплатой проверь единицу и сумму в подтверждении.'],
 quests:['Задания','У ежедневных заданий есть срок. Следи за прогрессом и забирай доступные награды.'],
 streak:['Серия активности','Значок огня показывает серию. Открой его, чтобы проверить условия на сегодня и защиту серии.'],
 wheel:['Колесо удачи','Проверь, доступна ли бесплатная попытка. Если нет, посмотри стоимость до запуска. Приз случаен.'],
 store:['Магазин','Сравни стоимость и состав наборов. Купленные предметы ищи в инвентаре.'],
 premium:['Premium','Проверь преимущества и срок в описании. За десять разных уроков Академии даётся 10 дней один раз.'],
 rating:['Рейтинг','Проверь категорию и период сравнения. Место может меняться вместе с активностью других студентов.'],
 gifts:['Подарки','Открой подарок и проверь получателя и цену перед отправкой.'],
 notifications:['Уведомления','Настрой типы оповещений и тихие часы. Для проектов есть отдельные параметры.'],
 filters:['Поиск','Выбери возраст, вуз и курс. Если анкет мало, попробуй расширить фильтры.'],
 privacy:['Приватность','Управляй видимостью анкеты и фотографий отдельно от разрешений на общение и доступ работодателей.']
};
const titles=['Выбор целей','Создание анкеты','Свайпы и лайки','Мэтчи и общение','Поиск и фильтры',...Object.values(paths).slice(1).map(p=>p[0])];
const node=(parent,tag,text,cls)=>{const el=document.createElement(tag);if(cls)el.className=cls;if(text)el.textContent=text;parent.append(el);return el;};
function button(parent,text,fn,cls){const b=node(parent,'button',text,cls);b.type='button';b.onclick=fn;return b;}
window.createAcademyCenter=({user,api,learn,balance,toast,onNews})=>{
 const url='/api/webapp/academy/guide';
 let data,owner,dialog,body,revision=0,serial=0,hintId=0,timer;
 const live=()=>owner && user()?.id===owner && user()?.is_complete;
 function reset(){revision++;serial++;hintId++;clearTimeout(timer);document.getElementById('academyHint')?.remove();dialog?.remove();dialog=null;data=null;owner=null;}
 function identify(){if(owner!==user()?.id){reset();owner=user()?.id;}return live();}
 async function request(payload){
   const stamp=revision, id=++serial;
   const res=await api(url,{cache:'no-store',skipAuthRetry:true,...(payload?{method:'POST',body:JSON.stringify(payload)}:{})});
   if(!live()||stamp!==revision)return null;
   if(!res?._httpOk||!res.positions)throw Error(String(res?.httpStatus));
   if(id===serial){data=res;paint();}
   return res;
 }
 function paint(){
   const card=document.getElementById('academyCard');if(!card||!live()||!data)return;
   card.replaceChildren();node(card,'strong',`Первые шаги · ${data.completed.length} из 10`);
   const meter=node(card,'progress');meter.max=10;meter.value=data.completed.length;
   node(card,'span',`${data.earned} из 50 зачётов · ${data.premium_granted?'Premium начислен':'10 дней Premium за все уроки'} →`);
 }
 function mount(){const card=document.getElementById('academyCard');if(!card)return;
   card.hidden=!identify();card.onclick=open;if(live())request().catch(()=>{});
 }
 function page(title){
   body.replaceChildren();
   const heading=node(body,'h2',title);
   heading.tabIndex=-1;body.scrollTop=0;
   if(dialog.open)heading.focus({preventScroll:true});
 }
 function main(){
   page('Первые шаги');const n=data.completed.length;
   node(body,'p',`${n} из 10 уроков · ${data.earned} из 50 зачётов`,'ac-score');
   node(body,'p',data.premium_granted?'10 дней Premium начислены. Повторное прохождение не меняет баланс.':'За каждый урок — 5 зачётов один раз. После всех десяти добавим 10 дней Premium.');
   const start=()=>{dialog.close();learn();};
   button(body,data.step==='done'?'Повторить обзор':data.step==='welcome'?'Начать обзор':'Продолжить обзор',start,'ac-primary');
   if(typeof onNews==='function')button(body,'Что нового?',()=>{dialog.close();onNews();});
   node(body,'h3','Практика по направлениям');
   const sorted=Object.keys(paths).sort((a,b)=>Number(data.goals.includes(b))-Number(data.goals.includes(a)));
   for(const topic of sorted.filter(k=>['dating','projects','career'].includes(k))){
     const pos=data.positions[topic]||0;
     button(body,`${paths[topic][0]} · ${pos===2?'Повторить':pos+'/2'}`,()=>lesson(topic), 'ac-row').dataset.topic=topic;
   }
   node(body,'h3','Чек-лист');node(body,'p','Первые пять уроков идут по порядку в обзоре. Практика знакомств закрепляет их без дополнительной награды.');
   titles.forEach((text,i)=>{
     const done=data.completed.includes(i+1),topic=Object.keys(paths).find(k=>paths[k][1]===i+1);
     const row=button(body,`${done?'✓':'○'}  ${i+1}. ${text}`,topic?()=>lesson(topic):start,'ac-row');
     row.dataset.lesson=i+1;if(topic)row.dataset.topic=topic;
     if(done){row.classList.add('ac-done');row.setAttribute('aria-label',text+' — пройдено');}
   });
 }
 function lesson(topic,index,replay){
   const [title,num,...items]=paths[topic];
   const pos=data.positions[topic]||0; replay??=pos===2; index??=replay?0:pos;
   page(title);const [question,help,key,right,wrong]=items[index];
   node(body,'p',`Пример ${index+1} из 2 · ${replay?'Повторение':num?'Урок '+num:'Без списаний'}`,'ac-score');
   node(body,'p',help);node(body,'h3',question);
   let busy=false;
   const buttons=[];
   for(const label of (index?[wrong,right]:[right,wrong])){
     const value=label===right?key:'other';
     const b=button(body,label,async()=>{
       if(busy)return;
       if(value!==key){status.textContent='Не совсем. Перечитай подсказку и попробуй ещё раз.';return;}
       busy=true;buttons.forEach(x=>x.disabled=true);
       const original=dialog, current=revision;
       try{
         if(!replay){
           const res=await request({topic,step:index,answer:value});
           if(!res||current!==revision)return;
           data=res;paint();balance(res.balance);
         }
         if(dialog!==original||!dialog.open||!b.isConnected)return;
         if(!index)return lesson(topic,1,replay);
         page('Практика завершена');
         node(body,'p',!replay&&data.awarded?`+${data.awarded} зачётов · ${data.completed.length} из 10 уроков`:'Ответы верны. Дополнительных начислений нет.','ac-score');
         if(data.premium_granted)node(body,'p','Все 10 уроков пройдены. Награда — 10 дней Premium — уже начислена.');
         button(body,'К урокам',main,'ac-primary');
       }catch(e){
         if(e.message==='409'&&b.isConnected)return open();
         status.textContent='Не удалось сохранить ответ. Попробуй ещё раз.';
       }finally{busy=false;buttons.forEach(x=>x.disabled=false);}
     },'ac-row');b.dataset.answer=value;buttons.push(b);
   }
   const status=node(body,'p');status.setAttribute('role','status');
   button(body,'К списку',main);
 }
 function help(){page('Справочник');const input=node(body,'input');input.placeholder='Найти тему';input.setAttribute('aria-label','Поиск по справочнику');
   const empty=node(body,'p','Ничего не найдено');empty.hidden=true;
   const rows=Object.values(notes).map(([title,text])=>{const el=node(body,'details');node(el,'summary',title);node(el,'p',text);return el;});
   input.oninput=()=>{for(const el of rows)el.hidden=!el.textContent.toLowerCase().includes(input.value.toLowerCase().trim());empty.hidden=rows.some(el=>!el.hidden);};
 }
 async function open(){
   if(!identify())return learn();
   hintId++;document.getElementById('academyHint')?.remove();dialog?.remove();
   const dlg=dialog=node(document.body,'dialog');dlg.id='guideCenter';dlg.setAttribute('aria-label','Академия StudMatch');
   const top=node(dlg,'header');const home=button(top,'Академия',()=>data&&main());button(top,'Справочник',help);
   button(top,'×',()=>dlg.close()).setAttribute('aria-label','Закрыть');
   dlg.onkeydown=e=>e.stopPropagation();
   body=node(dlg,'section');dlg.onclose=()=>dlg.remove();dlg.showModal();page('Загружаем уроки…');
   try{const res=await request();if(res&&dlg===dialog&&dlg.open){data=res;main();}}
   catch{if(dlg===dialog){page('Не удалось загрузить прогресс');button(body,'Повторить',open);home.onclick=open;}}
 }
 function hint(key){
   if(!identify())return;
   const id=++hintId;clearTimeout(timer);document.getElementById('academyHint')?.remove();
   if(!notes[key]||data?.seen.includes(key))return;
   timer=setTimeout(async()=>{
     try{
       const result=data||await request();
       if(!live()||id!==hintId||!result||result.seen.includes(key)||document.querySelector('dialog[open],#onboardingScreen.active,#spendConfirmModal.active,#maintenanceModal.active,.modal-overlay.active,.bottom-sheet-overlay.active')||document.hidden)return;
       const box=node(document.body,'aside');box.id='academyHint';box.setAttribute('aria-live','polite');
       node(box,'strong',notes[key][0]);node(box,'span',notes[key][1]);
       const dismiss=button(box,'Понятно',async()=>{
         dismiss.disabled=true;
         try{await request({hint:key});box.remove();}catch{dismiss.disabled=false;toast('Не удалось сохранить отметку');}
       });
       const expire=()=>{
         if(!box.isConnected)return;
         if(box.matches(':focus-within,:hover'))timer=setTimeout(expire,9500);
         else box.remove();
       };
       timer=setTimeout(expire,9500);
     }catch{/* hints never block navigation */}
   },450);
 }
 return {mount,open,hint,reset};
};
})();
