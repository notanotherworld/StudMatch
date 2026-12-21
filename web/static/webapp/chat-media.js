(() => {
  'use strict';
  const input = document.getElementById('chatImageInput');
  const photo = document.getElementById('chatImageBtn');
  const voice = document.getElementById('chatVoiceBtn');
  if (!input || !photo || !voice) return;
  const style = document.createElement('style');
  style.textContent = `
    .chat-media-control[hidden]{display:none!important}
    .chat-media-control{flex:0 0 32px;width:32px;height:40px;padding:4px;background:none;border:0;color:inherit}
    .chat-media-control svg{width:22px;height:22px}
    .cm-dialog{border:0;border-radius:20px;padding:16px;width:min(86vw,410px);box-sizing:border-box;background:var(--tg-theme-bg-color,#202333);color:var(--tg-theme-text-color,#fff);text-align:center}
    .cm-dialog::backdrop{background:#0009}
    .cm-dialog button,.cm-load{border:0;padding:10px 12px;border-radius:14px;background:#8883;color:inherit;font:inherit;cursor:pointer}
    .cm-dialog button:last-child{background:#5052cf;color:white;margin:6px}
    .cm-dialog img,.cm-dialog audio{display:block;width:100%;max-height:58vh;object-fit:contain;border-radius:12px}
    .cm-inline{display:block;width:min(52vw,260px);max-width:100%;border-radius:12px}
    img.cm-inline{cursor:zoom-in;max-height:310px;object-fit:contain}
  `;
  document.head.append(style);
  const dialog = document.createElement('dialog');
  dialog.className = 'cm-dialog';
  document.body.append(dialog);
  let room, picker, draft;
  const urls = new Set();
  const active = r => r && r === room && window.personalChat.room === r;
  const current = d => d === draft && active(d.room);
  function button(label, click) {
    const b = document.createElement('button');
    b.type = 'button'; b.textContent = label; b.onclick = click;
    return b;
  }
  function stop(d) {
    clearTimeout(d.timer);
    if (d.recorder?.state === 'recording') d.recorder.stop();
    d.stream?.getTracks().forEach(t => t.stop());
  }
  function close() {
    const d = draft;
    draft = null;
    if (d) {
      stop(d);
      if (d.url) URL.revokeObjectURL(d.url);
    }
    dialog.close(); dialog.replaceChildren();
  }
  dialog.oncancel = e => { e.preventDefault(); close(); };
  function begin(r, label) {
    close();
    const status = document.createElement('p');
    status.setAttribute('role', 'status'); status.textContent = label;
    dialog.append(status, button('Отмена', close));
    dialog.showModal();
    draft = {room:r, status};
    return draft;
  }
  function preview(d, file, audio) {
    if (!current(d)) return;
    if (!file.size || file.size > 8388608) {
      d.status.textContent = 'Нужен непустой файл до 8 МБ'; return;
    }
    const media = document.createElement(audio ? 'audio' : 'img');
    if (audio) media.controls = true; else media.alt = 'Выбранное фото';
    media.src = d.url = URL.createObjectURL(file);
    dialog.prepend(media);
    d.status.textContent = audio ? 'Голосовое сообщение' : 'Фото';
    const form = new FormData();
    form.append('file', file, audio ? 'voice' : 'photo');
    form.append('client_message_id', crypto.randomUUID());
    const send = button('Отправить', async () => {
      if (!current(d) || send.disabled) return;
      send.disabled = true; d.status.textContent = 'Отправляем…';
      try {
        const result = await window.personalChat.api(d.room.url + '/media', {method:'POST', body:form});
        if (!current(d)) return;
        if (result?.status === 'ok' && result.message) {
          close(); window.personalChat.receive(result.message); return;
        }
        d.status.textContent = typeof result?.detail === 'string' ? result.detail : 'Не удалось отправить';
      } catch { d.status.textContent = 'Проверьте подключение'; }
      send.textContent = 'Повторить'; send.disabled = false;
    });
    dialog.append(send);
  }
  photo.onclick = () => { if (active(room)) { picker = room; input.click(); } };
  input.onchange = () => {
    const file = input.files[0]; input.value = '';
    if (file && active(picker)) preview(begin(picker, 'Фото'), file, false);
    picker = null;
  };
  voice.onclick = async () => {
    if (!active(room)) return;
    const d = begin(room, 'Запрашиваем доступ к микрофону…');
    try {
      const mimeType = ['audio/webm;codecs=opus','audio/ogg;codecs=opus','audio/mp4'].find(m => MediaRecorder.isTypeSupported(m));
      if (!mimeType) throw new Error();
      d.stream = await navigator.mediaDevices.getUserMedia({audio:true});
      if (!current(d)) return stop(d);
      const rec = d.recorder = new MediaRecorder(d.stream, {mimeType});
      const chunks = [];
      const finish = button('Остановить', () => stop(d));
      rec.ondataavailable = e => { if (e.data.size) chunks.push(e.data); };
      rec.onerror = () => {
        rec.onstop = null; stop(d); finish.remove(); d.status.textContent = 'Ошибка записи';
      };
      rec.onstop = () => {
        stop(d); finish.remove();
        if (current(d)) preview(d, new Blob(chunks, {type:mimeType.split(';')[0]}), true);
      };
      rec.start();
      d.status.textContent = 'Идёт запись · до 2 минут'; dialog.append(finish);
      d.timer = setTimeout(() => stop(d), 120000);
    } catch {
      stop(d); d.status.textContent = 'Запись недоступна. Проверьте разрешение на микрофон.';
    }
  };
  function render(msg, el) {
    const r = room;
    const audio = msg.msg_type === 'voice';
    if (!active(r) || (!audio && msg.msg_type !== 'photo') || !msg.media_type || msg.deleted_at || msg.is_deleted) return;
    const box = el.querySelector('.chat-bubble-text');
    if (!box || box.querySelector('.cm-load,.cm-inline')) return;
    const load = button(audio ? '▶ Голосовое сообщение' : 'Открыть фото', async e => {
      e.stopPropagation();
      if (!active(r)) return;
      load.disabled = true; load.textContent = 'Загрузка…';
      try {
        const data = await window.personalChat.api(r.url + '/media/' + encodeURIComponent(msg.id));
        if (!active(r) || !load.isConnected) return;
        if (!data?.data || data.media_type !== msg.media_type) throw new Error();
        const bytes = Uint8Array.from(atob(data.data), c => c.charCodeAt(0));
        const media = document.createElement(audio ? 'audio' : 'img');
        media.className = 'cm-inline';
        media.src = URL.createObjectURL(new Blob([bytes], {type:data.media_type}));
        urls.add(media.src);
        if (audio) { media.controls = true; media.play().catch(() => {}); }
        else {
          media.alt = 'Фото';
          media.onclick = event => {
            event.stopPropagation();
            if (active(r)) { begin(r, 'Фото'); dialog.prepend(media.cloneNode()); }
          };
        }
        load.replaceWith(media);
      } catch { load.disabled = false; load.textContent = 'Повторить загрузку'; }
    });
    load.className = 'cm-load'; box.replaceChildren(load);
  }
  function switchRoom(next) {
    close(); picker = null; room = next;
    document.querySelectorAll('audio.cm-inline').forEach(el => el.pause());
    urls.forEach(url => URL.revokeObjectURL(url)); urls.clear();
    photo.hidden = voice.hidden = !next;
  }
  window.addEventListener('pagehide', close);
  window.chatMedia = {render, switchRoom};
})();
