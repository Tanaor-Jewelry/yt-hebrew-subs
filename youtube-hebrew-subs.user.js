// ==UserScript==
// @name         כתוביות עברית ליוטיוב
// @namespace    yt-hebrew-subs
// @version      1.0.0
// @description  מציג כתוביות בעברית (מתורגמות מראש) מעל נגן יוטיוב, מסונכרנות לזמן הווידאו.
// @match        https://www.youtube.com/*
// @match        https://m.youtube.com/*
// @grant        GM_xmlhttpRequest
// @connect      raw.githubusercontent.com
// @run-at       document-idle
// @noframes
// @updateURL    https://raw.githubusercontent.com/Tanaor-Jewelry/yt-hebrew-subs/main/youtube-hebrew-subs.user.js
// @downloadURL  https://raw.githubusercontent.com/Tanaor-Jewelry/yt-hebrew-subs/main/youtube-hebrew-subs.user.js
// ==/UserScript==

/* Notes:
 * - YouTube enforces Trusted Types: this script never uses innerHTML/outerHTML/insertAdjacentHTML.
 *   All DOM is built with createElement + textContent.
 * - YouTube is a single-page app: the video changes without a page load, so the URL is polled
 *   (plus YouTube's own navigation events) and subtitles are reloaded when the video ID changes.
 */
