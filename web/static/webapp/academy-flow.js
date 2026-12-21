'use strict';
window.academyFlow = function ({root,user,api,signup,explore,toast,blocked,balance,goal,welcome}) {
  const path='/api/webapp/academy';
  const steps=['welcome','goals','swipe','match','signup','tour_modes','tour_card','tour_actions','tour_filters','tour_nav','done'];
  let generation=0, owner=null, progress=null, busy=false, replay=false, pendingSignup=false;
  function valid(g){return g===generation && owner===user()?.id;}
  function hide(){
    root.classList.remove('active');
    window.academyTour.close();
  }
  function reset(){
    ++generation; hide(); busy=false; replay=false; progress=null; pendingSignup=false; owner=null;
  }
  async function request(action,goals){
    const data=await api(path,{skipAuthRetry:true,cache:'no-store',...(action?{
      method:'POST',body:JSON.stringify({action,expected_step:progress.step,...(goals?{goals}:{})})
    }:{})});
    if(!data?._httpOk || !steps.includes(data.step)){
      if(data?.httpStatus===409 && action) return request();
      throw Error('academy');
    }
    return data;
  }
  function draw(g){
    if(!valid(g))return;
    const model={...progress,complete:!!user().is_complete,replay};
    const token=progress;
    const send=(action,goals)=>token===progress && valid(g)?advance(g,action,goals):false;
    if(model.step==='done'){
      hide();
      toast(replay?'Повторный обзор завершён':model.completed?.length===10
        ?'Все 10 уроков пройдены. Начислено 10 дней Premium!'
        :`Обзор завершён. Заработано зачётов: ${model.earned}. Продолжай в профиле → Первые шаги.`);
      if(!replay)goal(model.goals?.[0]);
    }else if(model.step.startsWith('tour_')){
      root.classList.remove('active');
      explore();window.academyTour.render(model,send);
    }else{
      root.classList.add('active');window.academyIntro.render(root,model,send);
      if(model.step==='welcome'&&!replay)void welcome?.();
    }
  }
  function sync(){
    if(Number.isFinite(progress.balance))balance(progress.balance);
    if(progress.awarded>0)toast(`Начислено зачётов: +${progress.awarded}`);
  }
  async function advance(g,action,goals){
    if(!valid(g)||busy)return false;
    if(action==='direct'||(action==='signup'&&!user().is_complete)){
      hide();if(!user().is_complete){pendingSignup=true;signup();}return true;
    }
    busy=true;
    try{
      if(replay){
        if(action==='skip'){reset();return true;}
        progress={...progress,step:steps[steps.indexOf(progress.step)+1],goals:goals||progress.goals,awarded:0};
      }else{
        const result=await request(action,goals);
        if(!valid(g))return false;
        progress=result;sync();
      }
      if(progress.skipped){hide();return true;}
      if(action!=='signup'&&progress.step==='signup'&&user().is_complete){
        busy=false;return advance(g,'signup');
      }
      draw(g);return true;
    }catch{
      if(valid(g)){
        if(action==='skip')hide();
        toast('Прогресс не подтверждён. Проверь соединение и попробуй ещё раз.');
      }
      return false;
    }finally{if(valid(g))busy=false;}
  }
  async function open(force=false){
    const u=user();
    if(!u?.id || u.hr_profiles?.length || (!force&&blocked()))return;
    reset();owner=u.id;const g=generation;
    try{
      const data=await request();
      if(!valid(g)||(!force&&blocked()))return;
      progress=data;
      if(!force&&(data.skipped||data.step==='done'||(u.is_complete&&!data.started)))return;
      if(data.step==='done'){
        replay=true;progress={...data,step:'welcome',awarded:0};
      }else if(data.skipped)return advance(g,'resume');
      else if(data.step==='signup'&&u.is_complete)return advance(g,'signup');
      draw(g);
    }catch{if(valid(g)&&force)toast('Не удалось открыть Академию. Попробуй позже.');}
  }
  async function registered(){
    if(!pendingSignup||!valid(generation))return;
    pendingSignup=false;
    if(progress.step==='signup')return advance(generation,'signup');
    const g=generation;
    try{
      const saved=await request('signup');
      if(!valid(g))return;
      progress=saved;sync();
      await advance(g,'skip');
    }catch{if(valid(g))toast('Анкета создана. Возобнови обучение из профиля.');}
  }
  return {open,registered,reset};
};
