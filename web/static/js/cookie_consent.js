(function () {
  "use strict";

  var COOKIE_NAME = "studmatch_cookie_consent";
  var CONSENT_VERSION = 1;
  var MAX_AGE_SECONDS = 60 * 60 * 24 * 365; // 365 дней
  var FUNCTIONAL_STORAGE_KEYS = [
    "studmatch_hr_theme",
    "studmatch_notifications",
    "studmatch_sidebar_collapsed",
    "maintenance_modal_seen"
  ];

  var metrikaLoaded = false;

  function readRawCookie(name) {
    var prefix = name + "=";
    var parts = document.cookie ? document.cookie.split(";") : [];
    for (var i = 0; i < parts.length; i++) {
      var item = parts[i].trim();
      if (item.indexOf(prefix) === 0) {
        return item.substring(prefix.length);
      }
    }
    return null;
  }

  function writeConsentCookie(payload) {
    var encoded = encodeURIComponent(JSON.stringify(payload));
    var attrs = [
      COOKIE_NAME + "=" + encoded,
      "Path=/",
      "Max-Age=" + MAX_AGE_SECONDS,
      "SameSite=Lax"
    ];
    if (window.location.protocol === "https:") {
      attrs.push("Secure");
    }
    document.cookie = attrs.join("; ");
  }

  function deleteCookieByPrefix(prefix) {
    var parts = document.cookie ? document.cookie.split(";") : [];
    var host = window.location.hostname;
    var hostParts = host.split(".");
    var domains = [""];
    if (hostParts.length >= 2) {
      domains.push("." + hostParts.slice(-2).join("."));
      domains.push("." + host);
    }

    for (var i = 0; i < parts.length; i++) {
      var rawName = parts[i].split("=")[0].trim();
      if (rawName.indexOf(prefix) === 0) {
        for (var d = 0; d < domains.length; d++) {
          var domAttr = domains[d] ? "; Domain=" + domains[d] : "";
          document.cookie = rawName + "=; Path=/" + domAttr + "; Max-Age=0; SameSite=Lax";
        }
      }
    }
  }

  function getSavedConsent() {
    var raw = readRawCookie(COOKIE_NAME);
    if (!raw) return null;
    try {
      var parsed = JSON.parse(decodeURIComponent(raw));
      if (!parsed || typeof parsed !== "object") return null;
      return {
        v: Number(parsed.v || CONSENT_VERSION),
        necessary: true,
        functional: Boolean(parsed.functional),
        analytics: Boolean(parsed.analytics),
        updatedAt: parsed.updatedAt || null
      };
    } catch (e) {
      return null;
    }
  }

  function getEffectiveConsent() {
    return getSavedConsent() || {
      v: CONSENT_VERSION,
      necessary: true,
      functional: false,
      analytics: false,
      updatedAt: null
    };
  }

  function getMetrikaId() {
    var script = document.getElementById("smCookieScript");
    if (!script) return "";
    var raw = (script.getAttribute("data-ym-id") || "").trim();
    return /^[0-9]{4,16}$/.test(raw) ? raw : "";
  }

  function loadYandexMetrikaIfConfigured() {
    if (metrikaLoaded) return;
    var ymId = getMetrikaId();
    if (!ymId) return;
    metrikaLoaded = true;

    (function (m, e, t, r, i, k, a) {
      m[i] = m[i] || function () { (m[i].a = m[i].a || []).push(arguments); };
      m[i].l = 1 * new Date();
      for (var j = 0; j < document.scripts.length; j++) {
        if (document.scripts[j].src === r) return;
      }
      k = e.createElement(t);
      a = e.getElementsByTagName(t)[0];
      k.async = 1;
      k.src = r;
      if (a && a.parentNode) {
        a.parentNode.insertBefore(k, a);
      } else {
        document.head.appendChild(k);
      }
    })(window, document, "script", "https://mc.yandex.ru/metrika/tag.js", "ym");

    try {
      window.ym(Number(ymId), "init", {
        clickmap: true,
        trackLinks: true,
        accurateTrackBounce: true,
        webvisor: false
      });
    } catch (e) {
      // Ignore initialization errors when offline/blocked
    }
  }

  function cleanupOptionalStorage(consent) {
    if (!consent.functional) {
      try {
        for (var i = 0; i < FUNCTIONAL_STORAGE_KEYS.length; i++) {
          window.localStorage.removeItem(FUNCTIONAL_STORAGE_KEYS[i]);
          window.sessionStorage.removeItem(FUNCTIONAL_STORAGE_KEYS[i]);
        }
      } catch (e) {
        // Storage may be restricted
      }
    }
    if (!consent.analytics) {
      deleteCookieByPrefix("_ym_");
      deleteCookieByPrefix("yandexuid");
    }
  }

  function applyConsent(consent) {
    if (consent.analytics) {
      loadYandexMetrikaIfConfigured();
    }
    cleanupOptionalStorage(consent);

    try {
      window.dispatchEvent(new CustomEvent("studmatch:cookie-consent-updated", { detail: consent }));
    } catch (e) {
      // IE/legacy fallback unnecessary
    }
  }

  function formatTimestamp(iso) {
    if (!iso) return "Выбор ещё не сохранён";
    try {
      var dt = new Date(iso);
      return "Сохранено: " + dt.toLocaleString("ru-RU", {
        day: "2-digit",
        month: "2-digit",
        year: "numeric",
        hour: "2-digit",
        minute: "2-digit"
      });
    } catch (e) {
      return "Настройки сохранены";
    }
  }

  function showToast(message) {
    var toast = document.getElementById("smCookieToast");
    if (!toast) return;
    toast.textContent = message;
    toast.classList.add("sm-show");
    clearTimeout(toast._hideTimer);
    toast._hideTimer = setTimeout(function () {
      toast.classList.remove("sm-show");
    }, 2600);
  }

  function hideBanner() {
    var banner = document.getElementById("smCookieBanner");
    if (banner) {
      banner.classList.remove("sm-visible");
      banner.setAttribute("aria-hidden", "true");
    }
  }

  function showBanner() {
    var banner = document.getElementById("smCookieBanner");
    if (banner) {
      banner.setAttribute("aria-hidden", "false");
      banner.classList.add("sm-visible");
    }
  }

  function syncModalInputs() {
    var current = getEffectiveConsent();
    var funcInput = document.getElementById("smCookieFunctional");
    var analyticsInput = document.getElementById("smCookieAnalytics");
    var statusEl = document.getElementById("smCookieSavedStatus");

    if (funcInput) funcInput.checked = Boolean(current.functional);
    if (analyticsInput) analyticsInput.checked = Boolean(current.analytics);
    if (statusEl) statusEl.textContent = formatTimestamp(current.updatedAt);
  }

  function openModal() {
    var modal = document.getElementById("smCookieModal");
    if (!modal) return;
    syncModalInputs();
    modal.classList.add("sm-open");
    modal.setAttribute("aria-hidden", "false");
    document.body.style.overflow = "hidden";
    var closeBtn = document.getElementById("smCookieModalClose");
    if (closeBtn) closeBtn.focus();
  }

  function closeModal() {
    var modal = document.getElementById("smCookieModal");
    if (!modal) return;
    modal.classList.remove("sm-open");
    modal.setAttribute("aria-hidden", "true");
    document.body.style.overflow = "";
  }

  function savePreferences(prefs, silent) {
    var payload = {
      v: CONSENT_VERSION,
      necessary: true,
      functional: Boolean(prefs && prefs.functional),
      analytics: Boolean(prefs && prefs.analytics),
      updatedAt: new Date().toISOString()
    };
    writeConsentCookie(payload);
    applyConsent(payload);
    hideBanner();
    closeModal();
    if (!silent) {
      showToast("Настройки cookies сохранены");
    }
    return payload;
  }

  function acceptAll() {
    return savePreferences({ functional: true, analytics: true });
  }

  function rejectOptional() {
    return savePreferences({ functional: false, analytics: false });
  }

  function init() {
    var saved = getSavedConsent();
    if (saved) {
      applyConsent(saved);
    } else {
      // Не показываем веб-баннер внутри Telegram Mini App WebView
      var isTgWebApp = Boolean(window.Telegram && window.Telegram.WebApp && window.Telegram.WebApp.initData);
      if (!isTgWebApp) {
        showBanner();
      }
    }

    // Привязка всех кнопок/ссылок «Управление cookies» на странице
    document.addEventListener("click", function (event) {
      var trigger = event.target && event.target.closest ? event.target.closest("[data-open-cookie-settings]") : null;
      if (trigger) {
        event.preventDefault();
        openModal();
      }
    });

    var btnBannerAccept = document.getElementById("smCookieBannerAccept");
    var btnBannerNecessary = document.getElementById("smCookieBannerNecessary");
    var btnBannerSettings = document.getElementById("smCookieBannerSettings");

    if (btnBannerAccept) btnBannerAccept.addEventListener("click", acceptAll);
    if (btnBannerNecessary) btnBannerNecessary.addEventListener("click", rejectOptional);
    if (btnBannerSettings) btnBannerSettings.addEventListener("click", openModal);

    var modal = document.getElementById("smCookieModal");
    var btnClose = document.getElementById("smCookieModalClose");
    var btnReject = document.getElementById("smCookieModalReject");
    var btnSave = document.getElementById("smCookieModalSave");
    var btnAcceptAll = document.getElementById("smCookieModalAcceptAll");

    if (btnClose) btnClose.addEventListener("click", closeModal);
    if (btnReject) btnReject.addEventListener("click", rejectOptional);
    if (btnAcceptAll) btnAcceptAll.addEventListener("click", acceptAll);
    if (btnSave) {
      btnSave.addEventListener("click", function () {
        var funcInput = document.getElementById("smCookieFunctional");
        var analyticsInput = document.getElementById("smCookieAnalytics");
        savePreferences({
          functional: Boolean(funcInput && funcInput.checked),
          analytics: Boolean(analyticsInput && analyticsInput.checked)
        });
      });
    }

    if (modal) {
      modal.addEventListener("click", function (event) {
        if (event.target === modal) {
          closeModal();
        }
      });
    }

    document.addEventListener("keydown", function (event) {
      if (event.key === "Escape") {
        var m = document.getElementById("smCookieModal");
        if (m && m.classList.contains("sm-open")) {
          closeModal();
        }
      }
    });
  }

  window.StudMatchCookies = {
    open: openModal,
    close: closeModal,
    getConsent: getEffectiveConsent,
    hasConsent: function (category) {
      if (category === "necessary") return true;
      var c = getEffectiveConsent();
      return Boolean(c[category]);
    },
    save: savePreferences,
    acceptAll: acceptAll,
    rejectOptional: rejectOptional
  };

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init);
  } else {
    init();
  }
})();