(function () {
  'use strict';

  const SUBS_BASE = 'https://raw.githubusercontent.com/Tanaor-Jewelry/yt-hebrew-subs/main/subs/';
  const STORE_KEY = 'ytHebSubsEnabled';
  const MSG_MISSING = 'אין תרגום לסרטון הזה עדיין';
  const MSG_ERROR = 'שגיאה בטעינת התרגום. בדוק חיבור לאינטרנט';

  const state = {
    videoId: null,
    cues: null,
    status: 'idle', // idle | loading | ready | missing | error
    enabled: readEnabled(),
    video: null,
    player: null,
    ui: null,
    lastText: null,
    reqToken: 0,
    toastTimer: 0,
  };

  // ---------- storage ----------
  function readEnabled() {
    try { return localStorage.getItem(STORE_KEY) !== '0'; } catch (e) { return true; }
  }
  function writeEnabled() {
    try { localStorage.setItem(STORE_KEY, state.enabled ? '1' : '0'); } catch (e) { /* ignore */ }
  }

  // ---------- video ID ----------
  function getVideoIdFromUrl() {
    let u;
    try { u = new URL(location.href); } catch (e) { return null; }
    if (u.pathname === '/watch') {
      const v = u.searchParams.get('v');
      return v && /^[\w-]{11}$/.test(v) ? v : null;
    }
    const m = u.pathname.match(/^\/(?:shorts|live|embed)\/([\w-]{11})/);
    return m ? m[1] : null;
  }

  // ---------- network ----------
  function httpGet(url) {
    return new Promise(function (resolve, reject) {
      if (typeof GM_xmlhttpRequest === 'function') {
        GM_xmlhttpRequest({
          method: 'GET',
          url: url,
          timeout: 20000,
          onload: function (r) { resolve({ status: r.status, text: r.responseText }); },
          onerror: function () { reject(new Error('network')); },
          ontimeout: function () { reject(new Error('timeout')); },
        });
      } else {
        fetch(url, { cache: 'no-store' })
          .then(function (r) { return r.text().then(function (t) { resolve({ status: r.status, text: t }); }); })
          .catch(reject);
      }
    });
  }

  const cache = new Map(); // videoId -> cues[] (only successful loads are cached)

  function normalizeCues(list) {
    if (!Array.isArray(list)) return [];
    return list
      .filter(function (c) {
        return c && typeof c.text === 'string' && isFinite(c.start) && isFinite(c.end) && c.end > c.start;
      })
      .map(function (c) { return { start: +c.start, end: +c.end, text: c.text }; })
      .sort(function (a, b) { return a.start - b.start; });
  }

  async function loadSubs(id) {
    const token = ++state.reqToken;
    state.cues = null;
    state.status = 'loading';
    hideToast();
    render(true);

    let cues = cache.get(id) || null;
    let status = cues ? 'ready' : 'error';
    if (!cues) {
      try {
        // cache-buster per minute so a freshly published translation shows up quickly
        const r = await httpGet(SUBS_BASE + id + '.json?m=' + Math.floor(Date.now() / 60000));
        if (r.status === 200) {
          cues = normalizeCues(JSON.parse(r.text).cues);
          cache.set(id, cues);
          status = 'ready';
        } else if (r.status === 404) {
          status = 'missing';
        }
      } catch (e) {
        status = 'error';
      }
    }
    if (token !== state.reqToken) return; // user already moved to another video
    state.cues = cues;
    state.status = status;
    if (status === 'missing') showToast(MSG_MISSING);
    else if (status === 'error') showToast(MSG_ERROR);
    render(true);
  }

  // ---------- cue lookup ----------
  function findCue(cues, t) {
    let lo = 0, hi = cues.length - 1, idx = -1;
    while (lo <= hi) {
      const mid = (lo + hi) >> 1;
      if (cues[mid].start <= t) { idx = mid; lo = mid + 1; } else { hi = mid - 1; }
    }
    return idx >= 0 && t < cues[idx].end ? idx : -1;
  }

  // ---------- UI ----------
  function el(tag, id, styles) {
    const e = document.createElement(tag);
    if (id) e.id = id;
    if (styles) Object.assign(e.style, styles);
    return e;
  }

  function buildUI() {
    const overlay = el('div', 'yths-overlay', {
      position: 'absolute', left: '0', right: '0', bottom: '12%',
      display: 'flex', justifyContent: 'center', pointerEvents: 'none',
      zIndex: '59', padding: '0 4%', boxSizing: 'border-box',
    });
    overlay.setAttribute('dir', 'rtl');
    overlay.setAttribute('lang', 'he');

    const line = el('div', 'yths-line', {
      display: 'none', maxWidth: '100%', textAlign: 'center', whiteSpace: 'pre-line',
      unicodeBidi: 'plaintext', direction: 'rtl', color: '#fff',
      background: 'rgba(8,8,8,0.78)', borderRadius: '6px', padding: '0.15em 0.5em',
      lineHeight: '1.35', fontFamily: 'Arial, "Noto Sans Hebrew", "Rubik", sans-serif',
      fontWeight: '500', textShadow: '0 1px 2px rgba(0,0,0,0.8)', fontSize: '16px',
    });
    overlay.appendChild(line);

    const btn = el('button', 'yths-btn', {
      position: 'absolute', top: '8px', left: '50%', transform: 'translateX(-50%)',
      zIndex: '61', border: '1px solid rgba(255,255,255,0.6)', borderRadius: '14px',
      padding: '2px 10px', fontSize: '13px', lineHeight: '20px', cursor: 'pointer',
      fontFamily: 'Arial, sans-serif', color: '#fff', touchAction: 'manipulation',
    });
    btn.type = 'button';
    btn.setAttribute('aria-label', 'הפעלה וכיבוי של כתוביות בעברית');
    // keep taps on the button from reaching YouTube's player (play/pause, show controls)
    ['pointerdown', 'pointerup', 'mousedown', 'mouseup', 'touchstart', 'touchend', 'dblclick'].forEach(function (ev) {
      btn.addEventListener(ev, function (e) { e.stopPropagation(); }, { passive: true });
    });
    btn.addEventListener('click', function (e) {
      e.preventDefault();
      e.stopPropagation();
      state.enabled = !state.enabled;
      writeEnabled();
      updateButton();
      render(true);
      if (state.enabled && state.status === 'missing') showToast(MSG_MISSING);
    });

    const toast = el('div', 'yths-toast', {
      position: 'absolute', top: '40px', left: '50%', transform: 'translateX(-50%)',
      zIndex: '62', display: 'none', pointerEvents: 'none', direction: 'rtl',
      background: 'rgba(20,20,20,0.88)', color: '#fff', borderRadius: '8px',
      padding: '6px 12px', fontSize: '14px', fontFamily: 'Arial, sans-serif', whiteSpace: 'nowrap',
    });
    toast.setAttribute('dir', 'rtl');

    return { overlay: overlay, line: line, btn: btn, toast: toast };
  }

  function updateButton() {
    const b = state.ui && state.ui.btn;
    if (!b) return;
    b.textContent = state.enabled ? 'עב ✓' : 'עב ✕';
    b.setAttribute('aria-pressed', state.enabled ? 'true' : 'false');
    b.style.background = state.enabled ? 'rgba(30,110,230,0.85)' : 'rgba(0,0,0,0.55)';
    b.style.opacity = state.enabled ? '0.9' : '0.7';
  }

  function showToast(msg) {
    if (!state.ui || !state.enabled) return;
    const t = state.ui.toast;
    t.textContent = msg;
    t.style.display = 'block';
    clearTimeout(state.toastTimer);
    state.toastTimer = setTimeout(hideToast, 4000);
  }
  function hideToast() {
    clearTimeout(state.toastTimer);
    if (state.ui) state.ui.toast.style.display = 'none';
  }

  function findVideo() {
    return document.querySelector('#movie_player video.html5-main-video') ||
      document.querySelector('.html5-video-player video') ||
      document.querySelector('video.html5-main-video') ||
      document.querySelector('video');
  }

  // Put the UI inside the player; in fullscreen, make sure it lives inside the fullscreen element.
  function ensureUI() {
    const video = findVideo();
    if (!video) return;
    const player = video.closest('.html5-video-player') || video.parentElement;
    if (!player) return;
    if (!state.ui) { state.ui = buildUI(); updateButton(); }

    let host = player;
    const fs = document.fullscreenElement || document.webkitFullscreenElement;
    if (fs && fs.tagName !== 'VIDEO' && !fs.contains(player)) host = fs;

    const ui = state.ui;
    if (ui.overlay.parentNode !== host) {
      if (host !== player && getComputedStyle(host).position === 'static') host.style.position = 'relative';
      host.appendChild(ui.overlay);
      host.appendChild(ui.btn);
      host.appendChild(ui.toast);
    }
    state.video = video;
    state.player = player;

    // font size follows the player size (small portrait player vs. fullscreen landscape)
    const w = host.clientWidth || 400, h = host.clientHeight || 225;
    const size = Math.max(14, Math.min(30, w * 0.045, h * 0.075));
    const px = size.toFixed(1) + 'px';
    if (ui.line.style.fontSize !== px) ui.line.style.fontSize = px;
  }

  function isAdShowing() {
    return !!(state.player && state.player.classList.contains('ad-showing'));
  }

  function render(force) {
    const ui = state.ui;
    if (!ui) return;
    let text = '';
    const v = state.video;
    if (state.enabled && state.cues && v && !isAdShowing()) {
      const i = findCue(state.cues, v.currentTime);
      if (i >= 0) text = state.cues[i].text;
    }
    if (force || text !== state.lastText) {
      ui.line.textContent = text;
      ui.line.style.display = text ? 'block' : 'none';
      state.lastText = text;
    }
  }

  // ---------- main loops ----------
  function checkNavigation() {
    const id = getVideoIdFromUrl();
    // no ID in URL (e.g. desktop miniplayer on the home page): keep the current subtitles
    if (id && id !== state.videoId) {
      state.videoId = id;
      loadSubs(id);
    }
    ensureUI();
  }

  function frame() {
    render(false);
    requestAnimationFrame(frame);
  }

  ['yt-navigate-finish', 'yt-page-data-updated', 'state-navigateend', 'popstate'].forEach(function (ev) {
    window.addEventListener(ev, function () { setTimeout(checkNavigation, 0); }, true);
  });
  document.addEventListener('fullscreenchange', function () { ensureUI(); render(true); });
  document.addEventListener('webkitfullscreenchange', function () { ensureUI(); render(true); });
  // seeking while paused: render immediately (rAF also covers it)
  document.addEventListener('seeked', function () { render(true); }, true);

  setInterval(checkNavigation, 400);
  checkNavigation();
  requestAnimationFrame(frame);
})();
