(() => {
  'use strict';
  window.createAcademyNews = ({user,api}) => {
    const modal=document.getElementById('academyNews');
    const read=document.getElementById('academyNewsRead');
    const live=document.getElementById('academyNewsStatus');
    const version='academy-1';
    let uid,unread=false,seq=0;
    function paint(){
      const tab=document.querySelector('.nav-tab-btn[data-tab="profile"]');
      const visible=Boolean(unread && uid===user()?.id && user()?.is_complete);
      tab?.classList.toggle('academy-unread',visible);
      const link=document.getElementById('academyNewsLink');
      if(link){link.hidden=!visible;link.onclick=open;}
    }
    function reset(){
      ++seq;uid=null;unread=false;modal.close();paint();
    }
    async function track(kind){
      const id=user()?.id;
      if(!id||user().hr_profiles?.length)return false;
      if(uid!==id){reset();uid=id;}
      const request=seq;
      try{
        const result=await api('/api/webapp/academy/visit',{method:'POST',skipAuthRetry:true,
          body:JSON.stringify(kind==='seen'?{kind,version}:{kind})});
        if(request!==seq||id!==user()?.id||!result?._httpOk||result.version!==version)return false;
        if(kind==='launch'||kind==='seen'){
          if(kind==='seen')++seq;
          unread=result.news;paint();
        }
        return true;
      }catch{return false;}
    }
    function open(){
      if(!user()?.is_complete || modal.open)return;
      live.textContent='';read.disabled=false;modal.showModal();modal.scrollTop=0;
    }
    read.onclick=async()=>{
      read.disabled=true;const id=user()?.id;
      const saved=await track('seen');
      if(id!==user()?.id)return;
      if(saved)modal.close();else live.textContent='Не удалось сохранить отметку. Повтори или закрой окно.';
      read.disabled=false;
    };
    modal.querySelector('[data-close]').onclick=()=>modal.close();
    document.addEventListener('visibilitychange',()=>{
      if(!document.hidden && uid && uid===user()?.id)void track('launch');
    });
    return {track,reset,open,paint};
  };
})();
