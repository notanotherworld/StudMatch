(() => {
  'use strict';
  const steps = ['welcome', 'goals', 'swipe', 'match', 'signup'];
  const choices = {
    dating: 'Знакомиться и ходить на свидания',
    career: 'Найти стажировку или работу',
    projects: 'Собрать команду для проекта',
    browse: 'Пока просто посмотреть',
  };

  function render(root, state, send) {
    const step = steps.includes(state.step) ? state.step : 'welcome';
    const panel = document.createElement('section');
    panel.className = 'ai-panel';
    panel.dataset.step = step;
    panel.setAttribute('aria-labelledby', 'ai-title');
    function add(parent, tag, cls, text) {
      const el = document.createElement(tag);
      el.className = cls;
      if (text) el.textContent = text;
      parent.append(el);
      return el;
    }
    function button(parent, cls, label, action) {
      const b = add(parent, 'button', cls, label);
      b.type = 'button';
      b.onclick = () => { if (!busy) action(); };
      return b;
    }
    function mascot(parent) {
      const img = add(parent, 'img', 'ai-mascot');
      img.alt = 'Маскот StudMatch';
      img.draggable = false;
      img.src = '/static/webapp/assets/mascot_hero_3d.jpg';
    }
    let busy = false;
    async function submit(...args) {
      if (busy || !root.contains(panel)) return;
      busy = true;
      panel.setAttribute('aria-busy', 'true');
      error.textContent = '';
      try {
        if(await send(...args)===false)error.textContent='Не удалось продолжить. Попробуй ещё раз.';
      } catch {
        error.textContent = 'Не удалось продолжить. Попробуй ещё раз.';
      } finally {
        busy = false;
        panel.removeAttribute('aria-busy');
      }
    }
    const bar = add(panel, 'div', 'ai-bar');
    add(bar, 'strong', '', `Академия · ${steps.indexOf(step) + 1} из ${steps.length}`);
    button(bar, 'ai-link', 'Пропустить', () => submit('skip')).id = 'onboardingSkipBtn';
    const track = add(panel, 'div', 'ai-track');
    track.setAttribute('aria-hidden', 'true');
    steps.forEach((s, i) => add(track, 'span', i <= steps.indexOf(step) ? 'ai-filled' : ''));
    const body = add(panel, 'div', 'ai-body');
    const foot = add(panel, 'div', 'ai-foot');
    const error = add(foot, 'div', 'ai-error');
    error.setAttribute('role', 'alert');
    const primary = (label, action) => button(foot, 'ai-primary', label, action);
    function intro(title, text) {
      const h = add(body, 'h2', 'ai-title', title);
      h.id = 'ai-title';
      h.tabIndex = -1;
      add(body, 'p', 'ai-copy', text);
    }

    if (step === 'welcome') {
      mascot(body);
      intro('Привет! Это StudMatch', 'Здесь студенты знакомятся, ищут стажировки и собирают команды. Давай попробуем на примере?');
      add(body,'p','ai-copy',state.replay?'Повторный обзор без новых начислений.':'По 5 зачётов за урок после регистрации. За все 10 уроков — 10 дней Premium.');
      primary('Начать знакомство', () => submit('next'));
      button(foot, 'ai-link', state.complete ? 'Вернуться в приложение' : 'Сразу к регистрации', () => submit('direct')).id = 'onboardingCloseBtn';
    } else if (step === 'goals') {
      intro('Что тебе интересно?', 'Можно выбрать несколько вариантов.');
      const selected = new Set(Object.keys(choices).filter(key => state.goals?.includes(key)));
      if (selected.size > 1) selected.delete('browse');
      const next = primary('Продолжить', () => submit('goals', [...selected]));
      const list = add(body, 'div', 'ai-list');
      function sync() {
        next.disabled = !selected.size;
        for (const b of list.children) b.setAttribute('aria-pressed', String(selected.has(b.dataset.goal)));
      }
      for (const [key, label] of Object.entries(choices)) {
        button(list, 'ai-option', label, () => {
          if (selected.has(key)) selected.delete(key);
          else {
            if (key === 'browse') selected.clear();
            selected.delete('browse');
            selected.add(key);
          }
          sync();
        }).dataset.goal = key;
      }
      sync();
    } else if (step === 'swipe') {
      intro('Попробуй свайп', 'Вправо — лайк, влево — следующая анкета. Это тренировка, лайк никто не получит.');
      const card = add(body, 'div', 'ai-card');
      mascot(card);
      add(card, 'strong', '', 'Маскот StudMatch · Демо');
      const hint = add(body, 'div', 'ai-hint');
      hint.setAttribute('role', 'status');
      let drag = null;
      function decide(like) {
        if (busy) return;
        drag = null;
        card.style.transform = '';
        hint.textContent = like ? 'Учебный лайк!' : 'Так пропускают анкету. Теперь попробуй лайк.';
        if (like) submit('swipe');
      }
      card.onpointerdown = e => {
        if (!e.isPrimary || e.button !== 0 || busy) return;
        card.setPointerCapture(e.pointerId);
        drag = { id: e.pointerId, x: e.clientX };
      };
      card.onpointermove = e => {
        if (drag?.id !== e.pointerId) return;
        const dx = e.clientX - drag.x;
        card.style.transform = `translateX(${dx}px) rotate(${dx / 12}deg)`;
      };
      card.onpointerup = e => {
        if (drag?.id !== e.pointerId) return;
        const dx = e.clientX - drag.x;
        if (Math.abs(dx) >= 48) decide(dx > 0);
      };
      card.onlostpointercapture = () => { drag = null; card.style.transform = ''; };
      primary('Лайкнуть вправо →', () => decide(true));
      button(foot, 'ai-link', '← Смахнуть влево', () => decide(false));
    } else if (step === 'match') {
      const pair = add(body, 'div', 'ai-pair');
      add(pair, 'strong', '', 'Ты');
      mascot(pair);
      intro('Это мэтч!', 'В нашем примере лайк взаимный. Когда вы понравитесь друг другу, можно будет начать разговор.');
      button(body, 'ai-option', 'Показать пример диалога', () => {
        demo.hidden = !demo.hidden;
        toggle.setAttribute('aria-expanded', String(!demo.hidden));
        toggle.textContent = demo.hidden ? 'Показать пример диалога' : 'Скрыть пример';
      });
      const toggle = body.lastElementChild;
      toggle.setAttribute('aria-expanded', 'false');
      const demo = add(body, 'div', 'ai-demo');
      demo.hidden = true;
      add(demo, 'p', '', 'Привет! Ты тоже идёшь на хакатон?');
      add(demo, 'p', '', 'Да! Как раз ищу команду. А ты?');
      primary('Дальше', () => submit('next'));
    } else {
      mascot(body);
      intro('Создай свою анкету', 'Расскажи о себе и своих интересах, чтобы другим было проще начать разговор.');
      add(body, 'strong', 'ai-reward', 'После регистрации — по 5 зачётов за каждый пройденный урок.');
      add(body, 'p', 'ai-copy', 'Пройди все 10 уроков в Академии и получи 10 дней Premium.');
      primary('Зарегистрироваться', () => submit('signup'));
    }
    if (state.earned > 0) {
      const delta = state.awarded > 0 ? ` (+${state.awarded})` : '';
      add(body, 'div', 'ai-total', `Зачёты за уроки: ${state.earned}${delta}`);
    }
    panel.setAttribute('role', 'dialog');
    panel.setAttribute('aria-modal', 'true');
    panel.onkeydown = event => {
      event.stopPropagation();
      if (event.key === 'Escape') {
        event.preventDefault();
        if (!event.repeat) submit('skip');
      }
      if (event.key !== 'Tab') return;
      const controls = panel.querySelectorAll('button:enabled');
      const first = controls[0], last = controls[controls.length - 1];
      if (event.target === (event.shiftKey ? first : last)) {
        event.preventDefault();
        (event.shiftKey ? last : first).focus();
      }
    };
    root.replaceChildren(panel);
    root.scrollTop = 0;
    panel.querySelector('h2').focus({ preventScroll: true });
  }
  window.academyIntro = { render };
})();
