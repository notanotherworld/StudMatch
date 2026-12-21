(() => {
  'use strict';
  const card = '#screen-explore .swipe-card:last-child, #cardDeck .swipe-card:last-child';
  const deck = '#deckEmpty, #vacancyDeckEmpty, #cardDeck, #projectsFeedList, #screen-explore';
  const lessons = {
    tour_modes: ['Режимы поиска', '.header-mode-toggle', 'Режим можно сменить в любой момент.'],
    tour_card: ['Что искать в карточке', card, 'В ленте открывай карточки и сравнивай детали.'],
    tour_actions: ['Пропуск или лайк?', '.swipe-card:last-child .card-actions-row', 'В знакомствах смахни анкету влево, чтобы пропустить, или вправо, чтобы поставить лайк.'],
    tour_filters: ['Как сузить поиск', '#openFiltersBtn, #vacToggleFiltersBtn, #careerFilterBtn, #changeFiltersDeckBtn', 'Начни с одного фильтра. Если вариантов мало, убери ограничение.'],
    tour_nav: ['Куда дальше', '.floating-nav:not(.hr-floating-nav)', '«Лента» вернёт к поиску. В «Симпатиях» ищи лайки, в «Мэтчах» — взаимные симпатии, в «Профиле» — свою анкету.']
  };
  const tips = {
    dating: ['Знакомства', 'Общие интересы подскажут, с чего начать разговор.'],
    career: ['Карьера', 'В вакансии сравни требования со своими навыками.'],
    projects: ['Проекты', 'Проверь, кого ищет команда и чем ты можешь помочь.'],
    browse: ['Обзор', 'Для начала просто посмотри, что есть в ленте.']
  };
  let dispose;
  function close() {
    dispose?.();
    dispose = null;
  }
  function render(state, send) {
    close();
    const step = state.step;
    if (!Object.hasOwn(lessons, step)) return;
    const [title, selector, text] = lessons[step];
    const goals = (state.goals || []).filter(g => Object.hasOwn(tips, g));
    const focus = goals.filter(g => g !== 'browse');
    const index = Object.keys(lessons).indexOf(step) + 1;
    const dialog = document.createElement('dialog');
    dialog.className = 'academy-tour';
    dialog.setAttribute('aria-labelledby', 'tour-heading');
    dialog.setAttribute('aria-describedby', 'tour-copy tour-note');
    dialog.innerHTML = `<div class="tour-ring" aria-hidden="true"></div>
      <section class="tour-panel">
        <div class="tour-meta"><span>Подсказка ${index} из 5</span><span class="tour-score"></span></div>
        <progress value="${index}" max="5" aria-label="Ход обучения"></progress>
        <h2 id="tour-heading"></h2><p id="tour-copy"></p>
        <p id="tour-note">Только показ: без действий и списаний. Продолжить можно в профиле → Академия.</p>
        <div class="tour-controls"><button type="button">Позже</button><button type="button" autofocus>${index === 5 ? 'Завершить' : 'Далее'}</button></div>
      </section>`;
    const find = s => dialog.querySelector(s);
    const ring = find('.tour-ring'), panel = find('.tour-panel');
    find('#tour-heading').textContent = title;
    const delta = Number(state.awarded) || 0;
    find('.tour-score').textContent = `Зачёты: ${Number(state.earned) || 0}${delta > 0 ? ` (+${delta})` : ''}`;
    const visible = s => [...document.querySelectorAll(s)].find(el => {
      const r = el.getBoundingClientRect();
      return r.width && r.height && getComputedStyle(el).visibility === 'visible';
    });
    const target = visible(selector);
    const isDeck = step === 'tour_card' || step === 'tour_actions';
    const anchor = target || (isDeck ? visible(deck) : null);
    let copy = text;
    if (step === 'tour_modes') copy += focus.length ? ` Твой выбор: ${focus.map(g => tips[g][0]).join(', ')}.` : ' Попробуй знакомства, карьеру или проекты.';
    if (step === 'tour_card') copy = tips[focus[0] || 'browse'][1];
    if (isDeck && !target) copy = `Когда появятся карточки: ${copy.charAt(0).toLowerCase()}${copy.slice(1)}`;
    find('#tour-copy').textContent = copy;
    anchor?.scrollIntoView({block: 'nearest', inline: 'nearest', behavior: 'instant'});
    document.body.append(dialog);
    const stop = e => e.stopPropagation();
    for (const type of ['click', 'pointerdown', 'pointerup', 'touchstart', 'touchmove', 'touchend', 'keyup']) dialog.addEventListener(type, stop);
    const pause = () => send('skip');
    find('button').onclick = pause;
    find('button[autofocus]').onclick = () => send('next');
    dialog.oncancel = e => { e.preventDefault(); pause(); };
    // Block the app's document-level swipe shortcuts, retaining native Tab and button activation.
    const keyboard = e => {
      e.stopPropagation();
      if (e.key === 'Escape') { e.preventDefault(); if (!e.repeat) pause(); }
    };
    window.addEventListener('keydown', keyboard, true);
    dialog.showModal();
    // On short screens focusing the last action scrolls past the explanation.
    if (panel.scrollHeight > panel.clientHeight) {
      panel.tabIndex = 0;
      panel.focus({preventScroll: true});
      panel.scrollTop = 0;
    }
    function position() {
      const bounds = dialog.getBoundingClientRect();
      const r = anchor?.getBoundingClientRect();
      const margin = parseFloat(getComputedStyle(dialog).paddingTop);
      const bottom = bounds.height - parseFloat(getComputedStyle(dialog).paddingBottom);
      const y = r ? r.top - bounds.top : 0;
      const above = r && y + r.height / 2 > (bottom + margin) / 2;
      const panelTop = above ? margin : bottom - panel.offsetHeight;
      panel.style.top = `${panelTop}px`;
      const top = Math.max(above ? panelTop + panel.offsetHeight + 12 : 4, y - 4);
      const end = Math.min(above ? bounds.height - 4 : panelTop - 12, y + (r?.height || 0) + 4);
      const left = Math.max(4, (r?.left || 0) - bounds.left - 4);
      const right = Math.min(bounds.width - 4, (r?.right || 0) - bounds.left + 4);
      ring.hidden = !r?.width || end <= top || right <= left;
      if (!ring.hidden) Object.assign(ring.style, {top: `${top}px`, left: `${left}px`, width: `${right-left}px`, height: `${end-top}px`});
    }
    const observer = new ResizeObserver(position);
    for (const el of [panel, dialog, anchor]) if (el) observer.observe(el);
    window.addEventListener('scroll', position, true);
    window.addEventListener('resize', position);
    dispose = () => {
      observer.disconnect();
      window.removeEventListener('scroll', position, true);
      window.removeEventListener('resize', position);
      window.removeEventListener('keydown', keyboard, true);
      dialog.close();
      dialog.remove();
    };
    position();
  }
  window.academyTour = {render, close};
})();
