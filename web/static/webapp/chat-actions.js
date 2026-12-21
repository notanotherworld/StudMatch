(() => {
  'use strict';
  const style = document.createElement('style');
  style.textContent = `
    .ca-btn{color:inherit;background:transparent;border:0;cursor:pointer;font:inherit;padding:5px 8px;min-height:30px;border-radius:12px}
    .ca-btn:hover,.ca-btn:focus-visible,.ca-btn[aria-pressed=true]{background:#9087ed35}
    .ca-quote{border-left:3px solid currentColor;padding:5px 8px;margin:2px 0 6px;font-size:13px;opacity:.82;overflow-wrap:anywhere;white-space:pre-wrap}
    .ca-draft{display:flex;align-items:center;justify-content:space-between;margin:0 12px;min-width:0}
    .ca-draft span{white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
    .ca-menu{color:var(--text-primary,#262535);background:var(--bg-main,#fff);border:0;border-radius:20px;padding:16px;width:min(320px,86vw);box-sizing:border-box}
    .ca-menu::backdrop{background:#12102880}
    .ca-menu .ca-btn{min-height:42px;width:100%;font-size:16px}
    .ca-menu section{display:flex}.ca-menu section button{min-width:0;padding:2px}
    .ca-menu textarea{box-sizing:border-box;background:transparent;color:inherit;width:100%;padding:10px;border-radius:10px;font:inherit}
    .ca-menu [role=alert]{color:#e24d62}.ca-note{font-size:11px;opacity:.8}
  `;
  document.head.append(style);
  const input = () => document.getElementById('chatInputText');
  const rows = new Map();
  let room, reply, menu, draftBar;
  function button(label, action) {
    const b = document.createElement('button');
    b.className = 'ca-btn';
    b.type = 'button';
    b.textContent = label;
    b.onclick = action;
    return b;
  }
  function selectReply(msg) {
    draftBar?.remove();
    reply = msg;
    if (!msg) return;
    draftBar = document.createElement('div');
    draftBar.className = 'ca-quote ca-draft';
    const title = document.createElement('span');
    title.textContent = 'Ответ: ' + msg.text.slice(0, 100);
    draftBar.append(title, button('Отменить', () => selectReply(null)));
    document.getElementById('chatInputBar').before(draftBar);
  }
  function store(value) {
    if (!room) return;
    const key = 'chat:draft:' + room.key;
    try {
      if (value) localStorage.setItem(key, value);
      else localStorage.removeItem(key);
    } catch { /* Embedded browsers can disable storage. */ }
  }
  document.addEventListener('input', e => {
    if (room && e.target === input()) store(e.target.value);
  });
  function switchRoom(next) {
    menu?.close();
    rows.clear();
    selectReply(null);
    const field = input();
    if (room && field) field.value = '';
    room = next;
    if (!room || !field || field.value) return;
    try { field.value = localStorage.getItem('chat:draft:' + room.key) || ''; } catch { return; }
    if (field.value) field.dispatchEvent(new Event('input', {bubbles:true}));
  }
  function show(msg) {
    const current = room;
    const dialog = menu = document.createElement('dialog');
    dialog.className = 'ca-menu';
    dialog.dataset.id = msg.id;
    dialog.setAttribute('aria-label', 'Действия с сообщением');
    dialog.onclose = () => dialog.remove();
    const error = document.createElement('div');
    error.setAttribute('role','alert');
    const cancel = button('Отмена', () => dialog.close());
    async function send(method, body, suffix = '') {
      if (dialog.dataset.busy || current !== window.personalChat.room) return;
      dialog.dataset.busy = '1';
      try {
        const res = await window.personalChat.api(`${current.url}/${msg.id}${suffix}`, {
          method, body: JSON.stringify(body)
        });
        if (current !== room) return;
        if (res?.status === 'ok') {
          dialog.close();
          event(res);
        } else error.textContent = typeof res?.detail === 'string' ? res.detail : 'Действие недоступно';
      } catch { error.textContent = 'Ошибка сети. Попробуйте ещё раз.'; }
      finally { delete dialog.dataset.busy; }
    }
    const reactions = document.createElement('section');
    for (const emoji of ['👍','❤️','😂','🔥','😢','👏']) {
      const active = msg.reactions?.[window.personalChat.uid] === emoji;
      const b = button(emoji, () => send('PUT', {emoji: active ? null : emoji}, '/reaction'));
      b.setAttribute('aria-pressed', String(active));
      reactions.append(b);
    }
    dialog.append(reactions, button('Ответить', () => {
      dialog.close();
      selectReply(msg);
      input().focus();
    }), button('Копировать', async () => {
      try { await navigator.clipboard.writeText(msg.text); dialog.close(); }
      catch {
        const field = document.createElement('textarea');
        field.value = msg.text;
        field.readOnly = true;
        error.textContent = 'Скопируйте выделенный текст';
        dialog.replaceChildren(error, field, cancel);
        field.select();
      }
    }));
    if (msg.is_mine) {
      dialog.append(button('Изменить', () => {
        const field = document.createElement('textarea');
        field.maxLength = 2000;
        field.rows = 5;
        field.value = msg.text;
        field.setAttribute('aria-label', 'Текст сообщения');
        dialog.replaceChildren(field, error, button('Сохранить', () => {
          if (field.value.trim()) send('PATCH', {text: field.value.trim()});
          else error.textContent = 'Введите сообщение';
        }), cancel);
        field.focus();
      }), button('Удалить', () => {
        dialog.replaceChildren('Удалить сообщение у обоих участников?', error,
          button('Удалить у обоих', () => send('DELETE')), cancel);
      }));
    }
    dialog.append(error, cancel);
    document.body.append(dialog);
    dialog.showModal();
  }
  function render(msg, el) {
    if (!el || !msg.id || (msg.msg_type && msg.msg_type !== 'text')) return;
    const text = el.querySelector('.chat-bubble-text');
    const footer = el.querySelector('.chat-bubble-footer');
    if (!text || !footer) return;
    rows.set(msg.id, {msg, el});
    el.querySelectorAll('.ca-quote,.ca-note,.ca-btn').forEach(node => node.remove());
    if (msg.deleted_at) {
      text.textContent = 'Сообщение удалено';
      return;
    }
    if (msg.reply) {
      const quote = document.createElement('div');
      quote.className = 'ca-quote';
      quote.textContent = msg.reply.text;
      text.before(quote);
    }
    const note = document.createElement('span');
    note.className = 'ca-note';
    note.textContent = [Object.values(msg.reactions || {}).join(' '), msg.edited_at ? 'изменено' : ''].join(' ').trim();
    const more = button('•••', () => show(msg));
    more.setAttribute('aria-label','Действия');
    footer.prepend(more, note);
  }
  function event(data) {
    if (data?.type !== 'message_changed') return false;
    if (!room || (data.match_id && !room.url.endsWith('/' + data.match_id + '/messages'))) return true;
    const id = data.message_id;
    const fields = data.fields;
    if (!fields) { window.personalChat.refresh(); return true; }
    const row = rows.get(id);
    if (row?.msg.deleted_at) return true;
    if (row) {
      Object.assign(row.msg, fields);
      if (fields.text) row.el.querySelector('.chat-bubble-text').textContent = fields.text;
      render(row.msg, row.el);
      if (reply?.id === id) selectReply(fields.deleted_at ? null : row.msg);
    }
    if (fields.deleted_at && menu?.dataset.id === id) menu.close();
    if (fields.text) for (const {msg, el} of rows.values()) {
      if (msg.reply_to_id === id && !msg.deleted_at) {
        msg.reply = {text:fields.text.slice(0,140)};
        render(msg, el);
      }
    }
    return true;
  }
  window.chatActions = {render, event, switchRoom,
    payload: () => reply ? {reply_to_id: reply.id} : {},
    sent() { store(''); selectReply(null); }
  };
})();
