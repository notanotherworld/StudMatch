/**
 * StudMatch Telegram Mini App (TWA / WebApp) Core Client
 * Touch-driven swipe engine, multi-photo carousel, candidate details sheet,
 * search filters, superlike with compliment, reports, match profile viewer,
 * Figma components integration, and hidden Superadmin Hub (God Mode, analytics, user management, reports moderation).
 */

(function () {
  // Only fixed interface assets; messages, account names and gift artwork stay untouched.
  const campusIcons = new Map();
  function uiIcon(name) {
    if (!campusIcons.has(name)) {
      const image = new Image();
      image.className = "sm-icon";
      image.alt = name === "verified" ? "Вуз подтверждён" : "";
      image.src = `/static/webapp/icons/${name}.svg`;
      campusIcons.set(name, image);
    }
    return campusIcons.get(name).cloneNode();
  }

  // Only for UI labels. Never process profile text, chat messages or gift codes.
  const uiSymbols = Object.freeze({
    "➕": "add", "✕": "close", "❌": "close", "✅": "ok",
    "✓": "ok", "✔": "ok", "▶": "play", "⏸": "pause",
    "🚫": "ban", "🕒": "time", "🔄": "refresh", "⌫": "erase",
    "▴": "up", "▾": "down", "✏": "edit", "✍": "edit",
    "💾": "save", "🗑": "delete", "📤": "upload", "📄": "file",
    "📋": "tasks", "📝": "note", "📜": "scroll", "📚": "books",
    "💻": "laptop", "📊": "analytics", "📈": "growth", "🏢": "company",
    "👔": "hr", "💡": "idea", "🎯": "target", "⚖": "law",
    "🎨": "design", "🩺": "med", "🛠": "tools", "🔒": "lock",
    "🔓": "unlock", "🔑": "key", "🔐": "secure", "🛡": "shield",
    "👁": "eye", "🤫": "hidden", "⚙": "settings", "☀": "sun",
    "🌙": "moon", "🌓": "theme", "🚪": "exit", "🔔": "bell",
    "🔕": "mute", "🍪": "cookie", "🔞": "adult", "✉": "mail",
    "📩": "inbox", "💌": "loveletter", "📬": "mailbox", "✈": "send",
    "📞": "call", "📱": "phone", "🎧": "support", "🔗": "link",
    "📎": "attach", "📂": "folder", "🖼": "photo", "📸": "camera",
    "⌨": "keyboard", "📢": "broadcast", "🚩": "flag", "💎": "premium",
    "👑": "crown", "⭐": "star", "★": "star", "✨": "sparkles",
    "⚡": "bolt", "💰": "credits", "💳": "payment", "🏷": "tag",
    "🛍": "bag", "🏪": "store", "🎒": "backpack", "🎟": "ticket",
    "🥇": "gold", "🥈": "silver", "🥉": "bronze", "🆕": "new",
    "👥": "people", "👩": "woman", "👨": "man", "👫": "pair",
    "🫂": "hug", "🤝": "handshake", "👍": "thumb", "💔": "broken",
    "👀": "views", "🤬": "angry", "😕": "sad", "🎭": "masks",
    "🤖": "robot", "☕": "coffee", "🎂": "birthday", "🎉": "party",
    "⏱": "timer", "⏳": "wait", "❓": "help", "⚠": "warning",
    "🚨": "siren", "🐛": "bug", "🌱": "sprout", "🌐": "globe",
    "🧊": "ice", "🩹": "heal", "🌌": "night", "📍": "location",
    "📌": "pin", "🎲": "dice", "🎡": "wheel", "🟢": "online",
    "🟡": "idle", "🔵": "info", "⚫": "offline", "⚪": "unset",
    "🔥": "streak", "❤": "likes", "💼": "career", "🎓": "faculty",
    "🚀": "projects", "🏆": "rating", "💬": "chat", "🔍": "search",
    "👤": "profile", "🏛": "university"
  });
  const symbolPattern = /[➕✕❌✅✓✔▶⏸🚫🕒🔄⌫▴▾✏✍💾🗑📤📄📋📝📜📚💻📊📈🏢👔💡🎯⚖🎨🩺🛠🔒🔓🔑🔐🛡👁🤫⚙☀🌙🌓🚪🔔🔕🍪🔞✉📩💌📬✈📞📱🎧🔗📎📂🖼📸⌨📢🚩💎👑⭐★✨⚡💰💳🏷🛍🏪🎒🎟🥇🥈🥉🆕👥👩👨👫🫂🤝👍💔👀🤬😕🎭🤖☕🎂🎉⏱⏳❓⚠🚨🐛🌱🌐🧊🩹🌌📍📌🎲🎡🟢🟡🔵⚫⚪🔥❤💼🎓🚀🏆💬🔍👤🏛]️?/gu;

  function symbolHTML(value) {
    // Escape the entire label before inserting only locally allowlisted SVGs.
    return escapeHtml(String(value ?? "")).replace(symbolPattern, token => {
      const icon = uiIcon(uiSymbols[Array.from(token)[0]]);
      icon.classList.add("sm-symbol");
      return icon.outerHTML;
    });
  }

  const catalogIcons = new Map([
    ["💻", "laptop"], ["💼", "career"], ["⚽", "sport"], ["🎵", "music"],
    ["🎬", "cinema"], ["🎮", "dice"], ["🔬", "science"], ["🏥", "med"],
    ["⚖", "law"], ["🎨", "design"], ["✈", "travel"], ["🍳", "cooking"],
    ["🌍", "globe"], ["🌿", "sprout"], ["📈", "growth"]
  ]);
  function catalogIconHTML(emoji) {
    const key = String(emoji ?? "").replace(/\uFE0F$/, "");
    const icon = uiIcon(catalogIcons.get(key) || "tag");
    icon.classList.add("sm-symbol");
    return icon.outerHTML;
  }

  function setSymbolLabel(el, value) {
    el.innerHTML = symbolHTML(value);
  }

  function modeIcon(mode) {
    return uiIcon(mode === "career" ? "career" : mode === "projects" ? "projects" : "likes");
  }

  function modeName(mode) {
    return mode === "career" ? "Карьера" : mode === "projects" ? "Проекты" : "Знакомства";
  }

  const tg = window.Telegram?.WebApp;

  function syncViewportHeight() {
    try {
      const height = tg?.viewportHeight ? `${tg.viewportHeight}px` : `${window.innerHeight}px`;
      document.documentElement.style.setProperty("--tg-viewport-height", height);
      if (tg?.viewportStableHeight) {
        document.documentElement.style.setProperty("--tg-viewport-stable-height", `${tg.viewportStableHeight}px`);
      }
    } catch (e) {
      console.warn("Viewport sync error:", e);
    }
  }

  if (tg) {
    tg.ready();
    tg.expand();
    syncViewportHeight();
    tg.onEvent("viewportChanged", syncViewportHeight);
  } else {
    syncViewportHeight();
  }
  window.addEventListener("resize", syncViewportHeight);
  window.addEventListener("orientationchange", function () {
    setTimeout(syncViewportHeight, 150);
  });

  document.addEventListener("visibilitychange", function () {
    if (document.visibilityState === "visible") {
      const activeId = tg?.initDataUnsafe?.user?.id;
      const savedId = localStorage.getItem("studmatch_tg_user_id");
      if (activeId && savedId && String(activeId) !== String(savedId)) {
        console.log("[StudMatch] Active user mismatch detected on visibility change. Switching user...");
        news?.reset(); guide?.reset();
        academy?.reset();
        if (document.getElementById("signupDialog")?.open) closeSignup();
        authenticateUser();
      }
    }
  });

  // App State
  const state = {
    token: localStorage.getItem("studmatch_token") || "",
    currentUser: null,
    feed: [],
    currentCardIndex: 0,
    matches: [],
    vacancyMatches: [],
    incomingLikes: [],
    activeTab: "explore",
    isSwiping: false,
    selectedCandidateForSuperlike: null,
    selectedCandidateForReport: null,
  };

  // M4: Student Vacancies & HR Mode States
  const vacancyState = {
    feed: [],
    currentIndex: 0,
    swipedIds: new Set(),
    quota: null,
    careerIsComplete: true,
    isSwiping: false,
    isLoading: false,
    requestSeq: 0,
    filters: {
      q: "",
      direction: "",
      work_format: "",
      employment_type: "",
      only_paid: false,
    },
    selectedForModal: null,
    coverNoteContext: null, // { mode: "student"|"hr", item, vacancyId?, cardEl? }
    reportTargetVacancy: null,
    lastMatch: null,
  };

  const hrState = {
    activeRole: "student", // "student" | "hr"
    activeEmployerId: localStorage.getItem("studmatch_hr_employer_id") || "",
    activeTab: "swipes", // "swipes" | "vacancies" | "chats"
    vacancies: [],
    activeVacancyId: "",
    vacancyStatusFilter: "all",
    feed: [],
    currentIndex: 0,
    swipedIds: new Set(),
    quota: null,
    likesQuota: null,
    matches: [],
    chatsVacancyFilter: "",
    candFilters: {
      work_format: "",
      min_year: "",
      max_year: "",
      only_verified: false,
      min_rating: "",
      skills_q: "",
    },
    isSwiping: false,
    feedRequestSeq: 0,
  };

  let vacancyDragAbortController = null;
  let hrDragAbortController = null;

  const GIFTS_ASSET_VERSION = "20261001_v4";
  const DEFAULT_FALLBACK_AVATAR = "/static/webapp/assets/default_avatar.jpg";
  function getGiftImgUrl(code, customUrl) {
    let base = customUrl || (code ? `/static/webapp/gifts/${code}.webp` : "/static/webapp/gifts/gift_box.webp");
    return base.includes("?") ? `${base}&v=${GIFTS_ASSET_VERSION}` : `${base}?v=${GIFTS_ASSET_VERSION}`;
  }

  function safeUrl(url, allowStatic = true) {
    if (!url || typeof url !== "string") return "";
    const trimmed = url.trim();
    if (!trimmed || /[\s"'<>]/.test(trimmed) || trimmed.includes("..")) return "";
    if (/^https?:\/\//i.test(trimmed)) return trimmed;
    if (
      allowStatic &&
      (trimmed.startsWith("/static/") ||
        trimmed.startsWith("/uploads/") ||
        trimmed.startsWith('/api/webapp/project-materials/') ||
        trimmed.startsWith("/api/webapp/photo/"))
    ) {
      return trimmed;
    }
    return "";
  }

  function getFrameMeta(frameCode) {
    switch (frameCode) {
      case "frame_gold":
        return { cls: "frame-gold", badge: "👑", title: "🥇 «Отличник»", desc: "Золотая рамка «Отличник» активна в ленте и профиле" };
      case "frame_headman":
        return { cls: "frame-headman", badge: "🎓", title: "👔 «Староста»", desc: "Сапфировая рамка «Староста» выделяет вас в анкетах" };
      case "frame_neon":
        return { cls: "frame-neon", badge: "⚡", title: "🌌 «Неон»", desc: "Киберпанк-рамка привлекает внимание сокурсников" };
      case "frame_fire":
        return { cls: "frame-fire", badge: "🔥", title: "🔥 «Пламя»", desc: "Огненная рамка ударника — награда за 30 дней серии" };
      default:
        return { cls: "frame-none", badge: "✨", title: "", desc: "Выберите рамку ниже, чтобы надеть её в профиль" };
    }
  }

  function isElementVisible(el) {
    if (!el) return false;
    try {
      return window.getComputedStyle(el).display !== "none";
    } catch (e) {
      return el.classList.contains("active") || (el.style.display && el.style.display !== "none");
    }
  }

  // Контроллеры слушателей и монотонные счётчики против гонок (FE-H2, FE-H5, FE-M5)
  let storiesMarqueeAbortController = null;
  let activeCardDragAbortController = null;
  let feedRequestSeq = 0;
  let careerFeedRequestSeq = 0;
  let projectsFeedRequestSeq = 0;
  let chatOpenSeq = 0;
  let detailsSheetSeq = 0;
  let currentDetailsSheetUserId = null;
  let chatWsReconnectTimer = null;
  let chatWsReconnectAttempts = 0;

  // DOM Elements
  const deckContainer = document.getElementById("cardDeck");
  const deckEmpty = document.getElementById("deckEmpty");
  const matchModal = document.getElementById("matchModal");
  const detailsSheetOverlay = document.getElementById("detailsSheetOverlay");
  const filtersModal = document.getElementById("filtersModal");
  const superlikeModal = document.getElementById("superlikeModal");
  const reportModal = document.getElementById("reportModal");
  const matchProfileModal = document.getElementById("matchProfileModal");
  const adminHubModal = document.getElementById("adminHubModal");
  const navButtons = document.querySelectorAll(".nav-tab-btn");
  const chatScreenModal = document.getElementById("chatScreenModal");
  let currentChatMatchId = null;
  let currentChatPartner = null;

  // Maintenance DOM Elements
  const maintenanceBanner = document.getElementById("maintenanceBanner");
  const maintenanceBannerText = document.getElementById("maintenanceBannerText");
  const maintenanceModal = document.getElementById("maintenanceModal");
  const openMaintenanceModalBtn = document.getElementById("openMaintenanceModalBtn");
  const closeMaintenanceModalBtn = document.getElementById("closeMaintenanceModalBtn");
  const maintenanceModalCustomMsg = document.getElementById("maintenanceModalCustomMsg");

  function openMaintenanceModal() {
    if (maintenanceModal) {
      maintenanceModal.style.display = "flex";
      triggerHaptic("medium");
    }
  }

  function closeMaintenanceModal() {
    if (maintenanceModal) {
      maintenanceModal.style.display = "none";
      sessionStorage.setItem("maintenance_modal_seen", "true");
      triggerHaptic("light");
    }
  }

  function updateMaintenanceUI(maintenanceData) {
    if (!maintenanceBanner) return;
    const isActive = Boolean(maintenanceData?.is_active ?? maintenanceData?.isActive);
    const msg = maintenanceData?.message || "Некоторые функции могут быть временно недоступны на время обновления. Спасибо за понимание! ❤️";

    if (isActive) {
      maintenanceBanner.style.display = "flex";
      if (maintenanceBannerText) maintenanceBannerText.textContent = msg;
      if (maintenanceModalCustomMsg) maintenanceModalCustomMsg.textContent = msg;
      if (!sessionStorage.getItem("maintenance_modal_seen")) {
        openMaintenanceModal();
      }
    } else {
      maintenanceBanner.style.display = "none";
      if (maintenanceModal) maintenanceModal.style.display = "none";
    }
  }

  function setupMaintenanceListeners() {
    openMaintenanceModalBtn?.addEventListener("click", openMaintenanceModal);
    closeMaintenanceModalBtn?.addEventListener("click", closeMaintenanceModal);
    maintenanceModal?.addEventListener("click", (e) => {
      if (e.target === maintenanceModal) {
        closeMaintenanceModal();
      }
    });
  }

  // Haptic feedback helper
  function triggerHaptic(type = "light") {
    if (!preferences.vibration) return;
    try {
      if (!tg?.HapticFeedback) return navigator.vibrate?.(12);
      if (tg && tg.HapticFeedback) {
        if (type === "success" || type === "warning" || type === "error") {
          tg.HapticFeedback.notificationOccurred(type);
        } else if (type === "medium") {
          tg.HapticFeedback.impactOccurred("medium");
        } else if (type === "heavy") {
          tg.HapticFeedback.impactOccurred("heavy");
        } else {
          tg.HapticFeedback.impactOccurred("light");
        }
      }
    } catch (e) {
      console.warn("Haptic error", e);
    }
  }

  // API helper with Authorization header, 401 retry and HTTP status propagation (FE-H3)
  const uxPanels = new Map();
  let likesRequest = 0;
  function uxState(container, kind, text, retry) {
    if (!container) return;
    const old = uxPanels.get(container);
    if (old) {
      clearTimeout(old.timer);
      old.panel.remove();
      uxPanels.delete(container);
    }
    const busy = ['loading','refreshing','slow'].includes(kind);
    container.setAttribute('aria-busy', String(busy));
    if (kind === 'ready') return;
    const panel = document.createElement('section');
    panel.className = 'ux-panel';
    panel.dataset.ux = kind;
    const label = document.createElement('span');
    label.setAttribute('role','status');
    label.textContent = text;
    panel.append(label);
    if (retry && !busy) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = 'Повторить';
      button.onclick = async event => {
        const keyboard = event.detail === 0;
        const owner = state.currentUser?.id;
        button.disabled = true;
        try { await retry(); }
        finally {
          button.disabled = false;
          if (keyboard && owner === state.currentUser?.id && document.activeElement === document.body &&
              container.getClientRects().length) {
            container.querySelector('.ux-panel button, button:not([disabled]):not([hidden])')?.focus();
          }
        }
      };
      panel.append(button);
    }
    container.prepend(panel);
    const entry = {panel, retry, owner:state.currentUser?.id};
    uxPanels.set(container,entry);
    if (busy) entry.timer = setTimeout(() => {
      panel.dataset.ux = 'slow';
      label.textContent = 'Загрузка занимает больше времени, чем обычно…';
    },5000);
  }

  const connection = document.createElement('div');
  connection.id = 'uxConnection';
  connection.setAttribute('role','status');
  connection.hidden = true;
  document.body.append(connection);
  let connectionTimer;
  function updateConnection() {
    clearTimeout(connectionTimer);
    connection.hidden = false;
    if (!navigator.onLine) {
      connection.textContent = 'Нет сети. Проверьте подключение.';
      return;
    }
    connection.textContent = 'Сеть доступна';
    connectionTimer = setTimeout(() => { connection.hidden = true; },2500);
    // Only opt-in read callbacks, never re-submit the last request.
    for (const [container, entry] of [...uxPanels]) {
      if (!entry.panel.isConnected) { uxState(container,'ready'); continue; }
      if (entry.owner !== state.currentUser?.id || !entry.panel.getClientRects().length) continue;
      if (['error','offline'].includes(entry.panel.dataset.ux) && entry.retry && entry.readOnly) {
        void entry.retry();
      }
    }
  }
  window.addEventListener('offline',updateConnection);
  window.addEventListener('online',updateConnection);
  if (!navigator.onLine) updateConnection();

  async function apiFetch(url, options = {}) {
    const read = ['GET','HEAD'].includes((options.method || 'GET').toUpperCase());
    if (!navigator.onLine) throw new TypeError('Нет сети');
    const controller = new AbortController();
    const cancel = () => controller.abort();
    const timer = setTimeout(cancel,read ? 12000 : options.body instanceof FormData ? 90000 : 30000);
    if (options.signal?.aborted) cancel();
    options.signal?.addEventListener('abort',cancel,{once:true});
    try {
      return await apiAttempt(url,{...options,signal:controller.signal,skipAuthRetry:!read || options.skipAuthRetry});
    } finally {
      clearTimeout(timer);
      options.signal?.removeEventListener('abort',cancel);
    }
  }

  async function apiAttempt(url, options) {
    const fetchOpts = { ...options };
    delete fetchOpts.skipAuthRetry;
    delete fetchOpts._retried;
    const headers = { ...(options.headers || {}) };
    if (state.token) {
      headers["Authorization"] = `Bearer ${state.token}`;
    }
    if (!(fetchOpts.body instanceof FormData) && !headers["Content-Type"]) {
      headers["Content-Type"] = "application/json";
    }
    fetchOpts.headers = headers;

    const res = await fetch(url, fetchOpts);
    if (res.status === 401 && res.headers.get('X-Session-Ended')) {
      endMiniSession();
      return {status: 'error', _httpOk: false, httpStatus: 401};
    }
    if (res.status === 401 && !options._retried && !options.skipAuthRetry) {
      console.warn("[StudMatch] Token expired or 401, re-authenticating...");
      await authenticateUser();
      if (state.token) {
        return apiFetch(url, { ...options, _retried: true });
      }
      return { status: "error", ok: false, httpStatus: 401, _httpOk: false, detail: "Требуется повторная авторизация" };
    }
    let data;
    try {
      data = await res.json();
    } catch (e) {
      data = { status: "error", ok: false, detail: `Ошибка ответа сервера (${res.status})` };
    }
    if (data && typeof data === "object") {
      if (data.detail === 'account_deactivated') showPausedAccount();
      data.httpStatus = res.status;
      data._httpOk = res.ok;
      if (!res.ok) {
        data.ok = false;
        if (!data.status || data.status === "ok" || data.status === "success") {
          data.status = "error";
        }
        if (!data.detail && !data.message) {
          data.detail = `Ошибка запроса (${res.status})`;
        }
      }
    }
    return data;
  }

  function showPausedAccount() {
    if (document.getElementById('pausedAccount')) return;
    const dialog = document.createElement('dialog');
    dialog.id = 'pausedAccount';
    dialog.style.cssText = 'width:min(90vw,420px);box-sizing:border-box;border:none;border-radius:20px;background:var(--bg,#222);color:var(--text,#fff)';
    dialog.oncancel = event => event.preventDefault();
    document.body.append(dialog);
    dialog.showModal();
    accountPanel(dialog);
  }

  async function accountPanel(root) {
    root.style.display = 'grid';
    root.style.gap = '10px';
    const status = document.createElement('small');
    status.setAttribute('role','status');
    const controls = document.createElement('div');
    controls.style.cssText = 'display:grid;gap:8px;min-width:0';
    root.replaceChildren(controls, status);
    function add(tag, text, parent=controls) {
      const el = document.createElement(tag);
      el.textContent = text;
      parent.append(el);
      return el;
    }
    function button(text, fn, parent) {
      const el = add('button', text, parent);
      el.type = 'button';
      el.className = 'profile-menu-item';
      el.style.cssText = 'color:inherit;width:100%;padding:12px;border-radius:12px;background:rgba(127,127,127,.15)';
      el.onclick = fn;
    }
    function input(label, parent) {
      const el = add('input','',parent);
      el.placeholder = label;
      el.setAttribute('aria-label',label);
      el.style.cssText = 'min-width:0;padding:12px;border-radius:10px';
      return el;
    }
    let busy = false;
    async function send(path='', method='GET', body) {
      if (busy) return;
      busy = true;
      status.textContent = 'Загрузка…';
      try {
        const data = await apiFetch('/api/webapp/account'+path,{method,body:JSON.stringify(body)});
        if (!data._httpOk) throw Error(typeof data.detail === 'string' ? data.detail : 'Проверьте введённые данные');
        status.textContent = '';
        if (path === '/reactivate') return location.reload();
        if (path === '/deactivate') return showPausedAccount();
        if (path === '/export') {
          const {httpStatus, _httpOk, ...personal} = data;
          const link = document.createElement('a');
          link.href = URL.createObjectURL(new Blob([JSON.stringify(personal,null,2)],{type:'application/json'}));
          link.download = 'studmatch.json';
          link.click();
          setTimeout(()=>URL.revokeObjectURL(link.href),30000);
          return;
        }
        controls.replaceChildren();
        if (data.deactivated) {
          add('strong','Аккаунт деактивирован');
          button('Восстановить аккаунт',()=>send('/reactivate','POST'));
        }
        add('strong','Чёрный список');
        if (!data.blocked.length) add('small','Список пуст');
        for (const id of data.blocked) button(`Разблокировать ID ${id}`,()=>send(`/blocks/${id}`,'DELETE'));
        const target = input('Telegram ID');
        target.inputMode = 'numeric';
        button('Заблокировать',()=>{
          const id = target.value.trim();
          if (!/^[1-9]\d{0,15}$/.test(id)) return status.textContent = 'Введите числовой Telegram ID';
          send('/blocks/'+id,'PUT');
        });
        button('Скачать данные (JSON)',()=>send('/export'));
        if (!data.deactivated) {
          add('small','Деактивация приостановит доступ и скроет анкету из ленты. Данные сохранятся.');
          button('Деактивировать аккаунт',()=>send('/deactivate','POST'));
        }
        if (data.deletion_pending) add('small','Запрос на удаление передан администрации.');
        else {
          const box = add('div','');
          box.style.cssText = 'display:grid;gap:8px';
          const reset = () => {
            box.replaceChildren();
            button('Запросить удаление',()=>{
              box.replaceChildren();
              add('small','Администрация рассмотрит запрос на удаление аккаунта и данных. Удаление необратимо. Введите УДАЛИТЬ.',box);
              const confirmation = input('УДАЛИТЬ',box);
              button('Подтвердить запрос',()=>{
                if (confirmation.value !== 'УДАЛИТЬ') return status.textContent='Введите УДАЛИТЬ';
                send('/deletion','POST',{confirmation:confirmation.value});
              },box);
              button('Отмена',()=>{ if (!busy) { status.textContent=''; reset(); } },box);
            },box);
          };
          reset();
        }
      } catch (e) { status.textContent = e.message || 'Ошибка соединения'; }
      finally { busy = false; }
    }
    button('Загрузить настройки',()=>send());
    await send();
  }

  function getEffectiveEmployerId() {
    const profiles = Array.isArray(state.currentUser?.hr_profiles) ? state.currentUser.hr_profiles : [];
    if (profiles.length === 0) {
      hrState.activeEmployerId = "";
      return "";
    }
    const found = profiles.find((p) => String(p.employer_id) === String(hrState.activeEmployerId));
    if (found) return String(found.employer_id);
    const firstId = String(profiles[0].employer_id);
    hrState.activeEmployerId = firstId;
    try {
      localStorage.setItem("studmatch_hr_employer_id", firstId);
    } catch (e) {}
    return firstId;
  }

  async function hrApiFetch(url, options = {}) {
    const empId = getEffectiveEmployerId();
    const headers = { ...(options.headers || {}) };
    if (empId) {
      headers["X-Employer-Id"] = empId;
    }
    return apiFetch(url, { ...options, headers });
  }

  let isAuthenticating = false;
  let reconnectTimer = null;
  let retryCount = 0;

  function getTelegramUserIdFromInitData(initDataStr) {
    if (!initDataStr) return null;
    try {
      let clean = initDataStr.trim().replace(/^[?#]/, "");
      if (clean.includes("tgWebAppData=")) {
        const outer = new URLSearchParams(clean);
        clean = outer.get("tgWebAppData") || outer.get("#tgWebAppData") || clean;
      }
      const params = new URLSearchParams(clean);
      const userStr = params.get("user");
      if (userStr) {
        const parsed = JSON.parse(decodeURIComponent(userStr));
        return parsed?.id ? Number(parsed.id) : null;
      }
    } catch (e) {
      console.warn("[Auth] Failed to parse user from initData:", e);
    }
    return null;
  }

  function getUserIdFromToken(token) {
    if (!token || typeof token !== "string") return null;
    try {
      const parts = token.split(".");
      if (parts.length >= 2) {
        const base64Url = parts[1];
        const base64 = base64Url.replace(/-/g, "+").replace(/_/g, "/");
        const jsonPayload = decodeURIComponent(
          atob(base64)
            .split("")
            .map((c) => "%" + ("00" + c.charCodeAt(0).toString(16)).slice(-2))
            .join("")
        );
        const payload = JSON.parse(jsonPayload);
        return payload.user_id ? Number(payload.user_id) : null;
      }
    } catch (e) {
      console.warn("[Auth] Failed to parse JWT payload:", e);
    }
    return null;
  }

  function resetAllClientState() {
    document.getElementById('inviteSheet')?.remove();
    document.getElementById('campusDialog')?.remove();
    document.getElementById('partnerDialog')?.remove();
    clearPhotoRetry();
    for (const id of ['studentProofForm','diplomaForm']) document.getElementById(id)?.reset();
    for (const id of ['diplomaFilename','diplomaStatus']) document.getElementById(id)?.replaceChildren();
    window.formDrafts?.reset();
    ++likesRequest;
    for (const container of uxPanels.keys()) uxState(container,'ready');
    likesState.data = null;
    document.getElementById('likesContainer')?.replaceChildren();
    // 1. Закрываем WebSocket и чистим таймеры
    if (chatWebSocket) {
      try { chatWebSocket.close(); } catch (e) {}
      chatWebSocket = null;
    }
    if (chatPingInterval) {
      clearInterval(chatPingInterval);
      chatPingInterval = null;
    }
    if (chatWsReconnectTimer) {
      clearTimeout(chatWsReconnectTimer);
      chatWsReconnectTimer = null;
    }
    chatWsReconnectAttempts = 0;
    if (typingTimer) {
      clearTimeout(typingTimer);
      typingTimer = null;
    }
    if (typeof storiesPauseTimeout !== "undefined" && storiesPauseTimeout) {
      clearTimeout(storiesPauseTimeout);
      storiesPauseTimeout = null;
    }
    if (typeof streakCelebrationTimer !== "undefined" && streakCelebrationTimer) {
      clearTimeout(streakCelebrationTimer);
      streakCelebrationTimer = null;
    }
    if (typeof shopState !== "undefined" && shopState) {
      if (shopState.countdownInterval) {
        clearInterval(shopState.countdownInterval);
        shopState.countdownInterval = null;
      }
      shopState.generation++;
      Object.assign(shopState, {overview: null, catalog: [], loading: false, loadedAt: 0, lastReset: null, busy: false, error: ""});
      giftsState.request = null;
      giftsState.loadedAt = 0;
      giftsState.catalog = [...DEFAULT_WEBAPP_GIFTS];
      closeSpendConfirmModal();
      closeShopModal();
      paymentSession = null;
      document.getElementById("shopPayments").replaceChildren();
    }
    if (typeof wheelState !== "undefined" && wheelState) {
      if (wheelState.countdownInterval) {
        clearInterval(wheelState.countdownInterval);
        wheelState.countdownInterval = null;
      }
      wheelState.isSpinning = false;
    }
    if (typeof likesState !== "undefined" && likesState) {
      if (likesState.pendingSkips && typeof likesState.pendingSkips.forEach === "function") {
        likesState.pendingSkips.forEach(item => clearTimeout(item.timer));
        hideLikesUndoSnackbar();
        document.getElementById('likesPremiumBanner').style.display = 'none';
        likesState.pendingSkips.clear();
      }
      if (Array.isArray(likesState.items)) likesState.items = [];
    }
    if (typeof streakState !== "undefined" && streakState) {
      streakState.streak_days = 0;
      streakState.status = null;
    }
    hallHistory.clear();
    document.getElementById('hallOfFameBody')?.replaceChildren();
    document.getElementById('leagueMe')?.replaceChildren();
    ++hallRequest;
    document.getElementById('hallOfFameModal')?.classList.remove('active');
    if (typeof giftsState !== "undefined" && giftsState) {
      giftsState.targetRecipient = null;
      giftsState.selectedGiftCode = null;
    }
    if (storiesMarqueeAbortController) {
      try { storiesMarqueeAbortController.abort(); } catch (e) {}
      storiesMarqueeAbortController = null;
    }
    if (activeCardDragAbortController) {
      try { activeCardDragAbortController.abort(); } catch (e) {}
      activeCardDragAbortController = null;
    }
    if (vacancyDragAbortController) {
      try { vacancyDragAbortController.abort(); } catch (e) {}
      vacancyDragAbortController = null;
    }
    if (hrDragAbortController) {
      try { hrDragAbortController.abort(); } catch (e) {}
      hrDragAbortController = null;
    }

    // 2. Закрываем активные модальные окна
    for (let i = 0; i < 10; i++) {
      if (!closeTopActiveModal()) break;
    }

    // 3. Очищаем локальные хранилища и состояние
    try {
      localStorage.removeItem("studmatch_token");
      localStorage.removeItem("studmatch_tg_user_id");
      localStorage.removeItem("studmatch_mode");
      localStorage.removeItem("studmatch_notifications");
      localStorage.removeItem("studmatch_hr_employer_id");
      sessionStorage.removeItem("maintenance_modal_seen");
    } catch (e) {}

    state.token = "";
    state.currentUser = null;
    state.feed = [];
    state.currentCardIndex = 0;
    state.matches = [];
    state.vacancyMatches = [];
    state.incomingLikes = [];
    state.isSwiping = false;
    state.selectedCandidateForSuperlike = null;
    state.selectedCandidateForReport = null;

    vacancyState.feed = [];
    vacancyState.currentIndex = 0;
    vacancyState.swipedIds.clear();
    vacancyState.isSwiping = false;
    vacancyState.quota = null;
    vacancyState.selectedForModal = null;
    vacancyState.coverNoteContext = null;
    vacancyState.reportTargetVacancy = null;
    vacancyState.lastMatch = null;

    hrState.activeRole = "student";
    hrState.activeEmployerId = "";
    hrState.activeTab = "swipes";
    hrState.vacancies = [];
    hrState.activeVacancyId = "";
    hrState.feed = [];
    hrState.currentIndex = 0;
    hrState.swipedIds.clear();
    hrState.isSwiping = false;
    hrState.matches = [];
    document.body.classList.remove("hr-mode");
    const hrBar = document.getElementById("hrHeaderContextBar");
    if (hrBar) hrBar.style.display = "none";
    const hrNav = document.getElementById("hrBottomNavWrap");
    if (hrNav) hrNav.style.display = "none";
    const hrScr = document.getElementById("screen-hr");
    if (hrScr) {
      hrScr.classList.remove("active");
      hrScr.style.display = "none";
    }
    const roleBtn = document.getElementById("hrRoleSwitcherBtn");
    if (roleBtn) roleBtn.style.display = "none";

    currentChatKind = "regular";
    currentChatVacancyRole = "candidate";
    currentChatMatchId = null;
    currentChatPartner = null;
    currentChatMatchData = null;
    currentDetailsSheetUserId = null;
  }

  let sessionEnded = false;
  function endMiniSession() {
    news?.reset(); guide?.reset();
    academy?.reset();
    sessionEnded = true;
    resetAllClientState();
    const notice = document.createElement('p');
    notice.style.cssText = 'padding:32px;text-align:center';
    notice.textContent = 'Сессия завершена. Откройте приложение заново в Telegram.';
    document.body.replaceChildren(notice);
    tg?.close?.();
  }

  async function loadMiniSessions() {
    const panel = document.getElementById('miniSessions');
    if (!panel) return;
    panel.textContent = 'Загрузка…';
    try {
      const data = await apiFetch('/api/webapp/sessions', {cache: 'no-store'});
      if (!data._httpOk || !Array.isArray(data.sessions)) throw new Error();
      panel.replaceChildren();
      for (const item of data.sessions) {
        const row = document.createElement('div');
        row.style.padding = '10px 0';
        const label = item.current ? 'Текущая сессия' : 'Другая сессия';
        row.textContent = `${label} · ${new Date(item.created_at * 1000).toLocaleString('ru-RU')}`;
        if (!item.current) {
          const button = document.createElement('button');
          button.className = 'profile-menu-item';
          button.textContent = 'Завершить сессию';
          button.onclick = async () => {
            if (!window.confirm('Завершить эту сессию Mini App?')) return;
            button.disabled = true;
            try {
              const result = await apiFetch(`/api/webapp/sessions/${encodeURIComponent(item.id)}/revoke`, {method: 'POST'});
              if (!result._httpOk || result.status !== 'ok') throw new Error();
              row.remove();
            } catch {
              button.disabled = false;
              button.textContent = 'Не удалось завершить. Повторить';
            }
          };
          row.append(button);
        }
        panel.append(row);
      }
    } catch {
      panel.textContent = 'Не удалось загрузить. Нажмите «Сессии Mini App» ещё раз.';
    }
  }

  async function handleLogout() {
    triggerHaptic("medium");
    const confirmLogout = () => {
      return new Promise((resolve) => {
        if (tg && typeof tg.showConfirm === "function") {
          tg.showConfirm("Вы действительно хотите выйти из аккаунта на этом устройстве?", (ok) => resolve(ok));
        } else {
          resolve(window.confirm("Вы действительно хотите выйти из аккаунта на этом устройстве?"));
        }
      });
    };

    const confirmed = await confirmLogout();
    if (!confirmed) return;

    triggerHaptic("heavy");
    try {
      const result = await fetch("/api/webapp/logout", {
        method: "POST",
        headers: {
          "Authorization": state.token ? `Bearer ${state.token}` : "",
          "Content-Type": "application/json"
        }
      });
      if (!result.ok && result.status !== 401) throw new Error();
    } catch {
      window.alert('Не удалось выйти. Попробуйте ещё раз.');
      return;
    }
    endMiniSession();
  }

  // 1. Авторизация
  async function authenticateUser() {
    if (sessionEnded || isAuthenticating) return;
    isAuthenticating = true;

    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }

    try {
      // Получаем актуальные данные сессии Telegram
      let initData = tg?.initData || "";
      if (!initData && window.location.hash) {
        try {
          const hash = window.location.hash.slice(1);
          const params = new URLSearchParams(hash);
          initData = params.get("tgWebAppData") || "";
        } catch (e) {}
      }

      // Dev-mode fallback для локального запуска в обычном браузере
      if (!initData && (window.IS_DEV || window.location.hostname === "127.0.0.1" || window.location.hostname === "localhost" || window.location.search.includes("dev=1"))) {
        initData = "dev_mock";
        console.log("[StudMatch] Local dev mode active: using dev_mock initData");
      }

      // Определяем ID текущего активного пользователя из Telegram
      let activeTgUserId = null;
      if (tg?.initDataUnsafe?.user?.id) {
        activeTgUserId = Number(tg.initDataUnsafe.user.id);
      } else if (initData && initData !== "dev_mock") {
        activeTgUserId = getTelegramUserIdFromInitData(initData);
      } else if (initData === "dev_mock") {
        activeTgUserId = 100001;
      }

      const savedToken = state.token || localStorage.getItem("studmatch_token");
      const savedTgUserId = localStorage.getItem("studmatch_tg_user_id")
        ? Number(localStorage.getItem("studmatch_tg_user_id"))
        : getUserIdFromToken(savedToken);

      // Проверка на смену аккаунта Telegram на одном устройстве (FE-H4)
      const isAccountMismatch = activeTgUserId && savedTgUserId && (Number(activeTgUserId) !== Number(savedTgUserId));
      if (isAccountMismatch) {
        console.warn(`[StudMatch] Account switch detected: saved=${savedTgUserId} vs active=${activeTgUserId}. Purging old session.`);
        resetAllClientState();
      }

      // Попытка восстановить активную сессию из сохранённого токена (только если аккаунт совпадает)
      // A project invitation is attributed only through verified Telegram initData.
      const signedLaunch = /^(?:(?:px|iv)_[A-Za-z0-9_-]{24}|ref_[0-9]{1,19})$/.test(new URLSearchParams(initData).get('start_param') || '');
      const tokenToTry = (!signedLaunch && !isAccountMismatch && savedToken) ? savedToken : null;
      if (tokenToTry) {
        try {
          const profRes = await fetch("/api/webapp/profile", {
            headers: {
              "Authorization": `Bearer ${tokenToTry}`,
              "Content-Type": "application/json"
            }
          });
          if (profRes.status === 401 && profRes.headers.get('X-Session-Ended')) return endMiniSession();
          if (profRes.status === 403 && (await profRes.clone().json()).detail === 'account_deactivated') {
            state.token = tokenToTry;
            return showPausedAccount();
          }
          if (profRes.ok) {
            const profData = await profRes.json();
            if (profData && profData.status === "ok" && profData.user) {
              if (!activeTgUserId || Number(profData.user.id) === Number(activeTgUserId)) {
                console.log("[StudMatch] Re-used valid saved session token for user:", profData.user.id);
                state.token = tokenToTry;
                state.currentUser = profData.user;
                loadPreferences();
                localStorage.setItem("studmatch_token", tokenToTry);
                localStorage.setItem("studmatch_tg_user_id", String(profData.user.id));
                if (profData.maintenance) {
                  updateMaintenanceUI(profData.maintenance);
                }
                updateHeaderUser();
                retryCount = 0;
                if (state.currentUser?.mode) {
                  await setMode(state.currentUser.mode, false);
                } else if (state.feed.length === 0) {
                  await loadFeed();
                }
                const composerAvatar = document.getElementById("composerUserAvatar");
                if (composerAvatar && state.currentUser?.avatar_url) {
                  composerAvatar.src = state.currentUser.avatar_url;
                }
                await loadStories();
                openOnboarding(false);
                checkStartParamDeepLink();
                fetchInitialBadges();
                return;
              } else {
                console.warn("[StudMatch] Profile user ID does not match active Telegram user ID! Discarding token.");
                localStorage.removeItem("studmatch_token");
                localStorage.removeItem("studmatch_tg_user_id");
                state.token = "";
                state.currentUser = null;
              }
            }
          }
        } catch (e) {
          console.warn("[StudMatch] Saved token verification failed:", e);
        }
      }

      if (!initData) {
        if (state.feed.length === 0) {
          deckContainer.innerHTML = `
            <div class="deck-empty" style="display:flex;">
              <div class="deck-empty-icon">${uiIcon("phone").outerHTML}</div>
              <h2 class="deck-empty-title">Вход через Telegram</h2>
              <p class="deck-empty-desc">Откройте StudMatch через нашего Telegram бота, чтобы войти в свою студенческую анкету.</p>
              <a href="https://t.me/${window.BOT_USERNAME || "edudating_bot"}" class="btn-primary" style="text-decoration:none;display:block;max-width:240px;margin:0 auto;text-align:center;">
                ${uiIcon("projects").outerHTML} Открыть бота
              </a>
            </div>
          `;
        }
        return;
      }

      console.log("[StudMatch] Authenticating via initData, length:", initData.length);

      const res = await fetch("/api/webapp/auth", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ init_data: initData }),
      });

      if (!res.ok) {
        const errData = await res.json().catch(() => ({}));
        if (res.status === 401 || res.status === 403) {
          console.warn("[StudMatch] Auth forbidden/unauthorized:", errData);
          if (state.feed.length === 0) {
            deckContainer.innerHTML = `
              <div class="deck-empty" style="display:flex;">
                <div class="deck-empty-icon">${uiIcon("lock").outerHTML}</div>
                <h2 class="deck-empty-title">Сессия Telegram устарела</h2>
                <p class="deck-empty-desc">${errData.detail || "Не удалось подтвердить сессию Telegram."}<br><small style="color:var(--text-muted);font-size:12px;margin-top:4px;display:block;">Закройте приложение и откройте его заново кнопкой в боте.</small></p>
                <div style="display:flex;flex-direction:column;gap:8px;width:100%;max-width:240px;margin:12px auto 0;">
                  <button class="btn-primary" onclick="window.Telegram?.WebApp?.close();">
                    ${uiIcon("exit").outerHTML} Закрыть и открыть из бота
                  </button>
                  <button class="btn-secondary" id="btnRetryAuthNow">
                    ${uiIcon("refresh").outerHTML} Попробовать снова
                  </button>
                </div>
              </div>
            `;
            document.getElementById("btnRetryAuthNow")?.addEventListener("click", () => authenticateUser());
          }
          return;
        }
        throw new Error(errData.detail || `HTTP ${res.status}`);
      }

      const data = await res.json();
      if (data.status === "ok") {
        if (data.maintenance) {
          updateMaintenanceUI(data.maintenance);
        }
        retryCount = 0;
        state.token = data.token;
        if (data.deactivated) return showPausedAccount();
        state.currentUser = data.user;
        loadPreferences();
        localStorage.setItem("studmatch_token", data.token);
        localStorage.setItem("studmatch_tg_user_id", String(data.user.id));
        updateHeaderUser();
        if (state.currentUser?.mode) {
          await setMode(state.currentUser.mode, false);
        } else if (state.feed.length === 0) {
          await loadFeed();
        }
        const composerAvatar = document.getElementById("composerUserAvatar");
        if (composerAvatar && state.currentUser?.avatar_url) {
          composerAvatar.src = state.currentUser.avatar_url;
        }
        await loadStories();
        openOnboarding(false);
        checkStartParamDeepLink();
        fetchInitialBadges();
      } else {
        if (state.feed.length === 0) {
          deckContainer.innerHTML = `
            <div class="deck-empty" style="display:flex;">
              <div class="deck-empty-icon">${uiIcon("lock").outerHTML}</div>
              <h2 class="deck-empty-title">Авторизация в Telegram</h2>
              <p class="deck-empty-desc">${data.detail || "Не удалось проверить сессию Telegram."}</p>
              <button class="btn-primary" id="btnRetryAuthNow" style="max-width: 220px; margin: 0 auto;">
                ${uiIcon("refresh").outerHTML} Попробовать снова
              </button>
            </div>
          `;
          document.getElementById("btnRetryAuthNow")?.addEventListener("click", () => authenticateUser());
        }
      }
    } catch (err) {
      console.warn("[StudMatch] Auth attempt failed:", err);

      // Если анкеты уже загружены и отображаются — НЕ стираем колоду!
      if (state.token && state.feed.length > 0) {
        return;
      }

      retryCount++;
      deckContainer.innerHTML = `
        <div class="deck-empty" style="display:flex;">
          <div class="deck-empty-icon">${uiIcon("refresh").outerHTML}</div>
          <h2 class="deck-empty-title">Подключение к серверу</h2>
          <p class="deck-empty-desc">Сервер перезагружается или обновляется.<br>Автоматическое подключение (попытка ${retryCount})...</p>
          <div style="display:flex;flex-direction:column;gap:8px;width:100%;max-width:240px;margin:0 auto;">
            <button class="btn-primary" id="btnConnectManual">
              ${uiIcon("bolt").outerHTML} Подключиться сейчас
            </button>
            <button class="btn-secondary" onclick="window.Telegram?.WebApp?.close()">
              Закрыть
            </button>
          </div>
        </div>
      `;

      document.getElementById("btnConnectManual")?.addEventListener("click", () => {
        authenticateUser();
      });

      if (retryCount <= 5) {
        reconnectTimer = setTimeout(() => {
          authenticateUser();
        }, 2500);
      }
    } finally {
      isAuthenticating = false;
    }
  }

  function updateNavButton(btn, active) {
    btn.classList.toggle("active", active);
    if (active) btn.setAttribute("aria-current", "page");
    else btn.removeAttribute("aria-current");
  }

  function updateModeButtons(mode) {
    document.querySelectorAll(".header-mode-toggle [data-mode]").forEach((btn) => {
      const active = btn.dataset.mode === mode;
      btn.classList.toggle("active", active);
      btn.setAttribute("aria-pressed", String(active));
    });
  }

  function updateHeaderUser() {
    const curMode = state.currentUser?.mode || "dating";
    updateModeButtons(curMode);
    document.body.classList.toggle("career-theme", curMode === "career");
    document.body.classList.toggle("projects-theme", curMode === "projects");
    if (typeof updateHrRoleHeaderUI === "function") {
      updateHrRoleHeaderUI();
    }
  }

  // 2. Навигация по табам
  function setupNavigation() {
    navButtons.forEach((btn) => {
      btn.addEventListener("click", () => {
        const tab = btn.dataset.tab;
        switchTab(tab);
      });
    });

    // Figma Mode Switcher Pills
    document.getElementById("pillDating")?.addEventListener("click", () => setMode("dating"));
    document.getElementById("pillCareer")?.addEventListener("click", () => setMode("career"));
    document.getElementById("pillProjects")?.addEventListener("click", () => setMode("projects"));

    // Кнопка открытия фильтров в шапке
    const openFiltersBtn = document.getElementById("openFiltersBtn");
    if (openFiltersBtn) {
      openFiltersBtn.addEventListener("click", openFiltersModal);
    }

    // Кнопки в Empty State колоды
    document.getElementById("rewindDeckEmptyBtn")?.addEventListener("click", () => {
      triggerRewindSwipe();
    });
    document.getElementById('emptyCatalogBtn').onclick = () => setProjectsSubnavView('feed');
    document.getElementById('emptyCreateBtn').onclick = () => openProjectCreateModal();
    document.getElementById('vacNetworkBtn').onclick = () => setCareerSubnavView('networking');
    document.getElementById('vacProfileBtn').onclick = () => openCareerEditModal();
    document.getElementById("changeFiltersDeckBtn")?.addEventListener("click", openFiltersModal);

    setupModalListeners();
    setupAdminListeners();
    setupSupportListeners();
  }


  // ─── Верхняя лента Stories (Плавный Ambient Marquee с Sticky «Вы») ───
  let storiesDriftRaf = null;


  let storiesPauseTimeout = null;
  let hasDraggedStory = false;
  let lastStoryDragEndTime = 0;

  function renderSingleStoryCard(s) {
    const premRing = s.is_premium ? "premium-ring" : "";
    const sFrame = s.equipped_frame;
    let sFrameClass = "";
    if (sFrame === "frame_gold") sFrameClass = "frame-gold";
    else if (sFrame === "frame_headman") sFrameClass = "frame-headman";
    else if (sFrame === "frame_neon") sFrameClass = "frame-neon";
    else if (sFrame === "frame_fire") sFrameClass = "frame-fire";

    const badge = s.is_premium
      ? `<div class="story-premium-badge" title="Премиум">${uiIcon("premium").outerHTML}</div>`
      : (s.is_verified ? `<div class="story-premium-badge" style="background:#4834d4;" title="Студент"><img class="sm-icon" src="/static/webapp/icons/verified.svg" alt="Вуз подтверждён" /></div>` : "");

    return `
      <div class="story-item" data-user-id="${s.user_id}">
        <div class="story-avatar-wrap ${premRing} ${sFrameClass}">
          <img src="${s.avatar_url}" class="story-avatar" alt="${escapeHtml(s.name)}" onerror="this.onerror=null;this.src='/static/webapp/assets/default_avatar.jpg';" />
          ${badge}
        </div>
        <span class="story-name">${escapeHtml(s.name)}</span>
      </div>
    `;
  }

  function initStoriesMarqueeInteraction(viewport, track) {
    if (!viewport || !track) return;

    if (storiesPauseTimeout) {
      clearTimeout(storiesPauseTimeout);
      storiesPauseTimeout = null;
    }

    const DURATION_MS = 26000;
    let isInteracting = false;
    let touchStartX = 0;
    let touchLastX = 0;

    function getActiveAnimation() {
      try {
        const anims = track.getAnimations?.();
        return anims && anims.length > 0 ? anims[0] : null;
      } catch (e) {
        return null;
      }
    }

    function pauseMarquee() {
      if (storiesPauseTimeout) {
        clearTimeout(storiesPauseTimeout);
        storiesPauseTimeout = null;
      }
      viewport.classList.add("is-paused");
      const anim = getActiveAnimation();
      if (anim && anim.playState === "running") {
        anim.pause();
      }
    }

    function resumeMarquee(delay = 2000) {
      if (storiesPauseTimeout) clearTimeout(storiesPauseTimeout);
      storiesPauseTimeout = setTimeout(() => {
        viewport.classList.remove("is-paused");
        const anim = getActiveAnimation();
        if (anim && anim.playState === "paused") {
          anim.play();
        }
      }, delay);
    }

    function onPointerStart(clientX) {
      isInteracting = true;
      hasDraggedStory = false;
      touchStartX = clientX;
      touchLastX = clientX;
      viewport.classList.add("is-dragging");
      pauseMarquee();
    }

    function onPointerMove(clientX) {
      if (!isInteracting) return;
      const deltaX = clientX - touchLastX;
      touchLastX = clientX;

      if (Math.abs(clientX - touchStartX) > 6) {
        hasDraggedStory = true;
      }

      const anim = getActiveAnimation();
      if (anim) {
        const halfWidth = (track.offsetWidth || 800) / 2;
        if (halfWidth > 0) {
          const dt = -(deltaX / halfWidth) * DURATION_MS;
          let curTime = (anim.currentTime || 0) + dt;
          curTime = ((curTime % DURATION_MS) + DURATION_MS) % DURATION_MS;
          anim.currentTime = curTime;
        }
      }
    }

    function onPointerEnd() {
      if (!isInteracting) return;
      isInteracting = false;
      viewport.classList.remove("is-dragging");
      if (hasDraggedStory) {
        lastStoryDragEndTime = performance.now();
      }
      resumeMarquee(2200);
    }

    if (storiesMarqueeAbortController) {
      try { storiesMarqueeAbortController.abort(); } catch (e) {}
    }
    storiesMarqueeAbortController = new AbortController();
    const sig = storiesMarqueeAbortController.signal;

    // Touch events for mobile Telegram WebApp
    viewport.addEventListener("touchstart", (e) => {
      if (e.touches.length > 0) onPointerStart(e.touches[0].clientX);
    }, { passive: true, signal: sig });

    viewport.addEventListener("touchmove", (e) => {
      if (e.touches.length > 0) onPointerMove(e.touches[0].clientX);
    }, { passive: true, signal: sig });

    viewport.addEventListener("touchend", onPointerEnd, { passive: true, signal: sig });
    viewport.addEventListener("touchcancel", onPointerEnd, { passive: true, signal: sig });

    // Mouse drag events for Desktop
    viewport.addEventListener("mousedown", (e) => {
      if (e.button !== 0) return;
      onPointerStart(e.clientX);
    }, { signal: sig });

    window.addEventListener("mousemove", (e) => {
      if (isInteracting) onPointerMove(e.clientX);
    }, { signal: sig });

    window.addEventListener("mouseup", () => {
      if (isInteracting) onPointerEnd();
    }, { signal: sig });

    // Hover events for Desktop
    viewport.addEventListener("mouseenter", () => {
      if (!isInteracting) pauseMarquee();
    }, { signal: sig });

    viewport.addEventListener("mouseleave", () => {
      if (!isInteracting) resumeMarquee(800);
    }, { signal: sig });
  }

  async function loadStories() {
    const row = document.getElementById("storiesRow");
    if (!row) return;

    let data = null;
    try {
      data = await apiFetch("/api/webapp/stories");
    } catch (e) {
      console.warn("[StudMatch] Failed to load stories from API:", e);
    }

    const my = data?.my_story || {
      name: "Вы",
      avatar_url: state.currentUser?.avatar_url || "/static/webapp/assets/default_avatar.jpg",
      is_premium: Boolean(state.currentUser?.is_premium),
    };

    const myBadge = my.is_premium
      ? `<div class="story-premium-badge" title="Премиум активен">${uiIcon("premium").outerHTML}</div>`
      : `<div class="story-add-badge" title="Попасть в топ">+</div>`;

    const myFrame = my.equipped_frame || state.currentUser?.equipped_frame;
    let myFrameClass = "";
    if (myFrame === "frame_gold") myFrameClass = "frame-gold";
    else if (myFrame === "frame_headman") myFrameClass = "frame-headman";
    else if (myFrame === "frame_neon") myFrameClass = "frame-neon";
    else if (myFrame === "frame_fire") myFrameClass = "frame-fire";

    let storiesList = [];
    if (data?.stories && Array.isArray(data.stories) && data.stories.length > 0) {
      storiesList = [...data.stories];
    }



    const segmentCardsHtml = storiesList.map(renderSingleStoryCard).join("");
    const filtersButton = row.querySelector("#openFiltersBtn");

    row.innerHTML = `
      <div class="stories-sticky-wrap">
        <div class="story-item story-item-sticky" id="myStoryItem">
          <div class="story-avatar-wrap my-story ${my.is_premium ? "premium-ring" : ""} ${myFrameClass}">
            <img src="${my.avatar_url}" class="story-avatar" alt="Вы" onerror="this.onerror=null;this.src='/static/webapp/assets/default_avatar.jpg';" />
            ${myBadge}
          </div>
          <span class="story-name">Вы</span>
        </div>
        <div class="stories-sticky-separator" aria-hidden="true"></div>
      </div>
      <div class="stories-scroll-track" id="storiesScrollTrack">
        <div class="stories-marquee-track" id="storiesMarqueeTrack">
          <div class="stories-marquee-segment" id="storiesMarqueeSegment1">
            ${segmentCardsHtml}
          </div>
          <div class="stories-marquee-segment" id="storiesMarqueeSegment2" aria-hidden="true">
            ${segmentCardsHtml}
          </div>
        </div>
      </div>
    `;

    // Оставляем ту же кнопку с обработчиком и после обновления историй.
    if (filtersButton) row.querySelector("#myStoryItem").after(filtersButton);
    document.getElementById("myStoryItem")?.addEventListener("click", () => {
      triggerHaptic("medium");
      switchTab("profile");
    });

    row.querySelectorAll(".story-item[data-user-id]").forEach((item) => {
      item.addEventListener("click", (e) => {
        if (hasDraggedStory || (performance.now() - lastStoryDragEndTime < 220)) {
          e.preventDefault();
          e.stopPropagation();
          return;
        }
        const uid = item.dataset.userId;
        if (uid) {
          triggerHaptic("light");
          openDetailsSheet(uid, { source: "story" });
        }
      });
    });

    const viewport = document.getElementById("storiesScrollTrack");
    const track = document.getElementById("storiesMarqueeTrack");
    initStoriesMarqueeInteraction(viewport, track);
  }

  function updateStoriesRowFrame(frameCode) {
    const myWrap = document.querySelector("#myStoryItem .story-avatar-wrap");
    if (!myWrap) return;
    myWrap.classList.remove("frame-gold", "frame-headman", "frame-neon", "frame-fire");
    if (frameCode === "frame_gold") myWrap.classList.add("frame-gold");
    else if (frameCode === "frame_headman") myWrap.classList.add("frame-headman");
    else if (frameCode === "frame_neon") myWrap.classList.add("frame-neon");
    else if (frameCode === "frame_fire") myWrap.classList.add("frame-fire");
  }

  function parseRolesList(roles) {
    if (Array.isArray(roles)) {
      return roles.map((r) => String(r).trim()).filter(Boolean);
    }
    if (typeof roles === "string") {
      return roles.split(",").map((r) => r.trim()).filter(Boolean);
    }
    return [];
  }

  function showAppToast(message, duration = 3000) {
    let toast = document.getElementById("appGlobalToast");
    if (!toast) {
      toast = document.createElement("div");
      toast.id = "appGlobalToast";
      toast.className = "app-toast";
      document.body.appendChild(toast);
    }

    let displayMsg = message;
    if (typeof message === "object" && message !== null) {
      if (Array.isArray(message)) {
        displayMsg = message.map((m) => {
          if (typeof m === "object" && m !== null) {
            const field = m.loc && m.loc.length ? `(${m.loc[m.loc.length - 1]}): ` : "";
            return `${field}${m.msg || m.message || JSON.stringify(m)}`;
          }
          return String(m);
        }).join("; ");
      } else if (message.detail) {
        if (Array.isArray(message.detail)) {
          displayMsg = message.detail.map((m) => {
            if (typeof m === "object" && m !== null) {
              const field = m.loc && m.loc.length ? `(${m.loc[m.loc.length - 1]}): ` : "";
              return `${field}${m.msg || m.message || JSON.stringify(m)}`;
            }
            return String(m);
          }).join("; ");
        } else {
          displayMsg = String(message.detail);
        }
      } else if (message.msg || message.message) {
        displayMsg = message.msg || message.message;
      } else {
        displayMsg = JSON.stringify(message);
      }
    }

    setSymbolLabel(toast, displayMsg || "Произошла ошибка");
    toast.classList.add("visible");
    triggerHaptic("success");

    if (window._appToastTimeout) {
      clearTimeout(window._appToastTimeout);
    }
    window._appToastTimeout = setTimeout(() => {
      toast.classList.remove("visible");
    }, duration);
  }

  // ==========================================
  // 🛡️ Spend Confirmation Bottom Sheet (P0 Financial Safety)
  // ==========================================
  let pendingSpendConfirm = null;

  function getRecommendedCreditPack(deficit) {
    return creditPacks().filter(p => p.available && !pendingPack(p.code) && p.total >= deficit)
      .sort((a, b) => a.price - b.price || b.total - a.total)[0];
  }

  function highlightCreditPack(packCode) {
    setTimeout(() => {
      const grid = document.getElementById("shopCreditPacksGrid");
      if (!grid) return;
      const card = Array.from(grid.children).find(el => el.dataset.code === packCode);
      if (card) {
        card.scrollIntoView({ behavior: "smooth", block: "center" });
        card.classList.add("highlight-targeted-pack");
        setTimeout(() => {
          card.classList.remove("highlight-targeted-pack");
        }, 3200);
      }
    }, 220);
  }

  function showSpendConfirmModal({
    giftPurchase = false,
    payment = false,
    confirmedBalance = null,
    icon = "🎓",
    title = "Подтверждение списания",
    desc = "Вы собираетесь использовать зачёты",
    cost = 50,
    costLabel = null,
    curBalanceLabel = null,
    remainingLabel = null,
    submitText = "Подтвердить",
    onConfirm = null,
    onCancel = null
  } = {}) {
    function setSpendLabel(el, value) {
      if (giftPurchase) el.textContent = value;
      else setSymbolLabel(el, value);
    }
    const modal = document.getElementById("spendConfirmModal");
    if (!modal) return;
    document.getElementById("spendConfirmCalcCard").style.display = payment ? "none" : "";
    const curBal = confirmedBalance ?? (shopState?.overview?.credits_balance !== undefined
      ? shopState.overview.credits_balance
      : (state.currentUser?.credits_balance ?? likesState?.data?.credits_balance ?? 0));

    const remaining = curBal - cost;
    const isInsufficient = (cost > 0 && remaining < 0);
    const deficit = isInsufficient ? (cost - curBal) : 0;

    const iconEl = document.getElementById("spendConfirmIcon");
    if (iconEl) setSpendLabel(iconEl, icon);

    const titleEl = document.getElementById("spendConfirmTitle");
    if (titleEl) titleEl.textContent = title;

    const descEl = document.getElementById("spendConfirmDesc");
    if (descEl) setSpendLabel(descEl, desc);

    const costEl = document.getElementById("spendConfirmCost");
    if (costEl) setSpendLabel(costEl, costLabel || `-${cost} 🎓`);

    const balEl = document.getElementById("spendConfirmCurBalance");
    if (balEl) setSpendLabel(balEl, curBalanceLabel || `${curBal} 🎓`);

    const remEl = document.getElementById("spendConfirmRemaining");
    if (remEl) {
      setSpendLabel(remEl, remainingLabel || `${remaining >= 0 ? remaining : 0} 🎓`);
      remEl.style.color = isInsufficient ? "#EF4444" : "#10B981";
    }

    // Shortage Recommendation Box
    const shortageBox = document.getElementById("spendConfirmShortageBox");
    const deficitEl = document.getElementById("spendConfirmDeficit");
    const packTitleEl = document.getElementById("spendConfirmPackTitle");
    const packDetailsEl = document.getElementById("spendConfirmPackDetails");

    let recPack = null;
    if (isInsufficient) {
      recPack = getRecommendedCreditPack(deficit);
      if (shortageBox) shortageBox.style.display = "flex";
      if (deficitEl) setSpendLabel(deficitEl, `${deficit} 🎓`);
      if (packTitleEl) packTitleEl.textContent = recPack?.title || "";
      if (packDetailsEl) setSpendLabel(packDetailsEl, recPack ? `(+${recPack.total} 🎓 за ${recPack.price} ₽)` : "");
      shortageBox.querySelector(".shortage-recommendation").style.display = recPack ? "" : "none";
    } else {
      if (shortageBox) shortageBox.style.display = "none";
    }

    const submitBtn = document.getElementById("btnSpendConfirmSubmit");
    const submitBtnText = document.getElementById("btnSpendConfirmSubmitText");

    if (submitBtn) {
      submitBtn.disabled = false;
      if (isInsufficient) {
        submitBtn.classList.add("refill-action");
        if (submitBtnText) setSpendLabel(submitBtnText, recPack ? `Пополнить зачёты (${recPack.price} ₽)` : "К пакетам зачётов");
      } else {
        submitBtn.classList.remove("refill-action");
        if (submitBtnText) setSpendLabel(submitBtnText, submitText);
      }
    }

    pendingSpendConfirm = {
      onConfirm,
      onCancel,
      cost,
      isInsufficient,
      recommendedPackCode: recPack?.code,
    };

    modal.style.display = "flex";
    modal.classList.add("active");
    triggerHaptic("selection");
  }

  function closeSpendConfirmModal() {
    const modal = document.getElementById("spendConfirmModal");
    if (modal) {
      modal.classList.remove("active");
      modal.style.display = "none";
    }
    if (pendingSpendConfirm && typeof pendingSpendConfirm.onCancel === "function") {
      try {
        pendingSpendConfirm.onCancel();
      } catch (err) {
        console.warn("[SpendConfirm] onCancel error:", err);
      }
    }
    pendingSpendConfirm = null;
  }

  function handleSpendConfirmSubmit() {
    if (!pendingSpendConfirm) return;
    const isRefill = pendingSpendConfirm.isInsufficient;
    const targetPackCode = pendingSpendConfirm.recommendedPackCode;
    const cb = pendingSpendConfirm.onConfirm;
    pendingSpendConfirm = null;
    const modal = document.getElementById("spendConfirmModal");
    if (modal) {
      modal.classList.remove("active");
      modal.style.display = "none";
    }
    if (isRefill) {
      triggerHaptic("light");
      openShopModal("packs");
      if (targetPackCode) {
        highlightCreditPack(targetPackCode);
      }
      return;
    }
    if (typeof cb === "function") {
      try {
        cb();
      } catch (err) {
        console.error("[SpendConfirm] onConfirm error:", err);
      }
    }
  }

  window.showSpendConfirmModal = showSpendConfirmModal;
  window.closeSpendConfirmModal = closeSpendConfirmModal;

  function openTelegramContact(username) {
    if (!username) return;
    const clean = username.replace(/^@/, "").trim();
    if (!clean) return;
    const url = `https://t.me/${clean}`;
    if (tg && tg.openTelegramLink) {
      tg.openTelegramLink(url);
    } else if (window.Telegram && window.Telegram.WebApp && window.Telegram.WebApp.openTelegramLink) {
      window.Telegram.WebApp.openTelegramLink(url);
    } else {
      window.open(url, "_blank");
    }
  }
  window.openTelegramContact = openTelegramContact;

  async function resetSwipesAndReload() {
    triggerHaptic("medium");
    if (deckContainer) {
      deckContainer.innerHTML = '<div style="text-align:center;padding:50px;color:var(--text-muted);">Сброс истории свайпов...</div>';
    }
    if (deckEmpty) {
      deckEmpty.style.display = "none";
    }
    try {
      const res = await apiFetch("/api/webapp/reset_swipes", { method: "POST" });
      if (!res || res.status !== "ok" || res._httpOk === false) {
        throw new Error(res?.detail || res?.message || "Не удалось сбросить свайпы");
      }
      state.feed = [];
      state.currentCardIndex = 0;
      await loadFeed();
      showAppToast("🔄 История свайпов сброшена! Ваши мэтчи и чаты сохранены");
    } catch (e) {
      console.error("Reset swipes error:", e);
      triggerHaptic("error");
      showAppToast("⚠️ " + (e.message || "Не удалось сбросить историю свайпов. Попробуйте позже."));
      await loadFeed();
    }
  }

  function updateNavBadges(counts = {}) {
    const likesBadge = document.getElementById("navLikesBadge");
    const matchesBadge = document.getElementById("navMatchesBadge");

    if (likesBadge && counts.likes !== undefined) {
      if (counts.likes > 0) {
        likesBadge.textContent = counts.likes > 99 ? "99+" : counts.likes;
        likesBadge.style.display = "flex";
      } else {
        likesBadge.style.display = "none";
      }
    }

    if (matchesBadge && counts.matches !== undefined) {
      if (counts.matches > 0) {
        matchesBadge.textContent = counts.matches > 99 ? "99+" : counts.matches;
        matchesBadge.style.display = "flex";
      } else {
        matchesBadge.style.display = "none";
      }
    }
  }

  async function fetchInitialBadges() {
    try {
      const curMode = state.currentUser?.mode || localStorage.getItem("studmatch_mode") || "dating";
      const [likesData, matchesData, vacMatchesData] = await Promise.allSettled([
        apiFetch("/api/webapp/incoming_likes"),
        apiFetch(`/api/webapp/matches?mode=${encodeURIComponent(curMode)}`),
        apiFetch("/api/vacancy-matches?role=candidate"),
      ]);

      let likesCount;
      if (likesData.status === 'fulfilled' && likesData.value?._httpOk && Array.isArray(likesData.value.likes)) {
        likesCount = likesData.value.count || (likesData.value.likes ? likesData.value.likes.length : 0);
      }

      let matchesCount = 0;
      if (matchesData.status === "fulfilled" && matchesData.value && matchesData.value.matches) {
        state.matches = matchesData.value.matches;
        matchesCount += matchesData.value.matches.reduce((sum, m) => sum + (m.unread_count || 0), 0);
      }
      if (vacMatchesData.status === "fulfilled" && vacMatchesData.value && Array.isArray(vacMatchesData.value.items)) {
        state.vacancyMatches = vacMatchesData.value.items;
        matchesCount += vacMatchesData.value.items.reduce((sum, m) => sum + (m.unread_count || 0), 0);
      }

      updateNavBadges({ likes: likesCount, matches: matchesData.value?._httpOk && vacMatchesData.value?._httpOk ? matchesCount : undefined });

      if (Array.isArray(state.currentUser?.hr_profiles) && state.currentUser.hr_profiles.length > 0) {
        const empId = getEffectiveEmployerId();
        hrApiFetch(`/api/webapp/hr/status${empId ? `?employer_id=${encodeURIComponent(empId)}` : ""}`)
          .then((hrStatus) => {
            if (hrStatus && hrStatus.status === "ok") {
              updateHrChatsBadge(hrStatus.unread_count || 0);
            }
          })
          .catch(() => {});
      }
    } catch (e) {
      console.warn("Could not load initial badges:", e);
    }
  }

  function switchTab(tabName, force = false) {
    if (state.activeTab === tabName && !force) return;
    state.activeTab = tabName;
    guide?.hint(tabName==='explore'?state.currentUser?.mode:tabName);
    triggerHaptic("light");

    navButtons.forEach((btn) => {
      updateNavButton(btn, btn.dataset.tab === tabName);
    });

    document.querySelectorAll(".app-screen").forEach((screen) => {
      if (screen.id === "screen-hr") {
        screen.classList.remove("active");
        screen.style.display = "none";
      } else {
        screen.classList.toggle("active", screen.id === `screen-${tabName}`);
      }
    });

    const storiesRow = document.getElementById("storiesRow");
    if (storiesRow) {
      const isExploreDating = (tabName === "explore" && (!state.currentUser?.mode || state.currentUser?.mode === "dating"));
      storiesRow.style.display = isExploreDating ? "flex" : "none";
    }

    if (tabName !== "likes" && typeof window.flushPendingLikesSkips === "function") {
      window.flushPendingLikesSkips();
    }

    if (tabName === "matches") {
      loadMatches();
    } else if (tabName === "likes") {
      loadIncomingLikes();
    } else if (tabName === "profile") {
      return loadProfile();
    }
  }

  let currentCareerView = "vacancies";
  let currentCareerNetworkingView = "feed";

  function setCareerNetworkingSubView(netView) {
    const resolvedNet = netView === "swipe" ? "swipe" : "feed";
    currentCareerNetworkingView = resolvedNet;
    document.getElementById("btnCareerNetCatalog")?.classList.toggle("active", resolvedNet === "feed");
    document.getElementById("btnCareerNetSwipes")?.classList.toggle("active", resolvedNet === "swipe");

    const deckWrapper = document.querySelector(".deck-container");
    const careerView = document.getElementById("careerFeedView");
    const exploreScreen = document.getElementById("screen-explore");

    if (resolvedNet === "swipe") {
      document.body.classList.remove("feed-view-active");
      if (deckWrapper) deckWrapper.style.display = "flex";
      if (careerView) careerView.style.display = "none";
      if (exploreScreen) exploreScreen.style.overflowY = "hidden";
      state.feed = [];
      state.currentCardIndex = 0;
      loadFeed();
    } else {
      document.body.classList.add("feed-view-active");
      if (deckWrapper) deckWrapper.style.display = "none";
      if (careerView) careerView.style.display = "flex";
      if (exploreScreen) {
        exploreScreen.style.overflowY = "auto";
        exploreScreen.style.webkitOverflowScrolling = "touch";
      }
      loadCareerFeed();
    }
  }

  function setCareerSubnavView(view) {
    let resolvedView = view;
    if (view === "swipe" || view === "feed") {
      currentCareerNetworkingView = view;
      resolvedView = "networking";
    }
    if (resolvedView !== "vacancies" && resolvedView !== "networking") {
      resolvedView = "vacancies";
    }
    currentCareerView = resolvedView;
    triggerHaptic("light");

    document.getElementById("btnCareerSubnavVacancies")?.classList.toggle("active", resolvedView === "vacancies");
    document.getElementById("btnCareerSubnavNetworking")?.classList.toggle("active", resolvedView === "networking");

    const netToggle = document.getElementById("careerNetworkingModeToggle");
    const vacView = document.getElementById("careerVacanciesView");
    const deckWrapper = document.querySelector(".deck-container");
    const careerView = document.getElementById("careerFeedView");
    const projectsFeedView = document.getElementById("projectsFeedView");
    const projectsMyView = document.getElementById("projectsMyView");
    const exploreScreen = document.getElementById("screen-explore");

    if (projectsFeedView) projectsFeedView.style.display = "none";
    if (projectsMyView) projectsMyView.style.display = "none";

    if (resolvedView === "vacancies") {
      document.body.classList.add("feed-view-active");
      if (netToggle) netToggle.style.display = "none";
      if (deckWrapper) deckWrapper.style.display = "none";
      if (careerView) careerView.style.display = "none";
      if (vacView) vacView.style.display = "flex";
      if (exploreScreen) {
        exploreScreen.style.overflowY = "auto";
        exploreScreen.style.webkitOverflowScrolling = "touch";
      }
      loadVacanciesFeed();
    } else {
      if (vacView) vacView.style.display = "none";
      if (netToggle) netToggle.style.display = "flex";
      setCareerNetworkingSubView(currentCareerNetworkingView);
    }
  }

  let currentProjectsView = "swipe";

  const pxKey = kind => `sm:projects:${state.currentUser?.id || window.Telegram?.WebApp?.initDataUnsafe?.user?.id || 'guest'}:${kind}`;
  function pxRead(kind, fallback) {
    try { return JSON.parse(localStorage.getItem(pxKey(kind))) || fallback; } catch { return fallback; }
  }
  function pxWrite(kind, value) {
    try { localStorage.setItem(pxKey(kind), JSON.stringify(value)); return true; }
    catch { showAppToast('Не удалось сохранить на устройстве'); return false; }
  }
  const pxIds = () => { const ids=pxRead('saved', []); return Array.isArray(ids) ? ids : []; };
  let pxOptions = {}, pxSaved = false, pxUser = '';
  function pxRefresh() {
    document.querySelectorAll('.save-project').forEach(button => {
      const yes = pxIds().includes(button.dataset.id);
      button.setAttribute('aria-pressed',String(yes));
      button.setAttribute('aria-label',yes ? 'Убрать из избранного' : 'В избранное');
      button.title=button.getAttribute('aria-label');
    });
    document.querySelector('#pxFilters span').textContent = Object.keys(pxOptions).filter(k=>k!=='sort').length || '';
    document.getElementById('pxSort').value=pxOptions.sort || 'default';
  }
  function projectEvent(p,event) {
    if(!p?.exposure)return;
    apiFetch('/api/webapp/projects/event',{method:'POST',body:JSON.stringify({token:p.exposure,event})}).catch(()=>{});
  }
  const trackedProjects=new Map();
  let projectClock=null;
  document.addEventListener('visibilitychange',()=>trackedProjects.forEach(x=>x.start=0));
  function watchProject(card,p,deck){
    if(!p.exposure)return;
    trackedProjects.set(card,{p,deck,start:0,last:0});
    if(projectClock)return;
    projectClock=setInterval(()=>{
      const now=performance.now();
      for(const [el,x] of trackedProjects){
        if(!el.isConnected){trackedProjects.delete(el);continue;}
        if(now-x.last>350)x.start=0;
        x.last=now;
        if(document.hidden||window.Telegram?.WebApp?.isActive===false||state.activeTab!=='explore'||state.isSwiping||
          (x.deck&&el!==el.parentElement.lastElementChild)){x.start=0;continue;}
        const box=el.getBoundingClientRect();let visible=0;
        if(box.width&&box.height&&box.bottom>0&&box.top<innerHeight){
          for(const y of [.15,.5,.85])for(const u of [.2,.5,.8]){
            if(el.contains(document.elementFromPoint(box.left+u*box.width,box.top+y*box.height)))visible++;
          }
        }
        if(visible<5){x.start=0;continue;}
        if(!x.start)x.start=now;
        if(now-x.start>=1000){trackedProjects.delete(el);projectEvent(x.p,'view');}
      }
      if(!trackedProjects.size){clearInterval(projectClock);projectClock=null;}
    },150);
  }
  function syncSavedAlerts(){
    if(!state.currentUser?.id)return;
    apiFetch('/api/webapp/project-alerts').then(res=>{
      if(res?.options?.favorites)return apiFetch('/api/webapp/project-alerts',{method:'POST',body:JSON.stringify({ids:pxIds()})});
    }).catch(()=>showAppToast('Не удалось синхронизировать уведомления избранного'));
  }
  async function boostProject(proj) {
    const modal=document.getElementById('founderCandidatesModal');
    const panel=document.createElement('section');
    panel.style.cssText='display:grid;gap:14px;padding:16px;line-height:1.55;overflow-wrap:anywhere';
    document.getElementById('founderCandidatesList').replaceChildren(panel);
    document.getElementById('candidatesModalTitle').textContent='Продвижение · '+proj.title;
    modal.style.display='flex';modal.classList.add('active');
    const url=`/api/webapp/projects/${proj.id}/boost`;
    function button(label,action,id='') {
      const el=document.createElement('button');el.className='btn-secondary';el.textContent=label;
      el.id=id;el.onclick=action;panel.append(el);return el;
    }
    function render(data) {
      const info=document.createElement('p');info.textContent=data.text;panel.replaceChildren(info);
      for(const [plan,label] of Object.entries(data.plans)) {
        button(label,()=>{
          const key=crypto.randomUUID();panel.textContent='Подтвердите продвижение: '+label;
          const buy=button('Подтвердить',async()=>{
            buy.disabled=cancel.disabled=true;status.textContent='Проверяем…';
            try {
              const result=await apiFetch(url,{method:'POST',body:JSON.stringify({plan,key})});
              if(result?.status!=='ok'||result._httpOk===false)throw Error(typeof result?.detail==='string'?result.detail:'');
              render(result);
            } catch(err) {
              status.textContent=err.message || 'Покупка не подтверждена. Повторите запрос.';
              buy.disabled=cancel.disabled=false;
            }
          },'boostBuy');
          const cancel=button('Отмена',()=>render(data),'boostCancel');
          const status=document.createElement('span');status.role='status';panel.append(status);
        }).dataset.plan=plan;
      }
    }
    panel.textContent='Загрузка…';
    try {const data=await apiFetch(url);if(data?.status!=='ok')throw Error();render(data);}
    catch {panel.textContent='Не удалось загрузить тарифы.';button('Повторить',()=>boostProject(proj));}
  }
  async function projectAlerts(){
    const modal=document.getElementById('founderCandidatesModal');
    const panel=document.createElement('section');
    document.getElementById('founderCandidatesList').replaceChildren(panel);
    document.getElementById('candidatesModalTitle').textContent='Уведомления проектов';
    modal.style.display='flex';modal.classList.add('active');
    panel.style.cssText='display:grid;grid-template-columns:minmax(0,1fr);gap:14px;padding:14px;overflow-wrap:anywhere';
    const url='/api/webapp/project-alerts';
    panel.textContent='Загрузка…';
    try{
      const res=await apiFetch(url);if(!res?.options)throw Error();
      const opts=res.options;
      panel.innerHTML=`<label>Когда отправлять в Telegram<select id="noticeMode"><option value="instant">Сразу</option><option value="daily">Ежедневно в 18:00</option><option value="weekly">По понедельникам в 18:00</option><option value="off">Не отправлять</option></select></label>
        <small>Время московское. Частые события объединяются. Еженедельная подборка может прийти после окончания набора.</small>
        <strong>Тихие часы · МСК</strong><div style="display:flex;gap:14px"><label>С <select id="noticeStart"></select></label><label>До <select id="noticeEnd"></select></label></div>
        <small>Одинаковые часы отключают тишину.</small>
        <label><input id="noticeRecommend" type="checkbox"> Новые подходящие проекты и проекты моего вуза</label>
        <label><input id="noticeWeekly" type="checkbox"> Недельная сводка моих проектов и кандидаты</label>
        <label><input id="noticeFavorites" type="checkbox"> Сроки и последние места в избранном</label>
        <small>Для напоминаний отправим на сервер список ID избранного с этого устройства. При отключении удалим список.</small>
        <button id="noticeSave" class="btn-primary">Сохранить</button><span role="status"></span>`;
      const field=k=>panel.querySelector('#notice'+k[0].toUpperCase()+k.slice(1));
      for(const k of ['mode','start','end']){
        const el=field(k);if(k!=='mode')for(let i=0;i<24;i++)el.add(new Option(String(i).padStart(2,'0')+':00',i));
        el.value=opts[k];el.style.cssText='display:block;min-height:44px;background:var(--bg-card);color:var(--text-main);border:1px solid #8787ab66;padding:6px;border-radius:10px;width:100%';
      }
      const flags=['weekly','recommend','favorites'];for(const k of flags)field(k).checked=!!opts[k];
      const btn=field('save'),status=panel.querySelector('[role=status]');
      btn.onclick=async()=>{
        const body={mode:field('mode').value,start:Number(field('start').value),end:Number(field('end').value)};
        for(const k of flags)body[k]=field(k).checked;
        if(body.favorites)body.ids=pxIds();
        btn.disabled=true;status.textContent='Сохранение…';
        try{const saved=await apiFetch(url,{method:'POST',body:JSON.stringify(body)});if(saved?.status!=='ok'||saved._httpOk===false)throw Error();status.textContent='Настройки сохранены';}
        catch{status.textContent='Не удалось сохранить. Попробуйте ещё раз.';}finally{btn.disabled=false;}
      };
    }catch{panel.textContent='Не удалось загрузить настройки. Откройте раздел ещё раз.';}
  }
  async function scoutPanel(pid=null, role='', offset=0, notice='') {
    const modal=document.getElementById('founderCandidatesModal');
    const panel=document.createElement('section');
    document.getElementById('founderCandidatesList').replaceChildren(panel);
    document.getElementById('candidatesModalTitle').textContent=pid?'Найти участников':'Поиск участников';
    modal.style.display='flex';modal.classList.add('active');
    panel.style.cssText='display:grid;grid-template-columns:minmax(0,1fr);gap:10px;padding:12px;overflow-wrap:anywhere';
    const add=(tag,text,root=panel)=>{const n=document.createElement(tag);n.textContent=text;root.append(n);return n;};
    const status=add('small',notice||'Загрузка…');status.setAttribute('role','status');
    const button=(label,fn,root,primary=false)=>{const n=add('button',label,root);n.className=primary?'btn-primary':'btn-secondary';n.style.minHeight='44px';n.onclick=fn;};
    const path=pid?`/api/webapp/projects/${encodeURIComponent(pid)}/scout`:'/api/webapp/scouting';
    async function send(url,body,msg){
      if(panel.inert)return;panel.inert=true;
      try{
        const res=await apiFetch(url,{method:'POST',body:JSON.stringify(body)});
        if(res?.status!=='ok'||res._httpOk===false)throw Error(typeof res?.detail==='string'?res.detail:'Действие не подтверждено');
        if(panel.isConnected)await scoutPanel(pid,role,offset,msg);
      }catch(e){panel.inert=false;status.textContent=e.message;showAppToast(e.message);}
    }
    try{
      const res=await apiFetch(path+(pid?`?offset=${offset}&role=${encodeURIComponent(role)}`:''));
      if(res?.status!=='ok')throw Error();status.textContent=notice;
      if(!pid){
        add('p','Основатели могут найти вас по проектным ролям. До вступления видны только роль, совместимость и причины совпадения. После вступления команда увидит ваше имя и доступное фото. Отключение отменит входящие предложения.');
        button(res.enabled?'Отключить поиск':'Включить поиск',()=>send(path,{enabled:!res.enabled},res.enabled?'Поиск выключен':'Поиск включён'),panel,true);
        add('h4','Прямые предложения');
        if(!res.inbox.length)add('p','Новых предложений нет');
        for(const x of res.inbox){
          add('h3',x.title);add('p',x.pitch);add('strong',`${x.role} · до ${x.expires} UTC`);
          for(const [action,label] of Object.entries({join:'Вступить в команду',decline:'Отказаться',block:'Заблокировать приглашения основателя',report:'Пожаловаться на спам и заблокировать'})){
            button(label,()=>{if(window.confirm(label+'?'))send(`${path}/${encodeURIComponent(x.id)}/${action}`,{},action==='join'?'Вы в команде':'Предложение закрыто');},panel,action==='join');
          }
        }
        return;
      }
      add('small','До 10 приглашений за 24 часа. Место не резервируется. Пропущенные кандидаты скрываются на 30 дней.');
      const select=add('select','');select.className='form-input';select.setAttribute('aria-label','Открытая роль');select.style.minHeight='44px';
      select.add(new Option('Все открытые роли',''));for(const r of res.roles)select.add(new Option(r,r));select.value=role;
      select.onchange=()=>scoutPanel(pid,select.value);
      if(!res.people.length)add('p','Нет подходящих участников');
      for(const x of res.people){
        const box=add('article','');box.style.cssText='display:grid;gap:8px;padding:14px;border:1px solid #9189cb55;border-radius:16px';
        add('strong',`${x.role} · совместимость ${x.score}%`,box);add('span',x.reasons.join(' · '),box);
        for(const action of ['invite','skip'])button(action==='invite'?'Пригласить':'Пропустить',()=>send(path,{key:x.key,role:x.role,action},action==='invite'?'Приглашение создано':'Кандидат пропущен'),box,action==='invite');
      }
      if(offset)button('Назад',()=>scoutPanel(pid,role,Math.max(0,offset-10)));
      if(res.more)button('Далее',()=>scoutPanel(pid,role,offset+10));
    }catch{status.textContent='Поиск недоступен. Проверьте, открыт ли набор, и повторите попытку.';button('Повторить',()=>scoutPanel(pid,role,offset));}
  }
  async function founderStats(id,days=14){
    const modal=document.getElementById('founderCandidatesModal');
    document.getElementById('candidatesModalTitle').textContent='Статистика проекта';
    modal.style.display='flex';modal.classList.add('active');
    const panel=document.createElement('section');
    document.getElementById('founderCandidatesList').replaceChildren(panel);
    panel.style.cssText='display:grid;grid-template-columns:minmax(0,1fr);gap:12px;padding:12px;overflow-wrap:anywhere';
    const add=(tag,text)=>{const n=document.createElement(tag);n.textContent=text;panel.append(n);return n;};
    const nav=add('div','');nav.style.cssText='display:flex;gap:6px';
    for(const n of [7,14,30]){
      const btn=document.createElement('button');nav.append(btn);btn.textContent=n+' дней';btn.dataset.period=n;
      btn.className=n===days?'btn-primary':'btn-secondary';btn.style.cssText='flex:1;padding:8px 3px;min-height:44px;font-size:13px';
      btn.setAttribute('aria-pressed',String(n===days));btn.onclick=()=>founderStats(id,n);
    }
    const label=add('h3','Загрузка…');
    try{
      const result=await apiFetch(`/api/webapp/projects/${encodeURIComponent(id)}/stats?days=${days}`);
      if(!panel.isConnected)return;
      if(result?.status!=='ok'||!result.stats)throw Error();
      const z=result.stats;label.textContent=z.title;
      const pct=(n,total)=>total?(100*n/total).toFixed(1)+'%':'—';
      const line=(name,value)=>{const row=add('div','');row.style.cssText='display:flex;justify-content:space-between;gap:8px';const k=document.createElement('span'),v=document.createElement('strong');k.textContent=name;v.textContent=value;row.append(k,v);};
      add('small','Mini App · по московскому времени');
      line('Просмотры по ссылкам',z.sources?.shared || 0);line('Из подборок',z.sources?.collection || 0);
      line('Выдано карточек',z.deliveries);line('Просмотры от 1 секунды',z.views);line('Из них по продвижению',z.sources?.boost || 0);line('Уникальные зрители',z.unique);
      line('Открыли подробнее',z.details);line('Добавления в избранное',z.saves);
      line('Зрители, подавшие заявку после просмотра',pct(z.converted,z.unique));
      add('h4','Откуда пришли просмотры');
      for(const [key,name] of Object.entries({deck:'Для вас',catalog:'Каталог',saved:'Избранное'}))line(name,z.sources[key]||0);
      add('h4','Отклики из всех каналов');line('Получено',z.applications);line('Приглашены',z.invited);line('Вступили',z.joined);line('Отклик → вступление',pct(z.joined,z.applications));
      for(const [role,n] of Object.entries(z.roles))line(role,n);
      add('h4','Динамика · просмотры / отклики');
      const max=Math.max(1,...z.daily.map(d=>d.views));
      for(const d of z.daily){line(d.date.slice(5).split('-').reverse().join('.'),`${d.views} / ${d.applications}`);const bar=add('div','');bar.style.cssText=`background:#8771ed;border-radius:4px;height:5px;width:${100*d.views/max}%`;}
      add('small','Выдача не означает просмотр. Открытия и сохранения учитываются один раз на выдачу. Просмотры до запуска статистики недоступны.');
    }catch{label.textContent='Не удалось загрузить статистику. Выберите период повторно.';}
  }
  let pxCollection='', pxSingle='', pxOpening='', pxHandled='';
  async function shareProjectLink(target,title) {
    document.getElementById('pxShareDialog')?.remove();
    const modal=document.createElement('dialog');modal.id='pxShareDialog';
    modal.innerHTML=`<strong></strong><span role="status">Создаём ссылку…</span><button class="btn-secondary" id="pxShareClose">Закрыть</button>`;
    modal.querySelector('strong').textContent=title;
    const close=modal.querySelector('button'), status=modal.querySelector('span');
    close.onclick=()=>modal.close();modal.onclose=()=>modal.remove();
    document.body.append(modal);modal.showModal();
    try {
      const res=await apiFetch('/api/webapp/projects/share',{method:'POST',body:JSON.stringify({target:String(target)})});
      if(!modal.open)return;
      if(res?.status!=='ok'||!res.url?.startsWith('https://t.me/')) {
        status.textContent=typeof res?.detail==='string'?res.detail:'Ссылка недоступна. Попробуйте ещё раз.';return;
      }
      status.textContent='Реферальная ссылка. Бонус начисляется за нового участника, а не за переход.';
      const field=document.createElement('input');field.id='pxShareUrl';field.readOnly=true;field.value=res.url;field.setAttribute('aria-label','Реферальная ссылка');
      const copy=document.createElement('button');copy.className='btn-secondary';copy.textContent='Скопировать ссылку';
      copy.onclick=async()=>{try{await navigator.clipboard.writeText(res.url);copy.textContent='Скопировано';}catch{field.focus();field.select();status.textContent='Скопируйте выделенную ссылку';}};
      const send=document.createElement('button');send.className='btn-primary';send.textContent='Отправить в Telegram';
      send.onclick=()=>{const url='https://t.me/share/url?'+new URLSearchParams({url:res.url,text:title});if(tg?.openTelegramLink)tg.openTelegramLink(url);else window.open(url,'_blank','noopener');};
      close.before(field,send,copy);
    } catch {status.textContent='Не удалось создать ссылку. Повторите попытку.';}
  }
  async function openSharedProject(token) {
    if(pxHandled===token)return;
    pxHandled=token;
    try {
      const res=await apiFetch('/api/webapp/projects/shared/'+encodeURIComponent(token));
      if(res?.status!=='ok'||!res.target)throw Error();
      const single=res.target.includes('-');
      pxSingle=pxOpening=single?res.target:'';
      pxCollection=single?'single':res.target;
      currentProjectsView='feed';switchTab('explore');await setMode('projects');
      clearStartParamFromUrl();
    } catch {pxHandled='';showAppToast('Ссылка недоступна или набор завершён');}
  }
  function pxButtons(el, p) {
    const box=document.createElement('div'); box.className='px-actions';
    box.innerHTML=`<button class="save-project">${uiIcon('bookmark').outerHTML}</button><button aria-label="Поделиться проектом"><svg viewBox="0 0 24 24" width="21" height="21" fill="none" stroke="currentColor" stroke-linecap="round" stroke-width="2"><path d="M9 10l6-4M9 14l6 4"/><circle cx="6" cy="12" r="3"/><circle cx="18" cy="5" r="3"/><circle cx="18" cy="19" r="3"/></svg></button>`;
    const [save,share]=box.children;
    save.dataset.id=String(p.id);
    const yes=pxIds().includes(save.dataset.id);
    save.setAttribute('aria-pressed',String(yes));
    save.setAttribute('aria-label',yes?'Убрать из избранного':'В избранное');
    for (const event of ['pointerdown','touchstart','mousedown','click']) box.addEventListener(event,e=>e.stopPropagation());
    save.onclick=()=>{
      const ids=new Set(pxIds()), id=save.dataset.id;
      if (!ids.delete(id)) {
        if (ids.size>=100) return showAppToast('В избранном уже 100 проектов');
        ids.add(id);
      }
      if (!pxWrite('saved',[...ids])) return;
      syncSavedAlerts();
      if(ids.has(id))projectEvent(p,'save');
      pxRefresh(); triggerHaptic('light');
      if (pxSaved && currentProjectsView==='feed') loadProjectsFeed();
      else showAppToast(ids.has(id)?'Сохранено в избранном':'Убрано из избранного');
    };
    share.onclick=()=>shareProjectLink(p.id,p.title);
    el.append(box);
  }
  function pxFacts(p) {
    const d=p.details||{};
    const count=Object.values(p.remaining||{}).reduce((a,b)=>a+Number(b),0);
    const items=[d.category,d.format,d.hours && `${d.hours} ч/нед.`,d.city,count && `Мест по ролям: ${count}`,d.deadline && `До ${String(d.deadline).split('-').reverse().join('.')}`];
    const tech=Array.isArray(d.skills)?d.skills.slice(0,5):[];
    return `<div class="px-facts">${items.filter(Boolean).map(x=>escapeHtml(String(x))).join(' · ')}${tech.length?`<div>${tech.map(x=>`<span>${escapeHtml(x)}</span>`).join('')}</div>`:''}</div>`;
  }
  function pxInit() {
    const picker=document.getElementById('pxCollection');
    picker.onchange=()=>{pxCollection=picker.value;pxSingle=pxOpening='';loadProjectsFeed();};
    document.getElementById('pxShareList').onclick=()=>shareProjectLink(pxCollection,picker.selectedOptions[0].textContent);
    const sheet=document.getElementById('pxSheet'), form=document.getElementById('pxForm');
    const apply=()=>{pxWrite('filters',pxOptions);pxRefresh();sheet.close();loadProjectsFeed();};
    document.getElementById('btnProjectsSaved').onclick=()=>setProjectsSubnavView('saved');
    document.getElementById('pxFilters').onclick=()=>{
      form.reset();
      for(const field of form.elements) if(field.name){
        if(field.type==='checkbox') field.checked=!!pxOptions[field.name];
        else {field.value=pxOptions[field.name]||''; if(field.type==='text')field.maxLength=80;}
      }
      sheet.showModal();
    };
    document.getElementById('pxClose').onclick=()=>sheet.close();
    document.getElementById('pxReset').onclick=()=>{pxOptions={};apply();};
    form.onsubmit=e=>{
      e.preventDefault();
      for(const field of form.elements) if(field.name){
        const value=field.type==='checkbox'?field.checked:field.value.trim();
        if(value) pxOptions[field.name]=value; else delete pxOptions[field.name];
      }
      apply();
    };
    document.getElementById('pxSort').onchange=e=>{pxOptions.sort=e.target.value;apply();};
    document.getElementById('pxInvites').onclick=()=>openFounderCandidatesModal(null,'','invited');
    document.getElementById('projectAlerts').onclick=projectAlerts;
    document.getElementById('scoutSettings').onclick=()=>scoutPanel();
    document.getElementById('pxOrganizations').onclick=organizations;
    document.getElementById('pxReputation').onclick=projectReputation;
    document.getElementById('pxTeams').onclick=()=>showTeams();
  }

  function setProjectsSubnavView(view) {
    if(view!=='feed')pxCollection=pxSingle=pxOpening='';
    pxSaved=view==='saved';
    if(pxSaved) view='feed';
    if(pxUser!==pxKey('filters')) {pxUser=pxKey('filters');pxOptions=pxRead('filters',{});}
    pxRefresh();
    document.getElementById('btnProjectsSaved').classList.toggle('active',pxSaved);
    currentProjectsView = view;
    triggerHaptic("light");
    document.getElementById("btnProjectsSubnavSwipe")?.classList.toggle("active", view === "swipe");
    document.getElementById("btnProjectsSubnavFeed")?.classList.toggle("active", view === "feed" && !pxSaved);
    document.getElementById("btnProjectsSubnavMy")?.classList.toggle("active", view === "my");

    const deckWrapper = document.querySelector(".deck-container");
    const careerView = document.getElementById("careerFeedView");
    const vacView = document.getElementById("careerVacanciesView");
    const netToggle = document.getElementById("careerNetworkingModeToggle");
    const projectsFeedView = document.getElementById("projectsFeedView");
    const projectsMyView = document.getElementById("projectsMyView");
    const exploreScreen = document.getElementById("screen-explore");

    if (careerView) careerView.style.display = "none";
    if (vacView) vacView.style.display = "none";
    if (netToggle) netToggle.style.display = "none";

    if (view === "swipe") {
      document.body.classList.remove("feed-view-active");
      if (deckWrapper) deckWrapper.style.display = "flex";
      if (projectsFeedView) projectsFeedView.style.display = "none";
      if (projectsMyView) projectsMyView.style.display = "none";
      if (exploreScreen) exploreScreen.style.overflowY = "hidden";
      state.feed = [];
      state.currentCardIndex = 0;
      loadFeed();
    } else if (view === "feed") {
      document.body.classList.add("feed-view-active");
      if (deckWrapper) deckWrapper.style.display = "none";
      if (projectsFeedView) projectsFeedView.style.display = "block";
      if (projectsMyView) projectsMyView.style.display = "none";
      if (exploreScreen) {
        exploreScreen.style.overflowY = "auto";
        exploreScreen.style.webkitOverflowScrolling = "touch";
      }
      loadProjectsFeed();
    } else if (view === "my") {
      document.body.classList.add("feed-view-active");
      if (deckWrapper) deckWrapper.style.display = "none";
      if (projectsFeedView) projectsFeedView.style.display = "none";
      if (projectsMyView) projectsMyView.style.display = "block";
      if (exploreScreen) {
        exploreScreen.style.overflowY = "auto";
        exploreScreen.style.webkitOverflowScrolling = "touch";
      }
      loadMyProjects();
    }
  }

  async function setMode(targetMode, syncServer = true) {
    if (!["dating", "career", "projects"].includes(targetMode)) {
      targetMode = "dating";
    }

    try {
      localStorage.setItem("studmatch_mode", targetMode);
    } catch (e) {}

    // 1. Мгновенное визуальное переключение пилюль (Optimistic UI)
    updateModeButtons(targetMode);
    if(syncServer)guide?.hint(targetMode);
    if (syncServer) {
      triggerHaptic("medium");
    }

    if (state.currentUser) {
      state.currentUser.mode = targetMode;
    }

    // Мгновенное обновление текста и иконки режима в профиле
    document.getElementById("profileModeLabel")?.replaceChildren(modeIcon(targetMode), " " + modeName(targetMode));
    document.getElementById("profileModeStat")?.replaceChildren(modeIcon(targetMode));


    if (syncServer) {
      try {
        const res = await apiFetch("/api/webapp/profile/mode", {
          method: "POST",
          body: JSON.stringify({ mode: targetMode }),
        });
        if (res && res.status === "ok" && state.currentUser) {
          state.currentUser.mode = res.mode;
        }
      } catch (e) {
        console.warn("Set mode API warning:", e);
      }
    }

    const brandTitle = document.querySelector(".header-brand .brand-title");
    const careerSubnav = document.getElementById("careerSubnavToggle");
    const projectsSubnav = document.getElementById("projectsSubnavToggle");
    const exploreScreen = document.getElementById("screen-explore");
    const deckWrapper = document.querySelector(".deck-container");
    const careerView = document.getElementById("careerFeedView");
    const vacView = document.getElementById("careerVacanciesView");
    const netToggle = document.getElementById("careerNetworkingModeToggle");
    const projectsFeedView = document.getElementById("projectsFeedView");
    const projectsMyView = document.getElementById("projectsMyView");

    if (targetMode === "career") {
      document.body.classList.add("career-theme");
      document.body.classList.remove("projects-theme");
      if (brandTitle) brandTitle.textContent = "StudMatch";
      if (careerSubnav) careerSubnav.style.display = "flex";
      if (projectsSubnav) projectsSubnav.style.display = "none";
      if (projectsFeedView) projectsFeedView.style.display = "none";
      if (projectsMyView) projectsMyView.style.display = "none";
      setCareerSubnavView(currentCareerView || "vacancies");
    } else if (targetMode === "projects") {
      document.body.classList.add("projects-theme");
      document.body.classList.remove("career-theme");
      if (brandTitle) brandTitle.textContent = "StudMatch";
      if (careerSubnav) careerSubnav.style.display = "none";
      if (netToggle) netToggle.style.display = "none";
      if (vacView) vacView.style.display = "none";
      if (projectsSubnav) projectsSubnav.style.display = "flex";
      if (careerView) careerView.style.display = "none";
      setProjectsSubnavView(currentProjectsView || "swipe");
    } else {
      document.body.classList.remove("career-theme");
      document.body.classList.remove("projects-theme");
      document.body.classList.remove("feed-view-active");
      if (brandTitle) brandTitle.textContent = "StudMatch";
      if (careerSubnav) careerSubnav.style.display = "none";
      if (netToggle) netToggle.style.display = "none";
      if (vacView) vacView.style.display = "none";
      if (projectsSubnav) projectsSubnav.style.display = "none";
      if (careerView) careerView.style.display = "none";
      if (projectsFeedView) projectsFeedView.style.display = "none";
      if (projectsMyView) projectsMyView.style.display = "none";
      if (deckWrapper) deckWrapper.style.display = "flex";
      if (exploreScreen) exploreScreen.style.overflowY = "hidden";
      state.feed = [];
      state.currentCardIndex = 0;
      await loadFeed();
    }

    const storiesRow = document.getElementById("storiesRow");
    if (storiesRow) {
      storiesRow.style.display = (targetMode === "dating" && state.activeTab === "explore") ? "flex" : "none";
    }

    if (state.activeTab === "matches") {
      loadMatches();
    }
  }

  async function toggleMode() {
    if (!state.currentUser) return;
    const modes = ["dating", "career", "projects"];
    const curIdx = modes.indexOf(state.currentUser.mode);
    const nextMode = modes[(curIdx + 1) % modes.length];
    await setMode(nextMode);
  }

  let isFetchingMore = false;

  // 3. Загрузка ленты свайпов (Feed)
  // Две быстрые смены фильтра могут попасть в одно секундное окно ленты.
  // Повторяем только чтение, один раз и лишь пока запрос актуален.
  async function fetchFeedPage(url, isCurrent) {
    const data = await apiFetch(url);
    if (data?.httpStatus !== 429 || !isCurrent()) return data;
    await new Promise(resolve => setTimeout(resolve, 1100));
    return isCurrent() ? apiFetch(url) : null;
  }

  const reviewSkippedBtn = document.getElementById("reviewSkippedBtn");
  reviewSkippedBtn.addEventListener("click", () => loadFeed(true));
  document.getElementById("projectsDeckBtn").onclick = () => setMode("projects");
  function openCampus() {
    const owner = state.currentUser?.id;
    if (!owner || document.getElementById('campusDialog')) return;
    const dialog = document.createElement('dialog');
    dialog.id = 'campusDialog';
    dialog.setAttribute('aria-labelledby','campusTitle');
    dialog.style.cssText = 'box-sizing:border-box;width:min(92vw,400px);max-height:86dvh;margin:auto;padding:20px;overflow-wrap:anywhere;border:none;border-radius:24px;background:var(--bg-card,#fff);color:var(--text-main,#201737)';
    dialog.innerHTML = `<h2 id="campusTitle">Мой университет</h2><section aria-live="polite"></section>
      <button id="campusRetry" hidden>Повторить</button><button id="campusEdit" hidden>Выбрать вуз</button>
      <button id="campusInvite" hidden>Пригласить однокурсников</button><button id="campusClose">Закрыть</button>`;
    const [retry,edit,invite,close] = dialog.querySelectorAll('button');
    for (const btn of [retry,edit,invite,close]) btn.style.cssText = 'width:100%;min-height:46px;padding:10px;margin-top:8px;border-radius:14px;font:inherit;border:0;background:#6635b9;color:white';
    close.style.background = 'transparent';
    close.style.color = 'inherit';
    const body = dialog.querySelector('section');
    const current = () => dialog.isConnected && dialog.open && owner === state.currentUser?.id;
    close.onclick = () => dialog.close();
    dialog.onclose = () => dialog.remove();
    invite.onclick = () => { if (current()) { dialog.close(); openInviteSheet(); } };
    edit.onclick = () => {
      if (!current()) return;
      dialog.close();
      if (needsStudentSignup(state.currentUser)) openSignup();
      else openProfileEditModal();
    };
    async function load() {
      retry.hidden = true;
      body.textContent = 'Загружаем данные вуза…';
      try {
        const res = await apiFetch('/api/webapp/campus/growth');
        if (!current()) return;
        if (!res?._httpOk || res.campus === undefined) throw new Error();
        const c = res.campus;
        if (!c) {
          body.textContent = 'Укажи действующий вуз в анкете, чтобы увидеть свой кампус.';
          edit.hidden = false;
          return;
        }
        body.replaceChildren();
        const line = (tag,text) => {
          const el = document.createElement(tag);
          el.textContent = text;
          body.append(el);
          return el;
        };
        line('strong',`${c.name} · ${c.city}`);
        line('p',`Уровень ${c.level} · ${c.title}`).style.cssText = 'background:linear-gradient(110deg,#5d39bf,#943182);color:white;padding:16px;border-radius:16px;font-weight:650';
        if (c.total === null) {
          line('p','Пока в кампусе меньше 10 заполненных анкет, мы скрываем точные показатели.');
        } else {
          for (const [label,n] of [['Заполненные анкеты',c.total],['Активны за 7 дней',c.active],['Новые за 7 дней',c.new],['Проекты с открытым набором',c.projects]]) {
            const row = line('div',label);
            row.style.cssText = 'display:flex;justify-content:space-between;gap:12px;padding:8px 0';
            const value = document.createElement('b');
            value.textContent = n;
            row.append(value);
          }
          if (c.next) {
            const bar = line('progress','');
            bar.max = c.next;
            bar.value = c.active;
            bar.setAttribute('aria-label','Активные студенты до следующего уровня');
            bar.style.cssText = 'width:100%;accent-color:#8246da';
            line('div',`До следующего уровня: ещё ${c.next-c.active} активных участников`);
          } else line('p','Ваш кампус достиг высшего уровня!');
        }
        line('p','Уровень зависит от активности за последние 7 дней. Скрытый онлайн не учитывается.');
        invite.hidden = false;
      } catch {
        if (!current()) return;
        body.textContent = 'Не удалось загрузить кампус.';
        retry.hidden = false;
      }
    }
    retry.onclick = load;
    document.body.append(dialog);
    dialog.showModal();
    load();
  }

  function openInviteSheet() {
    const owner = state.currentUser?.id;
    if (!owner || document.getElementById('inviteSheet')) return;
    const sheet = document.createElement('dialog');
    sheet.id = 'inviteSheet';
    sheet.setAttribute('aria-labelledby','inviteHeading');
    sheet.style.cssText = 'box-sizing:border-box;width:min(92vw,390px);max-height:85dvh;margin:auto;padding:22px;border:none;border-radius:24px;background:var(--bg-card,#fff);color:var(--text-main,#201737)';
    sheet.innerHTML = `<h2 id="inviteHeading">Пригласи друзей</h2>
      <p>Отправь личную ссылку другу, который ещё не зарегистрировался в StudMatch.</p>
      <input id="inviteAddress" aria-label="Личная ссылка" readonly hidden style="width:100%;box-sizing:border-box;padding:12px;border-radius:12px;font-size:16px">
      <p role="status" aria-live="polite"></p>
      <button id="inviteShare" hidden>Отправить в Telegram</button>
      <button id="inviteCopy" hidden>Скопировать ссылку</button>
      <button id="inviteRetry" hidden>Повторить</button>
      <button id="inviteClose">Закрыть</button>`;
    const [share,copy,retry,close] = sheet.querySelectorAll('button');
    for (const btn of [share,copy,retry,close]) btn.style.cssText = 'width:100%;min-height:46px;margin-top:8px;border-radius:14px;font:inherit;border:0;background:#6635b9;color:white';
    close.style.background = 'transparent';
    close.style.color = 'inherit';
    const field = sheet.querySelector('input');
    const status = sheet.querySelector('[role=status]');
    close.onclick = () => sheet.close();
    sheet.onclose = () => sheet.remove();
    const current = () => sheet.open && sheet.isConnected && state.currentUser?.id === owner;
    async function load() {
      retry.hidden = true;
      status.textContent = 'Получаем ссылку…';
      try {
        const res = await apiFetch('/api/webapp/invite',{method:'POST'});
        if (!current()) return;
        if (!res?._httpOk || !/^https:\/\/t\.me\/[a-zA-Z0-9_]+\?start=iv_[\w-]{24}$/.test(res.url)) throw new Error();
        field.value = res.url;
        share.hidden = copy.hidden = field.hidden = false;
        if (res.matrix) window.inviteCards?.(copy, res.matrix, current);
        status.textContent = '';
      } catch {
        if (!current()) return;
        status.textContent = 'Не удалось получить ссылку. Попробуй ещё раз.';
        retry.hidden = false;
      }
    }
    copy.onclick = async () => {
      if (!current()) return;
      try {
        await navigator.clipboard.writeText(field.value);
        status.textContent = 'Ссылка скопирована';
      } catch {
        if (!current()) return;
        field.focus();
        field.select();
        status.textContent = 'Ссылка выделена. Скопируй её вручную.';
      }
    };
    share.onclick = () => {
      if (!current()) return;
      const query = new URLSearchParams({url:field.value,text:'Присоединяйся к StudMatch!'});
      const link = `https://t.me/share/url?${query}`;
      if (window.Telegram?.WebApp?.openTelegramLink) window.Telegram.WebApp.openTelegramLink(link);
      else window.open(link, '_blank', 'noopener');
    };
    const stats = document.createElement('section');
    stats.id = 'inviteStats';
    stats.setAttribute('aria-live','polite');
    stats.style.cssText = 'margin-top:16px;line-height:1.55;overflow-wrap:anywhere';
    close.before(stats);
    async function refreshStats() {
      stats.textContent = 'Загружаем статистику…';
      try {
        const data = await apiFetch('/api/webapp/invite/stats');
        if (!current()) return;
        const {invited,registered,credits,history} = data;
        if (!data._httpOk || ![invited,registered,credits].every(n=>Number.isSafeInteger(n)&&n>=0) || registered>invited || !Array.isArray(history)) throw new Error();
        stats.replaceChildren();
        const line = (tag,text) => {
          const el = document.createElement(tag);
          el.textContent = text;
          stats.append(el);
          return el;
        };
        line('strong','Твои приглашения');
        line('div',`Зарегистрировались: ${registered} из ${invited}`);
        if (invited) {
          const bar = line('progress','');
          bar.setAttribute('aria-label','Завершённые регистрации');
          bar.max = invited;
          bar.value = registered;
          bar.style.cssText = 'width:100%;accent-color:#8246da';
        }
        line('div',`Начислено за приглашения: ${credits} 🎓`);
        line('p','Следующая награда: 50 🎓 и 3 суперлайка, когда новый друг зарегистрируется по твоей ссылке.');
        const badges = data.badges;
        if (badges?.items?.length) {
          const box = line('details','');
          box.id = 'inviteBadges';
          box.style.cssText = 'background:rgba(143,91,224,.11);border-radius:16px;padding:4px 12px 12px;margin:12px 0';
          const head = document.createElement('summary');
          head.style.cssText = 'cursor:pointer;font-weight:650;min-height:44px;padding-top:10px';
          head.textContent = `Достижения · ${badges.items.filter(b=>b.earned).length} из ${badges.items.length}`;
          const caption = document.createElement('div');
          const next = badges.items.find(b=>!b.earned);
          caption.textContent = next ? `До «${next.name}» — ${registered} из ${next.goal} регистраций. Осталось: ${badges.remaining}` : 'Все достижения открыты!';
          const list = document.createElement('ul');
          list.style.cssText = 'list-style:none;padding:0;margin:0';
          for (const badge of badges.items) {
            const item = document.createElement('li');
            item.dataset.earned = String(badge.earned);
            item.style.cssText = 'padding:9px 0;border-top:1px solid rgba(140,110,180,.25)';
            item.textContent = `${badge.earned ? '✓ ' : ''}${badge.name} · ${badge.goal}`;
            if (badge.earned) item.style.fontWeight = '700';
            list.append(item);
          }
          caption.style.cssText = 'font-weight:400;font-size:14px;margin:6px 0';
          head.append(caption);
          box.append(head,list);
        }
        if (history.length) {
          line('strong','Последние начисления зачётов');
          for (const row of history) line('div',`${row.date.split('-').reverse().join('.')} · +${row.amount} 🎓`);
        }
      } catch {
        if (!current()) return;
        stats.textContent = 'Не удалось загрузить статистику.';
        const again = retry.cloneNode(false);
        again.id = 'statsRetry';
        again.hidden = false;
        again.textContent = 'Обновить статистику';
        again.onclick = refreshStats;
        stats.append(again);
      }
    }
    retry.onclick = load;
    document.body.append(sheet);
    sheet.showModal();
    load();
    refreshStats();
  }

  document.getElementById('inviteDeckBtn').onclick = async function () {
    const owner = state.currentUser?.id;
    this.disabled = true;
    try {
      const res = await apiFetch('/api/webapp/invite', {method:'POST'});
      if (state.currentUser?.id !== owner) return;
      if (!res?._httpOk || !res.url) throw new Error();
      const query = new URLSearchParams({url:res.url,text:'Присоединяйся к StudMatch!'});
      const link = `https://t.me/share/url?${query}`;
      if (window.Telegram?.WebApp?.openTelegramLink) window.Telegram.WebApp.openTelegramLink(link);
      else window.open(link, '_blank', 'noopener');
    } catch {
      showAppToast('Не удалось получить приглашение. Попробуйте ещё раз.');
    } finally { this.disabled = false; }
  };
  const viewedIds = new Set();
  let reviewingSkipped = false;
  let skippedInPass = false;

  function invalidateDeck() {
    feedRequestSeq++;
    isFetchingMore = false;
    state.isSwiping = false;
    activeCardDragAbortController?.abort();
    deckContainer.replaceChildren();
    deckEmpty.style.display = "none";
  }

  function checkFeed(data, field, fallback) {
    if (!Array.isArray(data?.[field]) || data.ok === false || data._httpOk === false || ['error', 'failed'].includes(data.status)) {
      throw Object.assign(new Error(feedMessage(data, fallback)), {response: data});
    }
  }

  function feedError(container, error, fallback, retry) {
    const response = error?.response;
    const kind = !navigator.onLine ? 'offline' : response?.httpStatus === 429 ? 'limited' : 'error';
    uxState(container, kind, response ? error.message : fallback, retry);
    uxPanels.get(container).readOnly = true;
  }

  function loadFeed(review = false) {
    invalidateDeck();
    reviewingSkipped = review && state.currentUser?.mode !== "projects";
    viewedIds.clear();
    skippedInPass = false;
    state.feed = [];
    state.currentCardIndex = 0;
    return fetchMoreCards();
  }

  const expandCampus = document.getElementById('expandCampusBtn');
  expandCampus.onclick = async () => {
    if (expandCampus.disabled) return;
    const seq = feedRequestSeq;
    expandCampus.disabled = true;
    try {
      const res = await apiFetch('/api/webapp/filters', {
        method:'POST', body:JSON.stringify({university_id:null})
      });
      if (seq !== feedRequestSeq) return;
      if (!res?._httpOk || res.status !== 'ok') throw new Error('filters');
      await loadFeed();
    } catch {
      if (seq === feedRequestSeq) showAppToast('Не удалось подтвердить изменение. Проверьте фильтры.');
    } finally { expandCampus.disabled = false; }
  };

  function showDeckEnd(projects, data) {
    const campus = !projects && Boolean(data.campus_filter);
    const review = !projects && !reviewingSkipped && (data.can_review ?? skippedInPass);
    const filters = document.getElementById('changeFiltersDeckBtn');
    const rewind = document.getElementById('rewindDeckEmptyBtn');
    const credits = shopState.overview?.rewind_count ?? state.currentUser?.rewind_count ?? 0;
    rewind.hidden = projects || !viewedIds.size || !skippedInPass || credits < 1;
    document.getElementById('emptyRewindCount').textContent = credits;
    reviewSkippedBtn.hidden = !review;
    expandCampus.hidden = !campus;
    filters.hidden = projects || (campus && review);
    for (const button of [filters,reviewSkippedBtn,expandCampus,rewind]) {
      const primary = button === (review ? reviewSkippedBtn : campus ? expandCampus : filters);
      button.classList.toggle('btn-primary', primary);
      button.classList.toggle('btn-secondary', !primary);
    }
    document.getElementById('inviteDeckBtn').hidden = projects;
    document.getElementById('projectsDeckBtn').hidden = projects || campus;
    document.getElementById('emptyCatalogBtn').hidden = !projects;
    document.getElementById('emptyCreateBtn').hidden = !projects;
    deckEmpty.querySelector('.deck-empty-title').textContent = projects ? 'Новых рекомендаций пока нет'
      : reviewingSkipped ? 'Пропущенных анкет больше нет'
      : campus ? 'В выбранном вузе нет новых анкет'
      : viewedIds.size ? 'Новые анкеты закончились' : 'Пока нет подходящих анкет';
    deckEmpty.querySelector('.deck-empty-desc').textContent = projects
      ? 'Посмотрите команды в каталоге или соберите свою. История просмотров сохранится.'
      : campus
      ? 'Можно искать во всех вузах. Ваш вуз в анкете и остальные фильтры не изменятся.'
      : review ? 'Можно ещё раз посмотреть пропущенные анкеты. История сохранится.'
      : 'Попробуйте изменить фильтры или загляните позже.';
    deckEmpty.style.display = 'flex';
  }

  async function fetchMoreCards() {
    if (isFetchingMore) return;
    const seq = feedRequestSeq;
    const mode = state.currentUser?.mode;
    const projects = mode === "projects";
    const current = () => seq === feedRequestSeq && mode === state.currentUser?.mode;
    const index = state.currentCardIndex;
    const params = new URLSearchParams();
    if (reviewingSkipped) params.set("skipped_only", "true");
    if (!projects) {
      const queuedIds = state.feed.slice(index).map(item => String(item.user_id));
      const excluded = [...new Set([...viewedIds, ...queuedIds])].slice(-100);
      if (excluded.length) params.set("exclude_ids", excluded.join(","));
    }
    const url = projects ? "/api/webapp/projects/feed" : "/api/webapp/feed" + (params.size ? `?${params}` : "");
    isFetchingMore = true;
    if (index >= state.feed.length) uxState(deckContainer, "loading", "Загружаем ленту…");
    try {
      const data = await fetchFeedPage(url, current);
      if (!current()) return;
      const items = projects ? data?.projects : data?.profiles;
      checkFeed(data, projects ? 'projects' : 'profiles', 'Не удалось загрузить ленту');
      uxState(deckContainer, 'ready');
      // Recheck the live queue: a swipe may have finished during this read.
      const key = item => String(projects ? item.id : item.user_id);
      const remaining = state.feed.slice(state.currentCardIndex);
      const queued = new Set(remaining.map(key));
      const fresh = items.filter(item => {
        const id = key(item);
        if (queued.has(id) || viewedIds.has(id)) return false;
        queued.add(id);
        return true;
      });
      if (fresh.length) {
        state.feed.push(...(projects ? fresh.map(p => ({ ...p, is_project: true })) : fresh));
        // Never replace a live card mid-drag or during its exit animation.
        if (!remaining.length) renderCardStack();
      } else if (!remaining.length && index === state.currentCardIndex) {
        showDeckEnd(projects, data);
      }
    } catch (err) {
      if (!current() || state.currentCardIndex < state.feed.length) return;
      feedError(deckContainer, err, 'Не удалось загрузить ленту', () => fetchMoreCards());
    } finally {
      if (current()) {
        isFetchingMore = false;
        if (index !== state.currentCardIndex && state.currentCardIndex === state.feed.length) fetchMoreCards();
      }
    }
  }

  function observeTopCard(card, item, signal) {
    if (!item.view_token || item.viewSent || signal.aborted) return;
    let since = null, last = 0;
    const reset = () => { since = null; };
    document.addEventListener('visibilitychange', reset, {signal});
    const timer = setInterval(() => {
      if (!card.isConnected || item.viewSent) { clearInterval(timer); return; }
      const now = performance.now();
      if (now - last > 350) reset();
      last = now;
      if (document.hidden || state.isSwiping || state.activeTab !== 'explore' ||
          card !== deckContainer.lastElementChild || window.Telegram?.WebApp?.isActive === false) return reset();
      const box = card.getBoundingClientRect();
      if (!box.width || !box.height) return reset();
      // A majority of sample points must be visible, not covered by a sheet or tutorial.
      let visible = 0;
      for (const x of [.2, .5, .8]) for (const y of [.2, .5, .8]) {
        if (card.contains(document.elementFromPoint(box.left + x * box.width, box.top + y * box.height))) visible++;
      }
      if (visible < 5) return reset();
      since ??= now;
      if (now - since < 1000) return;
      clearInterval(timer);
      item.viewSent = true;
      const report = async () => {
        for (let attempt = 0; attempt < 2; attempt++) {
          try {
            const res = await apiFetch('/api/webapp/card-view', {method:'POST', keepalive:true,
              body: JSON.stringify({token:item.view_token})});
            if (res?.status === 'ok' || res?.httpStatus === 403) return;
          } catch (_) { /* Retry only the idempotent view event. */ }
          if (!attempt) await new Promise(resolve => setTimeout(resolve, 1200));
        }
      };
      void report();
    }, 100);
    signal.addEventListener('abort', () => clearInterval(timer), {once:true});
  }

  function renderCardStack() {
    if (activeCardDragAbortController) {
      try { activeCardDragAbortController.abort(); } catch (e) {}
      activeCardDragAbortController = null;
    }
    deckContainer.innerHTML = "";

    const remaining = state.feed.slice(state.currentCardIndex);
    if (remaining.length === 0) {
      if (!isFetchingMore) {
        fetchMoreCards();
      }
      return;
    }
    deckEmpty.style.display = "none";

    // Рендерим до 3 карточек в стеке
    const visibleCards = remaining.slice(0, preferences.saver ? 1 : 3).reverse();
    visibleCards.forEach((item, index) => {
      const isTop = index === visibleCards.length - 1;
      const cardEl = (item.is_project || state.currentUser?.mode === "projects")
        ? createProjectCardElement(item, isTop)
        : createCardElement(item, isTop);
      deckContainer.appendChild(cardEl);

      if (isTop) {
        initCardDrag(cardEl, item);
        if (activeCardDragAbortController) observeTopCard(cardEl, item, activeCardDragAbortController.signal);
      }
    });
  }

  // 4. Создание DOM элемента карточки с каруселью фото и кнопками Figma
  function createCardElement(profile, isTop) {
    const card = document.createElement("div");
    card.className = "swipe-card";
    card.dataset.userId = profile.user_id;

    const photos = profile.photos && profile.photos.length > 0
      ? profile.photos
      : ["/static/webapp/assets/default_avatar.jpg"];

    card.dataset.photoIndex = "0";

    const isCareer = state.currentUser?.mode === "career";
    if (isCareer) {
      card.classList.add("career-card-swipe");
    }

    const verifiedBadge = profile.is_verified ? '<span class="card-badge verified"><img class="sm-icon" src="/static/webapp/icons/verified.svg" alt="Вуз подтверждён" /> ВУЗ</span>' : "";
    const premiumBadge = profile.is_premium ? '<span class="card-badge premium"><img class="sm-icon sm-symbol" src="/static/webapp/icons/premium.svg" alt="" /> VIP</span>' : "";
    const frameCode = profile.equipped_frame;
    let frameBadgeHtml = "";
    if (frameCode === "frame_gold") {
      card.classList.add("frame-gold");
      frameBadgeHtml = '<span class="card-badge frame-gold-badge"><img class="sm-icon sm-symbol" src="/static/webapp/icons/crown.svg" alt="" /> Отличник</span>';
    } else if (frameCode === "frame_headman") {
      card.classList.add("frame-headman");
      frameBadgeHtml = '<span class="card-badge frame-headman-badge"><img class="sm-icon" src="/static/webapp/icons/faculty.svg" alt="" /> Староста</span>';
    } else if (frameCode === "frame_neon") {
      card.classList.add("frame-neon");
      frameBadgeHtml = '<span class="card-badge frame-neon-badge"><img class="sm-icon sm-symbol" src="/static/webapp/icons/bolt.svg" alt="" /> Неон</span>';
    } else if (frameCode === "frame_fire") {
      card.classList.add("frame-fire");
      frameBadgeHtml = '<span class="card-badge frame-fire-badge"><img class="sm-icon" src="/static/webapp/icons/streak.svg" alt="" /> Пламя</span>';
    }

    const streakBadgeHtml = (profile.is_streak_society || (profile.streak_days && profile.streak_days >= 7))
      ? `<span class="card-badge streak-society-badge" title="Клуб ударников: серия ${profile.streak_days} дн."><img class="sm-icon" src="/static/webapp/icons/streak.svg" alt="" /> ${profile.streak_days} дн.</span>`
      : "";
    const yearStr = profile.year ? `${profile.year} курс` : "";
    const univStr = profile.university_short || profile.university || "";

    const tagsHtml = (profile.tags || [])
      .slice(0, 3)
      .map((t) => `<span class="card-tag">${catalogIconHTML(t.emoji)} ${escapeHtml(t.name)}</span>`)
      .join("");

    // Stories indicator bars
    const barsHtml = photos.length > 1
      ? `<div class="card-stories-bars">
           ${photos.map((_, i) => `<div class="story-bar ${i === 0 ? "active" : ""}"></div>`).join("")}
         </div>`
      : "";

    // Career specifics
    let careerSub = "";
    let careerSkillsHtml = "";
    let careerPortfolioBtn = "";
    if (isCareer) {
      careerSub = `
        <div style="display:flex;align-items:center;gap:6px;flex-wrap:wrap;margin:4px 0;">
          ${profile.career_work_format ? `<span class="career-badge-format">${uiIcon("online").outerHTML} ${escapeHtml(profile.career_work_format)}</span>` : ""}
          ${profile.major ? `<span style="font-size:12px;font-weight:700;color:#93C5FD;"><img class="sm-icon" src="/static/webapp/icons/faculty.svg" alt="" /> ${escapeHtml(profile.major)}</span>` : ""}
        </div>
      `;
      if (profile.career_custom_skills) {
        const skillsList = profile.career_custom_skills.split(",").map((s) => s.trim()).filter(Boolean);
        if (skillsList.length > 0) {
          careerSkillsHtml = `
            <div class="career-skills-chips" style="margin:4px 0;">
              ${skillsList.slice(0, 4).map((s) => `<span class="career-skill-chip">#${escapeHtml(s)}</span>`).join("")}
            </div>
          `;
        }
      }
      const safeCardPortfolioUrl = safeUrl(profile.career_portfolio_url, false);
      if (safeCardPortfolioUrl) {
        careerPortfolioBtn = `
          <a href="${escapeHtml(safeCardPortfolioUrl)}" target="_blank" rel="noopener noreferrer" class="career-portfolio-link" style="margin:4px 0;display:inline-flex;" onclick="event.stopPropagation();">
            ${uiIcon("link").outerHTML} Резюме / Портфолио →
          </a>
        `;
      }
    } else if (profile.career_skills && profile.career_skills.length > 0) {
      careerSub = `<div class="card-subtext" style="color:#A8A5FF;"><img class="sm-icon" src="/static/webapp/icons/career.svg" alt="" /> Карьерная анкета</div>`;
    }

    const photosMeta = profile.photos_meta || photos.map((p, i) => ({ url: p, is_private: false, index: i }));

    card.innerHTML = `
      ${barsHtml}
      <img src="${photos[0]}" class="card-photo-bg" alt="${escapeHtml(profile.name)}" data-gallery-photo />
      <div class="photo-private-overlay" style="display: none;">
        <div class="photo-private-lock-icon">${uiIcon("lock").outerHTML}</div>
        <div class="photo-private-text">Фото скрыто автором</div>
        <div class="photo-private-subtext">Станет доступно после взаимного мэтча</div>
      </div>
      <div class="card-gradient-overlay"></div>

      <!-- Tap zones for photo carousel -->
      <div class="card-tap-left"></div>
      <div class="card-tap-right"></div>

      <div class="stamp like-stamp">${isCareer ? "КОНТАКТ" : "ЛАЙК"}</div>
      <div class="stamp nope-stamp">ПРОПУСК</div>
      <div class="stamp super-stamp">${isCareer ? "ЗВЕЗДА" : "СУПЕРЛАЙК"}</div>

      <div class="card-top-bar" style="margin-top: ${photos.length > 1 ? "14px" : "0"};">
        <div class="card-tags-top">
          ${verifiedBadge}
          ${premiumBadge}
          ${streakBadgeHtml}
          ${frameBadgeHtml}
        </div>
        <div class="card-rating-badge">
          <img class="sm-icon" src="/static/webapp/icons/rating.svg" alt="" /> <span>${profile.rating_score || 0}</span>
        </div>
      </div>

      <div class="card-info-bottom">
        <div class="card-title-row">
          <span class="card-name">${escapeHtml(profile.name)}</span>
          ${profile.age && !isCareer ? `<span class="card-age">${profile.age}</span>` : ""}
          <button class="action-btn info" data-action="info" title="Подробнее" style="margin-left:auto;">ℹ️</button>
        </div>
        ${careerSub}
        <div class="card-subtext">
          ${[univStr && `<img class="sm-icon" src="/static/webapp/icons/university.svg" alt="" /> ${escapeHtml(univStr)}`, yearStr].filter(Boolean).join(" • ")}
        </div>
        ${careerSkillsHtml || tagsHtml ? `<div class="card-tags">${careerSkillsHtml || tagsHtml}</div>` : ""}
        ${(profile.career_goal || profile.goal) ? `<p class="card-bio">${escapeHtml(profile.career_goal || profile.goal)}</p>` : ""}
        ${careerPortfolioBtn}

        <!-- Action Buttons (Balanced Layout with Rewind «Шпора») -->
        <div class="card-actions-row">
          <button class="action-btn rewind" data-action="rewind" title="Шпора (Откатить свайп) [Backspace]" aria-label="Откатить свайп">
            <svg class="action-btn-icon" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
              <path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/>
              <path d="M3 3v5h5"/>
            </svg>
            <span class="rewind-badge-count" id="rewindBadgeCount">${(shopState?.overview?.rewind_count !== undefined ? shopState.overview.rewind_count : (state.currentUser?.rewind_count || 0))}</span>
          </button>
          <button class="action-btn dislike" data-action="skip" title="Пропустить [←]" aria-label="Пропустить">
            <svg class="action-btn-icon" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#18181B" stroke-width="3" stroke-linecap="round">
              <line x1="18" y1="6" x2="6" y2="18"></line>
              <line x1="6" y1="6" x2="18" y2="18"></line>
            </svg>
          </button>
          <button class="action-btn superlike" data-action="superlike" title="Суперлайк [↑]" aria-label="Суперлайк">
            <svg class="action-btn-icon" width="22" height="22" viewBox="0 0 24 24" fill="white">
              <path d="M12 2.5L15.09 8.76L22 9.77L17 14.64L18.18 21.5L12 18.25L5.82 21.5L7 14.64L2 9.77L8.91 8.76L12 2.5Z"/>
            </svg>
          </button>
          <button class="action-btn like ${isCareer ? 'career-like' : ''}" data-action="like" title="${isCareer ? 'Предложить проект' : 'Нравится'} [→]" aria-label="Лайк">
            ${uiIcon(isCareer ? "career" : "likes").outerHTML}
          </button>
        </div>
      </div>
    `;

    // Обработка кликов по левой/правой зоне для переключения фото
    const tapLeft = card.querySelector(".card-tap-left");
    const tapRight = card.querySelector(".card-tap-right");
    const photoImg = card.querySelector(".card-photo-bg");
    const storyBars = card.querySelectorAll(".story-bar");
    const privateOverlay = card.querySelector(".photo-private-overlay");

    const updateCardPhoto = (idx) => {
      const meta = photosMeta[idx] || { is_private: false };
      photoImg.src = photos[idx];
      storyBars.forEach((bar, i) => bar.classList.toggle("active", i <= idx));
      if (meta.is_private) {
        photoImg.classList.add("photo-private");
        if (privateOverlay) privateOverlay.style.display = "flex";
      } else {
        photoImg.classList.remove("photo-private");
        if (privateOverlay) privateOverlay.style.display = "none";
      }
    };

    if (tapLeft && tapRight && photos.length > 1) {
      tapLeft.addEventListener("click", (e) => {
        e.stopPropagation();
        let idx = parseInt(card.dataset.photoIndex || "0", 10);
        if (idx > 0) {
          idx--;
          card.dataset.photoIndex = idx.toString();
          updateCardPhoto(idx);
          triggerHaptic("light");
        }
      });

      tapRight.addEventListener("click", (e) => {
        e.stopPropagation();
        let idx = parseInt(card.dataset.photoIndex || "0", 10);
        if (idx < photos.length - 1) {
          idx++;
          card.dataset.photoIndex = idx.toString();
          updateCardPhoto(idx);
          triggerHaptic("light");
        }
      });
    }

    // Кнопки действий
    card.querySelectorAll(".action-btn").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const action = btn.dataset.action;
        if (action === "info") {
          openDetailsSheet(profile);
        } else if (action === "superlike") {
          openSuperlikeModal(profile);
        } else if (action === "rewind") {
          triggerRewindSwipe();
        } else {
          handleSwipeAction(profile, action);
        }
      });
    });

    return card;
  }

  // 5. Сенсорный свайп-движок (Touch & Mouse Drag)
  function initCardDrag(card, profile) {
    let startX = 0;
    let startY = 0;
    let currentX = 0;
    let currentY = 0;
    let isDragging = false;

    const likeStamp = card.querySelector(".like-stamp");
    const nopeStamp = card.querySelector(".nope-stamp");
    const superStamp = card.querySelector(".super-stamp");

    const dislikeBtn = card.querySelector(".action-btn.dislike");
    const superlikeBtn = card.querySelector(".action-btn.superlike");
    const likeBtn = card.querySelector(".action-btn.like");

    function onStart(e) {
      if (state.isSwiping) return;
      isDragging = true;
      const clientX = e.touches ? e.touches[0].clientX : e.clientX;
      const clientY = e.touches ? e.touches[0].clientY : e.clientY;
      startX = clientX;
      startY = clientY;
      card.style.transition = "none";
    }

    function onMove(e) {
      if (!isDragging) return;
      const clientX = e.touches ? e.touches[0].clientX : e.clientX;
      const clientY = e.touches ? e.touches[0].clientY : e.clientY;
      currentX = clientX - startX;
      currentY = clientY - startY;

      const rotate = Math.max(-16, Math.min(16, currentX * 0.075));
      card.style.transform = `translate(${currentX}px, ${currentY}px) rotate(${rotate}deg)`;

      // Отрисовка штампов и тактильная подсветка кнопок
      if (currentX > 35) {
        likeStamp.style.opacity = Math.min(1, (currentX - 35) / 80);
        nopeStamp.style.opacity = 0;
        superStamp.style.opacity = 0;
        likeBtn?.classList.add("drag-hint-active");
        dislikeBtn?.classList.remove("drag-hint-active");
        superlikeBtn?.classList.remove("drag-hint-active");
      } else if (currentX < -35) {
        nopeStamp.style.opacity = Math.min(1, (-currentX - 35) / 80);
        likeStamp.style.opacity = 0;
        superStamp.style.opacity = 0;
        dislikeBtn?.classList.add("drag-hint-active");
        likeBtn?.classList.remove("drag-hint-active");
        superlikeBtn?.classList.remove("drag-hint-active");
      } else if (currentY < -40 && Math.abs(currentX) < 40) {
        superStamp.style.opacity = Math.min(1, (-currentY - 40) / 70);
        likeStamp.style.opacity = 0;
        nopeStamp.style.opacity = 0;
        superlikeBtn?.classList.add("drag-hint-active");
        likeBtn?.classList.remove("drag-hint-active");
        dislikeBtn?.classList.remove("drag-hint-active");
      } else {
        likeStamp.style.opacity = 0;
        nopeStamp.style.opacity = 0;
        superStamp.style.opacity = 0;
        dislikeBtn?.classList.remove("drag-hint-active");
        superlikeBtn?.classList.remove("drag-hint-active");
        likeBtn?.classList.remove("drag-hint-active");
      }
    }

    function onEnd() {
      if (!isDragging) return;
      isDragging = false;

      dislikeBtn?.classList.remove("drag-hint-active");
      superlikeBtn?.classList.remove("drag-hint-active");
      likeBtn?.classList.remove("drag-hint-active");

      // Динамический адаптивный порог свайпа для разных диагоналей экранов
      const thresholdX = Math.round(Math.min(105, Math.max(75, window.innerWidth * 0.22)));
      const exitDist = Math.max(520, window.innerWidth + 120);

      if (currentX > thresholdX) {
        finishSwipe(card, profile, "like", exitDist, 0);
      } else if (currentX < -thresholdX) {
        finishSwipe(card, profile, "skip", -exitDist, 0);
      } else if (currentY < -110 && Math.abs(currentX) < 60) {
        openSuperlikeModal(profile);
        card.style.transition = "transform 0.28s cubic-bezier(0.16, 1, 0.3, 1)";
        card.style.transform = "translate(0, 0) rotate(0deg)";
        superStamp.style.opacity = 0;
      } else {
        // Возврат в центр (плавное затухание по DESIGN.md без отскоков)
        card.style.transition = "transform 0.28s cubic-bezier(0.16, 1, 0.3, 1)";
        card.style.transform = "translate(0, 0) rotate(0deg)";
        likeStamp.style.opacity = 0;
        nopeStamp.style.opacity = 0;
        superStamp.style.opacity = 0;
      }
    }

    if (activeCardDragAbortController) {
      try { activeCardDragAbortController.abort(); } catch (e) {}
    }
    activeCardDragAbortController = new AbortController();
    const dragSig = activeCardDragAbortController.signal;

    card.addEventListener("touchstart", onStart, { passive: true, signal: dragSig });
    window.addEventListener("touchmove", onMove, { passive: true, signal: dragSig });
    window.addEventListener("touchend", onEnd, { signal: dragSig });

    card.addEventListener("mousedown", onStart, { signal: dragSig });
    window.addEventListener("mousemove", onMove, { signal: dragSig });
    window.addEventListener("mouseup", onEnd, { signal: dragSig });
  }

  async function finishSwipe(card, profile, action, exitX, exitY, comment = null) {
    if (isRewinding) {
      renderCardStack();
      return;
    }
    state.isSwiping = true;
    const seq = feedRequestSeq;
    const mode = state.currentUser?.mode;
    const project = profile.is_project || mode === 'projects';
    const applying = project && action !== 'skip';
    if (applying) {
      card.style.transform = 'none';
      card.querySelectorAll('.like-stamp,.superlike-stamp').forEach(el => el.style.opacity = 0);
      const saved = await sendProjectSwipe(profile.id, action, comment, profile);
      if (seq !== feedRequestSeq || mode !== state.currentUser?.mode) return;
      if (!saved) {
        state.isSwiping = false;
        renderCardStack();
        return;
      }
    }
    if (activeCardDragAbortController) {
      try { activeCardDragAbortController.abort(); } catch (e) {}
      activeCardDragAbortController = null;
    }
    card.style.transition = "transform 0.32s cubic-bezier(0.16, 1, 0.3, 1), opacity 0.28s ease";
    card.style.transform = `translate(${exitX}px, ${exitY}px) rotate(${exitX * 0.08}deg)`;
    card.style.opacity = 0;

    triggerHaptic(action === "superlike" ? "heavy" : "medium");

    const write = applying ? true : project ? sendProjectSwipe(profile.id, action, comment, profile)
      : sendSwipe(profile.user_id, action, comment, profile);
    setTimeout(async () => {
      card.remove();
      const saved = await write;
      if (seq !== feedRequestSeq || mode !== state.currentUser?.mode) return;
      state.isSwiping = false;
      if (!saved) {
        renderCardStack();
        return;
      }
      if (action === 'skip') skippedInPass = true;
      viewedIds.add(String(project ? profile.id : profile.user_id));
      state.currentCardIndex++;
      if (state.currentCardIndex >= 20 && !isFetchingMore) {
        state.feed = state.feed.slice(state.currentCardIndex);
        state.currentCardIndex = 0;
      }
      renderCardStack();

      // Фоновая подгрузка следующих анкет, когда в стеке осталось мало карточек
      const remainingCount = state.feed.length - state.currentCardIndex;
      if (remainingCount <= 3 && !isFetchingMore) {
        fetchMoreCards();
      }
    }, 300);
  }

  function handleSwipeAction(profile, action, comment = null) {
    if (state.isSwiping || !profile) return;
    const isProj = Boolean(profile.is_project);
    const targetIdStr = String(isProj ? profile.id : (profile.user_id || profile.id));
    const topCard = deckContainer?.querySelector(".swipe-card:last-child");
    const topCardId = topCard ? (isProj ? topCard.dataset.projectId : topCard.dataset.userId) : null;

    // FE-H7: Если действие вызвано не для верхней карточки колоды (например, из Stories / Hall of Fame / Details),
    // отправляем свайп напрямую, не смахивая чужую карточку из колоды.
    if (!topCard || String(topCardId) !== targetIdStr) {
      triggerHaptic(action === "superlike" ? "heavy" : "medium");
      if (isProj) {
        sendProjectSwipe(profile.id, action, comment, profile);
      } else {
        sendSwipe(profile.user_id || profile.id, action, comment, profile);
      }
      return;
    }

    if (action === "like") {
      finishSwipe(topCard, profile, "like", 500, 0);
    } else if (action === "superlike") {
      finishSwipe(topCard, profile, "superlike", 0, -600, comment);
    } else {
      finishSwipe(topCard, profile, "skip", -500, 0);
    }
  }

  // ==========================================
  // 🔄 Swipe Rewind («Шпора») Engine (P1)
  // ==========================================
  let isRewinding = false;

  function updateRewindBadges(count) {
    const val = (count !== undefined && count !== null) ? count : 0;
    const badges = document.querySelectorAll("#rewindBadgeCount, .rewind-badge-count, #emptyRewindCount");
    badges.forEach((b) => {
      b.textContent = `${val}`;
    });
  }

  async function triggerRewindSwipe() {
    if (state.isSwiping || isRewinding) return;

    let currentCount = shopState?.overview?.rewind_count !== undefined
      ? shopState.overview.rewind_count
      : (state.currentUser?.rewind_count !== undefined ? state.currentUser.rewind_count : null);

    // If count is not in memory yet, do a fast overview fetch to prevent false blocking
    if (currentCount === null) {
      try {
        const ov = await apiFetch("/api/webapp/economy/overview");
        if (ov && ov.rewind_count !== undefined) {
          currentCount = ov.rewind_count;
          if (shopState?.overview) shopState.overview.rewind_count = currentCount;
          if (state.currentUser) state.currentUser.rewind_count = currentCount;
          updateRewindBadges(currentCount);
        }
      } catch (e) {
        console.warn("[Rewind] Error fetching fresh balance:", e);
      }
    }

    const effectiveCount = currentCount || 0;
    if (effectiveCount <= 0) {
      triggerHaptic("warning");
      showAppToast("У вас нет «Шпоры» для отката свайпа. Приобретите её в магазине!");
      if (typeof openShopModal === "function") {
        openShopModal("catalog");
      }
      return;
    }

    showSpendConfirmModal({
      icon: "🔄",
      title: "Откатить последний свайп?",
      desc: "Использовать 1 предмет «Шпора» для возврата последней просмотренной анкеты в колоду.",
      cost: 0,
      costLabel: "1 шт. («Шпора»)",
      curBalanceLabel: `${effectiveCount} шт.`,
      remainingLabel: `${Math.max(0, effectiveCount - 1)} шт.`,
      submitText: "Откатить анкету",
      onConfirm: async () => {
        await executeRewindCall();
      }
    });
  }

  async function executeRewindCall() {
    if (isRewinding || state.isSwiping) return;
    const mode = state.currentUser?.mode;
    const seq = feedRequestSeq;
    isRewinding = true;
    triggerHaptic("medium");

    try {
      const res = await apiFetch("/api/webapp/economy/rewind", {
        method: "POST"
      });

      if (res && (res.status === "success" || res.ok)) {


        if (res.rewind_count !== undefined) {
          if (shopState?.overview) shopState.overview.rewind_count = res.rewind_count;
          if (state.currentUser) state.currentUser.rewind_count = res.rewind_count;
          updateRewindBadges(res.rewind_count);
        }

        const card = res.reverted_profile;
        const projects = mode === "projects";
        const key = item => String(projects ? item.id : item.user_id);
        if (seq !== feedRequestSeq || mode !== state.currentUser?.mode ||
            !card || Boolean(card.is_project) !== projects || !(projects ? card.id : card.user_id)) {
          showAppToast("Не удалось показать карточку. Обновите ленту.");
          return;
        }
        viewedIds.delete(key(card));
        state.feed = [card, ...state.feed.slice(state.currentCardIndex).filter(item => key(item) !== key(card))];
        state.currentCardIndex = 0;
        renderCardStack();
        triggerHaptic("success");
        showAppToast(res.message || "🔄 Свайп отменён!");
      } else {
        triggerHaptic("error");
        showAppToast(res?.message || res?.detail || "Не удалось откатить свайп");
      }
    } catch (err) {
      console.error("[Rewind] Error:", err);
      triggerHaptic("error");
      showAppToast("Ошибка при откате свайпа");
    } finally {
      isRewinding = false;
    }
  }

  window.triggerRewindSwipe = triggerRewindSwipe;
  window.updateRewindBadges = updateRewindBadges;

  // ==========================================
  // ⌨️ Desktop Keyboard Navigation & Top Modal Management (P1)
  // ==========================================
  function closeTopActiveModal() {
    if (document.getElementById("signupDialog")?.open) {
      signupGoBack();
      return true;
    }
    // 0. Maintenance Modal
    if (isElementVisible(maintenanceModal)) {
      closeMaintenanceModal();
      return true;
    }

    // 0.2 Streak Celebration Overlay
    const streakOverlay = document.getElementById("streakIgniteOverlay");
    if (isElementVisible(streakOverlay)) {
      if (typeof closeStreakCelebration === "function") closeStreakCelebration();
      return true;
    }

    // 0.5 Fortune Win Popup
    const fortuneWin = document.getElementById("fortuneWinModal");
    if (isElementVisible(fortuneWin)) {
      if (typeof closeFortuneWinPopup === "function") closeFortuneWinPopup();
      return true;
    }

    // 0.7 Streak Hub Modal
    const streakHubModal = document.getElementById("streakHubModal");
    if (isElementVisible(streakHubModal)) {
      if (typeof closeStreakHub === "function") closeStreakHub();
      return true;
    }

    // 1. Spend Confirm Sheet
    const spendModal = document.getElementById("spendConfirmModal");
    if (isElementVisible(spendModal)) {
      closeSpendConfirmModal();
      return true;
    }

    // 2. Fortune Wheel Modal
    const wheelModal = document.getElementById("fortuneWheelModal");
    if (isElementVisible(wheelModal)) {
      if (typeof closeFortuneWheelModal === "function") closeFortuneWheelModal();
      return true;
    }

    // 3. Send Gift Modal
    const sendGiftModal = document.getElementById("sendGiftModal");
    if (isElementVisible(sendGiftModal)) {
      if (typeof closeSendGiftModal === "function") closeSendGiftModal();
      return true;
    }

    // 4. Superlike Modal (class-driven — не пишем inline display:none!)
    const slModal = document.getElementById("superlikeModal");
    if (isElementVisible(slModal)) {
      slModal.classList.remove("active");
      slModal.style.display = "";
      return true;
    }

    // 5. Match Modal (class-driven)
    const mModal = document.getElementById("matchModal");
    if (isElementVisible(mModal)) {
      mModal.classList.remove("active");
      mModal.style.display = "";
      return true;
    }

    // 5.5 Chat Unmatch Modal
    const unmatchM = document.getElementById("chatUnmatchModal");
    if (isElementVisible(unmatchM)) {
      unmatchM.classList.remove("active");
      unmatchM.style.display = "none";
      return true;
    }

    // 5.7 Rating Info Modal
    const ratingM = document.getElementById("ratingInfoModal");
    if (isElementVisible(ratingM)) {
      document.getElementById("closeRatingInfoBtn")?.click();
      return true;
    }

    // 6. Shop Modal
    const shopModal = document.getElementById("shopModal");
    if (isElementVisible(shopModal)) {
      if (typeof closeShopModal === "function") closeShopModal();
      return true;
    }

    // 7. Details Sheet Overlay
    const detailsSheet = document.getElementById("detailsSheetOverlay") || document.getElementById("detailsSheet");
    if (isElementVisible(detailsSheet)) {
      if (typeof closeDetailsSheet === "function") closeDetailsSheet();
      return true;
    }

    // 7.5 Overlays opened over Chat Screen (Report / Vacancy Report / Vacancy Details)
    for (const topOverChatId of ["vacancyReportModal", "reportModal", "vacancyDetailsModal"]) {
      const topEl = document.getElementById(topOverChatId);
      if (isElementVisible(topEl)) {
        topEl.classList.remove("active");
        topEl.style.display = "none";
        return true;
      }
    }

    // 8. Chat Screen Modal
    const chatModal = document.getElementById("chatScreenModal");
    if (isElementVisible(chatModal)) {
      if (typeof closeChat === "function") {
        closeChat();
      } else {
        chatModal.style.display = "none";
      }
      return true;
    }

    // 9. Project Modals
    const pCreate = document.getElementById("projectCreateModal");
    if (isElementVisible(pCreate)) {
      pCreate.classList.remove("active");
      pCreate.style.display = "none";
      return true;
    }
    const pDetails = document.getElementById("projectDetailsModal");
    if (isElementVisible(pDetails)) {
      if (typeof closeProjectDetailsModal === "function") closeProjectDetailsModal();
      else {
        pDetails.classList.remove("active");
        pDetails.style.display = "none";
      }
      return true;
    }
    const fCand = document.getElementById("founderCandidatesModal");
    if (isElementVisible(fCand)) {
      fCand.classList.remove("active");
      fCand.style.display = "none";
      return true;
    }

    // 10. Theme Settings Modal
    const themeModal = document.getElementById("themeModal");
    if (isElementVisible(themeModal)) {
      if (typeof closeThemeModal === "function") closeThemeModal();
      return true;
    }

    // 10.5 M4 Vacancy & HR Modals
    for (const mId of ["vacancyCoverNoteModal", "vacancyMatchModal", "hrLinkModal", "hrVacancyFormModal", "hrBillingModal"]) {
      const el = document.getElementById(mId);
      if (isElementVisible(el)) {
        el.classList.remove("active");
        el.style.display = "none";
        return true;
      }
    }

    // 11. Other active class-driven modals/sheets (убираем только .active)
    const genericModals = Array.from(document.querySelectorAll(".modal-overlay.active, .bottom-sheet-overlay.active, .modal-card.active"));
    if (genericModals.length > 0) {
      const topM = genericModals[genericModals.length - 1];
      topM.classList.remove("active");
      topM.style.display = "";
      return true;
    }

    return false;
  }

  function hasAnyVisibleModal() {
    if (document.getElementById("signupDialog")?.open) return true;
    const ids = [
      "maintenanceModal", "streakIgniteOverlay", "fortuneWinModal", "streakHubModal",
      "spendConfirmModal", "fortuneWheelModal", "sendGiftModal", "superlikeModal",
      "matchModal", "chatUnmatchModal", "ratingInfoModal", "shopModal",
      "detailsSheetOverlay", "chatScreenModal", "projectCreateModal",
      "projectDetailsModal", "founderCandidatesModal", "themeModal",
      "filtersModal", "reportModal", "adminHubModal", "supportDeckModal",
      "careerEditModal", "privacyModal", "legalDocsModal", "editProfileModal",
      "vacancyCoverNoteModal", "vacancyDetailsModal", "vacancyReportModal",
      "vacancyMatchModal", "hrLinkModal", "hrVacancyFormModal", "hrBillingModal",
    ];
    for (const id of ids) {
      if (isElementVisible(document.getElementById(id))) return true;
    }
    return Boolean(document.querySelector(".modal-overlay.active, .bottom-sheet-overlay.active"));
  }

  function initDesktopKeyboardNavigation() {
    window.addEventListener("keydown", (e) => {
      if (document.getElementById('projectApplication')?.open) return;
      const activeTag = document.activeElement ? document.activeElement.tagName.toLowerCase() : "";
      const isInput = document.activeElement && (
        document.activeElement.isContentEditable ||
        activeTag === "input" ||
        activeTag === "textarea" ||
        activeTag === "select"
      );

      if (e.key === "Escape") {
        if (closeTopActiveModal()) {
          e.preventDefault();
        }
        return;
      }

      // If user is typing in form / chat, don't trigger deck swipes
      if (isInput) return;

      // Check if any modal is visibly open
      if (hasAnyVisibleModal()) return;

      // HR Candidate Swipes Deck
      if (hrState.activeRole === "hr" && hrState.activeTab === "swipes") {
        const topCand = hrState.feed[hrState.currentIndex];
        const hrDeckEl = document.getElementById("hrCardDeck");
        const topCard = hrDeckEl ? hrDeckEl.querySelector(".swipe-card:last-child") : null;
        if (e.key === "ArrowLeft" && topCand) {
          e.preventDefault();
          triggerHrCardAction(topCand, "skip", null, topCard);
        } else if (e.key === "ArrowRight" && topCand) {
          e.preventDefault();
          triggerHrCardAction(topCand, "like", null, topCard);
        } else if (e.key === "ArrowUp" && topCand) {
          e.preventDefault();
          openCoverNoteModal("hr", topCand, topCard);
        } else if ((e.key === " " || e.code === "Space") && topCard) {
          e.preventDefault();
          topCard.querySelector(".card-tap-right")?.click();
        }
        return;
      }
      if (hrState.activeRole === "hr") return;

      // Student Career Vacancies Deck
      if (state.activeTab === "explore" && state.currentUser?.mode === "career" && currentCareerView === "vacancies") {
        const vacViewEl = document.getElementById("careerVacanciesView");
        if (!isElementVisible(vacViewEl)) return;
        const topVac = vacancyState.feed[vacancyState.currentIndex];
        const vacDeckEl = document.getElementById("vacancyCardDeck");
        const topCard = vacDeckEl ? vacDeckEl.querySelector(".swipe-card:last-child") : null;
        if (e.key === "ArrowLeft" && topVac) {
          e.preventDefault();
          triggerVacancyCardAction(topVac, "skip", null, topCard);
        } else if (e.key === "ArrowRight" && topVac) {
          e.preventDefault();
          triggerVacancyCardAction(topVac, "like", null, topCard);
        } else if (e.key === "ArrowUp" && topVac) {
          e.preventDefault();
          openCoverNoteModal("student", topVac, topCard);
        }
        return;
      }

      // Only on active student swipe deck (never on non-deck Career/Projects views)
      if (state.activeTab === "explore") {
        const curMode = state.currentUser?.mode || "dating";
        if (curMode === "career" && (currentCareerView !== "networking" || currentCareerNetworkingView !== "swipe")) {
          return;
        }
        if (curMode === "projects" && currentProjectsView !== "swipe") {
          return;
        }
        const deckWrapper = document.querySelector(".deck-container");
        if (deckWrapper && !isElementVisible(deckWrapper)) {
          return;
        }
        const remaining = state.feed.slice(state.currentCardIndex);
        const topProfile = remaining[0];
        const topCard = deckContainer ? deckContainer.querySelector(".swipe-card:last-child") : null;

        if (e.key === "ArrowLeft") {
          // Pass / Dislike
          e.preventDefault();
          if (topProfile) {
            triggerHaptic("medium");
            handleSwipeAction(topProfile, "skip");
          }
        } else if (e.key === "ArrowRight") {
          // Like
          e.preventDefault();
          if (topProfile) {
            triggerHaptic("medium");
            handleSwipeAction(topProfile, "like");
          }
        } else if (e.key === "ArrowUp") {
          // Superlike
          e.preventDefault();
          if (topProfile) {
            triggerHaptic("heavy");
            openSuperlikeModal(topProfile);
          }
        } else if (e.key === " " || e.code === "Space") {
          // Space: next photo in carousel
          e.preventDefault();
          if (topCard) {
            const tapRight = topCard.querySelector(".card-tap-right");
            if (tapRight) {
              tapRight.click();
            }
          }
        } else if (e.key === "Backspace" || (e.ctrlKey && (e.key.toLowerCase() === "z" || e.key.toLowerCase() === "я"))) {
          // Backspace / Ctrl+Z: Rewind swipe
          e.preventDefault();
          triggerRewindSwipe();
        }
      }
    });
  }

  const pendingSwipeIds = new Set();

  function feedMessage(res, fallback) {
    const detail = [res?.detail, res?.message].find(value => typeof value === 'string' && value.trim());
    if (detail && detail !== 'Ошибка запроса (429)') return detail;
    if (res?.code === 'QUOTA_EXCEEDED') return 'Дневной лимит исчерпан.';
    if (res?.httpStatus === 429) return 'Слишком много запросов. Подождите немного.';
    return fallback;
  }

  async function sendSwipe(targetId, action, comment = null, candidate = null) {
    if (pendingSwipeIds.has(targetId)) {
      console.warn("⚠️ Swipe already in flight for candidate:", targetId);
      return;
    }
    pendingSwipeIds.add(targetId);
    try {
      const res = await apiFetch("/api/webapp/swipe", {
        method: "POST",
        body: JSON.stringify({ target_id: targetId, action: action, comment: comment }),
      });
      if (!res || res.ok === false || res._httpOk === false || res.detail || ['error', 'failed'].includes(res.status)) {
        showAppToast('Не удалось подтвердить свайп. ' + feedMessage(res, 'Попробуйте ещё раз.'));
        return false;
      }
      if (res && res.is_match) {
        showMatchPopup(res.match || { user_id: targetId }, candidate);
      }
      if (res && res.superlike_balance !== undefined && state.currentUser) {
        state.currentUser.superlike_balance = res.superlike_balance;
      }
      if (res && res.streak_event) {
        handleStreakEvent(res.streak_event);
      }
      return true;
    } catch (e) {
      showAppToast("Не удалось подтвердить свайп. Проверьте соединение.");
      return false;
    } finally {
      pendingSwipeIds.delete(targetId);
    }
  }

  const applicationLabels = new Map(Object.entries({
    pending: 'Заявка отправлена', viewed: 'Просмотрено', shortlisted: 'В шорт-листе',
    accepted: 'Одобрено', invited: 'Есть приглашение', joined: 'В команде',
    rejected: 'Отклонено', withdrawn: 'Отозвано', expired: 'Срок истёк'
  }));

  function requestApplication(project, action, comment) {
    const dialog = document.getElementById('projectApplication');
    if (dialog.open) return null;
    const form = dialog.querySelector('form');
    const error = form.querySelector('[role=alert]');
    const roles = parseRolesList(project.required_roles);
    form.reset();
    form.elements.role.replaceChildren(...(roles.length ? roles : ['Участник']).map(role => new Option(role, role)));
    form.elements.comment.value = comment || '';
    form.querySelector('h3').textContent = `Отклик: ${project.title}`;
    error.textContent = '';
    return new Promise(resolve => {
      let busy = false;
      const lock = value => {
        busy = value;
        for (const field of form.elements) field.disabled = value;
      };
      dialog.oncancel = event => { if (busy) event.preventDefault(); };
      dialog.onclose = () => resolve(null);
      form.querySelector('#applyCancel').onclick = () => dialog.close();
      form.onsubmit = async event => {
        event.preventDefault();
        if (busy) return;
        lock(true);
        error.textContent = '';
        try {
          const res = await apiFetch('/api/webapp/projects/swipe', {
            method: 'POST', body: JSON.stringify({
              project_id: project.id, action, role: form.elements.role.value,
              comment: form.elements.comment.value.trim(),
              share_career: form.elements.shareCareer.checked,
              share_portfolio: form.elements.sharePortfolio.checked
            })
          });
          if (res?.status !== 'ok' || res._httpOk === false || !res.application) {
            error.textContent = feedMessage(res, 'Не удалось отправить отклик. Попробуйте ещё раз.');
            return;
          }
          project.is_swiped = true;
          project.application_status = res.application.status;
          resolve(true);
          dialog.close();
          showAppToast('Отклик отправлен');
        } catch {
          error.textContent = 'Не удалось отправить отклик. Попробуйте ещё раз.';
        } finally {
          lock(false);
        }
      };
      dialog.showModal();
    });
  }

  async function sendProjectSwipe(projectId, action, comment = null, project = null) {
    const key = `proj_${projectId}`;
    if (pendingSwipeIds.has(key)) return null;
    pendingSwipeIds.add(key);
    try {
      if (action !== 'skip') return await requestApplication(project, action, comment);
      const res = await apiFetch('/api/webapp/projects/swipe', {
        method: 'POST', body: JSON.stringify({ project_id: projectId, action, comment })
      });
      if (res?.status === 'ok' && res._httpOk !== false) return true;
      showAppToast(feedMessage(res, 'Не удалось сохранить пропуск'));
      return false;
    } catch (e) {
      showAppToast('Не удалось подтвердить пропуск. Проверьте соединение.');
      return false;
    } finally {
      pendingSwipeIds.delete(key);
    }
  }

  function handleProjectSwipeAction(project, action, comment = null) {
    if (state.isSwiping) return;
    const topCard = deckContainer.querySelector(".swipe-card:last-child");
    if (!topCard) return;

    if (action === "like") {
      finishSwipe(topCard, project, "like", 500, 0);
    } else if (action === "superlike") {
      finishSwipe(topCard, project, "superlike", 0, -600, comment);
    } else {
      finishSwipe(topCard, project, "skip", -500, 0);
    }
  }

  function createProjectCardElement(project, isTop) {
    const card = document.createElement("div");
    card.className = "swipe-card project-card-swipe";
    card.dataset.projectId = project.id;
    watchProject(card,project,true);
    card.dataset.userId = "proj_" + project.id;

    const stageMap = {
      idea: { label: "💡 Идея", cls: "stage-idea" },
      mvp: { label: "🛠 MVP", cls: "stage-mvp" },
      launched: { label: "🚀 Запущен", cls: "stage-launched" },
      hackathon: { label: "🏆 Хакатон", cls: "stage-hackathon" },
    };
    const stageInfo = stageMap[project.stage] || { label: "💡 Проект", cls: "stage-idea" };
    const coverUrl = project.cover_url || "/static/webapp/assets/mascot_hero_3d.jpg?v=20260904_29";

    const rolesList = parseRolesList(project.required_roles);
    const rolesHtml = rolesList.length > 0
      ? `<div class="project-roles-tags" style="margin:6px 0;">
           ${rolesList.slice(0, 4).map((r) => `<span class="project-role-tag">#${escapeHtml(r)}</span>`).join("")}
         </div>`
      : "";

    const founder = project.founder || {};
    const founderAvatar = founder.avatar_url || "/static/webapp/assets/default_avatar.jpg";
    const founderUni = [founder.university, founder.year ? `${founder.year} курс` : ""].filter(Boolean).join(" • ");

    card.innerHTML = `
      <img src="${escapeHtml(coverUrl)}" class="card-photo-bg" alt="${escapeHtml(project.title)}" onerror="this.onerror=null;this.src='/static/webapp/assets/mascot_hero_3d.jpg';" />
      <div class="card-gradient-overlay" style="background: linear-gradient(180deg, rgba(15,23,42,0.1) 0%, rgba(15,23,42,0.85) 60%, rgba(15,23,42,0.98) 100%);"></div>

      <div class="stamp like-stamp" style="border-color:#F59E0B;color:#F59E0B;">В КОМАНДУ</div>
      <div class="stamp nope-stamp">SKIP</div>
      <div class="stamp super-stamp" style="border-color:#D97706;color:#D97706;">ПИТЧ</div>

      <div class="card-top-bar" style="margin-top: 10px;">
        <div class="card-tags-top">
          <span class="project-stage-badge ${stageInfo.cls}">${symbolHTML(stageInfo.label)}</span>
          ${project.conditions ? `<span class="card-tag" style="background:rgba(245,158,11,0.2);color:#FBBF24;border:1px solid rgba(245,158,11,0.4);">${uiIcon("handshake").outerHTML} ${escapeHtml(project.conditions)}</span>` : ""}
        </div>
      </div>

      <div class="card-info-bottom">
        <div class="card-title-row">
          <span class="card-name" style="font-size:22px;color:#F59E0B;">${escapeHtml(project.title)}</span>
          <button class="action-btn info" data-action="info" title="Подробнее" style="margin-left:auto;background:rgba(245,158,11,0.2);border:1px solid rgba(245,158,11,0.4);">ℹ️</button>
        </div>

        <div style="font-size:14px;font-weight:700;color:#F8FAFC;margin:4px 0;line-height:1.3;">
          ${organizationBadge(project)}${projectFit(project)}
          <div class="px-summary">${escapeHtml(project.pitch)}</div>
        </div>

        ${rolesHtml}

        <div style="display:flex;align-items:center;gap:8px;margin-top:8px;padding-top:8px;border-top:1px solid rgba(255,255,255,0.1);">
          <img src="${escapeHtml(founderAvatar)}" onerror="this.onerror=null;this.src='/static/webapp/assets/mascot_hero_3d.jpg'" style="width:28px;height:28px;border-radius:50%;object-fit:cover;border:1.5px solid #F59E0B;" alt="${escapeHtml(founder.name)}" />
          <div style="font-size:12px;color:#CBD5E1;">
            <b>Основатель:</b> ${escapeHtml(founder.name)} ${founder.verified ? uiIcon("verified").outerHTML : ""} ${founderUni ? `(${escapeHtml(founderUni)})` : ""}
          </div>
        </div>

        <div class="card-actions-row" style="margin-top:12px;">
          <button class="action-btn rewind" data-action="rewind" title="Шпора (Откатить свайп) [Backspace]" aria-label="Откатить свайп">
            <svg class="action-btn-icon" width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
              <path d="M3 12a9 9 0 1 0 9-9 9.75 9.75 0 0 0-6.74 2.74L3 8"/>
              <path d="M3 3v5h5"/>
            </svg>
            <span class="rewind-badge-count" id="rewindBadgeCount">${(shopState?.overview?.rewind_count !== undefined ? shopState.overview.rewind_count : (state.currentUser?.rewind_count || 0))}</span>
          </button>
          <button class="action-btn dislike" data-action="skip" title="Пропустить [←]" aria-label="Пропустить">
            <svg class="action-btn-icon" width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#18181B" stroke-width="3" stroke-linecap="round">
              <line x1="18" y1="6" x2="6" y2="18"></line>
              <line x1="6" y1="6" x2="18" y2="18"></line>
            </svg>
          </button>
          <button class="action-btn superlike project-superlike" data-action="superlike" title="Откликнуться с питчем [↑]" aria-label="Питч">
            <svg class="action-btn-icon" width="22" height="22" viewBox="0 0 24 24" fill="white">
              <path d="M12 2.5L15.09 8.76L22 9.77L17 14.64L18.18 21.5L12 18.25L5.82 21.5L7 14.64L2 9.77L8.91 8.76L12 2.5Z"/>
            </svg>
          </button>
          <button class="action-btn like project-like" data-action="like" title="Хочу в команду! [→]" aria-label="В команду">
            <svg class="action-btn-icon" width="22" height="22" viewBox="0 0 24 24" fill="white">
              <path d="M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 5.42 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35z"/>
            </svg>
          </button>
        </div>
      </div>
    `;

    pxButtons(card.querySelector('.card-top-bar'),project);
    card.querySelectorAll(".action-btn").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const action = btn.dataset.action;
        if (action === "info") {
          openProjectDetailsModal(project);
        } else if (action === "superlike") {
          openProjectSuperlikeModal(project);
        } else if (action === "rewind") {
          triggerRewindSwipe();
        } else {
          handleProjectSwipeAction(project, action);
        }
      });
    });

    card.addEventListener("click", () => {
      // A drag can dispatch a final click behind the application dialog.
      if (!state.isSwiping) openProjectDetailsModal(project);
    });

    return card;
  }

  function openProjectSuperlikeModal(project) {
    if (!project) return;
    openSuperlikeModal({ ...project, is_project: true });
  }

  // 5.5 Отправка рейтинга из имеющихся суперлайков
  async function handleSendRatingToUser(targetUserId, onRatingUpdated) {
    const currentBalance = state.currentUser?.superlike_balance || 0;
    if (currentBalance <= 0) {
      triggerHaptic("warning");
      openSuperlikeModal({ id: targetUserId, user_id: targetUserId });
      return;
    }

    try {
      triggerHaptic("medium");
      const resp = await apiFetch("/api/webapp/profile/send_rating", {
        method: "POST",
        body: JSON.stringify({ target_user_id: targetUserId }),
      });

      if (!resp) return;

      if (resp.status === "ok") {
        triggerHaptic("success");
        if (state.currentUser) {
          state.currentUser.superlike_balance = resp.remaining_superlikes;
        }
        if (typeof onRatingUpdated === "function") {
          onRatingUpdated(resp.new_target_rating, resp.remaining_superlikes);
        }
        const balLabel = document.getElementById("superlikeBalanceLabel");
        if (balLabel) balLabel.textContent = resp.remaining_superlikes;
        if (tg && tg.showAlert) {
          tg.showAlert(`⭐ Вы отправили 1 суперлайк! Рейтинг пользователя увеличен на +1. Осталось суперлайков: ${resp.remaining_superlikes} ⭐`);
        }
      } else {
        triggerHaptic("warning");
        if (tg && tg.showAlert) {
          tg.showAlert(resp.detail || "Не удалось отправить рейтинг.");
        }
      }
    } catch (e) {
      console.error("Error sending rating:", e);
      triggerHaptic("warning");
      if (tg && tg.showAlert) {
        tg.showAlert("Ошибка при отправке рейтинга. Проверьте баланс.");
      }
    }
  }

  // Активный слайд, обложка и миниатюры могут показывать один и тот же файл.
  // Повторяем только неудачные запросы, не меняя URL в самой анкете.
  document.addEventListener("error", (event) => {
    const img = event.target;
    if (!(img instanceof HTMLImageElement) || !img.hasAttribute("data-gallery-photo")) return;
    const src = img.getAttribute("src");
    if (!src || src === DEFAULT_FALLBACK_AVATAR) return;
    if (!src.startsWith("/api/webapp/photo/") && !src.startsWith("/static/uploads/")) {
      img.src = DEFAULT_FALLBACK_AVATAR;
      return;
    }
    const url = new URL(src, location.origin);
    if (url.searchParams.has("photo_retry")) {
      img.alt = "Фото временно недоступно";
      img.style.opacity = "1";
      return;
    }
    // Новый URL обходит ошибочный ответ в кэше WebView. Один повтор на снимок.
    url.searchParams.set("photo_retry", "1");
    setTimeout(() => {
      if (img.isConnected && img.getAttribute("src") === src && !img.naturalWidth) {
        img.src = url.pathname + url.search;
      }
    }, 1000);
  }, true);

  // ─── Fullscreen Photo Gallery Viewer (Reference 1) ─────────────────
  let currentGalleryPhotos = [];
  let currentGalleryIndex = 0;
  let currentGalleryIsOwn = false;
  let currentGalleryOnDelete = null;

  function openFullscreenGallery(photos, initialIndex = 0, isOwnProfile = false, onDelete = null) {
    if(isOwnProfile)guide?.hint('gallery');
    triggerHaptic("medium");
    const modal = document.getElementById("fullscreenGalleryModal");
    const mainImg = document.getElementById("fullscreenGalleryImg");
    const counter = document.getElementById("galleryPhotoCounter");
    const strip = document.getElementById("galleryThumbnailsStrip");
    const closeBtn = document.getElementById("closeGalleryModalBtn");
    const deleteBtn = document.getElementById("deleteGalleryPhotoBtn");
    if (!modal) return;

    if (!photos || photos.length === 0) {
      photos = ["/static/webapp/assets/default_avatar.jpg"];
    }

    currentGalleryPhotos = photos.map((p) => (typeof p === "string" ? p : (p.url || p)));
    currentGalleryIndex = Math.max(0, Math.min(initialIndex, currentGalleryPhotos.length - 1));
    currentGalleryIsOwn = !!isOwnProfile;
    currentGalleryOnDelete = onDelete;

    if (deleteBtn) {
      deleteBtn.style.visibility = currentGalleryIsOwn ? "visible" : "hidden";
      deleteBtn.onclick = () => {
        triggerHaptic("medium");
        const currentGalleryIndexAtClick = currentGalleryIndex;
        const photoUrl = currentGalleryPhotos[currentGalleryIndexAtClick];
        const doDelete = async () => {
          try {
            const resp = await apiFetch("/api/webapp/profile/photos", {
              method: "DELETE",
              body: JSON.stringify({ index: currentGalleryIndexAtClick, photo_url: photoUrl }),
            });
            if (resp && resp.status === "ok") {
              triggerHaptic("success");
              showAppToast(resp.no_public_photo ? "Фото удалено. Анкета скрыта до добавления открытого фото." : "Фото удалено");
              const remainingPhotos = resp.photos || [];
              if (remainingPhotos.length === 0) {
                closeFullscreenGallery();
                setTimeout(() => {
                  const promptText = "Все фото удалены. Загрузить новое фото сейчас?";
                  if (window.Telegram?.WebApp?.showConfirm) {
                    window.Telegram.WebApp.showConfirm(promptText, (ok) => {
                      if (ok) {
                        triggerHaptic("light");
                        document.getElementById("profilePhotoFileInput")?.click();
                      }
                    });
                  } else if (confirm(promptText)) {
                    document.getElementById("profilePhotoFileInput")?.click();
                  }
                }, 350);
              } else {
                currentGalleryPhotos = remainingPhotos;
                currentGalleryIndex = Math.max(0, Math.min(currentGalleryIndex, currentGalleryPhotos.length - 1));
                renderGalleryView();
              }
              if (typeof currentGalleryOnDelete === "function") {
                currentGalleryOnDelete(remainingPhotos);
              }
              if (typeof loadProfile === "function") {
                loadProfile();
              }
            } else {
              triggerHaptic("error");
              showAppToast(resp?.detail || "Ошибка при удалении фото");
            }
          } catch (err) {
            console.error("Gallery delete error:", err);
            triggerHaptic("error");
            showAppToast("Не удалось удалить фото");
          }
        };

        if (window.Telegram?.WebApp?.showConfirm) {
          window.Telegram.WebApp.showConfirm("Удалить эту фотографию из профиля?", (ok) => {
            if (ok) doDelete();
          });
        } else if (confirm("Удалить эту фотографию из профиля?")) {
          doDelete();
        }
      };
    }

    const addPhoto = document.getElementById("galleryAddPhotoBtn");
    if (addPhoto) addPhoto.onclick = () => {
      if (currentGalleryIsOwn && currentGalleryPhotos.length < 6) {
        document.getElementById("profilePhotoFileInput")?.click();
      }
    };
    function renderGalleryView() {
      if (addPhoto) addPhoto.hidden = !currentGalleryIsOwn || currentGalleryPhotos.length >= 6;
      if (mainImg) {
        mainImg.style.opacity = "0.4";
        mainImg.alt = "Фото";
        mainImg.onload = () => { mainImg.style.opacity = "1"; };
        mainImg.src = currentGalleryPhotos[currentGalleryIndex];
      }
      if (counter) {
        counter.textContent = `${currentGalleryIndex + 1} / ${currentGalleryPhotos.length}`;
      }
      if (strip) {
        strip.innerHTML = currentGalleryPhotos.map((url, idx) => `
          <div class="gallery-thumb-item ${idx === currentGalleryIndex ? "active" : ""}" data-thumb-idx="${idx}">
            <img src="${url}" alt="thumb" data-gallery-photo />
          </div>
        `).join("");

        strip.querySelectorAll(".gallery-thumb-item").forEach((thumb) => {
          thumb.addEventListener("click", () => {
            triggerHaptic("light");
            currentGalleryIndex = parseInt(thumb.dataset.thumbIdx, 10);
            renderGalleryView();
          });
        });
        const active = strip.querySelector(".active");
        if (active) strip.scrollLeft = active.offsetLeft - strip.firstElementChild.offsetLeft - (strip.clientWidth - active.offsetWidth) / 2;
      }
    }

    renderGalleryView();
    modal.classList.add("active");

    if (closeBtn) {
      closeBtn.onclick = closeFullscreenGallery;
    }

    // Touch swipe on main image container
    let touchStartX = 0;
    let touchStartY = 0;
    const mainWrap = document.getElementById("fullscreenGalleryMain");
    if (mainWrap) {
      mainWrap.ontouchstart = (e) => {
        touchStartX = e.changedTouches[0].screenX;
        touchStartY = e.changedTouches[0].screenY;
      };
      mainWrap.ontouchend = (e) => {
        const diffX = e.changedTouches[0].screenX - touchStartX;
        const diffY = e.changedTouches[0].screenY - touchStartY;
        if (Math.abs(diffX) > Math.abs(diffY) && Math.abs(diffX) > 40) {
          if (diffX < 0 && currentGalleryIndex < currentGalleryPhotos.length - 1) {
            triggerHaptic("light");
            currentGalleryIndex++;
            renderGalleryView();
          } else if (diffX > 0 && currentGalleryIndex > 0) {
            triggerHaptic("light");
            currentGalleryIndex--;
            renderGalleryView();
          }
        } else if (diffY > 90 && Math.abs(diffY) > Math.abs(diffX)) {
          closeFullscreenGallery();
        }
      };
    }
  }

  function closeFullscreenGallery() {
    clearPhotoRetry();
    triggerHaptic("light");
    const modal = document.getElementById("fullscreenGalleryModal");
    if (modal) modal.classList.remove("active");
    const deleteBtn = document.getElementById("deleteGalleryPhotoBtn");
    if (deleteBtn) deleteBtn.style.visibility = "hidden";
  }
  window.openFullscreenGallery = openFullscreenGallery;
  window.closeFullscreenGallery = closeFullscreenGallery;

  function manageGallery(raw) {
    const snapshot = { photos: raw.map(p => p.url), private: raw.map(p => p.is_private) };
    const dialog = document.createElement("dialog");
    dialog.className = "gallery-tools";
    dialog.setAttribute("aria-label", "Управление фото");
    dialog.innerHTML = `
      <div class="gallery-slots"></div>
      <p data-access></p>
      <img alt="Предпросмотр" />
      <canvas hidden aria-label="Предпросмотр обрезки"></canvas>
      <div data-controls hidden>
        <label>Масштаб<input type="range" data-zoom min="1" max="4" step="0.05" value="1"></label>
        <label>По горизонтали<input type="range" data-x value="50"></label>
        <label>По вертикали<input type="range" data-y value="50"></label>
      </div>
      <div class="gallery-actions">
        <button data-left>← Раньше</button><button data-right>Позже →</button>
        <button data-crop>Обрезать</button><button data-replace>Заменить</button>
      </div>
      <input hidden type="file" accept="image/jpeg,image/png,image/webp">
      <div role="alert"></div>
      <button data-save hidden>Сохранить</button>
      <button data-cancel>Отмена</button>`;
    document.body.append(dialog);
    const get = selector => dialog.querySelector(selector);
    const image = get("img"), canvas = get("canvas"), input = get("input[type=file]");
    const error = get("[role=alert]"), save = get("[data-save]");
    let index = 0, replacement, localUrl, busy = false;
    const release = () => {
      if (localUrl) URL.revokeObjectURL(localUrl);
      localUrl = replacement = null;
      input.value = "";
    };
    dialog.onclose = () => { release(); dialog.remove(); };
    dialog.oncancel = event => { if (busy) event.preventDefault(); };
    get("[data-cancel]").onclick = () => dialog.close();
    function orderFor(delta) {
      const order = raw.map((_, i) => i);
      const next = index + delta;
      if (!raw[next]) return null;
      [order[index], order[next]] = [next, index];
      return raw[order[0]].is_private && raw.some(p => !p.is_private) ? null : order;
    }
    function select(i, file = null) {
      release();
      index = i;
      replacement = file;
      if (file) localUrl = URL.createObjectURL(file);
      error.textContent = "";
      image.hidden = false;
      image.src = localUrl || raw[i].url;
      canvas.hidden = get("[data-controls]").hidden = true;
      save.hidden = !file;
      save.disabled = get("[data-crop]").disabled = true;
      get("[data-left]").disabled = !!file || !orderFor(-1);
      get("[data-right]").disabled = !!file || !orderFor(1);
      get("[data-access]").textContent = `Фото ${i + 1} · ${raw[i].is_private ? "Скрытое" : "Открытое"} · Видимость сохранится`;
      dialog.querySelectorAll("[data-slot]").forEach((btn, n) => btn.setAttribute("aria-pressed", String(n === i)));
    }
    raw.forEach((p, i) => {
      const btn = document.createElement("button");
      btn.dataset.slot = i;
      btn.textContent = String(i + 1);
      btn.onclick = () => select(i);
      get(".gallery-slots").append(btn);
    });
    image.onload = () => { save.disabled = get("[data-crop]").disabled = false; };
    image.onerror = () => { error.textContent = "Не удалось открыть фото. Выбери другое."; };
    get("[data-replace]").onclick = () => input.click();
    input.onchange = () => {
      const file = input.files[0];
      if (!file) return;
      if (file.size > 10485760 || !["image/jpeg", "image/png", "image/webp"].includes(file.type)) {
        error.textContent = "Выбери JPG, PNG или WebP до 10 МБ";
        input.value = "";
        return;
      }
      select(index, file);
    };
    function draw() {
      const w = image.naturalWidth, h = image.naturalHeight;
      const side = Math.max(1, Math.floor(Math.min(w, h) / get("[data-zoom]").value));
      const x = (w - side) * get("[data-x]").value / 100;
      const y = (h - side) * get("[data-y]").value / 100;
      canvas.width = canvas.height = Math.min(1600, side);
      canvas.getContext("2d").drawImage(image, x, y, side, side, 0, 0, canvas.width, canvas.height);
    }
    get("[data-controls]").oninput = draw;
    get("[data-crop]").onclick = () => {
      get("[data-zoom]").value = 1;
      get("[data-x]").value = get("[data-y]").value = 50;
      draw();
      image.hidden = get("[data-left]").disabled = get("[data-right]").disabled = true;
      canvas.hidden = get("[data-controls]").hidden = save.hidden = false;
    };
    async function submit(order) {
      if (busy) return;
      busy = dialog.inert = true;
      error.textContent = "Сохраняем…";
      try {
        let body;
        if (order) {
          body = JSON.stringify({ ...snapshot, order });
        } else {
          const photo = canvas.hidden ? replacement : await new Promise(resolve => canvas.toBlob(resolve, "image/jpeg", 0.94));
          if (!photo) throw new Error();
          body = new FormData();
          body.append("index", index);
          body.append("snapshot", JSON.stringify(snapshot));
          body.append("photo", photo, canvas.hidden ? photo.name : "crop.jpg");
        }
        const result = await apiFetch(`/api/webapp/profile/photos/${order ? "reorder" : "replace"}`, { method: "POST", body });
        if (result?.status === "ok" || result?.httpStatus === 409) {
          dialog.close();
          showAppToast(result.status === "ok" ? "Галерея обновлена" : "Галерея изменилась. Проверь фото.");
          await loadProfile();
        } else {
          error.textContent = result?.detail || "Не удалось сохранить фото";
        }
      } catch {
        error.textContent = "Не удалось сохранить. Проверь фото и попробуй снова.";
      } finally {
        busy = dialog.inert = false;
      }
    }
    get("[data-left]").onclick = () => submit(orderFor(-1));
    get("[data-right]").onclick = () => submit(orderFor(1));
    save.onclick = () => submit(null);
    select(0);
    dialog.showModal();
  }

  // ─── Gallery Grid Builder (2 Top + 3/4 Bottom) ──────────────────────
  function buildGalleryGridHtml(photos, photosMeta, isOwnProfile = false) {
    const rawList = Array.isArray(photos) ? photos : [];
    const total = rawList.length;

    const getDeleteBtnHtml = (idx) => isOwnProfile ? `
      <button class="gallery-cell-delete-btn" data-delete-index="${idx}" title="Удалить это фото" aria-label="Удалить фото">
        <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="white" stroke-width="2.5" stroke-linecap="round" stroke-linejoin="round">
          <line x1="18" y1="6" x2="6" y2="18"></line>
          <line x1="6" y1="6" x2="18" y2="18"></line>
        </svg>
      </button>
    ` : "";

    const getPrimaryControlHtml = (idx) => {
      if (!isOwnProfile) return "";
      if (state.currentUser?.raw_photos?.[idx]?.is_main ?? (idx === 0)) {
        return `<div class="gallery-cell-primary-tag" title="Главное фото профиля"><span class="sm-icon sm-gallery-star" aria-hidden="true"></span> Главная</div>`;
      }
      return `<button type="button" class="gallery-cell-primary-btn" data-primary-index="${idx}" title="Сделать главной фотографией" aria-label="Сделать главной"><span class="sm-icon sm-gallery-star" aria-hidden="true"></span> Главная</button>`;
    };

    const uploadCellHtml = `
      <div class="gallery-upload-cell" id="galleryUploadCell" title="Загрузить новое фото" role="button" tabindex="0">
        <div class="gallery-upload-icon-circle">+</div>
        <div class="gallery-upload-text">Добавить<br/>фото</div>
      </div>
    `;

    // Case 0: No photos
    if (total === 0) {
      if (!isOwnProfile) return "";
      return `
        <div class="profile-gallery-grid">
          <div class="gallery-grid-row-top" style="grid-template-columns: 1fr;">
            <div class="gallery-upload-cell" id="galleryUploadCell" style="aspect-ratio: 16/10; border-radius: 18px;">
              <div class="gallery-upload-icon-circle">+</div>
              <div class="gallery-upload-text" style="font-size:13px;">Добавить фото в профиль</div>
            </div>
          </div>
        </div>
      `;
    }

    // Case 1: Exactly 1 photo
    if (total === 1) {
      const pm = photosMeta && photosMeta[0];
      const isPrivate = !isOwnProfile && pm && pm.is_private;

      if (isOwnProfile) {
        return `
          <div class="profile-gallery-grid">
            <div class="gallery-grid-row-top">
              <div class="gallery-grid-cell" data-gallery-index="0">
                <img src="${rawList[0]}" alt="Photo 1" data-gallery-photo />
                ${getPrimaryControlHtml(0)}
                ${getDeleteBtnHtml(0)}
              </div>
              ${uploadCellHtml}
            </div>
          </div>
        `;
      }

      return `
        <div class="profile-gallery-grid">
          <div class="gallery-grid-row-top" style="grid-template-columns: 1fr;">
            <div class="gallery-grid-cell" data-gallery-index="0" style="aspect-ratio: 16/10;">
              <img src="${rawList[0]}" alt="Photo 1" data-gallery-photo />
              ${isPrivate ? `
                <div class="photo-private-overlay">
                  <div class="photo-private-lock-icon"><span class="sm-icon sm-gallery-lock" aria-hidden="true"></span></div>
                  <div class="photo-private-text">Фото скрыто</div>
                  <div class="photo-private-subtext">Откроется после мэтча</div>
                </div>
              ` : ""}
            </div>
          </div>
        </div>
      `;
    }

    // Case 2+: Two or more photos
    const rowTop = rawList.slice(0, 2);
    let topHtml = rowTop.map((url, i) => {
      const pm = photosMeta && photosMeta[i];
      const isPrivate = !isOwnProfile && pm && pm.is_private;
      return `
        <div class="gallery-grid-cell" data-gallery-index="${i}">
          <img src="${url}" alt="Photo ${i + 1}" data-gallery-photo />
          ${getPrimaryControlHtml(i)}
          ${getDeleteBtnHtml(i)}
          ${isPrivate ? `
            <div class="photo-private-overlay">
              <div class="photo-private-lock-icon"><span class="sm-icon sm-gallery-lock" aria-hidden="true"></span></div>
              <div class="photo-private-text">Фото скрыто</div>
            </div>
          ` : ""}
        </div>
      `;
    }).join("");

    let bottomHtml = "";
    if (isOwnProfile) {
      const rowBottomPhotos = rawList.slice(2, 6);
      const rowBottomItems = rowBottomPhotos.map((url, idx) => {
        const actualIdx = idx + 2;
        return `
          <div class="gallery-grid-cell" data-gallery-index="${actualIdx}">
            <img src="${url}" alt="Photo ${actualIdx + 1}" data-gallery-photo />
            ${getPrimaryControlHtml(actualIdx)}
            ${getDeleteBtnHtml(actualIdx)}
          </div>
        `;
      });

      if (total < 6) {
        rowBottomItems.push(uploadCellHtml);
      }

      if (rowBottomItems.length > 0) {
        const bottomGridCols = rowBottomItems.length === 4 ? "grid-template-columns: repeat(4, 1fr);" : "";
        bottomHtml = `
          <div class="gallery-grid-row-bottom" style="${bottomGridCols}">
            ${rowBottomItems.join("")}
          </div>
        `;
      }
    } else {
      const rowBottom = rawList.slice(2, 5);
      const remaining = total > 5 ? total - 5 : 0;
      if (rowBottom.length > 0) {
        bottomHtml = `
          <div class="gallery-grid-row-bottom">
            ${rowBottom.map((url, idx) => {
              const actualIdx = idx + 2;
              const pm = photosMeta && photosMeta[actualIdx];
              const isPrivate = pm && pm.is_private;
              const isLastWithMore = (idx === 2 && remaining > 0);
              return `
                <div class="gallery-grid-cell" data-gallery-index="${actualIdx}">
                  <img src="${url}" alt="Photo ${actualIdx + 1}" data-gallery-photo />
                  ${isPrivate ? `
                    <div class="photo-private-overlay">
                      <div class="photo-private-lock-icon" style="font-size:16px;"><span class="sm-icon sm-gallery-lock" aria-hidden="true"></span></div>
                    </div>
                  ` : ""}
                  ${isLastWithMore ? `
                    <div class="gallery-grid-overlay-more">+${remaining}</div>
                  ` : ""}
                </div>
              `;
            }).join("")}
          </div>
        `;
      }
    }

    return `
      <div class="profile-gallery-grid">
        <div class="gallery-grid-row-top" style="${rowTop.length === 1 ? 'grid-template-columns: 1fr;' : ''}">
          ${topHtml}
        </div>
        ${bottomHtml}
      </div>
    `;
  }

  // ─── Hero Slider Swipe Handler ────────────────────────────────────
  function setupHeroSlider(containerEl, photos) {
    if (!containerEl || !photos || photos.length <= 1) return;
    const slider = containerEl.querySelector(".profile-hero-slider");
    const dots = containerEl.querySelectorAll(".profile-hero-dot");
    if (!slider) return;

    let activeIdx = 0;
    function updateSlide(newIdx) {
      activeIdx = Math.max(0, Math.min(newIdx, photos.length - 1));
      slider.style.transform = `translateX(-${activeIdx * 100}%)`;
      dots.forEach((d, i) => d.classList.toggle("active", i === activeIdx));
    }

    let touchStartX = 0;
    containerEl.addEventListener("touchstart", (e) => {
      touchStartX = e.changedTouches[0].screenX;
    }, { passive: true });

    containerEl.addEventListener("touchend", (e) => {
      const diffX = e.changedTouches[0].screenX - touchStartX;
      if (Math.abs(diffX) > 35) {
        if (diffX < 0 && activeIdx < photos.length - 1) {
          triggerHaptic("light");
          updateSlide(activeIdx + 1);
        } else if (diffX > 0 && activeIdx > 0) {
          triggerHaptic("light");
          updateSlide(activeIdx - 1);
        }
      }
    }, { passive: true });
  }

  // Helper: Open chat or message modal
  function handleProfileMessageClick(profile) {
    triggerHaptic("medium");
    const targetUserId = profile.user_id || profile.id;
    const curMode = state.currentUser?.mode || localStorage.getItem("studmatch_mode") || "dating";
    const existingMatch = (state.matches || []).find(
      (m) => ((m.partner && (m.partner.id === targetUserId || m.partner.user_id === targetUserId)) || m.user_id === targetUserId) &&
             (!m.mode || m.mode === curMode)
    );
    if (existingMatch) {
      closeDetailsSheet();
      openChat(existingMatch.id || existingMatch.match_id);
      return;
    }

    // Not matched yet: check privacy settings
    const whoCanMessage = profile.privacy?.who_can_message || "matches";
    if (whoCanMessage === "nobody") {
      showAppToast("🔒 Пользователь ограничил входящие сообщения");
    } else if (whoCanMessage === "everyone") {
      closeDetailsSheet();
      openSuperlikeModal(profile);
    } else {
      showAppToast("🔒 Сообщения доступны после взаимного мэтча. Поставьте лайк или суперлайк!");
    }
  }

  // 6. Детальная анкета пользователя (Универсальная карточка профиля для всех экранов)
  async function openDetailsSheet(profileOrId, options = {}) {
    triggerHaptic("medium");
    const body = document.getElementById("detailsSheetBody");
    if (!body || !detailsSheetOverlay) return;

    const reqSeq = ++detailsSheetSeq;
    const source = options.source || "feed";
    let profile = null;

    // Поддержка передачи как объекта анкеты, так и ID пользователя
    let targetId = null;
    if (typeof profileOrId === "number" || typeof profileOrId === "string") {
      targetId = profileOrId;
    } else if (profileOrId && typeof profileOrId === "object" && (!profileOrId.name || !profileOrId.photos)) {
      targetId = profileOrId.user_id || profileOrId.id;
    }

    if (targetId) {
      body.innerHTML = `
        <div style="display:flex;flex-direction:column;align-items:center;justify-content:center;min-height:360px;padding:60px 20px;gap:16px;color:var(--text-muted);">
          <div class="spinner" style="width:38px;height:38px;border:3px solid rgba(108,92,231,0.2);border-top-color:#6C5CE7;border-radius:50%;animation:spin 0.8s linear infinite;"></div>
          <div style="font-size:14px;font-weight:600;color:var(--text-main);">Загрузка анкеты...</div>
        </div>
      `;
      detailsSheetOverlay.classList.add("active");

      // Telegram BackButton интеграция
      if (tg?.BackButton) {
        tg.BackButton.show();
        if (chatScreenModal && chatScreenModal.style.display === "flex") {
          tg.BackButton.offClick(closeChat);
        }
        tg.BackButton.onClick(closeDetailsSheet);
      }

      try {
        const res = await apiFetch(`/api/webapp/user/${targetId}`);
        if (reqSeq !== detailsSheetSeq || !detailsSheetOverlay.classList.contains("active")) return;
        if (!res || !res.user) {
          body.innerHTML = `
            <div style="text-align:center;padding:60px 20px;color:#EF4444;">
              <div style="font-size:40px;margin-bottom:12px;">${uiIcon("sad").outerHTML}</div>
              <div style="font-size:16px;font-weight:700;margin-bottom:8px;color:var(--text-main);">Не удалось загрузить анкету</div>
              <p style="font-size:13px;color:var(--text-muted);margin-bottom:20px;">Возможно, профиль был скрыт или удалён</p>
              <button class="btn-secondary" id="closeErrDetailsSheetBtn" style="padding:10px 24px;">Закрыть</button>
            </div>
          `;
          document.getElementById("closeErrDetailsSheetBtn")?.addEventListener("click", closeDetailsSheet);
          return;
        }
        profile = res.user;
      } catch (err) {
        if (reqSeq !== detailsSheetSeq || !detailsSheetOverlay.classList.contains("active")) return;
        body.innerHTML = `
          <div style="text-align:center;padding:60px 20px;color:#EF4444;">
            <div style="font-size:40px;margin-bottom:12px;">${uiIcon("warning").outerHTML}</div>
            <div style="font-size:16px;font-weight:700;margin-bottom:8px;color:var(--text-main);">Ошибка сети</div>
            <button class="btn-secondary" id="closeErrDetailsSheetBtn" style="padding:10px 24px;">Закрыть</button>
          </div>
        `;
        document.getElementById("closeErrDetailsSheetBtn")?.addEventListener("click", closeDetailsSheet);
        return;
      }
    } else if (profileOrId && typeof profileOrId === "object") {
      profile = profileOrId;
    }

    if (!profile) return;

    const targetUserId = profile.user_id || profile.id;
    currentDetailsSheetUserId = String(targetUserId);
    const isMe = Boolean(
      profile.is_me ||
      (state.currentUser && String(state.currentUser.id) === String(targetUserId))
    );
    profile.is_me = isMe;

    const existingMatch = (state.matches || []).find(
      (m) =>
        (m.partner && (String(m.partner.id) === String(targetUserId) || String(m.partner.user_id) === String(targetUserId))) ||
        String(m.user_id) === String(targetUserId)
    );
    const hasMatch = Boolean(profile.has_match || existingMatch || source === "match" || source === "chat");
    profile.has_match = hasMatch;
    const matchId = profile.match_id || existingMatch?.id || existingMatch?.match_id;

    // Telegram username и разблокировка контактов
    const tgUsername = profile.tg_username || existingMatch?.partner?.tg_username || existingMatch?.tg_username;
    const isTgUnlocked = Boolean(profile.is_tg_unlocked || existingMatch?.is_tg_unlocked);

    // Показывать свайпы (Пропустить / Лайк / Суперлайк) ТОЛЬКО при просмотре из ленты свайпов не для себя и без мэтча
    const showSwipeFloating = (source === "feed" && !isMe && !hasMatch);

    const rawPhotos = profile.photos && profile.photos.length > 0
      ? profile.photos
      : [profile.avatar || "/static/webapp/assets/default_avatar.jpg"];

    const photosMeta = profile.photos_meta || rawPhotos.map((p, i) => ({ url: p, is_private: false, index: i }));
    const photos = rawPhotos;

    // Build Hero Slides
    const heroSlidesHtml = photos.map((url, i) => `
      <div class="profile-hero-slide" data-slide-index="${i}">
        <img src="${url}" class="profile-hero-img" alt="${escapeHtml(profile.name || 'Student')}" data-gallery-photo />
      </div>
    `).join("");

    // Build Hero Indicators
    const indicatorsHtml = photos.length > 1
      ? `<div class="profile-hero-indicators">${photos.map((_, i) => `<div class="profile-hero-dot ${i === 0 ? 'active' : ''}"></div>`).join("")}</div>`
      : "";

    // Subtitle text (University • Major • Course)
    const subtitleParts = [];
    if (profile.university_short || profile.university) subtitleParts.push(profile.university_short || profile.university);
    if (profile.major) subtitleParts.push(profile.major);
    if (profile.year) subtitleParts.push(`${profile.year} курс`);
    const subtitleText = subtitleParts.length > 0 ? subtitleParts.join(" • ") : "Студент StudMatch";

    // Online status indicator
    let onlineStatusHtml = "";
    if (profile.is_online) {
      onlineStatusHtml = `<span class="profile-online-badge" style="display:inline-flex;align-items:center;gap:4px;font-size:12px;font-weight:600;color:#10B981;margin-top:3px;"><span style="width:7px;height:7px;border-radius:50%;background:#10B981;display:inline-block;"></span>${escapeHtml(profile.online_status_text || "онлайн")}</span>`;
    } else if (profile.online_status_text) {
      onlineStatusHtml = `<span style="font-size:12px;font-weight:500;color:var(--text-muted);display:inline-block;margin-top:3px;">${escapeHtml(profile.online_status_text)}</span>`;
    }

    // Location text
    const locationText = [profile.city || profile.university_city, profile.university].filter(Boolean).join(", ");

    // Interests pills with checkmarks
    const tags = profile.tags || [];
    const interestsHtml = tags.map((t, idx) => `
      <span class="profile-interest-pill ${idx < 2 ? 'highlighted' : ''}">
        ${idx < 2 ? '<span class="profile-interest-check"><img class="sm-icon sm-symbol" src="/static/webapp/icons/ok.svg" alt="" /></span>' : ''}
        ${catalogIconHTML(t.emoji)} ${escapeHtml(t.name)}
      </span>
    `).join("");

    // Career information
    let careerHtml = "";
    const safePortfolioUrl = safeUrl(profile.career_portfolio_url, false);
    if (profile.career_goal || profile.career_custom_skills || safePortfolioUrl || profile.career_work_format) {
      careerHtml = `
        <div class="profile-card-section">
          <div class="profile-section-title-row">
            <h4 class="profile-section-title"><img class="sm-icon" src="/static/webapp/icons/career.svg" alt="" /> Карьера и навыки</h4>
          </div>
          <div class="profile-career-box">
            ${profile.career_work_format ? `<div class="profile-career-item"><b>Формат:</b> ${escapeHtml(profile.career_work_format)}</div>` : ""}
            ${profile.career_custom_skills ? `<div class="profile-career-item"><b>Навыки:</b> ${escapeHtml(profile.career_custom_skills)}</div>` : ""}
            ${profile.career_goal ? `<div class="profile-career-item"><b>Цель:</b> ${escapeHtml(profile.career_goal)}</div>` : ""}
            ${safePortfolioUrl ? `<a href="${escapeHtml(safePortfolioUrl)}" target="_blank" rel="noopener noreferrer" class="sheet-link-btn" style="margin-top:8px;">${uiIcon("link").outerHTML} Портфолио / Резюме</a>` : ""}
          </div>
        </div>
      `;
    }

    // Projects & Startups information
    let projectHtml = "";
    if (profile.project_role || profile.project_skills || profile.project_bio) {
      projectHtml = `
        <div class="profile-card-section">
          <div class="profile-section-title-row">
            <h4 class="profile-section-title"><img class="sm-icon" src="/static/webapp/icons/projects.svg" alt="" /> Проекты и стартапы</h4>
          </div>
          <div class="profile-career-box" style="background: rgba(245, 158, 11, 0.08); border: 1px solid rgba(245, 158, 11, 0.2);">
            ${profile.project_role ? `<div class="profile-career-item"><b>Роль в проектах:</b> ${escapeHtml(profile.project_role)}</div>` : ""}
            ${profile.project_skills ? `<div class="profile-career-item"><b>Стек / Навыки:</b> ${escapeHtml(profile.project_skills)}</div>` : ""}
            ${profile.project_bio ? `<div class="profile-career-item"><b>О себе:</b> ${escapeHtml(profile.project_bio)}</div>` : ""}
          </div>
        </div>
      `;
    }

    // Gallery Grid (FE-M7: в листе деталей всегда передаем isOwnProfile=false, чтобы не дублировать #galleryUploadCell)
    const galleryGridHtml = buildGalleryGridHtml(photos, photosMeta, false);

    // About text
    const bioText = profile.goal || profile.about || profile.bio || "";
    const isBioLong = bioText.length > 140;

    // Floating actions markup (skip / like / superlike)
    const floatingActionsHtml = showSwipeFloating ? `
      <div class="profile-floating-actions">
        <button class="floating-action-btn dislike" id="candidateDislikeBtn" title="Пропустить">
          <svg width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="#F97316" stroke-width="3" stroke-linecap="round">
            <line x1="18" y1="6" x2="6" y2="18"></line>
            <line x1="6" y1="6" x2="18" y2="18"></line>
          </svg>
        </button>
        <button class="floating-action-btn like" id="candidateLikeBtn" title="Лайк">
          <svg width="32" height="32" viewBox="0 0 24 24" fill="white">
            <path d="M12 21.35l-1.45-1.32C5.4 15.36 2 12.28 2 8.5 2 5.42 4.42 3 7.5 3c1.74 0 3.41.81 4.5 2.09C13.09 3.81 14.76 3 16.5 3 19.58 3 22 8.5c0 3.78-3.4 6.86-8.55 11.54L12 21.35z"/>
          </svg>
        </button>
        <button class="floating-action-btn superlike" id="candidateSuperlikeBtn" title="Суперлайк">
          <svg width="26" height="26" viewBox="0 0 24 24" fill="#8B5CF6">
            <path d="M12 2.5L15.09 8.76L22 9.77L17 14.64L18.18 21.5L12 18.25L5.82 21.5L7 14.64L2 9.77L8.91 8.76L12 2.5Z"/>
          </svg>
        </button>
      </div>
    ` : "";

    // Header Airplane button
    const isChatOpenForPartner = Boolean(
      chatScreenModal &&
      chatScreenModal.style.display === "flex" &&
      currentChatPartner &&
      String(currentChatPartner.id) === String(targetUserId)
    );
    const airplaneBtnHtml = isMe ? "" : `
      <button class="profile-airplane-btn" id="candidateAirplaneBtn" title="${hasMatch ? (isChatOpenForPartner ? 'Вернуться в чат' : 'Открыть чат') : 'Написать сообщение'}">
        <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#FF4B6E" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
          <line x1="22" y1="2" x2="11" y2="13"></line>
          <polygon points="22 2 15 22 11 13 2 9 22 2"></polygon>
        </svg>
      </button>
    `;

    // Action buttons at the bottom of the card
    let actionButtonsHtml = "";
    if (isMe) {
      actionButtonsHtml = `
        <div style="display:flex;flex-direction:column;gap:10px;">
          <div style="background:rgba(108,92,231,0.08);color:var(--primary, #6C5CE7);padding:12px 16px;border-radius:14px;font-size:13.5px;font-weight:700;text-align:center;">
            <img class="sm-icon" src="/static/webapp/icons/profile.svg" alt="" /> Это ваш профиль
          </div>
          <button type="button" class="btn-primary" id="btnEditMyProfileFromDetails" style="width:100%;padding:14px;font-weight:700;border-radius:14px;">
            ${uiIcon("settings").outerHTML} Редактировать анкету
          </button>
        </div>
      `;
    } else if (hasMatch) {
      const chatBtnText = isChatOpenForPartner ? "💬 Вернуться в чат" : "💬 Чат в приложении";

      if (isTgUnlocked && tgUsername) {
        const cleanTg = tgUsername.replace(/^@/, "").trim();
        actionButtonsHtml = `
          <div style="display:flex;flex-direction:column;gap:10px;">
            <button type="button" class="btn-primary" id="btnOpenTelegramDirectDetails" style="width:100%;background:linear-gradient(135deg, #229ED9, #0088cc);color:#fff;font-weight:700;padding:14px;border-radius:14px;">
              ${uiIcon("send").outerHTML} Написать в Telegram (@${escapeHtml(cleanTg)})
            </button>
            <button type="button" class="btn-secondary" id="btnOpenChatFromDetails" style="width:100%;padding:13px;border-radius:14px;font-weight:600;">
              ${symbolHTML(chatBtnText)}
            </button>
          </div>
        `;
      } else {
        actionButtonsHtml = `
          <button type="button" class="btn-primary" id="btnOpenChatFromDetails" style="width:100%;padding:14px;font-weight:700;border-radius:14px;">
            ${symbolHTML(chatBtnText)}
          </button>
        `;
      }
    } else if (source === "likes") {
      actionButtonsHtml = `
        <div class="sheet-likes-actions-row">
          <button type="button" class="btn-sheet-like-pass" id="btnSheetPassLike">
            ${uiIcon("close").outerHTML} Пропустить
          </button>
          <button type="button" class="btn-sheet-like-accept" id="btnSheetAcceptLike">
            <img class="sm-icon" src="/static/webapp/icons/likes.svg" alt="" /> Взаимно
          </button>
        </div>
      `;
    } else if (source !== "feed") {
      actionButtonsHtml = `
        <div style="display:flex;flex-direction:column;gap:10px;">
          <div style="background:var(--surface-subtle, #f1f5f9);color:var(--text-muted, #64748b);padding:12px 16px;border-radius:14px;font-size:13px;font-weight:500;text-align:center;line-height:1.4;">
            ${uiIcon("sparkles").outerHTML} Общение станет доступно после взаимного лайка в ленте свайпов
          </div>
          <button type="button" class="btn-primary" id="btnGoToExploreFromDetails" style="width:100%;padding:13px;border-radius:14px;font-weight:700;">
            ${uiIcon("search").outerHTML} Искать анкеты в ленте
          </button>
        </div>
      `;
    }

    // Additional actions: Rating transfer, Campus Gift, Admin toolbar, Report
    let additionalActionsHtml = "";
    if (!isMe) {
      additionalActionsHtml += `
        <button type="button" class="btn-send-gift" id="sheetSendGiftBtn" data-recipient-id="${targetUserId}">
          <span class="btn-gift-icon"><img class="sm-icon" src="/static/webapp/icons/gift.svg" alt="" /></span>
          <span>Отправить подарок</span>
        </button>
        <button type="button" class="btn-send-rating" id="sheetSendRatingBtn" data-alias-btn="matchSendRatingBtn">
          <span class="btn-rating-icon">${uiIcon("star").outerHTML}</span>
          <span class="btn-rating-text">Отправить рейтинг (+1 б.)</span>
          <span class="btn-rating-balance" id="sheetRatingBalance">${state.currentUser?.superlike_balance || 0} ${uiIcon("star").outerHTML}</span>
        </button>
      `;
    }

    if (state.currentUser?.is_superadmin || state.currentUser?.id === 149620234) {
      additionalActionsHtml += `
        <div class="admin-quick-toolbar" style="padding:12px;background:#f8f9fe;border-radius:14px;border:1px dashed #6c5ce7;">
          <div style="font-size:11px;font-weight:700;color:#6c5ce7;text-transform:uppercase;margin-bottom:8px;display:flex;align-items:center;gap:6px;">
            ${uiIcon("crown").outerHTML} Панель управления (Superadmin)
          </div>
          <div style="display:flex;gap:8px;">
            <button class="btn-primary" id="sheetAdminPremBtn" style="font-size:12px;padding:8px 12px;background:${profile.is_premium ? '#ff7675' : 'linear-gradient(135deg, #FFD700, #FFA500)'};color:#fff;border:none;">
              ${symbolHTML(profile.is_premium ? "💎 Снять Премиум" : "👑 Выдать Премиум (1 год)")}
            </button>
            <button class="btn-secondary" id="sheetAdminVerifyBtn" style="font-size:12px;padding:8px 12px;">
              <img class="sm-icon" src="/static/webapp/icons/verified.svg" alt="" /> ${profile.is_verified ? "Снять статус" : "Верифицировать"}
            </button>
          </div>
        </div>
      `;
    }

    if (!isMe) {
      additionalActionsHtml += `
        <button class="sheet-report-btn" id="sheetReportBtn">
          ${uiIcon("flag").outerHTML} Пожаловаться на анкету
        </button>
      `;
    }

    const frameCode = profile.equipped_frame;
    let frameClass = "frame-none";
    let frameBadge = "";
    let frameTitle = "";
    if (frameCode === "frame_gold") {
      frameClass = "frame-gold";
      frameBadge = "👑";
      frameTitle = "🥇 «Отличник»";
    } else if (frameCode === "frame_headman") {
      frameClass = "frame-headman";
      frameBadge = "🎓";
      frameTitle = "👔 «Староста»";
    } else if (frameCode === "frame_neon") {
      frameClass = "frame-neon";
      frameBadge = "⚡";
      frameTitle = "🌌 «Неон»";
    }

    body.innerHTML = `
      <div class="profile-view-wrapper">
        <!-- Top Hero Section -->
        <div class="profile-hero-wrap ${frameClass}" id="candidateHeroWrap">
          <button class="profile-hero-back-btn" id="closeCandidateSheetBtn" aria-label="Назад">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#E53935" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">
              <polyline points="15 18 9 12 15 6"></polyline>
            </svg>
          </button>
          ${frameCode ? `<div class="profile-hero-frame-badge ${frameClass}">${symbolHTML(frameBadge)} ${escapeHtml(frameTitle)}</div>` : ''}
          ${indicatorsHtml}
          <div class="profile-hero-gradient-top"></div>
          <div class="profile-hero-gradient-bottom"></div>
          <div class="profile-hero-slider">
            ${heroSlidesHtml}
          </div>
        </div>

        <!-- White Content Card -->
        <div class="profile-sheet-card ${showSwipeFloating ? '' : 'no-floating'}">
          ${!showSwipeFloating ? '<div class="sheet-drag-pill"></div>' : ''}
          ${floatingActionsHtml}

          <!-- Header: Name, Age, Subtitle & Airplane Button -->
          <div class="profile-header-row">
            ${frameCode ? `
              <div class="profile-header-avatar-col">
                <div class="shop-frame-avatar-preview ${frameClass}" title="${escapeHtml(frameTitle)}">
                  <img src="${photos[0]}" class="shop-frame-avatar-img" alt="Avatar" data-gallery-photo />
                  <span class="shop-frame-badge">${symbolHTML(frameBadge)}</span>
                </div>
              </div>
            ` : ''}
            <div class="profile-header-left">
              <h2 class="profile-name-title">
                ${escapeHtml(profile.name || "Студент")}${profile.age ? `, ${profile.age}` : ""}
                ${profile.is_verified ? uiIcon("verified").outerHTML : ""} ${profile.is_premium ? uiIcon("premium").outerHTML : ""}
                <span class="sheet-rating-badge match-rating-badge" id="sheetRatingBadge" data-alias-badge="matchRatingBadge"><img class="sm-icon" src="/static/webapp/icons/rating.svg" alt="" /> <span id="sheetRatingVal">${profile.rating_score || 0}</span></span>
              </h2>
              <p class="profile-role-subtitle">${escapeHtml(subtitleText)}</p>
              ${onlineStatusHtml}
              ${frameCode ? `
                <div class="profile-frame-active-pill ${frameClass}">
                  <span>${symbolHTML(frameBadge)}</span>
                  <span>Рамка: ${symbolHTML(frameTitle)}</span>
                </div>
              ` : ''}
            </div>
            ${airplaneBtnHtml}
          </div>

          <!-- Section: Location -->
          <div class="profile-card-section">
            <div class="profile-section-title-row">
              <h4 class="profile-section-title">Локация</h4>
            </div>
            <div class="profile-location-wrap">
              <p class="profile-location-text">${escapeHtml(locationText || "Не указана")}</p>
              ${profile.distance ? `<span class="profile-distance-badge">${uiIcon("location").outerHTML} ${escapeHtml(String(profile.distance))} км</span>` : ""}
            </div>
          </div>

          <!-- Section: Superlike Quote (If opened from likes with comment) -->
          ${(options.comment || options.is_superlike) ? `
            <div class="sheet-superlike-quote">
              <div class="sheet-superlike-label">
                <span>${uiIcon("star").outerHTML}</span> ${options.is_superlike ? "Вам поставили Суперлайк" : "Сообщение к симпатии"}
              </div>
              ${options.comment ? `<div class="sheet-superlike-text">«${escapeHtml(options.comment)}»</div>` : ""}
            </div>
          ` : ""}

          <!-- Section: About -->
          ${bioText ? `
            <div class="profile-card-section">
              <div class="profile-section-title-row">
                <h4 class="profile-section-title">О себе</h4>
              </div>
              <div class="profile-about-text ${isBioLong ? 'clamped' : ''}" id="candidateAboutText">
                ${escapeHtml(bioText)}
              </div>
              ${isBioLong ? `<button class="profile-readmore-btn" id="candidateReadMoreBtn">Читать дальше</button>` : ""}
            </div>
          ` : ""}

          <!-- Section: Interests -->
          ${tags.length > 0 ? `
            <div class="profile-card-section">
              <div class="profile-section-title-row">
                <h4 class="profile-section-title">Интересы</h4>
              </div>
              <div class="profile-interests-wrap">
                ${interestsHtml}
              </div>
              ${profile.custom_interests ? `<p style="font-size:13.5px;color:#6B7280;margin-top:8px;">${escapeHtml(profile.custom_interests)}</p>` : ""}
            </div>
          ` : ""}

          <!-- Section: Career (if exists) -->
          ${careerHtml}

          <!-- Section: Projects (if exists) -->
          ${projectHtml}

          <!-- Section: Gallery -->
          ${photos.length > 0 ? `
            <div class="profile-card-section">
              <div class="profile-section-title-row">
                <h4 class="profile-section-title">Галерея</h4>
                <button class="profile-section-action-link" id="candidateSeeAllBtn">Все фото (${photos.length})</button>
              </div>
              ${galleryGridHtml}
            </div>
          ` : ""}

          <!-- Section: Campus Gifts Showcase -->
          <div class="profile-card-section profile-gifts-section" id="sheetProfileGiftsSection">
            <div class="profile-gifts-header">
              <div class="profile-gifts-title">
                <span><img class="sm-icon" src="/static/webapp/icons/gift.svg" alt="" /></span> Витрина подарков
              </div>
              <span class="profile-gifts-count" id="sheetGiftsCount">0</span>
            </div>
            <div class="profile-gifts-scroll" id="sheetGiftsScroll">
              <div style="font-size:12px;color:var(--text-muted);padding:6px 0;">Загрузка подарков...</div>
            </div>
          </div>

          <!-- Bottom Actions (Adaptive + Rating + Admin + Report) -->
          <div style="margin-top: 24px; display: flex; flex-direction: column; gap: 12px;">
            ${actionButtonsHtml}
            ${additionalActionsHtml}
          </div>
        </div>
      </div>
    `;

    detailsSheetOverlay.classList.add("active");

    // Telegram BackButton интеграция
    if (tg?.BackButton) {
      tg.BackButton.show();
      if (chatScreenModal && chatScreenModal.style.display === "flex") {
        tg.BackButton.offClick(closeChat);
      }
      tg.BackButton.onClick(closeDetailsSheet);
    }

    // Setup hero slider gestures
    const heroWrap = document.getElementById("candidateHeroWrap");
    setupHeroSlider(heroWrap, photos);

    // Hero photo tap -> open fullscreen gallery
    heroWrap?.querySelectorAll(".profile-hero-slide").forEach((slide, i) => {
      slide.addEventListener("click", () => {
        openFullscreenGallery(photos, i);
      });
    });

    // Gallery cells tap -> open fullscreen gallery
    body.querySelectorAll(".gallery-grid-cell").forEach((cell) => {
      cell.addEventListener("click", () => {
        const idx = parseInt(cell.dataset.galleryIndex, 10) || 0;
        openFullscreenGallery(photos, idx);
      });
    });

    document.getElementById("candidateSeeAllBtn")?.addEventListener("click", () => {
      openFullscreenGallery(photos, 0);
    });

    // Read more toggle
    const readMoreBtn = document.getElementById("candidateReadMoreBtn");
    const aboutText = document.getElementById("candidateAboutText");
    if (readMoreBtn && aboutText) {
      readMoreBtn.addEventListener("click", () => {
        triggerHaptic("light");
        const isClamped = aboutText.classList.contains("clamped");
        if (isClamped) {
          aboutText.classList.remove("clamped");
          readMoreBtn.textContent = "Свернуть";
        } else {
          aboutText.classList.add("clamped");
          readMoreBtn.textContent = "Читать дальше";
        }
      });
    }

    // Close button
    document.getElementById("closeCandidateSheetBtn")?.addEventListener("click", closeDetailsSheet);

    // Airplane / Direct message button
    document.getElementById("candidateAirplaneBtn")?.addEventListener("click", () => {
      if (isMe) return;
      if (hasMatch) {
        if (isChatOpenForPartner) {
          closeDetailsSheet();
          return;
        }
        closeDetailsSheet();
        if (matchId) {
          openChat(matchId);
        } else {
          switchTab("matches");
        }
      } else if (source === "feed") {
        handleProfileMessageClick(profile);
      } else {
        showAppToast("✨ Общение станет доступно после взаимного лайка в ленте свайпов");
      }
    });

    // Reaction buttons (Swipe Floating)
    if (showSwipeFloating) {
      document.getElementById("candidateDislikeBtn")?.addEventListener("click", () => {
        closeDetailsSheet();
        handleSwipeAction(profile, "skip");
      });
      document.getElementById("candidateSuperlikeBtn")?.addEventListener("click", () => {
        closeDetailsSheet();
        openSuperlikeModal(profile);
      });
      document.getElementById("candidateLikeBtn")?.addEventListener("click", () => {
        closeDetailsSheet();
        handleSwipeAction(profile, "like");
      });
    }

    // Adaptive action buttons
    document.getElementById("btnEditMyProfileFromDetails")?.addEventListener("click", () => {
      closeDetailsSheet();
      openProfileEditModal("dating");
    });

    document.getElementById("btnGoToExploreFromDetails")?.addEventListener("click", () => {
      closeDetailsSheet();
      switchTab("explore");
    });

    document.getElementById("btnOpenTelegramDirectDetails")?.addEventListener("click", () => {
      triggerHaptic("medium");
      openTelegramContact(tgUsername);
    });

    document.getElementById("btnOpenChatFromDetails")?.addEventListener("click", () => {
      closeDetailsSheet();
      if (isChatOpenForPartner) {
        return;
      }
      if (matchId) {
        openChat(matchId);
      } else {
        switchTab("matches");
      }
    });

    // Likes actions from Candidate Sheet
    document.getElementById("btnSheetAcceptLike")?.addEventListener("click", async () => {
      triggerHaptic("medium");
      closeDetailsSheet();
      await window.acceptLike(targetUserId, profile);
    });

    document.getElementById("btnSheetPassLike")?.addEventListener("click", () => {
      triggerHaptic("light");
      closeDetailsSheet();
      if (window.scheduleSkipLike) {
        window.scheduleSkipLike(targetUserId, null, profile);
      }
    });

    // Rating and Report (handles sheetSendRatingBtn and matchSendRatingBtn)
    (document.getElementById("sheetSendRatingBtn") || document.getElementById("matchSendRatingBtn"))?.addEventListener("click", () => {
      handleSendRatingToUser(targetUserId, (newRating, remainingBalance) => {
        profile.rating_score = newRating;
        const rVal = document.getElementById("sheetRatingVal") || document.getElementById("matchRatingVal");
        if (rVal) rVal.textContent = newRating;
        const bTag = document.getElementById("sheetRatingBalance") || document.getElementById("matchRatingBalance");
        if (bTag) setSymbolLabel(bTag, `${remainingBalance} ⭐`);
        const topCardRating = document.querySelector(".card.top-card .card-rating-badge span");
        if (topCardRating) topCardRating.textContent = newRating;
      });
    });

    document.getElementById("sheetReportBtn")?.addEventListener("click", () => {
      closeDetailsSheet();
      openReportModal(profile);
    });

    // Admin buttons
    if (state.currentUser?.is_superadmin || state.currentUser?.id === 149620234) {
      document.getElementById("sheetAdminPremBtn")?.addEventListener("click", async () => {
        triggerHaptic("medium");
        await window.adminUserAction(targetUserId, "grant_premium");
        profile.is_premium = !profile.is_premium;
        const btn = document.getElementById("sheetAdminPremBtn");
        if (btn) {
          btn.innerHTML = symbolHTML(profile.is_premium ? "💎 Снять Премиум" : "👑 Выдать Премиум (1 год)");
          btn.style.background = profile.is_premium ? "#ff7675" : "linear-gradient(135deg, #FFD700, #FFA500)";
        }
        await loadStories();
      });
      document.getElementById("sheetAdminVerifyBtn")?.addEventListener("click", async () => {
        triggerHaptic("medium");
        await window.adminUserAction(targetUserId, "grant_verified");
        profile.is_verified = !profile.is_verified;
        const btn = document.getElementById("sheetAdminVerifyBtn");
        if (btn) {
          btn.innerHTML = `<img class="sm-icon" src="/static/webapp/icons/verified.svg" alt="" /> ${profile.is_verified ? "Снять статус" : "Верифицировать"}`;
        }
        await loadStories();
      });
    }

    // Campus Gift Button & Profile Gifts
    document.getElementById("sheetSendGiftBtn")?.addEventListener("click", () => {
      openSendGiftModal(profile);
    });
    loadAndRenderProfileGifts(targetUserId, isMe);
  }

  function closeDetailsSheet() {
    currentDetailsSheetUserId = null;
    triggerHaptic("light");
    detailsSheetOverlay.classList.remove("active");
    if (chatScreenModal && chatScreenModal.style.display === "flex") {
      if (tg?.BackButton) {
        tg.BackButton.show();
        tg.BackButton.offClick(closeDetailsSheet);
        tg.BackButton.onClick(closeChat);
      }
    } else {
      if (tg?.BackButton) {
        tg.BackButton.offClick(closeDetailsSheet);
        tg.BackButton.hide();
      }
    }
  }

  window.openDetailsSheet = openDetailsSheet;
  window.closeDetailsSheet = closeDetailsSheet;

  detailsSheetOverlay?.addEventListener("click", (e) => {
    if (e.target === detailsSheetOverlay) closeDetailsSheet();
  });

  // Текст — только запрос. Сохранить можно лишь ID выбранной подсказки.
  function createUniversityPicker(field) {
    const input = document.getElementById(field);
    const clear = document.getElementById(field + "Clear");
    const hint = document.getElementById(field + "Hint");
    const results = document.getElementById(field + "Results");
    let selectedId = null, originalId = null;
    let timer, pending;

    function stopSearch() {
      clearTimeout(timer);
      pending?.abort();
      results.replaceChildren();
      hint.textContent = "";
      input.removeAttribute("aria-invalid");
    }

    function select(id, label) {
      stopSearch();
      selectedId = id;
      input.value = label;
      clear.hidden = !label || input.disabled;
    }

    async function search(q, offset = 0) {
      const controller = new AbortController();
      pending = controller;
      const params = new URLSearchParams({ q, limit: 10, offset });
      hint.textContent = "Ищем вуз…";
      try {
        const data = await apiFetch(`/api/webapp/universities?${params}`, { signal: controller.signal });
        if (controller.signal.aborted) return;
        if (!data?._httpOk || !Array.isArray(data.items)) throw new Error("universities");
        for (const item of data.items) {
          if (!Number.isInteger(item.id) || item.id <= 0) continue;
          const option = document.createElement("button");
          option.type = "button";
          const title = document.createElement("strong");
          title.textContent = item.short_name || item.name;
          const description = document.createElement("span");
          description.textContent = [item.name !== title.textContent && item.name, item.city].filter(Boolean).join(" · ");
          option.append(title, description);
          option.addEventListener("click", () => select(item.id, title.textContent));
          results.append(option);
        }
        hint.textContent = results.childElementCount
          ? (q ? "Выберите вуз из списка" : "Выберите из списка или введите название, сокращение или город")
          : (q ? "Вуз не найден. Уточните запрос или нажмите ×, чтобы пропустить." : "В справочнике пока нет вузов");
        if (data.has_more && data.items.length) {
          const more = document.createElement("button");
          more.type = "button";
          more.textContent = "Показать ещё";
          more.addEventListener("click", () => {
            more.remove();
            search(q, offset + data.items.length);
          });
          results.append(more);
        }
      } catch (error) {
        if (!controller.signal.aborted) hint.textContent = "Не удалось загрузить вузы. Попробуйте ещё раз или очистите поле.";
      }
    }

    const fieldRoot = input.closest(".campus-field");
    function browseDirectory() {
      if (input.disabled || selectedId || input.value.trim() || results.childElementCount) return;
      stopSearch();
      timer = setTimeout(() => search(""), 120);
    }
    input.addEventListener("focus", browseDirectory);
    input.addEventListener("click", browseDirectory);
    document.addEventListener("click", event => {
      // Не сворачиваем список при нажатии «Показать ещё»: сама кнопка уже удалена.
      if (!event.composedPath().includes(fieldRoot) && !input.value.trim() && !input.disabled) stopSearch();
    });
    clear.addEventListener("click", () => select(null, ""));
    input.addEventListener("input", () => {
      stopSearch();
      selectedId = null;
      const q = input.value.trim();
      clear.hidden = !q;
      timer = setTimeout(() => search(q), 220);
    });
    return {
      get id() { return input.disabled ? null : selectedId; },
      get changed() { return !input.disabled && selectedId !== originalId; },
      get label() { return input.value; },
      load(data) {
        originalId = data.university_id || null;
        input.disabled = Boolean(data.university_locked ?? data.is_verified);
        select(originalId, originalId || input.disabled ? data.university_short || data.university || "" : "");
        if (input.disabled) hint.textContent = "Вуз подтверждён. Изменить его нельзя.";
      },
      validate(reveal) {
        if (input.disabled || selectedId || !input.value.trim()) return true;
        reveal?.();
        input.setAttribute("aria-invalid", "true");
        hint.textContent = "Выберите вуз из списка или очистите поле кнопкой ×.";
        input.focus();
        return false;
      },
      stopSearch,
    };
  }

  // 7. Фильтры поиска (Explore Filters)
  const filterUniversity = createUniversityPicker("filterUniversity");
  const coursePills = Array.from(document.querySelectorAll("#coursePills .course-pill"));
  const courseYears = coursePills.map(pill => Number(pill.dataset.year)).filter(Boolean);
  let selectedYears = [];

  function selectYears(years) {
    selectedYears = courseYears.filter(year => years.includes(year));
    if (selectedYears.length === courseYears.length) selectedYears = [];
    coursePills.forEach(pill => {
      const year = Number(pill.dataset.year);
      const active = year ? selectedYears.includes(year) : !selectedYears.length;
      pill.classList.toggle("active", active);
      pill.setAttribute("aria-pressed", String(active));
    });
  }

  function fillFilters(data) {
    document.getElementById("filterMinAge").value = data.min_age || 18;
    document.getElementById("filterMaxAge").value = data.max_age || 60;
    document.getElementById("filterMajor").value = data.major === "all" ? "" : (data.major || "");
    filterUniversity.load(data);
    // Старые фильтры содержат только границы диапазона. Явный [] означает все курсы.
    selectYears(Array.isArray(data.years) ? data.years : courseYears.filter(year =>
      year >= (data.min_year || 1) && year <= (data.max_year || 6)
    ));
    document.querySelectorAll("#genderFilterPills .gender-pill").forEach(pill => {
      pill.classList.toggle("active", pill.dataset.gender === (data.gender || "all"));
    });
  }

  async function openFiltersModal() {
    triggerHaptic("medium");
    try {
      const data = await apiFetch("/api/webapp/filters");
      if (!data?._httpOk || data.status === "error") throw new Error("filters");
      fillFilters(data);
      filtersModal.classList.add("active");
    } catch (e) {
      showAppToast("Не удалось загрузить фильтры. Попробуйте ещё раз.");
    }
  }

  function closeFiltersModal() {
    filterUniversity.stopSearch();
    filtersModal.classList.remove("active");
  }

  async function saveFilters(reset) {
    if (!reset && !filterUniversity.validate()) return;
    const saveBtn = document.getElementById("saveFiltersBtn");
    const resetBtn = document.getElementById("resetFiltersBtn");
    const years = reset ? [] : selectedYears;
    const minAge = reset ? 18 : document.getElementById("filterMinAge").valueAsNumber;
    const maxAge = reset ? 60 : document.getElementById("filterMaxAge").valueAsNumber;
    if (!Number.isInteger(minAge) || !Number.isInteger(maxAge) || minAge < 18 || maxAge > 60 || minAge > maxAge) {
      showAppToast("Проверьте диапазон возраста: от 18 до 60 лет, минимум не больше максимума.");
      return;
    }
    const payload = {
      min_age: minAge,
      max_age: maxAge,
      gender: reset ? "all" : document.querySelector("#genderFilterPills .gender-pill.active")?.dataset.gender || "all",
      university_id: reset ? null : filterUniversity.id,
      major: reset ? "all" : document.getElementById("filterMajor").value.trim() || "all",
      years,
      min_year: years[0] || 1,
      max_year: years[years.length - 1] || 6,
    };
    triggerHaptic("medium");
    saveBtn.disabled = resetBtn.disabled = true;
    try {
      const result = await apiFetch("/api/webapp/filters", { method: "POST", body: JSON.stringify(payload) });
      if (!result?._httpOk || result.status === "error") throw new Error("filters");
      if (reset) fillFilters(payload);
      closeFiltersModal();
      if (state.currentUser?.mode === "career" && currentCareerView === "networking" && currentCareerNetworkingView === "feed") {
        await loadCareerFeed();
        return;
      }
      state.feed = [];
      state.currentCardIndex = 0;
      activeCardDragAbortController?.abort();
      deckContainer.replaceChildren();
      deckEmpty.style.display = "none";
      loadFeed();
    } catch (e) {
      showAppToast("Не удалось сохранить фильтры. Попробуйте ещё раз.");
    } finally {
      saveBtn.disabled = resetBtn.disabled = false;
    }
  }

  function setupModalListeners() {
    document.getElementById("closeFiltersBtn")?.addEventListener("click", closeFiltersModal);
    document.getElementById("saveFiltersBtn")?.addEventListener("click", () => saveFilters(false));
    document.getElementById("resetFiltersBtn")?.addEventListener("click", () => saveFilters(true));
    
    // Gender pills (Filters Modal)
    document.querySelectorAll("#genderFilterPills .gender-pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        triggerHaptic("light");
        document.querySelectorAll("#genderFilterPills .gender-pill").forEach((p) => p.classList.remove("active"));
        pill.classList.add("active");
      });
    });

    coursePills.forEach(pill => {
      pill.addEventListener("click", () => {
        triggerHaptic("light");
        const year = Number(pill.dataset.year);
        if (!year) selectYears([]);
        else if (selectedYears.includes(year)) selectYears(selectedYears.filter(y => y !== year));
        else selectYears([...selectedYears, year]);
      });
    });

    // Superlike Modal
    const commentInput = document.getElementById("superlikeComment");
    const charCount = document.getElementById("commentCharCount");
    commentInput?.addEventListener("input", () => {
      if (charCount) charCount.textContent = `${commentInput.value.length}/200`;
    });

    document.getElementById("closeSuperlikeBtn")?.addEventListener("click", () => superlikeModal.classList.remove("active"));
    document.getElementById("sendSuperlikeWithCommentBtn")?.addEventListener("click", () => {
      const balance = state.currentUser?.superlike_balance || 0;
      if (balance <= 0) {
        const msg = "⭐ У вас пока нет суперлайков. Пригласите однокурсника по ссылке в боте, чтобы получить +3 ⭐ бесплатно!";
        if (tg && tg.showAlert) tg.showAlert(msg);
        else alert(msg);
        return;
      }
      const candidate = state.selectedCandidateForSuperlike;
      const comment = commentInput.value.trim();
      superlikeModal.classList.remove("active");
      if (candidate) handleSwipeAction(candidate, "superlike", comment);
    });
    document.getElementById("sendSuperlikeQuickBtn")?.addEventListener("click", () => {
      const balance = state.currentUser?.superlike_balance || 0;
      if (balance <= 0) {
        const msg = "⭐ У вас пока нет суперлайков. Пригласите однокурсника по ссылке в боте, чтобы получить +3 ⭐ бесплатно!";
        if (tg && tg.showAlert) tg.showAlert(msg);
        else alert(msg);
        return;
      }
      const candidate = state.selectedCandidateForSuperlike;
      superlikeModal.classList.remove("active");
      if (candidate) handleSwipeAction(candidate, "superlike", null);
    });

    // Report Modal
    document.getElementById("closeReportBtn")?.addEventListener("click", () => reportModal.classList.remove("active"));
    document.getElementById("cancelReportBtn")?.addEventListener("click", () => reportModal.classList.remove("active"));
    document.getElementById("submitReportBtn")?.addEventListener("click", async () => {
      const candidate = state.selectedCandidateForReport;
      if (!candidate) return;
      const checkedReason = document.querySelector('input[name="reportReason"]:checked')?.value || "Другое";

      triggerHaptic("heavy");
      const reportedUserId = candidate.user_id || candidate.id;
      if (candidate.matchId) {
        await apiFetch(`/api/webapp/matches/${candidate.matchId}/report`, {
          method: "POST",
          body: JSON.stringify({
            reason: checkedReason,
            details: "Жалоба отправлена из диалога",
          }),
        });
        reportModal.classList.remove("active");
        closeChat();
      } else {
        await apiFetch("/api/webapp/report", {
          method: "POST",
          body: JSON.stringify({
            reported_id: reportedUserId,
            reason: checkedReason,
          }),
        });
        reportModal.classList.remove("active");
        const topCard = deckContainer.querySelector(`.swipe-card[data-user-id="${reportedUserId}"]`);
        if (topCard) {
          topCard.style.transition = "transform 0.3s, opacity 0.3s";
          topCard.style.transform = "translate(0, 500px) scale(0.8)";
          topCard.style.opacity = "0";
          setTimeout(() => {
            topCard.remove();
            state.currentCardIndex++;
            renderCardStack();
          }, 300);
        }
      }
    });

    document.getElementById("matchCloseBtn")?.addEventListener("click", () => {
      matchModal.classList.remove("active");
    });

    setupPrivacyListeners();
    setupLegalDocsListeners();
    setupProfileEditListeners();
    setupVerificationListeners();
  }

  // 7.1. Модальное окно настроек приватности профиля
  function showAudiencePreview() {
    const modal = document.createElement('dialog');
    modal.id = 'audiencePreview';
    modal.setAttribute('aria-labelledby', 'previewTitle');
    modal.innerHTML = `<header><h2 id="previewTitle">Как меня видят</h2>
      <form method="dialog"><button aria-label="Закрыть">✕</button></form></header>
      <div role="group" aria-label="Кто смотрит"></div><article aria-live="polite"></article>`;
    document.getElementById('profileContainer').append(modal);
    modal.onclose = () => modal.remove();
    const group = modal.querySelector('[role=group]');
    const article = modal.querySelector('article');
    const labels = {name:'Имя', age:'Возраст', year:'Курс', university:'Вуз', major:'Специальность',
      goal:'Цель', tags:'Интересы', custom_interests:'Увлечения', rating_score:'Рейтинг',
      career_goal:'Карьерная цель', career_work_format:'Формат', skills:'Навыки',
      career_portfolio_url:'Портфолио', roles:'Возможные роли'};
    let sequence = 0;
    async function load(role) {
      const request = ++sequence;
      for (const button of group.children) button.setAttribute('aria-pressed', String(button.dataset.audience === role));
      article.textContent = 'Загрузка…';
      try {
        const data = await apiFetch('/api/webapp/profile/preview/' + role);
        if (!modal.open || request !== sequence) return;
        if (!data?.card || !data.note) throw new Error('preview');
        article.textContent = data.note;
        for (const src of data.card.photos || []) {
          const photo = new Image();
          photo.alt = 'Фото анкеты';
          photo.src = src;
          article.append(photo);
        }
        for (const [key, label] of Object.entries(labels)) {
          const value = data.card[key];
          if (value == null) continue;
          const line = document.createElement('p');
          line.textContent = `${label}: ${Array.isArray(value) ? value.join(', ') : value}`;
          article.append(line);
        }
      } catch {
        if (request === sequence) article.textContent = 'Не удалось загрузить. Нажмите на роль ещё раз.';
      }
    }
    for (const [role, title] of Object.entries({student:'Студент', matched:'После мэтча',
                                               employer:'Работодатель', founder:'Основатель проекта'})) {
      const button = document.createElement('button');
      button.type = 'button';
      button.dataset.audience = role;
      button.textContent = title;
      button.onclick = () => load(role);
      group.append(button);
    }
    modal.showModal();
    load('student');
  }

  async function showVisibility(change) {
    const modal = document.getElementById("visibilityModal");
    const body = document.getElementById("visibilityActions");
    const status = document.getElementById("visibilityStatus");
    if (modal.dataset.busy) return;
    modal.dataset.busy = "1";
    const close = document.getElementById("visibilityClose");
    close.onclick = () => modal.classList.remove("active");
    close.disabled = true;
    modal.classList.add("active");
    status.textContent = change ? "Сохраняем…" : "Загрузка…";
    if (!change) body.replaceChildren();
    body.querySelectorAll("button").forEach(el => el.disabled = true);
    function button(label, patch) {
      const btn = document.createElement("button");
      btn.className = "profile-menu-item";
      btn.textContent = label;
      btn.onclick = () => showVisibility(patch);
      body.append(btn);
      return btn;
    }
    try {
      const data = await apiFetch("/api/webapp/visibility", change ? {
        method: "POST", body: JSON.stringify(change)
      } : {});
      if (typeof data?.paused !== "boolean") throw new Error("visibility");
      status.textContent = !data.paused ? "Пауза выключена" : data.until
        ? `Пауза до ${new Date(data.until).toLocaleString("ru-RU")}` : "Пауза без срока";
      body.replaceChildren();
      for (const [key, label] of Object.entries({visible:"Общая видимость анкеты",dating:"Знакомства", career:"Карьера",
        projects:"Приглашения в проекты", employers:"Работодатели"})) {
        const btn = button(`${label} · ${data[key] ? "Вкл" : "Выкл"}`, {[key]: !data[key]});
        btn.dataset.channel = key;
        btn.setAttribute("aria-pressed", String(data[key]));
      }
      for (const [pause, label] of Object.entries({"24h":"Пауза на 24 часа", "7d":"Пауза на 7 дней",
        indefinite:"Пауза без срока", resume:"Возобновить показы"})) {
        if (pause !== "resume" || data.paused) button(label, {pause}).dataset.pause = pause;
      }
    } catch (error) {
      status.textContent = "Не удалось обновить настройки. Попробуйте ещё раз.";
      body.replaceChildren();
      button("Обновить настройки", null);
    } finally {
      body.querySelectorAll("button").forEach(el => el.disabled = false);
      close.disabled = false;
      delete modal.dataset.busy;
    }
  }

  let privacySeq=0, privacyBase=null, privacyOwner=null;
  function currentPrivacy(seq) {
    return seq===privacySeq && privacyOwner===state.currentUser?.id && document.getElementById('privacyModal').classList.contains('active');
  }
  function privacyStatus(message, retry=false) {
    const note=document.getElementById('privacyNotice');
    note.textContent=message;
    const btn=document.getElementById('privacyRetry');
    btn.hidden=!retry;
    btn.style.display=retry?'block':'none';
    btn.onclick=openPrivacyModal;
    if(message)note.scrollIntoView({block:'nearest'});
  }
  async function openPrivacyModal() {
    triggerHaptic("medium");
    const modal = document.getElementById("privacyModal");
    if (!modal) return;

    try {
      const seq=++privacySeq;
      privacyBase=null;
      privacyOwner=state.currentUser?.id;
      modal.classList.add('active');
      const save=document.getElementById('savePrivacyBtn');
      save.disabled=true;
      setSymbolLabel(save.querySelector('.save-icon'), '✨');
      save.querySelector('.save-label').textContent='Сохранить настройки';
      modal.querySelectorAll('.privacy-section').forEach(el=>el.style.display='none');
      document.getElementById('privacyPhotosGrid').replaceChildren();
      privacyStatus('Загружаем настройки…');
      const data = await apiFetch("/api/webapp/privacy").catch(()=>null);
      if(!currentPrivacy(seq))return;
      const p=data?.privacy;
      if(data?.status!=='ok'||!p||!['all','matches','nobody'].includes(p.online_visibility)||
        !['matches','verified_only','nobody'].includes(p.message_permission)||
        !['allow_employer_access','hide_age','hide_course','hide_email'].every(k=>typeof p[k]==='boolean')) {
        privacyStatus('Не удалось загрузить настройки. Изменения заблокированы.',true);return;
      }
      {
        const priv = data.privacy;
        // 1. Онлайн
        const onlineVal = priv.online_visibility || "all";
        document.querySelectorAll("#onlineVisibilityPills .privacy-pill").forEach((pill) => {
          pill.classList.toggle("active", pill.dataset.val === onlineVal);
        });

        // 2. Сообщения
        const msgVal = priv.message_permission || "matches";
        document.querySelectorAll("#messagePermissionPills .privacy-pill").forEach((pill) => {
          pill.classList.toggle("active", pill.dataset.val === msgVal);
        });

        // 3. Личные данные
        const togEmp = document.getElementById("privacyToggleEmployer");
        const togAge = document.getElementById("privacyToggleHideAge");
        const togCourse = document.getElementById("privacyToggleHideCourse");
        const togEmail = document.getElementById("privacyToggleHideEmail");

        if (togEmp) togEmp.checked = Boolean(priv.allow_employer_access);
        if (togAge) togAge.checked = Boolean(priv.hide_age);
        if (togCourse) togCourse.checked = Boolean(priv.hide_course);
        if (togEmail) togEmail.checked = Boolean(priv.hide_email);

        // 4. Фотографии
        renderPrivacyPhotos(data.photos || []);
        privacyBase={...priv};
        modal.querySelectorAll('.privacy-section').forEach(el=>el.style.display='');
        save.disabled=false;
        privacyStatus('Изменения фотографий применяются сразу. Остальные настройки — после сохранения.');
      }
    } catch (e) {
      console.warn("Failed to load privacy settings:", e);
      privacyBase=null;
      privacyStatus('Не удалось загрузить настройки.',true);
    }
    modal.classList.add("active");
  }

  function closePrivacyModal() {
    ++privacySeq;privacyBase=null;
    triggerHaptic("light");
    const modal = document.getElementById("privacyModal");
    if (modal) modal.classList.remove("active");
  }

  function confirmPhotoPublication(text) {
    const app = window.Telegram?.WebApp;
    if (app?.showConfirm) return new Promise(resolve => app.showConfirm(text, resolve));
    return window.confirm(text);
  }

  function renderPrivacyPhotos(photos) {
    const grid = document.getElementById("privacyPhotosGrid");
    if (!grid) return;

    if (!photos || photos.length === 0) {
      grid.innerHTML = `<div style="grid-column:1/-1;text-align:center;padding:24px 16px;color:var(--text-muted);font-size:13px;background:rgba(255,255,255,0.7);border-radius:16px;border:1px dashed rgba(230,233,245,0.9);">У вас пока нет загруженных фото</div>`;
      return;
    }

    grid.innerHTML = photos.map((p, idx) => {
      const isMain = Boolean(p.is_main && !p.is_private);
      const isPrivate = Boolean(p.is_private);
      return `
        <div class="privacy-photo-card" data-photo-id="${escapeHtml(String(p.id))}">
          <div class="privacy-photo-thumb-wrap">
            <img src="${escapeHtml(p.url)}" class="privacy-photo-thumb ${isPrivate ? 'blurred' : ''}" alt="Фото" data-gallery-photo />
            <div class="privacy-photo-status-badge ${isMain ? 'main' : (isPrivate ? 'locked' : 'open')}">
              ${isMain ? 'Главное' : (isPrivate ? 'До мэтча' : 'Публично')}
            </div>
            ${!isMain ? `
              <div class="privacy-photo-overlay-lock" style="${isPrivate ? '' : 'display: none;'}">
                <div class="privacy-photo-overlay-lock-icon"><span class="sm-icon sm-gallery-lock" aria-hidden="true"></span></div>
              </div>
            ` : ''}
          </div>
          ${isMain ? `
            <div class="privacy-photo-main-tag">Всегда открыто</div>
          ` : `
            <button type="button" class="privacy-photo-action-btn ${isPrivate ? 'is-locked' : ''}" data-photo-id="${escapeHtml(String(p.id))}">
              <span class="photo-btn-icon" aria-hidden="true"></span>
              <span class="photo-btn-text">${isPrivate ? 'Скрыто' : 'Открыто'}</span>
            </button>
          `}
        </div>
      `;
    }).join("");

    // Обработчик переключения приватности фото
    grid.querySelectorAll(".privacy-photo-action-btn").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        const photoId = btn.dataset.photoId;
        if (!photoId) return;
        const expected_private = btn.classList.contains("is-locked");
        const seq=privacySeq;
        if(!privacyBase||!currentPrivacy(seq)||btn.disabled)return;
        triggerHaptic("light");
        btn.disabled = true;

        try {
          if (expected_private && !await confirmPhotoPublication("Открыть скрытое фото всем?")) return;
          if(!currentPrivacy(seq))return;
          const res = await apiFetch("/api/webapp/privacy/photo-toggle", {
            method: "POST", skipAuthRetry:true,
            body: JSON.stringify({ photo_id: photoId, expected_private }),
          });
          if (res && res.status === "ok") {
            if(!currentPrivacy(seq))return;
            const isNowPrivate = Boolean(res.is_private);
            await loadProfile();
            if (expected_private) {
              const fresh = await apiFetch("/api/webapp/privacy");
              if (currentPrivacy(seq) && fresh?.photos) renderPrivacyPhotos(fresh.photos);
            }
            btn.classList.toggle("is-locked", isNowPrivate);
            
            const textEl = btn.querySelector(".photo-btn-text");
            if (textEl) textEl.textContent = isNowPrivate ? "Скрыто" : "Открыто";

            const card = btn.closest(".privacy-photo-card");
            if (card) {
              const img = card.querySelector(".privacy-photo-thumb");
              const badge = card.querySelector(".privacy-photo-status-badge");
              const overlayLock = card.querySelector(".privacy-photo-overlay-lock");
              
              if (img) img.classList.toggle("blurred", isNowPrivate);
              if (overlayLock) overlayLock.style.display = isNowPrivate ? "flex" : "none";
              if (badge) {
                badge.className = `privacy-photo-status-badge ${isNowPrivate ? 'locked' : 'open'}`;
                badge.textContent = isNowPrivate ? 'До мэтча' : 'Публично';
              }
            }
          } else throw new Error('Photo update not confirmed');
        } catch (err) {
          if(currentPrivacy(seq))privacyStatus('Не удалось подтвердить изменение фото. Обновите настройки.',true);
          console.error("Error toggling photo privacy:", err);
          triggerHaptic("warning");
        } finally {
          btn.disabled = false;
        }
      });
    });
  }

  async function savePrivacySettings() {
    const seq=privacySeq;
    if(!privacyBase||!currentPrivacy(seq)||document.getElementById('savePrivacyBtn').disabled)return;
    triggerHaptic("medium");
    const saveBtn = document.getElementById("savePrivacyBtn");
    const saveIcon = saveBtn?.querySelector(".save-icon");
    const saveLabel = saveBtn?.querySelector(".save-label");

    if (saveBtn) {
      saveBtn.disabled = true;
      if (saveIcon) setSymbolLabel(saveIcon, "⏳");
      if (saveLabel) saveLabel.textContent = "Сохраняем...";
    }

    try {
      const activeOnlinePill = document.querySelector("#onlineVisibilityPills .privacy-pill.active");
      const onlineVisibility = activeOnlinePill ? activeOnlinePill.dataset.val : "all";

      const activeMsgPill = document.querySelector("#messagePermissionPills .privacy-pill.active");
      const messagePermission = activeMsgPill ? activeMsgPill.dataset.val : "matches";

      const allowEmployer = Boolean(document.getElementById("privacyToggleEmployer")?.checked);
      const hideAge = Boolean(document.getElementById("privacyToggleHideAge")?.checked);
      const hideCourse = Boolean(document.getElementById("privacyToggleHideCourse")?.checked);
      const hideEmail = Boolean(document.getElementById("privacyToggleHideEmail")?.checked);

      if(!activeOnlinePill||!activeMsgPill)throw new Error('Incomplete form');
      const fields={
          online_visibility: onlineVisibility,
          message_permission: messagePermission,
          allow_employer_access: allowEmployer,
          hide_age: hideAge,
          hide_course: hideCourse,
          hide_email: hideEmail,
      };
      const delta=Object.fromEntries(Object.entries(fields).filter(([k,v])=>v!==privacyBase[k]));
      if(!Object.keys(delta).length){closePrivacyModal();return;}
      const expands=delta.allow_employer_access||['hide_age','hide_course','hide_email'].some(k=>delta[k]===false)||
        ['nobody','matches','all'].indexOf(onlineVisibility)>['nobody','matches','all'].indexOf(privacyBase.online_visibility)||
        ['nobody','verified_only','matches'].indexOf(messagePermission)>['nobody','verified_only','matches'].indexOf(privacyBase.message_permission);
      if(expands&&!await confirmPhotoPublication('Другие пользователи получат больше доступа к вашей анкете или сообщениям. Продолжить?'))return;
      if(!currentPrivacy(seq))return;
      const res = await apiFetch("/api/webapp/privacy", {
        method: "POST", skipAuthRetry:true, body: JSON.stringify(delta),
      });
      if(!currentPrivacy(seq))return;
      if(res?.status!=='ok')throw new Error('Privacy update not confirmed');
      if (res && res.status === "ok") {
        triggerHaptic("success");
        if (saveIcon) setSymbolLabel(saveIcon, "✅");
        if (saveLabel) saveLabel.textContent = "Сохранено!";
        setTimeout(() => {
          if(currentPrivacy(seq))closePrivacyModal();
        }, 400);
      }
    } catch (err) {
      if(!currentPrivacy(seq))return;
      privacyStatus('Не удалось сохранить настройки. Попробуйте снова.');
      triggerHaptic("warning");
      if (tg && tg.showAlert) {
        tg.showAlert("Не удалось сохранить настройки. Попробуйте снова.");
      }
    } finally {
      if (saveBtn) {
        setTimeout(() => {
          if(!currentPrivacy(seq))return;
          saveBtn.disabled = false;
          if (saveIcon) setSymbolLabel(saveIcon, "✨");
          if (saveLabel) saveLabel.textContent = "Сохранить настройки";
        }, 600);
      }
    }
  }

  function setupPrivacyListeners() {
    document.getElementById("closePrivacyModalBtn")?.addEventListener("click", closePrivacyModal);

    const privacyModalEl = document.getElementById("privacyModal");
    privacyModalEl?.addEventListener("click", (e) => {
      if (e.target === privacyModalEl) {
        closePrivacyModal();
      }
    });

    // Online pills
    document.querySelectorAll("#onlineVisibilityPills .privacy-pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        triggerHaptic("light");
        document.querySelectorAll("#onlineVisibilityPills .privacy-pill").forEach((p) => p.classList.remove("active"));
        pill.classList.add("active");
      });
    });

    // Message pills
    document.querySelectorAll("#messagePermissionPills .privacy-pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        triggerHaptic("light");
        document.querySelectorAll("#messagePermissionPills .privacy-pill").forEach((p) => p.classList.remove("active"));
        pill.classList.add("active");
      });
    });

    // Save button
    document.getElementById("savePrivacyBtn")?.addEventListener("click", savePrivacySettings);
  }

  function openLegalUrl(path) {
    const cleanPath = String(path || "/privacy");
    const url = cleanPath.startsWith("http") ? cleanPath : (window.location.origin + cleanPath);
    if (tg && typeof tg.openLink === "function") {
      tg.openLink(url);
    } else {
      window.open(url, "_blank", "noopener,noreferrer");
    }
  }

  function openLegalDocsModal() {
    triggerHaptic("light");
    const modal = document.getElementById("legalDocsModal");
    if (modal) {
      modal.classList.add("active");
    } else {
      openLegalUrl("/privacy");
    }
  }

  function closeLegalDocsModal() {
    triggerHaptic("light");
    document.getElementById("legalDocsModal")?.classList.remove("active");
  }

  function setupLegalDocsListeners() {
    const modal = document.getElementById("legalDocsModal");
    document.getElementById("closeLegalDocsModalBtn")?.addEventListener("click", closeLegalDocsModal);
    modal?.addEventListener("click", (e) => {
      if (e.target === modal) closeLegalDocsModal();
    });

    document.addEventListener("click", (e) => {
      const target = e.target?.closest ? e.target.closest("[data-legal-link]") : null;
      if (!target) return;
      e.preventDefault();
      triggerHaptic("light");
      openLegalUrl(target.getAttribute("data-legal-link"));
    });

    document.getElementById("btnLegalCookieSettings")?.addEventListener("click", () => {
      closeLegalDocsModal();
      if (window.StudMatchCookies && typeof window.StudMatchCookies.open === "function") {
        window.StudMatchCookies.open();
      } else {
        openLegalUrl("/privacy#cookies");
      }
    });
  }

  function setupVerificationListeners() {
    const modal = document.getElementById("studentVerificationModal");
    document.getElementById("closeVerificationModalBtn")?.addEventListener("click", () => {
      triggerHaptic("light");
      modal?.classList.remove("active");
    });

    modal?.addEventListener("click", (e) => {
      if (e.target === modal) {
        triggerHaptic("light");
        modal.classList.remove("active");
      }
    });

    const form = document.getElementById('studentProofForm');
    const file = document.getElementById('proofFile');
    const status = document.getElementById('proofStatus');
    const send = document.getElementById('sendProof');
    const resetProof = () => {
      delete send.dataset.uncertain;
      status.textContent = '';
      send.textContent = 'Отправить на проверку';
      send.disabled = false;
    };
    file?.addEventListener('change',resetProof);
    form?.addEventListener('reset',resetProof);
    if (modal) new MutationObserver(() => {
      if (!modal.classList.contains('active')) form?.reset();
    }).observe(modal,{attributes:true,attributeFilter:['class']});
    form?.addEventListener('submit', async event => {
      event.preventDefault();
      if (send.disabled || !file.files.length) return;
      if (file.files[0].size > 10 * 1024 * 1024) {
        status.textContent = 'Выберите файл до 10 МБ.';
        return;
      }
      const body = new FormData();
      body.append('document', file.files[0]);
      const selected = file.files[0];
      if (!navigator.onLine) return documentFailure(send,status,{httpStatus:0},'');
      send.disabled = file.disabled = true;
      status.textContent = 'Отправляем документ…';
      try {
        const result = await apiFetch('/api/webapp/verification', {method:'POST', body});
        if (selected !== file.files[0]) return;
        if (!result?._httpOk || result.status !== 'pending' || !result.id) {
          return documentFailure(send,status,result,'Проверьте статус в профиле.');
        }
        form.reset();
        status.textContent = '';
        modal.classList.remove('active');
        const banner = document.getElementById('profileVerificationBanner');
        if (banner) {
          banner.id = 'proofPending';
          banner.textContent = 'Документ на проверке';
        }
        showAppToast('Документ отправлен на проверку');
      } catch (error) {
        if (selected === file.files[0]) documentFailure(send,status,null,'Проверьте статус в профиле.');
      } finally {
        file.disabled = false;
        send.disabled = send.dataset.uncertain === 'true';
      }
    });
    document.addEventListener('visibilitychange', () => {
      if (!document.hidden && state.activeTab === 'profile' && !send?.disabled && !modal?.classList.contains('active') &&
          (document.getElementById('proofPending') || document.getElementById('profileVerificationBanner'))) loadProfile();
    });
  }

  // 7.2. Модальное окно редактирования профиля (Знакомства + Карьера)
  let cachedInterestTags = null;
  const editUniversity = createUniversityPicker("editDatingUniversity");

  function loadWorkFormat(select, value) {
    if (!select) return;
    select.querySelector("[data-existing]")?.remove();
    if (value && !Array.from(select.options).some(option => option.value === value)) {
      const option = new Option(value, value);
      option.dataset.existing = "true";
      select.add(option);
    }
    select.value = value || "";
  }

  let originalProfile, initialForm, originalCareer;
  function changedFields(values, initial, original) {
    const payload = { expected: {} };
    for (const [field, value] of Object.entries(values)) {
      if (JSON.stringify(value) === JSON.stringify(initial[field])) continue;
      payload[field] = value;
      payload.expected[field] = original[field] ?? null;
    }
    return payload;
  }

  function openProfileEditModal(initialTab = null) {
    if (needsStudentSignup(state.currentUser) && (!initialTab || initialTab === "dating")) {
      openSignup();
      return;
    }
    triggerHaptic("medium");
    const modal = document.getElementById("profileEditModal");
    if (!modal) {
      console.error("[StudMatch] #profileEditModal not found in DOM!");
      return;
    }

    const u = state.currentUser || {};

    switchProfileEditTab(initialTab || "basic");

    // 2. Заполнение полей Знакомств
    const nameInput = document.getElementById("editDatingName");
    const ageInput = document.getElementById("editDatingAge");
    const yearSelect = document.getElementById("editDatingYear");
    const majorInput = document.getElementById("editDatingMajor");
    const goalInput = document.getElementById("editDatingGoal");
    const customInterestsInput = document.getElementById("editDatingCustomInterests");

    if (nameInput) nameInput.value = u.name || "";
    if (ageInput) ageInput.value = u.age || "";
    if (yearSelect) yearSelect.value = String(u.year || 1);
    if (majorInput) majorInput.value = u.major || "";
    editUniversity.load(u);
    if (goalInput) goalInput.value = u.goal || "";
    if (customInterestsInput) customInterestsInput.value = u.custom_interests || "";

    // Пол (Gender pills)
    const userGender = u.gender || "male";
    document.querySelectorAll("#editDatingGenderPills .gender-pill").forEach((pill) => {
      pill.classList.toggle("active", pill.dataset.gender === userGender);
    });

    // Кого ищете (Target gender pills)
    const targetGender = u.target_gender || "all";
    document.querySelectorAll("#editDatingTargetGenderPills .gender-pill").forEach((pill) => {
      pill.classList.toggle("active", pill.dataset.target === targetGender);
    });

    // 3. Заполнение полей Карьеры
    const careerGoalInput = document.getElementById("editCareerGoal");
    const careerSkillsInput = document.getElementById("editCareerSkills");
    const careerFormatSelect = document.getElementById("editCareerFormat");
    const careerPortfolioInput = document.getElementById("editCareerPortfolio");

    if (careerGoalInput) careerGoalInput.value = u.career_goal || "";
    if (careerSkillsInput) careerSkillsInput.value = u.career_custom_skills || "";
    loadWorkFormat(careerFormatSelect, u.career_work_format);
    if (careerPortfolioInput) careerPortfolioInput.value = u.career_portfolio_url || "";
    syncCareerResumeUI();

    // 4. Заполнение полей Проектов
    const projectRoleInput = document.getElementById("editProjectRole");
    const projectSkillsInput = document.getElementById("editProjectSkills");
    const projectBioInput = document.getElementById("editProjectBio");

    if (projectRoleInput) projectRoleInput.value = u.project_role || "";
    if (projectSkillsInput) projectSkillsInput.value = u.project_skills || "";
    if (projectBioInput) projectBioInput.value = u.project_bio || "";
    const prefs = u.project_preferences || {};
    for (const [key, input] of projectPreferenceFields()) {
      const value = prefs[key];
      input.value = Array.isArray(value) ? value.join(key === "portfolio" ? "\n" : ", ") : value ?? "";
    }
    document.getElementById("copyProjectCareer").onclick = () => {
      const pairs = [
        [projectSkillsInput, careerSkillsInput.value],
        [projectBioInput, careerGoalInput.value],
        [document.getElementById("editProjectFormat"), u.career_work_format || careerFormatSelect.value !== "Удалённо" ? careerFormatSelect.value : ""],
        [document.getElementById("editProjectPortfolio"), careerPortfolioInput.value],
      ];
      let copied = false;
      for (const [input, value] of pairs) {
        if (!input.value.trim() && value.trim()) {
          input.value = value.trim();
          copied = true;
        }
      }
      showAppToast(copied ? "Проверьте заполненные поля перед сохранением" : "Нет данных для переноса в пустые поля");
    };

    originalProfile = structuredClone(u);
    initialForm = readProfileForm(false);
    window.formDrafts?.open('profile', modal, () => state.currentUser?.id);
    draftStatus('');
    initialForm.university_id = originalProfile.university_id ?? null;
    initialForm.interest_ids = [...(originalProfile.interest_ids || [])].sort((a, b) => a - b);
    document.getElementById("editDatingTagsCloud").replaceChildren();
    // Мгновенно активируем и отображаем модальное окно
    modal.classList.add("active");

    // Интеграция с нативной кнопкой «Назад» Telegram
    if (tg?.BackButton) {
      tg.BackButton.show();
      tg.BackButton.onClick(closeProfileEditModal);
    }

    // Теги интересов отрисовываем асинхронно
    renderProfileEditTags(originalProfile).catch((err) => {
      console.warn("Failed to render edit tags:", err);
    });
  }

  const draftStatus = text => document.getElementById('draftStatus').textContent=text;
  function hasDraft(){
    const form=readProfileForm(true);
    return !form || editUniversity.changed || Object.keys(changedFields(form,initialForm,originalProfile).expected).length>0;
  }
  function closeProfileEditModal(force) {
    if(force!==true && (document.getElementById('saveProfileEditBtn').disabled || (hasDraft() && !window.confirm('Закрыть без сохранения изменений?')))) return;
    editUniversity.stopSearch();
    triggerHaptic("light");
    const modal = document.getElementById("profileEditModal");
    if (modal) modal.classList.remove("active");

    if (tg?.BackButton) {
      tg.BackButton.offClick(closeProfileEditModal);
      const isDetailsOpen = document.getElementById("detailsSheetOverlay")?.classList.contains("active");
      const isChatOpen = chatScreenModal && chatScreenModal.style.display === "flex";
      if (isDetailsOpen) {
        tg.BackButton.show();
        tg.BackButton.onClick(closeDetailsSheet);
      } else if (isChatOpen) {
        tg.BackButton.show();
        tg.BackButton.onClick(closeChat);
      } else {
        tg.BackButton.hide();
      }
    }
  }

  function switchProfileEditTab(tabName) {
    document.querySelectorAll(".profile-edit-tab-btn").forEach((btn) => {
      btn.classList.toggle("active", btn.dataset.editTab === tabName);
      btn.setAttribute('aria-pressed',String(btn.dataset.editTab===tabName));
    });
    document.getElementById('paneEditBasic').classList.toggle('active',tabName==='basic');
    document.querySelector('#profileEditModal .modal-body').scrollTop=0;
    const datingPane = document.getElementById("paneEditDating");
    const careerPane = document.getElementById("paneEditCareer");
    const projectsPane = document.getElementById("paneEditProjects");
    if (datingPane) datingPane.classList.toggle("active", tabName === "dating");
    if (careerPane) careerPane.classList.toggle("active", tabName === "career");
    if (projectsPane) projectsPane.classList.toggle("active", tabName === "projects");
    if (tabName === "projects") loadProfileProjectDirectory();
  }

  async function loadProfileProjectDirectory() {
    try {
      const data = await apiFetch("/api/webapp/projects/directory");
      for (const [key, name] of [["roles", "Role"], ["skills", "Skills"], ["categories", "Categories"]]) {
        if (!Array.isArray(data?.[key])) continue;
        document.getElementById(`profile${name}Options`).replaceChildren(
          ...data[key].map(value => new Option(value, value))
        );
      }
    } catch { /* Подсказки необязательны, ручной ввод доступен. */ }
  }

  function projectPreferenceFields() {
    return ["Roles", "Experience", "Categories", "Hours", "Conditions", "Format", "Portfolio"]
      .map(name => [name.toLowerCase(), document.getElementById(`editProject${name}`)]);
  }

  function readProjectPreferences(validate) {
    const prefs = {};
    for (const [key, input] of projectPreferenceFields()) {
      const value = input.value.trim();
      const invalid = message => {
        switchProfileEditTab("projects");
        input.focus();
        showAppToast(message);
        return null;
      };
      if (validate && key === "hours" && !input.validity.valid) return invalid("Укажите целое число часов от 1 до 168");
      if (!value) continue;
      if (key === "hours") prefs.hours = Number(value);
      else if (key === "experience" || key === "format") prefs[key] = value;
      else {
        const items = value.split(key === "portfolio" ? "\n" : ",").map(item => item.trim()).filter(Boolean);
        if (validate && key === "portfolio" && items.some(url => !/^https:\/\/[^\s]+$/i.test(url) || !URL.canParse(url))) {
          return invalid("Укажите корректные HTTPS-ссылки, каждую с новой строки");
        }
        if (items.length) prefs[key] = items;
      }
    }
    return prefs;
  }

  async function renderProfileEditTags(u) {
    const cloud = document.getElementById("editDatingTagsCloud");
    if (!cloud) return;

    if (!cachedInterestTags) {
      try {
        const res = await apiFetch("/api/webapp/tags");
        if (res && res.tags) {
          cachedInterestTags = res.tags;
        }
      } catch (err) {
        console.warn("Failed to load interest tags:", err);
      }
    }

    if (u !== originalProfile) return;
    const tags = cachedInterestTags || [];
    const currentTagIds = new Set();
    if (Array.isArray(u.interest_ids)) {
      u.interest_ids.forEach((id) => currentTagIds.add(Number(id)));
    } else if (Array.isArray(u.tags)) {
      u.tags.forEach((t) => {
        if (typeof t === "object" && t.id) currentTagIds.add(Number(t.id));
      });
    }

    if (tags.length === 0) {
      cloud.innerHTML = `<span style="font-size:12px;color:var(--text-muted);padding:4px;">Теги загружаются...</span>`;
      return;
    }

    cloud.innerHTML = tags.map((t) => {
      const isSelected = currentTagIds.has(Number(t.id));
      return `
        <button type="button" class="edit-tag-chip ${isSelected ? 'selected' : ''}" data-tag-id="${t.id}">
          ${catalogIconHTML(t.emoji)} ${escapeHtml(t.name)}
        </button>
      `;
    }).join("");

    cloud.querySelectorAll(".edit-tag-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        triggerHaptic("light");
        chip.classList.toggle("selected");
        initialForm.tagsEdited = true;
      });
    });
  }

  function readProfileForm(validate) {
    const name = document.getElementById("editDatingName")?.value.trim() || "";
    const ageRaw = document.getElementById("editDatingAge")?.value;
    const yearRaw = document.getElementById("editDatingYear")?.value;
    const major = document.getElementById("editDatingMajor")?.value.trim() || "";
    const goal = document.getElementById("editDatingGoal")?.value.trim() || "";
    const customInterests = document.getElementById("editDatingCustomInterests")?.value.trim() || "";

    const activeGenderBtn = document.querySelector("#editDatingGenderPills .gender-pill.active");
    const gender = activeGenderBtn?.dataset.gender || "male";

    const activeTargetBtn = document.querySelector("#editDatingTargetGenderPills .gender-pill.active");
    const targetGender = activeTargetBtn?.dataset.target || "all";

    const selectedTagIds = Array.from(document.querySelectorAll("#editDatingTagsCloud .edit-tag-chip.selected"))
      .map((chip) => parseInt(chip.dataset.tagId, 10))
      .filter((id) => !isNaN(id));

    const age = Number(ageRaw);
    const year = parseInt(yearRaw, 10) || 1;

    // Карьерные поля
    const careerGoal = document.getElementById("editCareerGoal")?.value.trim() || "";
    const careerSkills = document.getElementById("editCareerSkills")?.value.trim() || "";
    const careerFormat = document.getElementById("editCareerFormat")?.value || "";
    const careerPortfolio = document.getElementById("editCareerPortfolio")?.value.trim() || "";

    // Проектные поля
    const projectRole = document.getElementById("editProjectRole")?.value.trim() || "";
    const projectSkills = document.getElementById("editProjectSkills")?.value.trim() || "";
    const projectBio = document.getElementById("editProjectBio")?.value.trim() || "";
    const projectPreferences = readProjectPreferences(false);
    if (!projectPreferences) return;

    const payload = {
      name: name,
      age: age,
      year: year,
      major: major,
      goal: goal,
      custom_interests: customInterests,
      interest_ids: selectedTagIds.sort((a, b) => a - b),
      gender: gender,
      target_gender: targetGender,
      career_goal: careerGoal,
      career_custom_skills: careerSkills,
      career_work_format: careerFormat,
      career_portfolio_url: careerPortfolio,
      project_role: projectRole,
      project_skills: projectSkills,
      project_bio: projectBio,
      project_preferences: projectPreferences,
    };
    if (!validate || !initialForm.tagsEdited) delete payload.interest_ids;
    if (validate && editUniversity.changed) payload.university_id = editUniversity.id;
    return payload;
  }

  async function saveProfileEdit() {
    triggerHaptic("medium");
    const saveBtn = document.getElementById("saveProfileEditBtn");

    const form = readProfileForm(true);
    if (!form) return;
    const payload = changedFields(form, initialForm, originalProfile);
    if ("project_preferences" in payload && !readProjectPreferences(true)) return;
    if ("name" in payload && !payload.name) {switchProfileEditTab('basic'); return showAppToast("Укажите ваше имя");}
    if ("age" in payload && (!Number.isInteger(payload.age) || payload.age < 18 || payload.age > 60)) {
      switchProfileEditTab('basic');
      return showAppToast("Возраст должен быть от 18 до 60 лет");
    }
    if (!editUniversity.validate(() => switchProfileEditTab("basic"))) return;
    if (!Object.keys(payload.expected).length) return closeProfileEditModal(true);
    const clearDraft = window.formDrafts?.onSuccess('profile');
    const area=document.querySelector('#profileEditModal .modal-body');
    if(area.inert)return;
    area.inert=true;
    draftStatus('Сохраняем…');

    if (saveBtn) {
      saveBtn.disabled = true;
      setSymbolLabel(saveBtn, "⏳ Сохраняем...");
    }

    try {
      const res = await apiFetch("/api/webapp/profile", {
        method: "POST",
        body: JSON.stringify(payload),
      });

      if (res && res.status === "ok") {
        triggerHaptic("success");
        clearDraft?.();
        showAppToast("Анкета успешно сохранена! ✨");

        // Обновляем локальный стейт текущего пользователя
        if (state.currentUser && res.profile) {
          Object.assign(state.currentUser, res.profile);
        }
        vacancyState.careerIsComplete = !!state.currentUser?.career_is_complete;
        const incBanner = document.getElementById("careerIncompleteBanner");
        if (incBanner) incBanner.style.display = vacancyState.careerIsComplete ? "none" : "";
        if (vacancyState.careerIsComplete) {
          if (state.currentUser?.mode === "career" && currentCareerView === "vacancies") {
            loadVacanciesFeed();
          }
        }

        closeProfileEditModal(true);
        await loadProfile();
      } else {
        draftStatus(res?.detail || 'Не сохранено. Повторите попытку.');
        triggerHaptic("error");
        showAppToast(res?.detail || "Не удалось сохранить анкету");
      }
    } catch (err) {
      console.error("Save profile error:", err);
      draftStatus('Не сохранено. Проверьте соединение и повторите.');
      triggerHaptic("error");
      showAppToast("Ошибка соединения при сохранении");
    } finally {
      area.inert=false;
      if (saveBtn) {
        saveBtn.disabled = false;
        setSymbolLabel(saveBtn, "💾 Сохранить изменения");
      }
    }
  }

  function setupProfileEditListeners() {
    const editor=document.querySelector('#profileEditModal .modal-body');
    const refreshDraft=()=>{if(!editor.inert && initialForm)draftStatus(hasDraft()?'Есть несохранённые изменения':'');};
    editor.addEventListener('input',refreshDraft);
    editor.addEventListener('click',e=>{if(e.target.closest('button,.edit-tag-chip,.gender-pill'))queueMicrotask(refreshDraft);});
    document.getElementById("profileEditCloseBtn")?.addEventListener("click", closeProfileEditModal);

    const modal = document.getElementById("profileEditModal");
    modal?.addEventListener("click", (e) => {
      if (e.target === modal) {
        closeProfileEditModal();
      }
    });

    // Tab buttons
    document.querySelectorAll(".profile-edit-tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        triggerHaptic("light");
        const tab = btn.dataset.editTab;
        if (tab) switchProfileEditTab(tab);
      });
    });

    // Gender pills
    document.querySelectorAll("#editDatingGenderPills .gender-pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        triggerHaptic("light");
        document.querySelectorAll("#editDatingGenderPills .gender-pill").forEach((p) => p.classList.remove("active"));
        pill.classList.add("active");
      });
    });

    // Target gender pills
    document.querySelectorAll("#editDatingTargetGenderPills .gender-pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        triggerHaptic("light");
        document.querySelectorAll("#editDatingTargetGenderPills .gender-pill").forEach((p) => p.classList.remove("active"));
        pill.classList.add("active");
      });
    });

    // Save button
    document.getElementById("saveProfileEditBtn")?.addEventListener("click", saveProfileEdit);
  }

  function openSuperlikeModal(profile) {
    if (profile?.is_project) return handleSwipeAction(profile, 'superlike');
    state.selectedCandidateForSuperlike = profile;
    const balance = state.currentUser?.superlike_balance || 0;
    const balanceLabel = document.getElementById("superlikeBalanceLabel");
    if (balanceLabel) {
      balanceLabel.textContent = balance;
    }
    const zeroAlert = document.getElementById("superlikeZeroAlert");
    if (zeroAlert) {
      zeroAlert.style.display = balance <= 0 ? "block" : "none";
    }
    const input = document.getElementById("superlikeComment");
    if (input) input.value = "";
    superlikeModal.classList.add("active");
    triggerHaptic("medium");
  }

  function openReportModal(profile) {
    state.selectedCandidateForReport = profile;
    reportModal.classList.add("active");
    triggerHaptic("medium");
  }

  // 8. Всплывающее окно взаимного мэтча с кнопкой в чат (Match Celebration)
  function showMatchPopup(partner, candidate = null) {
    triggerHaptic("success");
    const pNameEl = document.getElementById("matchPartnerName");
    const pAvatarEl = document.getElementById("matchPartnerAvatar");
    const myAvatarEl = document.getElementById("matchMyAvatar");
    const chatBtn = document.getElementById("matchChatBtn");
    const quickInput = document.getElementById("matchQuickInput");
    const icebreakerChips = document.querySelectorAll(".match-chip-btn");

    // Праздничный взрыв конфетти на экране мэтча (Peak Moment)
    if (typeof fireRewardConfetti === "function") {
      setTimeout(() => {
        try {
          fireRewardConfetti(window.innerWidth / 2, window.innerHeight * 0.36);
        } catch (_) {}
      }, 60);
    }

    const partnerName = partner?.name || candidate?.name || "Студент";
    if (pNameEl) pNameEl.textContent = partnerName;

    const fallbackAvatar = "/static/webapp/assets/default_avatar.jpg";
    const partnerPhoto = partner?.photo_url || (partner?.photos && partner.photos[0]) || (candidate?.photos && candidate.photos[0]) || fallbackAvatar;
    if (pAvatarEl) {
      pAvatarEl.src = partnerPhoto;
      pAvatarEl.alt = partnerName;
      pAvatarEl.onerror = function () {
        this.onerror = null;
        this.src = fallbackAvatar;
      };
    }

    const myPhoto = (state.currentUser?.photos && state.currentUser.photos[0]) || state.currentUser?.avatar_url || state.currentUser?.photo_url || fallbackAvatar;
    if (myAvatarEl) {
      myAvatarEl.src = myPhoto;
      myAvatarEl.onerror = function () {
        this.onerror = null;
        this.src = fallbackAvatar;
      };
    }

    // Сброс и привязка интерактивных студенческих айсбрейкеров
    if (quickInput) {
      quickInput.value = "";
    }
    icebreakerChips.forEach((chip) => {
      chip.classList.remove("active-chip");
      chip.onclick = (e) => {
        e.stopPropagation();
        triggerHaptic("light");
        const msg = chip.dataset.msg;
        if (quickInput) {
          quickInput.value = msg;
          quickInput.focus();
        }
        icebreakerChips.forEach((c) => c.classList.remove("active-chip"));
        chip.classList.add("active-chip");
        if (chatBtn) {
          setSymbolLabel(chatBtn, "💬 Отправить и в чат");
        }
      };
    });

    if (quickInput) {
      quickInput.oninput = () => {
        const hasText = quickInput.value.trim().length > 0;
        if (chatBtn) {
          setSymbolLabel(chatBtn, hasText ? "💬 Отправить и в чат" : "💬 Открыть чат");
        }
      };
      quickInput.onkeydown = (e) => {
        if (e.key === "Enter") {
          e.preventDefault();
          chatBtn?.click();
        }
      };
    }

    const matchId = partner?.match_id || candidate?.match_id;
    if (chatBtn) {
      setSymbolLabel(chatBtn, "💬 Открыть чат");
      chatBtn.onclick = () => {
        const draft = quickInput ? quickInput.value.trim() : "";
        matchModal.classList.remove("active");
        if (matchId) {
          openChat(matchId, draft);
        } else {
          switchTab("matches");
        }
      };
    }

    matchModal.classList.add("active");
  }
  window.showMatchModal = showMatchPopup;
  window.showMatchPopup = showMatchPopup;

  // 9. Раздел «Мэтчи» со встроенными чатами и открытием диалога
  function renderVacancyMatchCardHtml(m, role = "candidate") {
    const isHr = role === "hr";
    const avatarUrl = isHr
      ? (safeUrl(m.candidate_avatar) || DEFAULT_FALLBACK_AVATAR)
      : (safeUrl(m.company_logo_url) || "/static/webapp/icons/career.svg");
    const titleName = isHr ? (m.candidate_name || "Кандидат") : (m.company_name || "Компания");
    const unreadBadge = m.unread_count > 0 ? `<div class="match-unread-badge">${m.unread_count}</div>` : "";

    let lastMsgText = "Нажмите, чтобы открыть чат по вакансии";
    if (m.last_message && m.last_message.text) {
      const isLastMine = m.last_message.sender_side === role;
      const previewBody = m.last_message.msg_type === "cover_note"
        ? `${uiIcon("mail").outerHTML} ${escapeHtml(m.last_message.text)}`
        : escapeHtml(m.last_message.text);
      lastMsgText = (isLastMine ? "Вы: " : "") + previewBody;
    } else if (m.is_tg_unlocked) {
      lastMsgText = "<img class='sm-icon sm-symbol' src='/static/webapp/icons/send.svg' alt='' /> Контакты Telegram открыты";
    }

    const statusBadge = m.is_tg_unlocked
      ? `<span class="match-status-pill unlocked">${uiIcon("send").outerHTML} TG</span>`
      : `<span class="match-status-pill chat"><img class="sm-icon" src="/static/webapp/icons/chat.svg" alt="" /> Чат</span>`;

    const closedBadge = m.is_vacancy_closed
      ? `<span class="match-closed-pill">Вакансия закрыта</span>`
      : "";

    const stageLabels = {
      new: "🆕 Новый",
      screening: "👀 Скрининг",
      interview: "📞 Интервью",
      offer: "📝 Оффер",
      hired: "✅ Нанят",
      rejected: "❌ Отказ",
    };
    const stagePill = isHr
      ? `<span class="match-stage-pill">${symbolHTML(stageLabels[m.kanban_status || "new"] || "🆕 Новый")}</span>`
      : "";

    const subMeta = isHr
      ? [m.candidate_university, m.candidate_year ? `${m.candidate_year} курс` : ""].filter(Boolean).join(" • ") || "Кандидат"
      : (m.vacancy_title || "Вакансия");

    return `
      <div class="match-item vacancy-match-item" data-vacancy-match-id="${escapeHtml(String(m.id || ""))}" data-vacancy-role="${escapeHtml(role)}">
        <div class="match-avatar-wrap">
          <img src="${escapeHtml(avatarUrl)}" class="match-avatar" alt="${escapeHtml(titleName)}" onerror="this.onerror=null;this.src='${DEFAULT_FALLBACK_AVATAR}';" />
          ${unreadBadge}
        </div>
        <div class="match-info">
          <div class="match-name-row">
            <span class="match-name">${escapeHtml(titleName)}</span>
            ${statusBadge}
          </div>
          <div class="match-vacancy-subtitle">
            <span><img class="sm-icon" src="/static/webapp/icons/career.svg" alt="" /> ${escapeHtml(m.vacancy_title || "Вакансия")}</span>
            ${closedBadge}
            ${stagePill}
          </div>
          ${isHr ? `<div class="match-univ">${escapeHtml(subMeta)}</div>` : ""}
          <div class="match-last-msg">${lastMsgText}</div>
        </div>
      </div>
    `;
  }

  let matchesRequestSeq = 0;
  async function loadMatches() {
    const container = document.getElementById("matchesContainer");
    if (!container) return;
    const seq = ++matchesRequestSeq;
    const curMode = state.currentUser?.mode || localStorage.getItem("studmatch_mode") || "dating";
    const cached = container.dataset.mode === curMode && container.querySelector('.match-item');
    if (!cached) container.replaceChildren();
    container.dataset.mode = curMode;
    uxState(container, cached ? 'refreshing' : 'loading', 'Загружаем чаты…');

    // Обновляем заголовок и подзаголовок экрана в зависимости от режима
    const titleEl = document.querySelector("#screen-matches .section-title");
    const descEl = document.querySelector("#screen-matches .section-desc");
    if (titleEl) {
      if (curMode === "career") titleEl.textContent = "Деловые контакты";
      else if (curMode === "projects") titleEl.textContent = "Команды проектов";
      else titleEl.textContent = "Взаимные мэтчи";
    }
    if (descEl) {
      if (curMode === "career") descEl.textContent = "Вакансии, отклики и деловой нетворкинг";
      else if (curMode === "projects") descEl.textContent = "Обсуждайте задачи и запуск проектов";
      else descEl.textContent = "Начните общение с понравившимися студентами";
    }

    try {
      const [regRes, vacRes] = await Promise.allSettled([
        apiFetch(`/api/webapp/matches?mode=${encodeURIComponent(curMode)}`),
        apiFetch("/api/vacancy-matches?role=candidate"),
      ]);

      if (seq !== matchesRequestSeq) return;
      let failure;
      function section(result, field, previous) {
        try {
          checkFeed(result.value, field, 'Не удалось загрузить чаты');
          return result.value[field];
        } catch (error) {
          if (!failure?.response) failure = error;
          return cached && Array.isArray(previous) ? previous : [];
        }
      }
      const regMatches = section(regRes, 'matches', state.matches);
      const vacMatches = section(vacRes, 'items', state.vacancyMatches);
      uxState(container, 'ready');
      if (failure && !regMatches.length && !vacMatches.length) throw failure;
      state.matches = regMatches;
      state.vacancyMatches = vacMatches;

      const totalUnread =
        regMatches.reduce((sum, m) => sum + (m.unread_count || 0), 0) +
        vacMatches.reduce((sum, m) => sum + (m.unread_count || 0), 0);
      updateNavBadges({ matches: totalUnread });

      if (!regMatches.length && !vacMatches.length) {
        const [icon, title, hint, primary, secondary] = {
          dating: ['loveletter','Здесь появятся ваши мэтчи',
            'Когда вы понравитесь друг другу, здесь откроется чат. Контакты Telegram останутся скрыты до взаимного согласия.',
            'Смотреть анкеты', ['matchesLikes','Проверить симпатии',() => switchTab('likes')]],
          career: ['career','Пока нет деловых диалогов',
            'Здесь появятся переписки с работодателями и новые контакты из нетворкинга.',
            'Смотреть вакансии',['matchesNetwork','Открыть нетворкинг',() => socialExplore('network')]],
          projects: ['projects','Пока нет проектных чатов',
            'Найдите команду в каталоге или опишите свою идею, чтобы собрать участников.',
            'Открыть каталог',['matchesCreate','Создать проект',() => {
              if (needsStudentSignup(state.currentUser)) return openSignup();
              openProjectCreateModal();
            }]]
        }[curMode];
        socialEmpty(container,icon,title,hint,[['matchesExplore',primary,() => socialExplore(curMode)],secondary]);
        return;
      }

      const regularHtml = regMatches
        .map((m) => {
          const photoUrl = m.photo_url || "/static/webapp/assets/default_avatar.jpg";
          const verified = m.is_verified ? uiIcon("verified").outerHTML : "";
          const prem = m.is_premium ? " <img class='sm-icon sm-symbol' src='/static/webapp/icons/premium.svg' alt='' />" : "";
          const frameClass = getFrameMeta(m.equipped_frame).cls;
          const unreadBadge = m.unread_count > 0 ? `<div class="match-unread-badge">${m.unread_count}</div>` : "";
          const onlineDot = m.is_online ? `<div class="match-online-dot"></div>` : "";

          let lastMsgText = curMode === 'career' ? 'Спросите, над чем сейчас работает собеседник'
            : curMode === 'projects' ? 'Обсудите роли и первые задачи команды'
            : 'Начните разговор с общих интересов';
          if (m.last_message && m.last_message.text) {
            const isLastMine = m.last_message.is_mine !== undefined
              ? Boolean(m.last_message.is_mine)
              : (m.last_message.sender_id !== undefined && String(m.last_message.sender_id) === String(state.currentUser?.id));
            let previewBody = "";
            if (m.last_message.msg_type === "gift") {
              try {
                const parsedG = JSON.parse(m.last_message.text);
                previewBody = `${parsedG.gift_icon || "🎁"} Подарок: ${escapeHtml(parsedG.gift_title || "Подарок")}`;
              } catch (e) {
                previewBody = "🎁 Подарок";
              }
            } else {
              previewBody = escapeHtml(m.last_message.text);
            }
            lastMsgText = (isLastMine ? "Вы: " : "") + previewBody;
          } else if (m.is_tg_unlocked) {
            lastMsgText = "<img class='sm-icon sm-symbol' src='/static/webapp/icons/send.svg' alt='' /> Контакты Telegram открыты";
          }

          const statusBadge = m.is_tg_unlocked
            ? `<span class="match-status-pill unlocked">${uiIcon("send").outerHTML} TG</span>`
            : `<span class="match-status-pill chat"><img class="sm-icon" src="/static/webapp/icons/chat.svg" alt="" /> Чат</span>`;

          const projectPill = m.project_title
            ? `<div class="match-proj-badge" style="font-size:11.5px;color:var(--accent-projects,#eab308);font-weight:600;margin-top:2px;display:flex;align-items:center;gap:4px;">${uiIcon("idea").outerHTML} ${escapeHtml(m.project_title)}</div>`
            : "";

          return `
            <div class="match-item" data-match-id="${escapeHtml(String(m.match_id || ''))}" data-partner-id="${escapeHtml(String(m.user_id || ''))}">
              <div class="match-avatar-wrap ${frameClass}">
                <img src="${escapeHtml(photoUrl)}" class="match-avatar" alt="${escapeHtml(m.name)}" onerror="this.onerror=null;this.src='/static/webapp/assets/default_avatar.jpg';" />
                ${onlineDot}
                ${unreadBadge}
              </div>
              <div class="match-info">
                <div class="match-name-row">
                  <span class="match-name">${escapeHtml(m.name)}${verified}${prem}</span>
                  ${statusBadge}
                </div>
                ${projectPill}
                <div class="match-univ">${escapeHtml(m.university || "ВУЗ")} ${m.year ? `• ${escapeHtml(String(m.year))} курс` : ""}</div>
                <div class="match-last-msg">${lastMsgText}</div>
              </div>
            </div>
          `;
        })
        .join("");

      const vacSectionHtml = vacMatches.length > 0
        ? `
          <div class="matches-section-header"><img class="sm-icon" src="/static/webapp/icons/career.svg" alt="" /> Отклики и вакансии (${vacMatches.length})</div>
          ${vacMatches.map((m) => renderVacancyMatchCardHtml(m, "candidate")).join("")}
        `
        : "";

      const regSectionHtml = regMatches.length > 0
        ? `
          ${vacMatches.length > 0 ? `<div class="matches-section-header"><img class="sm-icon" src="/static/webapp/icons/chat.svg" alt="" /> Личные чаты (${regMatches.length})</div>` : ""}
          ${regularHtml}
        `
        : "";

      container.innerHTML = curMode === "career"
        ? `${vacSectionHtml}${regSectionHtml}`
        : `${regSectionHtml}${vacSectionHtml}`;

      container.querySelectorAll(".match-item[data-vacancy-match-id]").forEach((item) => {
        item.addEventListener("click", () => {
          const vmId = item.dataset.vacancyMatchId;
          if (vmId) {
            openVacancyChat(vmId, "candidate");
          }
        });
      });

      container.querySelectorAll(".match-item[data-match-id]").forEach((item) => {
        item.addEventListener("click", () => {
          const matchId = item.dataset.matchId;
          if (matchId) {
            openChat(matchId);
          } else {
            const pid = item.dataset.partnerId;
            openDetailsSheet(pid, { source: "match" });
          }
        });
      });
      if (failure) feedError(container, failure, 'Не удалось загрузить все чаты', () => loadMatches());
    } catch (e) {
      if (seq === matchesRequestSeq) feedError(container, e, 'Не удалось загрузить чаты', () => loadMatches());
    }
  }

  // 10. Открытие полной анкеты мэтча (алиас к универсальной карточке openDetailsSheet)
  async function openMatchFullProfile(partnerId, options = {}) {
    return openDetailsSheet(partnerId, { source: "match", ...options });
  }
  window.openMatchFullProfile = openMatchFullProfile;

  // ─── 11. In-App Chat Controller & Real-Time Engine ─────────────
  let currentChatKind = "regular"; // "regular" | "vacancy"
  let currentChatVacancyRole = "candidate"; // "candidate" | "hr"
  let currentChatMatchData = null;
  let chatWebSocket = null;
  let typingTimer = null;
  let isSendingTyping = false;
  let chatPingInterval = null;

  const chatBackBtn = document.getElementById("chatBackBtn");
  const chatPartnerHeaderProfile = document.getElementById("chatPartnerHeaderProfile");
  const chatPartnerAvatar = document.getElementById("chatPartnerAvatar");
  const chatPartnerOnlineDot = document.getElementById("chatPartnerOnlineDot");
  const chatPartnerName = document.getElementById("chatPartnerName");
  const chatPartnerPremBadge = document.getElementById("chatPartnerPremBadge");
  const chatPartnerStatus = document.getElementById("chatPartnerStatus");
  const chatMenuBtn = document.getElementById("chatMenuBtn");
  const chatDropdownMenu = document.getElementById("chatDropdownMenu");
  const chatActionViewProfile = document.getElementById("chatActionViewProfile");
  const chatActionReport = document.getElementById("chatActionReport");
  const chatActionUnmatch = document.getElementById("chatActionUnmatch");
  const chatTgBanner = document.getElementById("chatTgBanner");
  const chatHrStageBar = document.getElementById("chatHrStageBar");
  const chatHrStageSelect = document.getElementById("chatHrStageSelect");
  const chatMessagesContainer = document.getElementById("chatMessagesContainer");
  const chatLoadingSpinner = document.getElementById("chatLoadingSpinner");
  const chatMessagesInner = document.getElementById("chatMessagesInner");
  const chatTypingIndicator = document.getElementById("chatTypingIndicator");
  const chatTypingName = document.getElementById("chatTypingName");
  const chatInputText = document.getElementById("chatInputText");
  const chatSendBtn = document.getElementById("chatSendBtn");
  const chatScrollBottomBtn = document.getElementById("chatScrollBottomBtn");
  const chatScrollUnreadBadge = document.getElementById("chatScrollUnreadBadge");
  let chatUnreadWhileScrolled = 0;
  const chatUnmatchModal = document.getElementById("chatUnmatchModal");
  const closeUnmatchModalBtn = document.getElementById("closeUnmatchModalBtn");
  const confirmUnmatchBtn = document.getElementById("confirmUnmatchBtn");
  const cancelUnmatchBtn = document.getElementById("cancelUnmatchBtn");

  // Открытие диалога
  async function openChat(matchId, initialDraft = "") {
    resetPersonal();
    if (!matchId) return;
    currentChatKind = "regular";
    currentChatVacancyRole = "candidate";
    if (chatHrStageBar) chatHrStageBar.style.display = "none";
    const giftBtnEl = document.getElementById("chatSendGiftBtn");
    if (giftBtnEl) giftBtnEl.style.display = "";
    if (chatActionViewProfile) {
      chatActionViewProfile.style.display = "";
      const span = chatActionViewProfile.querySelector("span");
      if (span) span.replaceChildren(uiIcon("profile"), " Открыть анкету");
    }
    if (chatActionReport) chatActionReport.style.display = "";

    triggerHaptic("light");
    const openSeq = ++chatOpenSeq;
    currentChatMatchId = matchId;

    if (chatDropdownMenu) chatDropdownMenu.style.display = "none";
    if (chatScreenModal) chatScreenModal.style.display = "flex";
    if (chatLoadingSpinner) chatLoadingSpinner.style.display = "flex";
    if (chatMessagesInner) chatMessagesInner.innerHTML = "";
    if (chatTypingIndicator) chatTypingIndicator.style.display = "none";
    if (chatTgBanner) chatTgBanner.innerHTML = "";
    if (chatPartnerStatus) chatPartnerStatus.textContent = "загрузка...";
    if (chatScrollBottomBtn) chatScrollBottomBtn.style.display = "none";
    chatUnreadWhileScrolled = 0;
    updateScrollBottomBtnBadge();

    if (chatInputText) {
      chatInputText.value = initialDraft || "";
      chatInputText.style.height = "auto";
    }
    if (chatSendBtn) chatSendBtn.disabled = !initialDraft;

    // Интеграция с Telegram WebApp BackButton
    if (tg?.BackButton) {
      tg.BackButton.show();
      tg.BackButton.onClick(closeChat);
    }

    try {
      const data = await apiFetch(`/api/webapp/matches/${matchId}/messages`);
      if (openSeq !== chatOpenSeq) return;
      if (!data) {
        throw new Error("Не удалось связаться с сервером");
      }
      if (data.status === "error" || data.detail) {
        throw new Error(data.detail || "Не удалось загрузить диалог");
      }

      // Принимаем данные диалога как из data.match, так и из корневого объекта data
      const matchData = data.match || {
        id: data.match_id || matchId,
        match_id: data.match_id || matchId,
        partner: data.partner,
        is_tg_unlocked: Boolean(data.is_tg_unlocked),
        my_tg_approved: Boolean(data.my_tg_approved),
        partner_tg_approved: Boolean(data.partner_tg_approved),
        partner_tg_username: data.partner_tg_username || data.partner?.tg_username,
      };

      if (!matchData.partner) {
        throw new Error("Собеседник не найден или диалог недоступен");
      }

      // FE-H1: обновляем currentChatMatchId на реальный UUID мэтча (важно при открытии по partner user_id)
      const resolvedMatchId = String(matchData.match_id || matchData.id || matchId);
      currentChatMatchId = resolvedMatchId;
      currentChatMatchData = matchData;
      currentChatPartner = matchData.partner;
      currentChatMatchData.partner_tg_username = matchData.partner_tg_username || matchData.partner?.tg_username;

      // Обновляем шапку чата
      if (chatPartnerName) {
        chatPartnerName.textContent = currentChatPartner.name || "Собеседник";
      }
      if (chatPartnerPremBadge) {
        chatPartnerPremBadge.style.display = currentChatPartner.is_premium ? "inline" : "none";
      }
      if (chatPartnerAvatar) {
        const photo = currentChatPartner.photo_url || currentChatPartner.avatar_url || "/static/webapp/assets/default_avatar.jpg";
        chatPartnerAvatar.src = photo;
        chatPartnerAvatar.onerror = function() {
          this.onerror = null;
          this.src = "/static/webapp/assets/default_avatar.jpg";
        };
      }
      if (chatTypingName) {
        chatTypingName.textContent = currentChatPartner.name || "Собеседник";
      }
      const isOnline = Boolean(currentChatPartner.is_online);
      if (chatPartnerStatus) {
        chatPartnerStatus.textContent = currentChatPartner.online_status_text || (isOnline ? "онлайн" : "был(а) недавно");
      }
      if (chatPartnerOnlineDot) {
        chatPartnerOnlineDot.style.display = isOnline ? "block" : "none";
      }

      // Отрисовываем баннер Telegram
      renderChatTgBanner(currentChatMatchData);

      // Отрисовываем сообщения
      if (chatLoadingSpinner) chatLoadingSpinner.style.display = "none";
      initPersonal(data);

      // Проверка прав приватности на отправку сообщений
      const chatBlockedBanner = document.getElementById("chatBlockedBanner");
      const chatBlockedBannerText = document.getElementById("chatBlockedBannerText");
      if (data.can_send_message === false) {
        if (chatBlockedBanner) {
          chatBlockedBanner.style.display = "flex";
          if (chatBlockedBannerText) {
            chatBlockedBannerText.textContent = data.message_block_reason || "Отправка сообщений ограничена пользователем";
          }
        }
        if (chatInputText) {
          chatInputText.disabled = true;
          chatInputText.placeholder = data.message_block_reason || "Сообщения ограничены";
        }
        if (chatSendBtn) {
          chatSendBtn.disabled = true;
          chatSendBtn.style.opacity = "0.4";
        }
      } else {
        if (chatBlockedBanner) chatBlockedBanner.style.display = "none";
        if (chatInputText) {
          chatInputText.disabled = false;
          chatInputText.placeholder = "Напишите сообщение...";
          if (initialDraft && !chatInputText.value) {
            chatInputText.value = initialDraft;
          }
        }
        if (chatSendBtn) {
          chatSendBtn.disabled = !chatInputText?.value?.trim();
          chatSendBtn.style.opacity = "1";
        }
        if (initialDraft && chatInputText) {
          setTimeout(() => {
            chatInputText.focus();
            try {
              chatInputText.setSelectionRange(initialDraft.length, initialDraft.length);
            } catch (_) {}
          }, 150);
        }
      }

      // Подключаем WebSocket к разрешённому UUID мэтча
      chatWsReconnectAttempts = 0;
      connectChatWebSocket(resolvedMatchId);

    } catch (err) {
      if (openSeq !== chatOpenSeq) return;
      console.error("[Chat] Error loading chat:", err);
      if (chatLoadingSpinner) chatLoadingSpinner.style.display = "none";
      if (chatMessagesInner) {
        const errMsg = (err && err.message) ? escapeHtml(err.message) : "Не удалось загрузить сообщения. Попробуйте позже.";
        chatMessagesInner.innerHTML = `
          <div style="text-align:center;padding:40px 20px;color:var(--text-muted);">
            <div style="font-size:36px;margin-bottom:8px;">${uiIcon("warning").outerHTML}</div>
            <div>${errMsg}</div>
          </div>
        `;
      }
    }
  }
  window.openChat = openChat;

  function normalizeVacancyMatchForChat(matchObj, role) {
    const m = { ...(matchObj || {}) };
    const isHr = role === "hr";
    m.partner_tg_username = isHr ? (m.candidate_tg_username || null) : (m.employer_tg_contact || null);
    m.my_tg_approved = isHr ? Boolean(m.hr_tg_approved) : Boolean(m.candidate_tg_approved);
    m.partner_tg_approved = isHr ? Boolean(m.candidate_tg_approved) : Boolean(m.hr_tg_approved);
    m.partner = {
      id: isHr ? m.candidate_user_id : m.employer_id,
      name: isHr ? (m.candidate_name || "Кандидат") : (m.company_name || "Компания"),
      photo_url: isHr
        ? (safeUrl(m.candidate_avatar) || DEFAULT_FALLBACK_AVATAR)
        : (safeUrl(m.company_logo_url) || "/static/webapp/icons/career.svg"),
      tg_username: m.partner_tg_username,
      university: m.candidate_university,
      year: m.candidate_year,
    };
    return m;
  }

  async function openVacancyChat(matchId, role = "candidate", initialDraft = "") {
    if (!matchId) return;
    const resolvedRole = role === "hr" ? "hr" : "candidate";
    currentChatKind = "vacancy";
    resetPersonal();
    chatInputText.maxLength = 1000;
    currentChatVacancyRole = resolvedRole;

    const giftBtnEl = document.getElementById("chatSendGiftBtn");
    if (giftBtnEl) giftBtnEl.style.display = "none";
    if (chatActionViewProfile) {
      chatActionViewProfile.style.display = "";
      const span = chatActionViewProfile.querySelector("span");
      if (span) {
        span.replaceChildren(resolvedRole === "hr" ? uiIcon("profile") : uiIcon("career"), resolvedRole === "hr" ? " Открыть анкету" : " О вакансии");
      }
    }
    if (chatActionReport) {
      chatActionReport.style.display = resolvedRole === "candidate" ? "" : "none";
    }
    if (chatHrStageBar) {
      chatHrStageBar.style.display = resolvedRole === "hr" ? "flex" : "none";
    }

    triggerHaptic("light");
    const openSeq = ++chatOpenSeq;
    currentChatMatchId = String(matchId);

    if (chatDropdownMenu) chatDropdownMenu.style.display = "none";
    if (chatScreenModal) chatScreenModal.style.display = "flex";
    if (chatLoadingSpinner) chatLoadingSpinner.style.display = "flex";
    if (chatMessagesInner) chatMessagesInner.innerHTML = "";
    if (chatTypingIndicator) chatTypingIndicator.style.display = "none";
    if (chatTgBanner) chatTgBanner.innerHTML = "";
    if (chatPartnerStatus) chatPartnerStatus.textContent = "загрузка...";
    if (chatScrollBottomBtn) chatScrollBottomBtn.style.display = "none";
    chatUnreadWhileScrolled = 0;
    updateScrollBottomBtnBadge();

    if (chatInputText) {
      chatInputText.value = initialDraft || "";
      chatInputText.style.height = "auto";
    }
    if (chatSendBtn) chatSendBtn.disabled = !initialDraft;

    if (tg?.BackButton) {
      tg.BackButton.show();
      tg.BackButton.onClick(closeChat);
    }

    try {
      const url = `/api/vacancy-matches/${encodeURIComponent(matchId)}/messages?role=${encodeURIComponent(resolvedRole)}`;
      const data = resolvedRole === "hr" ? await hrApiFetch(url) : await apiFetch(url);
      if (openSeq !== chatOpenSeq) return;
      if (!data || data._httpOk === false || data.status === "error") {
        throw new Error(data?.detail || "Не удалось загрузить чат по вакансии");
      }

      const rawMatch = data.match || {};
      const matchData = normalizeVacancyMatchForChat(rawMatch, resolvedRole);
      const resolvedMatchId = String(matchData.id || matchId);
      currentChatMatchId = resolvedMatchId;
      currentChatMatchData = matchData;
      currentChatPartner = matchData.partner;

      if (chatPartnerName) {
        chatPartnerName.textContent = currentChatPartner.name;
      }
      if (chatPartnerPremBadge) {
        chatPartnerPremBadge.style.display = "none";
      }
      if (chatPartnerAvatar) {
        chatPartnerAvatar.src = currentChatPartner.photo_url;
        chatPartnerAvatar.onerror = function () {
          this.onerror = null;
          this.src = DEFAULT_FALLBACK_AVATAR;
        };
      }
      if (chatTypingName) {
        chatTypingName.textContent = currentChatPartner.name;
      }
      if (chatPartnerOnlineDot) {
        chatPartnerOnlineDot.style.display = "none";
      }
      if (chatPartnerStatus) {
        const closedSuffix = matchData.is_vacancy_closed ? " • Вакансия закрыта" : "";
        chatPartnerStatus.textContent = `${matchData.vacancy_title || "Вакансия"}${closedSuffix}`;
      }

      if (resolvedRole === "hr" && chatHrStageSelect) {
        const st = matchData.kanban_status || "new";
        chatHrStageSelect.value = st;
        chatHrStageSelect.dataset.prevStage = st;
      }

      renderChatTgBanner(currentChatMatchData);
      if (chatLoadingSpinner) chatLoadingSpinner.style.display = "none";

      const rawMsgs = data.messages || data.items || [];
      const normalizedMsgs = rawMsgs.map((m) => ({
        ...m,
        is_mine: m.sender_side === resolvedRole,
        is_read: resolvedRole === "candidate" ? Boolean(m.is_read_by_hr) : Boolean(m.is_read_by_candidate),
      }));
      renderChatMessages(normalizedMsgs);

      const chatBlockedBanner = document.getElementById("chatBlockedBanner");
      if (chatBlockedBanner) chatBlockedBanner.style.display = "none";
      if (chatInputText) {
        chatInputText.disabled = false;
        chatInputText.placeholder = "Напишите сообщение...";
      }
      if (chatSendBtn) {
        chatSendBtn.disabled = !chatInputText?.value?.trim();
        chatSendBtn.style.opacity = "1";
      }

      chatWsReconnectAttempts = 0;
      connectChatWebSocket(resolvedMatchId);
    } catch (err) {
      if (openSeq !== chatOpenSeq) return;
      console.error("[VacancyChat] Error loading chat:", err);
      if (chatLoadingSpinner) chatLoadingSpinner.style.display = "none";
      if (chatMessagesInner) {
        chatMessagesInner.innerHTML = `
          <div style="text-align:center;padding:40px 20px;color:var(--text-muted);">
            <div style="font-size:36px;margin-bottom:8px;">${uiIcon("warning").outerHTML}</div>
            <div>${escapeHtml(err?.message || "Не удалось загрузить диалог")}</div>
          </div>
        `;
      }
    }
  }
  window.openVacancyChat = openVacancyChat;

  // Закрытие диалога
  function closeChat() {
    ++chatOpenSeq;
    resetPersonal();
    triggerHaptic("light");
    const closedKind = currentChatKind;
    if (chatScreenModal) chatScreenModal.style.display = "none";
    if (chatScrollBottomBtn) chatScrollBottomBtn.style.display = "none";
    if (chatHrStageBar) chatHrStageBar.style.display = "none";
    chatUnreadWhileScrolled = 0;
    updateScrollBottomBtnBadge();
    const chatBlockedBanner = document.getElementById("chatBlockedBanner");
    if (chatBlockedBanner) chatBlockedBanner.style.display = "none";
    if (chatInputText) {
      chatInputText.disabled = false;
      chatInputText.placeholder = "Напишите сообщение...";
    }
    if (chatSendBtn) {
      chatSendBtn.style.opacity = "1";
    }
    if (chatWsReconnectTimer) {
      clearTimeout(chatWsReconnectTimer);
      chatWsReconnectTimer = null;
    }
    chatWsReconnectAttempts = 0;
    if (chatWebSocket) {
      const oldWs = chatWebSocket;
      chatWebSocket = null;
      try { oldWs.close(); } catch(e) {}
    }
    if (chatPingInterval) {
      clearInterval(chatPingInterval);
      chatPingInterval = null;
    }
    currentChatMatchId = null;
    currentChatPartner = null;
    currentChatMatchData = null;
    currentChatKind = "regular";
    currentChatVacancyRole = "candidate";

    if (tg?.BackButton) {
      tg.BackButton.hide();
      tg.BackButton.offClick(closeChat);
    }

    // Обновляем список мэтчей
    if (hrState.activeRole === "hr") {
      loadHrMatches();
    } else {
      loadMatches();
    }
  }
  window.closeChat = closeChat;

  // Отрисовка баннера обоюдного раскрытия Telegram
  function renderChatTgBanner(matchData) {
    if (!chatTgBanner || !matchData) return;

    const partnerUsername = matchData.partner_tg_username || matchData.partner?.tg_username;
    const candidateEmail = (currentChatKind === "vacancy" && currentChatVacancyRole === "hr")
      ? (matchData.candidate_email || "")
      : "";

    if (matchData.is_tg_unlocked && partnerUsername) {
      const rawContact = String(partnerUsername).trim();
      const safeContactHref = safeUrl(rawContact, false);
      const cleanTg = rawContact.replace(/^@/, "");
      const btnLabel = safeContactHref ? `${uiIcon("chat").outerHTML} Открыть контакт` : `${uiIcon("chat").outerHTML} @${escapeHtml(cleanTg)}`;

      chatTgBanner.innerHTML = `
        <div class="chat-tg-banner-text">
          <div class="chat-tg-banner-title">${uiIcon("party").outerHTML} Контакты открыты!</div>
          <div class="chat-tg-banner-desc">
            Обе стороны подтвердили обмен контактами.${candidateEmail ? `<br>${uiIcon("mail").outerHTML} <b>${escapeHtml(candidateEmail)}</b>` : ""}
          </div>
        </div>
        <button type="button" class="chat-tg-banner-btn unlocked" id="btnChatBannerOpenTg">
          <span>${btnLabel}</span>
        </button>
      `;

      document.getElementById("btnChatBannerOpenTg")?.addEventListener("click", () => {
        triggerHaptic("medium");
        if (safeContactHref) {
          if (tg?.openTelegramLink && safeContactHref.includes("t.me")) {
            tg.openTelegramLink(safeContactHref);
          } else {
            window.open(safeContactHref, "_blank", "noopener,noreferrer");
          }
        } else {
          openTelegramContact(cleanTg);
        }
      });
    } else if (matchData.is_tg_unlocked) {
      chatTgBanner.innerHTML = `
        <div class="chat-tg-banner-text">
          <div class="chat-tg-banner-title">${uiIcon("party").outerHTML} Контакты открыты!</div>
          <div class="chat-tg-banner-desc">
            Вы и собеседник подтвердили переход в Telegram.${candidateEmail ? `<br>${uiIcon("mail").outerHTML} <b>${escapeHtml(candidateEmail)}</b>` : " Напишите в чате, чтобы обменяться контактами напрямую!"}
          </div>
        </div>
      `;
    } else if (matchData.my_tg_approved) {
      chatTgBanner.innerHTML = `
        <div class="chat-tg-banner-text">
          <div class="chat-tg-banner-title">${uiIcon("wait").outerHTML} Ожидание согласия</div>
          <div class="chat-tg-banner-desc">Вы разрешили открыть контакты. Ждём ответ от ${escapeHtml(matchData.partner?.name || "собеседника")}.</div>
        </div>
        <button type="button" class="chat-tg-banner-btn pending" disabled>
          Ожидание...
        </button>
      `;
    } else {
      chatTgBanner.innerHTML = `
        <div class="chat-tg-banner-text">
          <div class="chat-tg-banner-title">${uiIcon("send").outerHTML} Перейти в Telegram?</div>
          <div class="chat-tg-banner-desc">Контакты откроются, только когда оба участника дадут разрешение.</div>
        </div>
        <button type="button" class="chat-tg-banner-btn primary" id="btnRequestTelegram">
          ${uiIcon("sparkles").outerHTML} Открыть TG
        </button>
      `;

      document.getElementById("btnRequestTelegram")?.addEventListener("click", requestTelegramReveal);
    }
  }

  // Запрос согласия на открытие контактов
  async function requestTelegramReveal() {
    if (!currentChatMatchId) return;
    triggerHaptic("medium");
    const btn = document.getElementById("btnRequestTelegram");
    if (btn) {
      btn.disabled = true;
      btn.textContent = "Секунду...";
    }

    let ok = false;
    try {
      let res;
      if (currentChatKind === "vacancy") {
        const url = `/api/vacancy-matches/${encodeURIComponent(currentChatMatchId)}/request-telegram?role=${encodeURIComponent(currentChatVacancyRole)}`;
        res = currentChatVacancyRole === "hr"
          ? await hrApiFetch(url, { method: "POST" })
          : await apiFetch(url, { method: "POST" });
      } else {
        res = await apiFetch(`/api/webapp/matches/${currentChatMatchId}/request_telegram`, {
          method: "POST"
        });
      }

      if (res && res.status === "ok") {
        ok = true;
        triggerHaptic("success");
        currentChatMatchData.is_tg_unlocked = Boolean(res.is_tg_unlocked);
        currentChatMatchData.my_tg_approved = Boolean(res.my_tg_approved);
        currentChatMatchData.partner_tg_approved = Boolean(res.partner_tg_approved);
        if (currentChatKind === "vacancy") {
          currentChatMatchData.candidate_tg_approved = Boolean(res.candidate_tg_approved);
          currentChatMatchData.hr_tg_approved = Boolean(res.hr_tg_approved);
          currentChatMatchData.candidate_tg_username = res.candidate_tg_username ?? currentChatMatchData.candidate_tg_username;
          currentChatMatchData.candidate_email = res.candidate_email ?? currentChatMatchData.candidate_email;
          currentChatMatchData.employer_tg_contact = res.employer_tg_contact ?? currentChatMatchData.employer_tg_contact;
          currentChatMatchData.partner_tg_username = res.partner_tg_username || (currentChatVacancyRole === "hr" ? res.candidate_tg_username : res.employer_tg_contact);
        } else {
          currentChatMatchData.partner_tg_username = res.partner_tg_username;
        }
        renderChatTgBanner(currentChatMatchData);
      } else {
        triggerHaptic("error");
        showAppToast(res?.detail || res?.message || "Не удалось отправить запрос на открытие Telegram");
      }
    } catch (err) {
      console.error("[Chat] Failed to request telegram:", err);
      triggerHaptic("error");
      showAppToast("Ошибка сети. Попробуйте ещё раз.");
    } finally {
      if (!ok && btn && document.body.contains(btn)) {
        btn.disabled = false;
        setSymbolLabel(btn, "✨ Открыть TG");
      }
    }
  }
  window.requestTelegramRevealAction = requestTelegramReveal;

  // Отрисовка списка сообщений
  function renderChatMessages(messages) {
    if (!chatMessagesInner) return;
    if (!messages || messages.length === 0) {
      if (currentChatKind === "vacancy") {
        const vacTitle = currentChatMatchData?.vacancy_title || "Вакансия";
        const pName = currentChatPartner?.name || "Собеседник";
        const pAvatar = currentChatPartner?.photo_url || DEFAULT_FALLBACK_AVATAR;
        chatMessagesInner.innerHTML = `
          <div class="chat-empty-dialog-state">
            <div class="chat-empty-avatar-wrap">
              <img src="${escapeHtml(pAvatar)}" class="chat-empty-avatar" alt="${escapeHtml(pName)}" onerror="this.onerror=null;this.src='${DEFAULT_FALLBACK_AVATAR}';" />
              <span class="chat-empty-sparkle"><img class="sm-icon" src="/static/webapp/icons/career.svg" alt="" /></span>
            </div>
            <h4 class="chat-empty-title">Мэтч по вакансии «${escapeHtml(vacTitle)}»</h4>
            <p class="chat-empty-subtitle">Начните диалог с ${escapeHtml(pName)} и договоритесь о следующих шагах.</p>
          </div>
        `;
        return;
      }

      const pName = currentChatPartner?.name || "Собеседник";
      const pAvatar = currentChatPartner?.photo_url || currentChatPartner?.avatar_url || "/static/webapp/assets/default_avatar.jpg";
      const pUniv = currentChatPartner?.university || "";
      const pFaculty = currentChatPartner?.faculty || "";
      const campusContext = [pUniv, pFaculty].filter(Boolean).join(" • ");

      chatMessagesInner.innerHTML = `
        <div class="chat-empty-dialog-state">
          <div class="chat-empty-avatar-wrap">
            <img src="${pAvatar}" class="chat-empty-avatar" alt="${escapeHtml(pName)}" onerror="this.onerror=null;this.src='/static/webapp/assets/default_avatar.jpg';" />
            <span class="chat-empty-sparkle">${uiIcon("sparkles").outerHTML}</span>
          </div>
          <h4 class="chat-empty-title">У вас взаимная пара с ${escapeHtml(pName)}!</h4>
          <p class="chat-empty-subtitle">${campusContext ? `<img class="sm-icon" src="/static/webapp/icons/university.svg" alt="" /> ${escapeHtml(campusContext)}` : 'Отправьте первое сообщение или студенческий айсбрейкер:'}</p>

          <div class="chat-empty-icebreakers">
            <button type="button" class="chat-icebreaker-pill" data-msg="Привет! С какого ты факультета? 🎓">
              <img class="sm-icon" src="/static/webapp/icons/faculty.svg" alt="" /> С какого ты факультета?
            </button>
            <button type="button" class="chat-icebreaker-pill" data-msg="Привет! Какой твой любимый кофе на парах? ☕">
              ${uiIcon("coffee").outerHTML} Любимый кофе на парах?
            </button>
            <button type="button" class="chat-icebreaker-pill" data-msg="Привет! Закрываем сессию вместе? 📚">
              ${uiIcon("books").outerHTML} Закроем сессию вместе?
            </button>
            <button type="button" class="chat-icebreaker-pill" data-msg="Привет! Что слушаешь по пути на учёбу? 🎧">
              ${uiIcon("support").outerHTML} Что в наушниках по пути на пары?
            </button>
          </div>

          <button type="button" class="chat-empty-gift-cta" id="chatEmptySendGiftCta">
            <span><img class="sm-icon" src="/static/webapp/icons/gift.svg" alt="" /> Отправить студенческий подарок</span>
          </button>
        </div>
      `;

      // Привязка кликов по айсбрейкерам
      chatMessagesInner.querySelectorAll(".chat-icebreaker-pill").forEach((pill) => {
        pill.addEventListener("click", () => {
          triggerHaptic("light");
          const msg = pill.dataset.msg;
          if (chatInputText) {
            chatInputText.value = msg;
            chatInputText.focus();
            if (chatSendBtn) {
              chatSendBtn.disabled = false;
              chatSendBtn.style.opacity = "1";
            }
          }
        });
      });

      // Привязка кнопки подарка
      const giftCta = document.getElementById("chatEmptySendGiftCta");
      if (giftCta) {
        giftCta.addEventListener("click", () => {
          triggerHaptic("medium");
          if (currentChatPartner) {
            openSendGiftModal(currentChatPartner);
          }
        });
      }
      return;
    }

    chatMessagesInner.innerHTML = messages.map((msg) => renderMessageHtml(msg)).join("");
    scrollChatToBottom();
  }

  function renderMessageHtml(msg) {
    const isMine = Boolean(msg.is_mine);
    const timeStr = msg.created_at || "";

    if (msg.msg_type === "tg_request" || msg.msg_type === "tg_approved" || msg.msg_type === "system") {
      let actionBtn = "";
      if (msg.msg_type === "tg_request" && currentChatMatchData && !currentChatMatchData.my_tg_approved && !currentChatMatchData.is_tg_unlocked) {
        actionBtn = `<button class="chat-system-action-btn" onclick="window.requestTelegramRevealAction()">${uiIcon("sparkles").outerHTML} Открыть контакты взаимно</button>`;
      }
      return `
        <div class="chat-system-card" data-msg-id="${escapeHtml(String(msg.id || ''))}">
          <div class="chat-system-text">${escapeHtml(msg.text)}</div>
          ${actionBtn}
          <div class="chat-system-time">${escapeHtml(timeStr)}</div>
        </div>
      `;
    }

    if (msg.msg_type === "gift") {
      let g = msg.gift_data;
      if (!g && msg.text) {
        try {
          g = JSON.parse(msg.text);
        } catch (e) {
          g = null;
        }
      }
      const title = g?.gift_title || "Подарок Telegram";
      const icon = g?.gift_icon || "🎁";
      const imgUrl = getGiftImgUrl(g?.gift_code, g?.image_url);
      const note = g?.message || "";
      const isAnon = Boolean(g?.is_anonymous);
      const senderText = isMine
        ? "Вы подарили"
        : (isAnon ? "Скрытый отправитель 🤫" : `${escapeHtml(g?.sender_name || "Собеседник")} дарит вам`);

      const checkmarks = isMine ? (msg.is_read ? "✓✓" : "✓") : "";

      return `
        <div class="chat-msg-row ${isMine ? 'outgoing' : 'incoming'} chat-msg-gift" data-msg-id="${escapeHtml(String(msg.id || ''))}">
          <div class="chat-gift-bubble">
            <div class="chat-gift-glow"></div>
            <div class="chat-gift-header">
              <span class="chat-gift-sparkle">✨</span>
              <span class="chat-gift-badge-label">Подарок в чате</span>
            </div>
            <div class="chat-gift-body">
              <div class="chat-gift-img-wrap">
                <img src="${escapeHtml(imgUrl)}" class="chat-gift-img" alt="${escapeHtml(title)}" data-fallback-icon="${escapeHtml(icon)}" onerror="this.onerror=null;this.parentElement.textContent=this.dataset.fallbackIcon||'🎁';" />
              </div>
              <div class="chat-gift-info">
                <div class="chat-gift-name">${escapeHtml(title)}</div>
                <div class="chat-gift-sender">${senderText}</div>
              </div>
            </div>
            ${note ? `<div class="chat-gift-note"><img class="sm-icon" src="/static/webapp/icons/chat.svg" alt="" /> «${escapeHtml(note)}»</div>` : ""}
            <div class="chat-bubble-footer" style="margin-top:6px;">
              <span class="chat-bubble-time">${escapeHtml(timeStr)}</span>
              ${isMine ? `<span class="chat-read-status">${checkmarks}</span>` : ""}
            </div>
          </div>
        </div>
      `;
    }

    const checkmarks = isMine ? (msg.is_read ? "✓✓" : "✓") : "";
    const isCoverNote = msg.msg_type === "cover_note";
    const coverBadge = isCoverNote
      ? `<div class="chat-cover-note-badge">${symbolHTML(msg.sender_side === "hr" ? "💌 Приглашение HR" : "✉️ Сопроводительное письмо")}</div>`
      : "";

    return `
      <div class="chat-msg-row ${isMine ? 'outgoing' : 'incoming'}" data-msg-id="${escapeHtml(String(msg.id || ''))}">
        <div class="chat-bubble ${isCoverNote ? 'chat-cover-note-bubble' : ''}">
          ${coverBadge}
          <div class="chat-bubble-text">${escapeHtml(msg.text)}</div>
          <div class="chat-bubble-footer">
            <span class="chat-bubble-time">${escapeHtml(timeStr)}</span>
            ${isMine ? `<span class="chat-read-status">${checkmarks}</span>` : ""}
          </div>
        </div>
      </div>
    `;
  }

  function isChatNearBottom(threshold = 90) {
    if (!chatMessagesContainer) return true;
    const dist = chatMessagesContainer.scrollHeight - chatMessagesContainer.scrollTop - chatMessagesContainer.clientHeight;
    return dist <= threshold;
  }

  function updateScrollBottomBtnBadge() {
    if (!chatScrollUnreadBadge) return;
    if (chatUnreadWhileScrolled > 0) {
      chatScrollUnreadBadge.textContent = chatUnreadWhileScrolled > 99 ? "99+" : String(chatUnreadWhileScrolled);
      chatScrollUnreadBadge.style.display = "flex";
    } else {
      chatScrollUnreadBadge.style.display = "none";
    }
  }

  function scrollChatToBottom(smooth = false) {
    if (!chatMessagesContainer) return;
    const doScroll = () => {
      if (!chatMessagesContainer) return;
      if (smooth) {
        chatMessagesContainer.scrollTo({
          top: chatMessagesContainer.scrollHeight,
          behavior: "smooth"
        });
      } else {
        chatMessagesContainer.scrollTop = chatMessagesContainer.scrollHeight;
      }
    };
    requestAnimationFrame(doScroll);
    setTimeout(doScroll, 50);
    setTimeout(doScroll, 200);
  }

  // Отправка текстового сообщения
  let room = null;
  const pendingPersonal = new Map();
  const olderButton = document.getElementById('chatOlder');
  function resetPersonal() {
    window.chatLayout?.(null);
    if(room){window.chatActions?.switchRoom(null);window.chatMedia?.switchRoom(null);}
    room?.observer.disconnect();
    room = null;
    if (olderButton) olderButton.hidden = true;
  }
  function validRoom(r) {
    return r && r === room && r.seq === chatOpenSeq && r.uid === String(state.currentUser?.id);
  }
  function personalRow(id) {
    return chatMessagesInner.querySelector(`[data-msg-id="${CSS.escape(String(id))}"]`);
  }
  function markPersonal(id, read) {
    const icon = personalRow(id)?.querySelector('.chat-read-status');
    if (!icon || icon.dataset.read) return;
    icon.textContent = '✓✓';
    icon.title = read ? 'Прочитано' : 'Доставлено';
    if (read) { icon.dataset.read = '1'; icon.style.color = '#64e8ff'; }
  }
  function acknowledge(r) {
    if (!validRoom(r) || chatWebSocket?.readyState !== WebSocket.OPEN) return;
    for (const [type, source, sent] of [['delivered',r.incoming,r.delivered],['read',r.visible,r.read]]) {
      if (type === 'read' && document.hidden) continue;
      const ids = [...source].filter(id => !sent.has(id));
      for (let i=0;i<ids.length;i+=100) {
        const message_ids = ids.slice(i,i+100);
        chatWebSocket.send(JSON.stringify({type,message_ids}));
        message_ids.forEach(id=>sent.add(id));
      }
    }
  }
  document.addEventListener('visibilitychange',()=>acknowledge(room));
  function trackPersonal(r,m) {
    const el = personalRow(m.id);
    if (!el) return;
    window.chatActions?.render(m,el);
    window.chatMedia?.render(m,el);
    if (m.created_at_iso && !el.dataset.day) {
      const stamp = new Date(m.created_at_iso);
      if (Number.isFinite(stamp.getTime())) {
        const day = stamp.toLocaleDateString('ru-RU',{day:'numeric',month:'long',year:'numeric'});
        el.dataset.day = day;
        const next = el.nextElementSibling;
        if (next?.classList.contains('chat-day') && next.textContent === day) next.remove();
        if (el.previousElementSibling?.dataset.day !== day) {
          const label = document.createElement('div');
          label.className = 'chat-day'; label.textContent = day;
          el.before(label);
        }
        const time = el.querySelector('.chat-bubble-time');
        if (time) time.textContent = stamp.toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit'});
      }
    }
    if (m.is_mine) {
      if (m.client_message_id) {
        pendingPersonal.delete(r.key+m.client_message_id);
        personalRow('temp_'+m.client_message_id)?.remove();
      }
      if (m.is_read || m.is_delivered) markPersonal(m.id,m.is_read);
    } else if (!m.is_read) {
      r.incoming.add(m.id);
      r.observer.observe(el);
    }
  }
  function initPersonal(data) {
    resetPersonal();
    chatInputText.maxLength = 2000;
    const list = data.messages || [];
    const uid = String(state.currentUser?.id);
    const r = room = {uid,seq:chatOpenSeq,key:uid+':'+currentChatMatchId+':',
      url:`/api/webapp/matches/${currentChatMatchId}/messages`, first:list[0]?.id,last:list.at(-1)?.id,
      incoming:new Set(),visible:new Set(),read:new Set(),delivered:new Set()};
    r.observer = new IntersectionObserver(entries=>{
      for (const e of entries) {
        const id=e.target.dataset.msgId;
        if(e.isIntersecting && e.intersectionRect.height>0) r.visible.add(id); else r.visible.delete(id);
      }
      acknowledge(r);
    },{root:chatMessagesContainer});
    olderButton.hidden=!data.has_more;
    olderButton.disabled=false;
    window.chatLayout?.(r);
    guide?.hint('chat');
    window.chatActions?.switchRoom(r);
    window.chatMedia?.switchRoom(r);
    renderChatMessages(list);
    list.forEach(m=>trackPersonal(r,m));
    for(const [key,item] of pendingPersonal) if(key.startsWith(r.key)) pendingRow(r,item);
  }
  olderButton?.addEventListener('click',async()=>{
    const r=room;
    if(!validRoom(r)||!r.first||olderButton.disabled)return;
    olderButton.disabled=true;
    try {
      const data=await apiFetch(r.url+'?before_id='+r.first);
      if(!validRoom(r))return;
      const anchor=personalRow(r.first),y=anchor.getBoundingClientRect().top;
      for(const m of [...data.messages].reverse()) {
        if(!personalRow(m.id))chatMessagesInner.insertAdjacentHTML('afterbegin',renderMessageHtml(m));
        trackPersonal(r,m);r.first=m.id;
      }
      olderButton.hidden=!data.has_more;
      chatMessagesContainer.scrollTop+=anchor.getBoundingClientRect().top-y;
      acknowledge(r);
    } catch { if(validRoom(r))showAppToast('Не удалось загрузить историю'); }
    finally {if(validRoom(r))olderButton.disabled=false;}
  });
  async function catchUp(r,ws) {
    if(!validRoom(r))return;
    r.delivered.clear();r.read.clear();acknowledge(r);
    let cursor=r.last;
    try {
      do {
        const initial=!cursor;
        const page=await apiFetch(r.url+(cursor?'?after_id='+cursor:''));
        if(!validRoom(r)||ws!==chatWebSocket)return;
        for(const m of page.messages) {
          handleChatWsEvent({type:'new_message',message:m});cursor=m.id;
        }
        if(initial)olderButton.hidden=!page.has_more;
        if(initial||!page.has_more||!page.messages.length)break;
      } while(true);
    } catch {if(validRoom(r)&&ws===chatWebSocket)ws.close();}
  }
  function pendingRow(r,item) {
    const id='temp_'+item.id;
    if(!personalRow(id))chatMessagesInner.insertAdjacentHTML('beforeend',renderMessageHtml({id,text:item.text,is_mine:true,msg_type:'text'}));
    const el=personalRow(id),icon=el.querySelector('.chat-read-status');
    if(icon)icon.textContent=item.busy?'…':'!';
    el.querySelector('.chat-retry')?.remove();
    if(!item.busy) {
      const btn=document.createElement('button');btn.className='chat-retry';btn.textContent='Повторить';
      btn.onclick=()=>postPersonal(r,item);el.append(btn);
    }
  }
  async function postPersonal(r,item) {
    if(!validRoom(r)||item.busy)return;
    const key=r.key+item.id;
    pendingPersonal.set(key,item);item.busy=true;pendingRow(r,item);scrollChatToBottom(true);
    try {
      const res=await apiFetch(r.url,{method:'POST',skipAuthRetry:true,body:JSON.stringify({...item.extra,text:item.text,client_message_id:item.id})});
      if(!res?.message?.id)throw Error(res?.detail||'Нет подтверждения');
      pendingPersonal.delete(key);
      if(validRoom(room)&&room.key===r.key)handleChatWsEvent({type:'new_message',message:res.message});
    } catch {
      item.busy=false;
      if(validRoom(room)&&room.key===r.key&&pendingPersonal.has(key))pendingRow(room,item);
    }
  }

  async function sendChatMessage() {
    if (!currentChatMatchId || !chatInputText || chatInputText.disabled) return;
    const text = chatInputText.value.trim();
    if (!text) return;
    if(currentChatKind==='regular') {
      if(!validRoom(room))return;
      const id=crypto.randomUUID();
      chatInputText.value='';chatInputText.style.height='auto';chatSendBtn.disabled=true;
      const extra=window.chatActions?.payload() || {};
      window.chatActions?.sent();
      return postPersonal(room,{id,text,extra});
    }

    chatInputText.value = "";
    chatInputText.style.height = "auto";
    if (chatSendBtn) chatSendBtn.disabled = true;
    triggerHaptic("light");

    const tempId = "temp_" + Date.now();
    const now = new Date();
    const timeStr = `${String(now.getHours()).padStart(2, '0')}:${String(now.getMinutes()).padStart(2, '0')}`;
    const optimisticMsg = {
      id: tempId,
      text: text,
      msg_type: "text",
      is_mine: true,
      is_read: false,
      created_at: timeStr,
    };

    if (chatMessagesInner) {
      if (!chatMessagesInner.querySelector(".chat-msg-row") && !chatMessagesInner.querySelector(".chat-system-card")) {
        chatMessagesInner.innerHTML = "";
      }
      chatMessagesInner.insertAdjacentHTML("beforeend", renderMessageHtml(optimisticMsg));
      chatUnreadWhileScrolled = 0;
      updateScrollBottomBtnBadge();
      if (chatScrollBottomBtn) chatScrollBottomBtn.style.display = "none";
      scrollChatToBottom(true);
    }

    try {
      let res;
      if (currentChatKind === "vacancy") {
        const msgUrl = `/api/vacancy-matches/${encodeURIComponent(currentChatMatchId)}/messages?role=${encodeURIComponent(currentChatVacancyRole)}`;
        res = currentChatVacancyRole === "hr"
          ? await hrApiFetch(msgUrl, { method: "POST", body: JSON.stringify({ text: text }) })
          : await apiFetch(msgUrl, { method: "POST", body: JSON.stringify({ text: text }) });
      } else {
        res = await apiFetch(`/api/webapp/matches/${currentChatMatchId}/messages`, {
          method: "POST",
          body: JSON.stringify({ text: text })
        });
      }

      if (res && res.status === "ok" && res.message) {
        const el = chatMessagesInner.querySelector(`[data-msg-id="${tempId}"]`);
        if (el) {
          const existingReal = chatMessagesInner.querySelector(`[data-msg-id="${CSS.escape(String(res.message.id))}"]`);
          if (existingReal) {
            el.remove();
          } else {
            el.dataset.msgId = res.message.id;
          }
        }
      } else {
        throw new Error(res?.detail || res?.message || "Не удалось отправить сообщение");
      }
    } catch (err) {
      console.error("[Chat] Failed to send message:", err);
      triggerHaptic("error");
      showAppToast(err?.message || "Не удалось отправить сообщение");
      const el = chatMessagesInner.querySelector(`[data-msg-id="${tempId}"]`);
      if (el) {
        el.style.opacity = "0.45";
        el.title = err?.message || "Не удалось отправить";
      }
    }
  }

  // Подключение к WebSocket диалога (FE-M5: защита от stale WS + reconnect + dedup)
  function connectChatWebSocket(matchId) {
    if (chatWsReconnectTimer) {
      clearTimeout(chatWsReconnectTimer);
      chatWsReconnectTimer = null;
    }
    if (chatWebSocket) {
      const prevWs = chatWebSocket;
      chatWebSocket = null;
      try { prevWs.close(); } catch(e) {}
    }
    if (chatPingInterval) {
      clearInterval(chatPingInterval);
      chatPingInterval = null;
    }

    const protocol = window.location.protocol === "https:" ? "wss:" : "ws:";
    const host = window.location.host;
    const token = state.token || "";
    let wsUrl = "";
    if (currentChatKind === "vacancy") {
      wsUrl = `${protocol}//${host}/api/ws/vacancy-chat/${encodeURIComponent(matchId)}?token=${encodeURIComponent(token)}&as_role=${encodeURIComponent(currentChatVacancyRole)}`;
      if (currentChatVacancyRole === "hr") {
        const empId = getEffectiveEmployerId();
        if (empId) wsUrl += `&employer_id=${encodeURIComponent(empId)}`;
      }
    } else {
      wsUrl = `${protocol}//${host}/api/webapp/ws/chat/${encodeURIComponent(matchId)}?token=${encodeURIComponent(token)}`;
    }

    try {
      const ws = new WebSocket(wsUrl);
      chatWebSocket = ws;

      ws.onopen = function () {
        if (ws !== chatWebSocket) return;
        chatWsReconnectAttempts = 0;
        console.log("[Chat WS] Connected to match:", matchId);
        if(currentChatKind==='vacancy')ws.send(JSON.stringify({ type: "read" }));
        else catchUp(room,ws);

        chatPingInterval = setInterval(() => {
          if (ws === chatWebSocket && ws.readyState === WebSocket.OPEN) {
            ws.send(JSON.stringify({ type: "ping" }));
          }
        }, 25000);
      };

      ws.onmessage = function (event) {
        if (ws !== chatWebSocket) return;
        try {
          const data = JSON.parse(event.data);
          handleChatWsEvent(data);
        } catch (e) {
          console.warn("[Chat WS] Parse error:", e);
        }
      };

      ws.onclose = function (evt) {
        if (ws !== chatWebSocket) return;
        console.log("[Chat WS] Closed", evt?.code);
        if (chatPingInterval) {
          clearInterval(chatPingInterval);
          chatPingInterval = null;
        }
        // Авто-переподключение с backoff, если чат ещё открыт и закрытие не из-за бана/авторизации (1008)
        if (
          evt?.code !== 1008 &&
          evt?.code !== 1000 &&
          currentChatMatchId &&
          String(currentChatMatchId) === String(matchId) &&
          isElementVisible(chatScreenModal) &&
          chatWsReconnectAttempts < 5
        ) {
          chatWsReconnectAttempts++;
          const delay = Math.min(15000, 1200 * Math.pow(2, chatWsReconnectAttempts - 1));
          chatWsReconnectTimer = setTimeout(() => {
            if (currentChatMatchId && String(currentChatMatchId) === String(matchId) && isElementVisible(chatScreenModal)) {
              connectChatWebSocket(matchId);
            }
          }, delay);
        }
      };

      ws.onerror = function (e) {
        if (ws !== chatWebSocket) return;
        console.warn("[Chat WS] Error:", e);
      };
    } catch (err) {
      console.warn("[Chat WS] Connection error:", err);
    }
  }

  function appendChatSystemMessageDedup(sysMsg) {
    if (!sysMsg || !chatMessagesInner) return;
    if (sysMsg.id && chatMessagesInner.querySelector(`[data-msg-id="${CSS.escape(String(sysMsg.id))}"]`)) {
      return;
    }
    if (!chatMessagesInner.querySelector(".chat-msg-row") && !chatMessagesInner.querySelector(".chat-system-card")) {
      chatMessagesInner.innerHTML = "";
    }
    chatMessagesInner.insertAdjacentHTML("beforeend", renderMessageHtml({
      id: sysMsg.id,
      text: sysMsg.text,
      msg_type: sysMsg.msg_type || "system",
      sender_side: sysMsg.sender_side || "system",
      is_mine: false,
      created_at: sysMsg.created_at,
    }));
    if (isChatNearBottom(90)) {
      scrollChatToBottom(true);
    }
  }

  window.personalChat={
    get room(){return validRoom(room)?room:null;},
    get uid(){return String(state.currentUser?.id);},
    api:apiFetch,
    receive:message=>handleChatWsEvent({type:'new_message',message}),
    refresh:()=>validRoom(room)&&openChat(currentChatMatchId)
  };
  function handleChatWsEvent(data) {
    if(validRoom(room)&&window.chatActions?.event(data))return;
    if (!data || !data.type) return;

    if (data.type === "new_message") {
      const msg = data.message || (data.id ? data : null);
      if (!msg) return;

      const isVacChat = currentChatKind === "vacancy";
      const isSystemMsg = msg.sender_side === "system" || msg.msg_type === "system" || msg.msg_type === "tg_request" || msg.msg_type === "tg_approved";
      const isMine = isVacChat
        ? (msg.sender_side === currentChatVacancyRole)
        : (String(msg.sender_id) === String(state.currentUser?.id) || msg.is_mine === true);
      const isGift = msg.msg_type === "gift";
      // Показываем входящие сообщения + собственные подарочные/системные карточки, если ещё не отрисованы
      if (!isVacChat || !isMine || isGift || isSystemMsg) {
        if(!isVacChat && !validRoom(room))return;
        if (msg.id && chatMessagesInner && chatMessagesInner.querySelector(`[data-msg-id="${CSS.escape(String(msg.id))}"]`)) {
          if(!isVacChat)trackPersonal(room,{...msg,is_mine:isMine});
          return;
        }
        if (!isMine) triggerHaptic("light");
        if (chatMessagesInner) {
          if (!chatMessagesInner.querySelector(".chat-msg-row") && !chatMessagesInner.querySelector(".chat-system-card")) {
            chatMessagesInner.innerHTML = "";
          }
          const nearBottom = isChatNearBottom(90);
          chatMessagesInner.insertAdjacentHTML("beforeend", renderMessageHtml({
            id: msg.id,
            text: msg.text,
            msg_type: msg.msg_type,
            sender_side: msg.sender_side,
            gift_data: msg.gift_data,
            is_mine: isMine,
            is_read: !isMine,
            created_at: msg.created_at,
          }));

          if (nearBottom || isMine) {
            scrollChatToBottom(true);
          } else {
            chatUnreadWhileScrolled++;
            updateScrollBottomBtnBadge();
            if (chatScrollBottomBtn) {
              chatScrollBottomBtn.style.display = "flex";
            }
          }
        }
        if(!isVacChat){
          room.first ||= msg.id;room.last=msg.id;
          trackPersonal(room,{...msg,is_mine:isMine});acknowledge(room);
        } else if (!isMine && chatWebSocket && chatWebSocket.readyState === WebSocket.OPEN) {
          chatWebSocket.send(JSON.stringify({ type: "read" }));
        }
      }
    } else if (data.type === "read" || data.type==='delivered') {
      if(currentChatKind!=='vacancy') {
        if(validRoom(room)&&String(data.reader_id)!==room.uid)
          for(const id of data.message_ids||[])markPersonal(id,data.type==='read');
        return;
      }
      if (currentChatKind === "vacancy" && data.reader_side === currentChatVacancyRole) {
        return;
      }
      if (chatMessagesInner) {
        chatMessagesInner.querySelectorAll(".chat-msg-row.outgoing .chat-read-status").forEach((el) => {
          el.textContent = "✓✓";
        });
      }
    } else if (data.type === "typing") {
      const isPartnerTyping = currentChatKind === "vacancy"
        ? Boolean(data.actor_side && data.actor_side !== currentChatVacancyRole)
        : (String(data.user_id) !== String(state.currentUser?.id));
      if (isPartnerTyping) {
        if (chatTypingIndicator) {
          chatTypingIndicator.style.display = "flex";
          clearTimeout(typingTimer);
          typingTimer = setTimeout(() => {
            chatTypingIndicator.style.display = "none";
          }, 3000);
          if (isChatNearBottom(90)) {
            scrollChatToBottom(true);
          }
        }
      }
    } else if (data.type === "tg_approval_update") {
      triggerHaptic("success");
      if (currentChatMatchData) {
        currentChatMatchData.is_tg_unlocked = Boolean(data.is_tg_unlocked);
        if (currentChatKind === "vacancy") {
          currentChatMatchData.candidate_tg_approved = Boolean(data.candidate_tg_approved);
          currentChatMatchData.hr_tg_approved = Boolean(data.hr_tg_approved);
          currentChatMatchData.my_tg_approved = currentChatVacancyRole === "candidate"
            ? Boolean(data.candidate_tg_approved)
            : Boolean(data.hr_tg_approved);
          currentChatMatchData.partner_tg_approved = currentChatVacancyRole === "candidate"
            ? Boolean(data.hr_tg_approved)
            : Boolean(data.candidate_tg_approved);
          currentChatMatchData.candidate_tg_username = data.candidate_tg_username ?? currentChatMatchData.candidate_tg_username;
          currentChatMatchData.candidate_email = data.candidate_email ?? currentChatMatchData.candidate_email;
          currentChatMatchData.employer_tg_contact = data.employer_tg_contact ?? currentChatMatchData.employer_tg_contact;
          currentChatMatchData.partner_tg_username = currentChatVacancyRole === "candidate"
            ? currentChatMatchData.employer_tg_contact
            : currentChatMatchData.candidate_tg_username;
        } else {
          const ownFirst=String(data.user1_id)===String(state.currentUser?.id);
          currentChatMatchData.my_tg_approved=Boolean(ownFirst?data.user1_tg_approved:data.user2_tg_approved);
          currentChatMatchData.partner_tg_approved=Boolean(ownFirst?data.user2_tg_approved:data.user1_tg_approved);
          const opened=room;
          if (data.is_tg_unlocked && data.partner_tg_username) {
            currentChatMatchData.partner_tg_username = data.partner_tg_username;
          } else if (data.is_tg_unlocked && currentChatMatchId && !currentChatMatchData.partner_tg_username) {
            apiFetch(`/api/webapp/matches/${currentChatMatchId}/messages`).then((freshData) => {
              if (freshData && validRoom(opened)) {
                const freshMatch = freshData.match || freshData;
                currentChatMatchData.partner_tg_username = freshMatch.partner_tg_username || freshMatch.partner?.tg_username;
                renderChatTgBanner(currentChatMatchData);
              }
            }).catch(console.warn);
          }
        }
        renderChatTgBanner(currentChatMatchData);
      }
      if (data.system_message) {
        appendChatSystemMessageDedup(data.system_message);
      }

    } else if (data.type === "stage_update") {
      if (currentChatKind === "vacancy" && data.kanban_status) {
        if (currentChatMatchData) currentChatMatchData.kanban_status = data.kanban_status;
        if (chatHrStageSelect) {
          chatHrStageSelect.value = data.kanban_status;
          chatHrStageSelect.dataset.prevStage = data.kanban_status;
        }
        if (data.system_message) {
          appendChatSystemMessageDedup(data.system_message);
        }
      }
    } else if (data.type === "user_online") {
      if (currentChatKind === "vacancy") {
        if (data.actor_side && data.actor_side !== currentChatVacancyRole) {
          if (chatPartnerOnlineDot) chatPartnerOnlineDot.style.display = "block";
        }
      } else if (!data.user_id || (currentChatPartner && String(data.user_id) === String(currentChatPartner.id))) {
        if (currentChatPartner) currentChatPartner.is_online = true;
        if (chatPartnerOnlineDot) chatPartnerOnlineDot.style.display = "block";
        if (chatPartnerStatus) chatPartnerStatus.textContent = "онлайн";
      }
    } else if (data.type === "user_offline") {
      if (currentChatKind === "vacancy") {
        if (data.actor_side && data.actor_side !== currentChatVacancyRole) {
          if (chatPartnerOnlineDot) chatPartnerOnlineDot.style.display = "none";
        }
      } else if (!data.user_id || (currentChatPartner && String(data.user_id) === String(currentChatPartner.id))) {
        if (currentChatPartner) currentChatPartner.is_online = false;
        if (chatPartnerOnlineDot) chatPartnerOnlineDot.style.display = "none";
        if (chatPartnerStatus) chatPartnerStatus.textContent = "был(а) недавно";
      }
    } else if (data.type === "unmatched") {
      showAppToast("Собеседник удалил пару или диалог был закрыт.");
      closeChat();
    }
  }

  // Слушатели действий чата
  if (chatBackBtn) {
    chatBackBtn.addEventListener("click", closeChat);
  }

  const chatSendGiftBtn = document.getElementById("chatSendGiftBtn");
  if (chatSendGiftBtn) {
    chatSendGiftBtn.addEventListener("click", () => {
      if (currentChatPartner) {
        openSendGiftModal(currentChatPartner);
      }
    });
  }

  function openVacancyChatCandidateSheet(matchData) {
    if (!matchData) return;
    const body = document.getElementById("detailsSheetBody");
    if (!body || !detailsSheetOverlay) return;

    ++detailsSheetSeq;
    currentDetailsSheetUserId = null;
    triggerHaptic("light");

    const cached = (Array.isArray(hrState.feed) ? hrState.feed : []).find(
      (c) => String(c.user_id) === String(matchData.candidate_user_id)
    ) || null;

    const avatarUrl = safeUrl(matchData.candidate_avatar || cached?.photos?.[0], true) || DEFAULT_FALLBACK_AVATAR;
    const candName = matchData.candidate_name || cached?.name || "Кандидат";
    const candUniv = matchData.candidate_university || cached?.university || "";
    const candMajor = matchData.candidate_major || cached?.major || "";
    const rawYear = matchData.candidate_year ?? cached?.year ?? null;
    const rawAge = matchData.candidate_age ?? cached?.age ?? null;
    const candYear = rawYear != null && rawYear !== "" && Number.isFinite(Number(rawYear)) ? Number(rawYear) : null;
    const candAge = rawAge != null && rawAge !== "" && Number.isFinite(Number(rawAge)) ? Number(rawAge) : null;

    const skills = Array.isArray(cached?.skills) ? cached.skills : [];
    const careerWorkFormat = cached?.career_work_format || "";
    const careerGoal = cached?.career_goal || "";
    const portfolioUrl = safeUrl(cached?.career_portfolio_url, false);

    const stageLabels = {
      new: "🆕 Новый",
      screening: "👀 Скрининг",
      interview: "📞 Интервью",
      offer: "📝 Оффер",
      hired: "✅ Нанят",
      rejected: "❌ Отказ",
    };
    const stageKey = matchData.kanban_status || "new";
    const stageLabel = stageLabels[stageKey] || "🆕 Новый";
    const vacTitle = matchData.vacancy_title || "Вакансия";

    const isUnlocked = matchData.is_tg_unlocked === true;
    const tgUsername = isUnlocked && matchData.candidate_tg_username ? String(matchData.candidate_tg_username).trim() : "";
    const candEmail = isUnlocked && matchData.candidate_email ? String(matchData.candidate_email).trim() : "";
    const safeTgHref = tgUsername ? safeUrl(tgUsername, false) : "";
    const cleanTg = tgUsername.replace(/^@/, "");

    const subtitleParts = [];
    if (candUniv) subtitleParts.push(candUniv);
    if (candMajor) subtitleParts.push(candMajor);
    if (candYear && candYear > 0) subtitleParts.push(`${candYear} курс`);
    const subtitleText = subtitleParts.length > 0 ? subtitleParts.join(" • ") : "Кандидат StudMatch";

    body.innerHTML = `
      <div class="profile-view-wrapper">
        <div class="profile-hero-wrap frame-none" id="candidateHeroWrap">
          <button class="profile-hero-back-btn" id="closeCandidateSheetBtn" aria-label="Назад">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" stroke="#E53935" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round">
              <polyline points="15 18 9 12 15 6"></polyline>
            </svg>
          </button>
          <div class="profile-hero-gradient-top"></div>
          <div class="profile-hero-gradient-bottom"></div>
          <div class="profile-hero-slider">
            <div class="profile-hero-slide" data-slide-index="0">
              <img src="${escapeHtml(avatarUrl)}" class="profile-hero-img" alt="${escapeHtml(candName)}" onerror="this.onerror=null;this.src='${DEFAULT_FALLBACK_AVATAR}';" />
            </div>
          </div>
        </div>

        <div class="profile-sheet-card no-floating">
          <div class="sheet-drag-pill"></div>

          <div class="profile-header-row">
            <div class="profile-header-left">
              <h2 class="profile-name-title">
                ${escapeHtml(candName)}${candAge && candAge > 0 ? `, ${escapeHtml(String(candAge))}` : ""}
              </h2>
              <p class="profile-role-subtitle">${escapeHtml(subtitleText)}</p>
              <div style="display:flex;flex-wrap:wrap;gap:6px;margin-top:8px;">
                <span class="match-stage-pill">${symbolHTML(stageLabel)}</span>
                <span class="vacancy-skill-chip" style="color:var(--text-main);"><img class="sm-icon" src="/static/webapp/icons/career.svg" alt="" /> ${escapeHtml(vacTitle)}</span>
              </div>
            </div>
          </div>

          ${(skills.length > 0 || careerWorkFormat || careerGoal || portfolioUrl) ? `
            <div class="profile-card-section">
              <div class="profile-section-title-row">
                <h4 class="profile-section-title"><img class="sm-icon" src="/static/webapp/icons/career.svg" alt="" /> Карьерный профиль</h4>
              </div>
              <div class="profile-career-box">
                ${careerWorkFormat ? `<div class="profile-career-item"><b>Формат:</b> ${escapeHtml(careerWorkFormat)}</div>` : ""}
                ${skills.length > 0 ? `<div class="profile-career-item"><b>Навыки:</b> ${skills.map((s) => `#${escapeHtml(String(s))}`).join(", ")}</div>` : ""}
                ${careerGoal ? `<div class="profile-career-item"><b>Цель:</b> ${escapeHtml(careerGoal)}</div>` : ""}
                ${portfolioUrl ? `<a href="${escapeHtml(portfolioUrl)}" target="_blank" rel="noopener noreferrer" class="sheet-link-btn" style="margin-top:8px;">${uiIcon("link").outerHTML} Портфолио / Резюме</a>` : ""}
              </div>
            </div>
          ` : ""}

          <div class="profile-card-section">
            <div class="profile-section-title-row">
              <h4 class="profile-section-title">${uiIcon("send").outerHTML} Контакты</h4>
            </div>
            ${isUnlocked ? `
              <div class="profile-career-box">
                ${tgUsername ? `<div class="profile-career-item"><b>Telegram:</b> ${safeTgHref ? escapeHtml(tgUsername) : `@${escapeHtml(cleanTg)}`}</div>` : ""}
                ${candEmail ? `<div class="profile-career-item"><b>Email:</b> ${escapeHtml(candEmail)}</div>` : ""}
                ${!tgUsername && !candEmail ? `<div class="profile-career-item">Контакты открыты — напишите кандидату в чате.</div>` : ""}
              </div>
            ` : `
              <div style="background:var(--surface-subtle,#f1f5f9);color:var(--text-muted,#64748b);padding:12px 14px;border-radius:14px;font-size:13px;line-height:1.4;">
                ${uiIcon("lock").outerHTML} Telegram и Email скрыты до взаимного подтверждения в чате.
              </div>
            `}
          </div>

          <div style="margin-top:20px;display:flex;flex-direction:column;gap:10px;">
            ${(isUnlocked && tgUsername) ? `
              <button type="button" class="btn-primary" id="btnVacCandSheetOpenTg" style="width:100%;background:linear-gradient(135deg,#229ED9,#0088cc);color:#fff;font-weight:700;padding:14px;border-radius:14px;">
                ${uiIcon("send").outerHTML} Написать в Telegram (${safeTgHref ? escapeHtml(tgUsername) : `@${escapeHtml(cleanTg)}`})
              </button>
            ` : ""}
            <button type="button" class="btn-primary" id="btnVacancySheetBackToChat" style="width:100%;padding:14px;font-weight:700;border-radius:14px;background:linear-gradient(135deg,#2563EB,#1D4ED8);">
              ${uiIcon("chat").outerHTML} Вернуться в чат
            </button>
          </div>
        </div>
      </div>
    `;

    detailsSheetOverlay.classList.add("active");
    if (tg?.BackButton) {
      tg.BackButton.show();
      if (chatScreenModal && chatScreenModal.style.display === "flex") {
        tg.BackButton.offClick(closeChat);
      }
      tg.BackButton.onClick(closeDetailsSheet);
    }

    document.getElementById("closeCandidateSheetBtn")?.addEventListener("click", closeDetailsSheet);
    document.getElementById("btnVacancySheetBackToChat")?.addEventListener("click", closeDetailsSheet);
    document.getElementById("btnVacCandSheetOpenTg")?.addEventListener("click", () => {
      triggerHaptic("medium");
      if (safeTgHref) {
        if (tg?.openTelegramLink && safeTgHref.includes("t.me")) {
          tg.openTelegramLink(safeTgHref);
        } else {
          window.open(safeTgHref, "_blank", "noopener,noreferrer");
        }
      } else if (cleanTg) {
        openTelegramContact(cleanTg);
      }
    });
  }

  function openVacancyChatEmployerSheet(matchData) {
    if (!matchData) return;
    const modal = document.getElementById("vacancyDetailsModal");
    const body = document.getElementById("vacancyDetailsBody");
    if (!modal || !body) return;

    const logoUrl = safeUrl(matchData.company_logo_url, true) || "/static/webapp/icons/career.svg";
    const companyName = matchData.company_name || "Компания";
    const vacTitle = matchData.vacancy_title || "Вакансия";
    const isUnlocked = matchData.is_tg_unlocked === true;
    const empContact = isUnlocked && matchData.employer_tg_contact ? String(matchData.employer_tg_contact).trim() : "";
    const safeContactHref = empContact ? safeUrl(empContact, false) : "";
    const cleanTg = empContact.replace(/^@/, "");

    body.innerHTML = `
      <div class="vac-detail-hero">
        <img src="${escapeHtml(logoUrl)}" class="vac-detail-logo" alt="${escapeHtml(companyName)}" onerror="this.onerror=null;this.src='/static/webapp/icons/career.svg';" />
        <div style="min-width:0;flex:1;">
          <h3 style="margin:0;font-size:18px;font-weight:800;color:var(--text-main);">${escapeHtml(vacTitle)}</h3>
          <div style="font-size:13px;font-weight:700;color:#2563EB;margin-top:2px;">${escapeHtml(companyName)}</div>
          ${matchData.is_vacancy_closed ? `<span class="match-closed-pill" style="margin-top:6px;display:inline-block;">Вакансия закрыта</span>` : ""}
        </div>
      </div>

      <div class="vac-detail-section">
        <h4>Контакты работодателя</h4>
        ${isUnlocked && empContact ? `
          <div class="vac-detail-desc">Telegram: <b>${safeContactHref ? escapeHtml(empContact) : `@${escapeHtml(cleanTg)}`}</b></div>
        ` : `
          <div class="vac-detail-desc" style="color:var(--text-muted);">
            ${isUnlocked ? "Контакты открыты — вы можете общаться в чате." : "Контакты Telegram откроются после обоюдного согласия в чате."}
          </div>
        `}
      </div>

      <div style="display:flex;flex-direction:column;gap:10px;margin-top:18px;padding-top:12px;border-top:1px solid var(--border-light);">
        ${isUnlocked && empContact ? `
          <button type="button" class="btn-primary" id="vacChatCompanyOpenTgBtn" style="width:100%;background:linear-gradient(135deg,#229ED9,#0088cc);">
            ${uiIcon("send").outerHTML} Написать в Telegram
          </button>
        ` : ""}
        <button type="button" class="btn-primary" id="vacChatCompanyBackBtn" style="width:100%;background:linear-gradient(135deg,#2563EB,#1D4ED8);">
          ${uiIcon("chat").outerHTML} Вернуться в чат
        </button>
      </div>
    `;

    const closeModal = () => {
      modal.classList.remove("active");
      modal.style.display = "none";
    };
    document.getElementById("vacChatCompanyBackBtn")?.addEventListener("click", closeModal);
    document.getElementById("vacChatCompanyOpenTgBtn")?.addEventListener("click", () => {
      triggerHaptic("medium");
      if (safeContactHref) {
        if (tg?.openTelegramLink && safeContactHref.includes("t.me")) {
          tg.openTelegramLink(safeContactHref);
        } else {
          window.open(safeContactHref, "_blank", "noopener,noreferrer");
        }
      } else if (cleanTg) {
        openTelegramContact(cleanTg);
      }
    });

    modal.style.display = "flex";
    modal.classList.add("active");
    triggerHaptic("light");
  }

  if (chatPartnerHeaderProfile) {
    chatPartnerHeaderProfile.addEventListener("click", () => {
      if (currentChatKind === "vacancy") {
        if (!currentChatMatchData) return;
        if (currentChatVacancyRole === "hr") {
          openVacancyChatCandidateSheet(currentChatMatchData);
        } else {
          openVacancyChatEmployerSheet(currentChatMatchData);
        }
        return;
      }
      if (currentChatPartner?.id) {
        openDetailsSheet(currentChatPartner.id, { source: "chat" });
      }
    });
  }

  if (chatMenuBtn && chatDropdownMenu) {
    chatMenuBtn.addEventListener("click", (e) => {
      e.stopPropagation();
      const isVisible = chatDropdownMenu.style.display === "flex";
      chatDropdownMenu.style.display = isVisible ? "none" : "flex";
      triggerHaptic("light");
    });

    document.addEventListener("click", () => {
      if (chatDropdownMenu) chatDropdownMenu.style.display = "none";
    });
  }

  if (chatActionViewProfile) {
    chatActionViewProfile.addEventListener("click", () => {
      if (chatDropdownMenu) chatDropdownMenu.style.display = "none";
      if (currentChatKind === "vacancy") {
        if (!currentChatMatchData) return;
        if (currentChatVacancyRole === "hr") {
          openVacancyChatCandidateSheet(currentChatMatchData);
        } else {
          openVacancyChatEmployerSheet(currentChatMatchData);
        }
        return;
      }
      if (currentChatPartner?.id) {
        openDetailsSheet(currentChatPartner.id, { source: "chat" });
      }
    });
  }

  if (chatActionReport) {
    chatActionReport.addEventListener("click", () => {
      if (chatDropdownMenu) chatDropdownMenu.style.display = "none";
      if (currentChatKind === "vacancy") {
        if (currentChatVacancyRole === "candidate" && currentChatMatchData?.vacancy_id) {
          openVacancyReportModal({
            id: currentChatMatchData.vacancy_id,
            title: currentChatMatchData.vacancy_title || "Вакансия",
          });
        }
        return;
      }
      if (currentChatPartner) {
        openReportModal({
          id: currentChatPartner.id,
          user_id: currentChatPartner.id,
          name: currentChatPartner.name,
          matchId: currentChatMatchId,
        });
      }
    });
  }

  const chatHrStageNotifyCheck = document.getElementById("chatHrStageNotifyCheck");
  const chatHrStageNotifyMsg = document.getElementById("chatHrStageNotifyMsg");
  if (chatHrStageNotifyCheck && chatHrStageNotifyMsg) {
    chatHrStageNotifyCheck.addEventListener("change", () => {
      chatHrStageNotifyMsg.style.display = chatHrStageNotifyCheck.checked ? "block" : "none";
    });
  }

  if (chatHrStageSelect) {
    chatHrStageSelect.addEventListener("change", async () => {
      if (currentChatKind !== "vacancy" || currentChatVacancyRole !== "hr" || !currentChatMatchId) return;
      const newStage = chatHrStageSelect.value;
      const prevStage = chatHrStageSelect.dataset.prevStage || "new";
      const notifyStudent = Boolean(chatHrStageNotifyCheck?.checked);
      const notifyMessage = notifyStudent ? (chatHrStageNotifyMsg?.value.trim() || "") : "";
      triggerHaptic("medium");
      chatHrStageSelect.disabled = true;
      try {
        const res = await hrApiFetch(
          `/api/vacancy-matches/${encodeURIComponent(currentChatMatchId)}/stage?role=hr`,
          {
            method: "POST",
            body: JSON.stringify({
              status: newStage,
              notify_student: notifyStudent,
              notify_message: notifyMessage || null,
            }),
          }
        );
        if (!res || res._httpOk === false || res.status !== "ok") {
          throw new Error(res?.detail || "Не удалось обновить этап воронки");
        }
        const confirmedStage = res.kanban_status || newStage;
        chatHrStageSelect.value = confirmedStage;
        chatHrStageSelect.dataset.prevStage = confirmedStage;
        if (currentChatMatchData) {
          currentChatMatchData.kanban_status = confirmedStage;
        }
        if (res.system_message) {
          appendChatSystemMessageDedup(res.system_message);
        }
        if (chatHrStageNotifyCheck) chatHrStageNotifyCheck.checked = false;
        if (chatHrStageNotifyMsg) {
          chatHrStageNotifyMsg.value = "";
          chatHrStageNotifyMsg.style.display = "none";
        }
        showAppToast(
          res.notified_student
            ? "Этап воронки обновлён (студент уведомлён)"
            : "Этап обновлён без уведомления студента"
        );
      } catch (err) {
        chatHrStageSelect.value = prevStage;
        triggerHaptic("error");
        showAppToast(err?.message || "Не удалось обновить этап воронки");
      } finally {
        chatHrStageSelect.disabled = false;
      }
    });
  }

  if (chatActionUnmatch) {
    chatActionUnmatch.addEventListener("click", () => {
      if (chatDropdownMenu) chatDropdownMenu.style.display = "none";
      if (chatUnmatchModal) chatUnmatchModal.style.display = "flex";
      triggerHaptic("medium");
    });
  }

  if (closeUnmatchModalBtn) {
    closeUnmatchModalBtn.addEventListener("click", () => {
      if (chatUnmatchModal) chatUnmatchModal.style.display = "none";
    });
  }
  if (cancelUnmatchBtn) {
    cancelUnmatchBtn.addEventListener("click", () => {
      if (chatUnmatchModal) chatUnmatchModal.style.display = "none";
    });
  }

  if (confirmUnmatchBtn) {
    confirmUnmatchBtn.addEventListener("click", async () => {
      if (!currentChatMatchId) return;
      confirmUnmatchBtn.disabled = true;
      confirmUnmatchBtn.textContent = "Удаление...";
      try {
        let res;
        if (currentChatKind === "vacancy") {
          const url = `/api/vacancy-matches/${encodeURIComponent(currentChatMatchId)}/unmatch?role=${encodeURIComponent(currentChatVacancyRole)}`;
          res = currentChatVacancyRole === "hr"
            ? await hrApiFetch(url, { method: "POST" })
            : await apiFetch(url, { method: "POST" });
        } else {
          res = await apiFetch(`/api/webapp/matches/${currentChatMatchId}/unmatch`, { method: "POST" });
        }
        if (!res || res.status !== "ok" || res._httpOk === false) {
          throw new Error(res?.detail || res?.message || "Не удалось удалить пару");
        }
        triggerHaptic("medium");
        if (chatUnmatchModal) chatUnmatchModal.style.display = "none";
        closeChat();
      } catch (err) {
        console.error("Unmatch failed:", err);
        triggerHaptic("error");
        showAppToast(err?.message || "Не удалось удалить пару. Попробуйте ещё раз.");
      } finally {
        confirmUnmatchBtn.disabled = false;
        confirmUnmatchBtn.textContent = "Удалить пару";
      }
    });
  }

  if (chatInputText) {
    chatInputText.addEventListener("input", () => {
      chatInputText.style.height = "auto";
      chatInputText.style.height = Math.min(chatInputText.scrollHeight, 120) + "px";
      if (chatSendBtn) {
        chatSendBtn.disabled = !chatInputText.value.trim();
      }

      if (!isSendingTyping && chatWebSocket && chatWebSocket.readyState === WebSocket.OPEN) {
        isSendingTyping = true;
        chatWebSocket.send(JSON.stringify({ type: "typing" }));
        setTimeout(() => { isSendingTyping = false; }, 3000);
      }
    });

    chatInputText.addEventListener("keydown", (e) => {
      if (e.key === "Enter" && !e.shiftKey) {
        e.preventDefault();
        sendChatMessage();
      }
    });

    chatInputText.addEventListener("focus", () => {
      setTimeout(() => {
        scrollChatToBottom(true);
      }, 250);
    });
  }

  if (chatSendBtn) {
    chatSendBtn.addEventListener("click", sendChatMessage);
  }

  if (chatMessagesContainer) {
    chatMessagesContainer.addEventListener("scroll", () => {
      const dist = chatMessagesContainer.scrollHeight - chatMessagesContainer.scrollTop - chatMessagesContainer.clientHeight;
      if (dist > 120) {
        if (chatScrollBottomBtn) chatScrollBottomBtn.style.display = "flex";
      } else if (dist <= 40) {
        if (chatScrollBottomBtn) chatScrollBottomBtn.style.display = "none";
        chatUnreadWhileScrolled = 0;
        updateScrollBottomBtnBadge();
      }
    });
  }

  if (chatScrollBottomBtn) {
    chatScrollBottomBtn.addEventListener("click", () => {
      triggerHaptic("light");
      chatUnreadWhileScrolled = 0;
      updateScrollBottomBtnBadge();
      chatScrollBottomBtn.style.display = "none";
      scrollChatToBottom(true);
    });
  }

  if (tg) {
    tg.onEvent("viewportChanged", () => {
      if (chatScreenModal && chatScreenModal.style.display === "flex") {
        if (isChatNearBottom(120)) {
          scrollChatToBottom(false);
        }
      }
    });
  }

  // 12. Deep Linking (startapp=chat_{match_id} / vacancy_{id} / hr_vac_{id} / vchat_{id} / hr_invite_{token})
  function clearStartParamFromUrl() {
    try {
      const url = new URL(window.location.href);
      url.searchParams.delete("startapp");
      url.searchParams.delete("tgWebAppStartParam");
      url.searchParams.delete("chat");
      window.history.replaceState({}, document.title, url.pathname + url.search + (url.hash || ""));
    } catch (e) {
      try {
        const cleanUrl = window.location.pathname + (window.location.hash || "");
        window.history.replaceState({}, document.title, cleanUrl);
      } catch (_) {}
    }
  }

  function checkStartParamDeepLink() {
    let startParam = "";
    try {
      // 1. Приоритетно проверяем URL query параметры (при клике на инлайн-кнопку WebAppInfo)
      const urlParams = new URLSearchParams(window.location.search);
      startParam = urlParams.get("startapp") || urlParams.get("tgWebAppStartParam") || urlParams.get("chat") || "";

      // 2. Если в search пусто, проверяем hash (передается Telegram WebApp)
      if (!startParam && window.location.hash) {
        const hashStr = window.location.hash.slice(1);
        const hashParams = new URLSearchParams(hashStr);
        startParam = hashParams.get("startapp") || hashParams.get("tgWebAppStartParam") || hashParams.get("chat") || "";
        if (!startParam && hashParams.get("tgWebAppData")) {
          try {
            const initDataStr = hashParams.get("tgWebAppData");
            const initDataParams = new URLSearchParams(initDataStr);
            startParam = initDataParams.get("start_param") || "";
          } catch (err) {}
        }
      }

      // 3. Если все еще пусто, проверяем Telegram WebApp initDataUnsafe
      if (!startParam && tg?.initDataUnsafe?.start_param) {
        startParam = tg.initDataUnsafe.start_param;
      }
    } catch (e) {
      console.warn("[DeepLink] Error reading start param:", e);
    }

    if (!startParam) return;

    // Поддерживаем форматы: "shop", "quests", "vacancy_<id>", "hr_vac_<id>", "vchat_<match_id>", "hr_invite_<token>", "chat_UUID", "user_USERID"
    let targetChatId = "";
    if (typeof startParam === "string") {
      startParam = startParam.trim();
      if(/^px_[A-Za-z0-9_-]{24}$/.test(startParam))return openSharedProject(startParam);
      if (startParam === "shop" || startParam === "store") {
        clearStartParamFromUrl();
        setTimeout(() => openShopModal("catalog"), 150);
        return;
      } else if (startParam === "quests" || startParam === "streak") {
        clearStartParamFromUrl();
        setTimeout(() => openShopModal("quests"), 150);
        return;
      } else if (startParam === "vacancies") {
        clearStartParamFromUrl();
        setTimeout(() => handleVacancyDeepLink(null), 120);
        return;
      } else if (startParam.startsWith("vacancy_")) {
        const vacId = startParam.slice("vacancy_".length).trim();
        clearStartParamFromUrl();
        setTimeout(() => handleVacancyDeepLink(vacId || null), 120);
        return;
      } else if (startParam === "hr_vac" || startParam.startsWith("hr_vac_")) {
        const vacId = startParam.startsWith("hr_vac_")
          ? startParam.slice("hr_vac_".length).trim()
          : "";
        clearStartParamFromUrl();
        setTimeout(() => handleHrVacancyDeepLink(vacId), 120);
        return;
      } else if (startParam.startsWith("vchat_")) {
        const vMatchId = startParam.slice("vchat_".length).trim();
        clearStartParamFromUrl();
        if (vMatchId) {
          setTimeout(() => handleVacancyChatDeepLink(vMatchId), 120);
        }
        return;
      } else if (startParam.startsWith("hr_invite_")) {
        const invToken = startParam.slice("hr_invite_".length).trim();
        clearStartParamFromUrl();
        if (invToken) {
          setTimeout(() => handleHrInviteDeepLink(invToken), 120);
        }
        return;
      } else if (startParam.startsWith("chat_")) {
        targetChatId = startParam.replace("chat_", "").trim();
      } else if (startParam.startsWith("user_")) {
        targetChatId = startParam.replace("user_", "").trim();
      } else if (startParam.length >= 8 && (startParam.includes("-") || !isNaN(startParam))) {
        targetChatId = startParam;
      }
    }

    if (targetChatId) {
      console.log("[DeepLink] Opening chat from deep link target:", targetChatId);
      clearStartParamFromUrl();
      // Открываем диалог (небольшая задержка 100мс для завершения отрисовки DOM)
      setTimeout(() => {
        openChat(targetChatId);
      }, 100);
    }
  }

  matchProfileModal?.addEventListener("click", (e) => {
    if (e.target === matchProfileModal) matchProfileModal.classList.remove("active");
  });

  document.getElementById("closeMatchProfileBtn")?.addEventListener("click", () => {
    matchProfileModal?.classList.remove("active");
    triggerHaptic("light");
  });

  document.getElementById("closeDetailsSheetBtn")?.addEventListener("click", () => {
    closeDetailsSheet();
    triggerHaptic("light");
  });

  // 10. Раздел «Симпатии» (Incoming Likes: Frosted Blur, Superlikes, Filter Tabs, Undo Skip, Credit Unlock)
  const likesState = {
    currentFilter: "all",
    data: null,
    pendingSkips: new Map(), // targetId -> { timer, cardEl, candidate }
    filtersInitialized: false,
  };

  function hideLikesUndoSnackbar() {
    const sb = document.getElementById("likesUndoSnackbar");
    if (sb) sb.classList.remove("active");
  }

  function flushPendingLikesSkips() {
    for (const [targetId, item] of likesState.pendingSkips.entries()) {
      clearTimeout(item.timer);
      sendSwipe(targetId, "skip");
    }
    likesState.pendingSkips.clear();
    hideLikesUndoSnackbar();
  }
  window.flushPendingLikesSkips = flushPendingLikesSkips;

  function scheduleSkipLike(targetId, cardEl, candidate) {
    triggerHaptic("medium");
    if (!cardEl) {
      cardEl = document.querySelector(`.like-card[data-user-id="${targetId}"]`);
    }

    if (cardEl) {
      cardEl.style.transition = "all 0.3s cubic-bezier(0.16, 1, 0.3, 1)";
      cardEl.style.opacity = "0";
      cardEl.style.transform = "translateX(-40px) scale(0.9)";
      setTimeout(() => {
        if (cardEl && cardEl.style.opacity === "0") {
          cardEl.style.display = "none";
        }
      }, 300);
    }

    // Clear any previous timer for this target
    if (likesState.pendingSkips.has(targetId)) {
      clearTimeout(likesState.pendingSkips.get(targetId).timer);
    }

    const sb = document.getElementById("likesUndoSnackbar");
    const nameStr = candidate?.name ? escapeHtml(candidate.name) : "Студент";
    if (sb) {
      const textEl = sb.querySelector(".likes-undo-text span");
      if (textEl) textEl.textContent = `Анкета (${nameStr}) скрыта`;
      sb.classList.add("active");
    }

    const owner = state.currentUser?.id;
    const timer = setTimeout(async () => {
      likesState.pendingSkips.delete(targetId);
      if (!likesState.pendingSkips.size) hideLikesUndoSnackbar();
      if (owner !== state.currentUser?.id) return;
      const saved = await sendSwipe(targetId, 'skip');
      if (owner !== state.currentUser?.id || state.activeTab !== 'likes') return;
      if (saved) await loadIncomingLikes();
      else renderLikesUI();
    }, 4000);

    likesState.pendingSkips.set(targetId, { timer, cardEl, candidate });
  }
  window.scheduleSkipLike = scheduleSkipLike;

  function undoLastSkip() {
    triggerHaptic("light");
    for (const item of likesState.pendingSkips.values()) clearTimeout(item.timer);
    likesState.pendingSkips.clear();
    hideLikesUndoSnackbar();
    renderLikesUI();
  }

  async function unlockLikeWithCredits(targetId, cardEl) {
    const curBalance = state.currentUser?.credits_balance !== undefined
      ? state.currentUser.credits_balance
      : (likesState.data?.credits_balance || 0);

    if (curBalance < 50) {
      triggerHaptic("error");
      showSpendConfirmModal({
        icon: "🔒",
        title: "Недостаточно зачётов",
        desc: `Для открытия профиля требуется 50 🎓. Ваш текущий баланс: ${curBalance} 🎓. Пополните баланс в магазине!`,
        cost: 50,
        submitText: "Магазин зачётов",
        onConfirm: () => {
          if (typeof openShopModal === "function") {
            openShopModal("catalog");
          }
        }
      });
      return;
    }

    showSpendConfirmModal({
      icon: "🔓",
      title: "Разблокировать анкету?",
      desc: "Вы сможете увидеть имя, фотографии и полную анкету понравившегося студента.",
      cost: 50,
      submitText: "Разблокировать за 50 🎓",
      onConfirm: async () => {
        await executeUnlockLikeWithCredits(targetId, cardEl);
      }
    });
  }

  async function executeUnlockLikeWithCredits(targetId, cardEl) {
    triggerHaptic("medium");
    try {
      const res = await apiFetch("/api/webapp/incoming_likes/unlock", {
        method: "POST",
        body: JSON.stringify({ target_user_id: targetId }),
      });

      if (res && res.status === "ok") {
        triggerHaptic("success");
        if (res.credits_balance !== undefined) {
          if (state.currentUser) state.currentUser.credits_balance = res.credits_balance;
          if (likesState.data) likesState.data.credits_balance = res.credits_balance;
          const chipBal = document.getElementById("likesCreditsBalance");
          if (chipBal) chipBal.textContent = res.credits_balance;
          updateEconomyHeaderBadges(res.credits_balance, shopState?.overview?.streak_days);
        }

        if (likesState.data && Array.isArray(likesState.data.likes)) {
          const lk = likesState.data.likes.find((item) => item.user_id === targetId);
          if (lk) lk.is_unlocked = true;
        }

        if (cardEl) {
          cardEl.classList.remove("blurred");
          const lockOverlay = cardEl.querySelector(".like-card-lock-overlay");
          if (lockOverlay) lockOverlay.remove();
        }

        showAppToast("🔓 Анкета успешно открыта!");
        await openDetailsSheet(targetId, { source: "likes" });
        loadIncomingLikes();
      } else {
        triggerHaptic("error");
        showAppToast(res?.detail || res?.message || "Не удалось разблокировать анкету");
      }
    } catch (e) {
      console.error("Unlock like error:", e);
      triggerHaptic("error");
      showAppToast("Ошибка при разблокировке анкеты");
    }
  }
  window.unlockLikeWithCredits = unlockLikeWithCredits;

  window.acceptLike = async function (targetId, candidate = null) {
    triggerHaptic("medium");
    if (!candidate && likesState.data?.likes) {
      candidate = likesState.data.likes.find((l) => l.user_id === targetId);
    }
    await sendSwipe(targetId, "like", null, candidate);
    loadIncomingLikes();
  };

  function initLikesFilters() {
    if (likesState.filtersInitialized) return;
    likesState.filtersInitialized = true;

    const filtersBar = document.getElementById("likesFiltersBar");
    filtersBar?.querySelectorAll(".likes-filter-pill").forEach((btn) => {
      btn.addEventListener("click", () => {
        triggerHaptic("light");
        filtersBar.querySelectorAll(".likes-filter-pill").forEach((b) => b.classList.remove("active"));
        btn.classList.add("active");
        likesState.currentFilter = btn.dataset.filter || "all";
        renderLikesUI();
      });
    });

    document.getElementById("likesUndoBtn")?.addEventListener("click", () => {
      undoLastSkip();
    });

    document.getElementById("likesBalanceChip")?.addEventListener("click", () => {
      triggerHaptic("light");
      if (typeof openShopModal === "function") {
        openShopModal("catalog");
      }
    });

    document.getElementById("likesBannerPremBtn")?.addEventListener("click", () => {
      triggerHaptic("medium");
      const botUser = window.BOT_USERNAME || "edudating_bot";
      const link = `https://t.me/${botUser}?start=premium`;
      if (tg && tg.openTelegramLink) {
        tg.openTelegramLink(link);
      } else {
        window.open(link, "_blank");
      }
    });
  }

  function socialEmpty(container, icon, title, hint, actions) {
    const card = document.createElement('div');
    card.className = 'social-empty' + (container.id === 'likesContainer' ? ' likes-empty-state' : '');
    const heading = document.createElement('h3');
    heading.setAttribute('role','status');
    heading.textContent = title;
    const detail = document.createElement('p');
    detail.textContent = hint;
    card.append(uiIcon(icon), heading, detail);
    for (const [id,label,run] of actions) {
      const btn = document.createElement('button');
      btn.id = id;
      btn.type = 'button';
      btn.textContent = label;
      btn.onclick = () => run();
      card.append(btn);
    }
    container.replaceChildren(card);
  }

  async function socialProfile(preview) {
    const owner = state.currentUser?.id;
    const loaded = await switchTab('profile');
    if (owner !== state.currentUser?.id || state.activeTab !== 'profile') return;
    if (!loaded) {
      showAppToast('Не удалось открыть анкету. Проверьте соединение и попробуйте ещё раз.');
      switchTab('likes');
      return;
    }
    if (preview) showAudiencePreview();
    else openProfileEditModal();
  }

  function socialExplore(dest) {
    const mode = dest === 'network' ? 'career' : dest;
    switchTab('explore');
    if (mode === 'career') {
      currentCareerView = dest === 'network' ? 'networking' : 'vacancies';
      if (dest === 'network') currentCareerNetworkingView = 'feed';
    }
    if (mode === 'projects') {
      pxCollection = pxSingle = pxOpening = '';
      currentProjectsView = 'feed';
    }
    if (state.currentUser?.mode !== mode) return setMode(mode);
    if (mode === 'career') setCareerSubnavView(currentCareerView);
    if (mode === 'projects') setProjectsSubnavView('feed');
  }

  function renderLikesUI() {
    const container = document.getElementById("likesContainer");
    if (!container) return;

    if (uxPanels.has(container)) return;
    if (!likesState.data) {
      container.innerHTML = '<div style="text-align:center;padding:40px;color:var(--text-muted);">Загрузка...</div>';
      return;
    }

    const isPrem = Boolean(likesState.data.is_premium);
    let list = likesState.data.likes || [];

    if (likesState.currentFilter === "superlikes") {
      list = list.filter((lk) => lk.is_superlike);
    } else if (likesState.currentFilter === "dating") {
      list = list.filter((lk) => !lk.mode || lk.mode === "dating");
    } else if (likesState.currentFilter === "career") {
      list = list.filter((lk) => lk.mode === "career");
    } else if (likesState.currentFilter === "projects") {
      list = list.filter((lk) => lk.mode === "projects");
    }

    list = list.filter((lk) => !likesState.pendingSkips.has(lk.user_id));

    const banner = document.getElementById('likesPremiumBanner');
    if (banner) banner.style.display = !isPrem && list.some(lk => !lk.is_unlocked) ? 'block' : 'none';
    if (!list.length) {
      const filter = likesState.currentFilter;
      const other = filter !== 'all' && likesState.data.likes.some(lk => !likesState.pendingSkips.has(lk.user_id));
      const [title, hint, action, jump] = {
        all: ['Пока нет новых симпатий', 'Начните с ленты. Если вы понравитесь друг другу, появится чат.', 'Перейти к знакомствам', 'dating'],
        dating: ['В знакомствах пока тихо', 'Расскажите о своих интересах и посмотрите, кто учится рядом.', 'Смотреть анкеты', 'dating'],
        superlikes: ['Суперлайков пока нет', 'Суперлайк — особый знак внимания. Для знакомства достаточно обычной взаимной симпатии.', 'Смотреть анкеты', 'dating'],
        career: ['Пока нет деловых симпатий', 'Познакомьтесь со студентами из вашей сферы. Диалоги с работодателями находятся в мэтчах.', 'Открыть нетворкинг', 'network'],
        projects: ['Пока нет проектных симпатий', 'Посмотрите, какие команды ищут участников, или предложите свой проект.', 'Открыть каталог', 'projects']
      }[filter];
      const actions = [['likesEmptyExploreBtn',action,() => socialExplore(jump)]];
      if (other) actions.unshift(['socialAll','Все симпатии',() => {
        document.querySelector('#likesFiltersBar [data-filter=all]').click();
      }]);
      else if (needsStudentSignup(state.currentUser)) actions.unshift(['likesEmptyProfileBtn','Создать анкету',openSignup]);
      else actions.push(['likesEmptyProfileBtn','Редактировать анкету',() => socialProfile(false)],
                        ['socialPreview','Как меня видят',() => socialProfile(true)]);
      socialEmpty(container, 'loveletter', title, other ? 'В этом разделе пока пусто. В других разделах есть симпатии.' : hint, actions);
      return;
    }

    container.innerHTML = `
      <div class="likes-grid">
        ${list.map((lk) => {
          const isUnlocked = Boolean(lk.is_unlocked || isPrem);
          const isBlurred = !isUnlocked;
          const img = lk.photo_url || "/static/webapp/assets/default_avatar.jpg";
          const modeLabel = lk.mode === "career" ? "💼 Карьера" : (lk.mode === "projects" ? "🚀 Проекты" : "");
          const subText = [lk.university, lk.year ? `${lk.year} курс` : null].filter(Boolean).join(" • ");

          return `
            <div class="like-card ${lk.is_superlike ? 'superlike' : ''} ${isBlurred ? 'blurred' : ''}" data-user-id="${lk.user_id}">
              <div class="like-card-img-wrap">
                <img src="${img}" class="like-card-img" alt="${escapeHtml(lk.name || 'Студент')}" onerror="this.onerror=null;this.src='/static/webapp/assets/default_avatar.jpg';" />
              </div>

              ${isBlurred ? `
                <div class="like-card-lock-overlay">
                  <span class="like-card-lock-icon">${uiIcon("lock").outerHTML}</span>
                  <div class="like-card-lock-title">Симпатия скрыта</div>
                  <button type="button" class="btn-unlock-credits" data-unlock-id="${lk.user_id}">
                    <span>${uiIcon("unlock").outerHTML} Открыть за 50 <img class="sm-icon" src="/static/webapp/icons/faculty.svg" alt="" /></span>
                  </button>
                </div>
              ` : ""}

              <div class="like-card-top-badges">
                ${lk.is_superlike ? '<span class="like-card-super-badge"><img class="sm-icon sm-symbol" src="/static/webapp/icons/star.svg" alt="" /> Суперлайк</span>' : '<span></span>'}
                ${modeLabel ? `<span class="like-card-mode-badge">${symbolHTML(modeLabel)}</span>` : ""}
              </div>

              ${(!isBlurred && lk.comment) ? `
                <div class="like-card-quote-pill">
                  <span><img class="sm-icon" src="/static/webapp/icons/chat.svg" alt="" /> «${escapeHtml(lk.comment)}»</span>
                </div>
              ` : ""}

              <div class="like-card-overlay">
                <div class="like-card-name-row">
                  <span class="like-card-name">${escapeHtml(lk.name || 'Студент')}${lk.age ? `, ${lk.age}` : ''}</span>
                  ${lk.is_verified ? '<span class="like-card-verified-icon"><img class="sm-icon" src="/static/webapp/icons/verified.svg" alt="Вуз подтверждён" /></span>' : ''}
                </div>
                <div class="like-card-sub">${escapeHtml(subText)}</div>

                ${!isBlurred ? `
                  <div class="like-card-actions">
                    <button type="button" class="btn-card-action btn-card-pass" data-card-pass="${lk.user_id}" title="Пропустить">
                      ${uiIcon("close").outerHTML}
                    </button>
                    <button type="button" class="btn-card-action btn-card-like" data-card-like="${lk.user_id}" title="Взаимно">
                      <img class="sm-icon" src="/static/webapp/icons/likes.svg" alt="" />
                    </button>
                  </div>
                ` : ""}
              </div>
            </div>
          `;
        }).join("")}
      </div>
    `;

    container.querySelectorAll(".like-card").forEach((card) => {
      const uId = parseInt(card.dataset.userId, 10);
      const lk = list.find((item) => item.user_id === uId);

      card.addEventListener("click", () => {
        if (!lk) return;
        if (!lk.is_unlocked && !isPrem) {
          unlockLikeWithCredits(uId, card);
        } else {
          openDetailsSheet(uId, {
            source: "likes",
            comment: lk.comment,
            is_superlike: lk.is_superlike,
          });
        }
      });
    });

    container.querySelectorAll(".btn-unlock-credits").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const uId = parseInt(btn.dataset.unlockId, 10);
        const card = btn.closest(".like-card");
        unlockLikeWithCredits(uId, card);
      });
    });

    container.querySelectorAll(".btn-card-pass").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const uId = parseInt(btn.dataset.cardPass, 10);
        const card = btn.closest(".like-card");
        const lk = list.find((item) => item.user_id === uId);
        scheduleSkipLike(uId, card, lk);
      });
    });

    container.querySelectorAll(".btn-card-like").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const uId = parseInt(btn.dataset.cardLike, 10);
        const lk = list.find((item) => item.user_id === uId);
        window.acceptLike(uId, lk);
      });
    });
  }

  async function loadIncomingLikes() {
    initLikesFilters();
    const container = document.getElementById("likesContainer");
    if (!container) return;

    const request = ++likesRequest;
    const owner = state.currentUser?.id;
    const current = () => request === likesRequest && owner === state.currentUser?.id;
    const cached = Boolean(likesState.data);
    if (!cached) {
      container.replaceChildren();
      for (const id of ['likesFilterAllCount','likesFilterSuperCount']) {
        const el = document.getElementById(id);
        if (el) el.textContent = '—';
      }
    }
    uxState(container,cached?'refreshing':'loading',cached?'Обновляем симпатии…':'Загружаем симпатии…');
    try {
      const data = await apiFetch('/api/webapp/incoming_likes');
      if (!current()) return;
      if (!data?._httpOk || data.status==='error' || !Array.isArray(data.likes)) throw data;
      uxState(container,'ready');
      likesState.data = data;
      state.incomingLikes = data.likes || [];

      const totalLikes = data.count || (data.likes ? data.likes.length : 0);
      updateNavBadges({ likes: totalLikes });

      const balEl = document.getElementById("likesCreditsBalance");
      if (balEl) {
        const bal = data.credits_balance !== undefined ? data.credits_balance : (state.currentUser?.credits_balance || 0);
        balEl.textContent = bal;
      }

      const allCountEl = document.getElementById("likesFilterAllCount");
      if (allCountEl) allCountEl.textContent = totalLikes;

      const superCountEl = document.getElementById("likesFilterSuperCount");
      if (superCountEl) superCountEl.textContent = data.superlikes_count || 0;

      renderLikesUI();
    } catch (e) {
      if (!current()) return;
      const kind = !navigator.onLine ? 'offline' : e?.httpStatus===429 ? 'limited' : 'error';
      const reason = kind==='offline' ? 'Нет сети.' : kind==='limited' ? 'Слишком много запросов. Попробуйте позже.' : 'Не удалось проверить симпатии.';
      uxState(container,kind,reason + (cached?' Показаны последние данные.':''),loadIncomingLikes);
      uxPanels.get(container).readOnly = true;
    }
  }

  function documentFailure(button,status,result,hint) {
    const code = result?.httpStatus;
    const retry = code === 0 || (code >= 400 && code < 500 && ![408,409].includes(code));
    button.dataset.uncertain = String(!retry);
    button.textContent = retry ? 'Повторить отправку' : 'Статус неизвестен';
    status.textContent = retry ? (code === 0 ? 'Нет сети. Файл не отправлен.' :
      (typeof result.detail === 'string' ? result.detail : 'Документ не принят. Проверьте файл.')) :
      'Не удалось подтвердить отправку. Не отправляйте файл повторно. ' + hint;
  }
  let photoEpoch = 0;
  function clearPhotoRetry() {
    photoEpoch++;
    const panel = document.getElementById('galleryRecovery');
    panel?.querySelectorAll('img').forEach(img => URL.revokeObjectURL(img.src));
    panel?.remove();
  }
  window.addEventListener('pagehide',clearPhotoRetry);
  function offerPhotoRetry(files, uncertain, input, owner, problem) {
    const panel = document.createElement('dialog');
    panel.id = 'galleryRecovery';
    panel.className = 'ux-panel';
    panel.style.cssText = 'margin:auto;width:min(92vw,400px);max-height:85dvh;overflow:auto;background:var(--bg-card,#fff);color:var(--text-main,#201737)';
    panel.setAttribute('aria-label','Загрузка фото');
    const label = document.createElement('p');
    label.textContent = uncertain ? 'Ответ не получен. Проверьте галерею перед новой загрузкой. Это фото не будет отправлено повторно.' : problem;
    panel.append(label);
    for (const file of files) {
      const img = document.createElement('img');
      img.src = URL.createObjectURL(file);
      img.width = img.height = 76;
      img.style.objectFit = 'cover';
      img.alt = file.name;
      panel.append(img);
    }
    function action(text, fn) {
      const button = document.createElement('button');
      button.type = 'button';
      button.textContent = text;
      button.onclick = () => {
        clearPhotoRetry();
        if (state.currentUser?.id === owner) fn();
      };
      panel.append(button);
      return button;
    }
    const remaining = files.slice(uncertain ? 1 : 0);
    if (remaining.length) action(uncertain ? 'Отправить только следующие фото' : 'Повторить загрузку', () => {
      const transfer = new DataTransfer();
      remaining.forEach(f => transfer.items.add(f));
      input.files = transfer.files;
      input.dispatchEvent(new Event('change'));
    }).dataset.retry = '1';
    if (!uncertain) action('Выбрать другое фото', () => input.click());
    action(uncertain ? 'Проверить галерею' : 'Закрыть', () => { if (uncertain) switchTab('profile',true); });
    panel.oncancel = clearPhotoRetry;
    document.body.append(panel);
    panel.showModal();
  }

  // 11. Раздел «Профиль» (Reference 2)
  async function loadProfile() {
    const container = document.getElementById("profileContainer");
    if (!container) return;

    try {
      const data = await apiFetch("/api/webapp/profile");
      if (!data) return;
      if (data.maintenance) {
        updateMaintenanceUI(data.maintenance);
      }
      if (!data.user) return;
      const u = data.user;
      state.currentUser = u;
      loadPreferences();
      updateHrRoleHeaderUI();
      if (u.rewind_count !== undefined) {
        updateRewindBadges(u.rewind_count);
      }

      const hasRealPhotos = (Array.isArray(u.raw_photos) && u.raw_photos.length > 0)
        || (Array.isArray(u.photos) && u.photos.length > 0 && !u.photos[0].includes("default_avatar") && !u.photos[0].includes("images.unsplash.com"));
      const userPhotos = hasRealPhotos ? u.photos : [];
      const photos = userPhotos.length > 0
        ? userPhotos
        : [u.avatar || "/static/webapp/assets/default_avatar.jpg"];

      const photosMeta = u.photos_meta || photos.map((p, i) => ({ url: p, is_private: false, index: i }));

      // Hero slides
      const heroSlidesHtml = photos.map((url, i) => `
        <div class="profile-hero-slide ${!hasRealPhotos ? 'profile-hero-placeholder-slide' : ''}" data-slide-index="${i}">
          <img src="${url}" class="profile-hero-img" alt="${escapeHtml(u.name || 'User')}" data-gallery-photo />
          ${!hasRealPhotos ? `
            <div class="profile-placeholder-overlay" id="profilePlaceholderOverlay">
              <button class="profile-placeholder-upload-pill" type="button" id="btnPlaceholderUpload">
                <span class="placeholder-upload-icon">${uiIcon("camera").outerHTML}</span>
                <span class="placeholder-upload-text">Добавить фото</span>
              </button>
            </div>
          ` : ""}
        </div>
      `).join("");

      // Hero indicators
      const indicatorsHtml = photos.length > 1
        ? `<div class="profile-hero-indicators">${photos.map((_, i) => `<div class="profile-hero-dot ${i === 0 ? 'active' : ''}"></div>`).join("")}</div>`
        : "";

      // Subtitle
      const subtitleParts = [];
      if (u.university_short || u.university) subtitleParts.push(u.university_short || u.university);
      if (u.major) subtitleParts.push(u.major);
      if (u.year) subtitleParts.push(`${u.year} курс`);
      const subtitleText = subtitleParts.length > 0 ? subtitleParts.join(" • ") : "Студент StudMatch";

      // Location
      const locationText = [u.city || u.university_city, u.university].filter(Boolean).join(", ");

      // Interests pills
      const tags = u.tags || [];
      const interestsHtml = tags.map((t, idx) => `
        <span class="profile-interest-pill ${idx < 2 ? 'highlighted' : ''}">
          ${idx < 2 ? '<span class="profile-interest-check"><img class="sm-icon sm-symbol" src="/static/webapp/icons/ok.svg" alt="" /></span>' : ''}
          ${catalogIconHTML(t.emoji)} ${escapeHtml(t.name)}
        </span>
      `).join("");

      // Career information
      let careerHtml = "";
      const safeUserPortfolioUrl = safeUrl(u.career_portfolio_url, false);
      if (u.career_goal || u.career_custom_skills || safeUserPortfolioUrl || u.career_work_format) {
        careerHtml = `
          <div class="profile-card-section">
            <div class="profile-section-title-row">
              <h4 class="profile-section-title"><img class="sm-icon" src="/static/webapp/icons/career.svg" alt="" /> Профессиональная информация</h4>
            </div>
            <div class="profile-career-box">
              ${u.career_work_format ? `<div class="profile-career-item"><b>Формат:</b> ${escapeHtml(u.career_work_format)}</div>` : ""}
              ${u.career_custom_skills ? `<div class="profile-career-item"><b>Навыки:</b> ${escapeHtml(u.career_custom_skills)}</div>` : ""}
              ${u.career_goal ? `<div class="profile-career-item"><b>Цель:</b> ${escapeHtml(u.career_goal)}</div>` : ""}
              ${safeUserPortfolioUrl ? `<a href="${escapeHtml(safeUserPortfolioUrl)}" target="_blank" rel="noopener noreferrer" class="sheet-link-btn" style="margin-top:8px;">${uiIcon("link").outerHTML} Открыть портфолио / резюме</a>` : ""}
            </div>
          </div>
        `;
      }

      // Projects information
      let myProjectHtml = "";
      if (u.project_role || u.project_skills || u.project_bio) {
        myProjectHtml = `
          <div class="profile-card-section">
            <div class="profile-section-title-row">
              <h4 class="profile-section-title"><img class="sm-icon" src="/static/webapp/icons/projects.svg" alt="" /> Проектный профиль</h4>
            </div>
            <div class="profile-career-box" style="background: rgba(245, 158, 11, 0.08); border: 1px solid rgba(245, 158, 11, 0.2);">
              ${u.project_role ? `<div class="profile-career-item"><b>Роль:</b> ${escapeHtml(u.project_role)}</div>` : ""}
              ${u.project_skills ? `<div class="profile-career-item"><b>Стек:</b> ${escapeHtml(u.project_skills)}</div>` : ""}
              ${u.project_bio ? `<div class="profile-career-item"><b>Опыт:</b> ${escapeHtml(u.project_bio)}</div>` : ""}
            </div>
          </div>
        `;
      }

      // Gallery Grid
      const galleryGridHtml = buildGalleryGridHtml(userPhotos, photosMeta, true);

      // Bio text
      const bioText = u.goal || u.about || u.bio || "";
      const isBioLong = bioText.length > 140;

      const frameCode = u.equipped_frame;
      const frameMeta = getFrameMeta(frameCode);
      const frameClass = frameMeta.cls;
      const frameBadge = frameMeta.badge;
      const frameTitle = u.equipped_frame_title || frameMeta.title;

      container.innerHTML = `
        <div class="profile-view-wrapper">
          ${teamPortfolio(u)}
          <header class="ph-bar"><h2>Мой профиль</h2><button id="profileOptions" type="button"><img class="sm-icon" src="/static/webapp/icons/settings.svg" alt="">Настройки</button></header>
          <!-- Top Hero Section -->
          <div class="profile-hero-wrap ${frameClass}" id="myProfileHeroWrap">
            ${frameCode ? `<div class="profile-hero-frame-badge ${frameClass}">${symbolHTML(frameBadge)} ${escapeHtml(frameTitle)}</div>` : ''}
            ${indicatorsHtml}
            <div class="profile-hero-gradient-top"></div>
            <div class="profile-hero-gradient-bottom"></div>
            <div class="profile-hero-slider">
              ${heroSlidesHtml}
            </div>
          </div>

          <!-- White Content Card -->
          <div class="profile-sheet-card">
            ${needsStudentSignup(u) ? `
              <button type="button" class="btn-primary" id="completeSignupBtn" style="margin-bottom:18px;">
                Заполнить анкету →
              </button>` : ""}
            <!-- Header: Name, Age, Subtitle & Edit Button -->
            <div class="profile-header-row">
              <div class="profile-header-avatar-col">
                <div class="shop-frame-avatar-preview ${frameClass} ${!hasRealPhotos ? 'empty-avatar-clickable' : ''}" id="profileHeaderAvatarCol" title="${!hasRealPhotos ? 'Нажмите, чтобы загрузить фото' : (frameCode ? escapeHtml(frameTitle) : 'Аватар профиля')}">
                  <img src="${photos[0]}" class="shop-frame-avatar-img" alt="Avatar" data-gallery-photo />
                  ${!hasRealPhotos ? `<span class="empty-avatar-add-badge" title="Добавить фото">+</span>` : (frameCode ? `<span class="shop-frame-badge">${symbolHTML(frameBadge)}</span>` : '')}
                </div>
              </div>
              <div class="profile-header-left">
                <h2 class="profile-name-title">
                  ${escapeHtml(u.name || "Студент")}${u.age ? `, ${u.age}` : ""}
                  ${u.is_verified ? uiIcon("verified").outerHTML : ""} ${u.is_premium ? uiIcon("premium").outerHTML : ""}
                </h2>
                <p class="profile-role-subtitle">${escapeHtml(subtitleText)}</p>
                ${frameCode ? `
                  <div class="profile-frame-active-pill ${frameClass}">
                    <span>${symbolHTML(frameBadge)}</span>
                    <span>Рамка: ${symbolHTML(frameTitle)}</span>
                  </div>
                ` : ''}
              </div>
              <button class="profile-airplane-btn" id="btnMyEditQuick" title="Редактировать анкету">
                <svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="#FF4B6E" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
                  <path d="M11 4H4a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h14a2 2 0 0 0 2-2v-7"></path>
                  <path d="M18.5 2.5a2.121 2.121 0 0 1 3 3L12 15l-4 1 1-4 9.5-9.5z"></path>
                </svg>
              </button>
            </div>

            ${u.is_verified ? '' : u.verification_pending ? `
              <div id="proofPending" class="profile-verification-banner">Документ на проверке</div>
            ` : `
              <div class="profile-verification-banner unverified" id="profileVerificationBanner">
                <div class="profile-verification-left"><div>
                  <span class="profile-verification-title">Статус студента</span>
                  <p class="profile-verification-desc">Подтвердите обучение, чтобы получить отметку в профиле.</p>
                </div></div>
                <button type="button" class="profile-verification-action-btn" id="btnStartVerification">Подтвердить</button>
              </div>
            `}

            <!-- Floating Management Actions for Own Profile -->
            <div class="profile-manage-actions">
              <button class="profile-manage-btn secondary" id="btnMyPrivacyTop">
                <span style="font-size:16px;">${uiIcon("lock").outerHTML}</span> Приватность
              </button>
              <button class="profile-manage-btn primary" id="btnMyEditTop">
                <span style="font-size:16px;">${uiIcon("edit").outerHTML}</span> Редактировать
              </button>
              <button type="button" class="profile-manage-btn secondary" id="btnMyPreviewTop" aria-haspopup="dialog">Как меня видят</button>
              <button class="profile-manage-btn secondary" id="btnMyFiltersTop">
                <span style="font-size:16px;"><img class="sm-icon" src="/static/webapp/icons/filters.svg" alt="" /></span> Фильтры
              </button>
            </div>

            <button id="btnVisibility" type="button">${uiIcon('lock').outerHTML} Видимость и пауза <span>›</span></button>
            <button type="button" id="profileInvite" class="profile-manage-btn secondary" style="width:100%;min-height:46px;margin:8px 0" aria-haspopup="dialog">${uiIcon('loveletter').outerHTML} Пригласи друзей</button>
            <button type="button" class="profile-manage-btn secondary" style="width:100%;min-height:46px" id="campusBtn" aria-haspopup="dialog">Мой университет</button>
            <button type="button" class="profile-manage-btn secondary" style="width:100%;min-height:46px" id="partnerBtn" aria-haspopup="dialog">Стать амбассадором</button>
            <button type="button" id="academyNewsLink" hidden>Что нового в StudMatch? →</button>
            <button type="button" id="academyCard" hidden>Академия · Первые шаги →</button>
            <!-- Stats Bar -->
            <div class="profile-stats-row">
              <div class="profile-stat">
                <span class="stat-value"><img class="sm-icon" src="/static/webapp/icons/rating.svg" alt="" /> ${u.rating_score ?? '—'}</span>
                <span class="stat-label">Рейтинг</span>
              </div>
              <div class="profile-stat">
                <span class="stat-value">${u.superlike_balance ?? '—'}</span>
                <span class="stat-label">Суперлайки</span>
              </div>
              <div class="profile-stat">
                <span class="stat-value">${u.rewind_count ?? '—'}</span>
                <span class="stat-label">Откаты</span>
              </div>
              <div class="profile-stat">
                <span class="stat-value" id="profileModeStat">${modeIcon(u.mode).outerHTML}</span>
                <span class="stat-label">Режим</span>
              </div>
            </div>

            <section class="ph-sections"><h3>Мои анкеты <small>Заполнено: ${[u.is_complete, u.career_is_complete, u.project_is_complete].filter(Boolean).length} из 3</small></h3>
              ${[['dating','Знакомства',u.is_complete],['career','Карьера',u.career_is_complete],['projects','Проекты',u.project_is_complete]].map(([key,title,ready])=>`
                <button type="button" data-profile-section="${key}">${modeIcon(key).outerHTML}<strong>${title}</strong><small>${ready?'Изменить':'Заполнить'}</small><span aria-hidden="true">›</span></button>`).join('')}
            </section>
            <!-- Economy Widget (Shop & Credits) -->
            <div class="profile-economy-banner" id="profileEconomyBanner">
              <div class="profile-economy-left">
                <span class="profile-economy-icon"><img class="sm-icon" src="/static/webapp/icons/faculty.svg" alt="" /></span>
                <div>
                  <div class="profile-economy-title">Моя зачётка</div>
                  <div class="profile-economy-sub">Баланс: <b id="profileCreditsBadge">${u.credits_balance || 0} <img class="sm-icon" src="/static/webapp/icons/faculty.svg" alt="" /></b> • Серия: <b>${u.streak_days || 0} дн. <img class="sm-icon" src="/static/webapp/icons/streak.svg" alt="" /></b></div>
                </div>
              </div>
              <button type="button" class="profile-economy-btn" id="btnProfileOpenShop">В магазин ${uiIcon("store").outerHTML}</button>
            </div>

            <!-- Section: Location -->
            <div class="profile-card-section">
              <div class="profile-section-title-row">
                <h4 class="profile-section-title">Локация</h4>
              </div>
              <div class="profile-location-wrap">
                <p class="profile-location-text">${escapeHtml(locationText || "Не указана")}</p>
                ${u.university ? '<span class="profile-distance-badge"><img class="sm-icon sm-symbol" src="/static/webapp/icons/location.svg" alt="" /> Мой вуз</span>' : ""}
              </div>
            </div>

            <!-- Section: About -->
            ${bioText ? `
              <div class="profile-card-section">
                <div class="profile-section-title-row">
                  <h4 class="profile-section-title">О себе</h4>
                </div>
                <div class="profile-about-text ${isBioLong ? 'clamped' : ''}" id="myProfileAboutText">
                  ${escapeHtml(bioText)}
                </div>
                ${isBioLong ? `<button class="profile-readmore-btn" id="myProfileReadMoreBtn">Читать дальше</button>` : ""}
              </div>
            ` : ""}

            <!-- Section: Interests -->
            ${(tags.length > 0 || u.custom_interests) ? `
              <div class="profile-card-section">
                <div class="profile-section-title-row">
                  <h4 class="profile-section-title">Интересы</h4>
                </div>
                ${tags.length > 0 ? `<div class="profile-interests-wrap">${interestsHtml}</div>` : ""}
                ${u.custom_interests ? `<p style="font-size:13.5px;color:#6B7280;margin-top:8px;">${escapeHtml(u.custom_interests)}</p>` : ""}
              </div>
            ` : ""}

            <!-- Section: Career & Projects (if exist) -->
            ${careerHtml}
            ${myProjectHtml}

            <!-- Section: Gallery -->
            <div class="profile-card-section" id="profileGallerySection">
              <div class="profile-section-title-row">
                <h4 class="profile-section-title">Галерея</h4>
                <div style="display:flex;align-items:center;gap:8px;">
                  ${userPhotos.length < 6 ? `
                    <button class="gallery-header-upload-btn" id="btnHeaderUploadPhoto" type="button">
                      <span style="font-size:14px;font-weight:900;line-height:1;">+</span> Добавить
                    </button>
                  ` : ""}
                  ${userPhotos.length > 0 ? `
                    <button class="profile-section-action-link" id="myProfileSeeAllBtn" type="button">Все фото (${userPhotos.length})</button>
                  ` : ""}
                </div>
              </div>
              ${galleryGridHtml}
            </div>

            <!-- Settings and Management Menu Card -->
            <div class="profile-settings-menu-card" id="phSettings" hidden>
              <header class="ph-bar"><button type="button" id="profileReturn">‹ Профиль</button><h2>Настройки</h2></header>
              <div class="ph-find">
                <img class="sm-icon" src="/static/webapp/icons/filters.svg" alt="">
                <input type="search" id="phQuery" placeholder="Поиск по настройкам" aria-label="Поиск по настройкам" autocomplete="off">
              </div>
              <div class="ph-empty" role="status" hidden>
                <strong>Ничего не найдено</strong>
                <p>Попробуйте другое слово, например «тема».</p>
                <button type="button" id="phClear">Сбросить поиск</button>
              </div>
              <section class="ph-panel">
                <h3 class="ph-group">Поиск</h3>
              <div class="profile-menu-item" id="btnToggleProfileMode">
                <span>Режим поиска: <b id="profileModeLabel">${modeIcon(u.mode).outerHTML} ${modeName(u.mode)}</b></span>
                <span>⇄</span>
              </div>
              <div class="profile-menu-item" id="btnOpenSearchFilters">
                <span><img class="sm-icon" src="/static/webapp/icons/filters.svg" alt="" /> Фильтры поиска</span>
                <span>→</span>
              </div>
              <div class="profile-menu-item" id="btnResetSwipesProfile">
                <span>${uiIcon("refresh").outerHTML} Сбросить историю свайпов</span>
                <span>→</span>
              </div>
              </section>
              <section class="ph-panel">
                <h3 class="ph-group">Видимость и доступ</h3>
              <button type="button" class="profile-menu-item" style="width:100%" id="phPause">
                <span>Видимость и пауза</span><span>→</span>
              </button>
              <div class="profile-menu-item" id="btnOpenPrivacySettings">
                <div style="display: flex; align-items: center; gap: 12px;">
                  <span style="font-size: 20px;">${uiIcon("lock").outerHTML}</span>
                  <div style="text-align: left;">
                    <div class="settings-title">Настройки приватности</div>
                    <div class="settings-caption">Онлайн, фото, сообщения, видимость данных</div>
                  </div>
                </div>
                <span>→</span>
              </div>
              </section>
              <section class="ph-panel">
                <h3 class="ph-group">Приложение</h3>
              <label class="profile-menu-item app-pref"><span>Тема оформления<small>Авто — как в Telegram или системе</small></span>
                <select id="appTheme" aria-label="Тема оформления">
                  <option value="auto">Авто</option>
                  <option value="light">Светлая</option>
                  <option value="dark">Тёмная</option>
                  <option value="amoled">AMOLED</option>
                </select>
              </label>
              <label class="profile-menu-item app-pref">
                <span>Размер текста<small>Текст и подписи в приложении</small></span>
                <select id="readingSize" aria-label="Размер текста">
                  <option value="normal">Обычный</option>
                  <option value="medium">Больше</option>
                  <option value="large">Крупный</option>
                </select>
              </label>
              ${[
                ['contrast','Высокий контраст','Ярче подписи и чётче границы'],
                ['motion','Анимации',reducedMotion.matches ? 'Система ограничивает движение' : 'Переходы между экранами и эффекты наград'],
                ['vibration','Вибрация','Отклик при касаниях, если доступен'],
                ['saver','Экономия трафика','Загружать фото в ленте только для открытой карточки']
              ].map(([key,title,note]) => `
                <label class="profile-menu-item app-pref">
                  <span>${title}<small>${note}</small></span>
                  <input type="checkbox" role="switch" aria-label="${title}" data-pref="${key}" ${preferences[key] ? 'checked' : ''}>
                </label>`).join('')}
              </section>
              <section class="ph-panel">
                <h3 class="ph-group">Уведомления</h3>
              <div class="profile-menu-item" id="btnToggleNotifications">
                <div style="display: flex; align-items: center; gap: 12px;">
                  <span style="font-size: 20px;">${uiIcon("bell").outerHTML}</span>
                  <div style="text-align: left;">
                    <div class="settings-title">Подсказки в приложении</div>
                    <div class="settings-caption">Всплывающие уведомления на этом устройстве</div>
                  </div>
                </div>
                <label class="ios-toggle" onclick="event.stopPropagation()">
                  <input type="checkbox" id="notificationToggleInput" ${localStorage.getItem("studmatch_notifications") !== "0" ? "checked" : ""}>
                  <span class="toggle-slider"></span>
                </label>
              </div>
              <details data-keywords="лайки мэтчи сообщения подарки частота телеграм" id="personalAlerts" style="padding:14px;color:var(--text-main)">
                <summary style="cursor:pointer;font-weight:700">Личные уведомления в Telegram</summary>
                <div style="display:grid;gap:14px;margin-top:16px"></div>
              </details>
              </section>
              <section class="ph-panel">
                <h3 class="ph-group">Помощь и документы</h3>
              <button type="button" class="profile-menu-item" id="btnOpenOnboarding">
                <span>${uiIcon("sparkles").outerHTML} Академия StudMatch · Обучение</span>
                <span aria-hidden="true">→</span>
              </button>
              <div class="profile-menu-item" id="btnOpenSupport">
                <span><img class="sm-icon" src="/static/webapp/icons/chat.svg" alt="" /> Поддержка и обратная связь</span>
                <span>→</span>
              </div>
              <div class="profile-menu-item" id="btnOpenPrivacyPolicy">
                <span>${uiIcon("law").outerHTML} Правовые документы и cookies</span>
                <span>→</span>
              </div>
              </section>
              <section class="ph-panel">
                <h3 class="ph-group">Аккаунт</h3>
                <div data-keywords="устройства">
              <button type="button" class="profile-menu-item" id="btnMiniSessions" aria-controls="miniSessions">Сессии Mini App</button>
              <div id="miniSessions" aria-live="polite"></div>
                </div>
                <div data-keywords="удаление удалить восстановление">
              <section id="accountSettings"></section>
                </div>
              <div class="profile-menu-item" id="btnLogoutProfile" style="color: #EF4444;">
                <div style="display: flex; align-items: center; gap: 12px;">
                  <span style="font-size: 20px;">${uiIcon("exit").outerHTML}</span>
                  <div style="text-align: left;">
                    <div class="settings-title">Выйти на этом устройстве</div>
                    <div class="settings-caption">Сбросить сессию на этом устройстве</div>
                  </div>
                </div>
                <span>→</span>
              </div>
              </section>
              <section class="ph-panel">
                <h3 class="ph-group">Для работодателей</h3>
              <div class="profile-hr-section" id="profileHrSection">
                <div class="profile-menu-item" id="btnOpenHrLinkModal">
                  <div style="display:flex;align-items:center;gap:10px;">
                    <span style="font-size:20px;">${uiIcon("hr").outerHTML}</span>
                    <div style="text-align:left;">
                      <div class="settings-title">Я рекрутер (HR)</div>
                      <div class="settings-caption">${(u.hr_profiles && u.hr_profiles.length > 0) ? "Привязать ещё компанию по логину или инвайту" : "Войти в кабинет HR и искать кандидатов"}</div>
                    </div>
                  </div>
                  <span>→</span>
                </div>
                ${(u.hr_profiles && u.hr_profiles.length > 0) ? u.hr_profiles.map((hp) => `
                  <div class="profile-hr-linked-card" data-hr-employer-id="${escapeHtml(String(hp.employer_id))}">
                    <div class="profile-hr-linked-info">
                      <div class="profile-hr-company-name">${uiIcon("company").outerHTML} ${escapeHtml(hp.company_name || "Компания")}</div>
                      <div class="profile-hr-company-role">${escapeHtml(hp.display_name || hp.role || "Рекрутер")}</div>
                    </div>
                    <div class="profile-hr-linked-actions">
                      <button type="button" class="btn-hr-enter" data-hr-enter="${escapeHtml(String(hp.employer_id))}">HR-режим</button>
                      <button type="button" class="btn-hr-unlink" data-hr-unlink="${escapeHtml(String(hp.employer_id))}">Отвязать</button>
                    </div>
                  </div>
                `).join("") : ""}
              </div>
              </section>
              ${u.is_superadmin ? `
                <div class="profile-menu-item admin-btn" id="btnOpenAdminHub">
                  <span>${uiIcon("crown").outerHTML} Панель управления (Admin Hub)</span>
                  <span style="font-size: 11px; background:linear-gradient(135deg, #FFB800, #FF6584); color:#fff; padding:3px 8px; border-radius:10px; font-weight:900;">GOD MODE</span>
                </div>
              ` : ""}
            </div>
          </div>
        </div>
      `;

      accountPanel(container.querySelector('#accountSettings'));
      const options=container.querySelector('#phSettings');
      const query = options.querySelector('#phQuery');
      const empty = options.querySelector('.ph-empty');
      const normalize = text => text.toLowerCase().replace(/ё/g, 'е');
      function filterSettings() {
        const terms = normalize(query.value.trim()).split(/\s+/);
        let found = false;
        for (const panel of options.querySelectorAll('.ph-panel, #btnOpenAdminHub')) {
          const heading = panel.querySelector('.ph-group');
          const rows = heading ? panel.querySelectorAll(':scope > :not(.ph-group)') : [panel];
          let matches = false;
          for (const row of rows) {
            const label = normalize([heading?.textContent, row.textContent, row.dataset.keywords].join(' '));
            row.hidden = !terms.every(term => label.includes(term));
            if (!row.hidden) matches = true;
          }
          panel.hidden = !matches;
          if (matches) found = true;
        }
        empty.hidden = found;
      }
      query.oninput = filterSettings;
      options.querySelector('#phClear').onclick = () => {
        query.value = '';
        filterSettings();
        query.focus();
      };
      const alerts=options.querySelector('#personalAlerts');
      const body=alerts.querySelector('div');
      const alertUrl='/api/webapp/alert-center';
      let generation=0;
      alerts.ontoggle=async()=>{
        const request=++generation;
        body.replaceChildren();
        if(!alerts.open)return;
        body.textContent='Загрузка…';
        try{
          const res=await apiFetch(alertUrl);
          if(request!==generation)return;
          if(!res?.options||res._httpOk===false)throw Error();
          const labels={likes:'Лайки',matches:'Мэтчи',messages:'Сообщения',gifts:'Подарки'};
          const hours=Array.from({length:24},(_,i)=>`<option value="${i}">${String(i).padStart(2,'0')}:00</option>`).join('');
          body.innerHTML=`<label>Частота <select name="mode" style="display:block;max-width:100%;margin-top:6px">
            <option value="instant">Сразу</option><option value="daily">Каждый день в 18:00</option>
            <option value="weekly">По понедельникам в 18:00</option><option value="off">Не отправлять</option></select></label>
            ${Object.entries(labels).map(([key,title])=>`<label><input type="checkbox" name="${key}"> ${title}</label>`).join('')}
            <div>Тихие часы (МСК)<div style="margin-top:8px"><label>С <select name="start">${hours}</select></label> <label>до <select name="end">${hours}</select></label></div></div>
            <small>Одинаковое время отключает тишину. После тихих часов придёт одна сводка. Уведомления проектов настраиваются отдельно.</small>
            <button type="button" class="profile-menu-item">Сохранить</button><small role="status"></small>`;
          const fields=[...body.querySelectorAll('[name]')];
          for(const el of fields)el[el.type==='checkbox'?'checked':'value']=res.options[el.name];
          const save=body.querySelector('button'), status=body.querySelector('[role=status]');
          body.onchange=()=>{status.textContent='';};
          save.onclick=async()=>{
            const patch=Object.fromEntries(fields.map(el=>[el.name,el.type==='checkbox'?el.checked:el.name==='mode'?el.value:Number(el.value)]));
            for(const el of [...fields,save])el.disabled=true;
            status.textContent='Сохранение…';
            try{
              const saved=await apiFetch(alertUrl,{method:'POST',body:JSON.stringify(patch)});
              if(saved?.status!=='ok'||saved._httpOk===false)throw Error();
              status.textContent='Настройки сохранены';
            }catch{status.textContent='Не удалось сохранить. Попробуйте ещё раз.';}
            finally{for(const el of [...fields,save])el.disabled=false;}
          };
        }catch{if(request===generation)body.textContent='Не удалось загрузить. Закройте и откройте раздел ещё раз.';}
      };
      const wrapper=container.querySelector('.profile-view-wrapper');
      wrapper.append(options);
      const theme = options.querySelector('#appTheme');
      const size = options.querySelector('#readingSize');
      size.value = preferences.size;
      size.onchange = () => savePreference('size', size.value);
      theme.value = preferences.theme;
      theme.onchange = () => savePreference('theme', theme.value);
      options.querySelectorAll('[data-pref]').forEach(input => {
        input.onchange = () => {
          savePreference(input.dataset.pref, input.checked);
          triggerHaptic();
        };
      });
      container.querySelectorAll('[data-profile-section]').forEach(btn=>{
        btn.onclick=()=>openProfileEditModal(btn.dataset.profileSection);
      });
      const scrollParent=container.parentElement;
      let previous=0;
      const navigateProfile=(settings)=>{
        if(settings) previous=scrollParent.scrollTop;
        wrapper.classList.toggle('ph-options',settings);
        options.hidden=!settings;
        scrollParent.scrollTop=settings?0:previous;
        container.querySelector(settings?'#profileReturn':'#profileOptions').focus({preventScroll:true});
      };
      container.querySelector('#profileOptions').onclick=()=>navigateProfile(true);
      container.querySelector('#profileReturn').onclick=()=>navigateProfile(false);
      container.querySelector('#phPause').onclick=()=>showVisibility();
      options.querySelectorAll('div.profile-menu-item').forEach(el=>{
        if(el.querySelector('input,button,a'))return;
        el.tabIndex=0;el.setAttribute('role','button');
        el.onkeydown=e=>{if(e.key==='Enter'||e.key===' '){e.preventDefault();el.click();}};
      });
      container.querySelector("#completeSignupBtn")?.addEventListener("click", openSignup);
      // Setup Hero Slider gestures
      const heroWrap = document.getElementById("myProfileHeroWrap");
      if (hasRealPhotos) {
        setupHeroSlider(heroWrap, photos);

        // Hero slides tap -> open fullscreen gallery
        heroWrap?.querySelectorAll(".profile-hero-slide").forEach((slide, i) => {
          slide.addEventListener("click", () => {
            openFullscreenGallery(userPhotos.length > 0 ? userPhotos : photos, i, hasRealPhotos, () => {
              loadProfile();
            });
          });
        });
      } else {
        // When no photos: tapping anywhere on the hero placeholder opens photo upload immediately
        heroWrap?.addEventListener("click", (e) => {
          e.stopPropagation();
          triggerHaptic("light");
          document.getElementById("profilePhotoFileInput")?.click();
        });
      }

      // Circular avatar click when no photos: also triggers instant upload
      if (!hasRealPhotos) {
        document.getElementById("profileHeaderAvatarCol")?.addEventListener("click", (e) => {
          e.stopPropagation();
          triggerHaptic("light");
          document.getElementById("profilePhotoFileInput")?.click();
        });
      }

      // Gallery cells tap -> open fullscreen gallery
      container.querySelectorAll(".gallery-grid-cell").forEach((cell) => {
        cell.addEventListener("click", () => {
          const idx = parseInt(cell.dataset.galleryIndex, 10) || 0;
          openFullscreenGallery(userPhotos, idx, true, () => {
            loadProfile();
          });
        });
      });

      document.getElementById("myProfileSeeAllBtn")?.addEventListener("click", () => {
        openFullscreenGallery(userPhotos, 0, true, () => {
          loadProfile();
        });
      });

      document.getElementById("btnProfileOpenShop")?.addEventListener("click", () => {
        openShopModal("catalog");
      });

      // Delete buttons on individual gallery cells
      const handleDeleteProfilePhoto = async (idx, targetUrl) => {
        triggerHaptic("medium");
        const doDelete = async () => {
          try {
            showAppToast("Удаление фото...");
            const resp = await apiFetch("/api/webapp/profile/photos", {
              method: "DELETE",
              body: JSON.stringify({ index: idx, photo_url: targetUrl }),
            });
            if (resp && resp.status === "ok") {
              triggerHaptic("success");
              showAppToast(resp.no_public_photo ? "Фото удалено. Анкета скрыта до добавления открытого фото." : "Фото удалено");
              await loadProfile();
              const remaining = resp.photos || [];
              if (remaining.length === 0) {
                setTimeout(() => {
                  const promptText = "Все фото удалены. Загрузить новое фото сейчас?";
                  if (window.Telegram?.WebApp?.showConfirm) {
                    window.Telegram.WebApp.showConfirm(promptText, (ok) => {
                      if (ok) {
                        triggerHaptic("light");
                        document.getElementById("profilePhotoFileInput")?.click();
                      }
                    });
                  } else if (confirm(promptText)) {
                    document.getElementById("profilePhotoFileInput")?.click();
                  }
                }, 350);
              }
            } else {
              triggerHaptic("error");
              showAppToast(resp?.detail || "Ошибка при удалении фото");
            }
          } catch (err) {
            console.error("Delete photo error:", err);
            triggerHaptic("error");
            showAppToast("Не удалось удалить фото");
          }
        };

        if (window.Telegram?.WebApp?.showConfirm) {
          window.Telegram.WebApp.showConfirm("Удалить эту фотографию из профиля?", (ok) => {
            if (ok) doDelete();
          });
        } else if (confirm("Удалить эту фотографию из профиля?")) {
          doDelete();
        }
      };

      container.querySelectorAll(".gallery-cell-delete-btn").forEach((btn) => {
        btn.addEventListener("click", (e) => {
          e.stopPropagation();
          const idx = parseInt(btn.dataset.deleteIndex, 10);
          const targetUrl = userPhotos[idx];
          handleDeleteProfilePhoto(idx, targetUrl);
        });
      });

      const grid = container.querySelector(".profile-gallery-grid");
      if (grid && userPhotos.length && u.raw_photos?.length === userPhotos.length &&
          userPhotos.every((url, i) => u.raw_photos[i]?.url === url && typeof u.raw_photos[i].is_private === "boolean")) {
        const manage = document.createElement("button");
        manage.type = "button";
        manage.className = "gallery-manage";
        manage.textContent = "Порядок, обрезка и замена фото";
        manage.onclick = () => manageGallery(u.raw_photos);
        grid.after(manage);
      }

      // Primary photo switch buttons
      container.querySelectorAll(".gallery-cell-primary-btn").forEach((btn) => {
        btn.addEventListener("click", async (e) => {
          e.stopPropagation();
          const idx = parseInt(btn.dataset.primaryIndex, 10);
          const photo_url = userPhotos[idx];
          if (!photo_url) return;
          const confirm_public = Boolean(u.raw_photos?.find(p => p.url === photo_url)?.is_private);
          if (confirm_public && !await confirmPhotoPublication("Сделать скрытое фото главным? Оно станет видно всем.")) return;
          triggerHaptic("medium");
          try {
            showAppToast("Делаем фото главным...");
            const resp = await apiFetch("/api/webapp/profile/photos/set-primary", {
              method: "POST",
              body: JSON.stringify({ index: idx, photo_url, confirm_public }),
            });
            if (resp && resp.status === "ok") {
              triggerHaptic("success");
              showAppToast("Главное фото обновлено! ★");
              await loadProfile();
            } else {
              triggerHaptic("error");
              showAppToast(resp?.detail || "Ошибка при установке фото");
            }
          } catch (err) {
            console.error("Set primary photo error:", err);
            triggerHaptic("error");
            showAppToast("Не удалось установить главное фото");
          }
        });
      });

      // Academic Verification Banner button listeners
      document.getElementById("btnStartVerification")?.addEventListener("click", () => {
        triggerHaptic("medium");
        document.getElementById("studentVerificationModal")?.classList.add("active");
      });

      // Upload cells in gallery
      container.querySelectorAll(".gallery-upload-cell").forEach((cell) => {
        cell.addEventListener("click", (e) => {
          e.stopPropagation();
          triggerHaptic("light");
          document.getElementById("profilePhotoFileInput")?.click();
        });
      });

      // Header upload button
      document.getElementById("btnHeaderUploadPhoto")?.addEventListener("click", (e) => {
        e.stopPropagation();
        triggerHaptic("light");
        document.getElementById("profilePhotoFileInput")?.click();
      });

      // Setup photo file input listener (wire once)
      const fileInput = document.getElementById("profilePhotoFileInput");
      if (fileInput && !fileInput.dataset.wired) {
        fileInput.dataset.wired = "true";
        fileInput.addEventListener("click", (event) => {
          // До создания анкеты у галереи ещё нет записи, к которой можно прикрепить фото.
          if (needsStudentSignup(state.currentUser) && !state.currentUser.signup_photo_url) {
            event.preventDefault();
            openSignup();
          }
        });
        fileInput.addEventListener("change", async (e) => {
          const files = Array.from(e.target.files || []);
          e.target.value = "";
          if (!files.length || fileInput.disabled) return;
          clearPhotoRetry();
          const epoch = photoEpoch, owner = state.currentUser?.id;
          const active = () => photoEpoch === epoch && owner === state.currentUser?.id;
          let uncertain = false, remaining = [];

          // Поле выбора остаётся в DOM при перерисовке, поэтому берём актуальное число фото.
          const count = state.currentUser?.raw_photos?.length || 0;
          const slots = Math.max(0, 6 - count);
          if (!slots) {
            showAppToast("В профиле уже 6 фото");
            return;
          }
          fileInput.disabled = true;
          const galleryPlus = document.getElementById("galleryAddPhotoBtn");
          const galleryModal = document.getElementById("fullscreenGalleryModal");
          const gallerySession = currentGalleryPhotos;
          if (galleryPlus) galleryPlus.disabled = true;

          const uploadCell = document.getElementById("galleryUploadCell");
          if (uploadCell) {
            uploadCell.classList.add("loading");
            uploadCell.innerHTML = `
              <div class="gallery-upload-spinner"></div>
              <div class="gallery-upload-text">Загрузка...</div>
            `;
          }
          const placeholderOverlay = document.getElementById("profilePlaceholderOverlay");
          if (placeholderOverlay) {
            placeholderOverlay.classList.add("loading");
            placeholderOverlay.innerHTML = `
              <div class="placeholder-upload-loading">
                <div class="gallery-upload-spinner"></div>
                <div class="placeholder-loading-text">Загрузка фото...</div>
              </div>
            `;
          }
          const avatarCol = document.getElementById("profileHeaderAvatarCol");
          if (avatarCol) {
            avatarCol.classList.add("uploading-pulse");
          }
          const headerBtn = document.getElementById("btnHeaderUploadPhoto");
          if (headerBtn) {
            headerBtn.disabled = true;
            headerBtn.textContent = "Загрузка...";
          }

          triggerHaptic("light");
          showAppToast("Загрузка фото...");

          let added = 0;
          let problem = "";
          try {
            // Сохраняем порядок выбранных фотографий и обновляем профиль один раз.
            for (const file of files) {
              if (!active()) break;
              if (added >= slots) {
                problem = "В профиле максимум 6 фото";
                break;
              }
              if (!/^image\/(jpeg|jpg|png|webp)$/i.test(file.type)) {
                problem = "Поддерживаются только JPG, PNG или WebP";
                continue;
              }
              if (file.size > 10 * 1024 * 1024) {
                problem = "Максимальный размер фото — 10 МБ";
                continue;
              }
              const formData = new FormData();
              formData.append("photo", file);
              remaining = files.slice(files.indexOf(file),files.indexOf(file)+slots-added);
              if (!navigator.onLine) { problem = 'Нет сети. Фото не отправлено.'; break; }
              uncertain = true;
              const resp = await apiFetch("/api/webapp/profile/photos", {method:'POST',body:formData});
              if (resp?._httpOk && resp.status === 'ok') {
                remaining = [];
                uncertain = false;
                added++;
              } else {
                problem = resp?.detail || "Не удалось загрузить фото";
                uncertain = !(resp?.httpStatus >= 400 && resp.httpStatus < 500 && resp.httpStatus !== 408);
                if (resp?.httpStatus !== 400) break;
                remaining = [];
              }
            }
          } catch (err) {
            problem = "Ошибка соединения при загрузке фото";
          } finally {
            try {
              if (active()) await loadProfile();
              const updated = state.currentUser?.photos;
              if (added && currentGalleryIsOwn && gallerySession === currentGalleryPhotos &&
                  galleryModal?.classList.contains("active") && updated?.length) {
                openFullscreenGallery(updated, updated.length - 1, true, currentGalleryOnDelete);
              }
            } finally {
              fileInput.disabled = false;
              if (galleryPlus) galleryPlus.disabled = false;
            }
          }
          if (!active()) return;
          if (remaining.length) offerPhotoRetry(remaining,uncertain,fileInput,owner,problem);
          triggerHaptic(added === files.length ? "success" : "error");
          showAppToast(problem ? `Загружено ${added} из ${files.length}. ${problem}` : `Добавлено фото: ${added} 📸`);
        });
      }

      // Read more toggle for own profile
      const readMoreBtn = document.getElementById("myProfileReadMoreBtn");
      const aboutText = document.getElementById("myProfileAboutText");
      if (readMoreBtn && aboutText) {
        readMoreBtn.addEventListener("click", () => {
          triggerHaptic("light");
          const isClamped = aboutText.classList.contains("clamped");
          if (isClamped) {
            aboutText.classList.remove("clamped");
            readMoreBtn.textContent = "Свернуть";
          } else {
            aboutText.classList.add("clamped");
            readMoreBtn.textContent = "Читать дальше";
          }
        });
      }

      // Wire edit buttons
      const handleEdit = (e) => {
        if (e) {
          e.preventDefault();
          e.stopPropagation();
        }
        triggerHaptic("medium");
        openProfileEditModal();
      };
      document.getElementById('profileInvite')?.addEventListener('click', openInviteSheet);
      document.getElementById('campusBtn')?.addEventListener('click', openCampus);
      const partnerBtn = document.getElementById('partnerBtn');
      if (partnerBtn) window.bindPartner?.(partnerBtn, apiFetch, () => state.currentUser?.id, () => needsStudentSignup(state.currentUser) ? openSignup() : openProfileEditModal());
      document.getElementById("btnMyEditTop")?.addEventListener("click", handleEdit);
      document.getElementById("btnMyPreviewTop")?.addEventListener("click", showAudiencePreview);
      document.getElementById("btnMyEditQuick")?.addEventListener("click", handleEdit);

      // Top action buttons
      document.getElementById("btnMyPrivacyTop")?.addEventListener("click", openPrivacyModal);
      document.getElementById("btnMyFiltersTop")?.addEventListener("click", openFiltersModal);

      // Settings list event listeners
      if (u.is_superadmin) {
        document.getElementById("btnOpenAdminHub")?.addEventListener("click", openAdminHubModal);
      }
      document.getElementById("btnOpenHrLinkModal")?.addEventListener("click", () => {
        openHrLinkModal("creds");
      });
      container.querySelectorAll("[data-hr-enter]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const empId = btn.getAttribute("data-hr-enter");
          if (empId) {
            hrState.activeEmployerId = String(empId);
            try { localStorage.setItem("studmatch_hr_employer_id", String(empId)); } catch (e) {}
          }
          switchAppRole("hr");
        });
      });
      container.querySelectorAll("[data-hr-unlink]").forEach((btn) => {
        btn.addEventListener("click", () => {
          const empId = btn.getAttribute("data-hr-unlink");
          if (empId) unlinkHrCompany(Number(empId));
        });
      });
      document.getElementById("btnToggleProfileMode")?.addEventListener("click", toggleMode);
      document.getElementById("btnOpenSearchFilters")?.addEventListener("click", openFiltersModal);
      document.getElementById("btnVisibility")?.addEventListener("click", () => showVisibility());
      document.getElementById("btnOpenPrivacySettings")?.addEventListener("click", openPrivacyModal);
      guide?.mount();news?.paint();
      document.getElementById("btnOpenOnboarding")?.addEventListener("click", () => guide ? guide.open() : openOnboarding(true));

      // Notification toggle
      const notifToggle = document.getElementById("notificationToggleInput");
      const notifItem = document.getElementById("btnToggleNotifications");
      const handleNotifChange = (newState) => {
        triggerHaptic("light");
        localStorage.setItem("studmatch_notifications", newState ? "1" : "0");
        if (tg && tg.showAlert) {
          tg.showAlert(newState ? "Подсказки на этом устройстве включены" : "Подсказки на этом устройстве отключены");
        }
      };
      if (notifToggle) {
        notifToggle.addEventListener("change", (e) => handleNotifChange(e.target.checked));
      }
      if (notifItem) {
        notifItem.addEventListener("click", () => {
          if (notifToggle) {
            notifToggle.checked = !notifToggle.checked;
            handleNotifChange(notifToggle.checked);
          }
        });
      }

      document.getElementById("btnResetSwipesProfile")?.addEventListener("click", resetSwipesAndReload);

      document.getElementById("btnOpenSupport")?.addEventListener("click", () => {
        triggerHaptic("light");
        openSupportDeck();
      });

      document.getElementById("btnOpenPrivacyPolicy")?.addEventListener("click", () => {
        openLegalDocsModal();
      });

      document.getElementById('btnMiniSessions')?.addEventListener('click', loadMiniSessions);
      document.getElementById("btnLogoutProfile")?.addEventListener("click", handleLogout);
      return true;
    } catch (e) {
      console.error("Profile load error:", e);
    }
  }

  // 12. Скрытая Админ-Панель (Superadmin ID: 149620234)
  function setupAdminListeners() {
    // Табы внутри Admin Hub
    document.querySelectorAll(".admin-tab-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const tab = btn.dataset.adminTab;
        document.querySelectorAll(".admin-tab-btn").forEach((b) => b.classList.remove("active"));
        document.querySelectorAll(".admin-pane").forEach((p) => p.classList.remove("active"));
        btn.classList.add("active");

        if (tab === "stats") {
          document.getElementById("adminPaneStats")?.classList.add("active");
          loadAdminStats();
        } else if (tab === "users") {
          document.getElementById("adminPaneUsers")?.classList.add("active");
          searchAdminUsers();
        } else if (tab === "reports") {
          document.getElementById("adminPaneReports")?.classList.add("active");
          loadAdminReports();
        } else if (tab === "support") {
          document.getElementById("adminPaneSupport")?.classList.add("active");
          loadAdminSupportTickets();
        }
      });
    });

    document.getElementById("adminRefreshStatsBtn")?.addEventListener("click", loadAdminStats);

    // Поиск пользователей
    document.getElementById("adminUserSearchBtn")?.addEventListener("click", searchAdminUsers);
    document.getElementById("adminUserSearchInput")?.addEventListener("keydown", (e) => {
      if (e.key === "Enter") searchAdminUsers();
    });

    adminHubModal?.addEventListener("click", (e) => {
      if (e.target === adminHubModal) adminHubModal.classList.remove("active");
    });
  }

  function openAdminHubModal() {
    triggerHaptic("heavy");
    adminHubModal.classList.add("active");
    loadAdminStats();
  }

  async function loadAdminStats() {
    try {
      const data = await apiFetch("/api/webapp/admin/stats");
      if (data && data.stats) {
        document.getElementById("statTotalUsers").textContent = data.stats.total_users;
        document.getElementById("statActive24h").textContent = data.stats.active_24h;
        document.getElementById("statTotalMatches").textContent = data.stats.total_matches;
        document.getElementById("statTotalSwipes").textContent = data.stats.total_swipes;
      }
    } catch (e) {
      console.error("Admin stats error:", e);
    }
  }

  async function searchAdminUsers() {
    const input = document.getElementById("adminUserSearchInput");
    const container = document.getElementById("adminUserSearchResults");
    if (!container) return;
    const q = input ? input.value.trim() : "";

    triggerHaptic("light");
    container.innerHTML = '<div style="text-align:center;padding:20px;color:var(--text-muted);">Загрузка списка студентов...</div>';

    try {
      const data = await apiFetch(`/api/webapp/admin/users/search?q=${encodeURIComponent(q)}`);
      if (!data || !data.users || data.users.length === 0) {
        container.innerHTML = '<div style="text-align:center;padding:20px;color:var(--text-muted);">Пользователи не найдены</div>';
        return;
      }

      container.innerHTML = data.users
        .map((u) => {
          const statusBadges = `
            ${u.is_banned ? '<span style="color:#E84118;font-weight:bold;">[ЗАБАНЕН]</span> ' : ''}
            ${u.is_premium ? uiIcon("premium").outerHTML : ''}
            ${u.is_verified ? uiIcon("verified").outerHTML : ''}
          `;

          return `
            <div class="admin-user-card" data-user-id="${u.id}">
              <div class="admin-user-header">
                <span class="admin-user-title">${escapeHtml(u.name)} (ID: ${u.id})</span>
                <span>${statusBadges}</span>
              </div>
              <div class="admin-user-sub">
                @${u.username || "нет_юзернейма"} • ${u.university || "ВУЗ не указан"}
              </div>
              <div class="admin-user-sub" style="margin-top:4px;">
                ${uiIcon("star").outerHTML} Звёзды: ${u.superlike_balance} • Рег: ${u.created_at}
              </div>
              <div class="admin-user-actions">
                <button class="admin-action-chip ${u.is_banned ? '' : 'danger'}" onclick="window.adminUserAction(${u.id}, 'toggle_ban')">
                  ${symbolHTML(u.is_banned ? '🟢 Разбанить' : '🚫 Забанить')}
                </button>
                <button class="admin-action-chip" style="${u.is_premium ? 'background:#ff7675;color:#fff;' : 'background:linear-gradient(135deg, #FFD700, #FFA500);color:#fff;'}" onclick="window.adminUserAction(${u.id}, 'grant_premium')">
                  ${symbolHTML(u.is_premium ? '💎 Снять Премиум' : '👑 Дать Премиум')}
                </button>
                <button class="admin-action-chip" onclick="window.adminUserAction(${u.id}, 'grant_verified')">
                  ${symbolHTML(u.is_verified ? 'Снять ВУЗ' : '🎓 Верифицировать')}
                </button>
                <button class="admin-action-chip" onclick="window.adminUserAction(${u.id}, 'add_superlikes')">
                  ${uiIcon("star").outerHTML} +10 звёзд
                </button>
              </div>
            </div>
          `;
        })
        .join("");
    } catch (e) {
      container.innerHTML = '<div style="text-align:center;padding:20px;color:red;">Ошибка поиска</div>';
    }
  }

  window.adminUserAction = async function (userId, action) {
    if (!userId) {
      console.error("Invalid userId for admin action:", userId);
      return;
    }
    triggerHaptic("medium");
    try {
      const res = await apiFetch(`/api/webapp/admin/users/${userId}/action`, {
        method: "POST",
        body: JSON.stringify({ action: action }),
      });
      if (res && res.message) {
        if (tg && tg.showAlert) tg.showAlert(res.message);
        searchAdminUsers();
        await loadStories();
      }
      return res;
    } catch (e) {
      console.error("Admin user action error:", e);
    }
  };

  async function loadAdminReports() {
    const container = document.getElementById("adminReportsList");
    if (!container) return;
    container.innerHTML = '<div style="text-align:center;padding:20px;color:var(--text-muted);">Загрузка жалоб...</div>';

    try {
      const data = await apiFetch("/api/webapp/admin/reports");
      if (!data || !data.reports || data.reports.length === 0) {
        container.innerHTML = '<div style="text-align:center;padding:30px;color:var(--text-muted);"><img class="sm-icon sm-symbol" src="/static/webapp/icons/party.svg" alt="" /> Нет активных жалоб</div>';
        return;
      }

      container.innerHTML = data.reports
        .map((r) => `
          <div class="admin-report-card">
            <div class="admin-report-header">${uiIcon("flag").outerHTML} Жалоба от ${escapeHtml(r.reporter_name)} (ID ${r.reporter_id})</div>
            <div class="admin-report-text">
              <b>На кого:</b> ${escapeHtml(r.reported_name)} (ID ${r.reported_id})<br/>
              <b>Причина:</b> ${escapeHtml(r.reason)}<br/>
              <span style="font-size:11px;color:var(--text-muted);">${r.created_at}</span>
            </div>
            <div style="display:flex;gap:8px;">
              <button class="btn-primary" style="background:#E84118;padding:8px 12px;font-size:12px;" onclick="window.resolveReport('${r.id}', 'ban_reported')">
                ${uiIcon("ban").outerHTML} Забанить нарушителя
              </button>
              <button class="btn-secondary" style="padding:8px 12px;font-size:12px;" onclick="window.resolveReport('${r.id}', 'dismiss')">
                ${uiIcon("ok").outerHTML} Отклонить
              </button>
            </div>
          </div>
        `)
        .join("");
    } catch (e) {
      container.innerHTML = '<div style="text-align:center;padding:20px;color:red;">Ошибка загрузки</div>';
    }
  }

  window.resolveReport = async function (reportId, action) {
    triggerHaptic("heavy");
    try {
      await apiFetch(`/api/webapp/admin/reports/${reportId}/resolve`, {
        method: "POST",
        body: JSON.stringify({ action: action }),
      });
      loadAdminReports();
    } catch (e) {
      console.error("Resolve report error:", e);
    }
  };

  function escapeHtml(str) {
    if (!str) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  // ─── 13. Support Deck Controller ───────────────────────────
  let selectedSupportCategory = "bug";
  let selectedSupportFile = null;

  function collectDeviceDiagnostics() {
    let plat = "web";
    if (tg?.platform) {
      plat = tg.platform;
    } else {
      const ua = navigator.userAgent.toLowerCase();
      if (/iphone|ipad|ipod/.test(ua)) plat = "ios";
      else if (/android/.test(ua)) plat = "android";
      else if (/macintosh|mac os x/.test(ua)) plat = "macos";
      else if (/windows/.test(ua)) plat = "windows";
    }

    return {
      platform: plat,
      tg_version: tg?.version || "unknown",
      tg_color_scheme: tg?.colorScheme || (window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches ? "dark" : "light"),
      user_agent: navigator.userAgent || "",
      screen_width: window.screen?.width || window.innerWidth,
      screen_height: window.screen?.height || window.innerHeight,
      viewport_height: window.innerHeight,
      device_pixel_ratio: window.devicePixelRatio || 1,
      language: navigator.language || "ru",
      active_tab: state.activeTab || "profile",
      client_time: new Date().toISOString()
    };
  }

  function updateTelemetryDisplay() {
    const diag = collectDeviceDiagnostics();
    const content = document.getElementById("supportTelemetryContent");
    if (content) {
      content.innerHTML = `
        <div><b>Платформа:</b> ${escapeHtml(diag.platform.toUpperCase())}</div>
        <div><b>Разрешение:</b> ${diag.screen_width}×${diag.screen_height} (viewport: ${diag.viewport_height}px)</div>
        <div><b>Версия Telegram:</b> ${escapeHtml(diag.tg_version)} (${escapeHtml(diag.tg_color_scheme)})</div>
        <div><b>Вкладка:</b> ${escapeHtml(diag.active_tab)}</div>
        <div style="margin-top:4px;word-break:break-all;color:var(--text-muted);font-size:10px;">${escapeHtml(diag.user_agent)}</div>
      `;
    }
  }

  function openSupportDeck() {
    triggerHaptic("light");
    const modal = document.getElementById("supportDeckModal");
    if (!modal) return;
    modal.classList.add("active");
    updateTelemetryDisplay();
    loadSupportHistory();
  }

  function closeSupportDeck() {
    triggerHaptic("light");
    const modal = document.getElementById("supportDeckModal");
    if (modal) modal.classList.remove("active");
  }

  async function loadSupportHistory() {
    const list = document.getElementById("supportHistoryList");
    const empty = document.getElementById("supportHistoryEmpty");
    const loading = document.getElementById("supportHistoryLoading");
    const countBadge = document.getElementById("supportHistoryCount");

    if (!list) return;
    if (loading) loading.style.display = "flex";
    if (empty) empty.style.display = "none";
    list.innerHTML = "";

    try {
      const data = await apiFetch("/api/webapp/support/tickets");
      if (loading) loading.style.display = "none";

      if (!data || !data.tickets || data.tickets.length === 0) {
        if (empty) empty.style.display = "block";
        if (countBadge) countBadge.style.display = "none";
        return;
      }

      if (countBadge) {
        countBadge.textContent = data.tickets.length;
        countBadge.style.display = "inline-block";
      }

      const catEmojis = {
        bug: "🐛 Ошибка",
        feature: "💡 Идея",
        question: "❓ Вопрос",
        account: "👤 Профиль",
        other: "💬 Другое"
      };

      const statusLabels = {
        open: { text: "🟡 Ожидает ответа", cls: "open" },
        in_progress: { text: "🔵 В работе", cls: "in_progress" },
        resolved: { text: "🟢 Решено", cls: "resolved" },
        closed: { text: "⚫ Закрыто", cls: "closed" }
      };

      list.innerHTML = data.tickets.map(t => {
        const st = statusLabels[t.status] || { text: String(t.status || "open"), cls: "open" };
        const cat = catEmojis[t.category] || String(t.category || "other");
        const safeShot = safeUrl(t.screenshot_url, true);
        const screenshotHtml = safeShot
          ? `<div style="margin-top:6px;"><a href="${escapeHtml(safeShot)}" target="_blank" rel="noopener noreferrer" style="font-size:12px;color:var(--primary);text-decoration:none;">${uiIcon("attach").outerHTML} Прикрепленный скриншот</a></div>`
          : "";
        const replyHtml = t.admin_reply
          ? `<div class="support-ticket-reply-box">
              <div class="support-ticket-reply-title"><img class="sm-icon" src="/static/webapp/icons/chat.svg" alt="" /> Ответ службы заботы (${escapeHtml(t.resolved_at || 'недавно')}):</div>
              <div class="support-ticket-reply-text">${escapeHtml(t.admin_reply)}</div>
             </div>`
          : "";

        return `
          <div class="support-ticket-item">
            <div class="support-ticket-item-header">
              <span class="support-ticket-cat-badge">${symbolHTML(cat)}</span>
              <span class="support-ticket-status-pill ${escapeHtml(st.cls)}">${symbolHTML(st.text)}</span>
            </div>
            <div class="support-ticket-message">${escapeHtml(t.message)}</div>
            ${screenshotHtml}
            ${replyHtml}
            <div style="font-size:10.5px;color:var(--text-muted);margin-top:6px;">${uiIcon("time").outerHTML} ${escapeHtml(t.created_at || "")}</div>
          </div>
        `;
      }).join("");

    } catch (e) {
      if (loading) loading.style.display = "none";
      if (list) list.innerHTML = '<div style="text-align:center;padding:20px;color:red;">Не удалось загрузить историю</div>';
    }
  }

  async function submitSupportTicket() {
    const textEl = document.getElementById("supportMessageText");
    const submitBtn = document.getElementById("supportSubmitBtn");
    if (!textEl || !submitBtn) return;

    const text = textEl.value.trim();
    if (text.length < 5) {
      triggerHaptic("error");
      if (tg && tg.showAlert) {
        tg.showAlert("Пожалуйста, опишите проблему подробнее (минимум 5 символов).");
      } else {
        alert("Пожалуйста, опишите проблему подробнее (минимум 5 символов).");
      }
      textEl.focus();
      return;
    }

    submitBtn.disabled = true;
    submitBtn.innerHTML = '<span><img class="sm-icon sm-symbol" src="/static/webapp/icons/wait.svg" alt="" /> Отправка...</span>';
    triggerHaptic("medium");

    try {
      const formData = new FormData();
      formData.append("category", selectedSupportCategory);
      formData.append("message", text);
      formData.append("device_info", JSON.stringify(collectDeviceDiagnostics()));
      if (selectedSupportFile) {
        formData.append("screenshot", selectedSupportFile);
      }

      const res = await apiFetch("/api/webapp/support/tickets", {
        method: "POST",
        body: formData,
      });
      if (!res || res.status === "error" || res._httpOk === false) {
        throw new Error(res?.detail || res?.message || "Ошибка отправки обращения");
      }

      triggerHaptic("success");
      const successMsg = "Спасибо! Ваше обращение принято в службу заботы. Ответ поступит вам в Telegram и отобразится во вкладке «Мои обращения». ❤️";
      if (tg && tg.showAlert) {
        tg.showAlert(successMsg);
      } else {
        alert(successMsg);
      }

      // Reset form
      textEl.value = "";
      const charCounter = document.getElementById("supportCharCount");
      if (charCounter) charCounter.textContent = "0";
      selectedSupportFile = null;
      const preview = document.getElementById("supportScreenshotPreview");
      const fileInput = document.getElementById("supportScreenshotInput");
      if (preview) preview.style.display = "none";
      if (fileInput) fileInput.value = "";

      // Switch to history tab
      document.querySelectorAll(".support-tab-btn").forEach(b => b.classList.remove("active"));
      document.querySelectorAll(".support-pane").forEach(p => p.classList.remove("active"));
      const historyTabBtn = document.querySelector('.support-tab-btn[data-support-tab="history"]');
      const historyPane = document.getElementById("supportPaneHistory");
      if (historyTabBtn) historyTabBtn.classList.add("active");
      if (historyPane) historyPane.classList.add("active");
      loadSupportHistory();

    } catch (e) {
      triggerHaptic("error");
      const err = e.message || "Ошибка отправки обращения. Попробуйте еще раз.";
      if (tg && tg.showAlert) tg.showAlert(err);
      else alert(err);
    } finally {
      submitBtn.disabled = false;
      submitBtn.innerHTML = '<span><img class="sm-icon" src="/static/webapp/icons/projects.svg" alt="" /> Отправить в службу заботы</span>';
    }
  }

  function setupSupportListeners() {
    // Support Deck open / close
    document.getElementById("supportDeckCloseBtn")?.addEventListener("click", closeSupportDeck);
    const modal = document.getElementById("supportDeckModal");
    modal?.addEventListener("click", (e) => {
      if (e.target === modal) closeSupportDeck();
    });

    // Support tabs
    document.querySelectorAll(".support-tab-btn").forEach(btn => {
      btn.addEventListener("click", () => {
        triggerHaptic("light");
        const tab = btn.dataset.supportTab;
        document.querySelectorAll(".support-tab-btn").forEach(b => b.classList.remove("active"));
        document.querySelectorAll(".support-pane").forEach(p => p.classList.remove("active"));
        btn.classList.add("active");

        if (tab === "new") {
          document.getElementById("supportPaneNew")?.classList.add("active");
        } else if (tab === "history") {
          document.getElementById("supportPaneHistory")?.classList.add("active");
          loadSupportHistory();
        }
      });
    });

    // Category chips
    document.querySelectorAll(".support-cat-chip").forEach(chip => {
      chip.addEventListener("click", () => {
        triggerHaptic("light");
        document.querySelectorAll(".support-cat-chip").forEach(c => c.classList.remove("active"));
        chip.classList.add("active");
        selectedSupportCategory = chip.dataset.category || "other";
      });
    });

    // Char counter
    const textarea = document.getElementById("supportMessageText");
    const counter = document.getElementById("supportCharCount");
    if (textarea && counter) {
      textarea.addEventListener("input", () => {
        counter.textContent = textarea.value.length;
      });
    }

    // Screenshot file handling
    const fileInput = document.getElementById("supportScreenshotInput");
    const preview = document.getElementById("supportScreenshotPreview");
    const previewImg = document.getElementById("supportScreenshotImg");
    const removeBtn = document.getElementById("supportScreenshotRemoveBtn");

    fileInput?.addEventListener("change", (e) => {
      const file = e.target.files?.[0];
      if (file) {
        if (file.size > 10 * 1024 * 1024) {
          alert("Размер файла не должен превышать 10 МБ");
          fileInput.value = "";
          return;
        }
        selectedSupportFile = file;
        const reader = new FileReader();
        reader.onload = (re) => {
          if (previewImg) previewImg.src = re.target.result;
          if (preview) preview.style.display = "inline-block";
        };
        reader.readAsDataURL(file);
        triggerHaptic("light");
      }
    });

    removeBtn?.addEventListener("click", () => {
      selectedSupportFile = null;
      if (fileInput) fileInput.value = "";
      if (preview) preview.style.display = "none";
      if (previewImg) previewImg.src = "";
      triggerHaptic("light");
    });

    // Telemetry details accordion toggle
    const telemToggle = document.getElementById("supportTelemetryToggle");
    const telemDetails = document.getElementById("supportTelemetryDetails");
    const telemArrow = document.getElementById("supportTelemetryArrow");
    telemToggle?.addEventListener("click", () => {
      if (telemDetails) {
        const isHidden = telemDetails.style.display === "none";
        telemDetails.style.display = isHidden ? "block" : "none";
        if (telemArrow) setSymbolLabel(telemArrow, isHidden ? "▴" : "▾");
      }
    });

    // Submit button
    document.getElementById("supportSubmitBtn")?.addEventListener("click", submitSupportTicket);

    // Empty state "Написать обращение" button
    document.getElementById("supportHistoryCreateBtn")?.addEventListener("click", () => {
      document.querySelector('.support-tab-btn[data-support-tab="new"]')?.click();
    });
  }

  // Superadmin Hub: Support tab loader
  async function loadAdminSupportTickets() {
    const container = document.getElementById("adminSupportList");
    if (!container) return;
    container.innerHTML = '<div style="text-align:center;padding:20px;color:var(--text-muted);">Загрузка обращений...</div>';

    try {
      const data = await apiFetch("/api/webapp/admin/support/tickets");
      if (!data || !data.tickets || data.tickets.length === 0) {
        container.innerHTML = '<div style="text-align:center;padding:30px;color:var(--text-muted);"><img class="sm-icon sm-symbol" src="/static/webapp/icons/party.svg" alt="" /> Нет обращений в поддержку</div>';
        return;
      }

      const catNames = {
        bug: "🐛 Ошибка",
        feature: "💡 Идея",
        question: "❓ Вопрос",
        account: "👤 Профиль",
        other: "💬 Другое"
      };

      container.innerHTML = data.tickets.map(t => {
        const cat = catNames[t.category] || String(t.category || "other");
        const userTitle = t.user_username ? `@${t.user_username}` : `ID ${t.user_id}`;
        const devSnippet = t.device_info ? (t.device_info.length > 50 ? t.device_info.slice(0, 50) + '...' : t.device_info) : 'Девайс не указан';
        const safeShot = safeUrl(t.screenshot_url, true);
        const replyInfo = t.admin_reply
          ? `<div style="font-size:12px;color:#059669;margin-bottom:8px;background:rgba(16,185,129,0.1);padding:6px 10px;border-radius:8px;"><b>Ответ:</b> ${escapeHtml(t.admin_reply)}</div>`
          : "";

        return `
          <div class="admin-support-card">
            <div class="admin-support-header">
              <span>#${escapeHtml(String(t.id || '').slice(0, 8))} · ${symbolHTML(cat)}</span>
              <span class="badge ${t.status === 'open' ? 'badge-warning' : 'badge-success'}">${escapeHtml(String(t.status || ''))}</span>
            </div>
            <div style="font-size:13px;font-weight:700;margin-bottom:4px;">
              ${escapeHtml(t.user_name)} <span style="font-weight:400;color:var(--text-muted);">(${escapeHtml(userTitle)})</span>
            </div>
            <div class="admin-support-text">${escapeHtml(t.message)}</div>
            ${safeShot ? `<div style="margin-bottom:8px;"><a href="${escapeHtml(safeShot)}" target="_blank" rel="noopener noreferrer" style="font-size:12px;color:var(--primary);">${uiIcon("attach").outerHTML} Скриншот</a></div>` : ''}
            ${replyInfo}
            <div class="admin-support-meta">
              <span>${uiIcon("time").outerHTML} ${escapeHtml(t.created_at || "")}</span>
              <span>${uiIcon("phone").outerHTML} ${escapeHtml(devSnippet)}</span>
            </div>
            <div style="display:flex;gap:8px;margin-top:6px;">
              <button type="button" class="btn-primary btn-admin-reply-ticket" style="padding:6px 12px;font-size:12px;" data-ticket-id="${escapeHtml(String(t.id || ''))}" data-user-name="${escapeHtml(t.user_name || '')}">
                ${uiIcon("chat").outerHTML} Ответить в TG
              </button>
            </div>
          </div>
        `;
      }).join("");

      container.querySelectorAll(".btn-admin-reply-ticket").forEach((btn) => {
        btn.addEventListener("click", () => {
          window.replyAdminSupportTicket(btn.dataset.ticketId, btn.dataset.userName);
        });
      });

    } catch (e) {
      container.innerHTML = '<div style="text-align:center;padding:20px;color:red;">Ошибка загрузки обращений</div>';
    }
  }

  window.replyAdminSupportTicket = async function(ticketId, userName) {
    const replyText = prompt(`Ответ для ${userName} (сообщение придет в Telegram):`);
    if (!replyText || !replyText.trim()) return;

    triggerHaptic("medium");
    try {
      await apiFetch(`/api/webapp/admin/support/tickets/${ticketId}/reply`, {
        method: "POST",
        body: JSON.stringify({ reply: replyText.trim(), status: "resolved" })
      });
      triggerHaptic("success");
      loadAdminSupportTickets();
    } catch (e) {
      alert("Ошибка отправки ответа: " + e.message);
    }
  };

  // ─── Onboarding Flow Controller (Figma Design System) ──────
  let currentOnboardingSlide = 0;
  const totalOnboardingSlides = 3;
  const onboardingScreen = document.getElementById("onboardingScreen");
  const onboardingNextBtn = document.getElementById("onboardingNextBtn");
  const onboardingSkipBtn = document.getElementById("onboardingSkipBtn");
  const onboardingCloseBtn = document.getElementById("onboardingCloseBtn");

  function needsStudentSignup(user) {
    return user?.is_complete === false && !user.hr_profiles?.length;
  }

  const signupDialog = document.getElementById("signupDialog");
  const signupForm = document.getElementById("signupForm");
  const signupUniversity = createUniversityPicker("signupUniversity");
  const signup = {
    basics: document.getElementById("signupBasics"), finish: document.getElementById("signupFinish"),
    name: document.getElementById("signupName"), age: document.getElementById("signupAge"),
    year: document.getElementById("signupYear"), major: document.getElementById("signupMajor"),
    preference: document.getElementById("signupPreference"), consent: document.getElementById("signupConsent"),
    photo: document.getElementById("signupPhoto"), preview: document.getElementById("signupPreview"),
    error: document.getElementById("signupError"), submit: document.getElementById("signupSubmit"),
    back: document.getElementById("signupBack"), close: document.getElementById("signupClose"),
    userId: null, savedPhoto: "", previewUrl: "", busy: false,
  };

  function updateSignupVisibility() {
    const hidden = signup.preference.value === "private";
    document.getElementById("signupVisibility").textContent = hidden
      ? "Анкета будет скрыта из поиска. Включить показ можно позже."
      : "После сохранения другие студенты увидят анкету и фото в поиске.";
    signup.submit.textContent = hidden ? "Сохранить без показа в поиске" : "Сохранить и показать в поиске";
  }

  function signupPage(final) {
    signup.error.textContent = "";
    signup.basics.hidden = final;
    signup.finish.hidden = !final;
    signup.back.hidden = !final;
    signupForm.classList.toggle("final", final);
    document.getElementById("signupStep").textContent = final ? "Шаг 2 из 2" : "Шаг 1 из 2";
    const title = document.getElementById("signupTitle");
    title.textContent = final ? "Фото и видимость" : "Давай знакомиться";
    if (final) {
      document.getElementById("signupSummary").textContent = [
        `${signup.name.value.trim()}, ${signup.age.value}`, signupUniversity.label,
        `${signup.year.value} курс`, signup.major.value.trim(),
      ].filter(Boolean).join(" · ");
      updateSignupVisibility();
    } else {
      signup.submit.textContent = "Далее →";
    }
    signupDialog.scrollTop = 0;
    title.focus({ preventScroll: true });
  }

  function clearSignupPreview() {
    if (signup.previewUrl) URL.revokeObjectURL(signup.previewUrl);
    signup.previewUrl = "";
    signup.preview.hidden = true;
    signup.preview.removeAttribute("src");
  }

  function showSignupPhoto(url) {
    document.getElementById("signupPhotoLabel").textContent = url ? "Заменить фото" : "Добавить фото";
    if (url) {
      signup.preview.src = url;
      signup.preview.hidden = false;
    }
  }

  function closeSignup() {
    if (!signupDialog?.open) return;
    signupDialog.close();
    signupUniversity.stopSearch();
    clearSignupPreview();
    signupForm.reset();
    signup.userId = null;
    if (tg?.BackButton) {
      tg.BackButton.offClick(signupGoBack);
      tg.BackButton.hide();
    }
  }

  function signupGoBack() {
    if (signup.busy) return;
    if (signup.finish.hidden) closeSignup();
    else signupPage(false);
  }

  function openSignup() {
    const u = state.currentUser;
    if (!needsStudentSignup(u) || signup.busy || signupDialog.open) return;
    signupForm.reset();
    signup.userId = u.id;
    signup.savedPhoto = u.signup_photo_url || "";
    signup.name.value = u.name && u.name !== "Студент" ? u.name : (tg?.initDataUnsafe?.user?.first_name || "");
    signup.age.value = u.age || "";
    signup.year.value = u.year || "";
    signup.major.value = u.major || "";
    signupUniversity.load(u);
    showSignupPhoto(signup.savedPhoto);
    signupDialog.showModal();
    window.formDrafts?.open('signup', signup.basics, () => state.currentUser?.id);
    void news?.track('signup_start');
    signupPage(false);
    if (tg?.BackButton) {
      tg.BackButton.show();
      tg.BackButton.onClick(signupGoBack);
    }
  }

  function signupError(text) {
    signup.error.textContent = text;
    signup.error.scrollIntoView({ block: "nearest" });
    triggerHaptic("error");
  }

  signup.photo.addEventListener("change", () => {
    clearSignupPreview();
    signup.error.textContent = "";
    const file = signup.photo.files[0];
    if (file && (!file.size || file.size > 10 * 1024 * 1024 || !["image/jpeg", "image/png", "image/webp"].includes(file.type))) {
      signup.photo.value = "";
      signupError("Выбери фото JPG, PNG или WebP до 10 МБ.");
    } else if (file) {
      signup.previewUrl = URL.createObjectURL(file);
    }
    showSignupPhoto(signup.previewUrl || signup.savedPhoto);
  });
  signup.preference.addEventListener("change", updateSignupVisibility);
  signup.close.addEventListener("click", closeSignup);
  signup.back.addEventListener("click", signupGoBack);
  signupDialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    signupGoBack();
  });

  signupForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (signup.busy || !signupDialog.open) return;
    if (signup.finish.hidden) {
      if (signup.name.value.trim().length < 2 || signup.name.value.trim() === "Студент") return signupError("Укажи своё имя, минимум два символа.");
      if (!signup.age.validity.valid) return signupError("Укажи возраст от 18 до 60 лет.");
      if (!signup.year.value) return signupError("Выбери курс.");
      if (signup.major.value.trim().length < 2) return signupError("Укажи факультет или направление.");
      if (!signupUniversity.validate()) return;
      signupPage(true);
      return;
    }
    const file = signup.photo.files[0];
    if (!file && !signup.savedPhoto) return signupError("Добавь одно фото для анкеты.");
    if (!signup.consent.checked) return signupError("Подтверди совершеннолетие и согласие на обработку данных.");
    const uid = signup.userId;
    if (uid !== state.currentUser?.id) return closeSignup();
    const data = new FormData(signupForm);
    if (signupUniversity.changed) {
      if (signupUniversity.id) data.set("university_id", signupUniversity.id);
      else data.set("clear_university", "true");
    }
    if (file) data.set("photo", file);
    signup.busy = true;
    signup.error.textContent = "";
    signup.submit.disabled = signup.close.disabled = signup.back.disabled = signup.finish.disabled = true;
    signup.submit.textContent = "Сохраняем…";
    try {
      const result = await apiFetch("/api/webapp/signup", { method: "POST", body: data, skipAuthRetry: true });
      if (uid !== state.currentUser?.id || uid !== signup.userId) return;
      if (result?.httpStatus === 409) {
        window.formDrafts?.onSuccess('signup')?.();
        closeSignup();
        switchTab("profile", true);
        showAppToast("Анкета уже заполнена. Обновляем профиль.");
        return;
      }
      if (!result?._httpOk || result.status !== "ok" || result.is_complete !== true) {
        signupError(typeof result?.detail === "string" ? result.detail : "Не удалось подтвердить сохранение анкеты. Проверь данные и повтори.");
        return;
      }
      window.formDrafts?.onSuccess('signup')?.();
      state.currentUser.is_complete = true;
      closeSignup();
      switchTab("profile", true);
      void academy?.registered();
      triggerHaptic("success");
      showAppToast(result.is_visible ? "Анкета сохранена и видна в поиске" : "Анкета сохранена и скрыта из поиска");
    } catch (error) {
      if (uid === signup.userId) signupError('Не удалось подтвердить сохранение. Фото осталось в форме. Проверь профиль перед повтором.');
    } finally {
      signup.busy = false;
      signup.submit.disabled = signup.close.disabled = signup.back.disabled = signup.finish.disabled = false;
      updateSignupVisibility();
    }
  });

  function setOnboardingSlide(idx) {
    currentOnboardingSlide = Math.max(0, Math.min(idx, totalOnboardingSlides - 1));
    const slides = document.querySelectorAll(".onboarding-slide");
    const dots = document.querySelectorAll(".onboarding-dot");
    slides.forEach((s, i) => {
      s.classList.toggle("active", i === currentOnboardingSlide);
    });
    dots.forEach((d, i) => {
      d.classList.toggle("active", i === currentOnboardingSlide);
    });
    const last = currentOnboardingSlide === totalOnboardingSlides - 1;
    const signup = needsStudentSignup(state.currentUser);
    if (onboardingNextBtn) {
      const finish = state.currentUser?.is_complete ? "Открыть профиль" : "Перейти в приложение";
      onboardingNextBtn.textContent = last ? (signup ? "Заполнить анкету" : finish) : "Далее →";
    }
    if (onboardingCloseBtn) {
      onboardingCloseBtn.textContent = signup && !last ? "Сразу к анкете →" : "Перейти в приложение";
      onboardingCloseBtn.hidden = last && !signup && !state.currentUser?.is_complete;
    }
  }

  const profileTitle = document.getElementById("onboardingProfileTitle");
  const profileDesc = document.getElementById("onboardingProfileDesc");
  const defaultProfileTitle = profileTitle?.textContent;
  const defaultProfileDesc = profileDesc?.textContent;

  const academy = window.academyFlow && window.academyIntro && window.academyTour ? window.academyFlow({
    root:onboardingScreen, user:()=>state.currentUser, api:apiFetch, signup:openSignup,
    welcome:()=>news?.track('welcome'),
    explore:()=>switchTab('explore'), toast:showAppToast,
    balance:value=>{state.currentUser.credits_balance=value;updateHeaderUser();},
    goal:mode=>{
      if(['dating','career','projects'].includes(mode) && state.currentUser?.mode!==mode) setMode(mode);
    },
    blocked:()=>state.activeTab!=='explore'||signupDialog.open||!!document.querySelector('dialog[open]')||
      !!tg?.initDataUnsafe?.start_param||!!new URLSearchParams(tg?.initData||'').get('start_param')||
      /(?:[?&#]|^)(?:chat|startapp|tgWebAppStartParam)=/.test(location.search+location.hash)
  }) : null;

  const news=window.createAcademyNews?.({user:()=>state.currentUser,api:apiFetch});
  const guide=window.createAcademyCenter?.({user:()=>state.currentUser,api:apiFetch,onNews:news?.open,
    learn:()=>openOnboarding(true),toast:showAppToast,
    balance:amount=>{state.currentUser.credits_balance=amount;updateHeaderUser();}});
  document.addEventListener('click',event=>{
    const trigger=event.target.closest?.('[id]');
    const key={profileOptions:'notifications',btnMyFiltersTop:'filters',btnMyPrivacyTop:'privacy',
      btnOpenPrivacySettings:'privacy',btnVisibility:'privacy',btnOpenSearchFilters:'filters',
      headerStreakBtn:'streak',openRatingInfoBtn:'rating',walletOpen:'wallet',btnOpenFortuneWheel:'wheel',
      chatSendGiftBtn:'gifts',projectAlerts:'notifications',profileVerificationBanner:'verify',
      btnStartVerification:'verify',btnCareerSubnavVacancies:'vacancies',walletPaid:'stars',
      btnProjectsSubnavFeed:'projects',btnCareerSubnavNetworking:'career',
      openFiltersBtn:'filters',shopPlus:'premium',likesPremiumBanner:'premium'}[trigger?.id];
    if(key)guide?.hint(key);
  });
  function openOnboarding(force = false) {
    if(!force)void news?.track('launch');
    if (academy) return academy.open(force);
    if (!onboardingScreen) return;
    if (!force && localStorage.getItem("studmatch_onboarded") === "1") {
      return;
    }
    const signup = needsStudentSignup(state.currentUser);
    if (profileTitle) profileTitle.textContent = signup ? "Одна анкета для старта" : defaultProfileTitle;
    if (profileDesc) profileDesc.textContent = signup
      ? "Два шага прямо здесь. Хватит одного фото. Интересы добавишь позже, а анкету можно скрыть из поиска."
      : defaultProfileDesc;
    setOnboardingSlide(0);
    onboardingScreen.classList.add("active");
    triggerHaptic("light");
  }

  function closeOnboarding() {
    if (!onboardingScreen) return;
    localStorage.setItem("studmatch_onboarded", "1");
    triggerHaptic("success");
    onboardingScreen.classList.remove("active");
  }

  onboardingNextBtn?.addEventListener("click", () => {
    triggerHaptic("light");
    if (currentOnboardingSlide < totalOnboardingSlides - 1) {
      setOnboardingSlide(currentOnboardingSlide + 1);
      return;
    }
    closeOnboarding();
    if (needsStudentSignup(state.currentUser)) openSignup();
    else if (state.currentUser?.is_complete) switchTab("profile");
  });

  onboardingSkipBtn?.addEventListener("click", () => {
    closeOnboarding();
  });

  onboardingCloseBtn?.addEventListener("click", () => {
    closeOnboarding();
    if (currentOnboardingSlide < totalOnboardingSlides - 1 && needsStudentSignup(state.currentUser)) {
      openSignup();
    }
  });

  // Touch swipe gestures for onboarding
  let touchStartX = 0;
  let touchEndX = 0;
  onboardingScreen?.addEventListener("touchstart", (e) => {
    if (e.changedTouches && e.changedTouches.length > 0) {
      touchStartX = e.changedTouches[0].screenX;
    }
  }, { passive: true });
  onboardingScreen?.addEventListener("touchend", (e) => {
    if (academy) return;
    if (e.changedTouches && e.changedTouches.length > 0) {
      touchEndX = e.changedTouches[0].screenX;
      const diffX = touchEndX - touchStartX;
      if (diffX < -50 && currentOnboardingSlide < totalOnboardingSlides - 1) {
        setOnboardingSlide(currentOnboardingSlide + 1);
      } else if (diffX > 50 && currentOnboardingSlide > 0) {
        setOnboardingSlide(currentOnboardingSlide - 1);
      }
    }
  }, { passive: true });

  // ─── StudMatch Career Networking Controller ───
  let careerActiveCategory = "all";
  let careerSearchQuery = "";
  let careerSearchTimeout = null;

  async function loadCareerFeed() {
    const feedContainer = document.getElementById("careerFeedList");
    if (!feedContainer) return;
    const reqSeq = ++careerFeedRequestSeq;

    feedContainer.innerHTML = `
      <div style="display:flex;flex-direction:column;align-items:center;justify-content:center;padding:40px 20px;color:var(--text-muted);">
        <div style="font-size:36px;margin-bottom:12px;animation:figmaHeartPulse 1s infinite;"><img class="sm-icon" src="/static/webapp/icons/career.svg" alt="" /></div>
        <div style="font-size:14px;font-weight:600;color:#2563EB;">Загрузка ленты StudMatch...</div>
      </div>
    `;

    try {
      let url = `/api/webapp/career/feed?category=${encodeURIComponent(careerActiveCategory)}`;
      if (careerSearchQuery.trim()) {
        url += `&q=${encodeURIComponent(careerSearchQuery.trim())}`;
      }

      const res = await fetchFeedPage(url, () => reqSeq === careerFeedRequestSeq);
      if (reqSeq !== careerFeedRequestSeq) return;
      if (!res || res.httpStatus === 429 || res._httpOk === false || res.status === "error") {
        throw new Error(res?.httpStatus === 429 ? "Слишком частые запросы, попробуйте через секунду" : (res?.detail || "Ошибка загрузки"));
      }
      if (!Array.isArray(res.candidates)) throw new Error('candidates');
      if (!res.candidates.length) {
        const narrowed = Boolean(careerSearchQuery.trim() || careerActiveCategory !== 'all');
        feedContainer.innerHTML = `
          <div class="career-empty-state">
            <div class="career-empty-icon"><img class="sm-icon" src="/static/webapp/icons/search.svg" alt="" /></div>
            <h3 class="career-empty-title">Специалисты не найдены</h3>
            <p class="career-empty-desc">
              Попробуйте изменить вуз, курс или направление в фильтрах либо очистить поиск.
            </p>
            <button class="btn-primary" id="resetCareerFiltersBtn" style="background:#2563EB;margin-top:10px;width:auto;padding:10px 20px;">
              ${narrowed ? 'Очистить запрос и категорию' : 'Настроить фильтры'}
            </button>
          </div>
        `;
        document.getElementById("resetCareerFiltersBtn")?.addEventListener("click", () => {
          if (!narrowed) return openFiltersModal();
          clearTimeout(careerSearchTimeout);
          document.getElementById('careerSearchClearBtn').style.display = 'none';
          careerActiveCategory = "all";
          careerSearchQuery = "";
          const searchInput = document.getElementById("careerSearchInput");
          if (searchInput) searchInput.value = "";
          document.querySelectorAll(".career-category-chip").forEach((c) => {
            c.classList.toggle("active", c.dataset.category === "all");
          });
          loadCareerFeed();
        });
        return;
      }

      feedContainer.innerHTML = "";
      res.candidates.forEach((cand) => {
        const card = renderCareerCard(cand);
        feedContainer.appendChild(card);
      });
    } catch (e) {
      console.error("[StudMatch] Career feed error:", e);
      feedContainer.innerHTML = `
        <div class="career-empty-state">
          <div class="career-empty-icon">${uiIcon("warning").outerHTML}</div>
          <h3 class="career-empty-title">Ошибка загрузки ленты</h3>
          <p class="career-empty-desc">Не удалось связаться с сервером. Попробуйте еще раз.</p>
          <button class="btn-primary" id="retryCareerFeedBtn" style="background:#2563EB;margin-top:10px;width:auto;padding:10px 20px;">
            ${uiIcon("refresh").outerHTML} Повторить
          </button>
        </div>
      `;
      document.getElementById("retryCareerFeedBtn")?.addEventListener("click", () => loadCareerFeed());
    }
  }

  function renderCareerCard(cand) {
    const card = document.createElement("div");
    card.className = "career-card";
    card.dataset.userId = cand.user_id;

    const bannerUrl = (cand.photos && cand.photos.length > 1) ? cand.photos[1] : (cand.avatar_url || cand.photos?.[0] || DEFAULT_FALLBACK_AVATAR);
    const skillsHtml = (cand.career_skills || []).map((s) => 
      `<span class="career-skill-chip">#${escapeHtml(s)}</span>`
    ).join("");

    const safeCareerPortfolio = safeUrl(cand.career_portfolio_url, false);
    const portfolioHtml = safeCareerPortfolio ? `
      <a href="${escapeHtml(safeCareerPortfolio)}" target="_blank" rel="noopener noreferrer" class="career-portfolio-link">
        ${uiIcon("link").outerHTML} Резюме / Портфолио →
      </a>
    ` : "";

    let connectBtnHtml = "";
    if (cand.is_connected) {
      connectBtnHtml = `
        <button class="btn-career-connect connected" disabled>
          ${uiIcon("handshake").outerHTML} Взаимный контакт ${uiIcon("ok").outerHTML}
        </button>
      `;
    } else if (cand.is_pending) {
      connectBtnHtml = `
        <button class="btn-career-connect pending" disabled>
          ${uiIcon("career").outerHTML} Запрос отправлен ${uiIcon("ok").outerHTML}
        </button>
      `;
    } else {
      connectBtnHtml = `
        <button class="btn-career-connect" data-user-id="${cand.user_id}">
          ${uiIcon("career").outerHTML} Предложить проект
        </button>
      `;
    }

    card.innerHTML = `
      <div class="career-card-header">
        <div class="career-card-author">
          <img src="${escapeHtml(cand.avatar_url)}" class="career-card-avatar" alt="${escapeHtml(cand.name)}" onerror="this.src='/static/webapp/assets/default_avatar.jpg'" />
          <div>
            <div class="career-card-name">
              ${escapeHtml(cand.name)}
              ${cand.is_verified ? '<span class="career-badge-verified" title="Верифицирован"><img class="sm-icon" src="/static/webapp/icons/verified.svg" alt="Вуз подтверждён" /></span>' : ''}
              ${cand.is_premium ? '<span title="Premium"><img class="sm-icon sm-symbol" src="/static/webapp/icons/premium.svg" alt="" /></span>' : ''}
            </div>
            <div class="career-card-meta">
              ${escapeHtml(cand.university || "Студент")} ${cand.year ? `• ${cand.year} курс` : ''}
            </div>
          </div>
        </div>
        <span class="career-badge-format">${escapeHtml(cand.career_work_format || "Удалённо")}</span>
      </div>

      ${bannerUrl ? `<img src="${escapeHtml(bannerUrl)}" class="career-card-banner" alt="Portfolio" loading="lazy" />` : ''}

      <div class="career-card-body">
        <div class="career-card-goal">${escapeHtml(cand.career_goal)}</div>
        ${skillsHtml ? `<div class="career-skills-chips">${skillsHtml}</div>` : ''}
        ${teamPortfolio(cand)}
        ${portfolioHtml}
      </div>

      <div class="career-card-actions">
        ${connectBtnHtml}
        <button class="btn-career-details" data-user-id="${cand.user_id}">
          ${uiIcon("file").outerHTML} Анкета
        </button>
      </div>
    `;

    // Connect button click handler
    const connectBtn = card.querySelector(".btn-career-connect:not(.connected):not(.pending)");
    connectBtn?.addEventListener("click", () => sendCareerConnect(cand.user_id, connectBtn));

    // Full profile modal click handlers
    const detailsBtn = card.querySelector(".btn-career-details");
    detailsBtn?.addEventListener("click", () => {
      openDetailsSheet(cand.user_id, { source: "career" });
    });

    const bannerImg = card.querySelector(".career-card-banner");
    bannerImg?.addEventListener("click", () => {
      openDetailsSheet(cand.user_id, { source: "career" });
    });

    return card;
  }

  async function sendCareerConnect(targetUserId, btn) {
    if (pendingSwipeIds.has(targetUserId)) return;
    pendingSwipeIds.add(targetUserId);
    triggerHaptic("medium");
    if (!btn) {
      pendingSwipeIds.delete(targetUserId);
      return;
    }

    btn.disabled = true;
    btn.innerHTML = symbolHTML(`⏳ Отправка...`);

    try {
      const res = await apiFetch("/api/webapp/swipe", {
        method: "POST",
        body: JSON.stringify({
          target_id: targetUserId,
          action: "like",
          comment: "Предложил проект в StudMatch 💼",
        }),
      });

      if (res && res.status === "ok") {
        triggerHaptic("success");
        if (res.match) {
          // FE-H6: заменяем кнопку (снимая старый listener sendCareerConnect) и разблокируем её
          const newBtn = btn.cloneNode(true);
          newBtn.disabled = false;
          newBtn.className = "btn-career-connect connected";
          newBtn.innerHTML = symbolHTML("🤝 Взаимный контакт! Написать");
          newBtn.addEventListener("click", () => {
            const mId = res.match?.match_id || res.match?.id;
            if (mId) {
              openChat(mId);
            } else {
              switchTab("matches");
            }
          });
          if (btn.parentNode) {
            btn.parentNode.replaceChild(newBtn, btn);
          }
          showMatchPopup(res.match);
        } else {
          btn.className = "btn-career-connect pending";
          btn.innerHTML = symbolHTML("💼 Запрос отправлен ✓");
        }
      } else {
        triggerHaptic("error");
        showAppToast(res?.detail || res?.message || "Не удалось отправить запрос");
        btn.disabled = false;
        btn.innerHTML = symbolHTML("💼 Предложить проект");
      }
    } catch (e) {
      console.error("[StudMatch] Connect error:", e);
      btn.disabled = false;
      btn.innerHTML = symbolHTML("💼 Предложить проект");
    } finally {
      pendingSwipeIds.delete(targetUserId);
    }
  }

  function setupCareerListeners() {
    // 1. Category chips
    document.querySelectorAll(".career-category-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        triggerHaptic("light");
        document.querySelectorAll(".career-category-chip").forEach((c) => c.classList.remove("active"));
        chip.classList.add("active");
        careerActiveCategory = chip.dataset.category || "all";
        loadCareerFeed();
      });
    });

    // 2. Search input with debounce
    const searchInput = document.getElementById("careerSearchInput");
    const clearBtn = document.getElementById("careerSearchClearBtn");

    searchInput?.addEventListener("input", (e) => {
      const val = e.target.value;
      if (clearBtn) clearBtn.style.display = val ? "block" : "none";
      if (careerSearchTimeout) clearTimeout(careerSearchTimeout);
      careerSearchTimeout = setTimeout(() => {
        careerSearchQuery = val;
        loadCareerFeed();
      }, 350);
    });

    clearBtn?.addEventListener("click", () => {
      if (searchInput) searchInput.value = "";
      clearBtn.style.display = "none";
      careerSearchQuery = "";
      loadCareerFeed();
    });

    // 3. Filter button
    document.getElementById("careerFilterBtn")?.addEventListener("click", () => {
      triggerHaptic("light");
      openFiltersModal();
    });

    // 4. Composer card tap -> open career profile edit modal
    document.getElementById("careerComposerCard")?.addEventListener("click", () => {
      triggerHaptic("light");
      openCareerEditModal();
    });

    // 5. Career edit modal close and save
    document.getElementById("careerEditCloseBtn")?.addEventListener("click", () => {
      document.getElementById("careerEditModal")?.classList.remove("active");
    });

    document.getElementById("careerSaveBtn")?.addEventListener("click", saveCareerProfile);

    // 5.1 Career 3-Step Onboarding Wizard & PDF Resume upload/delete
    document.querySelectorAll("#careerWizStepsBar .career-wiz-pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        setCareerWizardStep(parseInt(pill.dataset.careerStep || "1", 10));
      });
    });
    document.getElementById("careerWizPrevBtn")?.addEventListener("click", () => {
      setCareerWizardStep(careerWizardStep - 1);
    });
    document.getElementById("careerWizNextBtn")?.addEventListener("click", () => {
      setCareerWizardStep(careerWizardStep + 1);
    });

    const wireResumePicker = (uploadBtnId, fileInputId, deleteBtnId) => {
      const upBtn = document.getElementById(uploadBtnId);
      const fileInp = document.getElementById(fileInputId);
      const delBtn = document.getElementById(deleteBtnId);
      upBtn?.addEventListener("click", () => fileInp?.click());
      fileInp?.addEventListener("change", async () => {
        if (fileInp.files && fileInp.files[0]) {
          await uploadCareerResumeFile(fileInp.files[0]);
          fileInp.value = "";
        }
      });
      delBtn?.addEventListener("click", deleteCareerResume);
    };
    wireResumePicker("careerResumeUploadBtn", "careerResumeFileInput", "careerResumeDeleteBtn");
    wireResumePicker("editCareerResumeUploadBtn", "editCareerResumeFileInput", "editCareerResumeDeleteBtn");

    // 6. Subnav toggle buttons (Vacancies vs Networking + Networking Catalog vs Swipes)
    document.getElementById("btnCareerSubnavVacancies")?.addEventListener("click", () => {
      setCareerSubnavView("vacancies");
    });
    document.getElementById("btnCareerSubnavNetworking")?.addEventListener("click", () => {
      setCareerSubnavView("networking");
    });
    document.getElementById("btnCareerNetCatalog")?.addEventListener("click", () => {
      setCareerNetworkingSubView("feed");
    });
    document.getElementById("btnCareerNetSwipes")?.addEventListener("click", () => {
      setCareerNetworkingSubView("swipe");
    });
    document.getElementById("btnCompleteCareerProfile")?.addEventListener("click", () => {
      triggerHaptic("light");
      openCareerEditModal();
    });
  }

  let careerWizardStep = 1;

  function setCareerWizardStep(step) {
    const clamped = Math.max(1, Math.min(3, Number(step) || 1));
    careerWizardStep = clamped;
    document.querySelectorAll("#careerWizStepsBar .career-wiz-pill").forEach((pill) => {
      pill.classList.toggle("active", Number(pill.dataset.careerStep) === clamped);
    });
    for (let s = 1; s <= 3; s++) {
      const pane = document.getElementById(`careerWizStep${s}`);
      if (pane) pane.style.display = s === clamped ? "block" : "none";
    }
    const prevBtn = document.getElementById("careerWizPrevBtn");
    const nextBtn = document.getElementById("careerWizNextBtn");
    const saveBtn = document.getElementById("careerSaveBtn");
    if (prevBtn) prevBtn.style.display = clamped > 1 ? "inline-flex" : "none";
    if (nextBtn) nextBtn.style.display = clamped < 3 ? "inline-flex" : "none";
    if (saveBtn) saveBtn.style.display = clamped === 3 ? "inline-flex" : "none";
  }

  function syncCareerResumeUI() {
    const u = state.currentUser || {};
    const hasResume = Boolean(u.has_career_resume || u.career_resume_url);
    const fname = u.career_resume_filename || "resume.pdf";
    const statusText = hasResume ? `✅ Прикреплено: ${fname}` : "Файл PDF не загружен (необязательно)";

    for (const [statusId, delId] of [
      ["careerResumeStatus", "careerResumeDeleteBtn"],
      ["editCareerResumeStatus", "editCareerResumeDeleteBtn"],
    ]) {
      const stEl = document.getElementById(statusId);
      const delEl = document.getElementById(delId);
      if (stEl) setSymbolLabel(stEl, statusText);
      if (delEl) delEl.style.display = hasResume ? "inline-flex" : "none";
    }
  }

  async function uploadCareerResumeFile(file) {
    if (!file) return;
    if (file.size > 10 * 1024 * 1024) {
      showAppToast("PDF-файл слишком большой (максимум 10 МБ)");
      return;
    }
    const fd = new FormData();
    fd.append("file", file);
    showAppToast("⏳ Загружаем резюме PDF...");
    try {
      const res = await apiFetch("/api/webapp/profile/career/resume", {
        method: "POST",
        body: fd,
      });
      if (!res || res._httpOk === false || res.status !== "ok") {
        triggerHaptic("error");
        showAppToast(res?.detail || "Не удалось загрузить PDF-резюме");
        return;
      }
      if (state.currentUser) {
        state.currentUser.has_career_resume = true;
        state.currentUser.career_resume_filename = res.career_resume_filename || res.filename || file.name;
        state.currentUser.career_resume_url = res.career_resume_url || res.resume_url || state.currentUser.career_resume_url;
        state.currentUser.career_is_complete = Boolean(res.career_is_complete ?? state.currentUser.career_is_complete);
      }
      syncCareerResumeUI();
      triggerHaptic("success");
      showAppToast("✅ PDF-резюме загружено");
    } catch (err) {
      triggerHaptic("error");
      showAppToast("Ошибка сети при загрузке PDF");
    }
  }

  async function deleteCareerResume() {
    try {
      const res = await apiFetch("/api/webapp/profile/career/resume", { method: "DELETE" });
      if (!res || res._httpOk === false || res.status !== "ok") {
        showAppToast(res?.detail || "Не удалось удалить резюме");
        return;
      }
      if (state.currentUser) {
        state.currentUser.has_career_resume = false;
        state.currentUser.career_resume_filename = null;
        state.currentUser.career_resume_url = null;
      }
      syncCareerResumeUI();
      triggerHaptic("light");
      showAppToast("🗑 PDF-резюме удалено");
    } catch (err) {
      showAppToast("Ошибка сети при удалении резюме");
    }
  }

  function openCareerEditModal() {
    const modal = document.getElementById("careerEditModal");
    if (!modal) return;

    const u = state.currentUser;
    const goalInput = document.getElementById("careerInputGoal");
    const skillsInput = document.getElementById("careerInputSkills");
    const formatInput = document.getElementById("careerInputFormat");
    const portfolioInput = document.getElementById("careerInputPortfolio");

    originalCareer = structuredClone(u || {});
    if (goalInput) goalInput.value = u?.career_goal || "";
    if (skillsInput) skillsInput.value = u?.career_custom_skills || "";
    loadWorkFormat(formatInput, u?.career_work_format);
    if (portfolioInput) portfolioInput.value = u?.career_portfolio_url || "";
    syncCareerResumeUI();
    setCareerWizardStep(1);
    window.formDrafts?.open('career', modal, () => state.currentUser?.id);

    modal.classList.add("active");
  }

  async function saveCareerProfile() {
    const clearDraft = window.formDrafts?.onSuccess('career');
    const saveBtn = document.getElementById("careerSaveBtn");
    const goal = document.getElementById("careerInputGoal")?.value || "";
    const skills = document.getElementById("careerInputSkills")?.value || "";
    const format = document.getElementById("careerInputFormat")?.value || "";
    const portfolio = document.getElementById("careerInputPortfolio")?.value || "";

    if (saveBtn) {
      saveBtn.disabled = true;
      saveBtn.innerHTML = symbolHTML("⏳ Сохранение...");
    }

    try {
      const res = await apiFetch("/api/webapp/profile/career", {
        method: "POST",
        body: JSON.stringify(changedFields({
          career_goal: goal.trim(), career_custom_skills: skills.trim(),
          career_work_format: format, career_portfolio_url: portfolio.trim(),
        }, {
          career_goal: originalCareer.career_goal || "", career_custom_skills: originalCareer.career_custom_skills || "",
          career_work_format: originalCareer.career_work_format || "", career_portfolio_url: originalCareer.career_portfolio_url || "",
        }, originalCareer)),
      });

      if (res && res.status === "ok") {
        clearDraft?.();
        triggerHaptic("success");
        if (state.currentUser) {
          Object.assign(state.currentUser, res.profile);
        }
        vacancyState.careerIsComplete = !!res.profile?.career_is_complete;
        const incBanner = document.getElementById("careerIncompleteBanner");
        if (incBanner) incBanner.style.display = vacancyState.careerIsComplete ? "none" : "";
        document.getElementById("careerEditModal")?.classList.remove("active");
        showAppToast("✅ Карьерный профиль обновлён");
        if (state.currentUser?.mode === "career" && currentCareerView === "vacancies") {
          loadVacanciesFeed();
        } else {
          loadCareerFeed();
        }
      } else {
        triggerHaptic("error");
        showAppToast(res?.detail || res?.message || "Не удалось сохранить карьерный профиль");
      }
    } catch (e) {
      console.error("[StudMatch] Save career error:", e);
      triggerHaptic("error");
      showAppToast("Ошибка сети при сохранении");
    } finally {
      if (saveBtn) {
        saveBtn.disabled = false;
        saveBtn.innerHTML = symbolHTML("💾 Сохранить в StudMatch");
      }
    }
  }

  // ─── StudMatch Projects & Startups Controller ───
  let projectsActiveStage = "all";
  let projectsActiveRole = "all";
  let projectsSearchQuery = "";
  let projectsSearchTimeout = null;

  let projectObserver;
  async function loadProjectsFeed() {
    projectObserver?.disconnect();
    const feedContainer = document.getElementById("projectsFeedList");
    if (!feedContainer) return;
    const reqSeq = ++projectsFeedRequestSeq;
    document.getElementById('pxCollection').value=pxCollection;
    document.getElementById('pxListBar').hidden=pxSaved;
    document.getElementById('pxShareList').hidden=!pxCollection||!!pxSingle;
    document.getElementById('projectsFeedView').classList.toggle('px-curated',!!pxCollection);
    document.getElementById('pxClearSaved')?.remove();
    if (pxSaved && pxIds().length) {
      const clear=document.createElement('button');
      clear.id='pxClearSaved';
      clear.className='btn-secondary';
      clear.textContent=`Очистить избранное (${pxIds().length})`;
      clear.onclick=()=>{
        if(window.confirm('Удалить все закладки на этом устройстве, включая скрытые фильтрами?') && pxWrite('saved',[])) {
          syncSavedAlerts();
          pxRefresh();
          loadProjectsFeed();
        }
      };
      feedContainer.before(clear);
    }

    try {
      if (pxSaved && !pxIds().length) {
        uxState(feedContainer, "ready");
        feedContainer.innerHTML='<div class="px-empty"><h3>В избранном пока пусто</h3><p>Нажмите на закладку в карточке. Выбранные проекты сохранятся на этом устройстве.</p><button class="btn-secondary">Открыть каталог</button></div>';
        feedContainer.querySelector('button').onclick=()=>setProjectsSubnavView('feed');
        return;
      }
      const opts={...pxOptions};
      if(pxSaved) opts.ids=pxIds();
      if(projectsActiveRole!=='all') opts.group=projectsActiveRole;
      let url = `/api/webapp/projects/feed?catalog=true&stage=${encodeURIComponent(projectsActiveStage)}`;
      if(Object.keys(opts).length) url+='&filters='+encodeURIComponent(JSON.stringify(opts));
      if (projectsSearchQuery.trim()) {
        url += `&q=${encodeURIComponent(projectsSearchQuery.trim())}`;
      }

      if(pxCollection)url='/api/webapp/projects/feed?catalog=true&'+(pxSingle?'shared='+encodeURIComponent(pxHandled):'collection='+encodeURIComponent(pxCollection));
      const current = () => reqSeq === projectsFeedRequestSeq;
      if (feedContainer.dataset.feedUrl !== url) feedContainer.replaceChildren();
      feedContainer.dataset.feedUrl = url;
      const cached = feedContainer.querySelector('.project-catalog-card');
      if (!cached) feedContainer.replaceChildren();
      uxState(feedContainer, cached ? 'refreshing' : 'loading', 'Загружаем проекты…');
      const res = await fetchFeedPage(url, current);
      if (!current()) return;
      checkFeed(res, 'projects', 'Не удалось загрузить проекты');
      uxState(feedContainer, 'ready');
      if (!res.projects.length) {
        const filtered = Boolean(projectsSearchQuery.trim() || projectsActiveStage !== 'all' ||
          projectsActiveRole !== 'all' || Object.keys(pxOptions).some(key => key !== 'sort'));
        const skill = !pxCollection && !pxSaved && pxOptions.skill;
        const create = !filtered && !pxCollection && !pxSaved;
        const title = pxSaved ? 'Нет доступных закладок' : pxSingle ? 'Проект недоступен'
          : pxCollection ? 'В подборке пока нет проектов' : filtered ? 'Нет совпадений по фильтрам' : 'Открытых наборов пока нет';
        const hint = pxSaved || pxCollection ? 'Посмотрите другие команды в каталоге.'
          : skill ? 'Попробуйте поиск без ограничения по навыкам. Остальные настройки сохранятся.'
          : filtered ? 'Попробуйте другую роль, стадию или поисковый запрос.'
          : 'Расскажите о своей идее и пригласите студентов в команду.';
        feedContainer.innerHTML = `
          <div class="career-empty-state ux-project-empty">
            <img class="sm-icon" src="/static/webapp/icons/projects.svg" alt="" />
            <h3 class="career-empty-title" role="status">${title}</h3>
            <p class="career-empty-desc">${hint}</p>
            ${skill ? '<button class="btn-primary" id="removeSkillBtn">Искать без навыков</button>' : ''}
            <button class="${skill ? 'btn-secondary' : 'btn-primary'}" id="resetProjectsFiltersBtn">${create ? 'Создать проект' : pxSaved || pxCollection ? 'Открыть каталог' : 'Сбросить фильтры'}</button>
          </div>`;
        feedContainer.querySelector('#removeSkillBtn')?.addEventListener('click', () => {
          delete pxOptions.skill;
          pxWrite('filters',pxOptions);
          pxRefresh();
          loadProjectsFeed();
        });
        document.getElementById('resetProjectsFiltersBtn').addEventListener('click', () => {
          if (create) return openProjectCreateModal();
          if (pxSaved || pxCollection) {
            pxCollection=pxSingle=pxOpening='';
            return setProjectsSubnavView('feed');
          }
          clearTimeout(projectsSearchTimeout);
          document.getElementById('projectsSearchClearBtn').style.display = 'none';
          pxOptions=pxOptions.sort ? {sort:pxOptions.sort} : {};
          pxWrite('filters',pxOptions);pxRefresh();
          projectsActiveStage = "all";
          projectsActiveRole = "all";
          projectsSearchQuery = "";
          const searchInput = document.getElementById("projectsSearchInput");
          if (searchInput) searchInput.value = "";
          document.querySelectorAll("#projectsStageChips .project-stage-chip").forEach((c) => {
            c.classList.toggle("active", c.dataset.stage === "all");
          });
          document.querySelectorAll("#projectsRoleChips .project-role-chip").forEach((c) => {
            c.classList.toggle("active", c.dataset.role === "all");
          });
          setProjectsSubnavView('feed');
        });
        return;
      }

      feedContainer.innerHTML = "";
      const seen = new Set();
      function appendPage(data) {
        for (const proj of data.projects) {
          if (seen.has(proj.id)) continue;
          seen.add(proj.id);
          feedContainer.appendChild(renderProjectCatalogCard(proj));
        }
        if (!data.has_more || !data.next_cursor) return;
        const more = document.createElement('button');
        more.className = 'btn-secondary';
        more.textContent = 'Показать ещё';
        feedContainer.appendChild(more);
        more.onclick = async () => {
          if (!current() || more.disabled || !more.isConnected) return;
          projectObserver?.disconnect();
          more.disabled = true;
          more.textContent = 'Загрузка…';
          try {
            const next = await fetchFeedPage(url + '&cursor=' + encodeURIComponent(data.next_cursor), current);
            if (!current()) return;
            if (!Array.isArray(next?.projects) || next._httpOk === false) throw new Error();
            more.remove();
            appendPage(next);
          } catch {
            more.disabled = false;
            more.textContent = 'Не удалось загрузить. Повторить';
          }
        };
        if ('IntersectionObserver' in window) {
          projectObserver = new IntersectionObserver(entries => {
            if (entries.some(e => e.isIntersecting)) more.click();
          }, {rootMargin:'240px'});
          projectObserver.observe(more);
        }
      }
      appendPage(res);
      if(pxOpening && res.projects[0]?.id===pxOpening){pxOpening='';openProjectDetailsModal(res.projects[0]);}
    } catch (e) {
      if (reqSeq !== projectsFeedRequestSeq) return;
      console.error("[StudMatch] Projects feed error:", e);
      feedError(feedContainer, e, 'Не удалось загрузить проекты', () => loadProjectsFeed());
    }
  }

  function projectFit(proj, expanded = false) {
    const fit = proj?.compatibility;
    if (!Number.isFinite(fit?.score)) return '';
    const reasons = Array.isArray(fit.reasons) ? fit.reasons : [];
    const warnings = Array.isArray(fit.warnings) ? fit.warnings : [];
    const lines = [...reasons.slice(0, expanded ? 8 : 2), ...warnings];
    return `<div class="project-fit" style="font-size:13px;line-height:1.4;margin:6px 0;overflow-wrap:anywhere">
      ${proj.promoted?'<strong>Продвигается</strong> · ':''}<strong>Совместимость ${fit.score}/100</strong>
      ${lines.map(line => `<div>${escapeHtml(String(line))}</div>`).join('')}
      ${expanded ? '<small>По проектной анкете и открытым позициям. Не вероятность приглашения.</small>' : ''}</div>`;
  }

  function renderProjectCatalogCard(proj) {
    const card = document.createElement("div");
    card.className = "project-catalog-card";
    card.dataset.projectId = proj.id;
    watchProject(card,proj,false);

    const stageMap = {
      idea: { label: "💡 Идея", cls: "stage-idea" },
      mvp: { label: "🛠 MVP / Прототип", cls: "stage-mvp" },
      launched: { label: "🚀 Запущен", cls: "stage-launched" },
      hackathon: { label: "🏆 Хакатон", cls: "stage-hackathon" },
    };
    const stageInfo = stageMap[proj.stage] || { label: "💡 Проект", cls: "stage-idea" };

    const rolesList = parseRolesList(proj.required_roles);
    const rolesHtml = rolesList.map((r) => `<span class="project-role-tag">#${escapeHtml(r)}</span>`).join("");

    const founder = proj.founder || {};
    const founderName = founder.name || proj.founder_name || "Фаундер";
    const founderAvatar = founder.avatar_url || proj.founder_avatar || "/static/webapp/assets/mascot_hero_3d.jpg";
    const founderUni = [founder.university || proj.founder_university, founder.year ? `${founder.year} курс` : ""].filter(Boolean).join(" • ");

    const isMyProject = Boolean(proj.is_my_project) || (state.currentUser && (String(state.currentUser.id) === String(founder.id || proj.founder_id || proj.user_id)));

    let actionBtnHtml = "";
    if (isMyProject) {
      actionBtnHtml = `
        <button class="btn-project-apply my-project" data-action="edit">
          ${uiIcon("edit").outerHTML} Мой проект
        </button>
      `;
    } else if (proj.is_matched && !proj.application_status) {
      actionBtnHtml = `
        <button class="btn-project-apply connected in-team" disabled>
          ${uiIcon("party").outerHTML} В команде
        </button>
      `;
    } else if (proj.is_swiped) {
      actionBtnHtml = `
        <button class="btn-project-apply connected pending" disabled>
          ${uiIcon("ok").outerHTML} ${applicationLabels.get(proj.application_status) || 'Заявка отправлена'}
        </button>
      `;
    } else {
      actionBtnHtml = `
        <button class="btn-project-apply" data-action="apply">
          ${uiIcon("projects").outerHTML} Хочу в команду!
        </button>
      `;
    }

    card.innerHTML = `
      <div class="px-cover">${safeUrl(proj.cover_url) && proj.cover_url!==proj.founder_avatar ? `<img loading="lazy" alt="" referrerpolicy="no-referrer" src="${escapeHtml(safeUrl(proj.cover_url))}">`:''}</div>
      <div class="project-catalog-card-header">
        <div>
          <span class="project-stage-badge ${stageInfo.cls}">${symbolHTML(stageInfo.label)}</span>
          <h4 class="project-catalog-card-title">${escapeHtml(proj.title)}</h4>
        </div>
        ${proj.conditions ? `<span class="project-conditions-badge">${escapeHtml(proj.conditions)}</span>` : ""}
      </div>

      ${organizationBadge(proj)}${projectFit(proj)}
      ${pxFacts(proj)}
      <div class="project-catalog-card-pitch">
        ${escapeHtml(proj.pitch)}
      </div>

      <p class="project-catalog-card-desc">
        ${escapeHtml(proj.description || "")}
      </p>

      ${rolesHtml ? `<div class="project-roles-tags">${rolesHtml}</div>` : ""}

      <div class="project-catalog-card-footer">
        <div class="project-catalog-founder-wrap">
          <img src="${escapeHtml(founderAvatar)}" class="project-catalog-founder-avatar" alt="${escapeHtml(founderName)}" onerror="this.src='/static/webapp/assets/mascot_hero_3d.jpg';" />
          <div class="project-catalog-founder-info">
            <span class="project-catalog-founder-name">${escapeHtml(founderName)}</span>
            ${founderUni ? `<span class="project-catalog-founder-uni">${escapeHtml(founderUni)}</span>` : ""}
          </div>
        </div>
        <div class="project-catalog-card-btns">
          <button class="btn-project-details" data-action="details">
            ${uiIcon("file").outerHTML} Подробнее
          </button>
          ${actionBtnHtml}
        </div>
      </div>
    `;

    pxButtons(card.querySelector('.px-cover'),proj);
    const cover=card.querySelector('.px-cover > img');
    if(cover) cover.onerror=()=>cover.remove();
    const by=card.querySelector('.project-catalog-founder-name');
    if(founder.verified || proj.founder_verified) by.append(uiIcon('verified'));
    if(founder.reputation?.text){const line=document.createElement('small');line.textContent=founder.reputation.text;card.querySelector('.project-catalog-card-footer').before(line);}
    if(proj.recent_founder) by.append(' · Недавно в сети');
    card.querySelector("[data-action='details']")?.addEventListener("click", () => {
      openProjectDetailsModal(proj);
    });

    const applyBtn = card.querySelector("[data-action='apply']");
    applyBtn?.addEventListener("click", async () => {
      triggerHaptic("medium");
      applyBtn.disabled = true;
      applyBtn.innerHTML = symbolHTML("⏳ Отправка...");
      if (await sendProjectSwipe(proj.id, 'like', null, proj)) {
        proj.is_swiped = true;
        triggerHaptic('success');
        applyBtn.className = 'btn-project-apply connected pending';
        applyBtn.innerHTML = symbolHTML('✓ Заявка отправлена');
      } else {
        applyBtn.disabled = false;
        applyBtn.textContent = 'Хочу в команду!';
      }
    });

    const editBtn = card.querySelector("[data-action='edit']");
    editBtn?.addEventListener("click", () => {
      openProjectCreateModal(proj);
    });

    return card;
  }

  function openProjectDetailsModal(proj) {
    projectEvent(proj,'detail');
    const modal = document.getElementById("projectDetailsModal");
    if (!modal) return;
    triggerHaptic("medium");

    const stageMap = {
      idea: { label: "💡 Идея", cls: "stage-idea" },
      mvp: { label: "🛠 MVP / Прототип", cls: "stage-mvp" },
      launched: { label: "🚀 Запущен", cls: "stage-launched" },
      hackathon: { label: "🏆 Хакатон", cls: "stage-hackathon" },
    };
    const stageInfo = stageMap[proj.stage] || { label: "💡 Проект", cls: "stage-idea" };

    const stageBadge = document.getElementById("detailProjectStageBadge");
    if (stageBadge) {
      stageBadge.className = `project-stage-badge ${stageInfo.cls}`;
      setSymbolLabel(stageBadge, stageInfo.label);
    }

    const titleEl = document.getElementById("detailProjectTitle");
    if (titleEl) titleEl.textContent = proj.title || "Без названия";

    const founder = proj.founder || {};
    const avatarEl = document.getElementById("detailFounderAvatar");
    if (avatarEl) {
      avatarEl.src = founder.avatar_url || "/static/webapp/assets/mascot_hero_3d.jpg";
    }
    const nameEl = document.getElementById("detailFounderName");
    if (nameEl) nameEl.textContent = founder.name || "Фаундер";
    const uniEl = document.getElementById("detailFounderUni");
    if (uniEl) {
      uniEl.textContent = [founder.university, founder.year ? `${founder.year} курс` : "", founder.major].filter(Boolean).join(" • ");
    }

    const pitchEl = document.getElementById("detailProjectPitch");
    if (pitchEl) {
      pitchEl.textContent = proj.pitch || "";
      pitchEl.insertAdjacentHTML('beforeend', organizationBadge(proj)+pxFacts(proj)+projectFit(proj, true));
      if(founder.reputation?.text){const line=document.createElement('p');line.textContent='Основатель · '+founder.reputation.text;pitchEl.append(line);}
      pxButtons(pitchEl,proj);
    }

    const descEl = document.getElementById("detailProjectDesc");
    if (descEl) descEl.textContent = proj.description || "";

    const rolesContainer = document.getElementById("detailProjectRoles");
    if (rolesContainer) {
      const roles = parseRolesList(proj.required_roles);
      rolesContainer.innerHTML = roles.map((r) => `<span class="project-role-tag">#${escapeHtml(r)}</span>`).join("");
    }

    const condEl = document.getElementById("detailProjectConditions");
    if (condEl) condEl.textContent = proj.conditions || "По договорённости";
    renderProjectExtras(proj.details || {});

    const demoLink = document.getElementById("detailDemoLink");
    if (demoLink) {
      const demoUrl = safeUrl(proj.demo_url, false);
      if (demoUrl) {
        demoLink.href = demoUrl;
        demoLink.style.display = "inline-flex";
      } else {
        demoLink.style.display = "none";
      }
    }

    const deckLink = document.getElementById("detailDeckLink");
    if (deckLink) {
      // FE-H9: разрешаем локально загруженные презентации (/static/uploads/projects/...) и http(s) ссылки
      const deckUrl = safeUrl(proj.pitchdeck_url, true);
      if (deckUrl) {
        deckLink.href = deckUrl;
        deckLink.style.display = "inline-flex";
      } else {
        deckLink.style.display = "none";
      }
    }

    const report = document.getElementById('reportProjectBtn');
    const owner = proj.user_id ?? proj.founder?.id;
    report.hidden = !state.currentUser?.id || !owner || String(owner) === String(state.currentUser.id);
    report.onclick = () => {
      if (!report.hidden) projectAction(proj, 'report', report);
    };
    const footer = document.getElementById("detailActionsFooter");
    const isMe = state.currentUser && (String(state.currentUser.id) === String(proj.founder?.id || proj.user_id));
    if (footer) {
      if (isMe) {
        footer.innerHTML = `
          <button class="btn-primary" id="detailEditProjectBtn" style="background:linear-gradient(135deg, #F59E0B, #D97706);width:100%;">
            ${uiIcon("edit").outerHTML} Редактировать проект
          </button>
        `;
        document.getElementById("detailEditProjectBtn")?.addEventListener("click", () => {
          closeProjectDetailsModal();
          openProjectCreateModal(proj);
        });
      } else if (proj.is_matched || proj.is_swiped) {
        footer.textContent = applicationLabels.get(proj.application_status) || (proj.is_matched ? 'Взаимный интерес' : 'Заявка отправлена');
      } else {
        footer.innerHTML = `
          <button class="btn-secondary" id="detailSkipBtn">${uiIcon("close").outerHTML} Пропустить</button>
          <button class="btn-primary" id="detailLikeBtn" style="background: linear-gradient(135deg, #F59E0B, #D97706);">
            ${uiIcon("thumb").outerHTML} Хочу в команду!
          </button>
        `;
        document.getElementById("detailSkipBtn")?.addEventListener("click", async () => {
          closeProjectDetailsModal();
          if (currentProjectsView !== 'feed') handleSwipeAction({ ...proj, is_project: true }, 'skip');
          else await sendProjectSwipe(proj.id, 'skip', null, proj);
        });
        document.getElementById("detailLikeBtn")?.addEventListener("click", () => {
          closeProjectDetailsModal();
          if (currentProjectsView === 'feed') {
            document.querySelector(`.project-catalog-card[data-project-id="${CSS.escape(String(proj.id))}"] [data-action="apply"]`)?.click();
          } else {
            handleSwipeAction({ ...proj, is_project: true }, 'like');
          }
        });
      }
    }

    modal.style.display = "flex";
    modal.classList.add("active");
  }

  function closeProjectDetailsModal() {
    const modal = document.getElementById("projectDetailsModal");
    if (!modal) return;
    triggerHaptic("light");
    modal.classList.remove("active");
    modal.style.display = "none";
  }

  const lifeLabels = new Map(Object.entries({
    draft: 'Черновик', review: 'На проверке', open: 'Набор открыт', paused: 'Набор приостановлен',
    filled: 'Команда собрана', completed: 'Проект завершён', archived: 'В архиве', blocked: 'Заблокирован',
  }));
  const lifeActions = {
    confirm: 'Подтвердить актуальность', review: 'На проверку', paused: 'Приостановить',
    open: 'Возобновить набор', filled: 'Команда собрана', completed: 'Завершить', archived: 'В архив',
  };
  const lifeOptions = new Map(Object.entries({
    draft: ['review', 'archived'], review: ['archived'],
    open: ['confirm', 'paused', 'filled', 'completed', 'archived'],
    paused: ['confirm', 'open', 'filled', 'completed', 'archived'], filled: ['open', 'paused', 'completed', 'archived'],
    completed: ['review', 'archived'], archived: ['review'],
  }));

  async function projectAction(proj, action, container) {
    if (container.ariaBusy === 'true') return;
    const payload = { action };
    if (action === 'report') {
      const reason = window.prompt('Укажите причину жалобы (до 500 символов)')?.trim();
      if (!reason) return;
      if (reason.length > 500) return showAppToast('Сократите причину жалобы до 500 символов');
      payload.reason = reason;
    }
    container.ariaBusy = 'true';
    try {
      const result = await apiFetch(`/api/webapp/projects/${encodeURIComponent(proj.id)}/action`, {
        method: 'POST', body: JSON.stringify(payload),
      });
      if (result?.status !== 'ok') return showAppToast(result?.detail || 'Действие недоступно');
      if (action === 'report') {
        closeProjectDetailsModal();
        showAppToast('Жалоба отправлена модераторам');
      } else {
        showAppToast(action === 'confirm' ? 'Актуальность подтверждена' : lifeLabels.get(result.lifecycle) || 'Статус обновлён');
        await loadMyProjects();
      }
    } catch {
      showAppToast('Не удалось выполнить действие. Попробуйте ещё раз');
    } finally {
      container.ariaBusy = 'false';
    }
  }

  async function loadMyProjects() {
    const listContainer = document.getElementById("projectsMyList");
    if (!listContainer) return;

    listContainer.innerHTML = `
      <div style="display:flex;flex-direction:column;align-items:center;justify-content:center;padding:40px 20px;color:var(--text-muted);">
        <div style="font-size:36px;margin-bottom:12px;animation:figmaHeartPulse 1s infinite;">${uiIcon("folder").outerHTML}</div>
        <div style="font-size:14px;font-weight:600;color:#F59E0B;">Загрузка ваших проектов...</div>
      </div>
    `;

    try {
      const res = await apiFetch("/api/webapp/projects/my");
      if (!res || !res.projects || res.projects.length === 0) {
        listContainer.innerHTML = `
          <div class="career-empty-state">
            <div class="career-empty-icon"><img class="sm-icon" src="/static/webapp/icons/projects.svg" alt="" /></div>
            <h3 class="career-empty-title">У вас пока нет проектов</h3>
            <p class="career-empty-desc">
              Создайте свой стартап, проект или команду для хакатона и найдите лучших единомышленников в StudMatch!
            </p>
            <button class="btn-primary" id="btnCreateFirstProject" style="background:linear-gradient(135deg, #F59E0B, #D97706);margin-top:10px;width:auto;padding:12px 24px;">
              ${uiIcon("projects").outerHTML} Создать первый проект
            </button>
          </div>
        `;
        document.getElementById("btnCreateFirstProject")?.addEventListener("click", () => {
          openProjectCreateModal();
        });
        return;
      }

      listContainer.innerHTML = "";
      res.projects.forEach((proj) => {
        const item = document.createElement("div");
        item.className = "project-my-card";
        item.dataset.projectId = proj.id;

        const candCount = proj.candidates_count || 0;
        const candLabel = candCount === 1 ? "1 отклик" : `${candCount} откликов`;

        item.innerHTML = `
          <div class="project-my-card-header">
            <div>
              <h4 class="project-my-card-title">${escapeHtml(proj.title)}</h4>
              <span class="project-stage-badge" style="margin-top:4px;">${escapeHtml(proj.stage.toUpperCase())}</span>
            </div>
            <button class="project-my-cand-badge" data-action="candidates">
              ${uiIcon("people").outerHTML} ${candLabel}
            </button>
          </div>
          <p class="project-my-card-pitch">${escapeHtml(proj.pitch)}</p>
          <strong>${lifeLabels.get(proj.lifecycle) || 'Статус не указан'}</strong>
          <div class="project-life-actions">
            ${(lifeOptions.get(proj.lifecycle) || []).map(action =>
              `<button class="btn-secondary-sm" data-life="${action}">${lifeActions[action]}</button>`).join('')}
          </div>
          <div class="project-my-card-actions" style="flex-wrap:wrap"><button class="btn-secondary-sm" data-action="link">Поделиться</button><button class="btn-secondary-sm" data-action="boost">Продвижение</button><button class="btn-secondary-sm" data-action="team">Команда</button><button class="btn-secondary-sm" data-action="stats">Статистика</button><button class="btn-secondary-sm" data-action="scout">Найти участников</button>
            <button class="btn-secondary-sm" data-action="edit">${uiIcon("edit").outerHTML} Изменить</button>
            <button class="btn-secondary-sm" data-action="candidates">${uiIcon("people").outerHTML} Отклики (${candCount})</button>
            <button class="btn-secondary-sm" style="color:#EF4444;" data-action="delete">${uiIcon("delete").outerHTML} Удалить</button>
          </div>
        `;

        item.querySelector('[data-action=link]').onclick=()=>shareProjectLink(proj.id,proj.title);
        item.querySelector('[data-action=boost]').onclick=()=>boostProject(proj);
        const scoutBtn=item.querySelector('[data-action=scout]');
        scoutBtn.hidden=!!proj.lifecycle&&proj.lifecycle!=='open';
        scoutBtn.onclick=()=>scoutPanel(proj.id);
        item.querySelector('[data-action=stats]').onclick=()=>founderStats(proj.id);
        item.querySelector('[data-action=team]').onclick=()=>showTeams(proj.id);
        item.querySelectorAll('[data-life]').forEach(btn => {
          btn.onclick = () => projectAction(proj, btn.dataset.life, item);
        });
        if (proj.lifecycle === 'blocked') item.querySelector('[data-action="edit"]').hidden = true;
        item.querySelectorAll("[data-action='candidates']").forEach((btn) => {
          btn.addEventListener("click", () => {
            openFounderCandidatesModal(proj.id, proj.title);
          });
        });

        item.querySelector("[data-action='edit']")?.addEventListener("click", () => {
          openProjectCreateModal(proj);
        });

        item.querySelector("[data-action='delete']")?.addEventListener("click", async () => {
          if (!confirm(`Вы действительно хотите удалить проект «${proj.title}»?`)) return;
          try {
            triggerHaptic("warning");
            const dRes = await apiFetch(`/api/webapp/projects/${proj.id}`, { method: "DELETE" });
            if (dRes && dRes.status === "ok") {
              triggerHaptic("success");
              showAppToast("Проект успешно удалён");
              loadMyProjects();
            }
          } catch (delErr) {
            console.error("Delete project error:", delErr);
            showAppToast("Ошибка при удалении проекта");
          }
        });

        listContainer.appendChild(item);
      });
    } catch (e) {
      console.error("[StudMatch] Load my projects error:", e);
      listContainer.innerHTML = `
        <div class="career-empty-state">
          <div class="career-empty-icon">${uiIcon("warning").outerHTML}</div>
          <h3 class="career-empty-title">Ошибка сети</h3>
          <p class="career-empty-desc">Не удалось загрузить ваши проекты.</p>
        </div>
      `;
    }
  }

  const pastApplications = new Set(['joined', 'rejected', 'withdrawn', 'expired']);
  const applicationActions = new Map(Object.entries({
    shortlisted: 'В шорт-лист', accepted: 'Одобрить', rejected: 'Отклонить',
    invited: 'Пригласить', joined: 'Принять приглашение', withdrawn: 'Отозвать отклик'
  }));

  function nextApplicationActions(status, founder) {
    if (!applicationLabels.has(status) || pastApplications.has(status)) return [];
    if (!founder) return status === 'invited' ? ['joined', 'withdrawn'] : ['withdrawn'];
    if (status === 'invited') return [];
    if (status === 'accepted') return ['invited'];
    if (status === 'shortlisted') return ['accepted', 'rejected', 'invited'];
    return ['shortlisted', 'accepted', 'rejected', 'invited'];
  }

  function applicationDetails(app, founder) {
    const candidate = app.candidate || {};
    const career = app.share_career && app.career;
    const fields = [app.message];
    if (founder) fields.push(candidate.project_role, candidate.project_skills, candidate.project_bio);
    if (career) fields.push('Карьера', career.goal, career.skills, career.format);
    const urls = app.share_portfolio && Array.isArray(app.portfolio) ? app.portfolio : [];
    const links = urls.map(value => {
      try {
        const url = new URL(value);
        if (['https:', 'http:'].includes(url.protocol)) {
          return `<a href="${escapeHtml(url.href)}" target="_blank" rel="noopener noreferrer">Портфолио · ${escapeHtml(url.hostname)}</a>`;
        }
      } catch { /* Invalid portfolio entry */ }
      return '';
    });
    return fields.filter(Boolean).map(value => `<p>${escapeHtml(String(value))}</p>`).join('') + links.join('');
  }

  function teamPortfolio(user) {
    return (user.career_projects || []).map(x=>`<p>${escapeHtml(x.title)} — ${escapeHtml(x.role || 'Участник')}</p>`).join('');
  }
  function organizationBadge(p) {
    if(!p.organization?.label)return '';
    return `<div style="font-size:13px;font-weight:650;line-height:1.45;overflow-wrap:anywhere;padding:8px 10px;margin:6px 0;border-radius:12px;background:#27978722">${uiIcon('verified').outerHTML} ${escapeHtml(p.organization.label)}</div>`;
  }
  async function organizations() {
    const modal=document.getElementById('founderCandidatesModal');
    const box=document.createElement('section');
    box.style.cssText='display:grid;grid-template-columns:minmax(0,1fr);gap:12px;padding:14px;overflow-wrap:anywhere;line-height:1.5';
    document.getElementById('founderCandidatesList').replaceChildren(box);
    document.getElementById('candidatesModalTitle').textContent='Компании и вузы';
    modal.style.display='flex';modal.classList.add('active');box.textContent='Загрузка…';
    const root='/api/webapp/project-organizations';
    function el(parent,tag,text){const node=document.createElement(tag);node.textContent=text;parent.append(node);return node;}
    function button(parent,text,action){const btn=el(parent,'button',text);btn.className='btn-secondary';btn.onclick=action;return btn;}
    async function mutate(url,payload,hint){
      if(box.inert)return;box.inert=true;hint.textContent='Сохранение…';
      try {
        const result=await apiFetch(root+url,{method:'POST',body:JSON.stringify(payload)});
        if(result?.status!=='ok')throw Error(typeof result?.detail==='string'?result.detail:'');
        draw(result);
      }catch(err){hint.textContent=err.message||'Не удалось сохранить. Повторите попытку.';}
      finally{box.inert=false;}
    }
    function draw(data){
      box.replaceChildren();
      for(const [code,label] of [['company','Корпоративные проекты'],['university','Университетские проекты']]){
        button(box,label,()=>{modal.classList.remove('active');modal.style.display='none';pxSingle=pxOpening='';pxCollection=code;setProjectsSubnavView('feed');});
      }
      if(!data.roles.length){el(box,'p','Представляете компанию или вуз? Обратитесь в поддержку StudMatch для проверки полномочий. Принадлежность к вузу сама по себе не даёт права на публикацию от его имени.');return;}
      el(box,'h3','Аналитика организаций');
      el(box,'small','Показатели за период по действующим привязкам. События до одобрения не учитываются. Время московское.');
      const publishers=[];
      for(const role of data.roles){
        const canPublish=role.role==='publisher';if(canPublish)publishers.push(role);
        el(box,'strong',role.name+' · '+(canPublish?'Представитель':'Аналитик'));
        const tabs=el(box,'div','');tabs.style.cssText='display:flex;gap:6px;flex-wrap:wrap';
        const report=el(box,'div','');report.style.whiteSpace='pre-line';let seq=0;
        for(const days of [7,14,30]){
          const tab=button(tabs,days+' дней',async()=>{
            const current=++seq;report.textContent='Загрузка…';
            try {
              const res=await apiFetch(`${root}/${role.id}/stats?days=${days}`);if(current!==seq)return;
              if(res?.status!=='ok')throw Error();const x=res.stats;
              report.textContent=`Проектов сейчас: ${x.projects} · завершено: ${x.completed}\nЗа ${x.days} дней · Просмотры: ${x.views} · зрители: ${x.unique}\nОтклики: ${x.applications} · приглашения: ${x.invited} · вступления: ${x.joined}`;
            }catch{if(current===seq)report.textContent='Отчёт недоступен. Проверьте полномочия.';}
          });tab.dataset.orgDays=days;tab.style.cssText='width:auto;min-height:44px;flex:1;padding:8px';
        }
      }
      if(!publishers.length)return;
      el(box,'h3','Привязка проектов');
      el(box,'small','После проверки на карточке появится название организации, её представителям станет доступна сводная статистика. Редактирование проекта снимает привязку.');
      if(!data.projects.length)el(box,'p','Создайте проект и откройте набор, чтобы подать заявку.');
      for(const p of data.projects){
        el(box,'strong',p.title);
        const hint=el(box,'span','');hint.role='status';
        if(p.request)hint.textContent=({pending:'На проверке',approved:'Подтверждено',rejected:'Отклонено'})[p.status]+' · '+p.name;
        if(!p.request || p.status==='rejected'){
          const pick=el(box,'select','');pick.className='form-input';pick.setAttribute('aria-label','Организация для '+p.title);
          publishers.forEach(r=>pick.add(new Option((r.kind==='company'?'Компания':'Вуз')+' · '+r.name,r.id)));
          button(box,'Подать на проверку',()=>mutate('/submit',{project_id:p.id,representative:pick.value},hint)).dataset.orgSubmit=p.id;
        }else button(box,'Снять привязку',()=>{if(confirm('Убрать отметку организации и исключить проект из отчёта?'))mutate('/remove/'+p.request,{},hint);});
      }
    }
    try{const data=await apiFetch(root);if(data?.status!=='ok')throw Error();draw(data);}
    catch{box.textContent='Не удалось загрузить организации.';button(box,'Повторить',organizations);}
  }
  async function projectReputation() {
    const modal=document.getElementById('founderCandidatesModal');
    const box=document.createElement('section');
    box.style.cssText='display:grid;grid-template-columns:minmax(0,1fr);gap:14px;padding:14px;overflow-wrap:anywhere;line-height:1.55';
    document.getElementById('founderCandidatesList').replaceChildren(box);
    document.getElementById('candidatesModalTitle').textContent='Репутация и достижения';
    modal.style.display='flex';modal.classList.add('active');box.textContent='Загрузка…';
    const url='/api/webapp/project-reputation';
    function draw(data) {
      box.innerHTML=`<strong></strong><small>Учитываются завершённые проекты, в команде которых вы остались. Оценки каждого коллеги усредняются до одного голоса.</small>
        <p>Публикация открывает только сводку и достижения в команде и карточках ваших проектов. Тексты отзывов не публикуются.</p>
        <button id="repToggle" class="btn-secondary"></button><span role="status"></span>
        <button id="repTeams" class="btn-primary">Мои команды · Оставить отзыв</button><b>Последние отзывы</b>`;
      box.querySelector('strong').textContent=data.text;
      const btn=box.querySelector('#repToggle'),hint=box.querySelector('[role=status]');
      hint.textContent='Ваших отзывов на проверке: '+data.pending;
      btn.textContent=data.visible?'Скрыть репутацию':'Показывать репутацию';
      btn.onclick=async()=>{
        btn.disabled=true;
        try {
          const res=await apiFetch(url,{method:'POST',body:JSON.stringify({visible:!data.visible})});
          if(res?.status!=='ok'||res.reputation.visible!==!data.visible)throw Error();
          draw(res.reputation);
        } catch {btn.disabled=false;hint.textContent='Изменение не подтверждено. Повторите попытку.';}
      };
      box.querySelector('#repTeams').onclick=()=>showTeams();
      for(const row of data.feedback){const el=document.createElement('p');el.textContent=`${row.score}/5 · ${row.note||'Без комментария'}`;box.append(el);}
      if(!data.feedback.length)box.append('Пока нет одобренных отзывов.');
    }
    try {const res=await apiFetch(url);if(res?.status!=='ok')throw Error();draw(res.reputation);}
    catch {box.textContent='Репутация временно недоступна. Откройте раздел ещё раз.';}
  }
  function peerReview(box,row,member) {
    const button=document.createElement('button');button.className='btn-secondary';button.dataset.peer=member.id;box.append(button);
    const states={approved:'Одобрен',rejected:'Отклонён',pending:'На проверке'};
    if(member.review_status){button.disabled=true;button.textContent=states[member.review_status];return;}
    button.textContent='Оценить · '+member.name;
    button.onclick=()=>{
      if(box.querySelector('.peer-form'))return;
      const form=document.createElement('form');form.className='peer-form';form.style.cssText='display:grid;gap:10px;grid-template-columns:minmax(0,1fr)';
      form.innerHTML=`<strong></strong><select class="form-input" id="peerScore" required aria-label="Оценка"><option value="">Выберите оценку</option>${[5,4,3,2,1].map(n=>`<option value="${n}">${n} из 5</option>`).join('')}</select>
        <textarea id="peerText" class="form-input" aria-label="Комментарий" maxlength="400" placeholder="Как работалось вместе? Необязательно"></textarea>
        <small>Один отзыв на участника в каждом завершённом проекте. После проверки текст увидит получатель. Не указывайте личные данные.</small>
        <button class="btn-primary" id="peerSend">Отправить на проверку</button><button type="button" class="btn-secondary">Отмена</button><span role="status"></span>`;
      form.querySelector('strong').textContent=member.name+' · '+row.title;
      button.hidden=true;button.after(form);
      form.querySelector('[type=button]').onclick=()=>{form.remove();button.hidden=false;};
      form.onsubmit=async e=>{
        e.preventDefault();if(form.inert)return;form.inert=true;
        const body={target:member.id,score:Number(form.querySelector('select').value),note:form.querySelector('textarea').value.trim()};
        try {
          const res=await apiFetch(`/api/webapp/projects/${row.project_id}/reviews`,{method:'POST',body:JSON.stringify(body)});
          if(res?.status!=='ok')throw Error(typeof res?.detail==='string'?res.detail:'');
          form.remove();button.textContent=states.pending;button.hidden=false;button.disabled=true;
        } catch(err){form.inert=false;form.querySelector('span').textContent=err.message||'Отправка не подтверждена. Попробуйте ещё раз.';}
      };
    };
  }
  async function showTeams(id=null) {
    const modal=document.getElementById('founderCandidatesModal');
    const panel=document.createElement('div');panel.className='application-stack';
    document.getElementById('founderCandidatesList').replaceChildren(panel);
    document.getElementById('candidatesModalTitle').textContent='Мои команды';
    modal.style.display='flex';modal.classList.add('active');panel.textContent='Загрузка…';
    try {
      const res=await apiFetch('/api/webapp/teams');
      if(res?.status!=='ok')throw Error();
      panel.replaceChildren();
      for(const row of res.teams){
        if(id && String(row.project_id)!==String(id)) continue;
        const box=document.createElement('section');panel.append(box);
        box.style.cssText='display:grid;gap:12px;padding:12px;overflow-wrap:anywhere;grid-template-columns:minmax(0,1fr)';
        const owner=String(row.owner_id)===String(state.currentUser?.id),done=row.lifecycle==='completed';
        const el=(tag,text)=>{const n=document.createElement(tag);n.textContent=text;box.append(n);return n;};
        const field=(name,value)=>{const n=el('input','');n.name=name;n.value=value||'';n.className='form-input';n.style.minWidth='0';n.setAttribute('aria-label',({role:'Роль',chat:'Чат',positions:'Мест'})[name]);return n;};
        const btn=(action,label,body=()=>({}))=>{
          const n=el('button',label);n.className='btn-secondary';n.dataset.teamAction=action;
          n.onclick=async()=>{
            if(['remove','leave','complete'].includes(action)&&!window.confirm(label+'?'))return;
            if(box.inert)return;box.inert=true;
            try{
              const result=await apiFetch(`/api/webapp/projects/${encodeURIComponent(row.project_id)}/team`,{method:'POST',body:JSON.stringify({action,...body()})});
              if(result?.status!=='ok'||result._httpOk===false)throw Error();
              if(panel.isConnected)await showTeams(action==='leave'?null:id);
            }catch{showAppToast('Изменение не подтверждено. Проверьте данные и повторите.');}finally{box.inert=false;}
          };
        };
        el('h3',row.title);if(done)el('strong','Проект завершён');
        for(const m of row.members){
          if(m.avatar_url && safeUrl(m.avatar_url,true)){const img=el('img','');img.src=m.avatar_url;img.width=40;img.height=40;img.alt='';}
          el('strong',m.name);const lead=String(m.id)===String(row.owner_id);
          el('span',[lead?'Основатель':m.cofounder?'Сооснователь':'Участник',m.role].filter(Boolean).join(' · '));
          if(m.reputation?.text)el('small',m.reputation.text);
          if(done&&String(m.id)!==String(state.currentUser?.id))peerReview(box,row,m);
          if(owner&&!lead&&!done){
            const target=m.id, role=field('role',m.role);
            btn('role','Сохранить роль',()=>({target,role:role.value.trim()}));
            btn(m.cofounder?'demote':'promote',m.cofounder?'Снять статус сооснователя':'Назначить сооснователем',()=>({target}));
            btn('remove','Исключить '+m.name,()=>({target}));
          }
        }
        if(row.chat&&/^https:\/\/t\.me\//.test(row.chat)){const link=el('a','Открыть чат');link.href=row.chat;link.target='_blank';link.rel='noopener noreferrer';}
        const slots=[];
        for(const [role,count] of Object.entries(row.openings)){
          el('span',`${role} · свободно ${row.remaining[role]} из ${count}`);
          if(owner&&!done){const n=field('positions',count);n.type='number';n.min=1;slots.push([role,n]);}
        }
        if(slots.length)btn('openings','Сохранить места',()=>({openings:Object.fromEntries(slots.map(([key,n])=>[key,Number(n.value)]))}));
        if(owner&&!done){const chat=field('chat',row.chat);chat.placeholder='https://t.me/…';btn('chat','Сохранить чат',()=>({chat:chat.value.trim()}));btn('complete','Завершить проект');}
        if(done)btn('portfolio',row.portfolio?'Убрать из портфолио':'Добавить в портфолио',()=>({enabled:!row.portfolio}));
        if(!owner)btn('leave','Покинуть команду');
        el('h4','История команды');
        for(const e of row.history)el('small',`${e.at.slice(0,10)} · ${e.name} · ${({joined:'Вступление',leave:'Выход',remove:'Исключение',role:'Смена роли',chat:'Чат изменён',complete:'Завершение',promote:'Сооснователь',demote:'Участник',openings:'Изменение мест'})[e.action]||e.action}`);
      }
      if(!panel.children.length)panel.textContent='У вас пока нет команд';
    }catch{panel.textContent='Не удалось загрузить команды';}
  }
  async function openFounderCandidatesModal(projectId = null, projectTitle = '', subset = '') {
    const founder = projectId !== null;
    const modal = document.getElementById('founderCandidatesModal');
    document.getElementById('candidatesModalTitle').textContent = founder ? `Отклики: ${projectTitle}` : 'Мои отклики';
    if(subset) document.getElementById('candidatesModalTitle').textContent=subset==='joined'?'Мои команды':'Приглашения';
    const panel = document.createElement('div');
    panel.className = 'application-stack';
    document.getElementById('founderCandidatesList').replaceChildren(panel);
    panel.textContent = 'Загрузка…';
    modal.style.display = 'flex';
    modal.classList.add('active');
    let apps;
    try {
      const path = founder ? `projects/${encodeURIComponent(projectId)}/applications` : 'applications';
      const res = await apiFetch(`/api/webapp/${path}`);
      if (res?.status !== 'ok' || res._httpOk === false || !Array.isArray(res.applications)) throw new Error();
      apps = subset? res.applications.filter(row=>row.status===subset):res.applications;
    } catch {
      panel.innerHTML = '<p>Не удалось загрузить отклики.</p><button class="btn-secondary-sm">Повторить</button>';
      panel.querySelector('button').onclick = () => openFounderCandidatesModal(projectId, projectTitle, subset);
      return;
    }
    panel.innerHTML = `
      <div class="application-actions">
        <button class="btn-primary-sm">Активные</button><button class="btn-secondary-sm">История</button>
      </div>
      <select aria-label="Роль"><option value="">Все роли</option></select>
      <p role="alert"></p><section></section>`;
    const [activeBtn, historyBtn] = panel.querySelectorAll('button');
    const filter = panel.querySelector('select');
    const list = panel.querySelector('section');
    const error = panel.querySelector('[role=alert]');
    filter.hidden = !founder;
    for (const role of new Set(apps.map(app => app.role).filter(Boolean))) filter.add(new Option(role, role));
    if(subset) activeBtn.parentElement.style.display='none';
    let history = subset==='joined';
    const expanded = new Set();
    const saving = new Set();

    async function update(app, status) {
      if (saving.has(app.id)) return;
      saving.add(app.id);
      error.textContent = '';
      render();
      try {
        const res = await apiFetch(`/api/webapp/applications/${encodeURIComponent(app.id)}/status`, {
          method: 'POST', body: JSON.stringify({ status })
        });
        if (res?.status !== 'ok' || res._httpOk === false || res.application?.id !== app.id) throw new Error();
        Object.assign(app, res.application);
        if (subset && app.status==='joined') showAppToast('Вы в команде');
        if (founder && currentProjectsView === 'my') loadMyProjects();
        if (pastApplications.has(app.status)) showAppToast(applicationLabels.get(app.status));
      } catch {
        error.textContent = 'Статус не изменён. Обновите список или повторите попытку.';
      } finally {
        saving.delete(app.id);
        render();
      }
    }

    function render() {
      activeBtn.className = history ? 'btn-secondary-sm' : 'btn-primary-sm';
      historyBtn.className = history ? 'btn-primary-sm' : 'btn-secondary-sm';
      list.replaceChildren();
      for (const app of apps) {
        if (subset && app.status!==subset) continue;
        if (pastApplications.has(app.status) !== history || (filter.value && app.role !== filter.value)) continue;
        const row = document.createElement('article');
        row.className = 'candidate-app-item';
        const open = expanded.has(app.id);
        const name = founder ? app.candidate?.name || 'Кандидат' : app.title;
        const date = new Date(app.updated_at || app.created_at);
        row.innerHTML = `
          <strong>${escapeHtml(name)} · ${escapeHtml(app.role)}</strong>
          <span>${applicationLabels.get(app.status) || 'Нет данных'}</span>
          <small>${Number.isNaN(date.valueOf()) ? '' : date.toLocaleDateString('ru-RU')}</small>
          <button class="btn-secondary-sm" aria-expanded="${open}">${open ? 'Свернуть' : 'Подробнее'}</button>
          ${open ? applicationDetails(app, founder) : ''}
          <div class="application-actions"></div>`;
        row.querySelector('button').onclick = () => {
          if (open) expanded.delete(app.id); else expanded.add(app.id);
          if (!open && founder && app.status === 'pending') update(app, 'viewed');
          else render();
        };
        for (const status of nextApplicationActions(app.status, founder)) {
          const button = document.createElement('button');
          button.className = 'btn-secondary-sm';
          button.dataset.status = status;
          button.textContent = applicationActions.get(status);
          button.disabled = saving.has(app.id);
          button.onclick = () => update(app, status);
          row.lastElementChild.append(button);
        }
        list.append(row);
      }
      if (!list.childElementCount) list.textContent = subset==='joined'?'Вы ещё не вступили в команду':subset==='invited'?'Пока нет приглашений':history ? 'История пока пуста' : 'Нет активных откликов';
    }
    activeBtn.onclick = () => { history = false; render(); };
    historyBtn.onclick = () => { history = true; render(); };
    filter.onchange = render;
    render();
  }

  function closeFounderCandidatesModal() {
    const modal = document.getElementById("founderCandidatesModal");
    if (!modal) return;
    triggerHaptic("light");
    modal.classList.remove("active");
    modal.style.display = "none";
  }

  const projectFields = [
    ['category', 'Категория'], ['skills', 'Навыки'], ['openings', 'Свободные места', 'textarea'],
    ['experience', 'Опыт'], ['format', 'Формат работы'], ['hours', 'Часов в неделю', 'number'],
    ['city', 'Город'], ['university', 'Вуз'], ['start_date', 'Начало', 'date'],
    ['end_date', 'Окончание', 'date'], ['deadline', 'Приём заявок до', 'date'],
    ['team_size', 'Размер команды', 'number'], ['recruitment', 'Набор', 'select'],
  ];
  const recruitmentLabels = { open: 'Открыт', paused: 'Приостановлен', closed: 'Закрыт' };

  function projectFieldText(key, value) {
    if (key === 'skills') return parseRolesList(value).join(', ');
    if (key === 'openings') return Object.entries(value || {}).map(([role, n]) => `${role}: ${n}`).join('\n');
    return String(value ?? '');
  }

  function renderProjectExtras(details) {
    const box = document.getElementById('detailProjectExtras');
    box.replaceChildren();
    for (const [key, label, type] of projectFields) {
      let text = projectFieldText(key, details[key]);
      if (!text) continue;
      if (type === 'date') text = text.split('-').reverse().join('.');
      if (key === 'recruitment') text = recruitmentLabels[text] || text;
      const row = document.createElement('p');
      row.className = 'project-detail-desc';
      row.textContent = `${label}: ${text.replaceAll('\n', ', ')}`;
      box.append(row);
    }
    box.hidden = !box.childElementCount;
  }

  async function loadProjectDirectory() {
    try {
      const data = await apiFetch('/api/webapp/projects/directory');
      for (const key of ['roles', 'skills', 'categories']) {
        const list = document.getElementById('project' + key[0].toUpperCase() + key.slice(1));
        if (Array.isArray(data?.[key])) list.replaceChildren(...data[key].map(v => new Option(v, v)));
      }
    } catch { /* Свободный ввод работает и без справочника. */ }
  }

  function setupProjectExtras(details) {
    document.getElementById('projectExtras').open = !!Object.keys(details).length;
    const box = document.getElementById('projectExtraFields');
    box.replaceChildren();
    for (const [key, title, type = 'text'] of projectFields) {
      const label = document.createElement('label');
      label.className = 'filter-label';
      label.style.display = 'block';
      label.textContent = title;
      const field = document.createElement(['select', 'textarea'].includes(type) ? type : 'input');
      field.dataset.projectField = key;
      field.className = type === 'select' ? 'filter-select' : type === 'textarea' ? 'career-textarea' : 'filter-input';
      if (field.tagName === 'INPUT') field.type = type;
      if (type === 'number') field.min = '1';
      if (key === 'hours') field.max = '168';
      if (key === 'category') field.setAttribute('list', 'projectCategories');
      if (key === 'skills') {
        field.setAttribute('list', 'projectSkills');
        field.placeholder = 'Через запятую';
      }
      if (key === 'openings') {
        label.textContent += ' (по одной роли на строку)';
        field.placeholder = 'Дизайнер: 2\nАналитик: 1';
      }
      if (key === 'recruitment') {
        field.add(new Option('Не указан', ''));
        for (const [value, text] of Object.entries(recruitmentLabels)) field.add(new Option(text, value));
      }
      field.value = projectFieldText(key, details[key]);
      label.append(field);
      box.append(label);
    }
    loadProjectDirectory();
  }

  function readProjectExtras() {
    const details = {};
    for (const field of document.querySelectorAll('#projectExtras [data-project-field]')) {
      const key = field.dataset.projectField;
      const value = field.value.trim();
      const invalid = message => {
        document.getElementById('projectExtras').open = true;
        field.focus();
        showAppToast(message);
        return null;
      };
      if (!field.validity.valid) return invalid(field.type === 'date' ? 'Проверьте дату' :
        key === 'hours' ? 'Укажите целое число часов от 1 до 168' : 'Укажите целое положительное число участников');
      if (!value) continue;
      if (key === 'skills') {
        const skills = [...new Set(parseRolesList(value))];
        if (skills.length) details.skills = skills;
      } else if (key === 'openings') {
        const openings = new Map();
        for (const line of value.split('\n').filter(s => s.trim())) {
          const match = line.match(/^(.+):\s*([1-9]\d*)\s*$/);
          const role = match?.[1].trim();
          if (!role || !Number.isSafeInteger(Number(match[2])) || openings.has(role)) {
            return invalid('Укажите каждую роль один раз, например «Дизайнер: 2»');
          }
          openings.set(role, Number(match[2]));
        }
        details.openings = Object.fromEntries(openings);
      } else if (field.type === 'number') {
        if (!Number.isSafeInteger(field.valueAsNumber)) return invalid('Проверьте число');
        details[key] = field.valueAsNumber;
      } else {
        if (key === 'end_date' && details.start_date > value) return invalid('Окончание не может быть раньше начала');
        details[key] = value;
      }
    }
    return details;
  }

  function openProjectCreateModal(projectToEdit = null) {
    const modal = document.getElementById("projectCreateModal");
    if (!modal) return;
    triggerHaptic("medium");

    document.getElementById('draftProjectBtn').hidden = Boolean(projectToEdit);
    const titleEl = document.getElementById("projectModalTitle");
    const editIdInput = document.getElementById("projectEditId");
    const titleInput = document.getElementById("projectInputTitle");
    const pitchInput = document.getElementById("projectInputPitch");
    const descInput = document.getElementById("projectInputDesc");
    const stageSelect = document.getElementById("projectInputStage");
    const condSelect = document.getElementById("projectInputConditions");
    const rolesInput = document.getElementById("projectInputRoles");
    const demoInput = document.getElementById("projectInputDemo");
    const deckUrlInput = document.getElementById("projectInputDeckUrl");
    const deckNameEl = document.getElementById("projectDeckFileName");
    const saveBtn = document.getElementById("saveProjectBtn");

    setupProjectExtras(projectToEdit?.details || {});
    if (projectToEdit) {
      if (titleEl) titleEl.textContent = "Редактировать проект";
      if (editIdInput) editIdInput.value = projectToEdit.id;
      if (titleInput) titleInput.value = projectToEdit.title || "";
      if (pitchInput) pitchInput.value = projectToEdit.pitch || "";
      if (descInput) descInput.value = projectToEdit.description || "";
      if (stageSelect) stageSelect.value = projectToEdit.stage || "idea";
      if (condSelect) condSelect.value = projectToEdit.conditions || "За опыт / pet-проект";
      if (rolesInput) {
        rolesInput.value = Array.isArray(projectToEdit.required_roles)
          ? projectToEdit.required_roles.join(", ")
          : (projectToEdit.required_roles || "");
      }
      if (demoInput) demoInput.value = projectToEdit.demo_url || "";
      if (deckUrlInput) deckUrlInput.value = projectToEdit.pitchdeck_url || "";
      if (deckNameEl) {
        setSymbolLabel(deckNameEl, projectToEdit.pitchdeck_url ? "✓ Презентация прикреплена" : "Прикрепить презентацию / питчдек (PDF до 20MB)");
      }
      if (saveBtn) setSymbolLabel(saveBtn, "Сохранить и отправить на проверку");
    } else {
      if (titleEl) titleEl.textContent = "Новый проект";
      if (editIdInput) editIdInput.value = "";
      if (titleInput) titleInput.value = "";
      if (pitchInput) pitchInput.value = "";
      if (descInput) descInput.value = "";
      if (stageSelect) stageSelect.value = "idea";
      if (condSelect) condSelect.value = "За опыт / pet-проект";
      if (rolesInput) rolesInput.value = "";
      if (demoInput) demoInput.value = "";
      if (deckUrlInput) deckUrlInput.value = "";
      if (deckNameEl) deckNameEl.textContent = "Прикрепить презентацию / питчдек (PDF до 20MB)";
      if (saveBtn) setSymbolLabel(saveBtn, "Отправить на проверку");
    }

    window.formDrafts?.open('project', modal, () => state.currentUser?.id, projectToEdit ? projectToEdit.id || null : 'new');
    modal.style.display = "flex";
    modal.classList.add("active");
  }

  function closeProjectCreateModal() {
    const modal = document.getElementById("projectCreateModal");
    if (!modal) return;
    triggerHaptic("light");
    modal.classList.remove("active");
    modal.style.display = "none";
  }

  async function saveProject(draft = false) {
    const clearDraft = window.formDrafts?.onSuccess('project');
    const draftBtn = document.getElementById('draftProjectBtn');
    if (draftBtn.disabled) return;
    const editId = document.getElementById("projectEditId")?.value;
    const title = document.getElementById("projectInputTitle")?.value.trim() || "";
    const pitch = document.getElementById("projectInputPitch")?.value.trim() || "";
    const description = document.getElementById("projectInputDesc")?.value.trim() || "";
    const stage = document.getElementById("projectInputStage")?.value || "idea";
    const conditions = document.getElementById("projectInputConditions")?.value.trim() || "За опыт / pet-проект";
    const rawRoles = document.getElementById("projectInputRoles")?.value.trim() || "";
    const required_roles = rawRoles ? rawRoles.split(",").map((r) => r.trim()).filter(Boolean) : [];
    const demo_url = document.getElementById("projectInputDemo")?.value.trim() || null;
    const pitchdeck_url = document.getElementById("projectInputDeckUrl")?.value.trim() || null;
    const saveBtn = document.getElementById("saveProjectBtn");

    if (!title) {
      showAppToast("Укажите название проекта");
      return;
    }
    if (!pitch) {
      showAppToast("Укажите краткий питч проекта");
      return;
    }
    if (!description) {
      showAppToast("Опишите ваш проект и цели");
      return;
    }
    const details = readProjectExtras();
    if (!details) return;
    draftBtn.disabled = true;

    if (saveBtn) {
      saveBtn.disabled = true;
      saveBtn.innerHTML = symbolHTML("⏳ Сохранение...");
    }

    const payload = {
      title,
      pitch,
      description,
      stage,
      conditions,
      required_roles,
      details,
      demo_url,
      ...(!editId && draft ? { draft: true } : {}),
      pitchdeck_url,
    };

    try {
      let res = null;
      if (editId) {
        res = await apiFetch(`/api/webapp/projects/${editId}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
      } else {
        res = await apiFetch("/api/webapp/projects", {
          method: "POST",
          body: JSON.stringify(payload),
        });
      }

      if (res && res.status === "ok") {
        triggerHaptic("success");
        clearDraft?.();
        showAppToast(draft ? 'Черновик сохранён' : 'Проект отправлен на проверку');
        closeProjectCreateModal();
        if (currentProjectsView === "feed") {
          loadProjectsFeed();
        } else if (currentProjectsView === "my") {
          loadMyProjects();
        } else {
          loadFeed();
        }
      } else {
        showAppToast(res?.detail || "Не удалось сохранить проект");
      }
    } catch (err) {
      console.error("Save project error:", err);
      showAppToast("Ошибка сети при сохранении проекта");
    } finally {
      if (saveBtn) {
        saveBtn.disabled = false;
        draftBtn.disabled = false;
        saveBtn.innerHTML = symbolHTML(editId ? "Сохранить и отправить на проверку" : "Отправить на проверку");
      }
    }
  }

  function setupProjectsListeners() {
    pxInit();
    // 1. Projects Subnav toggle buttons
    document.getElementById("btnProjectsSubnavSwipe")?.addEventListener("click", () => {
      setProjectsSubnavView("swipe");
    });
    document.getElementById("btnProjectsSubnavFeed")?.addEventListener("click", () => {
      setProjectsSubnavView("feed");
    });
    document.getElementById("btnProjectsSubnavMy")?.addEventListener("click", () => {
      setProjectsSubnavView("my");
    });

    // 2. Stage chips
    document.querySelectorAll("#projectsStageChips .project-stage-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        triggerHaptic("light");
        document.querySelectorAll("#projectsStageChips .project-stage-chip").forEach((c) => c.classList.remove("active"));
        chip.classList.add("active");
        projectsActiveStage = chip.dataset.stage || "all";
        loadProjectsFeed();
      });
    });

    // 3. Role chips
    document.querySelectorAll("#projectsRoleChips .project-role-chip").forEach((chip) => {
      chip.addEventListener("click", () => {
        triggerHaptic("light");
        document.querySelectorAll("#projectsRoleChips .project-role-chip").forEach((c) => c.classList.remove("active"));
        chip.classList.add("active");
        projectsActiveRole = chip.dataset.role || "all";
        loadProjectsFeed();
      });
    });

    // 4. Search input with debounce
    const searchInput = document.getElementById("projectsSearchInput");
    const clearBtn = document.getElementById("projectsSearchClearBtn");

    searchInput?.addEventListener("input", (e) => {
      const val = e.target.value;
      if (clearBtn) clearBtn.style.display = val ? "block" : "none";
      if (projectsSearchTimeout) clearTimeout(projectsSearchTimeout);
      projectsSearchTimeout = setTimeout(() => {
        projectsSearchQuery = val;
        loadProjectsFeed();
      }, 350);
    });

    clearBtn?.addEventListener("click", () => {
      if (searchInput) searchInput.value = "";
      clearBtn.style.display = "none";
      projectsSearchQuery = "";
      loadProjectsFeed();
    });

    // 5. Create project triggers
    document.getElementById("openProjectCreateBtn")?.addEventListener("click", () => openProjectCreateModal());
    document.getElementById("projectsComposerCard")?.addEventListener("click", () => openProjectCreateModal());
    document.getElementById("btnMyCreateProject")?.addEventListener("click", () => openProjectCreateModal());

    // 6. Project Create Modal close, save & backdrop
    document.getElementById("projectCreateCloseBtn")?.addEventListener("click", () => {
      closeProjectCreateModal();
    });
    document.getElementById("saveProjectBtn")?.addEventListener("click", () => saveProject());
    document.getElementById('draftProjectBtn')?.addEventListener('click', () => saveProject(true));

    const projectCreateModalEl = document.getElementById("projectCreateModal");
    projectCreateModalEl?.addEventListener("click", (e) => {
      if (e.target === projectCreateModalEl) {
        closeProjectCreateModal();
      }
    });

    // 7. Pitchdeck File Upload Trigger
    const uploadTrigger = document.getElementById("projectDeckUploadTrigger");
    const fileInput = document.getElementById("projectInputDeckFile");
    const deckFileName = document.getElementById("projectDeckFileName");
    const deckUrlInput = document.getElementById("projectInputDeckUrl");

    uploadTrigger?.addEventListener("click", () => {
      fileInput?.click();
    });

    fileInput?.addEventListener("change", async (e) => {
      const file = e.target.files?.[0];
      if (!file) return;

      if (file.size > 20 * 1024 * 1024) {
        showAppToast("Файл слишком большой (максимум 20MB)");
        fileInput.value = "";
        return;
      }

      if (deckFileName) setSymbolLabel(deckFileName, `⏳ Загрузка ${file.name}...`);

      try {
        const formData = new FormData();
        formData.append("file", file);

        const initData = window.Telegram?.WebApp?.initData || "";
        const token = localStorage.getItem("studmatch_token") || "";

        const headers = {};
        if (initData) headers["X-Telegram-Init-Data"] = initData;
        if (token) headers["Authorization"] = `Bearer ${token}`;

        const resp = await fetch("/api/webapp/projects/upload_deck", {
          method: "POST",
          headers,
          body: formData,
        });

        const resData = await resp.json();
        if (resp.ok && resData.url) {
          triggerHaptic("success");
          if (deckUrlInput) deckUrlInput.value = resData.url;
          if (deckFileName) setSymbolLabel(deckFileName, `✓ ${resData.filename || file.name}`);
          showAppToast("Презентация прикреплена! 📄");
        } else {
          throw new Error(resData.detail || "Upload error");
        }
      } catch (err) {
        console.error("Upload deck error:", err);
        triggerHaptic("error");
        if (deckFileName) deckFileName.textContent = "Ошибка загрузки. Попробуйте еще раз";
        showAppToast("Не удалось загрузить файл");
      }
    });

    // 8. Project Details Modal close & backdrop
    document.getElementById("projectDetailsCloseBtn")?.addEventListener("click", () => {
      closeProjectDetailsModal();
    });
    const projectDetailsModalEl = document.getElementById("projectDetailsModal");
    projectDetailsModalEl?.addEventListener("click", (e) => {
      if (e.target === projectDetailsModalEl) {
        closeProjectDetailsModal();
      }
    });

    // 9. Founder Candidates Modal close & backdrop
    document.getElementById('myApplications')?.addEventListener('click', () => openFounderCandidatesModal());
    document.getElementById("founderCandidatesCloseBtn")?.addEventListener("click", () => {
      closeFounderCandidatesModal();
    });
    const founderCandidatesModalEl = document.getElementById("founderCandidatesModal");
    founderCandidatesModalEl?.addEventListener("click", (e) => {
      if (e.target === founderCandidatesModalEl) {
        closeFounderCandidatesModal();
      }
    });
  }

  // ─── Hall of Fame (Зал Славы) Logic ─────────────────────────
  let hallOfFameScope = "all"; // 'all' | 'university'


  function openHallOfFame() {
    guide?.hint('rating');
    triggerHaptic("medium");
    const modal = document.getElementById("hallOfFameModal");
    if (modal) {
      modal.classList.add("active");
      loadHallOfFame(hallOfFameScope);
    }
  }

  function closeHallOfFame() {
    ++hallRequest;
    triggerHaptic("light");
    const modal = document.getElementById("hallOfFameModal");
    if (modal) {
      modal.classList.remove("active");
    }
  }

  // Only rank and score samples from this Mini App session. Never cache profiles.
  const hallHistory = new Map();
  let hallRequest = 0;
  const hallEl = id => document.getElementById(id);
  const hallMotion = () => !matchMedia('(prefers-reduced-motion: reduce)').matches;
  const hallTier = rank => !rank ? 'Вне зачёта' : rank <= 3 ? 'Пьедестал' :
    rank <= 10 ? 'Топ-10' : rank <= 50 ? 'Топ-50' : 'Общий зачёт';

  function hallTrend(samples) {
    if (samples.length < 2) return '';
    const ranks = samples.map(s => s.rank);
    const delta = ranks.at(-2) - ranks.at(-1);
    const best = Math.min(...ranks);
    if (ranks.every(r => r === best)) return '<span class="trend" aria-label="Без изменений">—</span>';
    const span = Math.max(1, Math.max(...ranks) - best);
    const points = ranks.map((r,i) => `${2 + i*46/(ranks.length-1)},${2 + (r-best)*16/span}`).join(' ');
    return `<span class="trend ${delta < 0 ? 'lost' : ''}" title="Места: ${ranks.join(' → ')}">
      <svg viewBox="0 0 50 20" role="img" aria-label="Места: ${ranks.join(', ')}"><polyline points="${points}" stroke="currentColor" fill="none" stroke-width="2"/></svg>
      ${delta ? (delta > 0 ? '↑' : '↓') + Math.abs(delta) : '—'}</span>`;
  }

  function hallAvatar(u) {
    const frame = {frame_gold:'frame-gold',frame_neon:'frame-neon',frame_headman:'frame-headman'}[u.equipped_frame] || '';
    return `<img class="portrait ${frame}" alt="" src="${escapeHtml(u.avatar_url || '/static/webapp/assets/default_avatar.jpg')}">`;
  }

  async function hallAwards() {
    const request = ++hallRequest;
    triggerHaptic('light');
    hallTabs('awards');
    hallEl('hallStickyBar').hidden = true;
    hallEl('hallOfFameBody').innerHTML = `<section id="hallAwards">
      <div class="cup"><img src="/static/webapp/assets/mascot_hero_3d.jpg" alt="Маскот StudMatch"><img src="/static/webapp/icons/rating.svg" alt="Кубок"></div>
      <h3>Лига StudMatch</h3>
      <div id="seasonMenu"></div><div id="seasonTable" aria-live="polite">Загрузка…</div>
      <details><summary>Как получить награды?</summary>
      <p>Зачёт по положительному приросту за календарную неделю с понедельника и месяц (МСК). При равенстве выше тот, кто раньше достиг результата. Первые три места получают медали.</p>
      <p>От 50 участников с приростом за месяц топ-50 также получает дни Premium / зачёты / суперлайки:</p>
      ${['1 · 30 / 500 / 10','2 · 21 / 350 / 7','3 · 14 / 250 / 5','4–10 · 7 / 150 / 3','11–25 · 0 / 75 / 2','26–50 · 0 / 30 / 1'].map((line,i)=>`<div class="place metal${i+1}"><span class="${i<3?'medal':''}">${line.split(' · ')[0]}</span>${line.split(' · ')[1]}</div>`).join('')}
      <p>Постоянная лига определяется рекордом с начала учёта: Новичок · 0, Бронзовая · 100, Серебряная · 300, Золотая · 700, Бриллиантовая · 1500, Мастер · 3000, Легенда StudMatch · 6000.</p></details>
      <button id="hallReturn">Вернуться к рейтингу</button></section>`;
    hallEl('hallReturn').onclick = () => loadHallOfFame(hallOfFameScope);
    try {
      const data = await apiFetch('/api/webapp/league');
      if (request!==hallRequest) return;
      if (data?._httpOk===false || data?.status!=='ok') throw Error('Season unavailable');
      const menu=hallEl('seasonMenu');
      const tabs={week:'Неделя',month:'Месяц',schools:'Вузы',winners:'Победители',prizes:'Мои награды'};
      menu.innerHTML=Object.entries(tabs).map(([k,label])=>`<button data-season="${k}">${label}</button>`).join('');
      function draw(k) {
        for (const btn of menu.children) btn.setAttribute('aria-pressed',String(btn.dataset.season===k));
        const period=data[k];
        const items=period.items || period;
        const title=period.items?`С ${period.start} до ${period.end} · МСК`:
          k==='schools'?'Средний балл · от 5 видимых участников':tabs[k];
        hallEl('seasonTable').innerHTML=`<p>${escapeHtml(title)}</p>` + (items.length?items.map(r=>{
          const meta = r.kind?`${r.kind==='week'?'Неделя':'Месяц'} с ${r.start}`:k==='schools'?`Участников: ${r.count}`:'';
          const prize = k==='prizes' && r.credits?`<small>Premium: ${r.days} д. · ${r.credits} зач. · ${r.superlikes} суперл.</small>`:'';
          return `<div class="place metal${Number(r.rank)} ${r.me?'mine':''}"><span class="${r.rank<=3?'medal':''}">${Number(r.rank)}</span><span class="who">${escapeHtml(r.name)}${r.me?' · Вы':''}<small>${escapeHtml(meta)}</small>${prize}</span><b>${k==='schools'?Number(r.score):'+'+Number(r.gain)}</b></div>`;
        }).join(''):'<p>Пока нет результатов. Посмотрите другие разделы или правила начисления.</p>');
      }
      for (const btn of menu.children) btn.onclick=()=>draw(btn.dataset.season);
      draw('week');
    } catch {
      if (request!==hallRequest) return;
      hallEl('seasonTable').innerHTML='<p>Не удалось загрузить сезоны</p><button id="seasonRetry">Повторить</button>';
      hallEl('seasonRetry').onclick=hallAwards;
    }
  }

  function hallTabs(scope) {
    for (const [id,key] of [['hallTabAll','all'],['hallTabUniv','university'],['hallPrizes','awards']]) {
      hallEl(id).setAttribute('aria-pressed',String(scope === key));
    }
    hallEl('hallOfFameBody').scrollTop = 0;
    hallEl('hallOfFameBody').setAttribute('aria-busy','false');
  }

  async function loadHallOfFame(scope = 'all') {
    hallOfFameScope = scope;
    const ticket = ++hallRequest;
    const owner = state.currentUser?.id;
    const body = hallEl('hallOfFameBody');
    const bar = hallEl('hallStickyBar');
    hallTabs(scope);
    bar.hidden = true;
    body.setAttribute('aria-busy','true');
    body.innerHTML = '<p role="status">Загрузка рейтинга…</p>';
    try {
      const d = await apiFetch(`/api/webapp/hall_of_fame?scope=${scope}`);
      if (ticket !== hallRequest || owner !== state.currentUser?.id) return;
      if (d?._httpOk === false || d?.status !== 'ok' || d.scope !== scope || !Array.isArray(d.leaderboard)) throw Error('Unavailable');
      const rows = d.leaderboard;
      const key = JSON.stringify([owner,scope,d.university_name]);
      const prev = hallHistory.get(key) || new Map();
      const next = new Map();
      const sample = (id,rank,score,prior) => {
        const history = rank ? [...(prev.get(id)||[]).slice(-9),{rank,score}] : [];
        next.set(id,history);
        if (!prior || !rank) return hallTrend(history);
        return [1,7,30].map(days=>`<span data-compare="${days}" ${days===1?'':'hidden'}>${prior[days] ? hallTrend([{rank:prior[days]},{rank}]) : '<span title="История пока не накоплена">·</span>'}</span>`).join('');
      };
      const scoreTag = score => `<span class="points">${Number(score)}</span>`;
      function entry(u) {
        const trend = sample(u.user_id,u.rank,u.rating_score,u.history);
        const badges = (u.is_verified ? uiIcon('verified').outerHTML : '') + (u.is_premium ? uiIcon('premium').outerHTML : '');
        const label = `<b>${escapeHtml(u.name)}${u.is_me?' · Вы':''}${badges}</b>`;
        const meta = [u.university_name,u.faculty,u.course && `${u.course} курс`].filter(Boolean).join(' · ');
        const attrs = `data-uid="${Number(u.user_id)}" class="metal${u.rank} ${u.is_me?'mine':''}`;
        if (u.rank <= 3) return `<button ${attrs} podium-col">
          <span class="face">${u.rank===1?'<img class="royal" src="/static/webapp/icons/crown.svg" alt="Победитель">':''}${hallAvatar(u)}<span class="medal">${u.rank}</span></span>
          ${label}<small>${escapeHtml(u.university_name || u.faculty || 'Студент')}</small>
          <span class="step">${scoreTag(u.rating_score)}${trend}</span></button>`;
        return `<button ${attrs} place"><strong>#${u.rank}</strong>${hallAvatar(u)}<span class="who">${label}<small>${escapeHtml(meta || 'Студент')}</small></span>${trend}${scoreTag(u.rating_score)}</button>`;
      }
      const missing = scope === 'university' && !d.has_university;
      const podium = [1,0,2].map(i=>rows[i]).filter(Boolean);
      body.innerHTML = rows.length ? `
        <div class="leagueCaption">${scope==='all'?'Все вузы':escapeHtml(d.university_name || 'Мой вуз')} · За всё время</div>
        <div id="hallPodiumContainer">${podium.map(entry).join('')}</div>
        <div class="leagueCaption">${d.my_history?'Изменение места · точка означает нет данных':prev.size?'Изменение места с прошлого просмотра':'Динамика появится при следующем просмотре'}</div>
        <div id="hallListContainer">${rows.slice(3).map(entry).join('')}</div>` :
        `<p>${missing?'Укажите вуз в профиле, чтобы увидеть свой рейтинг.':scope==='all'?'Пока нет доступных анкет.':'В вашем вузе пока нет участников.'}</p><button id="hallBack">${scope==='all'?'Вернуться в профиль':'Смотреть все вузы'}</button>`;
      if (!rows.length) hallEl('hallBack').onclick = () => scope==='all'?closeHallOfFame():loadHallOfFame('all');
      body.querySelectorAll('[data-uid]').forEach(el => {
        el.onclick = () => { triggerHaptic('light'); openDetailsSheet(Number(el.dataset.uid),{source:'hall'}); };
      });
      const last = prev.get('self')?.at(-1);
      const rank = d.my_rank;
      const target = rank > 50 ? 50 : rank > 10 ? 10 : rank > 3 ? 3 : 1;
      const goal = rows[target-1]?.rating_score;
      const gap = Math.round((goal-d.my_score)*10)/10;
      const hint = !rank ? 'Проверьте видимость анкеты' : rank===1 ? 'Вы на первом месте' :
        gap > 0 ? `До результата №${target} — ${gap} б.` : `Ваш результат · ${d.my_score} б.`;
      hallEl('leagueMe').innerHTML = `<div><b id="hallMyRankDisplay">${rank?'#'+rank:'—'}</b> · <span class="tier">${escapeHtml(d.league?.title || hallTier(rank))}</span> ${sample('self',rank,d.my_score,d.my_history)}</div>
        ${d.league?`<small>Рекорд: ${d.league.peak} · ${d.league.next?'Следующая лига: '+d.league.next:'Высшая лига'}</small>`:''}
        <strong id="hallMyScoreDisplay">${scoreTag(d.my_score)} б.</strong><small>${hint}</small>
        ${goal>0 && rank?`<progress max="${goal}" value="${Math.max(0,Math.min(goal,d.my_score))}" aria-label="Прогресс до цели"></progress>`:''}`;
      bar.hidden = missing;
      if (d.my_history && rows.length) {
        body.insertAdjacentHTML('afterbegin','<div class="scopes"><button data-days="1" aria-pressed="true">Сутки</button><button data-days="7">7 дней</button><button data-days="30">30 дней</button></div>');
        const controls = body.querySelectorAll('[data-days]');
        controls.forEach(btn=>btn.onclick=()=>{
          controls.forEach(other=>other.setAttribute('aria-pressed',String(other===btn)));
          hallEl('hallOfFameModal').querySelectorAll('[data-compare]').forEach(el=>el.hidden=el.dataset.compare!==btn.dataset.days);
        });
      }
      let promotion = false;
      if (owner && d.league && !missing) {
        try {
          const storageKey = `sm:league:${owner}`;
          const oldLevel = Number(localStorage.getItem(storageKey));
          promotion = oldLevel>0 && d.league.level>oldLevel;
          localStorage.setItem(storageKey,String(d.league.level));
        } catch { /* Storage is optional in embedded browsers. */ }
      }
      hallHistory.set(key,next);
      if (hallHistory.size>4) hallHistory.delete(hallHistory.keys().next().value);
      if (hallMotion()) {
        for (const el of hallEl('hallOfFameModal').querySelectorAll('.points')) {
          const uid = el.closest('[data-uid]')?.dataset.uid;
          const from = prev.get(uid?Number(uid):'self')?.at(-1)?.score;
          const to = Number(el.textContent);
          if (from==null || from===to) continue;
          const start = performance.now();
          function tick(now) {
            if (ticket!==hallRequest) return;
            const f = Math.max(0,Math.min(1,(now-start)/420));
            el.textContent = String(Math.round((from+(to-from)*f)*10)/10);
            if (f<1) requestAnimationFrame(tick);
          }
          requestAnimationFrame(tick);
        }
        if (promotion || (last && rank && hallTier(last.rank)!==hallTier(rank))) {
          bar.querySelector('.tier').animate([{opacity:0,transform:'translateY(7px)'},{opacity:1,transform:'none'}],450);
          if (promotion || (rank<=3 && last?.rank>3 && (!d.my_history || d.my_history['1']))) {
            triggerHaptic('success');
            for (let i=0;i<24;i++) {
              const bit = document.createElement('i');
              bit.className='confetti';
              bit.style.left = `${(i*37)%99}%`;
              bit.style.animationDelay = `${i*18}ms`;
              body.append(bit);
              setTimeout(()=>bit.remove(),1800);
            }
          }
        }
      }
    } catch (e) {
      if (ticket!==hallRequest) return;
      bar.hidden = true;
      body.innerHTML='<p role="alert">Не удалось загрузить рейтинг.</p><button id="hallRetry">Повторить</button>';
      hallEl('hallRetry').onclick=()=>loadHallOfFame(scope);
    } finally {
      if (ticket===hallRequest) body.setAttribute('aria-busy','false');
    }
  }

  function setupHallOfFameListeners() {
    hallEl('hallPrizes').onclick = hallAwards;
    const openBtn = document.getElementById("openHallOfFameBtn");
    const closeBtn = document.getElementById("closeHallOfFameBtn");
    const tabAll = document.getElementById("hallTabAll");
    const tabUniv = document.getElementById("hallTabUniv");
    const boostBtn = document.getElementById("openRatingInfoBtn");
    const ratingModal = document.getElementById("ratingInfoModal");
    const closeRatingBtn = document.getElementById("closeRatingInfoBtn");

    if (openBtn) {
      openBtn.addEventListener("click", () => openHallOfFame());
    }
    if (closeBtn) {
      closeBtn.addEventListener("click", () => closeHallOfFame());
    }
    if (tabAll) {
      tabAll.addEventListener("click", () => {
        triggerHaptic("light");
        loadHallOfFame("all");
      });
    }
    if (tabUniv) {
      tabUniv.addEventListener("click", () => {
        triggerHaptic("light");
        loadHallOfFame("university");
      });
    }
    if (boostBtn) {
      boostBtn.addEventListener("click", () => {
        triggerHaptic("medium");
        if (ratingModal) ratingModal.style.display = "flex";
      });
    }

    const pick = document.getElementById("openBotAchievementsBtn");
    const form = document.getElementById("diplomaForm");
    const file = document.getElementById("diplomaFile");
    const submit = document.getElementById("submitDiplomaBtn");
    const chat = document.getElementById("openAchievementChat");
    const status = document.getElementById("diplomaStatus");
    if (!ratingModal || !form || !pick || !file || !submit || !chat || !status) return;
    const info = ratingModal.querySelector(".modal-body");
    const heading = ratingModal.querySelector(".modal-title");
    const originalTitle = heading.textContent;
    const filename = document.getElementById("diplomaFilename");
    const replace = document.getElementById("replaceDiplomaBtn");
    let busy = false;

    function showEditor(active) {
      info.style.display = active ? "none" : "";
      heading.textContent = active ? "Добавить достижение" : originalTitle;
      form.style.display = active ? "block" : "none";
      submit.style.display = active ? "" : "none";
      pick.style.display = chat.style.display = active ? "none" : "";
    }
    function setBusy(value) {
      busy = value;
      for (const control of [...form.elements, pick, chat, submit, closeRatingBtn]) {
        if (control) control.disabled = value;
      }
    }
    let submissionKey;
    const check = document.createElement('button');
    check.type = 'button';
    check.textContent = 'Проверить статус';
    check.hidden = true;
    status.after(check);

    function resetDiploma() {
      if (!busy) setBusy(false);
      submissionKey = null;
      check.hidden = true;
      delete submit.dataset.uncertain;
      submit.textContent = 'Отправить на проверку';
      submit.disabled = false;
      form.reset();
      filename.textContent = status.textContent = "";
      showEditor(false);
    }
    function closeRating() {
      if (busy) return;
      resetDiploma();
      ratingModal.style.display = "none";
    }
    closeRatingBtn?.addEventListener("click", closeRating);
    ratingModal.addEventListener("click", (e) => {
      if (e.target === ratingModal) closeRating();
    });
    pick.onclick = replace.onclick = () => {
      if (!busy) file.click();
    };
    file.addEventListener("change", () => {
      const doc = file.files[0];
      if (!doc) {
        filename.textContent = "";
        return;
      }
      status.textContent = "";
      if (!doc.size || doc.size > 15 * 1024 * 1024) {
        file.value = "";
        filename.textContent = "";
        status.textContent = "Выберите непустой файл до 15 МБ.";
        return;
      }
      filename.textContent = doc.name;
      submissionKey = null;
      check.hidden = true;
      delete submit.dataset.uncertain;
      submit.textContent = 'Отправить на проверку';
      submit.disabled = false;
      showEditor(true);
    });
    const uploadUrl = "/api/webapp/achievements/upload";
    function confirmed(result) {
      if (!result?._httpOk || !result.id || !['pending','approved','rejected'].includes(result.status)) return false;
      resetDiploma();
      status.textContent = {pending: 'Диплом отправлен на проверку.', approved: 'Диплом подтверждён.',
        rejected: 'Заявка отклонена.'}[result.status];
      if (result.status !== 'rejected') triggerHaptic('success');
      return true;
    }
    async function reconcile(failure) {
      status.textContent = 'Проверяем статус заявки…';
      const saved = await apiFetch(`${uploadUrl}/${submissionKey}`, {cache:'no-store'}).catch(() => null);
      if (confirmed(saved)) return;
      if (saved?._httpOk && saved.status === 'missing' && !saved.id) {
        check.hidden = true;
        delete submit.dataset.uncertain;
        submit.textContent = 'Повторить отправку';
        status.textContent = typeof failure?.detail === 'string' ? failure.detail : 'Заявка не найдена. Повторите отправку.';
        return;
      }
      documentFailure(submit,status,null,'Проверьте статус заявки.');
      check.hidden = false;
    }
    function finishUpload() {
      setBusy(false);
      submit.disabled = submit.dataset.uncertain === 'true';
      if (submit.disabled) {
        for (const control of form.elements) control.disabled = true;
        replace.disabled = true;
      }
      check.disabled = false;
    }
    check.onclick = async () => {
      if (busy || !submissionKey) return;
      setBusy(true);
      try { await reconcile(); } finally { finishUpload(); }
    };
    form.addEventListener("submit", async (event) => {
      event.preventDefault();
      if (busy || submit.disabled) return;
      if (!file.files.length) {
        status.textContent = "Выберите фото или PDF.";
        return;
      }
      if (form.elements.namedItem("title").value.trim().length < 5) {
        status.textContent = "Введите название от 5 до 300 символов.";
        return;
      }
      const body = new FormData(form);
      const selected = file.files[0];
      if (!navigator.onLine) return documentFailure(submit,status,{httpStatus:0},'');
      setBusy(true);
      status.textContent = "Загружаем документ…";
      try {
        submissionKey ||= crypto.randomUUID();
        const result = await apiFetch(uploadUrl, {
          method: 'POST', body, headers: {'X-Submission-ID': submissionKey}
        }).catch(() => null);
        if (selected !== file.files[0] || confirmed(result)) return;
        documentFailure(submit,status,result,'');
        if (submit.dataset.uncertain === 'true') await reconcile(result);
      } finally {
        finishUpload();
      }
    });

    // Отдельный путь: приглашение в чат не означает отправку документа.
    chat.addEventListener("click", async () => {
      if (busy) return;
      setBusy(true);
      status.textContent = "Открываем диалог…";
      try {
        const resp = await apiFetch("/api/webapp/achievements/request-bot-upload", { method: "POST" });
        if (resp?.status === "need_profile") {
          status.textContent = resp.message;
          return;
        }
        if (resp?.status !== "ok") throw new Error();
        status.textContent = "В чате выберите тип достижения, введите название и прикрепите документ.";
        if (tg?.close) tg.close();
      } catch {
        status.textContent = "Продолжите в чате с ботом. Документ ещё не отправлен.";
        const link = `https://t.me/${window.BOT_USERNAME || "edudating_bot"}?start=achievements`;
        if (tg?.openTelegramLink) tg.openTelegramLink(link);
        else window.open(link, "_blank", "noopener");
      } finally {
        setBusy(false);
      }
    });
  }

  // ─── Economy, Shop & Quests Modal (Stitch Design Implementation) ─
  let shopState = {
    overview: null,
    catalog: [],
    activeTab: "catalog",
    catalogFilter: "all",
    inventoryFilter: "all",
    questsSubTab: "daily",
    loading: false,
    generation: 0,
    loadedAt: 0,
    error: "",
    busy: false,
    countdownInterval: null,
  };

  // ─── Shimmer Skeleton Generators (DESIGN.md Section 5) ─────────────
  function getCatalogSkeletonsHtml(count = 3) {
    return Array.from({ length: count }).map(() => `
      <div class="shop-card-skeleton" aria-hidden="true">
        <div class="skeleton-shimmer skeleton-icon"></div>
        <div class="skeleton-info">
          <div class="skeleton-shimmer skeleton-title"></div>
          <div class="skeleton-shimmer skeleton-desc"></div>
        </div>
        <div class="skeleton-shimmer skeleton-btn"></div>
      </div>
    `).join("");
  }

  function getPacksSkeletonsHtml() {
    return `
      <div class="credit-pack-skeleton featured-hit-skeleton" aria-hidden="true">
        <div class="skeleton-pack-header">
          <div class="skeleton-shimmer skeleton-pack-icon"></div>
          <div class="skeleton-shimmer skeleton-pack-title"></div>
        </div>
        <div class="skeleton-shimmer skeleton-pack-amount"></div>
        <div class="skeleton-shimmer skeleton-pack-btn"></div>
      </div>
      <div class="credit-pack-skeleton" aria-hidden="true">
        <div class="skeleton-pack-header">
          <div class="skeleton-shimmer skeleton-pack-icon"></div>
          <div class="skeleton-shimmer skeleton-pack-title"></div>
        </div>
        <div class="skeleton-shimmer skeleton-pack-amount"></div>
        <div class="skeleton-shimmer skeleton-pack-btn"></div>
      </div>
      <div class="credit-pack-skeleton" aria-hidden="true">
        <div class="skeleton-pack-header">
          <div class="skeleton-shimmer skeleton-pack-icon"></div>
          <div class="skeleton-shimmer skeleton-pack-title"></div>
        </div>
        <div class="skeleton-shimmer skeleton-pack-amount"></div>
        <div class="skeleton-shimmer skeleton-pack-btn"></div>
      </div>
    `;
  }

  function getGiftsSkeletonsHtml(count = 4) {
    return Array.from({ length: count }).map(() => `
      <div class="shop-gift-skeleton" aria-hidden="true">
        <div class="skeleton-shimmer skeleton-gift-img"></div>
        <div class="skeleton-shimmer skeleton-gift-title"></div>
        <div class="skeleton-shimmer skeleton-gift-desc"></div>
        <div class="skeleton-shimmer skeleton-gift-btn"></div>
      </div>
    `).join("");
  }

  function getQuestsSkeletonsHtml(count = 3) {
    return Array.from({ length: count }).map(() => `
      <div class="shop-quest-skeleton" aria-hidden="true">
        <div class="skeleton-quest-top">
          <div class="skeleton-quest-left">
            <div class="skeleton-shimmer skeleton-quest-icon"></div>
            <div class="skeleton-quest-text">
              <div class="skeleton-shimmer skeleton-quest-title"></div>
              <div class="skeleton-shimmer skeleton-quest-desc"></div>
            </div>
          </div>
          <div class="skeleton-shimmer skeleton-quest-btn"></div>
        </div>
        <div class="skeleton-shimmer skeleton-quest-bar"></div>
      </div>
    `).join("");
  }

  function getInventorySkeletonsHtml(count = 3) {
    return Array.from({ length: count }).map(() => `
      <div class="shop-inventory-skeleton" aria-hidden="true">
        <div class="skeleton-inv-left">
          <div class="skeleton-shimmer skeleton-inv-icon"></div>
          <div class="skeleton-inv-text">
            <div class="skeleton-shimmer skeleton-inv-title"></div>
            <div class="skeleton-shimmer skeleton-inv-desc"></div>
          </div>
        </div>
        <div class="skeleton-shimmer skeleton-inv-btn"></div>
      </div>
    `).join("");
  }

  // ─── Celebratory Reward Confetti Burst ─────────────────────────────
  function fireRewardConfetti(originX, originY) {
    if (!preferences.motion || reducedMotion.matches) return;
    try {
      let canvas = document.getElementById("rewardConfettiCanvas");
      if (!canvas) {
        canvas = document.createElement("canvas");
        canvas.id = "rewardConfettiCanvas";
        canvas.style.position = "fixed";
        canvas.style.inset = "0";
        canvas.style.width = "100%";
        canvas.style.height = "100%";
        canvas.style.pointerEvents = "none";
        canvas.style.zIndex = "999999";
        document.body.appendChild(canvas);
      }
      const ctx = canvas.getContext("2d");
      if (!ctx) return;

      const dpr = window.devicePixelRatio || 1;
      const width = window.innerWidth;
      const height = window.innerHeight;
      canvas.width = width * dpr;
      canvas.height = height * dpr;
      ctx.scale(dpr, dpr);

      const startX = (typeof originX === "number" && !isNaN(originX)) ? originX : (width / 2);
      const startY = (typeof originY === "number" && !isNaN(originY)) ? originY : (height * 0.4);

      const colors = ["#F59E0B", "#6C5CE7", "#10B981", "#EC4899", "#3B82F6", "#8B5CF6", "#F97316"];
      const particles = [];
      const count = 42;

      for (let i = 0; i < count; i++) {
        const angle = Math.random() * Math.PI * 2;
        const speed = 4 + Math.random() * 8;
        particles.push({
          x: startX,
          y: startY,
          vx: Math.cos(angle) * speed,
          vy: Math.sin(angle) * speed - 3,
          size: 5 + Math.random() * 5,
          color: colors[Math.floor(Math.random() * colors.length)],
          alpha: 1,
          rotation: Math.random() * Math.PI * 2,
          rotationSpeed: (Math.random() - 0.5) * 0.2,
          gravity: 0.22,
          decay: 0.015 + Math.random() * 0.012,
        });
      }

      let animationFrame;
      function updateConfetti() {
        ctx.clearRect(0, 0, width, height);
        let alive = 0;

        for (const p of particles) {
          p.x += p.vx;
          p.y += p.vy;
          p.vy += p.gravity;
          p.vx *= 0.98;
          p.alpha -= p.decay;
          p.rotation += p.rotationSpeed;

          if (p.alpha > 0) {
            alive++;
            ctx.save();
            ctx.translate(p.x, p.y);
            ctx.rotate(p.rotation);
            ctx.globalAlpha = Math.max(0, p.alpha);
            ctx.fillStyle = p.color;
            ctx.fillRect(-p.size / 2, -p.size / 2, p.size, p.size * 0.7);
            ctx.restore();
          }
        }

        if (alive > 0) {
          animationFrame = requestAnimationFrame(updateConfetti);
        } else {
          ctx.clearRect(0, 0, width, height);
          if (animationFrame) cancelAnimationFrame(animationFrame);
        }
      }

      requestAnimationFrame(updateConfetti);
    } catch (e) {
      console.warn("Confetti error:", e);
    }
  }

  function shopOk(data) {
    return data && data._httpOk !== false && data.status !== "error" &&
      (data.status === "ok" || data.status === "success" || data.ok === true);
  }

  function shopNotice() {
    const box = document.getElementById("shopNotice");
    box.textContent = shopState.error || (shopState.loading ? "Загружаем магазин…" : "");
    box.hidden = !box.textContent;
    if (shopState.error) {
      const retry = document.createElement("button");
      retry.textContent = "Повторить";
      retry.onclick = () => loadShopData();
      box.append(retry);
    }
    for (const id of ["shopViewQuests", "shopViewInventory"]) {
      const view = document.getElementById(id);
      view.inert = !shopState.overview || shopState.loading;
      view.hidden = !shopState.overview && !shopState.loading;
    }
  }

  // Opens share the initial snapshot. A mutation always invalidates older reads.
  async function loadShopData(force = true) {
    const uid = state.currentUser?.id;
    if (!state.token || !uid) return;
    if (!force && (shopState.loading || Date.now() - shopState.loadedAt < 15000)) return;
    const generation = ++shopState.generation;
    shopState.loading = true;
    shopState.error = "";
    shopNotice();
    renderShopCatalog();
    renderShopPacks();
    const [ov, catalog] = await Promise.all([
      apiFetch("/api/webapp/economy/overview").catch(() => null),
      apiFetch("/api/webapp/economy/shop/catalog").catch(() => null),
    ]);
    if (generation !== shopState.generation || uid !== state.currentUser?.id) return;
    shopState.loading = false;
    shopState.loadedAt = Date.now();
    shopState.overview = shopOk(ov) && Number.isSafeInteger(ov.credits_balance) ? ov : null;
    const validCatalog = shopOk(catalog) && Array.isArray(catalog.items);
    shopState.catalog = validCatalog ? catalog.items.filter(it => it?.code && it.active !== false && it.is_active !== false &&
      !it.hidden && !it.is_hidden && Number.isSafeInteger(it.price_credits) && it.price_credits >= 0) : [];
    if (!shopState.overview || !validCatalog) {
      shopState.error = !shopState.overview ? "Не удалось загрузить баланс и задания." : "Не удалось загрузить каталог.";
    }
    if (shopState.overview) {
      shopState.resetAt = Date.parse(ov.next_quest_reset_at);
      shopState.serverOffset = Date.parse(ov.server_time) - Date.now();
      updateEconomyHeaderBadges(ov.credits_balance, ov.streak_days);
      if (ov.wheel_status) updateFortuneWheelUI(ov.wheel_status);
      if (state.currentUser && Number.isFinite(ov.credits_balance)) state.currentUser.credits_balance = ov.credits_balance;
    } else {
      document.getElementById("shopBalanceDisplay").textContent = "—";
      document.getElementById("shopStreakDisplay").textContent = "—";
    }
    shopNotice();
    updateQuestsCountdown();
    renderShopTabContent();
  }

  function updateEconomyHeaderBadges(credits, streak) {
    const credVal = credits || 0;
    const strkVal = streak || 0;

    const badge = document.getElementById("headerCreditsBadge");
    if (badge) {
      badge.textContent = `${credVal}`;
    }
    const profBadge = document.getElementById("profileCreditsBadge");
    if (profBadge) {
      profBadge.replaceChildren(`${credVal} `, uiIcon("faculty"));
    }
    const shopBal = document.getElementById("shopBalanceDisplay");
    if (shopBal) {
      shopBal.textContent = String(credVal);
    }
    const shopStrk = document.getElementById("shopStreakDisplay");
    if (shopStrk) {
      shopStrk.textContent = `${strkVal} дн.`;
    }
    if (shopState?.overview?.rewind_count !== undefined) {
      if (state.currentUser) state.currentUser.rewind_count = shopState.overview.rewind_count;
      updateRewindBadges(shopState.overview.rewind_count);
    }
  }

  function startQuestsCountdown() {
    if (shopState.countdownInterval) {
      clearInterval(shopState.countdownInterval);
    }
    updateQuestsCountdown();
    shopState.countdownInterval = setInterval(updateQuestsCountdown, 1000);
  }

  function stopQuestsCountdown() {
    if (shopState.countdownInterval) {
      clearInterval(shopState.countdownInterval);
      shopState.countdownInterval = null;
    }
  }

  function updateQuestsCountdown() {
    const marketNow=Date.now()+(shopState.serverOffset||0);
    if (canShop() && creditPacks().some(p=>Date.parse(p.change_at)<=marketNow) && shopState.saleRefresh!==shopState.generation){
      shopState.saleRefresh=shopState.generation;loadShopData();return;
    }
    for(const row of document.querySelectorAll('#walletActive [data-expiry]')) if(+row.dataset.expiry<=marketNow)row.remove();
    const diffMs = shopState.resetAt - (Date.now() + shopState.serverOffset);
    if (!shopState.overview || !Number.isFinite(diffMs) || diffMs <= 0) {
      document.getElementById("questsResetCountdown").textContent = "--:--:--";
      if (shopState.overview && diffMs <= 0 && !shopState.loading && shopState.lastReset !== shopState.resetAt) {
        shopState.lastReset = shopState.resetAt;
        loadShopData();
      }
      return;
    }

    const hours = Math.floor(diffMs / (1000 * 60 * 60));
    const mins = Math.floor((diffMs % (1000 * 60 * 60)) / (1000 * 60));
    const secs = Math.floor((diffMs % (1000 * 60)) / 1000);
    const timeFormatted = `${String(hours).padStart(2, "0")}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`;

    const resetEl = document.getElementById("questsResetCountdown");
    if (resetEl) resetEl.textContent = timeFormatted;

  }

  function switchShopTab(tabName) {
    shopState.activeTab = tabName;
    guide?.hint(({catalog:'store',gifts:'gifts',quests:'quests',packs:'wallet',inventory:'wallet'})[tabName]);
    const tabs = ["Catalog", "Packs", "Gifts", "Quests", "Inventory"];
    tabs.forEach((t) => {
      const btn = document.getElementById(`tabShop${t}`);
      const view = document.getElementById(`shopView${t}`);
      const isActive = t.toLowerCase() === tabName.toLowerCase();
      if (btn) {
        btn.classList.toggle("active", isActive);
      }
      if (view) {
        view.style.display = isActive ? "block" : "none";
      }
    });
    renderShopTabContent();
  }

  function switchQuestsSubTab(subTabName) {
    shopState.questsSubTab = subTabName;
    const isDaily = subTabName === "daily";
    document.getElementById("btnSubtabDailyQuests")?.classList.toggle("active", isDaily);
    document.getElementById("btnSubtabPermanentQuests")?.classList.toggle("active", !isDaily);

    const dailyView = document.getElementById("questsSubviewDaily");
    const permView = document.getElementById("questsSubviewPermanent");
    if (dailyView) dailyView.style.display = isDaily ? "block" : "none";
    if (permView) permView.style.display = !isDaily ? "block" : "none";

    if (!isDaily) {
      renderShopPermanentQuests();
    }
  }

  function renderShopTabContent() {
    if (shopState.activeTab === "catalog") {
      renderShopCatalog();
    } else if (shopState.activeTab === "packs") {
      renderShopPacks();
    } else if (shopState.activeTab === "gifts") {
      renderShopGiftsCatalog();
      fetchGiftsCatalog();
    } else if (shopState.activeTab === "quests") {
      renderShopQuests();
    } else if (shopState.activeTab === "inventory") {
      renderShopInventory();
    }
  }

  function renderPlus() {
    const ov=shopState.overview, rates=ov?.project_rates;
    marketEl('plusStatus').textContent=ov?.is_premium ? 'Premium активен'+(ov.premium_expires?' до '+marketDate(ov.premium_expires):'') : ov?'Ваш тариф: базовый':'Нет данных о подписке';
    marketEl('plusCompare').innerHTML=rates?`<table><thead><tr><th>Возможности</th><th>Базовый</th><th>Premium</th></tr></thead><tbody>
      <tr><td>Отклики</td><td>Без лимита</td><td>Без лимита</td></tr>
      <tr><td>Ежедневные задания</td><td>×1</td><td>×3</td></tr>
      <tr><td>Продвижение на ${Number(rates.three[0])} ч</td><td>${Number(rates.three[1])} зач.</td><td>${Number(rates.plus[1])} зач.</td></tr>
      <tr><td>Бонус раз в 7 дней</td><td>—</td><td>${Number(rates.bonus[0])} ч</td></tr></tbody></table>`:'';
    const box=marketEl('plusPlans');box.replaceChildren();
    const plans=shopState.catalog.filter(x=>x.bonus_type==='premium'&&x.bonus_value>0&&x.is_available!==false).sort((a,b)=>a.bonus_value-b.bonus_value);
    for (const p of plans) {
      const row=document.createElement('div');row.className='market-row';
      const caption=document.createElement('div');caption.textContent=`${p.bonus_value} дн. · ${(p.price_credits/p.bonus_value).toLocaleString('ru-RU',{maximumFractionDigits:2})} зач./день`;
      const btn=document.createElement('button');btn.disabled=!canShop();btn.textContent=`${ov?.is_premium?'Продлить':'Купить'} · ${p.price_credits} зач.`;
      placement(btn,p.code,'plus');btn.onclick=()=>buyShopItem(p.code,p.title,p.price_credits,'plus');row.append(caption,btn);box.append(row);
    }
    if (!plans.length)box.textContent=shopState.loading?'Загрузка…':'Нет доступных тарифов';
  }
  let projectLoad=0;
  async function loadShopProjects(){
    const key=++projectLoad, owner=paymentOwner(),box=marketEl('plusProjects');box.textContent='Загрузка…';
    const data=await apiFetch('/api/webapp/projects/my').catch(()=>null);
    if (key!==projectLoad||!currentShop(owner))return;
    box.replaceChildren();
    if(!Array.isArray(data?.projects)) {
      const retry=document.createElement('button');retry.textContent='Загрузить проекты повторно';retry.onclick=loadShopProjects;box.append(retry);return;
    }
    if(!data.projects.length)box.textContent='Создайте первый проект в разделе «Проекты».';
    for(const proj of data.projects){
      const btn=document.createElement('button');btn.textContent=proj.title+' →';
      btn.onclick=()=>{if(currentShop(owner)){closeShopModal();shopState.loadedAt=0;boostProject(proj);}};box.append(btn);
    }
  }
  marketEl('shopPlus').ontoggle=()=>{if(marketEl('shopPlus').open)loadShopProjects();};
  function showRewardsTab(which) {
    marketEl('readyOnly').setAttribute('aria-pressed','false');
    switchShopTab('quests');switchQuestsSubTab(which);
    document.querySelector('#shopModal .shop-modal-body').scrollTop=0;
  }
  function renderPersonalShelf(){
    const shelf=marketEl('personalShelf'),rows=marketEl('personalRows'),ov=shopState.overview;
    rows.replaceChildren();shelf.hidden=true;
    if(!canShop()||shopState.catalogFilter!=='all'||marketEl('shopAffordable').getAttribute('aria-pressed')==='true')return;
    function offer(code,title,why,action){
      if(rows.children.length>=2)return;
      const button=document.createElement('button');button.type='button';button.dataset.offer=code;
      const name=document.createElement('b'),note=document.createElement('small');name.textContent=title;note.textContent=why;
      if(!['quests','streak'].includes(code))placement(button,code,'smart');
      button.append(name,note);button.onclick=action;rows.append(button);shelf.hidden=false;
    }
    const daily=(ov.quests||ov.daily_quests||[]).filter(rewardReady),permanent=(ov.permanent_quests||[]).filter(rewardReady);
    const ready=[...daily,...permanent];
    if(ov.can_claim_streak && ov.today_streak_reward)offer('streak',`Стипендия · +${ov.today_streak_reward} зач.`, 'Можно забрать сегодня',()=>showRewardsTab('daily'));
    if(ready.length)offer('quests',`Награды · +${ready.reduce((s,q)=>s+Number(q.reward_credits),0)} зач.`,`Можно забрать за задания: ${ready.length}`,()=>showRewardsTab(daily.length?'daily':'permanent'));
    const now=Date.now()+(shopState.serverOffset||0);
    const reasons=[];
    if(ov.streak_days>=3 && !ov.streak_freeze_count)reasons.push(['freeze','Нет защиты для вашей серии']);
    if(ov.is_premium && Date.parse(ov.premium_expires)-now<=3*86400000)reasons.push(['premium','Подписка скоро закончится']);
    if(!ov.rewind_count)reasons.push(['rewind','В рюкзаке нет откатов']);
    if(!ov.superlike_balance)reasons.push(['superlike','Суперлайков не осталось']);
    if(!ov.is_premium && daily.length===0 && (ov.quests||[]).some(q=>!q.is_claimed))reasons.push(['premium','Больше зачётов за задания']);
    for (const [kind,why] of reasons){
      const p=shopState.catalog.filter(x=>x.bonus_type===kind&&x.is_available!==false&&x.price_credits>0&&x.price_credits<=ov.credits_balance).sort((a,b)=>a.price_credits-b.price_credits)[0];
      if(p){offer(p.code,`${p.title} · ${p.price_credits} зач.`,why,()=>buyShopItem(p.code,p.title,p.price_credits,'smart'));break;}
    }
    const pack=creditPacks().filter(p=>p.available&&p.on_sale&&!pendingPack(p.code)&&Date.parse(p.change_at)>now).sort((x,y)=>x.price-y.price)[0];
    if(pack)offer(pack.code,`${pack.total} зач. за ${pack.price} ₽`,'Акция до '+marketDate(pack.change_at),()=>buyCreditPack(pack.code,'smart'));
  }
  function renderShopCatalog() {
    renderPersonalShelf();
    renderPlus();
    const container = document.getElementById("shopCatalogGrid");
    if (!container) return;
    const offer = document.getElementById("shopSpecialOffer");
    const boost = shopState.catalog.find(it => it.is_available !== false &&
      (it.bonus_type === "boost" || (!it.bonus_type && it.code.startsWith("boost_"))));
    const affordable = document.getElementById('shopAffordable');
    affordable.disabled = !canShop();
    const withinBudget = affordable.getAttribute('aria-pressed') === 'true';
    offer.hidden = Date.parse(shopState.overview?.boost_expires)>Date.now()+(shopState.serverOffset||0) || withinBudget || !boost || shopState.catalogFilter !== 'all';
    if (!offer.hidden) {
      offer.querySelector("h3").textContent = boost.title || boost.code;
      offer.querySelector("p").textContent = boost.description || "";
      const button = document.getElementById("btnBuySpecialOffer");
      button.innerHTML = `${Number(boost.price_credits)} <img class="sm-icon" src="/static/webapp/icons/faculty.svg" alt="зачётов">`;
      button.disabled = !canShop();
      placement(button,boost.code,'boost');
      button.onclick = () => buyShopItem(boost.code, boost.title, boost.price_credits,'boost');
    }
    if (!shopState.catalog.length) {
      if (shopState.loading) {
        container.innerHTML = getCatalogSkeletonsHtml(3);
        return;
      }
      container.textContent = shopState.error ? "" : "В магазине пока нет доступных товаров.";
      return;
    }


    // Filter catalog items according to active filter
    const filter = shopState.catalogFilter || "all";
    const filteredItems = shopState.catalog.filter((it) => {
      if (withinBudget && (!canShop() || it.is_available === false || it.price_credits > shopState.overview.credits_balance)) return false;
      if (!offer.hidden && it === boost && shopState.catalog.length > 1) return false;
      if (filter === "all") return true;
      const cat = (it.category || "").toLowerCase();
      const code = (it.code || "").toLowerCase();
      if (filter === "boost") {
        return cat === "consumable" || cat === "insurance" || code.includes("boost") || code.includes("superlike") || code.includes("rewind") || code.includes("freeze");
      }
      if (filter === "frames") {
        return cat === "cosmetic" || code.startsWith("frame_");
      }
      if (filter === "merch") {
        return cat === "subscription" || cat === "merch" || code.startsWith("premium");
      }
      return true;
    });

    if (filteredItems.length === 0) {
      container.innerHTML = `<div style="text-align:center; padding:28px 16px; color:var(--text-muted); font-size:13px;">В этой категории товаров пока нет.</div>`;
      return;
    }

    container.innerHTML = filteredItems.map((it) => {
      const disabled = !canShop() || !!paymentOwner()?.intent || it.is_available === false;
      const btnClass = "btn-buy-shop-item";
      const isFeatured = it === boost;

      let tagBadge = "";
      if (it.code === "frame_gold") {
        tagBadge = `<span class="shop-item-tag">VIP</span>`;
      } else if (it.code === "frame_headman") {
        tagBadge = `<span class="shop-item-tag">Бейдж</span>`;
      } else if (it.category === "subscription" || it.code.startsWith("premium")) {
        tagBadge = `<span class="shop-item-tag">Премиум</span>`;
      } else if (it.category === "consumable" && it.code.includes("boost")) {
        tagBadge = `<span class="shop-item-tag">Буст</span>`;
      }

      return `
        <div class="shop-card-item ${isFeatured ? 'featured-card' : ''}">
          <div class="shop-item-left">
            <div class="shop-item-icon-box">${symbolHTML(it.icon || "🛍")}</div>
            <div class="shop-item-info">
              <div class="shop-item-title-row">
                <div class="shop-item-title">${escapeHtml(it.title || it.code)}</div>
                ${tagBadge}
              </div>
              <div class="shop-item-desc">${escapeHtml(it.description || "")}</div>
            </div>
          </div>
          <div class="shop-item-right">
            <button type="button" class="${btnClass}" ${disabled ? "disabled" : ""} data-code="${escapeHtml(it.code)}" data-title="${escapeHtml(it.title || it.code)}" data-credits="${it.price_credits}">
              <span>${it.price_credits} <img class="sm-icon" src="/static/webapp/icons/faculty.svg" alt="" /></span>
            </button>
          </div>
        </div>
      `;
    }).join("");

    container.querySelectorAll(".btn-buy-shop-item").forEach((btn) => {
      placement(btn,btn.dataset.code,'catalog');
      btn.addEventListener("click", async () => {
        const itemCode = btn.dataset.code;
        const itemTitle = btn.dataset.title;
        const price = parseInt(btn.dataset.credits, 10);
        await buyShopItem(itemCode, itemTitle, price);
      });
    });
  }

  function canShop() {
    return !shopState.loading && !shopState.busy && Number.isSafeInteger(shopState.overview?.credits_balance);
  }

  function creditPacks() {
    const ov = shopState.overview;
    const packs = ov?.packages || ov?.credit_packages;
    if (!Array.isArray(packs)) return [];
    return packs.filter(p => p?.code && !p.hidden && !p.is_hidden && p.active !== false && p.is_active !== false)
      .map(p => ({...p, total: p.total_credits ?? (p.credits + (p.bonus ?? 0)),
        available: p.is_available !== false && (!p.is_starter ||
          (ov.can_buy_starter !== false && !ov.has_bought_starter_pack))}))
      .filter(p => Number.isSafeInteger(p.price) && p.price > 0 && Number.isSafeInteger(p.total) && p.total > 0);
  }

  function advisePack(){
    const goal=marketEl('packGoal').valueAsNumber, box=marketEl('packChoice');
    box.replaceChildren();
    if (!canShop())return;
    const balance=shopState.overview.credits_balance;
    if (!Number.isSafeInteger(goal)||goal<1) {
      const available=creditPacks().filter(p=>p.available&&!pendingPack(p.code));
      const best=available.sort((a,b)=>a.price/b.total-b.price/a.total||a.price-b.price)[0];
      if(best)box.textContent=`Минимальная цена за 100 зачётов — ${(best.price*100/best.total).toFixed(2)} ₽ в пакете «${best.title}».`;
      return;
    }
    if (goal<=balance){box.textContent='Зачётов уже достаточно. Пополнять не нужно.';return;}
    const p=getRecommendedCreditPack(goal-balance);
    if(!p){box.textContent='Нет пакета на всю недостающую сумму. Зачёты можно заработать в заданиях.';return;}
    box.textContent=`Не хватает ${goal-balance}. Самый дешёвый подходящий пакет: ${p.title}. После пополнения — ${balance+p.total}.`;
    const btn=document.createElement('button');btn.textContent=`+${p.total} зач. за ${p.price} ₽`;placement(btn,p.code,'advisor');btn.onclick=()=>buyCreditPack(p.code,'advisor');box.append(btn);
  }
  marketEl('packGoal').oninput=advisePack;
  function renderShopPacks() {
    advisePack();
    const grid = document.getElementById("shopCreditPacksGrid");
    const packs = creditPacks();
    grid.textContent = packs.length ? "" : shopState.loading ? "Загрузка…" : "Нет доступных пакетов";
    for (const p of packs) {
      const card = document.createElement("div");
      card.className = "credit-pack-card";
      card.dataset.code = p.code;
      if (p.is_starter) card.classList.add("shop-intro");
      const perks = p.is_starter && Array.isArray(p.perks) ? p.perks.join(" · ") : p.short_desc;
      card.innerHTML = `
        <div class="credit-pack-header">${symbolHTML(p.icon || "🎓")}
          <span class="credit-pack-title">${escapeHtml(p.title || p.code)}</span>
        </div>
        <div class="credit-pack-amount">${p.total} 🎓</div>
        ${p.on_sale && p.regular_price>p.price ? `<small class="sale-note"><s>${Number(p.regular_price)} ₽</s> · −${p.regular_price-p.price} ₽ до ${marketDate(p.change_at)}</small>`:''}
        ${perks ? `<small>${escapeHtml(perks)}</small>` : ""}
        ${p.one_time ? "<small>Один раз на аккаунт</small>" : ""}
        <button type="button" class="btn-buy-credit-pack">${p.available ? `${p.price} ₽` : "Недоступно"}</button>`;
      const button = card.querySelector("button");
      button.dataset.code = p.code;
      if (p.is_starter) button.id = "btnBuyStarterPack";
      button.disabled = !canShop() || !p.available || pendingPack(p.code);
      placement(button,p.code,'packs');
      button.onclick = () => buyCreditPack(p.code);
      grid.append(card);
    }
  }

  // Only persist identifiers, not checkout URLs or balance data.
  let paymentSession = null;
  function paymentOwner() {
    const uid = state.currentUser?.id;
    if (!uid || !state.token) return null;
    if (paymentSession?.uid === uid) return paymentSession;
    const key = `sm:shop:payments:${uid}`;
    const pending = new Map();
    try {
      for (const id of JSON.parse(localStorage.getItem(key) || "[]")) {
        // Legacy entries held only the payment ID.
        const [pid, pack_code] = Array.isArray(id) ? id : [id];
        if (typeof pid === "string" || Number.isSafeInteger(pid)) pending.set(String(pid), {payment_id: pid, pack_code});
      }
    } catch {}
    paymentSession = {uid, key, pending, checking: new Set(), finished: new Set(), listing: false};
    paymentSession.intentKey = `${key}:request`;
    try {
      paymentSession.intent = JSON.parse(localStorage.getItem(paymentSession.intentKey));
    } catch {}
    return paymentSession;
  }

  function currentShop(owner) {
    return owner && paymentSession === owner && owner.uid === state.currentUser?.id && state.token;
  }

  function openCheckout(url) {
    if (!/^https:\/\//i.test(url)) return;
    if (window.Telegram?.WebApp?.openLink) window.Telegram.WebApp.openLink(url);
    else window.open(url, "_blank", "noopener,noreferrer");
  }

  function clearIntent(owner) {
    try {
      const saved = JSON.parse(localStorage.getItem(owner.intentKey));
      if (saved?.request_id === owner.intent.request_id) localStorage.removeItem(owner.intentKey);
    } catch {}
    owner.intent = null;
    owner.notFound = false;
  }

  async function lookupPurchase(owner) {
    if (!currentShop(owner) || !owner.intent || owner.looking || shopState.busy) return;
    const request = owner.intent;
    owner.looking = true;
    owner.notFound = false;
    renderPayments(owner);
    const result = await apiFetch(`/api/webapp/economy/shop/lookup?request_id=${encodeURIComponent(request.request_id)}`,
      {skipAuthRetry: true, cache: 'no-store'}).catch(() => null);
    owner.looking = false;
    if (!currentShop(owner) || request !== owner.intent) return;
    const match = shopOk(result) && result.found && result.request_id === request.request_id;
    if (match && request.item_code && result.item_code === request.item_code && result.price === request.expected_price) {
      clearIntent(owner);
      showAppToast('Покупка подтверждена');
      loadShopData();
    } else if (match && request.pack_code && result.payment_id && result.pack_code === request.pack_code &&
               result.amount_rub === request.expected_price) {
      recordPayment(owner, result, result);
      clearIntent(owner);
      renderShopPacks();
    } else {
      owner.notFound = shopOk(result) && result.found === false;
      showAppToast(owner.notFound ? 'Запись пока не найдена. Проверьте позже.' : 'Не удалось проверить покупку.');
    }
    renderPayments(owner);
    renderShopCatalog();
  }

  function renderIntent(owner, box) {
    const request = owner.intent;
    if (!request || shopState.busy) return;
    const card = document.createElement('div');
    card.className = 'shop-payment';
    const title = document.createElement('strong');
    title.style.overflowWrap = 'anywhere';
    title.textContent = `Покупка не подтверждена · ${request.pack_code || request.item_code} · ${request.expected_price} ${request.pack_code ? '₽' : 'зач.'}. Не платите повторно. Номер для поддержки: ${request.request_id}`;
    card.append(title);
    function action(text, fn) {
      const btn = document.createElement('button');
      btn.textContent = text;
      btn.disabled = !!owner.looking;
      btn.onclick = () => { if (currentShop(owner) && owner.intent === request) fn(); };
      card.append(btn);
    }
    action(owner.looking ? 'Проверяем…' : 'Проверить покупку', () => lookupPurchase(owner));
    action('В поддержку', () => {
      closeShopModal();
      openSupportDeck();
      const field = document.getElementById('supportMessageText');
      if (field && !field.value) field.value = `Проверьте, пожалуйста, покупку ${request.request_id}`;
    });
    if (owner.notFound) action('Снять блокировку', () => {
      if (!window.confirm('Запись пока не найдена. Это не отменяет покупку. Поддержка подтвердила, что списания не было и не будет?')) return;
      clearIntent(owner);
      renderPayments(owner);
      loadShopData();
    });
    box.append(card);
  }

  function renderPayments(owner) {
    if (!currentShop(owner)) return;
    const box = document.getElementById("shopPayments");
    box.replaceChildren();
    renderIntent(owner, box);
    const rows = [...owner.pending.values()];
    try { localStorage.setItem(owner.key, JSON.stringify(rows.map(p => [p.payment_id, p.pack_code]))); } catch {}
    for (const row of rows) {
      const card = document.createElement("div");
      card.className = "shop-payment";
      const title = document.createElement("strong");
      const pack = creditPacks().find(p => p.code === row.pack_code);
      title.textContent = ["Ожидает подтверждения", pack?.title || row.pack_code || row.payment_id,
        row.amount_rub && `${row.amount_rub} ₽`].filter(Boolean).join(" · ");
      card.append(title);
      const checking = owner.checking.has(String(row.payment_id));
      const button = (text, action) => {
        const btn = document.createElement("button");
        btn.textContent = text;
        btn.disabled = checking;
        btn.onclick = () => { if (currentShop(owner)) action(); };
        card.append(btn);
      };
      button(checking ? "Проверяем…" : "Проверить оплату", () => checkPayment(owner, row));
      if (/^https:\/\//i.test(row.payment_url)) button("К оплате", () => openCheckout(row.payment_url));
      box.append(card);
    }
  }

  function recordPayment(owner, row, result) {
    const id = String(row.payment_id);
    const message = {succeeded: "Оплата подтверждена", failed: "Оплата не прошла", canceled: "Платёж отменён", refunded: "Платёж возвращён"}[result?.payment_status];
    if (message && shopOk(result)) {
      owner.pending.delete(id);
      owner.finished.add(id);
      showAppToast(message);
      loadShopData();
    } else {
      owner.pending.set(id, {...row, pack_code: result?.pack_code || row.pack_code,
        amount_rub: result?.amount_rub || row.amount_rub, payment_url: result?.payment_url || row.payment_url});
      if (!shopOk(result)) showAppToast(result?.message || "Статус не подтверждён. Проверьте оплату позже.");
    }
    renderPayments(owner);
    renderShopPacks();
  }

  async function checkPayment(owner, row) {
    const id = String(row.payment_id);
    if (!currentShop(owner) || owner.checking.has(id) || !owner.pending.has(id)) return;
    owner.checking.add(id);
    renderPayments(owner);
    const result = await apiFetch("/api/webapp/economy/payments/check-status", {
      method: "POST", skipAuthRetry: true, body: JSON.stringify({payment_id: row.payment_id}),
    }).catch(() => null);
    owner.checking.delete(id);
    if (!currentShop(owner)) return;
    recordPayment(owner, row, String(result?.payment_id) === id ? result : null);
  }

  async function recoverPayments() {
    const owner = paymentOwner();
    if (!owner || owner.listing || shopState.busy || document.hidden || isAuthenticating) return;
    owner.listing = true;
    const result = await apiFetch("/api/webapp/economy/payments/pending", {skipAuthRetry: true}).catch(() => null);
    if (!currentShop(owner)) return;
    if (shopOk(result) && Array.isArray(result.payments)) {
      for (const row of result.payments) {
        const id = String(row.payment_id);
        if (row.payment_id && row.payment_status === "pending" && !owner.finished.has(id)) owner.pending.set(id, row);
      }
    }
    renderShopPacks();
    renderPersonalShelf();
    renderPayments(owner);
    if (owner.intent) await lookupPurchase(owner);
    else await Promise.all([...owner.pending.values()].filter(row => row.payment_url || !row.pack_code)
      .map(row => checkPayment(owner, row)));
    owner.listing = false;
  }

  function pendingPack(code) {
    if (paymentOwner()?.intent) return true;
    return [...(paymentOwner()?.pending.values() || [])].some(row => row.pack_code === code);
  }

  async function submitPurchase(owner, generation, path, body, source) {
    if (!navigator.onLine) {
      showAppToast('Нет сети. Покупка не отправлена. После подключения подтвердите её заново.');
      return;
    }
    if (!currentShop(owner) || !canShop() || generation !== shopState.generation) {
      showAppToast("Данные изменились. Проверьте условия ещё раз.");
      return;
    }
    if (body.pack_code && pendingPack(body.pack_code)) return renderPayments(owner);
    const request = {...body, request_id: crypto.randomUUID()};
    try {
      if (owner.intent || localStorage.getItem(owner.intentKey)) {
        owner.intent ||= JSON.parse(localStorage.getItem(owner.intentKey));
        renderPayments(owner);
        showAppToast('Сначала проверьте предыдущую покупку.');
        return;
      }
      localStorage.setItem(owner.intentKey, JSON.stringify(request));
      owner.intent = request;
    } catch {
      showAppToast('Покупка не отправлена. Разрешите хранение данных на устройстве.');
      return;
    }
    marketEvent('confirm',body.pack_code||body.item_code,source,request.request_id);
    shopState.busy = true;
    renderShopCatalog();
    renderShopPacks();
    const result = await apiFetch(`/api/webapp/economy/${path}`, {
      method: "POST", skipAuthRetry: true, body: JSON.stringify(request),
    }).catch(() => null);
    if (!currentShop(owner)) return;
    shopState.busy = false;
    const rejected = result?.status === 'error' && (result._httpOk && result.message ||
      [400, 401, 403, 409, 422, 429].includes(result.httpStatus));
    if (!(body.pack_code && result?.payment_id) && !(body.item_code && shopOk(result)) && !rejected) {
      renderPayments(owner);
      renderShopCatalog();
      renderShopPacks();
      showAppToast('Ответ не получен. Проверьте покупку, не оплачивайте повторно.');
      return;
    }
    if (body.pack_code && result?.payment_id) {
      recordPayment(owner, {payment_id: result.payment_id, pack_code: body.pack_code, amount_rub: body.expected_price}, result);
    }
    clearIntent(owner);
    renderPayments(owner);
    renderShopCatalog();
    renderShopPacks();
    if (body.pack_code && result?.payment_id) {
      if (shopOk(result) && result.payment_status === "pending") openCheckout(result.payment_url);
      if (!shopOk(result)) loadShopData();
      return;
    }
    if (shopOk(result) && body.item_code) showAppToast(`Куплено: ${result.item_title || body.item_code}`);
    else {
      showAppToast(result?.message || result?.detail || "Нет подтверждения. Проверьте баланс перед новой покупкой.");
      if (body.pack_code) recoverPayments();
    }
    loadShopData();
  }

  function buyCreditPack(code,source='packs') {
    const p = creditPacks().find(pack => pack.code === code);
    if (!canShop() || !p?.available || pendingPack(code)) return;
    if (Date.parse(p.change_at)<=Date.now()+(shopState.serverOffset||0)){loadShopData();showAppToast('Условия изменились. Проверьте цену.');return;}
    marketClick(code,source);
    const owner = paymentOwner();
    const generation = shopState.generation;
    showSpendConfirmModal({
      payment: true, icon: p.icon || "🎓", title: p.title || p.code, cost: 0,
      desc: `Пополнение на ${p.total} зачётов за ${p.price} ₽.${p.bundle_title ? ` В наборе: ${p.bundle_title}.` : ""}${p.one_time ? " Только один раз." : ""}`,
      submitText: `К оплате · ${p.price} ₽`,
      onConfirm: () => submitPurchase(owner, generation, "payments/create-pack", {
        pack_code: code, expected_price: p.price, expected_credits: p.total,
        ...(p.bundle ? {expected_bundle:p.bundle} : {}),
      },source),
    });
  }

  function buyShopItem(code, title, price,source='catalog') {
    const item = shopState.catalog.find(it => it.code === code);
    if (!canShop() || !item || item.is_available === false || item.price_credits !== price) return;
    marketClick(code,source);
    const owner = paymentOwner();
    const generation = shopState.generation;
    showSpendConfirmModal({
      icon: item.icon || "🛍", title: `Купить «${title || code}»?`, desc: item.description || "",
      cost: price, submitText: `Купить за ${price} 🎓`,
      onConfirm: () => submitPurchase(owner, generation, "shop/buy", {item_code: code, expected_price: price},source),
    });
  }

  function rewardReady(q){return !q.is_claimed && (q.is_ready || q.is_completed || q.current_progress >= (q.target_progress||q.target_count||1));}
  function orderedQuests(rows){
    const rank=q=>rewardReady(q)?0:q.is_claimed?2:1;
    return marketEl('readyOnly').getAttribute('aria-pressed')==='true'?rows.filter(rewardReady):[...rows].sort((a,b)=>rank(a)-rank(b));
  }
  marketEl('readyOnly').onclick=()=>{
    const btn=marketEl('readyOnly'),ov=shopState.overview,only=btn.getAttribute('aria-pressed')!=='true';
    btn.setAttribute('aria-pressed',String(only));
    if(only) switchQuestsSubTab(!(ov?.quests||ov?.daily_quests||[]).some(rewardReady)&&(ov?.permanent_quests||[]).some(rewardReady)?'permanent':'daily');
    renderShopQuests();
  };
  marketEl('freeTicket').onclick=()=>openFortuneWheelModal();
  function renderShopQuests() {
    const ov = shopState.overview;
    const questsList = document.getElementById("shopQuestsList");
    if (!ov) {
      if (shopState.loading && questsList) {
        questsList.innerHTML = getQuestsSkeletonsHtml(3);
      }
      return;
    }

    // Streak Row & Freeze Status
    const daysRow = document.getElementById("streakDaysRow");
    if (daysRow) {
      const streak = ov.streak_days || 0;
      const freezeCount = ov.streak_freeze_count || 0;
      const canClaim = !!ov.can_claim_streak;
      const streakMap = ov.streak_rewards || [4, 6, 8, 10, 12, 16, 24];

      // Update flame badge text
      const flameBadge = document.getElementById("streakFlameBadge");
      if (flameBadge) {
        setSymbolLabel(flameBadge, streak > 0 ? `🔥 ${streak} дн. подряд!` : "🔥 0 дн.");
      }

      // Update freeze pill status
      const freezePill = document.getElementById("streakFreezePill");
      const freezeText = document.getElementById("streakFreezeText");
      if (freezePill && freezeText) {
        if (freezeCount > 0) {
          freezePill.className = "streak-freeze-pill";
          freezeText.textContent = `${freezeCount} шт.`;
          freezePill.title = `Заморозка активна (${freezeCount} шт.) — серия защищена от сгорания`;
        } else {
          freezePill.className = "streak-freeze-pill empty";
          freezeText.textContent = "0 шт.";
          freezePill.title = "0 заморозок — защитите серию в Колесе Фортуны или Стартовом наборе";
        }
        freezePill.onclick = () => {
          triggerHaptic("light");
          showAppToast(
            freezeCount > 0
              ? `🧊 Заморозка активна (${freezeCount} шт.)! Если пропустить один день, серия не сгорит.`
              : "🧊 У вас 0 заморозок. Заморозку можно выиграть в Колесе Фортуны («Зачётный грант») или получить в Стартовом наборе первокурсника!"
          );
        };
      }

      const nextStreak = canClaim ? streak + 1 : streak;
      const activeClaimDay = canClaim ? (ov.streak_day || ((nextStreak - 1) % 7) + 1) : 0;
      const completedDay = !canClaim ? (((streak - 1) % 7) + 1) : (activeClaimDay - 1);

      daysRow.innerHTML = [1, 2, 3, 4, 5, 6, 7].map((d) => {
        const isDone = d <= completedDay;
        const isCurrent = canClaim && (d === activeClaimDay);
        const isSuper = (d === 7);

        let cellClass = "streak-day-cell future";
        let iconHtml = `<span class="streak-day-status-icon">${symbolHTML(isSuper ? "👑" : d)}</span>`;

        if (isDone) {
          cellClass = "streak-day-cell done";
          iconHtml = `<span class="streak-day-status-icon">${uiIcon("ok").outerHTML}</span>`;
        } else if (isCurrent) {
          cellClass = "streak-day-cell current";
          iconHtml = `<span class="streak-day-status-icon">${symbolHTML(isSuper ? "🔥👑" : "🔥")}</span>`;
        }

        if (isSuper) {
          cellClass += " super-day";
        }

        const rewardLabel = isSuper ? `+${streakMap[6]} 🎓⭐` : `+${streakMap[d - 1]}`;

        return `
          <div class="${cellClass}" title="День ${d}: ${rewardLabel}">
            <div class="streak-day-name">Д${d}</div>
            ${iconHtml}
            <div class="streak-day-reward">${isSuper ? `<span>+${streakMap[6]}</span><span>${symbolHTML("🎓⭐")}</span>` : rewardLabel}</div>
          </div>
        `;
      }).join("");

      const claimBtn = document.getElementById("btnClaimDailyStreak");
      const claimText = document.getElementById("btnClaimStreakText");
      if (claimBtn) {
        claimBtn.disabled = !canClaim;
        const btnLabel = canClaim ? `Забрать стипендию (+${ov.today_streak_reward || 10} 🎓)` : "Получено сегодня ✅";
        if (claimText) {
          setSymbolLabel(claimText, btnLabel);
        } else {
          setSymbolLabel(claimBtn, btnLabel);
        }
      }
    }

    // Quests List
    const daily=ov.quests||ov.daily_quests||[], permanent=ov.permanent_quests||[], all=[...daily,...permanent];
    const ready=all.filter(rewardReady),total=ready.reduce((sum,q)=>sum+Number(q.reward_credits||0),0);
    marketEl('freeSummary').textContent=`Получено: ${all.filter(q=>q.is_claimed).length} из ${all.length} · Готово: ${ready.length} (+${total} зач.)`;
    marketEl('freeTicket').hidden=!ov.wheel_status?.can_spin_free;
    const rawQuests=orderedQuests(daily);
    if (questsList) {
      if (rawQuests.length === 0) {
        questsList.innerHTML = `<div style="text-align:center; padding:24px 16px; color:var(--text-muted); font-size:13px;">Нет подходящих ежедневных заданий.</div>`;
        renderShopPermanentQuests();
        return;
      }

      const isPrem = !!(ov.is_premium || state.currentUser?.is_premium);
      const premBannerHtml = isPrem ? `
        <div class="quests-prem-banner active">
          <div style="display:flex;align-items:center;gap:8px;">
            <span style="font-size:18px;">${uiIcon("crown").outerHTML}</span>
            <div>
              <div style="font-weight:700;">Премиум-бонус активен!</div>
              <div style="font-size:11.5px;opacity:0.9;">Вы получаете в 3 раза больше (x3 ${uiIcon("faculty").outerHTML}) за каждое выполненное задание.</div>
            </div>
          </div>
        </div>
      ` : `
        <div class="quests-prem-banner">
          <div style="display:flex;align-items:center;gap:8px;">
            <span style="font-size:18px;">${uiIcon("idea").outerHTML}</span>
            <div>
              <div style="font-weight:700;">Хотите x3 зачётов?</div>
              <div style="font-size:11.5px;opacity:0.85;">С Премиум-подпиской награды за все задания умножаются на 3!</div>
            </div>
          </div>
          <button type="button" class="quests-prem-banner-btn" id="btnQuestsGetPrem">Премиум ${uiIcon("premium").outerHTML}</button>
        </div>
      `;

      const questsItemsHtml = rawQuests.map((q) => {
        const key = q.quest_key || q.key;
        const target = q.target_count || q.target_progress || 1;
        const current = q.current_progress || 0;
        const isCompleted = q.is_completed || (current >= target);
        const isClaimed = !!q.is_claimed;
        const pct = Math.min(100, Math.round((current / target) * 100));

        let actionHtml = "";
        if (isClaimed) {
          actionHtml = `<span class="shop-quest-claimed">Получено ${uiIcon("ok").outerHTML}</span>`;
        } else if (isCompleted) {
          actionHtml = `<button type="button" class="btn-claim-quest" data-key="${escapeHtml(key)}">Забрать +${q.reward_credits} ${uiIcon("faculty").outerHTML}</button>`;
        } else {
          actionHtml = `<span class="shop-quest-progress-val">${current} / ${target}</span>`;
        }

        const premBadgeHtml = (q.is_premium_boosted || isPrem)
          ? `<span class="shop-quest-prem-pill">${uiIcon("crown").outerHTML} x3</span>`
          : "";

        return `
          <div class="shop-quest-item ${isCompleted && !isClaimed ? 'completed' : ''}">
            <div class="shop-quest-top">
              <div class="shop-quest-info">
                <span class="shop-quest-icon">${symbolHTML(q.icon || "📋")}</span>
                <div>
                  <div class="shop-quest-title-wrap">
                    <span class="shop-quest-title">${escapeHtml(q.title || key)}</span>
                    <span class="shop-quest-reward-pill">+${q.reward_credits} <img class="sm-icon" src="/static/webapp/icons/faculty.svg" alt="" /></span>
                    ${premBadgeHtml}
                  </div>
                  <div class="shop-quest-desc">${escapeHtml(q.description || "")}</div>
                </div>
              </div>
              <div>${actionHtml}</div>
            </div>
            <div class="shop-quest-track">
              <div class="shop-quest-fill" style="width:${pct}%;"></div>
            </div>
          </div>
        `;
      }).join("");

      questsList.innerHTML = premBannerHtml + questsItemsHtml;

      document.getElementById("btnQuestsGetPrem")?.addEventListener("click", () => {
        switchShopTab("catalog");
        document.querySelector('#shopCatalogFilters [data-filter="merch"]')?.click();
      });

      questsList.querySelectorAll(".btn-claim-quest").forEach((btn) => {
        btn.addEventListener("click", async () => {
          if (btn.disabled) return;
          btn.disabled = true;
          const key = btn.dataset.key;
          try {
            await claimQuestReward(key);
          } finally {
            if (document.body.contains(btn)) btn.disabled = false;
          }
        });
      });
    }

    // Also render permanent quests
    renderShopPermanentQuests();
  }

  async function claimQuestReward(questKey) {
    triggerHaptic("medium");
    try {
      const resp = await apiFetch("/api/webapp/economy/quests/claim", {
        method: "POST", skipAuthRetry:true,
        body: JSON.stringify({ quest_key: questKey }),
      });
      const isOk = resp && (resp.status === "ok" || resp.status === "success" || resp.ok);
      if (isOk) {
        triggerHaptic("success");
        const btn = document.querySelector(`.btn-claim-quest[data-key="${questKey}"]`);
        if (btn) {
          const rect = btn.getBoundingClientRect();
          fireRewardConfetti(rect.left + rect.width / 2, rect.top);
        } else {
          fireRewardConfetti();
        }
        const isPrem = !!(shopState.overview?.is_premium || state.currentUser?.is_premium);
        const premSuffix = isPrem ? " (Премиум x3)" : "";
        showAppToast(`🎉 Награда получена: +${resp.reward_credits} 🎓!${premSuffix}`);
        await loadShopData();
      } else {
        const err = resp?.detail || resp?.message || "Задание еще не выполнено";
        triggerHaptic("warning");
        showAppToast(err);
      }
    } catch (e) {
      triggerHaptic("error");
      showAppToast(e.message || "Ошибка при получении награды");
    }
  }

  function renderShopPermanentQuests() {
    const list = document.getElementById("shopPermanentQuestsList");
    if (!list) return;
    const ov = shopState.overview;
    const permQuests = orderedQuests(ov?.permanent_quests || []);

    if (permQuests.length === 0) {
      if (shopState.loading) {
        list.innerHTML = getQuestsSkeletonsHtml(3);
        return;
      }
      list.innerHTML = `<div style="text-align:center; padding:24px 16px; color:var(--text-muted); font-size:13px;">Нет подходящих постоянных заданий.</div>`;
      return;
    }

    const isPrem = !!(ov?.is_premium || state.currentUser?.is_premium);

    list.innerHTML = permQuests.map((q) => {
      const key = q.quest_key || q.key;
      const target = q.target_progress || 1;
      const current = q.current_progress || 0;
      const isCompleted = q.is_completed || (current >= target);
      const isClaimed = !!q.is_claimed;
      const pct = Math.min(100, Math.round((current / target) * 100));

      let actionHtml = "";
      if (isClaimed) {
        actionHtml = `<span class="shop-quest-claimed">Получено ${uiIcon("ok").outerHTML}</span>`;
      } else if (isCompleted) {
        actionHtml = `<button type="button" class="btn-claim-quest btn-claim-perm-quest" data-key="${escapeHtml(key)}">Забрать +${q.reward_credits} ${uiIcon("faculty").outerHTML}</button>`;
      } else {
        actionHtml = `<span class="shop-quest-progress-val">${current} / ${target}</span>`;
      }

      const badgeHtml = q.reward_badge ? `<span class="shop-quest-badge-tag">${escapeHtml(q.reward_badge)}</span>` : "";
      const premBadgeHtml = (q.is_premium_boosted || isPrem)
        ? `<span class="shop-quest-prem-pill">${uiIcon("crown").outerHTML} x3</span>`
        : "";

      return `
        <div class="shop-quest-item permanent-quest ${isCompleted && !isClaimed ? 'completed' : ''}">
          <div class="shop-quest-top">
            <div class="shop-quest-info">
              <span class="shop-quest-icon">${symbolHTML(q.icon || "🏆")}</span>
              <div style="flex:1; min-width:0;">
                <div class="shop-quest-title-wrap" style="flex-wrap:wrap; gap:4px;">
                  <span class="shop-quest-title">${escapeHtml(q.title || key)}</span>
                  <span class="shop-quest-reward-pill">+${q.reward_credits} <img class="sm-icon" src="/static/webapp/icons/faculty.svg" alt="" /></span>
                  ${premBadgeHtml}
                  ${badgeHtml}
                </div>
                <div class="shop-quest-desc">${escapeHtml(q.description || "")}</div>
              </div>
            </div>
            <div>${actionHtml}</div>
          </div>
          <div class="shop-quest-track">
            <div class="shop-quest-fill" style="width:${pct}%;"></div>
          </div>
        </div>
      `;
    }).join("");

    list.querySelectorAll(".btn-claim-perm-quest").forEach((btn) => {
      btn.addEventListener("click", async () => {
        if (btn.disabled) return;
        btn.disabled = true;
        const key = btn.dataset.key;
        try {
          await claimPermanentQuestReward(key);
        } finally {
          if (document.body.contains(btn)) btn.disabled = false;
        }
      });
    });
  }

  async function claimPermanentQuestReward(questKey) {
    triggerHaptic("medium");
    try {
      const resp = await apiFetch("/api/webapp/economy/permanent-quests/claim", {
        method: "POST", skipAuthRetry:true,
        body: JSON.stringify({ quest_key: questKey }),
      });
      const isOk = resp && (resp.status === "ok" || resp.status === "success" || resp.ok);
      if (isOk) {
        triggerHaptic("success");
        const btn = document.querySelector(`.btn-claim-perm-quest[data-key="${questKey}"]`);
        if (btn) {
          const rect = btn.getBoundingClientRect();
          fireRewardConfetti(rect.left + rect.width / 2, rect.top);
        } else {
          fireRewardConfetti();
        }
        const isPrem = !!(shopState.overview?.is_premium || state.currentUser?.is_premium);
        const premSuffix = isPrem ? " (Премиум x3)" : "";
        const extraBadgeMsg = resp.reward_badge ? `\n🏆 Титул разблокирован: ${resp.reward_badge}` : "";
        showAppToast(`🎉 Награда получена: +${resp.reward_credits} 🎓!${premSuffix}${extraBadgeMsg}`);
        await loadShopData();
      } else {
        const err = resp?.detail || resp?.message || "Задание еще не выполнено";
        triggerHaptic("warning");
        showAppToast(err);
      }
    } catch (e) {
      triggerHaptic("error");
      showAppToast(e.message || "Ошибка при получении награды");
    }
  }

  function marketEl(id) { return document.getElementById(id); }
  const marketDate = value => new Date(value).toLocaleString('ru-RU', {timeZone:'Europe/Moscow',day:'2-digit',month:'2-digit',year:'numeric',hour:'2-digit',minute:'2-digit'}) + ' МСК';
  let walletSeq=0, walletMode='credits';
  async function walletPage(offset=0) {
    const seq=++walletSeq, owner=paymentOwner(), paid=walletMode==='payments';
    const list=marketEl('walletRows'), more=marketEl('walletMore'), active=marketEl('walletActive');
    if (!offset) {list.textContent='Загрузка…';active.replaceChildren();}
    more.hidden=true;
    marketEl('walletCredits').setAttribute('aria-pressed',String(!paid));
    marketEl('walletPaid').setAttribute('aria-pressed',String(paid));
    const data=await apiFetch(`/api/webapp/economy/wallet?mode=${walletMode}&offset=${offset}`).catch(()=>null);
    if (!currentShop(owner)||seq!==walletSeq) return;
    if (!shopOk(data)||!Array.isArray(data.rows)) {
      if(!offset) {list.textContent='История недоступна';active.textContent='Не удалось загрузить сроки';}
      more.hidden=false;more.textContent='Повторить';more.onclick=()=>walletPage(offset);return;
    }
    active.innerHTML=data.active.map(x=>`<div class="market-row" data-expiry="${Date.parse(x.end)}"><b>${escapeHtml(x.title)}</b><small>до ${marketDate(x.end)}</small></div>`).join('') || 'Нет временных бонусов';
    if (!offset) list.textContent=data.rows.length?'':'Операций пока нет';
    const states={pending:'Ожидает оплаты',succeeded:'Оплачено',canceled:'Отменено',refunded:'Возврат'};
    for (const x of data.rows) {
      if ([...list.children].some(el=>el.dataset.id===x.id)) continue;
      const el=document.createElement('div');el.className='market-row';el.dataset.id=x.id;
      const text=paid?`${states[x.state]||'Уточняется'} · № ${String(x.id).slice(0,8)}`:`Остаток: ${x.balance}`;
      el.innerHTML=`<b>${escapeHtml(x.title)}</b><strong>${!paid&&x.amount>0?'+':''}${Number(x.amount)} ${paid?'₽':'зач.'}</strong><small>${marketDate(x.date)} · ${escapeHtml(text)}</small>`;
      if (paid&&x.state==='pending') {
        const check=document.createElement('button');check.textContent='Проверить';
        check.onclick=async()=>{if(!currentShop(owner))return;check.disabled=true;const row=owner.pending.get(x.id)||{payment_id:x.id};owner.pending.set(x.id,row);await checkPayment(owner,row);check.disabled=false;if(seq===walletSeq)walletPage();};el.append(check);
      }
      list.append(el);
    }
    more.hidden=!data.more;more.textContent='Показать ещё';more.onclick=()=>walletPage(offset+data.rows.length);
  }
  marketEl('walletOpen').onclick=()=>{
    walletMode='credits';marketEl('walletHistory').open=true;switchShopTab('inventory');
    document.querySelector('#shopModal .shop-modal-body').scrollTop=0;
  };
  marketEl('walletPaid').onclick=()=>{walletMode='payments';walletPage();};
  marketEl('walletCredits').onclick=()=>{walletMode='credits';walletPage();};

  function renderShopInventory() {
    const list = document.getElementById("shopInventoryList");
    if (!list) return;
    const ov = shopState.overview;
    if (!ov && shopState.loading) {
      list.innerHTML = getInventorySkeletonsHtml(3);
      return;
    }
    const inv = ov?.inventory || [];
    marketEl('walletCounts').textContent=`Суперлайки: ${ov?.superlike_balance||0} · Откаты: ${ov?.rewind_count||0} · Защита серии: ${ov?.streak_freeze_count||0}`;
    if(ov && shopState.activeTab==='inventory') walletPage();

    const userAvatar = state.currentUser?.photos?.[0] || '/static/webapp/icons/profile.svg';

    // Render Equipped Frame Slot in Showcase Card with live avatar preview
    const equippedCard = document.getElementById("shopEquippedCard");
    const equippedStatusText = document.getElementById("shopEquippedStatusText");
    if (equippedCard) {
      const frameCode = ov?.equipped_frame || state.currentUser?.equipped_frame;
      const fm = getFrameMeta(frameCode);
      const frameClass = fm.cls;
      const frameBadge = fm.badge;
      const frameDesc = fm.desc;

      if (frameCode) {
        const frameTitle = ov?.equipped_frame_title || state.currentUser?.equipped_frame_title || fm.title || 'Рамка профиля';
        if (equippedStatusText) equippedStatusText.textContent = "1 слот активен";
        equippedCard.innerHTML = `
          <div class="shop-equipped-item">
            <div class="shop-equipped-left">
              <div class="shop-frame-avatar-preview ${frameClass}" title="Предпросмотр на вашей аватарке">
                <img src="${escapeHtml(userAvatar)}" class="shop-frame-avatar-img" alt="Профиль" onerror="this.onerror=null;this.src='/static/webapp/icons/profile.svg';" />
                <span class="shop-frame-badge">${symbolHTML(frameBadge)}</span>
              </div>
              <div>
                <div class="shop-equipped-name">${symbolHTML(frameTitle)}</div>
                <div class="shop-equipped-desc">${escapeHtml(frameDesc)}</div>
              </div>
            </div>
            <button type="button" class="btn-unequip-frame" id="btnShopUnequipFrame">Снять</button>
          </div>
        `;
        document.getElementById("btnShopUnequipFrame")?.addEventListener("click", async () => {
          await equipFrame(null);
        });
      } else {
        if (equippedStatusText) equippedStatusText.textContent = "0 слотов активно";
        equippedCard.innerHTML = `
          <div class="shop-equipped-item">
            <div class="shop-equipped-left">
              <div class="shop-frame-avatar-preview frame-none" title="Без рамки">
                <img src="${escapeHtml(userAvatar)}" class="shop-frame-avatar-img" alt="Профиль" onerror="this.onerror=null;this.src='/static/webapp/icons/profile.svg';" />
                <span class="shop-frame-badge">${uiIcon("photo").outerHTML}</span>
              </div>
              <div>
                <div class="shop-equipped-name">Рамка не выбрана</div>
                <div class="shop-equipped-desc">Нажмите «Надеть» на любой рамке ниже для примерки</div>
              </div>
            </div>
          </div>
        `;
      }
    }

    if (inv.length === 0) {
      list.innerHTML = `
        <div class="shop-empty-state-box">
          <div class="shop-empty-icon">${uiIcon("backpack").outerHTML}</div>
          <div class="shop-empty-title">В рюкзаке пока пусто</div>
          <div class="shop-empty-desc">Загляните в Маркет, чтобы выбрать первую рамку профиля, забрать подарки или активировать бусты!</div>
          <button type="button" class="btn-empty-state-action" id="btnGoToShopFromEmptyInv">
            <span>${uiIcon("bag").outerHTML} Перейти в Маркет</span>
          </button>
        </div>
      `;
      document.getElementById("btnGoToShopFromEmptyInv")?.addEventListener("click", () => {
        triggerHaptic("light");
        switchShopTab("catalog");
      });
      return;
    }

    // Filter inventory items
    const filter = shopState.inventoryFilter || "all";
    const filteredInv = inv.filter((it) => {
      const isFrame = it.item_type === "cosmetic" || it.item_code.startsWith("frame_");
      const isGift = Boolean(it.is_gift || it.item_type === "gift" || it.item_code.startsWith("gift_"));
      if (filter === "all") return true;
      if (filter === "active") return !!it.is_equipped || (it.quantity && it.quantity > 0);
      if (filter === "frames") return isFrame;
      if (filter === "gifts") return isGift;
      if (filter === "boosts") return !isFrame && !isGift;
      return true;
    });

    if (filteredInv.length === 0) {
      list.innerHTML = `
        <div class="shop-empty-state-box">
          <div class="shop-empty-icon"><img class="sm-icon" src="/static/webapp/icons/search.svg" alt="" /></div>
          <div class="shop-empty-title">В этой категории пока пусто</div>
          <div class="shop-empty-desc">Попробуйте переключить категорию или загляните в Маркет за новыми предметами.</div>
          <button type="button" class="btn-empty-state-action secondary" id="btnResetInvFilter">
            <span>Показать все (${inv.length})</span>
          </button>
        </div>
      `;
      document.getElementById("btnResetInvFilter")?.addEventListener("click", () => {
        triggerHaptic("light");
        shopState.inventoryFilter = "all";
        const filterBtns = document.querySelectorAll("#shopInventoryFilters .shop-filter-pill");
        filterBtns.forEach(b => b.classList.toggle("active", b.dataset.filter === "all"));
        renderShopInventory();
      });
      return;
    }

    list.innerHTML = filteredInv.map((it) => {
      const isFrame = it.item_type === "cosmetic" || it.item_code.startsWith("frame_");
      const isGift = Boolean(it.is_gift || it.item_type === "gift" || it.item_code.startsWith("gift_"));
      const isCollectible = Boolean(it.is_collectible || (it.badge && it.badge.includes("NFT")));
      const curEquipped = ov?.equipped_frame || state.currentUser?.equipped_frame;
      const isEquippedFrame = isFrame && ((it.item_code === curEquipped) || Boolean(it.is_equipped));

      let actionBtn = "";
      if (isFrame) {
        actionBtn = `
          <button type="button" class="btn-toggle-frame ${isEquippedFrame ? 'equipped' : 'unequipped'}" data-code="${escapeHtml(it.item_code)}" data-equipped="${isEquippedFrame ? '1' : '0'}">
            ${isEquippedFrame ? "Снять" : "Надеть"}
          </button>
        `;
      } else if (isGift) {
        actionBtn = `
          <div class="shop-inv-gift-actions">
            <span class="shop-inv-qty">${it.quantity || 1} шт.</span>
            <button type="button" class="btn-send-inv-gift ${isCollectible ? 'collectible-btn' : ''}" data-gift-code="${escapeHtml(it.item_code)}">
              Подарить 🎁
            </button>
          </div>
        `;
      } else {
        actionBtn = `<span class="shop-inv-qty">${it.quantity || 1} шт.</span>`;
      }

      let iconHtml = "";
      if (isGift) {
        const imgUrl = getGiftImgUrl(it.item_code, it.image_url);
        iconHtml = `<img src="${escapeHtml(imgUrl)}" class="tg-gift-inv-img" alt="${escapeHtml(it.title || '')}" data-fallback-icon="${escapeHtml(it.icon || '🎁')}" onerror="this.onerror=null;this.parentElement.textContent=this.dataset.fallbackIcon||'🎁';" />`;
      } else if (isFrame) {
        const fm = getFrameMeta(it.item_code);
        iconHtml = `
          <div class="shop-frame-avatar-preview ${fm.cls}" style="width:38px;height:38px;" title="Примерка рамки">
            <img src="${escapeHtml(userAvatar)}" class="shop-frame-avatar-img" alt="" onerror="this.onerror=null;this.src='/static/webapp/icons/profile.svg';" />
            <span class="shop-frame-badge" style="width:14px;height:14px;font-size:9px;">${symbolHTML(fm.badge)}</span>
          </div>
        `;
      } else {
        iconHtml = symbolHTML(it.icon || "⚡");
      }

      let subHtml = "";
      if (isGift) {
        const exchangePart = it.exchange_credits ? ` • Обмен: <b>${it.exchange_credits} <img class="sm-icon" src="/static/webapp/icons/faculty.svg" alt="" /></b>` : "";
        subHtml = `<span class="shop-inv-gift-desc">${escapeHtml(it.description || "Подарок Telegram")}</span>${exchangePart}`;
      } else if (isFrame) {
        subHtml = isEquippedFrame ? "Активна в анкете и ленте" : "Рамка профиля • Нажмите «Надеть» для выбора";
      } else {
        subHtml = it.expires_at ? `Действует до ${it.expires_at.slice(0, 10)}` : "Постоянный / расходный бонус";
      }

      const equippedBadgeHtml = isEquippedFrame
        ? `<span class="shop-equipped-badge">${uiIcon("sparkles").outerHTML} Надето на аватарку</span>`
        : "";

      return `
        <div class="shop-inventory-item ${isGift ? 'is-gift-inv-item' : ''} ${isCollectible ? 'is-collectible-inv-item' : ''} ${isEquippedFrame ? 'is-equipped-item' : ''}">
          <div class="shop-inv-left">
            <div class="shop-inv-icon ${isGift ? 'tg-gift-inv-icon-wrap' : ''} ${isCollectible ? 'is-collectible-inv' : ''}">${iconHtml}</div>
            <div class="shop-inv-info">
              <div class="shop-inv-title-wrap">
                <span class="shop-inv-title">${escapeHtml(it.title || it.item_code)}</span>
                ${equippedBadgeHtml}
              </div>
              <div class="shop-inv-sub">${subHtml}</div>
            </div>
          </div>
          <div>${actionBtn}</div>
        </div>
      `;
    }).join("");

    list.querySelectorAll(".btn-toggle-frame").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const code = btn.dataset.code;
        const isEquipped = btn.dataset.equipped === "1";
        await equipFrame(isEquipped ? null : code);
      });
    });

    list.querySelectorAll(".btn-send-inv-gift").forEach((btn) => {
      btn.addEventListener("click", () => {
        const code = btn.dataset.giftCode;
        openSendGiftModal(null, code);
      });
    });
  }

  async function equipFrame(frameCode) {
    triggerHaptic("light");
    try {
      const resp = await apiFetch("/api/webapp/economy/inventory/frame", {
        method: "POST",
        body: JSON.stringify({ frame_code: frameCode }),
      });
      const isOk = resp && (resp.status === "ok" || resp.status === "success" || resp.ok);
      if (isOk) {
        triggerHaptic("success");
        showAppToast(frameCode ? "Рамка надета ✨" : "Рамка снята");
        const normCode = (frameCode && frameCode !== "none") ? frameCode : null;
        if (state.currentUser) {
          state.currentUser.equipped_frame = normCode;
        }
        if (shopState.overview) {
          shopState.overview.equipped_frame = normCode;
          if (Array.isArray(shopState.overview.inventory)) {
            shopState.overview.inventory.forEach((it) => {
              if (it.item_code && it.item_code.startsWith("frame_")) {
                it.is_equipped = (it.item_code === normCode);
              }
            });
          }
        }
        renderShopInventory();
        updateStoriesRowFrame(normCode);
        if (state.activeTab === "profile" && typeof loadProfile === "function") {
          loadProfile();
        }
        await loadShopData();
      } else {
        showAppToast(resp?.message || "Не удалось применить рамку");
      }
    } catch (e) {
      console.warn("Equip frame error:", e);
      showAppToast(e.message || "Ошибка применения рамки");
    }
  }

  // View events require actual visibility. Analytics must never block checkout.
  let marketVisit=null, marketObserver=null;
  const marketSeen=new Set();
  function marketEvent(stage,code='',source='shop',request_id=null){
    if (!marketVisit || marketVisit.uid!==state.currentUser?.id || !state.token) return;
    const marker=JSON.stringify([stage,code,source,request_id]);
    if(marketSeen.has(marker))return;
    marketSeen.add(marker);
    apiFetch('/api/webapp/economy/market-events',{method:'POST',skipAuthRetry:true,
      body:JSON.stringify({visit:marketVisit.id,stage,source,code,request_id})}).catch(()=>{});
  }
  function watchMarket(){
    marketObserver?.disconnect();
    if (!marketVisit || document.hidden || !window.IntersectionObserver) return;
    const token=marketVisit;
    marketObserver=new IntersectionObserver(entries=>{
      if(token!==marketVisit || document.hidden)return;
      for(const row of entries){
        const el=row.target;
        if(!el.isConnected||row.intersectionRatio<.5||el.disabled)continue;
        const rect=el.getBoundingClientRect();
        if(el.contains(document.elementFromPoint(rect.x+rect.width/2,rect.y+rect.height/2)))
          marketEvent('view',el.dataset.sku,el.dataset.placement);
      }
    },{threshold:[.5,1]});
    marketEl('shopModal').querySelectorAll('[data-placement]').forEach(el=>marketObserver.observe(el));
  }
  new MutationObserver(()=>{if(marketVisit)watchMarket();}).observe(marketEl('shopModal'),{childList:true,subtree:true,attributes:true,attributeFilter:['open','hidden','disabled','data-sku']});
  document.addEventListener('visibilitychange',watchMarket);
  function placement(button,code,source){button.dataset.sku=code;button.dataset.placement=source;}
  function marketClick(code,source){marketEvent('view',code,source);marketEvent('click',code,source);}
  function openShopModal(tab = "catalog") {
    const modal = document.getElementById("shopModal");
    if (!modal) return;
    triggerHaptic("light");
    modal.style.display = "flex";
    modal.classList.add("active");
    if(!marketVisit || marketVisit.uid!==state.currentUser?.id){
      marketSeen.clear();
      if(globalThis.crypto?.randomUUID){marketVisit={id:crypto.randomUUID(),uid:state.currentUser?.id};marketEvent('open');}
    }
    startQuestsCountdown();
    switchShopTab(tab);
    watchMarket();
    loadShopData(false);
    if (!paymentSession) recoverPayments();
  }

  function closeShopModal() {
    const modal = document.getElementById("shopModal");
    if (!modal) return;
    triggerHaptic("light");
    marketVisit=null;marketObserver?.disconnect();
    marketEl('packGoal').value='';marketEl('walletHistory').open=false;marketEl('walletRows').replaceChildren();marketEl('walletActive').replaceChildren();
    walletSeq++;projectLoad++;marketEl('shopPlus').open=false;marketEl('plusProjects').replaceChildren();
    stopQuestsCountdown();
    modal.classList.remove("active");
    modal.style.display = "none";
  }

  // ══════════════════════════════════════════════════════════════════
  // 🎲 КОЛЕСО ФОРТУНЫ («СЧАСТЛИВЫЙ БИЛЕТ»)
  // ══════════════════════════════════════════════════════════════════
  const wheelState = {
    sectors: [
      { id: 0, code: "credits_5", icon: "🎓", title: "+5 Зачётов", color: "#3B82F6" },
      { id: 1, code: "credits_10", icon: "🎓", title: "+10 Зачётов", color: "#F59E0B" },
      { id: 2, code: "rewind", icon: "🔄", title: "1 Шпора", color: "#8B5CF6" },
      { id: 3, code: "credits_25", icon: "💰", title: "+25 Зачётов", color: "#EF4444" },
      { id: 4, code: "superlike", icon: "⭐️", title: "1 Суперлайк", color: "#EC4899" },
      { id: 5, code: "boost_6h", icon: "⚡️", title: "Буст 6ч", color: "#F97316" },
      { id: 6, code: "freeze", icon: "🩺", title: "1 Справка", color: "#10B981" },
      { id: 7, code: "gift_bear", icon: "🧸", title: "Мишка Telegram", color: "#6366F1" },
    ],
    canSpinFree: false,
    seq: 0, lastCheck: 0, ready: false,
    paidPrice: 25,
    isSpinning: false,
    currentRotation: 0,
    countdownInterval: null,
  };

  const fw = id => document.getElementById(id);
  const wheelArt = {
    credits_5: ['credits', '+5'], credits_10: ['credits', '+10'], credits_25: ['credits', '+25'],
    rewind: ['undo', 'Шпора'], superlike: ['star', 'Суперлайк'], boost_6h: ['bolt', '6 ч'],
    freeze: ['med', 'Справка'], gift_bear: ['gift', 'Мишка'],
  };

  function wheelIcon(code) {
    const icon = uiIcon(wheelArt[code]?.[0] || 'gift').cloneNode();
    if (code === 'gift_bear') {
      icon.onerror = () => { icon.onerror = null; icon.src = uiIcon('gift').src; };
      icon.src = getGiftImgUrl(code);
    }
    return icon;
  }

  function drawFortuneWheel() {
    const rotor = fw('fortuneWheelCanvas');
    const legend = fw('fortuneSectorsLegend');
    const palette = ['#dcd5ff','#fff1c6','#c3f1e2','#fbd5e7','#dcd5ff','#ffe2ac','#c3f1e2','#fbd5e7'];
    const step = 360 / wheelState.sectors.length;
    rotor.replaceChildren();
    legend.replaceChildren();
    const stops = wheelState.sectors.map(({code,title,probability}, i) => {
      const slice = document.createElement('span');
      slice.className = 'fw-slice';
      slice.style.setProperty('--angle', `${step*i}deg`);
      const label = document.createElement('b');
      label.append(wheelIcon(code), wheelArt[code]?.[1] || title);
      slice.append(label);
      rotor.append(slice);
      const item = document.createElement('li');
      item.append(wheelIcon(code), title);
      if(Number.isFinite(probability)){
        const chance=document.createElement('b');chance.textContent=probability.toLocaleString('ru-RU',{maximumFractionDigits:4})+'%';item.append(chance);
      }
      legend.append(item);
      return `${palette[i%8]} ${i*step}deg ${(i+1)*step-.6}deg, #fff ${(i+1)*step-.6}deg ${(i+1)*step}deg`;
    });
    rotor.style.background = `conic-gradient(from ${-step/2}deg, ${stops.join(',')})`;
  }

  function formatTimeRemaining(seconds) {
    return [Math.floor(seconds/3600), Math.floor(seconds/60)%60, seconds%60]
      .map(n => String(n).padStart(2,'0')).join(':');
  }

  function paintWheel() {
    const s = wheelState;
    const free = fw('btnSpinWheelFree'), paid = fw('btnSpinWheelPaid'), cap = fw('wheelCenterCapBtn');
    const shortage = s.balance < s.paidPrice && !s.canSpinFree;
    const time = formatTimeRemaining(Math.max(0, Math.ceil((s.until-Date.now())/1000)));
    fw('wheelBalance').textContent = s.balance ?? '—';
    const status = s.canSpinFree ? 'Бесплатная попытка доступна' : `Бесплатно через ${time}`;
    fw('fortuneStatusText').textContent = s.isSpinning ? 'Колесо вращается…' : s.error || (!s.ready ? 'Проверяем баланс…' : status);
    if (s.ready) fw('fortuneBadgeText').textContent = status;
    free.hidden = !s.canSpinFree || !!s.error;
    paid.hidden = s.canSpinFree || !!s.error;
    fw('wheelRetry').hidden = !s.error;
    free.disabled = paid.disabled = cap.disabled = !s.ready || s.isSpinning || shortage;
    fw('closeFortuneWheelBtn').disabled = s.isSpinning;
    paid.textContent = !s.ready ? 'Загрузка…' : shortage ? `Не хватает ${s.paidPrice-s.balance} зач.` : `Крутить за ${s.paidPrice} зач.`;
    cap.setAttribute('aria-label', s.canSpinFree ? free.textContent : paid.textContent);
  }

  function updateFortuneWheelUI(data, direct = false) {
    const s = wheelState;
    if (s.isSpinning || (!direct && fw('fortuneWheelModal').classList.contains('active'))) return;
    s.balance = data.credits_balance ?? shopState.overview?.credits_balance ?? 0;
    s.canSpinFree = !!data.can_spin_free;
    s.until = Date.now() + 1000*(data.seconds_left || 0);
    s.paidPrice = data.paid_price ?? 25;
    if (data.sectors?.length) s.sectors = data.sectors;
    s.ready = true;
    s.error = '';
    if (direct) drawFortuneWheel();
    paintWheel();
  }

  async function fetchFortuneWheelStatus() {
    const s = wheelState;
    const seq = ++s.seq;
    s.ready = false;
    s.error = '';
    paintWheel();
    try {
      const data = await apiFetch('/api/webapp/economy/wheel/status');
      if (s.seq !== seq) return;
      if (typeof data?.can_spin_free !== 'boolean') throw Error();
      updateFortuneWheelUI(data, true);
    } catch {
      if (s.seq !== seq) return;
      s.error = 'Не удалось проверить баланс';
      paintWheel();
    }
  }

  let winSeq=0;
  async function loadWins(before=0){
    const seq=++winSeq,uid=state.currentUser?.id,box=fw('winList'),more=fw('winMore');
    more.hidden=true;
    if(!before)box.textContent='Загрузка…';
    const data=await apiFetch('/api/webapp/economy/wheel/history'+(before?'?before='+before:'')).catch(()=>null);
    if(seq!==winSeq||uid!==state.currentUser?.id)return;
    if(!shopOk(data)||!Array.isArray(data.rows)){
      if(!before)box.textContent='Не удалось загрузить выигрыши.';
      more.hidden=false;more.textContent='Повторить';more.onclick=()=>loadWins(before);return;
    }
    if(!before)box.textContent=data.rows.length?'':'Здесь появятся новые выигрыши.';
    for(const x of data.rows){
      const row=document.createElement('div');row.className='market-row';
      row.innerHTML=`<b>${escapeHtml(x.title)}</b><span>${x.cost?Number(x.cost)+' зач.':'Бесплатно'}</span><small>${marketDate(x.date)}</small>`;box.append(row);
    }
    more.hidden=!data.more;more.textContent='Показать ещё';more.onclick=()=>loadWins(data.rows.at(-1).id);
  }
  fw('winHistory').ontoggle=()=>{if(fw('winHistory').open)loadWins();};
  function openFortuneWheelModal() {
    fw('winHistory').open=false;fw('winList').replaceChildren();
    const modal = fw('fortuneWheelModal');
    modal.style.display = 'flex';
    modal.classList.add('active');
    fw('wheelPrizes').open = false;
    modal.querySelector('.fw-scroll').scrollTop = 0;
    fw('wheelRetry').onclick = fetchFortuneWheelStatus;
    fw('closeFortuneWheelBtn').focus({preventScroll:true});
    drawFortuneWheel();
    fetchFortuneWheelStatus();
    const s = wheelState;
    clearInterval(s.countdownInterval);
    s.countdownInterval = setInterval(() => {
      if (!s.ready || s.canSpinFree || s.isSpinning) return;
      if (Date.now() >= s.until && Date.now() > s.lastCheck) {
        s.lastCheck = Date.now()+3000;
        fetchFortuneWheelStatus();
      } else paintWheel();
    }, 1000);
  }

  function closeFortuneWheelModal() {
    if (wheelState.isSpinning) return;
    ++wheelState.seq; ++winSeq;
    clearInterval(wheelState.countdownInterval);
    fw('fortuneWheelModal').classList.remove('active');
    fw('fortuneWheelModal').style.display = 'none';
    fw('btnOpenFortuneWheel').focus({preventScroll:true});
  }

  async function spinFortuneWheel(usePaid = false) {
    const s = wheelState;
    if (s.isSpinning || !s.ready || usePaid === s.canSpinFree || (usePaid && s.balance < s.paidPrice)) return;
    s.isSpinning = true;
    paintWheel();
    triggerHaptic('medium');
    const rotor = fw('fortuneWheelCanvas');
    const gentle = window.matchMedia?.('(prefers-reduced-motion: reduce)')?.matches;
    const started = performance.now();
    const initial = s.currentRotation;
    let angle = initial, frame;
    function rotate(degrees) {
      angle = degrees;
      rotor.style.transform = `rotate(${degrees}deg)`;
    }
    function waiting(now) {
      rotate(initial + Math.max(0, now - started) * (gentle ? .10 : .78));
      frame = requestAnimationFrame(waiting);
    }
    if (preferences.motion) frame = requestAnimationFrame(waiting);
    let resp;
    try {
      resp = await apiFetch('/api/webapp/economy/wheel/spin', {
        method:'POST', skipAuthRetry:true, body:JSON.stringify({use_paid:usePaid}),
      });
    } catch { /* Never replay a possibly debited spin. */ }
    cancelAnimationFrame(frame);
    if (!(resp?.ok || ['ok','success'].includes(resp?.status)) || !resp.sector) {
      rotate(initial);
      s.isSpinning = s.ready = false;
      s.error = resp?.message || 'Результат не подтверждён. Проверьте баланс.';
      paintWheel();
      return;
    }
    const index = s.sectors.findIndex(x => Number(x.id) === Number(resp.sector.sector_id));
    if (index >= 0) {
      const landing = (360 - index * 360 / s.sectors.length) % 360;
      const from = angle;
      const distance = (landing - from % 360 + 360) % 360;
      const travel = gentle ? (distance < 45 ? distance + 360 : distance) : 1080 + distance;
      const duration = gentle ? 800 : 2900;
      if (!preferences.motion) rotate(landing);
      else await new Promise(resolve => {
        const start = performance.now();
        function settle(now) {
          const progress = Math.min(1, Math.max(0, (now - start) / duration));
          rotate(from + travel * (1 - (1 - progress) ** 2));
          if (progress < 1) requestAnimationFrame(settle);
          else resolve();
        }
        requestAnimationFrame(settle);
      });
      s.currentRotation = landing;
      rotor.style.setProperty('--landed', `${landing}deg`);
    }
    rotate(s.currentRotation);
    s.isSpinning = false;
    if (resp.new_balance !== undefined) {
      s.balance = resp.new_balance;
      if (shopState.overview) shopState.overview.credits_balance = resp.new_balance;
      updateEconomyHeaderBadges(resp.new_balance, shopState.overview?.streak_days);
    }
    if (resp.superlike_balance !== undefined && state.currentUser) state.currentUser.superlike_balance = resp.superlike_balance;
    triggerHaptic('success');
    showFortuneWinPopup(resp.sector);
    if(fw('winHistory').open)loadWins();
    fetchFortuneWheelStatus();
    loadShopData();
  }

  function showFortuneWinPopup(sector) {
    fw('fortuneWinEmoji').replaceChildren(wheelIcon(sector.sector_code));
    fw('fortuneWinDesc').textContent = `Начислено · Баланс: ${wheelState.balance} зач.`;
    fw('fortuneWinRewardPill').textContent = sector.sector_title;
    fw('fortuneWinModal').style.display = 'flex';
    fw('closeFortuneWinBtn').focus({preventScroll:true});
  }

  function closeFortuneWinPopup() {
    triggerHaptic("light");
    const modal = document.getElementById("fortuneWinModal");
    if (modal) modal.style.display = "none";
    fw("closeFortuneWheelBtn").focus({preventScroll:true});
  }

  // ══════════════════════════════════════════════════════════════════
  // 🎁 ПОДАРКИ TELEGRAM В ПРОФИЛЬ И ЧАТ
  // ══════════════════════════════════════════════════════════════════
  // 🎁 ПОДАРКИ TELEGRAM В ПРОФИЛЬ И ЧАТ
  // ══════════════════════════════════════════════════════════════════
  const DEFAULT_WEBAPP_GIFTS = [
    {
      code: "gift_heart",
      title: "Сердце (Heart)",
      icon: "💝",
      image_url: "/static/webapp/gifts/gift_heart.webp",
      price_credits: 50,
      exchange_credits: 35,
      description: "Классическое розовое сияющее сердце Telegram — тёплый знак внимания.",
      category: "telegram_classic",
      badge: null,
      is_collectible: false,
    },
    {
      code: "gift_bear",
      title: "Плюшевый мишка (Toy Bear)",
      icon: "🧸",
      image_url: "/static/webapp/gifts/gift_bear.webp",
      price_credits: 50,
      exchange_credits: 35,
      description: "Официальный плюшевый мишка Telegram — тепло, забота и уют.",
      category: "telegram_classic",
      badge: null,
      is_collectible: false,
    },
    {
      code: "gift_box",
      title: "Коробка подарка (Gift Box)",
      icon: "🎁",
      image_url: "/static/webapp/gifts/gift_box.webp",
      price_credits: 80,
      exchange_credits: 60,
      description: "Праздничная коробка с лентой — универсальный сюрприз для любого повода.",
      category: "telegram_classic",
      badge: null,
      is_collectible: false,
    },
    {
      code: "gift_rose",
      title: "Красная роза (Red Rose)",
      icon: "🌹",
      image_url: "/static/webapp/gifts/gift_rose.webp",
      price_credits: 80,
      exchange_credits: 60,
      description: "Элегантная красная роза — символ романтической симпатии.",
      category: "telegram_classic",
      badge: null,
      is_collectible: false,
    },
    {
      code: "gift_cake",
      title: "Праздничный торт (Cake)",
      icon: "🎂",
      image_url: "/static/webapp/gifts/gift_cake.webp",
      price_credits: 160,
      exchange_credits: 120,
      description: "Праздничный торт с клубникой и тремя свечами из Telegram.",
      category: "telegram_classic",
      badge: null,
      is_collectible: false,
    },
    {
      code: "gift_bouquet",
      title: "Букет тюльпанов (Bouquet)",
      icon: "💐",
      image_url: "/static/webapp/gifts/gift_bouquet.webp",
      price_credits: 160,
      exchange_credits: 120,
      description: "Нежный букет весенних тюльпанов из Telegram.",
      category: "telegram_classic",
      badge: null,
      is_collectible: false,
    },
    {
      code: "gift_rocket",
      title: "Космическая ракета (Rocket)",
      icon: "🚀",
      image_url: "/static/webapp/gifts/gift_rocket.webp",
      price_credits: 160,
      exchange_credits: 120,
      description: "Стремительная ракета в полёте с огненным соплом из Telegram.",
      category: "telegram_classic",
      badge: null,
      is_collectible: false,
    },
    {
      code: "gift_trophy",
      title: "Золотой кубок (Golden Trophy)",
      icon: "🏆",
      image_url: "/static/webapp/gifts/gift_trophy.webp",
      price_credits: 320,
      exchange_credits: 240,
      description: "Золотой кубок победителя из Telegram.",
      category: "telegram_classic",
      badge: null,
      is_collectible: false,
    },
    {
      code: "gift_ring",
      title: "Кольцо с бриллиантом (Diamond Ring)",
      icon: "💍",
      image_url: "/static/webapp/gifts/gift_ring.webp",
      price_credits: 320,
      exchange_credits: 240,
      description: "Драгоценное кольцо с бриллиантом чистейшей огранки из Telegram.",
      category: "telegram_classic",
      badge: null,
      is_collectible: false,
    },
    {
      code: "gift_champagne",
      title: "Шампанское (Holiday Drink)",
      icon: "🍾",
      image_url: "/static/webapp/gifts/gift_champagne.webp",
      price_credits: 160,
      exchange_credits: 120,
      description: "Игристый праздничный напиток в честь долгожданного знакомства.",
      category: "telegram_classic",
      badge: null,
      is_collectible: false,
    },
    {
      code: "gift_gem",
      title: "Кристалл (Ion Gem)",
      icon: "💎",
      image_url: "/static/webapp/gifts/gift_gem.webp",
      price_credits: 320,
      exchange_credits: 240,
      description: "Сияющий драгоценный сапфир из коллекции редких Telegram-самоцветов.",
      category: "telegram_classic",
      badge: null,
      is_collectible: false,
    },
    {
      code: "gift_lollipop",
      title: "Леденец Lol Pop",
      icon: "🍭",
      image_url: "/static/webapp/gifts/gift_lollipop.webp",
      price_credits: 2000,
      exchange_credits: 1600,
      description: "Коллекционный артефакт Lol Pop — эксклюзивная сладость.",
      category: "telegram_collectible",
      badge: null,
      is_collectible: true,
    },
    {
      code: "gift_lush_bouquet",
      title: "Lush Bouquet",
      icon: "💐",
      image_url: "/static/webapp/gifts/gift_lush_bouquet.webp",
      price_credits: 2000,
      exchange_credits: 1600,
      description: "Премиальный коллекционный букет из ограниченного тиража Telegram.",
      category: "telegram_collectible",
      badge: null,
      is_collectible: true,
    },
    {
      code: "gift_stellar_rocket",
      title: "Звёздная ракета (Stellar Rocket)",
      icon: "🚀",
      image_url: "/static/webapp/gifts/gift_stellar_rocket.webp",
      price_credits: 2000,
      exchange_credits: 1600,
      description: "Редкий коллекционный раритет Telegram. Космический статус для лучших.",
      category: "telegram_collectible",
      badge: null,
      is_collectible: true,
    },
    {
      code: "gift_valentine_box",
      title: "Valentine Box",
      icon: "💝",
      image_url: "/static/webapp/gifts/gift_valentine_box.webp",
      price_credits: 5000,
      exchange_credits: 4000,
      description: "Редкая коллекционная шкатулка чувств — высший знак признания.",
      category: "telegram_collectible",
      badge: null,
      is_collectible: true,
    },
  ];

  const giftsState = {
    catalog: [...DEFAULT_WEBAPP_GIFTS],
    selectedGiftCode: "gift_bear",
    targetRecipient: null,
  };

  function fetchGiftsCatalog() {
    if (giftsState.request || Date.now() - giftsState.loadedAt < 60000) return;
    const uid = state.currentUser?.id;
    const request = giftsState.request = apiFetch("/api/webapp/gifts/catalog");
    request.catch(() => null).then(resp => {
      if (request !== giftsState.request || uid !== state.currentUser?.id) return;
      giftsState.request = null;
      if (shopOk(resp) && Array.isArray(resp.gifts) && resp.gifts.length) {
        giftsState.catalog = resp.gifts;
        giftsState.loadedAt = Date.now();
        if (!resp.gifts.some(g => g.code === giftsState.selectedGiftCode)) giftsState.selectedGiftCode = resp.gifts[0].code;
        renderShopGiftsCatalog();
        if (document.getElementById("sendGiftModal").classList.contains("active")) {
          renderGiftPickerGrid();
          updateGiftSubmitButton();
        }
      }
    });
  }

  function renderShopGiftsCatalog() {
    const container = document.getElementById("shopGiftsCatalogGrid");
    if (!container) return;
    const items = (giftsState.catalog && giftsState.catalog.length > 0) ? giftsState.catalog : DEFAULT_WEBAPP_GIFTS;

    container.innerHTML = items.map((g) => {
      const imgUrl = getGiftImgUrl(g.code, g.image_url);
      const isCollectible = Boolean(g.is_collectible);
      const badgeClass = isCollectible ? "collectible" : "classic";
      const exchangeCredits = g.exchange_credits || Math.floor(g.price_credits * 0.8);

      return `
        <div class="campus-gift-card telegram-gift-card ${isCollectible ? 'is-collectible-card' : ''}">
          <div class="gift-card-icon-wrap">
            <img src="${imgUrl}" class="tg-gift-real-img" alt="${escapeHtml(g.title)}" onerror="this.onerror=null;this.parentElement.textContent='${g.icon || "🎁"}';" />
          </div>
          <h4 class="gift-card-title">${escapeHtml(g.title)}</h4>
          <p class="gift-card-desc">${escapeHtml(g.description || "")}</p>
          <div class="gift-card-exchange-hint">Обмен при получении: <b>${exchangeCredits} <img class="sm-icon" src="/static/webapp/icons/faculty.svg" alt="" /></b></div>
          <div class="gift-card-price-row">
            <span class="gift-card-price">${g.price_credits} <img class="sm-icon" src="/static/webapp/icons/faculty.svg" alt="" /></span>
            <button type="button" class="gift-card-send-btn ${isCollectible ? 'collectible-btn' : ''}" data-gift-code="${g.code}">
              Подарить 🎁
            </button>
          </div>
        </div>
      `;
    }).join("");

    container.querySelectorAll(".gift-card-send-btn").forEach((btn) => {
      btn.addEventListener("click", () => {
        const code = btn.dataset.giftCode;
        openSendGiftModal(null, code);
      });
    });
  }

  function openSendGiftModal(recipient = null, preselectedCode = null) {
    triggerHaptic("light");
    const modal = document.getElementById("sendGiftModal");
    if (!modal) return;

    giftsState.targetRecipient = recipient;
    if (preselectedCode) {
      giftsState.selectedGiftCode = preselectedCode;
    } else if (!giftsState.selectedGiftCode && giftsState.catalog.length > 0) {
      giftsState.selectedGiftCode = giftsState.catalog[0].code;
    }

    const recRow = document.getElementById("giftRecipientRow");
    const recSelectBox = document.getElementById("giftSelectRecipientBox");
    const recAvatar = document.getElementById("giftRecipientAvatar");
    const recName = document.getElementById("giftRecipientName");
    const recSelect = document.getElementById("giftRecipientSelect");

    if (recipient) {
      if (recRow) recRow.style.display = "flex";
      if (recSelectBox) recSelectBox.style.display = "none";
      const photo = recipient.photo_url || recipient.avatar_url || (recipient.photos && recipient.photos[0]) || recipient.avatar || DEFAULT_FALLBACK_AVATAR;
      if (recAvatar) recAvatar.src = photo;
      if (recName) recName.textContent = recipient.name || recipient.first_name || "Студент";
    } else {
      if (recRow) recRow.style.display = "none";
      if (recSelectBox) recSelectBox.style.display = "block";
      const matches = state.matches || [];
      const avatarRow = document.getElementById("giftRecipientsAvatarRow");
      if (avatarRow) {
        if (matches.length === 0) {
          avatarRow.innerHTML = `<div style="padding: 10px 14px; font-size: 12px; color: var(--text-muted); background: #F1F5F9; border-radius: 12px; width: 100%;">У вас пока нет активных мэтчей. Начните общаться во вкладке «Мэтчи», чтобы дарить подарки!</div>`;
        } else {
          avatarRow.innerHTML = matches.map((m, idx) => {
            const pId = m.partner?.id || m.user_id;
            const pName = m.partner?.name || m.name || "Студент";
            const pPhoto = m.photo_url || m.partner?.avatar || (m.photos && m.photos[0]) || "/static/webapp/assets/default_avatar.jpg";
            return `
              <div class="gift-recipient-pill ${idx === 0 ? 'active' : ''}" data-recipient-id="${pId}">
                <img src="${pPhoto}" class="gift-recipient-pill-avatar" alt="${escapeHtml(pName)}" onerror="this.onerror=null;this.src='/static/webapp/assets/default_avatar.jpg';" />
                <span class="gift-recipient-pill-name">${escapeHtml(pName)}</span>
              </div>
            `;
          }).join("");

          avatarRow.querySelectorAll(".gift-recipient-pill").forEach(pill => {
            pill.addEventListener("click", () => {
              avatarRow.querySelectorAll(".gift-recipient-pill").forEach(p => p.classList.remove("active"));
              pill.classList.add("active");
              const rid = pill.dataset.recipientId;
              if (recSelect) recSelect.value = rid;
              triggerHaptic("selection");
            });
          });
        }
      }
      if (recSelect) {
        recSelect.innerHTML = `<option value="">Выберите студента из ваших мэтчей...</option>` +
          matches.map((m, idx) => {
            const pId = m.partner?.id || m.user_id;
            const pName = m.partner?.name || m.name || "Студент";
            return `<option value="${pId}" ${idx === 0 ? 'selected' : ''}>${escapeHtml(pName)}</option>`;
          }).join("");
      }
    }

    fetchGiftsCatalog();
    renderGiftPickerGrid();

    const msgInput = document.getElementById("giftMessageInput");
    if (msgInput) msgInput.value = "";
    const charCount = document.getElementById("giftCharCount");
    if (charCount) charCount.textContent = "0";
    const anonToggle = document.getElementById("giftAnonymousToggle");
    if (anonToggle) anonToggle.checked = false;

    updateGiftSubmitButton();

    modal.style.display = "flex";
    modal.classList.add("active");
  }

  function closeSendGiftModal() {
    triggerHaptic("light");
    const modal = document.getElementById("sendGiftModal");
    if (modal) {
      modal.classList.remove("active");
      modal.style.display = "none";
    }
  }

  function renderGiftPickerGrid() {
    const container = document.getElementById("giftPickerGrid");
    if (!container) return;
    const gifts = (giftsState.catalog && giftsState.catalog.length > 0) ? giftsState.catalog : DEFAULT_WEBAPP_GIFTS;
    if (!gifts || gifts.length === 0) return;

    container.innerHTML = gifts.map((g) => {
      const isSelected = g.code === giftsState.selectedGiftCode;
      const isCollectible = Boolean(g.is_collectible);
      const imgUrl = getGiftImgUrl(g.code, g.image_url);
      return `
        <div class="gift-picker-item ${isSelected ? 'selected' : ''} ${isCollectible ? 'is-collectible-picker' : ''}" data-gift-code="${g.code}" role="button" tabindex="0">
          ${isCollectible ? '<span class="picker-collectible-star">💎</span>' : ''}
          <div class="gift-picker-icon">
            <img src="${escapeHtml(imgUrl)}" class="tg-gift-picker-img" alt="${escapeHtml(g.title)}" data-fallback-icon="${escapeHtml(g.icon || '🎁')}" onerror="this.onerror=null;this.parentElement.textContent=this.dataset.fallbackIcon||'🎁';" />
          </div>
          <div class="gift-picker-name">${escapeHtml(g.title)}</div>
          <div class="gift-picker-price">${g.price_credits} <img class="sm-icon" src="/static/webapp/icons/faculty.svg" alt="" /></div>
        </div>
      `;
    }).join("");

    container.querySelectorAll(".gift-picker-item").forEach((item) => {
      item.addEventListener("click", () => {
        triggerHaptic("selection");
        giftsState.selectedGiftCode = item.dataset.giftCode;
        container.querySelectorAll(".gift-picker-item").forEach(i => i.classList.remove("selected"));
        item.classList.add("selected");
        updateGiftSubmitButton();
      });
    });
  }

  function updateGiftSubmitButton() {
    const gift = (giftsState.catalog || []).find(g => g.code === giftsState.selectedGiftCode)
      || DEFAULT_WEBAPP_GIFTS.find(g => g.code === giftsState.selectedGiftCode);
    const price = gift ? gift.price_credits : 15;
    const icon = gift ? gift.icon : "🎁";
    const title = gift ? gift.title : "Подарок";
    const imgUrl = gift ? getGiftImgUrl(gift.code, gift.image_url) : "";

    const invItem = (shopState.overview?.inventory || []).find(
      it => it.item_code === giftsState.selectedGiftCode && (it.quantity || 0) > 0
    );

    const btnIcon = document.getElementById("btnSubmitGiftIcon");
    const btnText = document.getElementById("btnSubmitGiftText");
    if (btnIcon) {
      if (imgUrl) {
        btnIcon.innerHTML = `<img src="${escapeHtml(imgUrl)}" class="tg-gift-btn-img" alt="" data-fallback-icon="${escapeHtml(icon)}" onerror="this.onerror=null;this.parentElement.textContent=this.dataset.fallbackIcon||'🎁';" />`;
      } else {
        btnIcon.textContent = icon;
      }
    }
    if (btnText) {
      if (invItem) {
        btnText.textContent = `Подарить «${title}» из инвентаря (${invItem.quantity} шт.)`;
      } else {
        btnText.textContent = `Подарить «${title}» за ${price} 🎓`;
      }
    }
  }

  async function submitSendGift() {
    triggerHaptic("medium");
    let recipientId = giftsState.targetRecipient?.id || giftsState.targetRecipient?.user_id;
    if (!recipientId) {
      const select = document.getElementById("giftRecipientSelect");
      recipientId = select?.value;
    }

    if (!recipientId) {
      triggerHaptic("warning");
      showAppToast("Выберите получателя подарка");
      return;
    }

    const gift = giftsState.catalog.find(g => g.code === giftsState.selectedGiftCode)
      || DEFAULT_WEBAPP_GIFTS.find(g => g.code === giftsState.selectedGiftCode);
    if (!gift) {
      triggerHaptic("warning");
      showAppToast("Выберите подарок");
      return;
    }

    const inventoryItem = (shopState.overview?.inventory || []).find(
      it => it.item_code === giftsState.selectedGiftCode && (it.quantity || 0) > 0
    );
    const hasInInventory = Boolean(inventoryItem);
    const currentBal = shopState.overview?.credits_balance ?? state.currentUser?.credits_balance ?? 0;

    if (!hasInInventory && currentBal < gift.price_credits) {
      triggerHaptic("warning");
      showSpendConfirmModal({
        giftPurchase: true,
        icon: "🔒",
        title: "Недостаточно зачётов",
        desc: `Для подарка «${gift.title}» нужно ${gift.price_credits} 🎓. Баланс: ${currentBal} 🎓. Пополните баланс в магазине!`,
        cost: gift.price_credits,
        submitText: "Магазин зачётов",
        onConfirm: () => {
          closeSendGiftModal();
          if (typeof openShopModal === "function") {
            openShopModal("catalog");
          }
        }
      });
      return;
    }

    const message = (document.getElementById("giftMessageInput")?.value || "").trim();
    const isAnonymous = Boolean(document.getElementById("giftAnonymousToggle")?.checked);

    showSpendConfirmModal({
      giftPurchase: true,
      icon: gift.icon || gift.emoji || "🎁",
      title: `Подарить «${gift.title}»?`,
      desc: hasInInventory
        ? `Использовать 1 предмет из инвентаря для отправки ${isAnonymous ? "анонимно" : "со своим именем"}.`
        : `С вашего баланса будет списано ${gift.price_credits} 🎓.${isAnonymous ? " Отправка анонимная." : ""}`,
      cost: hasInInventory ? 0 : gift.price_credits,
      costLabel: hasInInventory ? "1 шт. (Инвентарь)" : `-${gift.price_credits} 🎓`,
      curBalanceLabel: hasInInventory ? `${inventoryItem.quantity} шт.` : `${currentBal} 🎓`,
      remainingLabel: hasInInventory ? `${inventoryItem.quantity - 1} шт.` : `${currentBal - gift.price_credits} 🎓`,
      submitText: hasInInventory ? "Отправить из инвентаря" : `Подарить за ${gift.price_credits} 🎓`,
      onConfirm: async () => {
        await executeSendGift(recipientId, gift, message, isAnonymous);
      }
    });
  }

  async function executeSendGift(recipientId, gift, message, isAnonymous) {
    const btn = document.getElementById("btnSubmitSendGift");
    if (btn) btn.disabled = true;

    try {
      const resp = await apiFetch("/api/webapp/gifts/send", {
        method: "POST",
        body: JSON.stringify({
          recipient_id: parseInt(recipientId, 10),
          gift_code: gift.code,
          message: message || null,
          is_anonymous: isAnonymous,
        }),
      });

      const isOk = resp && (resp.status === "ok" || resp.status === "success" || resp.ok);
      if (isOk) {
        triggerHaptic("success");
        showAppToast(resp.message || `🎁 Подарок «${gift.title}» успешно отправлен!`);
        closeSendGiftModal();
        if (resp.new_balance !== undefined) {
          if (shopState.overview) shopState.overview.credits_balance = resp.new_balance;
          if (state.currentUser) state.currentUser.credits_balance = resp.new_balance;
          updateEconomyHeaderBadges(resp.new_balance, shopState.overview?.streak_days);
        }
        // FE-H8: если сейчас открыт чат с этим получателем — сразу добавляем подарочную карточку в чат
        if (
          resp.chat_message &&
          isElementVisible(chatScreenModal) &&
          currentChatPartner &&
          String(currentChatPartner.id) === String(recipientId) &&
          chatMessagesInner
        ) {
          const msgId = resp.chat_message.id;
          if (!msgId || !chatMessagesInner.querySelector(`[data-msg-id="${CSS.escape(String(msgId))}"]`)) {
            if (!chatMessagesInner.querySelector(".chat-msg-row") && !chatMessagesInner.querySelector(".chat-system-card")) {
              chatMessagesInner.innerHTML = "";
            }
            chatMessagesInner.insertAdjacentHTML("beforeend", renderMessageHtml({
              ...resp.chat_message,
              is_mine: true,
            }));
            scrollChatToBottom(true);
          }
        }
        await loadShopData();
        // FE-H8: обновляем полку подарков в detailsSheet только если она реально открыта для этого пользователя
        if (isElementVisible(detailsSheetOverlay) && String(currentDetailsSheetUserId) === String(recipientId)) {
          loadAndRenderProfileGifts(recipientId, false);
        }
      } else {
        triggerHaptic("error");
        showAppToast(resp?.detail || resp?.message || "Не удалось отправить подарок");
      }
    } catch (e) {
      triggerHaptic("error");
      showAppToast(e.message || "Ошибка отправки подарка");
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function loadAndRenderProfileGifts(userId, isOwnProfile = false) {
    const scrollContainer = document.getElementById("sheetGiftsScroll");
    const countBadge = document.getElementById("sheetGiftsCount");
    if (!scrollContainer) return;

    try {
      const resp = await apiFetch(`/api/webapp/profile/${userId}/gifts`);
      const isOk = resp && (resp.status === "ok" || resp.status === "success" || resp.ok);
      if (!isOk || !resp.gifts || resp.gifts.length === 0) {
        if (countBadge) countBadge.textContent = "0";
        scrollContainer.innerHTML = `
          <div style="font-size:12px;color:var(--text-muted);padding:8px 0;">
            ${isOwnProfile ? "У вас пока нет подарков. Друзья и мэтчи могут дарить подарки!" : "У студента пока нет подарков. Будьте первым, кто сделает сюрприз!"}
          </div>
        `;
        return;
      }

      if (countBadge) countBadge.textContent = String(resp.gifts.length);

      scrollContainer.innerHTML = resp.gifts.map((g) => {
        const isCollectible = Boolean(g.is_collectible);
        const exchangeVal = g.exchange_credits || 20;

        const pinBtnHtml = isOwnProfile ? `
          <button type="button" class="profile-gift-pin-toggle-btn ${g.is_pinned ? 'pinned' : ''}" data-gift-id="${g.id}">
            ${g.is_pinned ? '📌 Закреплён' : 'Закрепить'}
          </button>
          <button type="button" class="profile-gift-exchange-btn" data-gift-id="${g.id}" data-gift-title="${escapeHtml(g.gift_title)}" data-credits="${exchangeVal}" ${g.is_pinned ? 'disabled title="Сначала открепите подарок"' : ''}>
            🔄 Обменять (+${exchangeVal} 🎓)
          </button>
        ` : "";

        const imgUrl = getGiftImgUrl(g.gift_code, g.image_url);

        return `
          <div class="profile-gift-card ${g.is_pinned ? 'is-pinned' : ''} ${isCollectible ? 'is-collectible-card' : ''}" title="${escapeHtml(g.message || '')}">
            ${g.is_pinned ? '<span class="profile-gift-pin-badge">📌</span>' : ''}
            ${isCollectible ? '<span class="profile-gift-badge-nft">💎 NFT</span>' : ''}
            <div class="profile-gift-card-icon">
              <img src="${escapeHtml(imgUrl)}" class="tg-gift-shelf-img" alt="${escapeHtml(g.gift_title)}" data-fallback-icon="${escapeHtml(g.gift_icon || '🎁')}" onerror="this.onerror=null;this.parentElement.textContent=this.dataset.fallbackIcon||'🎁';" />
            </div>
            <div class="profile-gift-card-title">${escapeHtml(g.gift_title)}</div>
            <div class="profile-gift-card-sender">${escapeHtml(g.sender_name || "От друга")}</div>
            ${pinBtnHtml}
          </div>
        `;
      }).join("");

      if (isOwnProfile) {
        scrollContainer.querySelectorAll(".profile-gift-pin-toggle-btn").forEach((btn) => {
          btn.addEventListener("click", async () => {
            const giftId = btn.dataset.giftId;
            await toggleGiftPin(giftId, userId);
          });
        });

        scrollContainer.querySelectorAll(".profile-gift-exchange-btn").forEach((btn) => {
          btn.addEventListener("click", async () => {
            if (btn.disabled) {
              triggerHaptic("warning");
              showAppToast("Сначала открепите подарок из витрины!");
              return;
            }
            const giftId = btn.dataset.giftId;
            const giftTitle = btn.dataset.giftTitle;
            const credits = parseInt(btn.dataset.credits, 10);
            await convertUserGift(giftId, giftTitle, credits, userId);
          });
        });
      }
    } catch (e) {
      console.warn("Error loading profile gifts:", e);
      scrollContainer.innerHTML = `<div style="font-size:12px;color:var(--text-muted);padding:8px 0;">Не удалось загрузить подарки</div>`;
    }
  }

  async function toggleGiftPin(giftId, userId) {
    triggerHaptic("medium");
    try {
      const resp = await apiFetch(`/api/webapp/profile/gifts/${giftId}/pin`, { method: "POST" });
      const isOk = resp && (resp.status === "ok" || resp.status === "success" || resp.ok);
      if (isOk) {
        triggerHaptic("success");
        showAppToast(resp.message || "Статус закрепления обновлён");
        loadAndRenderProfileGifts(userId, true);
      } else {
        triggerHaptic("warning");
        showAppToast(resp?.detail || resp?.message || "Не удалось закрепить подарок");
      }
    } catch (e) {
      triggerHaptic("error");
      showAppToast(e.message || "Ошибка");
    }
  }

  async function convertUserGift(giftId, giftTitle, credits, userId) {
    triggerHaptic("medium");
    const ok = window.confirm(`Обменять подарок «${giftTitle}» на +${credits} 🎓?\n\nПодарок будет удалён с витрины, а зачёты моментально поступят на ваш баланс.`);
    if (!ok) return;

    try {
      const resp = await apiFetch(`/api/webapp/profile/gifts/${giftId}/convert`, { method: "POST" });
      const isOk = resp && (resp.status === "ok" || resp.status === "success" || resp.ok);
      if (isOk) {
        triggerHaptic("success");
        showAppToast(resp.message || `Подарок «${giftTitle}» успешно обменян на +${credits} 🎓!`);
        if (resp.new_balance !== undefined) {
          if (shopState.overview) shopState.overview.credits_balance = resp.new_balance;
          updateEconomyHeaderBadges(resp.new_balance, shopState.overview?.streak_days);
        }
        loadAndRenderProfileGifts(userId, true);
      } else {
        triggerHaptic("warning");
        showAppToast(resp?.detail || resp?.message || "Не удалось обменять подарок");
      }
    } catch (e) {
      triggerHaptic("error");
      showAppToast(e.message || "Ошибка при обмене подарка");
    }
  }

  function setupShopListeners() {
    window.addEventListener("focus", recoverPayments);
    window.addEventListener("pageshow", event => { if (event.persisted) recoverPayments(); });
    document.addEventListener("visibilitychange", recoverPayments);
    tg?.onEvent?.("activated", recoverPayments);
    document.getElementById("openShopBtn")?.addEventListener("click", () => openShopModal("catalog"));
    document.getElementById("closeShopModalBtn")?.addEventListener("click", () => closeShopModal());
    document.getElementById("tabShopCatalog")?.addEventListener("click", () => switchShopTab("catalog"));
    document.getElementById("tabShopPacks")?.addEventListener("click", () => switchShopTab("packs"));
    document.getElementById("tabShopGifts")?.addEventListener("click", () => switchShopTab("gifts"));
    document.getElementById("tabShopQuests")?.addEventListener("click", () => switchShopTab("quests"));
    document.getElementById("tabShopInventory")?.addEventListener("click", () => switchShopTab("inventory"));

    // Quick deposit clicks
    document.getElementById("shopChipCredits")?.addEventListener("click", () => {
      triggerHaptic("light");
      switchShopTab("packs");
    });
    document.getElementById("btnGoToPacksFromShop")?.addEventListener("click", () => {
      triggerHaptic("light");
      switchShopTab("packs");
    });


    // Quests Subtabs (Daily vs Permanent)
    document.getElementById("btnSubtabDailyQuests")?.addEventListener("click", () => {
      triggerHaptic("light");
      switchQuestsSubTab("daily");
    });
    document.getElementById("btnSubtabPermanentQuests")?.addEventListener("click", () => {
      triggerHaptic("light");
      switchQuestsSubTab("permanent");
    });

    // Refill banner prompt button: switches to Quests tab
    document.getElementById("btnGoToQuestsFromShop")?.addEventListener("click", () => {
      triggerHaptic("light");
      switchShopTab("quests");
    });


    // Fortune Wheel Triggers (FE-M9: платный спин всегда через подтверждение расхода)
    const confirmPaidWheelSpin = () => {
      if (!wheelState.ready || wheelState.isSpinning || !fw('spendConfirmModal')) return;
      const bal = wheelState.balance;
      const cost = wheelState.paidPrice;
      if (bal < cost) {
        triggerHaptic("warning");
        showAppToast(`Недостаточно зачётов (нужно ${cost} 🎓, у вас ${bal} 🎓)`);
        return;
      }
      showSpendConfirmModal({
        icon: '🎡',
        confirmedBalance: bal,
        title: 'Крутить колесо удачи?',
        desc: 'Зачёты спишутся за одну попытку. Приз выбирается случайно.',
        cost: cost,
        costLabel: `-${cost} 🎓`,
        curBalanceLabel: `${bal} 🎓`,
        remainingLabel: `${bal - cost} 🎓`,
        submitText: `Крутить за ${cost} 🎓`,
        onConfirm: async () => {
          await spinFortuneWheel(true);
        },
      });
    };
    document.getElementById("btnOpenFortuneWheel")?.addEventListener("click", () => openFortuneWheelModal());
    document.getElementById("closeFortuneWheelBtn")?.addEventListener("click", () => closeFortuneWheelModal());
    document.getElementById("wheelCenterCapBtn")?.addEventListener("click", () => {
      if (wheelState.canSpinFree) spinFortuneWheel(false);
      else confirmPaidWheelSpin();
    });
    document.getElementById("btnSpinWheelFree")?.addEventListener("click", () => spinFortuneWheel(false));
    document.getElementById("btnSpinWheelPaid")?.addEventListener("click", () => confirmPaidWheelSpin());
    document.getElementById("closeFortuneWinBtn")?.addEventListener("click", () => closeFortuneWinPopup());

    // Send Gift Triggers
    document.getElementById("closeSendGiftBtn")?.addEventListener("click", () => closeSendGiftModal());
    document.getElementById("btnSubmitSendGift")?.addEventListener("click", () => submitSendGift());
    const giftMsgInput = document.getElementById("giftMessageInput");
    if (giftMsgInput) {
      giftMsgInput.addEventListener("input", (e) => {
        const val = e.target.value || "";
        const counter = document.getElementById("giftCharCount");
        if (counter) counter.textContent = String(val.length);
      });
      giftMsgInput.addEventListener("focus", () => {
        setTimeout(() => {
          giftMsgInput.scrollIntoView({ behavior: "smooth", block: "center" });
        }, 250);
      });
    }

    const fortuneWheelModal = document.getElementById("fortuneWheelModal");
    if (fortuneWheelModal) {
      fortuneWheelModal.addEventListener("click", (e) => {
        if (e.target === fortuneWheelModal) closeFortuneWheelModal();
      });
    }

    const fortuneWinModal = document.getElementById("fortuneWinModal");
    if (fortuneWinModal) {
      fortuneWinModal.addEventListener("click", (e) => {
        if (e.target === fortuneWinModal) closeFortuneWinPopup();
      });
    }

    const sendGiftModal = document.getElementById("sendGiftModal");
    if (sendGiftModal) {
      sendGiftModal.addEventListener("click", (e) => {
        if (e.target === sendGiftModal) closeSendGiftModal();
      });
    }

    // Spend Confirmation Modal Listeners
    document.getElementById("btnSpendConfirmCancel")?.addEventListener("click", () => closeSpendConfirmModal());
    document.getElementById("btnSpendConfirmSubmit")?.addEventListener("click", () => handleSpendConfirmSubmit());
    const spendConfirmModal = document.getElementById("spendConfirmModal");
    if (spendConfirmModal) {
      spendConfirmModal.addEventListener("click", (e) => {
        if (e.target === spendConfirmModal) closeSpendConfirmModal();
      });
    }

    // Catalog Filter Pills
    document.getElementById('shopAffordable')?.addEventListener('click', event => {
      const btn = event.currentTarget;
      btn.setAttribute('aria-pressed', String(btn.getAttribute('aria-pressed') !== 'true'));
      renderShopCatalog();
    });
    document.getElementById('shopChipCredits')?.addEventListener('keydown', event => {
      if (event.key === 'Enter' || event.key === ' ') { event.preventDefault(); event.currentTarget.click(); }
    });
    const catalogFilterContainer = document.getElementById("shopCatalogFilters");
    if (catalogFilterContainer) {
      catalogFilterContainer.querySelectorAll(".shop-filter-pill").forEach((btn) => {
        btn.addEventListener("click", () => {
          triggerHaptic("light");
          catalogFilterContainer.querySelectorAll(".shop-filter-pill").forEach(b => b.classList.remove("active"));
          btn.classList.add("active");
          shopState.catalogFilter = btn.dataset.filter || "all";
          renderShopCatalog();
        });
      });
    }

    // Inventory Filter Pills
    const inventoryFilterContainer = document.getElementById("shopInventoryFilters");
    if (inventoryFilterContainer) {
      inventoryFilterContainer.querySelectorAll(".shop-filter-pill").forEach((btn) => {
        btn.addEventListener("click", () => {
          triggerHaptic("light");
          inventoryFilterContainer.querySelectorAll(".shop-filter-pill").forEach(b => b.classList.remove("active"));
          btn.classList.add("active");
          shopState.inventoryFilter = btn.dataset.filter || "all";
          renderShopInventory();
        });
      });
    }

    // Streak Stipend Claim Button (блокируем на время запроса — FE-M9)
    const claimStreakBtn = document.getElementById("btnClaimDailyStreak");
    claimStreakBtn?.addEventListener("click", async () => {
      if (claimStreakBtn.disabled) return;
      claimStreakBtn.disabled = true;
      triggerHaptic("medium");
      try {
        const resp = await apiFetch("/api/webapp/economy/streak/claim", { method: "POST", skipAuthRetry:true });
        const isOk = resp && (resp.status === "ok" || resp.status === "success" || resp.ok);
        if (isOk) {
          triggerHaptic("success");
          const rect = claimStreakBtn.getBoundingClientRect();
          fireRewardConfetti(rect.left + rect.width / 2, rect.top);
          showAppToast(`🔥 Стипендия получена: +${resp.reward_credits} 🎓! Серия: ${resp.new_streak || resp.streak_days} дн.`);
          await loadShopData();
        } else {
          const err = resp?.detail || resp?.message || "Стипендия уже собрана сегодня";
          triggerHaptic("warning");
          showAppToast(err);
        }
      } catch (e) {
        triggerHaptic("error");
        showAppToast(e.message || "Ошибка");
      } finally {
        claimStreakBtn.disabled = !shopState.overview?.can_claim_streak;
      }
    });

    const shopModal = document.getElementById("shopModal");
    if (shopModal) {
      shopModal.addEventListener("click", (e) => {
        if (e.target === shopModal) closeShopModal();
      });
    }
  }

  // ─── Theme Management System (StudMatch) ─────────────────────
  const systemDark = matchMedia('(prefers-color-scheme: dark)');
  const reducedMotion = matchMedia('(prefers-reduced-motion: reduce)');
    let preferenceKey;
    let preferences = {theme:'auto', size:'normal', contrast:false, motion:true, vibration:true, saver:false};

    function applyTheme() {
      const mode = preferences.theme === 'auto'
        ? ((tg?.initData || tg?.themeParams?.bg_color) && tg.colorScheme ? tg.colorScheme : systemDark.matches ? 'dark' : 'light')
        : preferences.theme === 'amoled' ? 'dark' : preferences.theme;
      const root = document.documentElement;
      root.classList.toggle('app-amoled', preferences.theme === 'amoled');
      root.classList.toggle('app-contrast', preferences.contrast);
      root.dataset.reading = preferences.size;
      root.dataset.theme = mode;
      document.documentElement.style.colorScheme = mode;
      // The Telegram chrome is outside the DOM and can follow a different palette.
      const chrome = preferences.theme === 'amoled' ? '#000000' : mode === 'dark' ? '#101018' : '#f8f9fe';
      for (const [method, version] of [['setHeaderColor','6.9'],['setBackgroundColor','6.1'],['setBottomBarColor','7.10']]) {
        try {
          if (tg?.[method] && tg.isVersionAtLeast?.(version) !== false) tg[method](chrome);
        } catch { /* Older WebViews may expose unsupported methods. */ }
      }
      document.documentElement.classList.toggle('app-no-motion', !preferences.motion || reducedMotion.matches);
    }

    function loadPreferences() {
      let id = state.currentUser?.id || tg?.initDataUnsafe?.user?.id;
      if (!id) {
        try { id = localStorage.getItem('studmatch_tg_user_id'); } catch {}
      }
      const key = id ? `sm:preferences:${id}` : null;
      if (key === preferenceKey) return;
      preferenceKey = key;
      let saved;
      try { saved = key && JSON.parse(localStorage.getItem(key)); } catch {}
      preferences = {
        size:['medium','large'].includes(saved?.size) ? saved.size : 'normal',
        contrast:saved?.contrast === true,
        theme:['dark','light','amoled'].includes(saved?.theme) ? saved.theme : 'auto',
        motion:saved?.motion !== false, vibration:saved?.vibration !== false, saver:saved?.saver === true
      };
      applyTheme();
    }

    function savePreference(name, value) {
      preferences[name] = value;
      applyTheme();
      try {
        if (preferenceKey) localStorage.setItem(preferenceKey, JSON.stringify(preferences));
      } catch { showAppToast('Настройки действуют только до закрытия приложения'); }
    }

  function closeThemeModal() {
    const modal = document.getElementById("themeModal");
    if (!modal) return;
    modal.classList.remove("active");
    modal.style.display = "none";
  }

  function setupThemeListeners() {
    document.getElementById("closeThemeModalBtn")?.addEventListener("click", closeThemeModal);

    const themeModalEl = document.getElementById("themeModal");
    themeModalEl?.addEventListener("click", (e) => {
      if (e.target === themeModalEl) {
        closeThemeModal();
      }
    });
  }

  // ==========================================
  // 🔥 Duolingo-style Streak System & Hub Engine
  // ==========================================
  let streakState = {
    streak_days: 0,
    flame_state: "pending",
    is_ignited_today: false,
    today_swipes: 0,
    today_target: 5,
    freeze_count: 0,
    freeze_max: 2,
    freeze_price: 15,
    repair_price: 25,
    streak_repair_available: false,
    streak_repair_hours_left: 0,
    week_calendar: [],
    milestones: [],
    is_streak_society: false,
  };

  let streakCelebrationTimer = null;

  function updateHeaderStreakButton(data) {
    const btn = document.getElementById("headerStreakBtn");
    const badge = document.getElementById("headerStreakBadge");
    if (!btn || !badge) return;

    badge.textContent = `${data.streak_days || 0}`;

    btn.classList.remove("pending", "ignited", "frozen", "broken_repair");
    const flameState = data.flame_state || (data.is_ignited_today ? "ignited" : "pending");
    btn.classList.add(flameState);

    const iconEl = btn.querySelector(".streak-icon");
    if (iconEl) {
      if (flameState === "frozen") {
        setSymbolLabel(iconEl, "🧊");
      } else if (flameState === "broken_repair") {
        setSymbolLabel(iconEl, "💔");
      } else {
        iconEl.replaceChildren(uiIcon("streak"));
      }
    }
  }

  function updateStreakHubModalUI(data) {
    // 1. Hero
    const daysEl = document.getElementById("streakHubDays");
    const titleEl = document.getElementById("streakHubTitle");
    const descEl = document.getElementById("streakHubDesc");
    const emojiEl = document.getElementById("streakHeroEmoji");
    const haloEl = document.getElementById("streakFlameHalo");

    if (daysEl) daysEl.textContent = `${data.streak_days || 0}`;

    if (emojiEl) {
      if (data.flame_state === "frozen") {
        setSymbolLabel(emojiEl, "🧊");
        if (haloEl) haloEl.style.background = "radial-gradient(circle, rgba(56, 189, 248, 0.3) 0%, rgba(2, 132, 199, 0) 70%)";
      } else if (data.flame_state === "broken_repair") {
        setSymbolLabel(emojiEl, "💔");
        if (haloEl) haloEl.style.background = "radial-gradient(circle, rgba(239, 68, 68, 0.3) 0%, rgba(185, 28, 28, 0) 70%)";
      } else {
        emojiEl.replaceChildren(uiIcon("streak"));
        if (haloEl) haloEl.style.background = "radial-gradient(circle, rgba(249, 115, 22, 0.3) 0%, rgba(239, 68, 68, 0) 70%)";
      }
    }

    if (titleEl && descEl) {
      if (data.is_ignited_today) {
        titleEl.textContent = `Серия ${data.streak_days} дн. в огне!`;
        setSymbolLabel(descEl, "Огонёк зажжён на сегодня! Заходи завтра за новой стипендией 🔥");
      } else if (data.flame_state === "frozen") {
        titleEl.textContent = `Серия ${data.streak_days} дн. заморожена`;
        descEl.textContent = "«Справка от врача» спасла твою серию. Сделай 5 свайпов сегодня, чтобы возобновить огонь!";
      } else if (data.streak_repair_available) {
        titleEl.textContent = `Серия ${data.streak_days} дн. прервалась`;
        setSymbolLabel(descEl, "Отработай пропуск за 25 🎓, пока действует 48-часовое окно спасения!");
      } else {
        titleEl.textContent = `Серия: ${data.streak_days || 0} дней`;
        descEl.textContent = "Делай по 5 свайпов в день или выполняй дейлики, чтобы не дать пламени угаснуть!";
      }
    }

    // 2. Repair Banner
    const repairBanner = document.getElementById("streakRepairBanner");
    const repairHoursText = document.getElementById("streakRepairHoursText");
    if (repairBanner) {
      if (data.streak_repair_available) {
        repairBanner.style.display = "flex";
        if (repairHoursText) {
          repairHoursText.textContent = `Осталось ${data.streak_repair_hours_left || 48} ч. на отработку пропуска`;
        }
      } else {
        repairBanner.style.display = "none";
      }
    }

    // 3. Today Progress Tracker
    const swipesProgEl = document.getElementById("streakHubSwipesProgress");
    const swipesBarEl = document.getElementById("streakHubSwipesBar");
    const goalHintEl = document.getElementById("streakHubGoalHint");

    const currentSwipes = data.today_swipes || 0;
    const targetSwipes = data.today_target || 5;
    const percent = Math.min(100, Math.round((currentSwipes / targetSwipes) * 100));

    if (swipesProgEl) swipesProgEl.textContent = `${currentSwipes} / ${targetSwipes} свайпов`;
    if (swipesBarEl) swipesBarEl.style.width = `${percent}%`;

    if (goalHintEl) {
      if (data.is_ignited_today) {
        setSymbolLabel(goalHintEl, "✅ Норма закрыта! Огонь горит, стипендия начислена.");
      } else {
        const remaining = Math.max(1, targetSwipes - currentSwipes);
        goalHintEl.textContent = `Сделай ещё ${remaining} ${remaining === 1 ? "свайп" : (remaining < 5 ? "свайпа" : "свайпов")}, чтобы зажечь огонёк!`;
      }
    }

    // 4. 7-Day Calendar
    const calGrid = document.getElementById("streakWeekCalendar");
    if (calGrid && data.week_calendar) {
      calGrid.innerHTML = data.week_calendar.map((day) => {
        let iconChar = "·";
        if (day.status === "completed") iconChar = "🔥";
        else if (day.status === "frozen") iconChar = "🧊";
        else if (day.status === "missed") iconChar = "✕";
        else if (day.status === "pending") iconChar = "⚪";

        const todayCls = day.is_today ? "is-today" : "";
        const statusCls = `status-${day.status}`;

        return `
          <div class="streak-cal-day ${todayCls} ${statusCls}">
            <span class="streak-cal-name">${day.day_name}</span>
            <div class="streak-cal-icon">${symbolHTML(iconChar)}</div>
            <span class="streak-cal-date">${day.date_str}</span>
          </div>
        `;
      }).join("");
    }

    // 5. Freeze Protection Slots
    const freezeSlotsEl = document.getElementById("streakFreezeSlots");
    const buyFreezeBtn = document.getElementById("btnBuyStreakFreeze");
    const freezeCount = data.freeze_count || 0;

    if (freezeSlotsEl) {
      freezeSlotsEl.innerHTML = `
        <div class="freeze-slot-pill ${freezeCount >= 1 ? "active" : "empty"}">
          <span>${symbolHTML(freezeCount >= 1 ? "🩺" : "⚪")}</span>
          <span>Справка 1: <b>${freezeCount >= 1 ? "Активна" : "Пусто"}</b></span>
        </div>
        <div class="freeze-slot-pill ${freezeCount >= 2 ? "active" : "empty"}">
          <span>${symbolHTML(freezeCount >= 2 ? "🩺" : "⚪")}</span>
          <span>Справка 2: <b>${freezeCount >= 2 ? "Активна" : "Пусто"}</b></span>
        </div>
      `;
    }

    if (buyFreezeBtn) {
      if (freezeCount >= 2) {
        buyFreezeBtn.disabled = true;
        setSymbolLabel(buyFreezeBtn, "Максимум справок (2/2) 🩺");
      } else {
        buyFreezeBtn.disabled = false;
        setSymbolLabel(buyFreezeBtn, "+ Пополнить справку (15 🎓)");
      }
    }

    // 6. Streak Society Milestones
    const milestonesEl = document.getElementById("streakMilestonesList");
    if (milestonesEl && data.milestones) {
      milestonesEl.innerHTML = data.milestones.map((m) => {
        let actionHtml = "";
        if (m.status === "claimable") {
          actionHtml = `<button type="button" class="btn-claim-milestone" data-milestone="${m.day}">Забрать</button>`;
        } else if (m.status === "claimed") {
          actionHtml = `<span class="milestone-status-badge claimed">Получено ${uiIcon("ok").outerHTML}</span>`;
        } else {
          actionHtml = `<span class="milestone-status-badge locked">${uiIcon("lock").outerHTML} ${m.day} дн.</span>`;
        }

        return `
          <div class="streak-milestone-card ${m.status}">
            <div class="streak-milestone-left">
              <span class="streak-milestone-icon">${symbolHTML(m.icon)}</span>
              <div class="streak-milestone-info">
                <div class="streak-milestone-title">${m.title} (${m.day} дн.)</div>
                <div class="streak-milestone-reward">${m.reward_text}</div>
              </div>
            </div>
            ${actionHtml}
          </div>
        `;
      }).join("");

      milestonesEl.querySelectorAll(".btn-claim-milestone").forEach((b) => {
        b.addEventListener("click", () => {
          const day = parseInt(b.dataset.milestone, 10);
          if (day) claimStreakMilestone(day);
        });
      });
    }
  }

  async function loadStreakHubData(openModal = false) {
    try {
      const res = await apiFetch("/api/webapp/streak/status");
      if (res && res.status === "success") {
        streakState = { ...streakState, ...res };
        updateHeaderStreakButton(res);
        if (openModal) {
          updateStreakHubModalUI(res);
          const modal = document.getElementById("streakHubModal");
          if (modal) {
            modal.style.display = "flex";
            modal.classList.add("active");
            triggerHaptic("selection");
          }
        }
      }
    } catch (e) {
      console.warn("[Streak] Failed to load streak status:", e);
    }
  }

  function openStreakHub() {
    loadStreakHubData(true);
  }

  function closeStreakHub() {
    const modal = document.getElementById("streakHubModal");
    if (!modal) return;
    modal.classList.remove("active");
    modal.style.display = "none";
  }

  function handleStreakEvent(event) {
    if (!event) return;

    streakState.streak_days = event.streak_days;
    streakState.today_swipes = event.today_swipes;
    if (event.already_ignited) {
      streakState.is_ignited_today = true;
      streakState.flame_state = "ignited";
    }

    updateHeaderStreakButton(streakState);

    if (event.newly_ignited) {
      showStreakCelebration(event.streak_days, event.reward_credits);
      if (event.reward_credits && state.currentUser) {
        state.currentUser.credits_balance = (state.currentUser.credits_balance || 0) + event.reward_credits;
        const credBadges = document.querySelectorAll("#headerCreditsBadge, #shopBalanceCredits");
        credBadges.forEach((b) => {
          b.textContent = `${state.currentUser.credits_balance}`;
        });
      }
    }
  }

  function showStreakCelebration(days, rewardCredits) {
    const overlay = document.getElementById("streakIgniteOverlay");
    if (!overlay) return;

    const countEl = document.getElementById("streakIgniteCount");
    const rewardEl = document.getElementById("streakIgniteReward");

    if (countEl) setSymbolLabel(countEl, `${days} ${days === 1 ? "день" : (days < 5 ? "дня" : "дней")} подряд 🔥`);
    if (rewardEl) setSymbolLabel(rewardEl, `+${rewardCredits || 10} 🎓 Стипендия зачислена`);

    overlay.style.display = "flex";
    overlay.classList.add("active");
    triggerHaptic("heavy");

    try {
      if (typeof confetti === "function") {
        confetti({
          particleCount: 50,
          spread: 70,
          origin: { y: 0.6 },
          colors: ["#F97316", "#EF4444", "#FBBF24"],
        });
      }
    } catch (e) {}

    if (streakCelebrationTimer) clearTimeout(streakCelebrationTimer);
    streakCelebrationTimer = setTimeout(() => {
      closeStreakCelebration();
    }, 3500);
  }

  function closeStreakCelebration() {
    if (streakCelebrationTimer) {
      clearTimeout(streakCelebrationTimer);
      streakCelebrationTimer = null;
    }
    const overlay = document.getElementById("streakIgniteOverlay");
    if (overlay) {
      overlay.classList.remove("active");
      overlay.style.display = "none";
    }
  }

  async function repairStreak() {
    const btn = document.getElementById("btnRepairStreak");
    if (btn) btn.disabled = true;

    try {
      const res = await apiFetch("/api/webapp/streak/repair", { method: "POST" });
      if (res && res.status === "success") {
        showAppToast(res.message || "🔥 Серия восстановлена!");
        triggerHaptic("success");
        await loadStreakHubData(true);
      } else {
        showAppToast(res?.message || res?.detail || "Ошибка восстановления серии");
        triggerHaptic("error");
      }
    } catch (e) {
      showAppToast("Ошибка сети при восстановлении");
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function buyStreakFreeze() {
    const btn = document.getElementById("btnBuyStreakFreeze");
    if (btn) btn.disabled = true;

    try {
      const res = await apiFetch("/api/webapp/streak/freeze/buy", { method: "POST" });
      if (res && res.status === "success") {
        showAppToast(res.message || "🩺 «Справка от врача» добавлена в слот защиты!");
        triggerHaptic("success");
        await loadStreakHubData(true);
      } else {
        showAppToast(res?.message || res?.detail || "Не удалось купить справку");
        triggerHaptic("error");
      }
    } catch (e) {
      showAppToast("Ошибка сети при покупке");
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function claimStreakMilestone(day) {
    try {
      const res = await apiFetch("/api/webapp/streak/milestone/claim", {
        method: "POST",
        body: JSON.stringify({ milestone_day: day }),
      });
      if (res && res.status === "success") {
        showAppToast(res.message || "🎉 Награда за веху получена!");
        triggerHaptic("success");
        try {
          if (typeof confetti === "function") {
            confetti({
              particleCount: 60,
              spread: 80,
              origin: { y: 0.6 },
            });
          }
        } catch (e) {}
        await loadStreakHubData(true);
      } else {
        showAppToast(res?.message || res?.detail || "Ошибка получения награды");
        triggerHaptic("error");
      }
    } catch (e) {
      showAppToast("Ошибка соединения");
    }
  }

  function shareStreak() {
    const days = streakState.streak_days || 0;
    const text = `🔥 Мой стрик активности в StudMatch уже ${days} дней подряд! Присоединяйся и находи крутых друзей в вузе:`;
    const appUrl = window.location.origin;
    const shareUrl = `https://t.me/share/url?url=${encodeURIComponent(appUrl)}&text=${encodeURIComponent(text)}`;

    if (window.Telegram?.WebApp?.openTelegramLink) {
      window.Telegram.WebApp.openTelegramLink(shareUrl);
    } else {
      window.open(shareUrl, "_blank");
    }
  }

  function setupStreakListeners() {
    document.getElementById("headerStreakBtn")?.addEventListener("click", openStreakHub);
    document.getElementById("closeStreakHubBtn")?.addEventListener("click", closeStreakHub);

    const hubModal = document.getElementById("streakHubModal");
    hubModal?.addEventListener("click", (e) => {
      if (e.target === hubModal) closeStreakHub();
    });

    document.getElementById("btnRepairStreak")?.addEventListener("click", repairStreak);
    document.getElementById("btnBuyStreakFreeze")?.addEventListener("click", buyStreakFreeze);
    document.getElementById("btnShareStreak")?.addEventListener("click", shareStreak);
    document.getElementById("closeStreakIgniteBtn")?.addEventListener("click", closeStreakCelebration);

    const igniteOverlay = document.getElementById("streakIgniteOverlay");
    igniteOverlay?.addEventListener("click", (e) => {
      if (e.target === igniteOverlay) closeStreakCelebration();
    });
  }

  // ============================================================================
  // M4: Student Career Vacancies, HR Mode & Deep Links Controller
  // ============================================================================
  const VAC_DIRECTION_LABELS = {
    it: "IT & Код",
    design: "Дизайн & UX",
    marketing: "Маркетинг",
    management: "Менеджмент",
    data: "Data & AI",
    finance: "Финансы",
    law: "Право",
    other: "Другое",
  };

  const VAC_FORMAT_LABELS = {
    remote: "🟢 Удалённо",
    office: "🏢 Офис",
    hybrid: "🟡 Гибрид",
  };

  const VAC_EMPLOYMENT_LABELS = {
    internship: "🎓 Стажировка",
    part_time: "⏱ Парт-тайм",
    full_time: "💼 Полный день",
    project: "🚀 Проект",
  };

  const HR_STATUS_LABELS = {
    active: "Активна",
    pending_review: "На модерации",
    paused: "На паузе",
    closed: "Закрыта",
    rejected: "Отклонена",
    draft: "Черновик",
  };

  function formatVacancySalary(vac) {
    if (!vac) return "По договорённости";
    if (vac.is_paid === false) return "Неоплачиваемая";
    const rawMin = vac.salary_min != null && vac.salary_min !== "" ? Number(vac.salary_min) : NaN;
    const rawMax = vac.salary_max != null && vac.salary_max !== "" ? Number(vac.salary_max) : NaN;
    const sMin = Number.isFinite(rawMin) && rawMin > 0 ? Math.round(rawMin) : null;
    const sMax = Number.isFinite(rawMax) && rawMax > 0 ? Math.round(rawMax) : null;
    if (sMin && sMax) {
      return `${sMin.toLocaleString("ru-RU")} – ${sMax.toLocaleString("ru-RU")} ₽`;
    }
    if (sMin) return `от ${sMin.toLocaleString("ru-RU")} ₽`;
    if (sMax) return `до ${sMax.toLocaleString("ru-RU")} ₽`;
    if (vac.salary_comment) return String(vac.salary_comment);
    return "З/п по договорённости";
  }

  function updateVacancyQuotaUI(quota) {
    vacancyState.quota = quota || null;
    const badge = document.getElementById("vacancyQuotaBadge");
    if (!badge) return;
    if (!quota) {
      badge.textContent = "Отклики: —";
      badge.classList.remove("premium", "exhausted");
      return;
    }
    if (quota.unlimited) {
      badge.textContent = "∞ Premium";
      badge.classList.add("premium");
      badge.classList.remove("exhausted");
    } else {
      const rem = quota.remaining !== undefined ? quota.remaining : 0;
      const lim = quota.limit !== undefined ? quota.limit : 0;
      badge.textContent = `Отклики: ${rem}/${lim}`;
      badge.classList.remove("premium");
      badge.classList.toggle("exhausted", rem <= 0);
    }
  }

  function updateCareerIncompleteBanner(isComplete) {
    const banner = document.getElementById("careerIncompleteBanner");
    if (!banner) return;
    banner.style.display = isComplete ? "none" : "flex";
  }

  async function loadVacanciesFeed(prioritizeVacancyId = null) {
    const deck = document.getElementById("vacancyCardDeck");
    const emptyEl = document.getElementById("vacancyDeckEmpty");
    if (!deck) return;

    const reqSeq = ++vacancyState.requestSeq;
    vacancyState.isLoading = true;
    if (emptyEl) emptyEl.style.display = "none";
    uxState(deck, deck.querySelector('.swipe-card') ? 'refreshing' : 'loading', 'Подбираем вакансии…');
    try {
      const params = new URLSearchParams();
      params.set("limit", "20");
      if (vacancyState.filters.direction) params.set("direction", vacancyState.filters.direction);
      if (vacancyState.filters.work_format) params.set("work_format", vacancyState.filters.work_format);
      if (vacancyState.filters.employment_type) params.set("employment_type", vacancyState.filters.employment_type);
      if (vacancyState.filters.only_paid) params.set("only_paid", "true");
      if (vacancyState.filters.q && vacancyState.filters.q.trim()) params.set("q", vacancyState.filters.q.trim());

      const res = await apiFetch(`/api/webapp/vacancies/feed?${params.toString()}`);
      if (reqSeq !== vacancyState.requestSeq) return;
      checkFeed(res, 'items', 'Не удалось загрузить вакансии');
      uxState(deck, 'ready');
      let items = res.items;
      if (prioritizeVacancyId) {
        const idx = items.findIndex((v) => String(v.id) === String(prioritizeVacancyId));
        if (idx >= 0) {
          const [targetVac] = items.splice(idx, 1);
          items.unshift(targetVac);
        } else {
          showAppToast("Вакансия уже просмотрена или недоступна");
        }
      }

      vacancyState.feed = items;
      vacancyState.currentIndex = 0;
      vacancyState.swipedIds.clear();
      vacancyState.isSwiping = false;

      if (res.career_is_complete !== undefined) {
        vacancyState.careerIsComplete = Boolean(res.career_is_complete);
        if (state.currentUser) state.currentUser.career_is_complete = vacancyState.careerIsComplete;
      }
      updateCareerIncompleteBanner(
        res.career_is_complete !== undefined
          ? Boolean(res.career_is_complete)
          : Boolean(state.currentUser?.career_is_complete)
      );
      if (res.quota) {
        updateVacancyQuotaUI(res.quota);
      }

      renderVacancyCardStack();
    } catch (err) {
      if (reqSeq !== vacancyState.requestSeq) return;
      console.error("[Vacancies] Feed load error:", err);
      feedError(deck, err, 'Не удалось загрузить вакансии', () => loadVacanciesFeed(prioritizeVacancyId));
    } finally {
      if (reqSeq === vacancyState.requestSeq) vacancyState.isLoading = false;
    }
  }

  function renderVacancyCardStack() {
    const deck = document.getElementById("vacancyCardDeck");
    const emptyEl = document.getElementById("vacancyDeckEmpty");
    if (!deck) return;

    if (vacancyDragAbortController) {
      try { vacancyDragAbortController.abort(); } catch (e) {}
      vacancyDragAbortController = null;
    }

    deck.innerHTML = "";
    const remaining = vacancyState.feed.slice(vacancyState.currentIndex);
    if (remaining.length === 0) {
      if (!emptyEl) return;
      const filtered = Object.values(vacancyState.filters).some(v => typeof v === 'string' ? v.trim() : v);
      const incomplete = state.currentUser?.career_is_complete === false;
      emptyEl.querySelector('h2').textContent = filtered ? 'По вашим фильтрам вакансий нет'
        : vacancyState.currentIndex ? 'Новые вакансии закончились' : 'Пока нет подходящих вакансий';
      emptyEl.querySelector('p').textContent = filtered ? 'Уберите ограничения, чтобы увидеть больше предложений.'
        : incomplete ? 'Укажите навыки и карьерные цели или познакомьтесь со студентами вашей сферы.'
        : 'Пока нет новых предложений, можно найти профессиональные контакты.';
      document.getElementById('vacResetFiltersBtn').hidden = !filtered;
      document.getElementById('vacProfileBtn').hidden = filtered || !incomplete;
      const network = document.getElementById('vacNetworkBtn');
      network.className = filtered || incomplete ? 'btn-secondary' : 'btn-primary';
      emptyEl.style.display = 'flex';
      return;
    }
    if (emptyEl) emptyEl.style.display = "none";

    const visibleCards = remaining.slice(0, preferences.saver ? 1 : 3).reverse();
    visibleCards.forEach((vac, idx) => {
      const isTop = idx === visibleCards.length - 1;
      const cardEl = createVacancyCardElement(vac, isTop);
      deck.appendChild(cardEl);
      if (isTop) {
        initVacancyCardDrag(cardEl, vac);
      }
    });
  }

  function createVacancyCardElement(vac, isTop) {
    const card = document.createElement("div");
    card.className = "swipe-card vacancy-swipe-card";
    card.dataset.vacancyId = String(vac.id);

    const logoUrl = safeUrl(vac.company_logo_url) || "/static/webapp/icons/career.svg";
    const salaryText = formatVacancySalary(vac);
    const matchingSet = new Set((vac.matching_skills || []).map((s) => String(s).toLowerCase()));
    const skills = Array.isArray(vac.required_skills) ? vac.required_skills : [];

    const inviteHtml = vac.has_hr_invite
      ? `
        <div class="vac-invite-banner">
          <div class="vac-invite-badge">${uiIcon("loveletter").outerHTML} Приглашение от HR</div>
          ${vac.hr_invite_comment ? `<div class="vac-invite-quote">«${escapeHtml(vac.hr_invite_comment)}»</div>` : ""}
        </div>
      `
      : "";

    const minY = vac.target_min_year != null && vac.target_min_year !== "" && Number.isFinite(Number(vac.target_min_year))
      ? Number(vac.target_min_year)
      : null;
    const maxY = vac.target_max_year != null && vac.target_max_year !== "" && Number.isFinite(Number(vac.target_max_year))
      ? Number(vac.target_max_year)
      : null;
    const yearText = (minY || maxY)
      ? `🎓 ${minY || 1}–${maxY || 6} курс`
      : "";
    const matchScoreNum = vac.match_score != null && vac.match_score !== "" ? Number(vac.match_score) : NaN;
    const matchScoreText = Number.isFinite(matchScoreNum) && matchScoreNum > 0
      ? escapeHtml(String(Math.round(matchScoreNum)))
      : "";

    card.innerHTML = `
      <div class="stamp like-stamp" style="border-color:#3B82F6;color:#60A5FA;">ОТКЛИК</div>
      <div class="stamp nope-stamp">ПРОПУСК</div>

      <div class="vacancy-card-scroll">
        ${inviteHtml}
        <div class="vacancy-card-header">
          <img src="${escapeHtml(logoUrl)}" class="vacancy-company-logo" alt="${escapeHtml(vac.company_name || "Компания")}" onerror="this.onerror=null;this.src='/static/webapp/icons/career.svg';" />
          <div class="vacancy-company-meta">
            <div class="vacancy-company-name">${escapeHtml(vac.company_name || "Компания")}</div>
            <div style="font-size:11.5px;color:#94A3B8;">${symbolHTML(VAC_DIRECTION_LABELS[vac.direction] || vac.direction || "Вакансия")}</div>
          </div>
          ${matchScoreText ? `<span class="vacancy-match-pill">${uiIcon("bolt").outerHTML} ${matchScoreText}%</span>` : ""}
        </div>

        <h3 class="vacancy-card-title">${escapeHtml(vac.title || "Вакансия")}</h3>

        <div class="vacancy-salary-pill">${uiIcon("credits").outerHTML} ${escapeHtml(salaryText)}</div>

        <div class="vacancy-meta-chips">
          ${vac.work_format ? `<span class="vacancy-meta-chip">${symbolHTML(VAC_FORMAT_LABELS[vac.work_format] || vac.work_format)}</span>` : ""}
          ${vac.employment_type ? `<span class="vacancy-meta-chip">${symbolHTML(VAC_EMPLOYMENT_LABELS[vac.employment_type] || vac.employment_type)}</span>` : ""}
          ${vac.city ? `<span class="vacancy-meta-chip">${uiIcon("location").outerHTML} ${escapeHtml(vac.city)}</span>` : ""}
          ${yearText ? `<span class="vacancy-meta-chip">${symbolHTML(yearText)}</span>` : ""}
        </div>

        ${vac.short_pitch ? `<p class="vacancy-pitch-text">${escapeHtml(vac.short_pitch)}</p>` : ""}

        ${skills.length > 0 ? `
          <div class="vacancy-skills-wrap">
            ${skills.slice(0, 6).map((s) => {
              const isMatch = matchingSet.has(String(s).toLowerCase());
              return `<span class="vacancy-skill-chip ${isMatch ? "skill-match" : ""}">#${escapeHtml(s)}</span>`;
            }).join("")}
          </div>
        ` : ""}
      </div>

      <div class="vacancy-card-actions">
        <button type="button" class="vac-action-btn skip" data-vac-action="skip" title="Пропустить [←]">${uiIcon("close").outerHTML}</button>
        <button type="button" class="vac-action-btn info" data-vac-action="details" title="Подробнее">ℹ️</button>
        <button type="button" class="vac-action-btn note" data-vac-action="note" title="Откликнуться с письмом [↑]">${uiIcon("mail").outerHTML} Письмо</button>
        <button type="button" class="vac-action-btn like" data-vac-action="like" title="Откликнуться [→]">${uiIcon("career").outerHTML} Отклик</button>
        <button type="button" class="vac-action-btn report" data-vac-action="report" title="Пожаловаться">${uiIcon("flag").outerHTML}</button>
      </div>
    `;

    card.querySelectorAll("[data-vac-action]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const act = btn.getAttribute("data-vac-action");
        if (act === "details") {
          openVacancyDetailsModal(vac);
        } else if (act === "report") {
          openVacancyReportModal(vac);
        } else if (act === "note") {
          openCoverNoteModal("student", vac, card);
        } else if (act === "skip" || act === "like") {
          triggerVacancyCardAction(vac, act, null, card);
        }
      });
    });

    return card;
  }

  function initVacancyCardDrag(card, vac) {
    let startX = 0;
    let startY = 0;
    let currentX = 0;
    let currentY = 0;
    let isDragging = false;

    const likeStamp = card.querySelector(".like-stamp");
    const nopeStamp = card.querySelector(".nope-stamp");

    function onStart(e) {
      if (vacancyState.isLoading || vacancyState.isSwiping) return;
      if (e.target && e.target.closest("button")) return;
      isDragging = true;
      startX = e.touches ? e.touches[0].clientX : e.clientX;
      startY = e.touches ? e.touches[0].clientY : e.clientY;
      card.style.transition = "none";
    }

    function onMove(e) {
      if (!isDragging) return;
      const clientX = e.touches ? e.touches[0].clientX : e.clientX;
      const clientY = e.touches ? e.touches[0].clientY : e.clientY;
      currentX = clientX - startX;
      currentY = clientY - startY;
      if (Math.abs(currentX) < 10 && Math.abs(currentY) > 15) return;
      const rotate = Math.max(-14, Math.min(14, currentX * 0.065));
      card.style.transform = `translate(${currentX}px, ${currentY * 0.4}px) rotate(${rotate}deg)`;
      if (currentX > 35) {
        if (likeStamp) likeStamp.style.opacity = Math.min(1, (currentX - 35) / 80);
        if (nopeStamp) nopeStamp.style.opacity = 0;
      } else if (currentX < -35) {
        if (nopeStamp) nopeStamp.style.opacity = Math.min(1, (-currentX - 35) / 80);
        if (likeStamp) likeStamp.style.opacity = 0;
      } else {
        if (likeStamp) likeStamp.style.opacity = 0;
        if (nopeStamp) nopeStamp.style.opacity = 0;
      }
    }

    function onEnd() {
      if (!isDragging) return;
      isDragging = false;
      const thresholdX = Math.round(Math.min(105, Math.max(75, window.innerWidth * 0.22)));
      if (currentX > thresholdX) {
        triggerVacancyCardAction(vac, "like", null, card);
      } else if (currentX < -thresholdX) {
        triggerVacancyCardAction(vac, "skip", null, card);
      } else {
        card.style.transition = "transform 0.26s cubic-bezier(0.16, 1, 0.3, 1)";
        card.style.transform = "translate(0, 0) rotate(0deg)";
        if (likeStamp) likeStamp.style.opacity = 0;
        if (nopeStamp) nopeStamp.style.opacity = 0;
      }
    }

    if (vacancyDragAbortController) {
      try { vacancyDragAbortController.abort(); } catch (e) {}
    }
    vacancyDragAbortController = new AbortController();
    const sig = vacancyDragAbortController.signal;

    card.addEventListener("touchstart", onStart, { passive: true, signal: sig });
    window.addEventListener("touchmove", onMove, { passive: true, signal: sig });
    window.addEventListener("touchend", onEnd, { signal: sig });
    card.addEventListener("mousedown", onStart, { signal: sig });
    window.addEventListener("mousemove", onMove, { signal: sig });
    window.addEventListener("mouseup", onEnd, { signal: sig });
  }

  async function triggerVacancyCardAction(vac, action, comment = null, cardEl = null) {
    const vacKey = vac && vac.id != null ? String(vac.id) : "";
    if (vacancyState.isLoading || vacancyState.isSwiping || !vac || !vacKey || vacancyState.swipedIds.has(vacKey)) return;
    const currentTop = vacancyState.feed[vacancyState.currentIndex];
    if (!currentTop || String(currentTop.id) !== vacKey) return;

    vacancyState.isSwiping = true;
    triggerHaptic("medium");
    let removalScheduled = false;

    const deck = document.getElementById("vacancyCardDeck");
    const activeCard = cardEl || deck?.querySelector(`.swipe-card[data-vacancy-id="${CSS.escape(vacKey)}"]`);
    const exitX = action === "like" ? Math.max(520, window.innerWidth + 100) : -Math.max(520, window.innerWidth + 100);

    try {
      const res = await apiFetch("/api/webapp/vacancies/swipe", {
        method: "POST",
        body: JSON.stringify({
          vacancy_id: vac.id,
          action: action,
          comment: comment || null,
        }),
      });

      if (res?.code === "QUOTA_EXCEEDED") {
        if (activeCard) {
          activeCard.style.transition = "transform 0.25s ease";
          activeCard.style.transform = "translate(0, 0) rotate(0deg)";
        }
        if (res.quota) updateVacancyQuotaUI(res.quota);
        showQuotaExceededPrompt("student", res.detail);
        return;
      }

      if (!res || res._httpOk === false || res.status === "error") {
        if (res?.code === "ALREADY_SWIPED") {
          // Advance past already swiped item
        } else {
          if (activeCard) {
            activeCard.style.transition = "transform 0.25s ease";
            activeCard.style.transform = "translate(0, 0) rotate(0deg)";
          }
          showAppToast(feedMessage(res, "Не удалось выполнить действие"));
          return;
        }
      }

      if (res?.quota) {
        updateVacancyQuotaUI(res.quota);
      }

      vacancyState.swipedIds.add(vacKey);

      if (activeCard) {
        activeCard.style.transition = "transform 0.3s cubic-bezier(0.16, 1, 0.3, 1), opacity 0.25s ease";
        activeCard.style.transform = `translate(${exitX}px, 0) rotate(${exitX * 0.06}deg)`;
        activeCard.style.opacity = "0";
      }

      const expectedFeed = vacancyState.feed;
      removalScheduled = true;
      setTimeout(() => {
        try {
          if (activeCard) activeCard.remove();
          if (vacancyState.feed === expectedFeed) {
            const idx = vacancyState.feed.findIndex((item) => String(item.id) === vacKey);
            if (idx === vacancyState.currentIndex) {
              vacancyState.currentIndex++;
            } else if (idx > vacancyState.currentIndex) {
              vacancyState.feed.splice(idx, 1);
            }
            renderVacancyCardStack();
          }
        } finally {
          vacancyState.isSwiping = false;
        }
      }, 240);

      if (res?.is_match && res?.match_id) {
        showVacancyMatchModal({
          matchId: res.match_id,
          role: "candidate",
          partnerName: vac.company_name || "Компания",
          vacancyTitle: vac.title || "Вакансия",
          partnerAvatar: safeUrl(vac.company_logo_url) || "/static/webapp/icons/career.svg",
        });
      }
    } catch (err) {
      console.error("[Vacancies] Swipe error:", err);
      if (activeCard) {
        activeCard.style.transition = "transform 0.25s ease";
        activeCard.style.transform = "translate(0, 0) rotate(0deg)";
      }
      showAppToast("Ошибка соединения");
    } finally {
      if (!removalScheduled) {
        vacancyState.isSwiping = false;
      }
    }
  }

  function showQuotaExceededPrompt(side, serverDetail) {
    triggerHaptic("warning");
    if (side === "student") {
      showSpendConfirmModal({
        icon: "💎",
        title: "Дневной лимит откликов исчерпан",
        desc: serverDetail || "На бесплатном тарифе лимит откликов на сегодня исчерпан. Оформите StudMatch Premium для безлимитных откликов!",
        cost: 0,
        costLabel: "Premium",
        curBalanceLabel: "Лимит 0",
        remainingLabel: "∞ с Premium",
        submitText: "💎 Открыть магазин Premium",
        onConfirm: () => {
          if (typeof openShopModal === "function") {
            openShopModal("catalog");
          }
        },
      });
    } else {
      showAppToast(serverDetail || "Дневной лимит лайков HR исчерпан. Нажмите ⚡+ чтобы запросить расширение квоты!");
    }
  }

  function openVacancyDetailsModal(vac) {
    if (!vac) return;
    vacancyState.selectedForModal = vac;
    const modal = document.getElementById("vacancyDetailsModal");
    const body = document.getElementById("vacancyDetailsBody");
    if (!modal || !body) return;

    const logoUrl = safeUrl(vac.company_logo_url) || "/static/webapp/icons/career.svg";
    const companySite = safeUrl(vac.company_website, false);
    const matchingSet = new Set((vac.matching_skills || []).map((s) => String(s).toLowerCase()));
    const skills = Array.isArray(vac.required_skills) ? vac.required_skills : [];

    body.innerHTML = `
      <div class="vac-detail-hero">
        <img src="${escapeHtml(logoUrl)}" class="vac-detail-logo" alt="${escapeHtml(vac.company_name || "Компания")}" onerror="this.onerror=null;this.src='/static/webapp/icons/career.svg';" />
        <div style="min-width:0;flex:1;">
          <h3 style="margin:0;font-size:18px;font-weight:800;color:var(--text-main);">${escapeHtml(vac.title || "Вакансия")}</h3>
          <div style="font-size:13px;font-weight:700;color:#2563EB;margin-top:2px;">${escapeHtml(vac.company_name || "Компания")}</div>
          ${vac.responsible_recruiter_name ? `<div style="font-size:12px;color:var(--text-muted);">Рекрутер: ${escapeHtml(vac.responsible_recruiter_name)}</div>` : ""}
        </div>
      </div>

      ${vac.has_hr_invite ? `
        <div class="vac-invite-banner" style="background:rgba(16,185,129,0.1);border-color:rgba(16,185,129,0.35);margin-bottom:10px;">
          <div class="vac-invite-badge" style="color:#059669;">${uiIcon("loveletter").outerHTML} Приглашение от HR</div>
          ${vac.hr_invite_comment ? `<div style="font-size:13px;color:var(--text-main);">«${escapeHtml(vac.hr_invite_comment)}»</div>` : ""}
        </div>
      ` : ""}

      <div class="vacancy-meta-chips" style="margin-bottom:10px;">
        <span class="vacancy-skill-chip skill-match" style="background:rgba(16,185,129,0.14);color:#059669;border-color:rgba(16,185,129,0.3);">${uiIcon("credits").outerHTML} ${escapeHtml(formatVacancySalary(vac))}</span>
        ${vac.work_format ? `<span class="vacancy-skill-chip" style="color:var(--text-main);">${symbolHTML(VAC_FORMAT_LABELS[vac.work_format] || vac.work_format)}</span>` : ""}
        ${vac.employment_type ? `<span class="vacancy-skill-chip" style="color:var(--text-main);">${symbolHTML(VAC_EMPLOYMENT_LABELS[vac.employment_type] || vac.employment_type)}</span>` : ""}
        ${vac.city ? `<span class="vacancy-skill-chip" style="color:var(--text-main);">${uiIcon("location").outerHTML} ${escapeHtml(vac.city)}</span>` : ""}
      </div>

      ${vac.short_pitch ? `
        <div class="vac-detail-section">
          <h4>Коротко о роли</h4>
          <div class="vac-detail-desc">${escapeHtml(vac.short_pitch)}</div>
        </div>
      ` : ""}

      ${vac.description ? `
        <div class="vac-detail-section">
          <h4>Описание</h4>
          <div class="vac-detail-desc">${escapeHtml(vac.description)}</div>
        </div>
      ` : ""}

      ${skills.length > 0 ? `
        <div class="vac-detail-section">
          <h4>Навыки</h4>
          <div class="vacancy-skills-wrap">
            ${skills.map((s) => {
              const isMatch = matchingSet.has(String(s).toLowerCase());
              return `<span class="vacancy-skill-chip ${isMatch ? "skill-match" : ""}" style="${isMatch ? "background:rgba(37,99,235,0.14);color:#1D4ED8;" : "color:var(--text-main);"}">#${escapeHtml(s)}</span>`;
            }).join("")}
          </div>
        </div>
      ` : ""}

      ${(vac.company_description || companySite) ? `
        <div class="vac-detail-section">
          <h4>О компании</h4>
          ${vac.company_description ? `<div class="vac-detail-desc">${escapeHtml(vac.company_description)}</div>` : ""}
          ${companySite ? `<a href="${escapeHtml(companySite)}" target="_blank" rel="noopener noreferrer" class="sheet-link-btn" style="margin-top:8px;">${uiIcon("globe").outerHTML} Сайт компании</a>` : ""}
        </div>
      ` : ""}

      <div style="display:flex;gap:8px;margin-top:18px;padding-top:12px;border-top:1px solid var(--border-light);">
        <button type="button" class="btn-secondary" id="vacDetailSkipBtn" style="flex:0 0 auto;padding:10px 14px;">${uiIcon("close").outerHTML}</button>
        <button type="button" class="btn-secondary" id="vacDetailNoteBtn" style="flex:1;">${uiIcon("mail").outerHTML} С письмом</button>
        <button type="button" class="btn-primary" id="vacDetailLikeBtn" style="flex:1;background:linear-gradient(135deg,#2563EB,#1D4ED8);">${uiIcon("career").outerHTML} Отклик</button>
      </div>
      <button type="button" class="sheet-report-btn" id="vacDetailReportBtn">${uiIcon("flag").outerHTML} Пожаловаться на вакансию</button>
    `;

    const closeSheet = () => {
      modal.classList.remove("active");
      modal.style.display = "none";
    };
    document.getElementById("vacDetailSkipBtn")?.addEventListener("click", () => {
      closeSheet();
      triggerVacancyCardAction(vac, "skip");
    });
    document.getElementById("vacDetailNoteBtn")?.addEventListener("click", () => {
      closeSheet();
      openCoverNoteModal("student", vac);
    });
    document.getElementById("vacDetailLikeBtn")?.addEventListener("click", () => {
      closeSheet();
      triggerVacancyCardAction(vac, "like");
    });
    document.getElementById("vacDetailReportBtn")?.addEventListener("click", () => {
      closeSheet();
      openVacancyReportModal(vac);
    });

    modal.style.display = "flex";
    modal.classList.add("active");
    triggerHaptic("light");
  }

  function openCoverNoteModal(mode, item, cardEl = null) {
    vacancyState.coverNoteContext = { mode, item, cardEl };
    const modal = document.getElementById("vacancyCoverNoteModal");
    const titleEl = document.getElementById("vacancyCoverNoteTitle");
    const subEl = document.getElementById("vacancyCoverNoteSub");
    const inputEl = document.getElementById("vacancyCoverNoteInput");
    const countEl = document.getElementById("vacancyCoverNoteCount");
    if (!modal || !inputEl) return;

    inputEl.value = "";
    if (countEl) countEl.textContent = "0";
    if (mode === "hr") {
      if (titleEl) setSymbolLabel(titleEl, "💌 Пригласить кандидата");
      if (subEl) subEl.textContent = `Добавьте короткое приглашение для ${item?.name || "кандидата"} (до 300 символов):`;
    } else {
      if (titleEl) setSymbolLabel(titleEl, "✉️ Отклик с письмом");
      if (subEl) subEl.textContent = `Расскажите компании ${item?.company_name || ""}, почему вам подходит «${item?.title || "вакансия"}» (до 300 символов):`;
    }
    modal.style.display = "flex";
    modal.classList.add("active");
    setTimeout(() => inputEl.focus(), 100);
  }

  function openVacancyReportModal(vac) {
    vacancyState.reportTargetVacancy = vac;
    const modal = document.getElementById("vacancyReportModal");
    const customInput = document.getElementById("vacancyReportCustomReason");
    if (customInput) customInput.value = "";
    if (modal) {
      modal.style.display = "flex";
      modal.classList.add("active");
    }
  }

  function showVacancyMatchModal({ matchId, role, partnerName, vacancyTitle, partnerAvatar }) {
    vacancyState.lastMatch = { matchId, role };
    const modal = document.getElementById("vacancyMatchModal");
    const myAv = document.getElementById("vacMatchMyAvatar");
    const partnerAv = document.getElementById("vacMatchPartnerAvatar");
    const titleEl = document.getElementById("vacMatchTitle");
    const descEl = document.getElementById("vacMatchDesc");
    if (!modal) return;

    const rawMyPhoto = (state.currentUser?.photos && state.currentUser.photos[0]) || state.currentUser?.avatar_url || "";
    const myPhoto = safeUrl(rawMyPhoto, true) || DEFAULT_FALLBACK_AVATAR;
    if (myAv) myAv.src = myPhoto;
    if (partnerAv) partnerAv.src = safeUrl(partnerAvatar, true) || DEFAULT_FALLBACK_AVATAR;
    if (titleEl) setSymbolLabel(titleEl, "Взаимный мэтч по вакансии! 🎉");
    if (descEl) {
      descEl.textContent = `${partnerName} • «${vacancyTitle}». Откройте чат, чтобы обсудить детали и обменяться Telegram.`;
    }
    if (typeof fireRewardConfetti === "function") {
      try { fireRewardConfetti(window.innerWidth / 2, window.innerHeight * 0.36); } catch (_) {}
    }
    triggerHaptic("success");
    modal.style.display = "flex";
    modal.classList.add("active");
  }

  function setupVacancyListeners() {
    const searchInput = document.getElementById("vacFilterQuery");
    const clearSearchBtn = document.getElementById("vacFilterClearQueryBtn");
    let vacSearchTimer = null;

    searchInput?.addEventListener("input", (e) => {
      const val = e.target.value;
      if (clearSearchBtn) clearSearchBtn.style.display = val ? "block" : "none";
      if (vacSearchTimer) clearTimeout(vacSearchTimer);
      vacSearchTimer = setTimeout(() => {
        vacancyState.filters.q = val;
        loadVacanciesFeed();
      }, 350);
    });

    clearSearchBtn?.addEventListener("click", () => {
      if (searchInput) searchInput.value = "";
      clearSearchBtn.style.display = "none";
      vacancyState.filters.q = "";
      loadVacanciesFeed();
    });

    document.getElementById("vacToggleFiltersBtn")?.addEventListener("click", () => {
      const panel = document.getElementById("vacFilterControls");
      if (panel) {
        panel.style.display = panel.style.display === "none" ? "flex" : "none";
      }
    });

    const resetAllVacFilters = () => {
      vacancyState.filters = { q: "", direction: "", work_format: "", employment_type: "", only_paid: false };
      if (searchInput) searchInput.value = "";
      if (clearSearchBtn) clearSearchBtn.style.display = "none";
      const dirEl = document.getElementById("vacFilterDirection");
      const fmtEl = document.getElementById("vacFilterFormat");
      const empEl = document.getElementById("vacFilterEmployment");
      const paidEl = document.getElementById("vacFilterPaidOnly");
      if (dirEl) dirEl.value = "";
      if (fmtEl) fmtEl.value = "";
      if (empEl) empEl.value = "";
      if (paidEl) paidEl.checked = false;
      const panel = document.getElementById("vacFilterControls");
      if (panel) panel.style.display = "none";
      loadVacanciesFeed();
    };

    document.getElementById("vacApplyFiltersBtn")?.addEventListener("click", () => {
      vacancyState.filters.direction = document.getElementById("vacFilterDirection")?.value || "";
      vacancyState.filters.work_format = document.getElementById("vacFilterFormat")?.value || "";
      vacancyState.filters.employment_type = document.getElementById("vacFilterEmployment")?.value || "";
      vacancyState.filters.only_paid = Boolean(document.getElementById("vacFilterPaidOnly")?.checked);
      const panel = document.getElementById("vacFilterControls");
      if (panel) panel.style.display = "none";
      loadVacanciesFeed();
    });
    document.getElementById("vacClearFiltersBtn")?.addEventListener("click", resetAllVacFilters);
    document.getElementById("vacResetFiltersBtn")?.addEventListener("click", resetAllVacFilters);

    // Cover Note Modal
    const coverInput = document.getElementById("vacancyCoverNoteInput");
    const coverCount = document.getElementById("vacancyCoverNoteCount");
    coverInput?.addEventListener("input", () => {
      if (coverCount) coverCount.textContent = String(coverInput.value.length);
    });
    const closeCoverModal = () => {
      const m = document.getElementById("vacancyCoverNoteModal");
      if (m) { m.classList.remove("active"); m.style.display = "none"; }
    };
    document.getElementById("closeVacancyCoverNoteBtn")?.addEventListener("click", closeCoverModal);
    document.getElementById("vacancyCoverNoteCancelBtn")?.addEventListener("click", closeCoverModal);
    document.getElementById("vacancyCoverNoteSubmitBtn")?.addEventListener("click", () => {
      const ctx = vacancyState.coverNoteContext;
      const note = coverInput?.value.trim() || "";
      closeCoverModal();
      if (!ctx || !ctx.item) return;
      if (ctx.mode === "hr") {
        triggerHrCardAction(ctx.item, "like", note || null, ctx.cardEl);
      } else {
        triggerVacancyCardAction(ctx.item, "like", note || null, ctx.cardEl);
      }
    });

    // Vacancy Details Sheet Close
    const vacDetailsModal = document.getElementById("vacancyDetailsModal");
    document.getElementById("closeVacancyDetailsBtn")?.addEventListener("click", () => {
      if (vacDetailsModal) { vacDetailsModal.classList.remove("active"); vacDetailsModal.style.display = "none"; }
    });
    vacDetailsModal?.addEventListener("click", (e) => {
      if (e.target === vacDetailsModal) { vacDetailsModal.classList.remove("active"); vacDetailsModal.style.display = "none"; }
    });

    // Vacancy Report Modal
    const closeRepModal = () => {
      const m = document.getElementById("vacancyReportModal");
      if (m) { m.classList.remove("active"); m.style.display = "none"; }
    };
    document.getElementById("closeVacancyReportBtn")?.addEventListener("click", closeRepModal);
    document.getElementById("cancelVacancyReportBtn")?.addEventListener("click", closeRepModal);
    document.getElementById("submitVacancyReportBtn")?.addEventListener("click", async () => {
      const vac = vacancyState.reportTargetVacancy;
      if (!vac || !vac.id) return;
      const radioVal = document.querySelector('input[name="vacancyReportReason"]:checked')?.value || "Нарушение";
      const customVal = document.getElementById("vacancyReportCustomReason")?.value.trim() || "";
      const fullReason = customVal ? `${radioVal}: ${customVal}` : radioVal;
      const btn = document.getElementById("submitVacancyReportBtn");
      if (btn) btn.disabled = true;
      try {
        const res = await apiFetch(`/api/webapp/vacancies/${encodeURIComponent(vac.id)}/report`, {
          method: "POST",
          body: JSON.stringify({ reason: fullReason }),
        });
        if (!res || res._httpOk === false || res.status === "error") {
          throw new Error(res?.detail || "Не удалось отправить жалобу");
        }
        closeRepModal();
        triggerHaptic("success");
        showAppToast("🚩 Жалоба отправлена модератору");
      } catch (err) {
        showAppToast(err?.message || "Ошибка отправки жалобы");
      } finally {
        if (btn) btn.disabled = false;
      }
    });

    // Vacancy Match Modal
    const closeMatchMod = () => {
      const m = document.getElementById("vacancyMatchModal");
      if (m) { m.classList.remove("active"); m.style.display = "none"; }
    };
    document.getElementById("vacancyMatchCloseBtn")?.addEventListener("click", closeMatchMod);
    document.getElementById("vacancyMatchChatBtn")?.addEventListener("click", () => {
      const lm = vacancyState.lastMatch;
      closeMatchMod();
      if (lm && lm.matchId) {
        openVacancyChat(lm.matchId, lm.role || "candidate");
      }
    });
  }

  // ─── HR Mode Controller ─────────────────────────────────────────
  function updateHrChatsBadge(count) {
    const badge = document.getElementById("hrNavChatsBadge");
    if (!badge) return;
    if (count > 0) {
      badge.textContent = count > 99 ? "99+" : String(count);
      badge.style.display = "flex";
    } else {
      badge.style.display = "none";
    }
  }

  function updateHrRoleHeaderUI() {
    const profiles = Array.isArray(state.currentUser?.hr_profiles) ? state.currentUser.hr_profiles : [];
    const roleBtn = document.getElementById("hrRoleSwitcherBtn");
    const ctxBar = document.getElementById("hrHeaderContextBar");
    const compSelect = document.getElementById("hrCompanySelect");
    const singleName = document.getElementById("hrSingleCompanyName");

    if (roleBtn) {
      roleBtn.style.display = profiles.length > 0 ? "inline-flex" : "none";
      setSymbolLabel(roleBtn, hrState.activeRole === "hr" ? "🎓 Студент" : "👔 HR");
    }

    const effEmpId = getEffectiveEmployerId();
    if (compSelect && singleName) {
      if (profiles.length > 1) {
        compSelect.innerHTML = profiles
          .map((p) => `<option value="${escapeHtml(String(p.employer_id))}">${escapeHtml(p.company_name || "Компания")}</option>`)
          .join("");
        if (effEmpId) compSelect.value = effEmpId;
        compSelect.style.display = "block";
        singleName.style.display = "none";
      } else if (profiles.length === 1) {
        compSelect.style.display = "none";
        singleName.textContent = profiles[0].company_name || "Компания";
        singleName.style.display = "inline";
      } else {
        compSelect.style.display = "none";
        singleName.textContent = "";
      }
    }

    if (ctxBar) {
      ctxBar.style.display = (hrState.activeRole === "hr" && profiles.length > 0) ? "flex" : "none";
    }
  }

  function switchAppRole(role) {
    const profiles = Array.isArray(state.currentUser?.hr_profiles) ? state.currentUser.hr_profiles : [];
    const modeToggle = document.querySelector(".header-mode-toggle");
    const storiesRow = document.getElementById("storiesRow");
    const studentNav = document.getElementById("bottomNavWrap");
    const hrNav = document.getElementById("hrBottomNavWrap");
    const hrScreen = document.getElementById("screen-hr");

    if (role === "hr") {
      if (profiles.length === 0) {
        openHrLinkModal("creds");
        return;
      }
      hrState.activeRole = "hr";
      document.body.classList.add("hr-mode");
      if (modeToggle) modeToggle.style.display = "none";
      if (storiesRow) storiesRow.style.display = "none";
      if (studentNav) studentNav.style.display = "none";
      if (hrNav) hrNav.style.display = "flex";
      document.querySelectorAll(".app-screen").forEach((s) => {
        s.classList.remove("active");
        if (s.id === "screen-hr") {
          s.classList.add("active");
          s.style.display = "flex";
        }
      });
      if (hrScreen) {
        hrScreen.classList.add("active");
        hrScreen.style.display = "flex";
      }
      updateHrRoleHeaderUI();
      switchHrTab(hrState.activeTab || "swipes", true);
    } else {
      hrState.activeRole = "student";
      document.body.classList.remove("hr-mode");
      if (modeToggle) modeToggle.style.display = "flex";
      if (hrNav) hrNav.style.display = "none";
      if (studentNav) studentNav.style.display = "flex";
      if (hrScreen) {
        hrScreen.classList.remove("active");
        hrScreen.style.display = "none";
      }
      updateHrRoleHeaderUI();
      switchTab(state.activeTab || "explore", true);
    }
  }

  function switchHrTab(tabName, force = false) {
    const resolved = ["swipes", "vacancies", "chats"].includes(tabName) ? tabName : "swipes";
    hrState.activeTab = resolved;
    triggerHaptic("light");

    document.querySelectorAll("#hrBottomNavWrap .hr-nav-tab-btn[data-hr-tab]").forEach((btn) => {
      updateNavButton(btn, btn.dataset.hrTab === resolved);
    });

    const panes = {
      swipes: document.getElementById("hrPaneSwipes"),
      vacancies: document.getElementById("hrPaneVacancies"),
      chats: document.getElementById("hrPaneChats"),
    };
    Object.entries(panes).forEach(([k, el]) => {
      if (!el) return;
      el.classList.toggle("active", k === resolved);
      el.style.display = k === resolved ? "flex" : "none";
    });

    if (resolved === "swipes") {
      loadHrVacancies().then(() => loadHrCandidatesFeed());
    } else if (resolved === "vacancies") {
      loadHrVacancies();
    } else if (resolved === "chats") {
      if (hrState.vacancies.length === 0) {
        loadHrVacancies().then(() => loadHrMatches());
      } else {
        loadHrMatches();
      }
    }
  }

  function openHrLinkModal(tab = "creds", prefillInvite = "") {
    const modal = document.getElementById("hrLinkModal");
    if (!modal) return;
    const activeTab = ["creds", "invite", "register"].includes(tab) ? tab : "creds";
    document.querySelectorAll("#hrLinkModal [data-hr-link-tab]").forEach((b) => {
      b.classList.toggle("active", b.dataset.hrLinkTab === activeTab);
    });
    const displayGroup = document.getElementById("hrLinkDisplayNameGroup");
    const paneCreds = document.getElementById("hrLinkPaneCreds");
    const paneInvite = document.getElementById("hrLinkPaneInvite");
    const paneReg = document.getElementById("hrLinkPaneRegister");
    const btnCreds = document.getElementById("hrLinkCredsSubmitBtn");
    const btnInvite = document.getElementById("hrLinkInviteSubmitBtn");
    const btnReg = document.getElementById("hrLinkRegisterSubmitBtn");

    if (displayGroup) displayGroup.style.display = activeTab === "register" ? "none" : "block";
    if (paneCreds) paneCreds.style.display = activeTab === "creds" ? "block" : "none";
    if (paneInvite) paneInvite.style.display = activeTab === "invite" ? "block" : "none";
    if (paneReg) paneReg.style.display = activeTab === "register" ? "block" : "none";
    if (btnCreds) btnCreds.style.display = activeTab === "creds" ? "block" : "none";
    if (btnInvite) btnInvite.style.display = activeTab === "invite" ? "block" : "none";
    if (btnReg) btnReg.style.display = activeTab === "register" ? "block" : "none";

    if (prefillInvite) {
      const invInput = document.getElementById("hrLinkInviteInput");
      if (invInput) invInput.value = prefillInvite;
    }
    if (activeTab === "register") {
      loadHrRegistrationStatus();
    }
    modal.style.display = "flex";
    modal.classList.add("active");
  }

  async function loadHrRegistrationStatus() {
    const banner = document.getElementById("hrRegStatusBanner");
    if (!banner) return;
    try {
      const res = await apiFetch("/api/webapp/hr/register/status");
      const reg = res?.registration;
      if (!reg) {
        banner.style.display = "none";
        return;
      }
      banner.style.display = "block";
      if (reg.status === "pending") {
        banner.innerHTML = `${uiIcon("wait").outerHTML} Заявка компании <b>${escapeHtml(reg.company_name || "")}</b> находится на модерации.`;
      } else if (reg.status === "approved") {
        banner.innerHTML = `${uiIcon("ok").outerHTML} Заявка компании <b>${escapeHtml(reg.company_name || "")}</b> одобрена! Логин: <b>${escapeHtml(reg.desired_login || "")}</b>`;
      } else {
        banner.innerHTML = `${uiIcon("close").outerHTML} Предыдущая заявка отклонена.${reg.moderation_note ? ` Причина: ${escapeHtml(reg.moderation_note)}` : ""}`;
      }
    } catch (err) {
      banner.style.display = "none";
    }
  }

  async function submitHrRegistration() {
    const company_name = document.getElementById("hrRegCompanyName")?.value.trim() || "";
    const contact_name = document.getElementById("hrRegContactName")?.value.trim() || "";
    const desired_login = document.getElementById("hrRegLogin")?.value.trim() || "";
    const password = document.getElementById("hrRegPassword")?.value || "";
    const inn = document.getElementById("hrRegInn")?.value.trim() || "";
    const website = document.getElementById("hrRegWebsite")?.value.trim() || "";
    const contactRaw = document.getElementById("hrRegEmail")?.value.trim() || "";
    const company_description = document.getElementById("hrRegDescription")?.value.trim() || "";

    if (!company_name || !contact_name || !desired_login || password.length < 6) {
      showAppToast("Заполните компанию, контактное лицо, логин и пароль (от 6 символов)");
      return;
    }

    const btn = document.getElementById("hrLinkRegisterSubmitBtn");
    if (btn) btn.disabled = true;
    try {
      const isEmail = contactRaw.includes("@") && contactRaw.includes(".");
      const res = await apiFetch("/api/webapp/hr/register", {
        method: "POST",
        body: JSON.stringify({
          company_name,
          contact_name,
          desired_login,
          password,
          inn: inn || null,
          website: website || null,
          contact_email: isEmail ? contactRaw : null,
          tg_contact: !isEmail && contactRaw ? contactRaw : null,
          company_description: company_description || null,
        }),
      });
      if (!res || res._httpOk === false || res.status !== "ok") {
        showAppToast(res?.detail || "Не удалось отправить заявку компании");
        return;
      }
      triggerHaptic("success");
      showAppToast("✅ Заявка отправлена администратору! Уведомим в Telegram после одобрения.");
      await loadHrRegistrationStatus();
    } catch (err) {
      showAppToast("Ошибка сети при регистрации компании");
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  function closeHrLinkModal() {
    const modal = document.getElementById("hrLinkModal");
    if (modal) {
      modal.classList.remove("active");
      modal.style.display = "none";
    }
  }

  async function linkHrByCredentials() {
    const login = document.getElementById("hrLinkLoginInput")?.value.trim() || "";
    const password = document.getElementById("hrLinkPasswordInput")?.value || "";
    const displayName = document.getElementById("hrLinkDisplayNameInput")?.value.trim() || "";
    if (!login || !password) {
      showAppToast("Введите логин и пароль HR-кабинета");
      return;
    }
    const btn = document.getElementById("hrLinkCredsSubmitBtn");
    if (btn) btn.disabled = true;
    try {
      const res = await apiFetch("/api/webapp/hr/link-credentials", {
        method: "POST",
        skipAuthRetry: true,
        body: JSON.stringify({ login, password, display_name: displayName || null }),
      });
      if (!res || res._httpOk === false || res.status !== "ok") {
        if (res?.httpStatus === 429) {
          showAppToast(res?.detail || "Слишком много попыток входа. Подождите.");
        } else {
          showAppToast(res?.detail || "Неверный логин или пароль HR");
        }
        return;
      }
      if (state.currentUser) {
        state.currentUser.hr_profiles = res.hr_profiles || [];
      }
      if (res.employer?.id) {
        hrState.activeEmployerId = String(res.employer.id);
        try { localStorage.setItem("studmatch_hr_employer_id", hrState.activeEmployerId); } catch (e) {}
      }
      closeHrLinkModal();
      updateHrRoleHeaderUI();
      triggerHaptic("success");
      showAppToast(`👔 Вы вошли в HR-кабинет ${res.employer?.company_name || ""}`);
      if (state.activeTab === "profile") loadProfile();
      switchAppRole("hr");
    } catch (err) {
      showAppToast("Ошибка соединения при входе в HR");
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function linkHrByInvite(tokenOverride = null) {
    const token = (tokenOverride || document.getElementById("hrLinkInviteInput")?.value || "").trim();
    const displayName = document.getElementById("hrLinkDisplayNameInput")?.value.trim() || "";
    if (!token) {
      showAppToast("Введите инвайт-код");
      return false;
    }
    const btn = document.getElementById("hrLinkInviteSubmitBtn");
    if (btn) btn.disabled = true;
    try {
      const res = await apiFetch("/api/webapp/hr/link-invite", {
        method: "POST",
        body: JSON.stringify({ token, display_name: displayName || null }),
      });
      if (!res || res._httpOk === false || res.status !== "ok") {
        showAppToast(res?.detail || "Инвайт-код недействителен или истёк");
        return false;
      }
      if (state.currentUser) {
        state.currentUser.hr_profiles = res.hr_profiles || [];
      }
      if (res.employer?.id) {
        hrState.activeEmployerId = String(res.employer.id);
        try { localStorage.setItem("studmatch_hr_employer_id", hrState.activeEmployerId); } catch (e) {}
      }
      closeHrLinkModal();
      updateHrRoleHeaderUI();
      triggerHaptic("success");
      showAppToast(`👔 Привязана компания ${res.employer?.company_name || ""}`);
      if (state.activeTab === "profile") loadProfile();
      switchAppRole("hr");
      return true;
    } catch (err) {
      showAppToast("Ошибка при активации инвайта");
      return false;
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function unlinkHrCompany(employerId) {
    try {
      const res = await apiFetch("/api/webapp/hr/unlink", {
        method: "POST",
        body: JSON.stringify({ employer_id: employerId }),
      });
      if (!res || res._httpOk === false || res.status !== "ok") {
        showAppToast(res?.detail || "Не удалось отвязать компанию");
        return;
      }
      if (state.currentUser) {
        state.currentUser.hr_profiles = res.hr_profiles || [];
      }
      if (String(hrState.activeEmployerId) === String(employerId)) {
        hrState.activeEmployerId = "";
        try { localStorage.removeItem("studmatch_hr_employer_id"); } catch (e) {}
      }
      updateHrRoleHeaderUI();
      if (hrState.activeRole === "hr" && (!state.currentUser?.hr_profiles || state.currentUser.hr_profiles.length === 0)) {
        switchAppRole("student");
      }
      loadProfile();
      showAppToast("Компания отвязана");
    } catch (err) {
      showAppToast("Ошибка при отвязке компании");
    }
  }

  function updateHrQuotasUI() {
    const slotsEl = document.getElementById("hrVacancySlotsText");
    const tariffEl = document.getElementById("hrVacancyTariffBadge");
    const likesSubEl = document.getElementById("hrVacancyLikesSub");
    const swipesBadge = document.getElementById("hrLikesQuotaBadge");

    if (hrState.quota && slotsEl) {
      const used = hrState.quota.used ?? hrState.quota.active_count ?? 0;
      const limit = hrState.quota.limit ?? 3;
      slotsEl.textContent = `Активные: ${used} / ${limit}`;
    }
    if (hrState.quota && tariffEl) {
      tariffEl.textContent = hrState.quota.tariff_name || "free";
    }
    if (hrState.likesQuota) {
      const rem = hrState.likesQuota.remaining ?? 0;
      const lim = hrState.likesQuota.limit ?? 30;
      if (swipesBadge) swipesBadge.textContent = `Лайки: ${rem}/${lim}`;
      if (likesSubEl) likesSubEl.textContent = `Дневные лайки: ${rem} из ${lim}`;
    }
  }

  async function loadHrVacancies() {
    try {
      const res = await hrApiFetch("/api/hr/vacancies");
      if (!res || res._httpOk === false || res.status === "error") {
        throw new Error(res?.detail || "Не удалось загрузить вакансии компании");
      }
      hrState.vacancies = Array.isArray(res.items) ? res.items : [];
      hrState.quota = res.quota || hrState.quota;
      hrState.likesQuota = res.daily_likes || res.likes_quota || hrState.likesQuota;
      updateHrQuotasUI();
      populateHrVacancySelectors();
      renderHrVacanciesList();
      loadHrFunnelSummary();
    } catch (err) {
      console.error("[HR] Load vacancies error:", err);
      const list = document.getElementById("hrVacanciesList");
      if (list) {
        list.innerHTML = `<div style="text-align:center;padding:24px;color:var(--text-muted);">${escapeHtml(err?.message || "Ошибка загрузки вакансий")}</div>`;
      }
    }
  }

  function populateHrVacancySelectors() {
    const activeSelect = document.getElementById("hrActiveVacancySelect");
    const chatsSelect = document.getElementById("hrChatsVacancyFilter");
    const vacs = hrState.vacancies || [];

    if (activeSelect) {
      const swipeable = vacs.filter((v) => v.status !== "closed" && v.status !== "rejected");
      const list = swipeable.length > 0 ? swipeable : vacs;
      if (list.length === 0) {
        activeSelect.innerHTML = '<option value="">Нет вакансий</option>';
        hrState.activeVacancyId = "";
      } else {
        activeSelect.innerHTML = list
          .map((v) => `<option value="${escapeHtml(String(v.id))}">${escapeHtml(v.title)} (${escapeHtml(HR_STATUS_LABELS[v.status] || v.status)})</option>`)
          .join("");
        const hasCurrent = list.some((v) => String(v.id) === String(hrState.activeVacancyId));
        if (!hasCurrent) {
          const preferred = list.find((v) => v.status === "active") || list[0];
          hrState.activeVacancyId = String(preferred.id);
        }
        activeSelect.value = hrState.activeVacancyId;
      }
    }

    if (chatsSelect) {
      const prev = hrState.chatsVacancyFilter || "";
      chatsSelect.innerHTML = `<option value="">Все вакансии</option>` +
        vacs.map((v) => `<option value="${escapeHtml(String(v.id))}">${escapeHtml(v.title)}</option>`).join("");
      chatsSelect.value = vacs.some((v) => String(v.id) === prev) ? prev : "";
    }
  }

  function renderHrVacanciesList() {
    const container = document.getElementById("hrVacanciesList");
    if (!container) return;
    const filter = hrState.vacancyStatusFilter || "all";
    const filtered = filter === "all"
      ? hrState.vacancies
      : hrState.vacancies.filter((v) => v.status === filter);

    if (filtered.length === 0) {
      container.innerHTML = `
        <div style="text-align:center;padding:34px 16px;color:var(--text-muted);">
          <div style="font-size:38px;margin-bottom:8px;"><img class="sm-icon" src="/static/webapp/icons/career.svg" alt="" /></div>
          <div style="font-weight:800;font-size:15px;color:var(--text-main);margin-bottom:4px;">Вакансий пока нет</div>
          <div style="font-size:13px;">Создайте вакансию, чтобы искать подходящих студентов</div>
        </div>
      `;
      return;
    }

    container.innerHTML = filtered.map((v) => {
      const stLabel = HR_STATUS_LABELS[v.status] || v.status;
      const canActivate = v.status === "paused" || v.status === "draft";
      const canPause = v.status === "active" || v.status === "pending_review";
      const canClose = v.status !== "closed";
      return `
        <div class="hr-vacancy-card" data-hr-vac-id="${escapeHtml(String(v.id))}">
          <div class="hr-vacancy-card-top">
            <h4 class="hr-vacancy-card-title">${escapeHtml(v.title)}</h4>
            <span class="hr-vac-status-badge status-${escapeHtml(v.status)}">${escapeHtml(stLabel)}</span>
          </div>
          <div style="font-size:12.5px;color:var(--text-muted);">
            ${escapeHtml(formatVacancySalary(v))} • ${symbolHTML(VAC_FORMAT_LABELS[v.work_format] || v.work_format || "")}
          </div>
          ${v.moderation_note ? `<div class="hr-vac-moderation-note">Модерация: ${escapeHtml(v.moderation_note)}</div>` : ""}
          <div class="hr-vac-metrics-row">
            <span>${uiIcon("inbox").outerHTML} Отклики: ${escapeHtml(String(Number(v.responses_count) || 0))}</span>
            <span><img class="sm-icon" src="/static/webapp/icons/likes.svg" alt="" /> Лайки: ${escapeHtml(String(Number(v.hr_likes_count) || 0))}</span>
            <span>${uiIcon("handshake").outerHTML} Мэтчи: ${escapeHtml(String(Number(v.matches_count) || 0))}</span>
          </div>
          <div class="hr-vac-actions-row">
            <button type="button" class="hr-vac-action-btn primary" data-vac-swipe="${escapeHtml(String(v.id))}">${uiIcon("streak").outerHTML} Кандидаты</button>
            <button type="button" class="hr-vac-action-btn" data-vac-edit="${escapeHtml(String(v.id))}">${uiIcon("edit").outerHTML}</button>
            ${canPause ? `<button type="button" class="hr-vac-action-btn" data-vac-status="${escapeHtml(String(v.id))}:paused">${uiIcon("pause").outerHTML} Пауза</button>` : ""}
            ${canActivate ? `<button type="button" class="hr-vac-action-btn" data-vac-status="${escapeHtml(String(v.id))}:active">${uiIcon("play").outerHTML} Активировать</button>` : ""}
            ${canClose ? `<button type="button" class="hr-vac-action-btn" data-vac-status="${escapeHtml(String(v.id))}:closed">${uiIcon("lock").outerHTML} Закрыть</button>` : ""}
            <button type="button" class="hr-vac-action-btn danger" data-vac-delete="${escapeHtml(String(v.id))}">${uiIcon("delete").outerHTML}</button>
          </div>
        </div>
      `;
    }).join("");

    container.querySelectorAll("[data-vac-swipe]").forEach((btn) => {
      btn.addEventListener("click", () => {
        hrState.activeVacancyId = btn.getAttribute("data-vac-swipe") || "";
        switchHrTab("swipes");
      });
    });
    container.querySelectorAll("[data-vac-edit]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.getAttribute("data-vac-edit");
        const vac = hrState.vacancies.find((x) => String(x.id) === String(id));
        if (vac) openHrVacancyFormModal(vac);
      });
    });
    container.querySelectorAll("[data-vac-status]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const [id, st] = (btn.getAttribute("data-vac-status") || "").split(":");
        if (id && st) changeHrVacancyStatus(id, st);
      });
    });
    container.querySelectorAll("[data-vac-delete]").forEach((btn) => {
      btn.addEventListener("click", () => {
        const id = btn.getAttribute("data-vac-delete");
        if (id) deleteHrVacancy(id);
      });
    });
  }

  function openHrVacancyFormModal(vac = null) {
    const modal = document.getElementById("hrVacancyFormModal");
    if (!modal) return;
    const isEdit = Boolean(vac && vac.id);
    setSymbolLabel(document.getElementById("hrVacFormModalTitle"), isEdit ? "✏️ Редактировать вакансию" : "💼 Новая вакансия");
    document.getElementById("hrVacFormId").value = isEdit ? String(vac.id) : "";
    document.getElementById("hrVacFormTitle").value = vac?.title || "";
    document.getElementById("hrVacFormDirection").value = vac?.direction || "it";
    document.getElementById("hrVacFormEmployment").value = vac?.employment_type || "internship";
    document.getElementById("hrVacFormWorkFormat").value = vac?.work_format || "remote";
    document.getElementById("hrVacFormCity").value = vac?.city || "";
    document.getElementById("hrVacFormIsPaid").checked = vac ? vac.is_paid !== false : true;
    document.getElementById("hrVacFormSalaryMin").value = vac?.salary_min || "";
    document.getElementById("hrVacFormSalaryMax").value = vac?.salary_max || "";
    document.getElementById("hrVacFormSalaryComment").value = vac?.salary_comment || "";
    document.getElementById("hrVacFormSkills").value = Array.isArray(vac?.required_skills) ? vac.required_skills.join(", ") : "";
    document.getElementById("hrVacFormMinYear").value = vac?.target_min_year || "";
    document.getElementById("hrVacFormMaxYear").value = vac?.target_max_year || "";
    document.getElementById("hrVacFormShortPitch").value = vac?.short_pitch || "";
    document.getElementById("hrVacFormDescription").value = vac?.description || "";
    const draftBtn = document.getElementById("hrVacFormDraftBtn");
    if (draftBtn) draftBtn.style.display = isEdit ? "none" : "block";
    setSymbolLabel(document.getElementById("hrVacFormSubmitBtn"), isEdit ? "💾 Сохранить" : "🚀 Опубликовать");
    modal.style.display = "flex";
    modal.classList.add("active");
  }

  function closeHrVacancyFormModal() {
    const modal = document.getElementById("hrVacancyFormModal");
    if (modal) {
      modal.classList.remove("active");
      modal.style.display = "none";
    }
  }

  async function saveHrVacancyForm(asDraft = false) {
    const vacId = document.getElementById("hrVacFormId")?.value.trim() || "";
    const title = document.getElementById("hrVacFormTitle")?.value.trim() || "";
    const shortPitch = document.getElementById("hrVacFormShortPitch")?.value.trim() || "";
    const description = document.getElementById("hrVacFormDescription")?.value.trim() || "";

    if (!title || !shortPitch || !description) {
      showAppToast("Заполните название, короткий питч и описание");
      return;
    }

    const skillsRaw = document.getElementById("hrVacFormSkills")?.value || "";
    const requiredSkills = skillsRaw.split(",").map((s) => s.trim()).filter(Boolean);
    const sMinVal = document.getElementById("hrVacFormSalaryMin")?.value;
    const sMaxVal = document.getElementById("hrVacFormSalaryMax")?.value;
    const minYVal = document.getElementById("hrVacFormMinYear")?.value;
    const maxYVal = document.getElementById("hrVacFormMaxYear")?.value;

    const payload = {
      title,
      short_pitch: shortPitch,
      description,
      direction: document.getElementById("hrVacFormDirection")?.value || "it",
      employment_type: document.getElementById("hrVacFormEmployment")?.value || "internship",
      work_format: document.getElementById("hrVacFormWorkFormat")?.value || "remote",
      city: document.getElementById("hrVacFormCity")?.value.trim() || null,
      is_paid: Boolean(document.getElementById("hrVacFormIsPaid")?.checked),
      salary_min: sMinVal ? Number(sMinVal) : null,
      salary_max: sMaxVal ? Number(sMaxVal) : null,
      salary_comment: document.getElementById("hrVacFormSalaryComment")?.value.trim() || null,
      required_skills: requiredSkills,
      target_min_year: minYVal ? Number(minYVal) : null,
      target_max_year: maxYVal ? Number(maxYVal) : null,
    };
    if (!vacId && asDraft) payload.status = "draft";

    const btn = document.getElementById("hrVacFormSubmitBtn");
    if (btn) btn.disabled = true;
    try {
      const res = vacId
        ? await hrApiFetch(`/api/hr/vacancies/${encodeURIComponent(vacId)}`, { method: "PUT", body: JSON.stringify(payload) })
        : await hrApiFetch("/api/hr/vacancies", { method: "POST", body: JSON.stringify(payload) });

      if (res && (res.httpStatus === 429 || res.code === "QUOTA_EXCEEDED")) {
        showAppToast(res.detail || "Достигнут лимит активных вакансий. Запросите расширение квоты!");
        return;
      }
      if (!res || res._httpOk === false || res.status !== "ok") {
        showAppToast(res?.detail || "Не удалось сохранить вакансию");
        return;
      }
      closeHrVacancyFormModal();
      triggerHaptic("success");
      showAppToast(vacId ? "Вакансия обновлена" : "Вакансия создана!");
      await loadHrVacancies();
    } catch (err) {
      showAppToast("Ошибка сохранения вакансии");
    } finally {
      if (btn) btn.disabled = false;
    }
  }

  async function changeHrVacancyStatus(vacId, status) {
    try {
      const res = await hrApiFetch(`/api/hr/vacancies/${encodeURIComponent(vacId)}/status`, {
        method: "POST",
        body: JSON.stringify({ status }),
      });
      if (res && (res.httpStatus === 429 || res.code === "QUOTA_EXCEEDED")) {
        showAppToast(res.detail || "Достигнут лимит активных вакансий");
        return;
      }
      if (!res || res._httpOk === false || res.status !== "ok") {
        showAppToast(res?.detail || "Не удалось изменить статус");
        return;
      }
      showAppToast("Статус вакансии обновлён");
      await loadHrVacancies();
    } catch (err) {
      showAppToast("Ошибка смены статуса");
    }
  }

  async function deleteHrVacancy(vacId) {
    const doDel = async () => {
      try {
        const res = await hrApiFetch(`/api/hr/vacancies/${encodeURIComponent(vacId)}`, { method: "DELETE" });
        if (!res || res._httpOk === false || res.status !== "ok") {
          showAppToast(res?.detail || "Не удалось удалить вакансию");
          return;
        }
        showAppToast("Вакансия удалена");
        await loadHrVacancies();
      } catch (err) {
        showAppToast("Ошибка удаления");
      }
    };
    if (tg?.showConfirm) {
      tg.showConfirm("Удалить вакансию?", (ok) => { if (ok) doDel(); });
    } else if (window.confirm("Удалить вакансию?")) {
      doDel();
    }
  }

  async function requestHrQuotaExpand() {
    try {
      const res = await hrApiFetch("/api/hr/quota-request", {
        method: "POST",
        body: JSON.stringify({ message: "Запрос расширения квоты HR из Telegram Mini App" }),
      });
      if (!res || res._httpOk === false || res.status !== "ok") {
        showAppToast(res?.detail || "Не удалось отправить запрос");
        return;
      }
      triggerHaptic("success");
      showAppToast("✅ Запрос на расширение квоты отправлен администратору");
    } catch (err) {
      showAppToast("Ошибка отправки запроса");
    }
  }

  async function openProtectedResumePdf(resumeUrl, fileName = "resume.pdf") {
    if (!resumeUrl) return;
    try {
      const headers = {};
      if (state.token) {
        headers["Authorization"] = `Bearer ${state.token}`;
      }
      const empId = getEffectiveEmployerId();
      if (empId) {
        headers["X-Employer-Id"] = empId;
      }
      const res = await fetch(resumeUrl, { headers });
      if (!res.ok) {
        showAppToast("Не удалось открыть PDF-резюме");
        return;
      }
      const blob = await res.blob();
      const blobUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = blobUrl;
      a.target = "_blank";
      a.rel = "noopener noreferrer";
      a.download = fileName || "resume.pdf";
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(blobUrl), 60000);
    } catch (err) {
      showAppToast("Ошибка загрузки PDF-резюме");
    }
  }

  async function loadHrFunnelSummary() {
    const card = document.getElementById("hrFunnelSummaryCard");
    const grid = document.getElementById("hrFunnelSummaryGrid");
    if (!card || !grid) return;
    try {
      const res = await hrApiFetch("/api/hr/analytics?days=30");
      if (!res || res._httpOk === false || !res.summary) {
        card.style.display = "none";
        return;
      }
      const s = res.summary;
      const offerHired = Number(s.stages?.offer || 0) + Number(s.stages?.hired || 0);
      grid.innerHTML = `
        <div class="hr-funnel-mini-stat">
          <div class="hr-funnel-mini-val">${Number(s.hr_likes || 0) + Number(s.candidate_likes || 0)}</div>
          <div class="hr-funnel-mini-lbl">Лайки</div>
        </div>
        <div class="hr-funnel-mini-stat">
          <div class="hr-funnel-mini-val">${Number(s.matches_count || 0)}</div>
          <div class="hr-funnel-mini-lbl">Мэтчи</div>
        </div>
        <div class="hr-funnel-mini-stat">
          <div class="hr-funnel-mini-val">${s.first_like_pairs === 0 ? "—" : Number(s.match_rate_pct || 0) + "%"}</div>
          <div class="hr-funnel-mini-lbl">Конверсия новых пар</div>
        </div>
        <div class="hr-funnel-mini-stat">
          <div class="hr-funnel-mini-val">${offerHired}</div>
          <div class="hr-funnel-mini-lbl">Оффер/Найм</div>
        </div>
      `;
      card.style.display = "block";
    } catch (err) {
      card.style.display = "none";
    }
  }

  function closeHrBillingModal() {
    const modal = document.getElementById("hrBillingModal");
    if (modal) {
      modal.classList.remove("active");
      modal.style.display = "none";
    }
  }

  async function openHrBillingModal() {
    const modal = document.getElementById("hrBillingModal");
    const body = document.getElementById("hrBillingModalBody");
    if (!modal || !body) return;
    modal.style.display = "flex";
    modal.classList.add("active");
    body.innerHTML = `<div style="text-align:center;padding:24px;color:var(--text-muted);">Загрузка тарифов...</div>`;

    try {
      const res = await hrApiFetch("/api/hr/billing/tariffs");
      if (!res || res._httpOk === false || res.status !== "ok") {
        throw new Error(res?.detail || "Не удалось загрузить тарифы");
      }
      const items = Array.isArray(res.tariffs)
        ? res.tariffs
        : (Array.isArray(res.items) ? res.items : []);
      const payments = Array.isArray(res.payments) ? res.payments : [];
      const quota = res.quota || {};
      const likes = res.daily_likes || {};

      const tariffsHtml = items.map((t) => {
        const isBoost = Number(t.bonus_likes || 0) > 0;
        const priceVal = Number(t.price ?? t.price_rub ?? 0);
        return `
          <div class="hr-billing-tariff-card ${isBoost ? "" : "featured"}">
            <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:8px;">
              <div>
                <div style="font-size:14px;font-weight:800;color:var(--text-main);">${catalogIconHTML(t.emoji)} ${escapeHtml(t.name)}</div>
                <div style="font-size:12px;color:var(--text-muted);margin-top:2px;">${escapeHtml(t.description || "")}</div>
              </div>
              <div style="font-size:15px;font-weight:900;color:#2563EB;white-space:nowrap;">${priceVal.toLocaleString("ru-RU")} ₽</div>
            </div>
            <div style="font-size:11.5px;color:var(--text-muted);margin-top:6px;">
              ${isBoost
                ? `${uiIcon("bolt").outerHTML} +${Number(t.bonus_likes)} лайков на сегодня (до 00:00 МСК)`
                : `${uiIcon("pin").outerHTML} ${Number(t.max_active_vacancies)} вакансий • ${Number(t.daily_likes_limit)} лайков/день • ${Number(t.duration_days)} дн.`}
            </div>
            <button type="button" class="btn-primary hr-buy-tariff-btn" data-tariff-code="${escapeHtml(t.code)}" style="margin-top:10px;width:100%;padding:9px;font-size:13px;background:linear-gradient(135deg,#2563EB,#1D4ED8);">
              ${uiIcon("payment").outerHTML} Оплатить ${priceVal.toLocaleString("ru-RU")} ₽
            </button>
          </div>
        `;
      }).join("");

      const historyHtml = payments.length > 0
        ? `
          <div style="margin-top:14px;">
            <div style="font-size:12px;font-weight:700;color:var(--text-muted);margin-bottom:6px;">Последние платежи</div>
            ${payments.slice(0, 5).map((p) => `
              <div style="display:flex;justify-content:space-between;align-items:center;padding:8px 0;border-top:1px solid var(--border-light);font-size:12px;">
                <div>
                  <div style="font-weight:700;">${escapeHtml(p.tariff_code)} (${Number(p.amount_rub || 0)} ₽)</div>
                  <div style="color:var(--text-muted);">${escapeHtml(p.status)}</div>
                </div>
                ${p.status === "pending"
                  ? `<button type="button" class="btn-secondary-sm hr-check-pay-btn" data-pay-id="${escapeHtml(String(p.id))}">Проверить</button>`
                  : `<span>${p.status === "succeeded" ? uiIcon("ok").outerHTML : uiIcon("undo").outerHTML}</span>`}
              </div>
            `).join("")}
          </div>
        `
        : "";

      body.innerHTML = `
        <div class="hr-reg-status-banner">
          Тариф: <b>${escapeHtml(quota.tariff_name || "free")}</b> • Вакансии: <b>${Number(quota.used || 0)}/${Number(quota.limit || 3)}</b> • Лайки сегодня: <b>${Number(likes.remaining || 0)}/${Number(likes.limit || 30)}</b>
        </div>
        ${tariffsHtml || '<div style="color:var(--text-muted);font-size:13px;">Активных платных тарифов пока нет</div>'}
        ${historyHtml}
      `;

      body.querySelectorAll(".hr-buy-tariff-btn").forEach((btn) => {
        btn.addEventListener("click", () => buyHrTariff(btn.dataset.tariffCode, btn));
      });
      body.querySelectorAll(".hr-check-pay-btn").forEach((btn) => {
        btn.addEventListener("click", () => checkHrBillingPaymentStatus(btn.dataset.payId, btn));
      });
    } catch (err) {
      body.innerHTML = `<div style="text-align:center;padding:24px;color:var(--text-muted);">${escapeHtml(err?.message || "Ошибка загрузки")}</div>`;
    }
  }

  async function buyHrTariff(tariffCode, btnEl = null) {
    if (!tariffCode) return;
    if (btnEl) btnEl.disabled = true;
    try {
      const res = await hrApiFetch("/api/hr/billing/checkout", {
        method: "POST",
        body: JSON.stringify({ tariff_code: tariffCode }),
      });
      if (!res || res._httpOk === false || res.status !== "ok") {
        showAppToast(res?.detail || "Не удалось создать платёж");
        return;
      }
      const payUrl = res.payment_url || res.confirmation_url;
      if (payUrl) {
        if (tg?.openLink) {
          tg.openLink(payUrl);
        } else {
          window.open(payUrl, "_blank", "noopener,noreferrer");
        }
      }
      showAppToast("Счёт ЮKassa создан. После оплаты нажмите «Проверить».");
      await openHrBillingModal();
    } catch (err) {
      showAppToast("Ошибка при создании платежа");
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  async function checkHrBillingPaymentStatus(paymentId, btnEl = null) {
    if (!paymentId) return;
    if (btnEl) btnEl.disabled = true;
    try {
      const res = await hrApiFetch("/api/hr/billing/check-status", {
        method: "POST",
        body: JSON.stringify({ payment_id: String(paymentId) }),
      });
      if (!res || res._httpOk === false) {
        showAppToast(res?.detail || "Не удалось проверить статус платежа");
        return;
      }
      if (res.quota) hrState.quota = res.quota;
      if (res.daily_likes) hrState.likesQuota = res.daily_likes;
      updateHrQuotasUI();
      showAppToast(res.payment?.status === "succeeded" ? "✅ Оплата подтверждена, лимиты обновлены!" : `Статус: ${res.payment?.status || "pending"}`);
      await openHrBillingModal();
    } catch (err) {
      showAppToast("Ошибка проверки платежа");
    } finally {
      if (btnEl) btnEl.disabled = false;
    }
  }

  async function loadHrCandidatesFeed() {
    const deck = document.getElementById("hrCardDeck");
    const emptyEl = document.getElementById("hrDeckEmpty");
    const emptyTitle = document.getElementById("hrDeckEmptyTitle");
    const emptyDesc = document.getElementById("hrDeckEmptyDesc");
    const goCreateBtn = document.getElementById("hrGoCreateVacancyBtn");
    if (!deck) return;

    if (!hrState.activeVacancyId) {
      deck.innerHTML = "";
      if (emptyEl) emptyEl.style.display = "flex";
      if (emptyTitle) emptyTitle.textContent = "Нет активной вакансии";
      if (emptyDesc) emptyDesc.textContent = "Создайте вакансию, чтобы просматривать подходящих студентов.";
      if (goCreateBtn) goCreateBtn.style.display = "block";
      return;
    }
    if (goCreateBtn) goCreateBtn.style.display = "none";

    const reqSeq = ++hrState.feedRequestSeq;
    if (emptyEl) emptyEl.style.display = "none";
    deck.innerHTML = `
      <div class="deck-empty" style="display:flex;">
        <div style="font-size:34px;margin-bottom:10px;">${uiIcon("people").outerHTML}</div>
        <div style="font-size:14px;font-weight:700;color:#2563EB;">Загрузка кандидатов...</div>
      </div>
    `;

    try {
      const params = new URLSearchParams();
      params.set("limit", "20");
      const cf = hrState.candFilters;
      if (cf.work_format) params.set("work_format", cf.work_format);
      if (cf.min_year) params.set("min_year", String(cf.min_year));
      if (cf.max_year) params.set("max_year", String(cf.max_year));
      if (cf.only_verified) params.set("only_verified", "true");
      if (cf.min_rating) params.set("min_rating", String(cf.min_rating));
      if (cf.skills_q && cf.skills_q.trim()) params.set("skills_q", cf.skills_q.trim());

      const res = await hrApiFetch(`/api/hr/vacancies/${encodeURIComponent(hrState.activeVacancyId)}/feed?${params.toString()}`);
      if (reqSeq !== hrState.feedRequestSeq) return;
      if (!res || res._httpOk === false || res.status === "error") {
        throw new Error(res?.detail || "Не удалось загрузить кандидатов");
      }

      hrState.feed = Array.isArray(res.items) ? res.items : [];
      hrState.currentIndex = 0;
      hrState.swipedIds.clear();
      hrState.isSwiping = false;
      if (res.quota) {
        hrState.likesQuota = res.quota;
        updateHrQuotasUI();
      }
      renderHrCandidateCardStack();
    } catch (err) {
      if (reqSeq !== hrState.feedRequestSeq) return;
      deck.innerHTML = `
        <div class="deck-empty" style="display:flex;">
          <div class="deck-empty-icon">${uiIcon("warning").outerHTML}</div>
          <h2 class="deck-empty-title">Ошибка загрузки</h2>
          <p class="deck-empty-desc">${escapeHtml(err?.message || "Не удалось загрузить кандидатов")}</p>
        </div>
      `;
    }
  }

  function renderHrCandidateCardStack() {
    const deck = document.getElementById("hrCardDeck");
    const emptyEl = document.getElementById("hrDeckEmpty");
    const emptyTitle = document.getElementById("hrDeckEmptyTitle");
    const emptyDesc = document.getElementById("hrDeckEmptyDesc");
    if (!deck) return;

    if (hrDragAbortController) {
      try { hrDragAbortController.abort(); } catch (e) {}
      hrDragAbortController = null;
    }

    deck.innerHTML = "";
    const remaining = hrState.feed.slice(hrState.currentIndex);
    if (remaining.length === 0) {
      if (emptyTitle) emptyTitle.textContent = "Кандидаты закончились";
      if (emptyDesc) emptyDesc.textContent = "Измените фильтры или выберите другую вакансию.";
      if (emptyEl) emptyEl.style.display = "flex";
      return;
    }
    if (emptyEl) emptyEl.style.display = "none";

    const visibleCards = remaining.slice(0, preferences.saver ? 1 : 3).reverse();
    visibleCards.forEach((cand, idx) => {
      const isTop = idx === visibleCards.length - 1;
      const cardEl = createHrCandidateCardElement(cand, isTop);
      deck.appendChild(cardEl);
      if (isTop) {
        initHrCandidateCardDrag(cardEl, cand);
      }
    });
  }

  function createHrCandidateCardElement(cand, isTop) {
    const card = document.createElement("div");
    card.className = "swipe-card career-card-swipe";
    card.dataset.userId = String(cand.user_id);
    card.dataset.photoIndex = "0";

    const photosMeta = Array.isArray(cand.photos_meta) && cand.photos_meta.length > 0
      ? cand.photos_meta
      : (Array.isArray(cand.photos) && cand.photos.length > 0 ? cand.photos : [DEFAULT_FALLBACK_AVATAR]).map((u, i) => ({
          url: u,
          is_private: false,
          index: i,
        }));
    const photos = photosMeta.map((pm) => safeUrl(pm.url) || DEFAULT_FALLBACK_AVATAR);

    const barsHtml = photos.length > 1
      ? `<div class="card-stories-bars">${photos.map((_, i) => `<div class="story-bar ${i === 0 ? "active" : ""}"></div>`).join("")}</div>`
      : "";

    const matchingSet = new Set((cand.matching_skills || []).map((s) => String(s).toLowerCase()));
    const skills = Array.isArray(cand.skills) ? cand.skills : [];
    const portfolioHref = safeUrl(cand.career_portfolio_url, false);

    const incomingBanner = cand.has_candidate_response
      ? `
        <div class="hr-cand-incoming-banner">
          <div class="hr-cand-incoming-title">${uiIcon("inbox").outerHTML} Откликнулся на вакансию</div>
          ${cand.candidate_comment ? `<div class="hr-cand-incoming-comment">«${escapeHtml(cand.candidate_comment)}»</div>` : ""}
        </div>
      `
      : "";

    const candMatchScoreRaw = cand.match_score != null && cand.match_score !== "" ? Number(cand.match_score) : NaN;
    const candMatchScoreText = Number.isFinite(candMatchScoreRaw) && candMatchScoreRaw > 0
      ? escapeHtml(String(Math.round(candMatchScoreRaw)))
      : "";
    const candRatingRaw = cand.rating_score != null && cand.rating_score !== "" ? Number(cand.rating_score) : 0;
    const candRatingText = escapeHtml(String(Number.isFinite(candRatingRaw) ? candRatingRaw : 0));
    const candAgeRaw = cand.age != null && cand.age !== "" ? Number(cand.age) : NaN;
    const candAgeText = Number.isFinite(candAgeRaw) && candAgeRaw > 0
      ? escapeHtml(String(candAgeRaw))
      : "";
    const candYearRaw = cand.year != null && cand.year !== "" ? Number(cand.year) : NaN;
    const candYearText = Number.isFinite(candYearRaw) && candYearRaw > 0
      ? escapeHtml(String(candYearRaw))
      : "";

    card.innerHTML = `
      ${barsHtml}
      <img src="${escapeHtml(photos[0])}" class="card-photo-bg" alt="${escapeHtml(cand.name || "Кандидат")}" onerror="this.onerror=null;this.src='${DEFAULT_FALLBACK_AVATAR}';" />
      <div class="photo-private-overlay" style="display:${photosMeta[0]?.is_private ? "flex" : "none"};">
        <div class="photo-private-lock-icon">${uiIcon("lock").outerHTML}</div>
        <div class="photo-private-text">Фото скрыто автором</div>
        <div class="photo-private-subtext">Станет доступно после взаимного мэтча</div>
      </div>
      <div class="card-gradient-overlay"></div>

      <div class="card-tap-left"></div>
      <div class="card-tap-right"></div>

      <div class="stamp like-stamp" style="border-color:#3B82F6;color:#60A5FA;">ЛАЙК</div>
      <div class="stamp nope-stamp">ПРОПУСК</div>

      <div class="card-top-bar" style="margin-top:${photos.length > 1 ? "14px" : "0"};">
        <div class="card-tags-top">
          ${cand.is_verified ? '<span class="card-badge verified"><img class="sm-icon" src="/static/webapp/icons/verified.svg" alt="Вуз подтверждён" /> ВУЗ</span>' : ""}
          ${cand.is_premium ? '<span class="card-badge premium"><img class="sm-icon sm-symbol" src="/static/webapp/icons/premium.svg" alt="" /> VIP</span>' : ""}
          ${candMatchScoreText ? `<span class="card-badge" style="background:rgba(37,99,235,0.85);">${uiIcon("bolt").outerHTML} ${candMatchScoreText}%</span>` : ""}
        </div>
        <div class="card-rating-badge">${uiIcon("star").outerHTML} <span>${candRatingText}</span></div>
      </div>

      <div class="card-info-bottom">
        ${incomingBanner}
        <div class="card-title-row">
          <span class="card-name">${escapeHtml(cand.name || "Кандидат")}</span>
          ${candAgeText ? `<span class="card-age">${candAgeText}</span>` : ""}
        </div>
        <div class="card-subtext">
          ${cand.university ? `<img class="sm-icon" src="/static/webapp/icons/university.svg" alt="" /> ${escapeHtml(cand.university)}` : ""}
          ${candYearText ? ` • ${candYearText} курс` : ""}
          ${cand.major ? ` • ${escapeHtml(cand.major)}` : ""}
        </div>
        ${cand.career_work_format ? `<div style="margin:3px 0;"><span class="career-badge-format">${uiIcon("online").outerHTML} ${escapeHtml(cand.career_work_format)}</span></div>` : ""}
        ${skills.length > 0 ? `
          <div class="career-skills-chips" style="margin:4px 0;">
            ${skills.slice(0, 5).map((s) => {
              const isMatch = matchingSet.has(String(s).toLowerCase());
              return `<span class="career-skill-chip" style="${isMatch ? "background:rgba(37,99,235,0.45);border-color:#93C5FD;color:#fff;" : ""}">#${escapeHtml(s)}</span>`;
            }).join("")}
          </div>
        ` : ""}
        ${cand.career_goal ? `<p class="card-bio">${escapeHtml(cand.career_goal)}</p>` : ""}
        <div style="display:flex;flex-wrap:wrap;gap:6px;align-items:center;">
          ${cand.has_resume && cand.resume_url ? `<button type="button" class="hr-cand-resume-btn" data-hr-resume-url="${escapeHtml(cand.resume_url)}" data-hr-resume-name="${escapeHtml(cand.resume_filename || "resume.pdf")}">${uiIcon("file").outerHTML} Резюме PDF</button>` : ""}
          ${portfolioHref ? `<a href="${escapeHtml(portfolioHref)}" target="_blank" rel="noopener noreferrer" class="career-portfolio-link" onclick="event.stopPropagation();">${uiIcon("link").outerHTML} Портфолио →</a>` : ""}
        </div>

        <div class="vacancy-card-actions" style="border-top-color:rgba(255,255,255,0.14);margin-top:8px;">
          <button type="button" class="vac-action-btn skip" data-hr-cand-action="skip" title="Пропустить [←]">${uiIcon("close").outerHTML}</button>
          <button type="button" class="vac-action-btn note" data-hr-cand-action="note" title="Пригласить с сообщением [↑]">${uiIcon("loveletter").outerHTML} Пригласить</button>
          <button type="button" class="vac-action-btn like" data-hr-cand-action="like" title="Лайк [→]">${uiIcon("thumb").outerHTML} Лайк</button>
        </div>
      </div>
    `;

    const tapLeft = card.querySelector(".card-tap-left");
    const tapRight = card.querySelector(".card-tap-right");
    const photoImg = card.querySelector(".card-photo-bg");
    const storyBars = card.querySelectorAll(".story-bar");
    const privateOverlay = card.querySelector(".photo-private-overlay");

    const updatePhoto = (idx) => {
      const meta = photosMeta[idx] || { is_private: false };
      photoImg.src = photos[idx];
      storyBars.forEach((b, i) => b.classList.toggle("active", i <= idx));
      if (meta.is_private) {
        photoImg.classList.add("photo-private");
        if (privateOverlay) privateOverlay.style.display = "flex";
      } else {
        photoImg.classList.remove("photo-private");
        if (privateOverlay) privateOverlay.style.display = "none";
      }
    };

    if (tapLeft && tapRight && photos.length > 1) {
      tapLeft.addEventListener("click", (e) => {
        e.stopPropagation();
        let idx = parseInt(card.dataset.photoIndex || "0", 10);
        if (idx > 0) {
          idx--;
          card.dataset.photoIndex = String(idx);
          updatePhoto(idx);
        }
      });
      tapRight.addEventListener("click", (e) => {
        e.stopPropagation();
        let idx = parseInt(card.dataset.photoIndex || "0", 10);
        if (idx < photos.length - 1) {
          idx++;
          card.dataset.photoIndex = String(idx);
          updatePhoto(idx);
        }
      });
    }

    card.querySelectorAll("[data-hr-cand-action]").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        const act = btn.getAttribute("data-hr-cand-action");
        if (act === "note") {
          openCoverNoteModal("hr", cand, card);
        } else if (act === "skip" || act === "like") {
          triggerHrCardAction(cand, act, null, card);
        }
      });
    });

    card.querySelectorAll(".hr-cand-resume-btn").forEach((btn) => {
      btn.addEventListener("pointerdown", (e) => e.stopPropagation());
      btn.addEventListener("touchstart", (e) => e.stopPropagation(), { passive: true });
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        openProtectedResumePdf(
          btn.getAttribute("data-hr-resume-url"),
          btn.getAttribute("data-hr-resume-name") || "resume.pdf"
        );
      });
    });

    return card;
  }

  function initHrCandidateCardDrag(card, cand) {
    let startX = 0;
    let startY = 0;
    let currentX = 0;
    let currentY = 0;
    let isDragging = false;

    const likeStamp = card.querySelector(".like-stamp");
    const nopeStamp = card.querySelector(".nope-stamp");

    function onStart(e) {
      if (hrState.isSwiping) return;
      if (e.target && e.target.closest("button, a")) return;
      isDragging = true;
      startX = e.touches ? e.touches[0].clientX : e.clientX;
      startY = e.touches ? e.touches[0].clientY : e.clientY;
      card.style.transition = "none";
    }

    function onMove(e) {
      if (!isDragging) return;
      const clientX = e.touches ? e.touches[0].clientX : e.clientX;
      const clientY = e.touches ? e.touches[0].clientY : e.clientY;
      currentX = clientX - startX;
      currentY = clientY - startY;
      const rotate = Math.max(-14, Math.min(14, currentX * 0.065));
      card.style.transform = `translate(${currentX}px, ${currentY * 0.4}px) rotate(${rotate}deg)`;
      if (currentX > 35) {
        if (likeStamp) likeStamp.style.opacity = Math.min(1, (currentX - 35) / 80);
        if (nopeStamp) nopeStamp.style.opacity = 0;
      } else if (currentX < -35) {
        if (nopeStamp) nopeStamp.style.opacity = Math.min(1, (-currentX - 35) / 80);
        if (likeStamp) likeStamp.style.opacity = 0;
      } else {
        if (likeStamp) likeStamp.style.opacity = 0;
        if (nopeStamp) nopeStamp.style.opacity = 0;
      }
    }

    function onEnd() {
      if (!isDragging) return;
      isDragging = false;
      const thresholdX = Math.round(Math.min(105, Math.max(75, window.innerWidth * 0.22)));
      if (currentX > thresholdX) {
        triggerHrCardAction(cand, "like", null, card);
      } else if (currentX < -thresholdX) {
        triggerHrCardAction(cand, "skip", null, card);
      } else {
        card.style.transition = "transform 0.26s cubic-bezier(0.16, 1, 0.3, 1)";
        card.style.transform = "translate(0, 0) rotate(0deg)";
        if (likeStamp) likeStamp.style.opacity = 0;
        if (nopeStamp) nopeStamp.style.opacity = 0;
      }
    }

    if (hrDragAbortController) {
      try { hrDragAbortController.abort(); } catch (e) {}
    }
    hrDragAbortController = new AbortController();
    const sig = hrDragAbortController.signal;

    card.addEventListener("touchstart", onStart, { passive: true, signal: sig });
    window.addEventListener("touchmove", onMove, { passive: true, signal: sig });
    window.addEventListener("touchend", onEnd, { signal: sig });
    card.addEventListener("mousedown", onStart, { signal: sig });
    window.addEventListener("mousemove", onMove, { signal: sig });
    window.addEventListener("mouseup", onEnd, { signal: sig });
  }

  async function triggerHrCardAction(cand, action, comment = null, cardEl = null) {
    const candKey = cand && cand.user_id != null ? String(cand.user_id) : "";
    if (hrState.isSwiping || !cand || !candKey || !hrState.activeVacancyId || hrState.swipedIds.has(candKey)) return;
    const currentTop = hrState.feed[hrState.currentIndex];
    if (!currentTop || String(currentTop.user_id) !== candKey) return;

    hrState.isSwiping = true;
    triggerHaptic("medium");
    let removalScheduled = false;

    const deck = document.getElementById("hrCardDeck");
    const activeCard = cardEl || deck?.querySelector(`.swipe-card[data-user-id="${CSS.escape(candKey)}"]`);
    const exitX = action === "like" ? Math.max(520, window.innerWidth + 100) : -Math.max(520, window.innerWidth + 100);

    try {
      const vacId = hrState.activeVacancyId;
      const res = await hrApiFetch(`/api/hr/vacancies/${encodeURIComponent(vacId)}/swipe`, {
        method: "POST",
        body: JSON.stringify({
          candidate_user_id: cand.user_id,
          action: action,
          comment: comment || null,
        }),
      });

      if (res?.code === "QUOTA_EXCEEDED") {
        if (activeCard) {
          activeCard.style.transition = "transform 0.25s ease";
          activeCard.style.transform = "translate(0, 0) rotate(0deg)";
        }
        if (res.quota) {
          hrState.likesQuota = res.quota;
          updateHrQuotasUI();
        }
        showQuotaExceededPrompt("hr", res.detail);
        return;
      }

      if (!res || res._httpOk === false || res.status === "error") {
        if (res?.code !== "ALREADY_SWIPED") {
          if (activeCard) {
            activeCard.style.transition = "transform 0.25s ease";
            activeCard.style.transform = "translate(0, 0) rotate(0deg)";
          }
          showAppToast(feedMessage(res, "Не удалось выполнить действие"));
          return;
        }
      }

      if (res?.quota) {
        hrState.likesQuota = res.quota;
        updateHrQuotasUI();
      }

      hrState.swipedIds.add(candKey);

      if (activeCard) {
        activeCard.style.transition = "transform 0.3s cubic-bezier(0.16, 1, 0.3, 1), opacity 0.25s ease";
        activeCard.style.transform = `translate(${exitX}px, 0) rotate(${exitX * 0.06}deg)`;
        activeCard.style.opacity = "0";
      }

      const expectedFeed = hrState.feed;
      removalScheduled = true;
      setTimeout(() => {
        try {
          if (activeCard) activeCard.remove();
          if (hrState.feed === expectedFeed) {
            const idx = hrState.feed.findIndex((item) => String(item.user_id) === candKey);
            if (idx === hrState.currentIndex) {
              hrState.currentIndex++;
            } else if (idx > hrState.currentIndex) {
              hrState.feed.splice(idx, 1);
            }
            renderHrCandidateCardStack();
          }
        } finally {
          hrState.isSwiping = false;
        }
      }, 240);

      if (res?.is_match && res?.match_id) {
        const activeVac = hrState.vacancies.find((v) => String(v.id) === String(vacId));
        showVacancyMatchModal({
          matchId: res.match_id,
          role: "hr",
          partnerName: cand.name || "Кандидат",
          vacancyTitle: activeVac?.title || "Вакансия",
          partnerAvatar: safeUrl(cand.photos?.[0]) || DEFAULT_FALLBACK_AVATAR,
        });
      }
    } catch (err) {
      if (activeCard) {
        activeCard.style.transition = "transform 0.25s ease";
        activeCard.style.transform = "translate(0, 0) rotate(0deg)";
      }
      showAppToast("Ошибка соединения");
    } finally {
      if (!removalScheduled) {
        hrState.isSwiping = false;
      }
    }
  }

  async function loadHrMatches() {
    const container = document.getElementById("hrMatchesList");
    if (!container) return;
    container.innerHTML = '<div style="text-align:center;padding:30px;color:var(--text-muted);">Загрузка чатов...</div>';

    try {
      const params = new URLSearchParams();
      params.set("role", "hr");
      if (hrState.chatsVacancyFilter) {
        params.set("vacancy_id", hrState.chatsVacancyFilter);
      }
      const res = await hrApiFetch(`/api/vacancy-matches?${params.toString()}`);
      if (!res || res._httpOk === false || res.status === "error") {
        throw new Error(res?.detail || "Не удалось загрузить чаты");
      }

      const items = Array.isArray(res.tariffs)
        ? res.tariffs
        : (Array.isArray(res.items) ? res.items : []);
      hrState.matches = items;
      const totalUnread = items.reduce((sum, m) => sum + (m.unread_count || 0), 0);
      updateHrChatsBadge(totalUnread);

      if (items.length === 0) {
        container.innerHTML = `
          <div style="text-align:center;padding:40px 20px;">
            <div style="font-size:42px;margin-bottom:10px;"><img class="sm-icon" src="/static/webapp/icons/chat.svg" alt="" /></div>
            <h3 style="font-size:17px;font-weight:800;margin-bottom:4px;">Пока нет мэтчей</h3>
            <p style="font-size:13px;color:var(--text-muted);">Свайпайте кандидатов или отвечайте на отклики</p>
          </div>
        `;
        return;
      }

      container.innerHTML = items.map((m) => renderVacancyMatchCardHtml(m, "hr")).join("");
      container.querySelectorAll(".match-item[data-vacancy-match-id]").forEach((el) => {
        el.addEventListener("click", () => {
          const vmId = el.dataset.vacancyMatchId;
          if (vmId) openVacancyChat(vmId, "hr");
        });
      });
    } catch (err) {
      container.innerHTML = `<div style="text-align:center;padding:30px;color:#EF4444;">${escapeHtml(err?.message || "Ошибка загрузки чатов")}</div>`;
    }
  }

  function setupHrListeners() {
    document.getElementById("hrRoleSwitcherBtn")?.addEventListener("click", () => {
      switchAppRole(hrState.activeRole === "hr" ? "student" : "hr");
    });
    document.getElementById("hrExitModeBtn")?.addEventListener("click", () => switchAppRole("student"));
    document.getElementById("hrNavSwitchStudentBtn")?.addEventListener("click", () => switchAppRole("student"));

    document.querySelectorAll("#hrBottomNavWrap .hr-nav-tab-btn[data-hr-tab]").forEach((btn) => {
      btn.addEventListener("click", () => switchHrTab(btn.dataset.hrTab));
    });

    document.getElementById("hrCompanySelect")?.addEventListener("change", (e) => {
      hrState.activeEmployerId = String(e.target.value || "");
      try { localStorage.setItem("studmatch_hr_employer_id", hrState.activeEmployerId); } catch (err) {}
      hrState.vacancies = [];
      hrState.activeVacancyId = "";
      hrState.feed = [];
      hrState.matches = [];
      hrState.chatsVacancyFilter = "";
      switchHrTab(hrState.activeTab || "swipes", true);
    });

    document.getElementById("hrActiveVacancySelect")?.addEventListener("change", (e) => {
      hrState.activeVacancyId = String(e.target.value || "");
      loadHrCandidatesFeed();
    });

    document.getElementById("hrCandFilterToggleBtn")?.addEventListener("click", () => {
      const panel = document.getElementById("hrCandFiltersPanel");
      if (panel) panel.style.display = panel.style.display === "none" ? "flex" : "none";
    });

    const resetHrCandFilters = () => {
      hrState.candFilters = { work_format: "", min_year: "", max_year: "", only_verified: false, min_rating: "", skills_q: "" };
      const wf = document.getElementById("hrFilterWorkFormat");
      const sq = document.getElementById("hrFilterSkillsQ");
      const minY = document.getElementById("hrFilterMinYear");
      const maxY = document.getElementById("hrFilterMaxYear");
      const minR = document.getElementById("hrFilterMinRating");
      const ver = document.getElementById("hrFilterOnlyVerified");
      if (wf) wf.value = "";
      if (sq) sq.value = "";
      if (minY) minY.value = "";
      if (maxY) maxY.value = "";
      if (minR) minR.value = "";
      if (ver) ver.checked = false;
      const panel = document.getElementById("hrCandFiltersPanel");
      if (panel) panel.style.display = "none";
      loadHrCandidatesFeed();
    };

    document.getElementById("hrApplyCandFiltersBtn")?.addEventListener("click", () => {
      hrState.candFilters = {
        work_format: document.getElementById("hrFilterWorkFormat")?.value || "",
        skills_q: document.getElementById("hrFilterSkillsQ")?.value.trim() || "",
        min_year: document.getElementById("hrFilterMinYear")?.value || "",
        max_year: document.getElementById("hrFilterMaxYear")?.value || "",
        min_rating: document.getElementById("hrFilterMinRating")?.value || "",
        only_verified: Boolean(document.getElementById("hrFilterOnlyVerified")?.checked),
      };
      const panel = document.getElementById("hrCandFiltersPanel");
      if (panel) panel.style.display = "none";
      loadHrCandidatesFeed();
    });
    document.getElementById("hrResetCandFiltersBtn")?.addEventListener("click", resetHrCandFilters);
    document.getElementById("hrResetCandFiltersEmptyBtn")?.addEventListener("click", resetHrCandFilters);

    document.getElementById("hrGoCreateVacancyBtn")?.addEventListener("click", () => {
      switchHrTab("vacancies");
      openHrVacancyFormModal();
    });
    document.getElementById("hrCreateVacancyBtn")?.addEventListener("click", () => openHrVacancyFormModal());
    document.getElementById("hrQuotaExpandBtn")?.addEventListener("click", requestHrQuotaExpand);
    document.getElementById("hrOpenBillingBtn")?.addEventListener("click", openHrBillingModal);
    document.getElementById("hrSwipesQuotaReqBtn")?.addEventListener("click", openHrBillingModal);
    document.getElementById("closeHrBillingModalBtn")?.addEventListener("click", closeHrBillingModal);
    document.getElementById("hrBillingCloseFooterBtn")?.addEventListener("click", closeHrBillingModal);
    document.getElementById("hrBillingManualReqBtn")?.addEventListener("click", async () => {
      closeHrBillingModal();
      await requestHrQuotaExpand();
    });

    document.querySelectorAll("#hrVacancyStatusPills .hr-status-pill").forEach((pill) => {
      pill.addEventListener("click", () => {
        document.querySelectorAll("#hrVacancyStatusPills .hr-status-pill").forEach((p) => p.classList.remove("active"));
        pill.classList.add("active");
        hrState.vacancyStatusFilter = pill.dataset.vacStatus || "all";
        renderHrVacanciesList();
      });
    });

    document.getElementById("hrChatsVacancyFilter")?.addEventListener("change", (e) => {
      hrState.chatsVacancyFilter = String(e.target.value || "");
      loadHrMatches();
    });

    // HR Link Modal
    document.getElementById("closeHrLinkModalBtn")?.addEventListener("click", closeHrLinkModal);
    document.querySelectorAll("#hrLinkModal [data-hr-link-tab]").forEach((btn) => {
      btn.addEventListener("click", () => openHrLinkModal(btn.dataset.hrLinkTab));
    });
    document.getElementById("hrLinkCredsSubmitBtn")?.addEventListener("click", linkHrByCredentials);
    document.getElementById("hrLinkInviteSubmitBtn")?.addEventListener("click", () => linkHrByInvite());
    document.getElementById("hrLinkRegisterSubmitBtn")?.addEventListener("click", submitHrRegistration);

    // HR Vacancy Form Modal
    document.getElementById("closeHrVacFormModalBtn")?.addEventListener("click", closeHrVacancyFormModal);
    document.getElementById("hrVacFormSubmitBtn")?.addEventListener("click", () => saveHrVacancyForm(false));
    document.getElementById("hrVacFormDraftBtn")?.addEventListener("click", () => saveHrVacancyForm(true));
  }

  // ─── Deep-Link Handlers (vacancy_ / hr_vac_ / vchat_ / hr_invite_) ───
  async function handleVacancyDeepLink(vacId) {
    if (hrState.activeRole === "hr") switchAppRole("student");
    currentCareerView = "vacancies";
    switchTab("explore", true);
    await setMode("career", false);
    await loadVacanciesFeed(vacId);
  }

  async function handleHrVacancyDeepLink(vacId) {
    const profiles = Array.isArray(state.currentUser?.hr_profiles) ? state.currentUser.hr_profiles : [];
    if (profiles.length === 0) {
      openHrLinkModal("creds");
      showAppToast("Привяжите HR-аккаунт для просмотра кандидатов по вакансии");
      return;
    }
    if (vacId && profiles.length > 1) {
      const currentEmpId = getEffectiveEmployerId();
      const ordered = [
        ...profiles.filter((p) => String(p.employer_id) === String(currentEmpId)),
        ...profiles.filter((p) => String(p.employer_id) !== String(currentEmpId)),
      ];
      for (const hp of ordered) {
        try {
          const empIdStr = String(hp.employer_id);
          const res = await apiFetch("/api/hr/vacancies", {
            headers: { "X-Employer-Id": empIdStr },
          });
          const items = Array.isArray(res?.items) ? res.items : [];
          if (items.some((v) => String(v.id) === String(vacId))) {
            hrState.activeEmployerId = empIdStr;
            try { localStorage.setItem("studmatch_hr_employer_id", empIdStr); } catch (e) {}
            break;
          }
        } catch (e) {}
      }
    }
    hrState.activeVacancyId = vacId ? String(vacId) : "";
    hrState.activeTab = "swipes";
    switchAppRole("hr");
  }

  async function handleVacancyChatDeepLink(matchId) {
    const profiles = Array.isArray(state.currentUser?.hr_profiles) ? state.currentUser.hr_profiles : [];
    if (profiles.length > 0) {
      const currentEmpId = getEffectiveEmployerId();
      const ordered = [
        ...profiles.filter((p) => String(p.employer_id) === String(currentEmpId)),
        ...profiles.filter((p) => String(p.employer_id) !== String(currentEmpId)),
      ];
      for (const hp of ordered) {
        try {
          const empIdStr = String(hp.employer_id);
          const hrRes = await apiFetch("/api/vacancy-matches?role=hr", {
            headers: { "X-Employer-Id": empIdStr },
          });
          const hrList = Array.isArray(hrRes?.items) ? hrRes.items : [];
          if (hrList.some((m) => String(m.id) === String(matchId))) {
            hrState.activeEmployerId = empIdStr;
            try { localStorage.setItem("studmatch_hr_employer_id", empIdStr); } catch (e) {}
            hrState.activeTab = "chats";
            switchAppRole("hr");
            openVacancyChat(matchId, "hr");
            return;
          }
        } catch (e) {}
      }
    }
    openVacancyChat(matchId, "candidate");
  }

  async function handleHrInviteDeepLink(inviteToken) {
    if (state.token) {
      const ok = await linkHrByInvite(inviteToken);
      if (ok) return;
    }
    openHrLinkModal("invite", inviteToken);
  }

  document.addEventListener("DOMContentLoaded", () => {
    try {
      loadPreferences();
      systemDark.addEventListener('change', applyTheme);
      reducedMotion.addEventListener('change', applyTheme);
      tg?.onEvent?.('themeChanged', applyTheme);
    } catch (e) {
      console.warn("Theme init error:", e);
    }

    try {
      const savedMode = localStorage.getItem("studmatch_mode");
      if (savedMode && ["dating", "career", "projects"].includes(savedMode)) {
        updateModeButtons(savedMode);
        document.body.classList.toggle("career-theme", savedMode === "career");
        document.body.classList.toggle("projects-theme", savedMode === "projects");
        if (savedMode === "projects") {
          const projectsSubnav = document.getElementById("projectsSubnavToggle");
          if (projectsSubnav) projectsSubnav.style.display = "flex";
        } else if (savedMode === "career") {
          const careerSubnav = document.getElementById("careerSubnavToggle");
          if (careerSubnav) careerSubnav.style.display = "flex";
        }
      }
    } catch (e) {}

    setupNavigation();
    setupCareerListeners();
    setupVacancyListeners();
    setupHrListeners();
    setupProjectsListeners();
    setupThemeListeners();
    setupMaintenanceListeners();
    setupHallOfFameListeners();
    setupShopListeners();
    setupStreakListeners();
    initDesktopKeyboardNavigation();
    if (window.MAINTENANCE_DATA) {
      updateMaintenanceUI(window.MAINTENANCE_DATA);
    }
    authenticateUser().then(() => {
      loadShopData(false);
      recoverPayments();
      loadStreakHubData(false);
    });
  });
})();