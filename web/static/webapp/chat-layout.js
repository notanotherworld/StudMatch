(() => {
  const modal = document.getElementById('chatScreenModal');
  const list = document.getElementById('chatMessagesInner');
  const pane = document.getElementById('chatMessagesContainer');
  if (!modal || !list || !pane) return;
  const viewport = window.visualViewport;
  let active = null;
  function resize() {
    if (!active) return;
    const pinned = pane.scrollHeight - pane.clientHeight - pane.scrollTop < 48;
    const height = viewport?.height || innerHeight;
    modal.style.setProperty('--chat-height', `${height}px`);
    modal.style.setProperty('--chat-top', `${viewport?.offsetTop || 0}px`);
    modal.classList.toggle('chat-compact', height < 530);
    if (pinned) pane.scrollTop = pane.scrollHeight;
  }
  window.chatLayout = room => {
    active = room;
    modal.classList.toggle('personal-chat', !!room);
    modal.classList.remove('chat-compact');
    for (const id of ['chatImageBtn','chatVoiceBtn']) {
      const el = document.getElementById(id);
      if (el) el.hidden = !room;
    }
    resize();
  };
  new MutationObserver(records => {
    if (!active) return;
    for (const record of records) {
      if (record.nextSibling || record.addedNodes.length > 2) continue;
      for (const row of record.addedNodes) {
        if (row.matches?.('.chat-msg-row')) row.classList.add('chat-arrival');
      }
    }
  }).observe(list,{childList:true});
  viewport?.addEventListener('resize',resize);
  viewport?.addEventListener('scroll',resize);
  window.addEventListener('resize',resize);
  window.chatLayout(window.personalChat?.room);
})();