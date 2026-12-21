// Only explicitly listed, editable content. Never serialize a whole form.
(() => {
  const prefix = 'sm:forms:1:';
  const fields = {
    signup: 'signupYear signupMajor',
    career: 'careerInputGoal careerInputSkills careerInputFormat',
    project: `projectInputTitle projectInputPitch projectInputDesc projectInputStage
      projectInputConditions projectInputRoles`,
    profile: `editDatingYear editDatingMajor editDatingGoal editDatingCustomInterests
      editCareerGoal editCareerSkills editCareerFormat editProjectRole editProjectSkills
      editProjectBio editProjectRoles editProjectExperience editProjectCategories
      editProjectHours editProjectConditions editProjectFormat`,
  };
  const active = new Map();

  function reset() {
    for (const draft of active.values()) draft.stop();
    active.clear();
    try {
      for (const key of Object.keys(sessionStorage)) {
        if (key.startsWith(prefix)) sessionStorage.removeItem(key);
      }
    } catch { /* Storage may be disabled in the host webview. */ }
  }

  async function open(kind, root, owner, record = 'new') {
    active.get(kind)?.stop();
    active.delete(kind);
    const uid = owner();
    if (!uid || !record || !window.crypto?.subtle) return;
    const controller = new AbortController();
    const notice = document.createElement('aside');
    const draft = {stop() { controller.abort(); notice.remove(); }};
    active.set(kind, draft);
    const current = () => !controller.signal.aborted && uid === owner();
    const controls = fields[kind].split(/\s+/).map(id => root.querySelector('#' + id)).filter(Boolean);
    if (kind === 'project') {
      for (const name of ['category', 'skills', 'openings', 'experience', 'format', 'hours',
                          'start_date', 'end_date', 'deadline', 'team_size', 'recruitment']) {
        const field = root.querySelector(`[data-project-field="${name}"]`);
        if (field) controls.push(field);
      }
    }
    const fieldKey = el => el.id || el.dataset.projectField;
    const base = new Map(controls.map(el => [el, el.value]));
    try {
      const bytes = new TextEncoder().encode(JSON.stringify([String(uid), kind, String(record)]));
      const hash = await crypto.subtle.digest('SHA-256', bytes);
      if (!current()) return;
      const key = prefix + btoa(String.fromCharCode(...new Uint8Array(hash)));
      const clear = () => {
        notice.remove();
        try { sessionStorage.removeItem(key); } catch {}
      };
      draft.clear = clear;
      const save = () => {
        if (!current()) return;
        notice.remove();
        const changes = {};
        for (const el of controls) {
          if (el.value !== base.get(el)) changes[fieldKey(el)] = [base.get(el), el.value];
        }
        if (!Object.keys(changes).length) return clear();
        try { sessionStorage.setItem(key, JSON.stringify(changes)); } catch { clear(); }
      };
      for (const type of ['input', 'change']) {
        root.addEventListener(type, event => {
          if (base.has(event.target)) save();
        }, {signal: controller.signal});
      }
      if (controls.some(el => el.value !== base.get(el))) return save();
      const raw = sessionStorage.getItem(key);
      if (!raw) return;
      let saved;
      try { saved = JSON.parse(raw); } catch { return clear(); }
      const valid = controls.filter(el => {
        const pair = saved?.[fieldKey(el)];
        return Array.isArray(pair) && pair[0] === base.get(el) && typeof pair[1] === 'string'
          && (el.maxLength == null || el.maxLength < 0 || pair[1].length <= el.maxLength)
          && (!el.options || Array.from(el.options).some(option => option.value === pair[1]));
      });
      if (!valid.length) return clear();
      notice.className = 'filter-group';
      notice.setAttribute('role', 'status');
      notice.textContent = 'В этой вкладке остался черновик. Восстановить текст и выбранные параметры?';
      const actions = document.createElement('div');
      actions.style.cssText = 'display:flex;gap:8px;flex-wrap:wrap;margin:8px 0';
      function button(label, action) {
        const btn = document.createElement('button');
        btn.type = 'button';
        btn.className = 'filter-input';
        btn.style.cssText = 'width:auto;min-height:44px;cursor:pointer';
        btn.textContent = label;
        btn.onclick = () => { if (current()) action(); };
        actions.append(btn);
      }
      button('Восстановить', () => {
        for (const el of valid) {
          if (el.value !== base.get(el)) continue;
          el.value = saved[fieldKey(el)][1];
          if (el.dataset.projectField) el.closest('details').open = true;
        }
        valid[0].dispatchEvent(new Event('input', {bubbles:true}));
      });
      button('Удалить черновик', clear);
      notice.append(actions);
      const container = root.querySelector('.modal-body') || root;
      container.prepend(notice);
      container.scrollTop = 0;
    } catch { /* Drafts must never block editing. */ }
  }

  window.formDrafts = {open, reset, onSuccess: kind => active.get(kind)?.clear};
})();
