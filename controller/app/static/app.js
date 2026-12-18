/* smart-scan Weboberfläche (Alpine.js) */

const STATE_LABELS = {
  pending: 'Wartet auf Scanner', scanning: 'Scannt', uploading: 'Überträgt', queued: 'In Warteschlange',
  processing: 'Verarbeitung', delivering: 'Ablage', done: 'Fertig', partial: 'Teilweise abgelegt',
  failed: 'Fehler', cancelled: 'Abgebrochen', review: 'Wartet auf Prüfung',
};
const STEP_LABELS = {
  create: 'Angelegt', pending: 'Auftrag gesendet', scanning: 'Scannen', uploading: 'Übertragen', queued: 'Warteschlange',
  download: 'Seiten laden', analyse: 'Leerseiten-Erkennung', pdf: 'PDF erstellen', ocr: 'OCR',
  delivery: 'Ablage', done: 'Abgeschlossen', retention: 'Aufbewahrung', review: 'Prüfen',
};
const COLOR_LABELS = { auto: 'Automatisch (je Seite)', bw: 'Schwarz/Weiß (empfohlen für Text)', gray: 'Graustufen', color: 'Farbe',
  lineart: 'Hardware-Lineart (Scanner binarisiert)', halftone: 'Halbton (Raster)' };
const COMPRESSION_LABELS = { normal: 'Normal', klein: 'Klein', minimal: 'Minimal' };
const COMPRESSION_HINTS = {
  normal: 'Verlustfrei optimiert, S/W-Seiten als JBIG2. JPEG-Qualität wie eingestellt.',
  klein: 'Farb- und Graustufenseiten stärker komprimiert (JPEG-Qualität 65). Am Bildschirm kaum Unterschied.',
  minimal: 'Zusätzlich Farb-/Graustufenseiten auf 200 dpi (JPEG 50). Für Archiv und Mailversand; Fotos verlieren Details.',
};
const COLOR_HINTS = {
  auto: 'Scannt in Farbe; je Seite Farbe nur bei Logo, Stempel, Textmarker oder Foto – sonst Graustufen oder S/W. Kleinste Dateien.',
  bw: 'Graustufen-Scan, der Processor wandelt in S/W um: beste OCR, kein Durchscheinen.',
  gray: 'Fotos, Bleistift, Stempel – Abstufungen bleiben erhalten.',
  color: 'Farbige Dokumente, Logos, Textmarker.',
  lineart: 'Scanner wandelt selbst in S/W um – Lochungen erscheinen schwarz.',
  halftone: 'Scanner rastert selbst (ht-type: Diffusion/Dither). OCR schlechter.',
};
const FILENAME_TEMPLATES = [
  { label: 'Datum + Uhrzeit + Profil', t: '{date}_{time}_{profile}' },
  { label: 'Datum + erste Textzeile', t: '{date}_{title:.50}' },
  { label: 'Ordner je Monat', t: '{year}/{month}/{date}_{title:.40}' },
  { label: 'Fortlaufende Nummer', t: '{now:%Y%m%d}_{scanner}_{seq:05d}' },
];
const DUPLEX_LABELS = { auto: 'Automatisch erkennen, ob die Rückseite beschrieben ist',
  duplex: 'Immer beidseitig (alle Seiten behalten)', simplex: 'Nur Vorderseite' };

const ICONS = {
  home: 'M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6H9v6H4a1 1 0 0 1-1-1z',
  activity: 'M3 12h4l3-8 4 16 3-8h4',
  scanner: 'M6 9V4h12v5M4 9h16a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1v-6a1 1 0 0 1 1-1zM7 17v3h10v-3M7 13h.01',
  sliders: 'M4 6h9M17 6h3M4 12h3M11 12h9M4 18h11M19 18h1M15 4v4M9 10v4M17 16v4',
  cloud: 'M7 18a5 5 0 1 1 1-9.9A6 6 0 0 1 19.5 11 3.5 3.5 0 0 1 18 18zM12 11v5M9.5 13.5 12 11l2.5 2.5',
  gear: 'M12 9a3 3 0 1 1 0 6 3 3 0 0 1 0-6zM12 2v3M12 19v3M2 12h3M19 12h3M4.9 4.9 7 7M17 17l2.1 2.1M4.9 19.1 7 17M17 7l2.1-2.1',
  plus: 'M12 5v14M5 12h14', edit: 'M4 20h4L19 9l-4-4L4 16zM13.5 6.5l4 4', check: 'M5 12l5 5L20 7', x: 'M6 6l12 12M18 6 6 18',
  info: 'M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM12 16v-5M12 8h.01',
  terminal: 'M4 5h16v14H4zM8 10l2 2-2 2M12 14h4',
  search: 'M11 18a7 7 0 1 0 0-14 7 7 0 0 0 0 14zM20 20l-3.5-3.5',
  user: 'M20 21a8 8 0 0 0-16 0M12 13a5 5 0 1 0 0-10 5 5 0 0 0 0 10z',
  shield: 'M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z',
  plug: 'M9 2v6M15 2v6M6 8h12v4a6 6 0 0 1-12 0zM12 18v4',
  key: 'M15 7a4 4 0 1 1-3.6 5.7L3 21v-3h3v-3h3l2.4-2.4A4 4 0 0 1 15 7zM16 8h.01',
  lock: 'M6 11h12v10H6zM8 11V7a4 4 0 0 1 8 0v4',
  tag: 'M3 3h8l10 10-8 8L3 11zM7.5 7.5h.01',
  gauge: 'M12 14l4-4M3.5 18a9 9 0 1 1 17 0M12 14a.5.5 0 1 0 0 .01',
  send: 'M4 12 20 4l-4 16-4-7zM12 13l8-9',
  gripV: 'M9 6h.01M15 6h.01M9 12h.01M15 12h.01M9 18h.01M15 18h.01',
  cpu: 'M7 7h10v10H7zM10 10h4v4h-4zM9 3v4M15 3v4M9 17v4M15 17v4M3 9h4M3 15h4M17 9h4M17 15h4',
  grip: 'M8 9h.01M12 9h.01M16 9h.01M8 15h.01M12 15h.01M16 15h.01', play: 'M7 4v16l13-8z', pin: 'M12 17v5M5 17h14l-2-5V4H7v8z',
  trash: 'M4 7h16M10 11v6M14 11v6M6 7l1 13h10l1-13M9 7V4h6v3', copy: 'M9 9h11v11H9zM5 15V4h11', chevronDown: 'M6 9l6 6 6-6',
  globe: 'M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18M3.5 9h17M3.5 15h17M12 3c-2.8 2.6-4 5.6-4 9s1.2 6.4 4 9M12 3c2.8 2.6 4 5.6 4 9s-1.2 6.4-4 9',
  layers: 'M12 3l9 4.5-9 4.5-9-4.5zM3 12l9 4.5 9-4.5M3 16.5l9 4.5 9-4.5',
  chevronLeft: 'M15 6l-6 6 6 6', chevronRight: 'M9 6l6 6-6 6', logout: 'M15 4h4v16h-4M10 8l-4 4 4 4M6 12h10',
  sun: 'M12 8a4 4 0 1 1 0 8 4 4 0 0 1 0-8zM12 2v2M12 20v2M2 12h2M20 12h2M5 5l1.5 1.5M17.5 17.5 19 19M5 19l1.5-1.5M17.5 6.5 19 5',
  moon: 'M20 14A8 8 0 0 1 10 4a8 8 0 1 0 10 10z', auto: 'M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 3v18', download: 'M12 4v11M7 10l5 5 5-5M5 20h14', upload: 'M12 20V9M7 14l5-5 5 5M5 4h14',
  refresh: 'M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7', doc: 'M7 3h7l5 5v13H7zM14 3v5h5', power: 'M12 3v8M6.3 7.5a8 8 0 1 0 11.4 0',
  undo: 'M9 14 4 9l5-5M4 9h11a5 5 0 0 1 0 10h-3',
  rotL: 'M3 12a9 9 0 1 0 3-6.7L3 8M3 3v5h5', rotR: 'M21 12a9 9 0 1 1-3-6.7L21 8M21 3v5h-5',
  grip: 'M9 6h.01M15 6h.01M9 12h.01M15 12h.01M9 18h.01M15 18h.01',
  scissors: 'M6 9a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM6 21a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM20 4 8.1 15.9M14.5 14.5 20 20M8.1 8.1 12 12', layout: 'M4 4h7v7H4zM13 4h7v4h-7zM13 10h7v10h-7zM4 13h7v7H4z',
  bolt: 'M13 2 4 14h7l-1 8 9-12h-7z', bug: 'M8 9h8v6a4 4 0 0 1-8 0zM12 9V6M9 5l1.5 1.5M15 5l-1.5 1.5M4 12h4M16 12h4M5 18l3-1.5M19 18l-3-1.5',
  key: 'M14 10a4 4 0 1 1-1.2-2.8L21 15v3h-3v-2h-2v-2h-2z', server: 'M4 4h16v6H4zM4 14h16v6H4zM8 7h.01M8 17h.01',
  stop: 'M7 7h10v10H7z', eye: 'M2 12s4-7 10-7 10 7 10 7-4 7-10 7S2 12 2 12zM12 9a3 3 0 1 1 0 6 3 3 0 0 1 0-6z',
};
function ic(name, cls = '') {
  return `<svg class="i ${cls}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${ICONS[name] || ''}"/></svg>`;
}
const NAV = [
  { id: 'dashboard', label: 'Übersicht', icon: 'home', tint: '#2c6db5' },
  { id: 'jobs', label: 'Jobs', icon: 'activity', tint: '#237a4b' },
  { id: 'scanners', label: 'Scanner', icon: 'scanner', tint: '#d0782a', admin: true },
  { id: 'profiles', label: 'Profile', icon: 'sliders', tint: '#8a5cc7' },
  { id: 'integrations', label: 'Integrationen', icon: 'plug', tint: '#17541f' },
  { id: 'targets', label: 'Speicherziele', icon: 'cloud', tint: '#3c8c9a' },
  { id: 'system', label: 'System', icon: 'gear', tint: '#5a6878', admin: true },
];
// Seiten, die nicht im App-Menü stehen (Benutzermenü)
const EXTRA_ROUTES = [
  { id: 'account', label: 'Mein Konto', icon: 'user', tint: '#2c6db5' },
  { id: 'admin', label: 'Administration', icon: 'shield', tint: '#9f1239', admin: true },
  { id: 'integration', label: 'Integrationen', icon: 'plug', tint: '#17541f' },
];

// ------------------------------------------------- WebAuthn (Passkeys)
// Offenes Popup/Sheet: Seite dahinter festhalten. Sonst scrollt iOS-Safari die ganze Seite samt Popup
// (Gummiband-Effekt), und das Popup lässt sich komplett nach oben/unten schieben.
function lockScrollWhileSheetOpen() {
  if (window.__sheetLock) return;   // nur ein Beobachter, auch wenn init() mehrfach läuft
  window.__sheetLock = true;
  let locked = false, y = 0;
  const apply = () => {
    const open = [...document.querySelectorAll('.sheet-bg, .lightbox')].some(e => e.getClientRects().length);
    if (open === locked) return;
    locked = open;
    const b = document.body.style;
    if (open) {
      y = window.scrollY;
      Object.assign(b, { position: 'fixed', top: `-${y}px`, left: '0', right: '0', width: '100%', overflow: 'hidden' });
      document.documentElement.classList.add('sheet-open');
    } else {
      Object.assign(b, { position: '', top: '', left: '', right: '', width: '', overflow: '' });
      document.documentElement.classList.remove('sheet-open');
      window.scrollTo(0, y);
    }
  };
  new MutationObserver(apply)   // sofort – bevor ein Fokus im Popup die Seite verschiebt
    .observe(document.body, { childList: true, subtree: true, attributes: true, attributeFilter: ['style'] });
}

function b64uToBuf(s) {
  const b = atob(s.replace(/-/g, '+').replace(/_/g, '/') + '==='.slice((s.length + 3) % 4));
  return Uint8Array.from(b, c => c.charCodeAt(0)).buffer;
}
function bufToB64u(buf) {
  let s = ''; for (const b of new Uint8Array(buf)) s += String.fromCharCode(b);
  return btoa(s).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}
function waCreationOptions(o) {
  return { ...o, challenge: b64uToBuf(o.challenge), user: { ...o.user, id: b64uToBuf(o.user.id) },
           excludeCredentials: (o.excludeCredentials || []).map(c => ({ ...c, id: b64uToBuf(c.id) })) };
}
function waRequestOptions(o) {
  return { ...o, challenge: b64uToBuf(o.challenge), allowCredentials: (o.allowCredentials || []).map(c => ({ ...c, id: b64uToBuf(c.id) })) };
}
function waCredentialJSON(c) {
  const r = c.response, out = { id: c.id, rawId: bufToB64u(c.rawId), type: c.type, clientExtensionResults: c.getClientExtensionResults ? c.getClientExtensionResults() : {},
    authenticatorAttachment: c.authenticatorAttachment || undefined, response: { clientDataJSON: bufToB64u(r.clientDataJSON) } };
  if (r.attestationObject) {
    out.response.attestationObject = bufToB64u(r.attestationObject);
    if (r.getTransports) out.response.transports = r.getTransports();
  } else {
    out.response.authenticatorData = bufToB64u(r.authenticatorData);
    out.response.signature = bufToB64u(r.signature);
    out.response.userHandle = r.userHandle ? bufToB64u(r.userHandle) : null;
  }
  return out;
}
// Einheitliche Farbe für Profil-Buttons (kräftig genug für weiße Schrift, hell wie dunkel)
const PROFILE_COLOR = '#2c6db5';
// Auswahl im Kachel-Dialog – alle kräftig genug für weiße Schrift
const TILE_COLORS = [
  '#1f4e8c', '#2c6db5', '#0e7490', '#3c8c9a', '#0f766e', '#237a4b', '#4d7c0f', '#a16207',
  '#d0782a', '#c2410c', '#b93a26', '#9f1239', '#c2417a', '#a21caf', '#8a5cc7', '#5b4bb7',
  '#6b4f3a', '#45556a', '#7c8796', '#1f2937',
];
const EXPORT_FORMATS = [
  { id: 'pdf', label: 'PDF', desc: 'durchsuchbares PDF (bzw. PDF/A, siehe Verarbeitung)' },
  { id: 'tiff', label: 'TIFF', desc: 'mehrseitiges TIFF – S/W mit CCITT G4, sonst verlustfrei' },
  { id: 'jpg', label: 'JPG', desc: 'eine JPEG-Datei pro Seite' },
  { id: 'png', label: 'PNG', desc: 'eine PNG-Datei pro Seite (verlustfrei)' },
  { id: 'txt', label: 'TXT', desc: 'erkannter Text (OCR) als Textdatei' },
];
const STATE_TINT = { pending: '#5a6878', scanning: '#2c6db5', uploading: '#2c6db5', queued: '#5a6878', processing: '#8a5cc7',
  delivering: '#3c8c9a', done: '#237a4b', partial: '#d0782a', failed: '#b93a26', cancelled: '#5a6878', review: '#c98a1a' };

async function api(path, opts = {}) {
  const o = { headers: {}, ...opts };
  if (o.body && typeof o.body !== 'string' && !(o.body instanceof FormData)) {
    o.body = JSON.stringify(o.body);
    o.headers['Content-Type'] = 'application/json';
  }
  const r = await fetch(path, o);
  if (r.status === 401 && !path.endsWith('/login')) {
    window.dispatchEvent(new CustomEvent('unauthorized'));
    throw new Error('Nicht angemeldet');
  }
  if (!r.ok) {
    let msg = `HTTP ${r.status}`;
    try { const j = await r.json(); msg = j.detail ? (typeof j.detail === 'string' ? j.detail : JSON.stringify(j.detail)) : msg; } catch (e) {}
    throw new Error(msg);
  }
  const ct = r.headers.get('content-type') || '';
  return ct.includes('json') ? r.json() : r;
}

function clone(o) { return JSON.parse(JSON.stringify(o)); }

// Infotexte: (i)-Symbol neben Überschriften, Text erscheint per Klick in einem Popup
function setupInfoTips() {
  if (window._tipReady) return;
  window._tipReady = true;
  const tip = document.createElement('div');
  tip.className = 'tip-pop'; tip.setAttribute('role', 'tooltip'); tip.hidden = true;
  document.body.appendChild(tip);
  let owner = null;
  const hide = () => { tip.hidden = true; if (owner) owner.setAttribute('aria-expanded', 'false'); owner = null; };
  const show = (btn) => {
    const body = btn.nextElementSibling && btn.nextElementSibling.classList.contains('tip-body') ? btn.nextElementSibling : null;
    if (!body) return;
    tip.innerHTML = body.innerHTML; tip.hidden = false; tip.style.left = '0px'; tip.style.top = '0px';
    owner = btn; btn.setAttribute('aria-expanded', 'true');
    const r = btn.getBoundingClientRect(), t = tip.getBoundingClientRect(), m = 10, vw = document.documentElement.clientWidth;
    let left = Math.min(Math.max(m, r.left + r.width / 2 - t.width / 2), vw - t.width - m);
    let top = r.bottom + 8, below = true;
    if (top + t.height > window.innerHeight - m && r.top - 8 - t.height > m) { top = r.top - 8 - t.height; below = false; }
    tip.style.left = left + 'px'; tip.style.top = top + 'px';
    tip.style.setProperty('--ax', (r.left + r.width / 2 - left) + 'px');
    tip.classList.toggle('above', !below);
  };
  // Capture-Phase: Klick auf das Symbol löst weder Label, Klappleiste noch Link aus
  document.addEventListener('click', (e) => {
    const btn = e.target.closest && e.target.closest('.info-btn');
    if (btn) { e.preventDefault(); e.stopPropagation(); owner === btn ? hide() : show(btn); return; }
    if (!tip.hidden && !tip.contains(e.target)) hide();
  }, true);
  document.addEventListener('pointerdown', (e) => { if (e.target.closest && e.target.closest('.info-btn')) e.stopPropagation(); }, true);
  document.addEventListener('keydown', (e) => { if (e.key === 'Escape') hide(); });
  // Beim Scrollen mitwandern, verschwindet das Symbol aus dem Bild → schließen
  const follow = () => {
    if (!owner) return;
    const r = owner.getBoundingClientRect();
    if (!owner.isConnected || r.bottom < 0 || r.top > window.innerHeight || !r.width) return hide();
    show(owner);
  };
  window.addEventListener('resize', follow);
  window.addEventListener('scroll', follow, true);
  window.addEventListener('hashchange', hide);
}

function app() {
  return {
    // ------------------------------------------------------------- Zustand
    ready: false, loggedIn: false, me: {}, login: { username: '', password: '', error: '', step: 'password', ticket: '', code: '', busy: false },
    authCfg: { local_login: true, passkeys: true, oidc: { enabled: false } },
    integrations: [], integrationTypes: [], integ: null, iw: null, pk: null, integTab: '', integQ: '',
    account: null, totpSetup: null, recoveryCodes: null, adminTab: 'users', users: [], uf: null, authSet: null,
    tileInteg: {},
    route: 'dashboard', routeArg: null,
    status: { scanners: [], agents: [], workers: [], queue: {} },
    jobs: [], job: null, profiles: [], targets: [], targetTypes: [], defaults: null, stats: {},
    toasts: [], buttonEvents: [], quick: {}, setup: null,
    jobFilter: '', overlayFor: {},
    STATE_LABELS, STEP_LABELS, COLOR_LABELS, COLOR_HINTS, COMPRESSION_LABELS, COMPRESSION_HINTS, FILENAME_TEMPLATES, DUPLEX_LABELS, NAV, TILE_COLORS, STATE_TINT, EXPORT_FORMATS, ic,
    appsOpen: false, userOpen: false, theme: 'auto', zoomSrc: null,
    sw: null, pw: null, tf: null,   // Wizards: Scanner, Profil, Speicherziel
    es: null,
    // Dashboard
    swipeOpen: null, rv: null, rvDrag: null, rvJustDragged: false, sim: null, simBusy: false, wkDrag: null, nodeView: null, scPick: null, apiKeys: [], apiKeyNew: null, logView: null, bench: null, collapsed: {}, presetsOpen: false, busyPreset: null, exp: null, imp: null,
    tiles: [], editMode: false, resizeId: null, _pos: {}, tilesBackup: null, at: null, _drag: null, _grid: null, _scheduleLayout: null,
    TILE_TYPES: [
      { type: 'scanprofile', label: 'Scanprofil (1-Klick-Scan)', desc: 'Startet ein Profil auf einem bestimmten Scanner mit einem Klick.', w: 1 },
      { type: 'scanner', label: 'Scanner', desc: 'Ein-/Aus-Status eines Scanners mit Profilauswahl.', w: 1 },
      { type: 'integration', label: 'Integration (z. B. Paperless)', desc: 'Scan mit einem Integrationsprofil – vorher Korrespondent, Dokumenttyp und Tags wählen.', w: 2 },
      { type: 'progress', label: 'Scan-Fortschritt', desc: 'Laufende und gerade abgeschlossene Scans mit Fortschritt.', w: 2 },
      { type: 'recent_jobs', label: 'Letzte Jobs', desc: 'Die letzten Scans mit Status.', w: 2 },
      { type: 'services', label: 'Dienste', desc: 'Status von Agents und Processoren.', w: 2 },
      { type: 'stats', label: 'Statistik', desc: 'Seiten und Jobs der letzten 30 Tage.', w: 1 },
      { type: 'buttons', label: 'Tastendrücke', desc: 'Zuletzt gedrückte Scanner-Tasten (live).', w: 1 },
      { type: 'heading', label: 'Überschrift', desc: 'Eigener Text über die ganze Zeile, z. B. zum Gruppieren von Kacheln.', w: 4 },
      { type: 'welcome', label: 'Willkommen / Erste Schritte', desc: 'Kurzanleitung zur Einrichtung mit Fortschritt.', w: 4 },
    ],

    async init() {
      try { this.theme = localStorage.getItem('ss_theme') || 'auto'; } catch (e) {}
      try { this.collapsed = JSON.parse(localStorage.getItem('ss_collapsed') || '{}') || {}; } catch (e) { this.collapsed = {}; }
      window.addEventListener('unauthorized', () => { this.loggedIn = false; });
      lockScrollWhileSheetOpen();
      window.addEventListener('hashchange', () => this.applyHash());
      // App wieder im Vordergrund (z. B. Handy entsperrt) – Übersicht gilt als neu geöffnet
      document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible' && this.route === 'dashboard') this.refreshIntegrations(); });
      setupInfoTips();
      try { this.authCfg = await api('/api/auth/config'); } catch (e) {}
      const qs = new URLSearchParams(location.search);
      if (qs.get('login_error')) { this.login.error = qs.get('login_error'); history.replaceState(null, '', location.pathname + location.hash); }
      try { this.me = await api('/api/me'); this.loggedIn = true; await this.afterLogin(); }
      catch (e) { this.loggedIn = false; }
      this.ready = true;
    },
    async doLogin() {
      this.login.error = ''; this.login.busy = true;
      try {
        if (this.login.step === 'totp') {
          await api('/api/login/totp', { method: 'POST', body: { ticket: this.login.ticket, code: this.login.code } });
        } else {
          const r = await api('/api/login', { method: 'POST', body: { username: this.login.username, password: this.login.password } });
          if (r.mfa === 'totp') {
            this.login.step = 'totp'; this.login.ticket = r.ticket; this.login.code = ''; this.login.busy = false;
            this.$nextTick(() => document.querySelector('.login input[autocomplete="one-time-code"]')?.focus());
            return;
          }
        }
        await this.enterApp();
      } catch (e) { this.login.error = e.message; }
      this.login.busy = false;
    },
    async logout() {
      this.userMenu = false;
      try { await api('/api/logout', { method: 'POST' }); } catch (e) {}
      if (this.es) { this.es.close(); this.es = null; }
      // Neu laden: kein Zustand des abgemeldeten Benutzers bleibt im Speicher (Jobs, Integrationen, Dashboard)
      location.replace(location.pathname);
    },
    loginBack() { this.login.step = 'password'; this.login.ticket = ''; this.login.code = ''; this.login.error = ''; },
    async enterApp() {
      this.me = await api('/api/me'); this.loggedIn = true; this.login.password = ''; this.loginBack();
      await this.afterLogin();
      if (this.me.needs_2fa_setup) { this.toast('Bitte richte die Zwei-Faktor-Anmeldung ein', 'error'); this.go('account'); }
    },
    passkeySupported() { return !!(window.PublicKeyCredential && navigator.credentials); },
    async passkeyLogin() {
      this.login.error = '';
      if (!this.passkeySupported()) return (this.login.error = 'Dieser Browser unterstützt keine Passkeys');
      try {
        const opts = await api('/api/login/passkey/begin', { method: 'POST' });
        const cred = await navigator.credentials.get({ publicKey: waRequestOptions(opts) });
        await api('/api/login/passkey/finish', { method: 'POST', body: { credential: waCredentialJSON(cred) } });
        await this.enterApp();
      } catch (e) {
        if (e && e.name === 'NotAllowedError') this.login.error = 'Passkey-Anmeldung abgebrochen';
        else if (e && e.name === 'SecurityError') this.login.error = 'Passkeys brauchen HTTPS (oder localhost)';
        else this.login.error = e.message || String(e);
      }
    },
    oidcLogin() { location.href = '/api/auth/oidc/login'; },
    isAdmin() { return !!this.me.is_admin; },
    nav() { return NAV.filter(n => !n.admin || this.isAdmin()); },
    meName() { return this.me.display_name || this.me.user || ''; },
    initials() {
      const n = this.meName().trim();
      const parts = n.split(/\s+/).filter(Boolean);
      return ((parts[0] || 'A')[0] + (parts.length > 1 ? parts[parts.length - 1][0] : '')).toUpperCase();
    },
    async afterLogin() {
      await Promise.all([this.loadStatus(), this.loadProfiles(), this.loadTargets(), this.loadJobs(),
        this.loadIntegrations(), api('/api/integration-types').then(t => this.integrationTypes = t),
        api('/api/stats').then(s => this.stats = s),
        api('/api/target-types').then(t => this.targetTypes = t),
        api('/api/profile-defaults').then(d => this.defaults = d)]);
      await this.loadDashboard();
      this.applyHash();
      this.connectEvents();
      this.$nextTick(() => this.initMasonry());
      setInterval(() => this.loadStatus(), 4000);
    },
    connectEvents() {
      if (this.es) this.es.close();
      this.es = new EventSource('/api/events');
      this.es.addEventListener('job', (ev) => this.onJobEvent(JSON.parse(ev.data)));
      this.es.addEventListener('job_deleted', (ev) => { const d = JSON.parse(ev.data); this.jobs = this.jobs.filter(j => j.id !== d.id); });
      this.es.addEventListener('status', () => this.loadStatus());
      this.es.addEventListener('integrations', () => this.loadIntegrations());
      this.es.addEventListener('button', (ev) => {
        const d = JSON.parse(ev.data);
        this.buttonEvents.unshift(d); this.buttonEvents = this.buttonEvents.slice(0, 20);
        if (this.sw && this.sw.step === 3 && d.device === this.sw.data.device) this.sw.lastPress = d;
        this.toast(`Taste „${d.button}“${d.function != null ? ' / Funktion ' + this.functionLabel(d.function) : ''}: ${d.action}`);
      });
      this.es.addEventListener('options', (ev) => {
        const d = JSON.parse(ev.data);
        if (this.sw && this.sw.data.device === d.device) this.loadScannerOptions();
      });
    },
    onJobEvent(j) {
      const i = this.jobs.findIndex(x => x.id === j.id);
      if (i >= 0) this.jobs[i] = j; else this.jobs.unshift(j);
      if (this.job && this.job.id === j.id) {
        const prevState = this.job.state;
        Object.assign(this.job, j);
        if (prevState !== j.state || ['done', 'partial', 'failed'].includes(j.state) || j.step === 'analyse') this.debouncedJobReload();
      }
    },
    _jr: null,
    debouncedJobReload() { clearTimeout(this._jr); this._jr = setTimeout(() => this.openJob(this.job.id, true), 700); },

    // ------------------------------------------------------------- Routing
    go(route, arg = null) { location.hash = arg ? `${route}/${arg}` : route; },
    cur() { const id = this.route === 'job' ? 'jobs' : this.route; return NAV.find(n => n.id === id) || EXTRA_ROUTES.find(n => n.id === id) || NAV[0]; },
    setTheme(t) {
      this.theme = t;
      try { localStorage.setItem('ss_theme', t); } catch (e) {}
      if (t === 'auto') document.documentElement.removeAttribute('data-theme'); else document.documentElement.setAttribute('data-theme', t);
    },
    applyHash() {
      this.appsOpen = false; this.userOpen = false; this.sw = null; this.pw = null; this.tf = null; this.zoomSrc = null;
      if (this.editMode && !location.hash.startsWith('#dashboard') && location.hash) this.cancelEdit();
      window.scrollTo(0, 0);
      const [r, arg] = (location.hash.replace(/^#/, '') || 'dashboard').split('/');
      this.route = r; this.routeArg = arg || null;
      if (r === 'job' && arg) this.openJob(arg);
      if (r === 'jobs') this.loadJobs();
      const def = NAV.find(n => n.id === r) || EXTRA_ROUTES.find(n => n.id === r);
      if (def && def.admin && !this.isAdmin()) { this.route = 'dashboard'; return; }
      if (r === 'integrations') this.loadIntegrations();
      if (r === 'integration' && arg) this.openIntegration(+arg);
      if (r === 'account') this.loadAccount();
      if (r === 'admin') this.loadAdmin();
      if (r === 'system') { api('/api/setup-info').then(s => this.setup = s); api('/api/stats').then(s => this.stats = s); this.loadSim(); }
      if (r === 'dashboard') { api('/api/stats').then(s => this.stats = s); this.$nextTick(() => this.relayout()); this.refreshIntegrations(); }
    },
    // Übersicht geöffnet: Integrationen abgleichen, wenn der letzte Abgleich älter als 5 Minuten ist
    async refreshIntegrations() {
      if (!this.loggedIn || this._integRefreshing || !(this.integrations || []).length) return;
      this._integRefreshing = true;
      try { const list = await api('/api/integrations/refresh?max_age=300', { method: 'POST' }); if (Array.isArray(list)) this.integrations = list; }
      catch (e) {} finally { this._integRefreshing = false; }
    },

    // --------------------------------------------------------------- Laden
    async loadStatus() {
      try {
        const prev = JSON.stringify(this.status.hidden_scanners || []);
        this.status = await api('/api/status');
        // Simulator ein/aus: Kacheln seines Scanners ein- bzw. ausblenden → Raster neu berechnen
        if (JSON.stringify(this.status.hidden_scanners || []) !== prev) this.relayout();
      } catch (e) {}
    },
    async loadProfiles() { this.profiles = await api('/api/profiles'); },
    async loadTargets() { this.targets = await api('/api/targets'); },
    async loadJobs() {
      const q = this.jobFilter ? `&state=${this.jobFilter}` : '';
      this.jobs = await api(`/api/jobs?limit=100${q}`);
    },
    async openJob(id, silent = false) {
      try {
        this.job = await api(`/api/jobs/${id}`);
        // Prüfansicht nur neu aufbauen, wenn keine ungespeicherten Änderungen verloren gehen
        const editing = this.rv && this.rv.jobId === id && this.rv.edit;
        if (this.job.state === 'review') { if (!this.rv || this.rv.jobId !== id || !this.rv.dirty) this.rvInit(); }
        else if (editing && this.job.editable) { if (!this.rv.dirty) this.rvInit(true); }
        else this.rv = null;
      }
      catch (e) { if (!silent) this.toast(e.message, 'error'); }
    },

    // ---------------------------------------- Eingebauter Scanner-Simulator
    async loadSim() { try { this.sim = await api('/api/simulator'); } catch (e) { this.sim = null; } },
    async saveSim(patch) {
      this.simBusy = true;
      try {
        this.sim = await api('/api/simulator', { method: 'PUT', body: patch });
        if ('enabled' in patch) {
          this.toast(patch.enabled ? 'Simulator gestartet – Scanner „Simulator“ ist gleich bereit' : 'Simulator gestoppt');
          setTimeout(() => { this.loadStatus(); this.loadSim(); }, 2500);
        }
      } catch (e) { this.toast(e.message, 'error'); await this.loadSim(); }
      finally { this.simBusy = false; }
    },
    async simDeleteScanner() {
      if (!confirm('Scanner „Simulator“ endgültig löschen? Seine Kacheln auf allen Übersichten und die Tastenbelegung gehen verloren. Jobs bleiben erhalten.')) return;
      this.simBusy = true;
      try {
        this.sim = await api('/api/simulator/scanner', { method: 'DELETE' });
        this.toast('Scanner „Simulator“ gelöscht');
        await this.loadStatus(); await this.loadDashboard();
      }
      catch (e) { this.toast(e.message, 'error'); }
      finally { this.simBusy = false; }
    },
    async simPress(button) {
      await this.run(() => api(`/api/agents/${encodeURIComponent(this.sim.agent_id)}/simulate-button`, { method: 'POST', body: { button } }), 'Taste gedrückt – Scan startet');
    },

    // ---------------------------------------- Prüfen vor dem Ablegen (Editor)
    // edit = Seiten-Editor bei einem fertigen Job (ohne Prüfschritt im Profil) → Übernehmen verarbeitet neu
    rvInit(edit = false) {
      const showRemoved = !!(this.rv && this.rv.jobId === this.job.id && this.rv.showRemoved);
      const j = this.job, docs = j.documents || [];
      const auto = {}, firstOfDoc = new Set();
      docs.forEach((d, k) => {
        (d.page_indices || []).forEach((idx, i) => { auto[idx] = (d.page_rotations || [])[i] || 0; });
        if (k > 0 && (d.page_indices || []).length) firstOfDoc.add(d.page_indices[0]);
      });
      const explicit = j.pages.some(p => p.position != null || p.split_before != null);
      const pages = [...j.pages].sort((a, b) => ((a.position ?? a.index) - (b.position ?? b.index)) || a.index - b.index);
      this.rv = {
        jobId: j.id, edit: edit && j.state !== 'review', dirty: false, busy: false, showRemoved,
        items: pages.map(p => ({
          index: p.index, side: p.side, has_thumb: p.has_thumb,
          // Anzeige = von Hand gedreht + automatisch von der OCR gedreht
          rotate: ((p.rotate || 0) + (auto[p.index] || 0)) % 360,
          keep: p.override === 'remove' ? false : (p.override === 'keep' ? true : !(p.analysis && p.analysis.keep === false)),
          // Erkennung selbst hielt die Seite für leer (unabhängig davon, ob sie von Hand entfernt wurde)
          detectedBlank: !!(p.analysis && p.analysis.analysed && p.analysis.blank),
          split: explicit ? !!p.split_before : firstOfDoc.has(p.index),
        })),
      };
    },
    // Ansicht: Dokument-Kopfzeilen (ganze Zeile) und die behaltenen Seiten
    rvView() {
      const out = []; let no = 0, cur = null, pending = false;
      for (const it of this.rv.items) {
        pending = pending || it.split;
        if (!it.keep) continue;
        if (!cur || pending) { no++; cur = { type: 'doc', key: 'd' + no, no, len: 0 }; out.push(cur); }
        out.push({ type: 'page', key: 'p' + it.index, it, first: no === 1 && cur.len === 0 });
        cur.len++; pending = false;
      }
      return out;
    },
    rvRemoved() { return this.rv.items.filter(it => !it.keep); },
    rvChange() { this.rv.dirty = true; },
    rvRotate(it, d) { it.rotate = (it.rotate + d + 360) % 360; this.rvChange(); },
    rvToggleKeep(it) { it.keep = !it.keep; this.rvChange(); },
    rvRestore(it) { it.keep = true; it.split = false; this.rvChange(); },
    rvToggleSplit(it) { it.split = !it.split; this.rvChange(); },
    // Drag & Drop (Maus sofort, Touch nach kurzem Halten) – Dokumentgrenzen bleiben an ihrer Stelle
    rvDragStart(ev, it) {
      if (ev.pointerType === 'mouse' && ev.button !== 0) return;
      const st = { it, x0: ev.clientX, y0: ev.clientY, started: false, touch: ev.pointerType !== 'mouse', el: ev.currentTarget };
      const begin = () => {
        if (st.started) return;
        st.started = true;
        const kept = this.rv.items.filter(x => x.keep);
        st.bounds = kept.map((x, i) => i > 0 && x.split);     // Grenzen nach Position merken
        this.rvDrag = { index: it.index };
        const r = st.el.getBoundingClientRect();
        st.dx = st.x0 - r.left; st.dy = st.y0 - r.top;
        // Ghost nur aus dem Bild bauen – ein Klon mit Alpine-Attributen würde außerhalb von x-for ausgewertet
        const g = document.createElement('div');
        const img = st.el.querySelector('img');
        if (img) { const c = document.createElement('img'); c.src = img.src; c.style.transform = img.style.transform; g.appendChild(c); }
        g.className = 'rv-ghost'; g.style.width = r.width + 'px'; g.style.height = r.height + 'px';
        document.body.appendChild(g); st.ghost = g;
        move(st.x0, st.y0);
        if (navigator.vibrate) try { navigator.vibrate(15); } catch (e) {}
      };
      const move = (x, y) => {
        st.ghost.style.transform = `translate(${x - st.dx}px, ${y - st.dy}px) rotate(2deg) scale(1.04)`;
        const cell = document.elementFromPoint(x, y)?.closest('.rv-cell[data-idx]');
        const tIdx = cell ? +cell.dataset.idx : null;
        if (tIdx != null && tIdx !== it.index) {
          const a = this.rv.items, from = a.indexOf(it), to = a.findIndex(x => x.index === tIdx);
          const rc = cell.getBoundingClientRect(), after = x > rc.left + rc.width / 2;
          a.splice(from, 1);
          const t = a.findIndex(x => x.index === tIdx) + (after ? 1 : 0);
          a.splice(t, 0, it);
          if (from !== t || to !== t) this.rvChange();
          // Grenzen wieder an dieselben Positionen setzen
          const kept = a.filter(x => x.keep);
          kept.forEach((x, i) => { x.split = !!st.bounds[i]; });
        }
        // am Rand automatisch scrollen
        const edge = 70;
        st.scroll = y < edge ? -12 : (y > window.innerHeight - edge ? 12 : 0);
      };
      let timer = st.touch ? setTimeout(begin, 280) : null, raf = null;
      const tick = () => { if (st.started && st.scroll) window.scrollBy(0, st.scroll); raf = requestAnimationFrame(tick); };
      raf = requestAnimationFrame(tick);
      const onMove = e => {
        if (!st.started) {
          const d = Math.hypot(e.clientX - st.x0, e.clientY - st.y0);
          if (st.touch) { if (d > 8) cleanup(); return; }   // Finger bewegt sich vor dem Halten → normales Scrollen
          if (d > 6) begin(); else return;
        }
        e.preventDefault();
        st.lx = e.clientX; st.ly = e.clientY;
        move(e.clientX, e.clientY);
      };
      const cleanup = () => {
        clearTimeout(timer); cancelAnimationFrame(raf);
        window.removeEventListener('pointermove', onMove); window.removeEventListener('pointerup', onUp);
        window.removeEventListener('pointercancel', cleanup);
        if (st.ghost) st.ghost.remove();
        if (st.started) { this.rvJustDragged = true; setTimeout(() => { this.rvJustDragged = false; }, 50); }
        this.rvDrag = null;
      };
      const onUp = () => cleanup();
      window.addEventListener('pointermove', onMove, { passive: false });
      window.addEventListener('pointerup', onUp);
      window.addEventListener('pointercancel', cleanup);
    },
    rvThumbStyle(it) { return `transform: rotate(${it.rotate}deg)${it.rotate % 180 ? ' scale(.707)' : ''}`; },
    async rvSave() {
      const r = this.rv;
      const pages = r.items.map((it, i) => ({
        index: it.index, rotate: it.rotate, position: i, split_before: it.keep ? it.split : false,
        override: it.keep ? (it.detectedBlank ? 'keep' : null) : 'remove',
      }));
      await api(`/api/jobs/${r.jobId}/layout`, { method: 'PUT', body: { pages } });
      r.dirty = false;
    },
    async rvApprove() {
      if (!this.rv || this.rv.busy) return;
      if (!this.rv.items.some(it => it.keep)) return this.toast('Mindestens eine Seite muss erhalten bleiben', 'error');
      this.rv.busy = true;
      try {
        if (this.rv.dirty) await this.rvSave();
        const res = await api(`/api/jobs/${this.rv.jobId}/approve`, { method: 'POST' });
        this.toast(res.reprocess ? 'Änderungen werden übernommen – danach wird abgelegt' : 'Freigegeben – wird abgelegt');
        this.rv = null;
        await this.openJob(this.job.id, true);
      } catch (e) { this.toast(e.message, 'error'); if (this.rv) this.rv.busy = false; }
    },
    rvReset() { this.rvInit(this.rv && this.rv.edit); },
    rvOpenEditor() {
      this.rvInit(true);
      this.$nextTick(() => document.querySelector('.review-card')?.scrollIntoView({ behavior: 'smooth', block: 'start' }));
    },
    rvClose() {
      if (this.rv && this.rv.dirty && !confirm('Änderungen verwerfen?')) return;
      this.rv = null;
    },
    async rvApply() {
      const r = this.rv;
      if (!r || r.busy || !r.dirty) return;
      if (!r.items.some(it => it.keep)) return this.toast('Mindestens eine Seite muss erhalten bleiben', 'error');
      if ((this.job.deliveries || []).some(d => d.ok) &&
          !confirm('Die Dokumente werden neu erzeugt und erneut abgelegt. Bereits abgelegte Dateien bleiben am Ziel bestehen ' +
                   '(je nach Ziel wird die Datei ersetzt oder es entsteht eine zweite – in Paperless ein neues Dokument). Fortfahren?')) return;
      r.busy = true;
      try {
        await this.rvSave();
        await api(`/api/jobs/${r.jobId}/reprocess`, { method: 'POST', body: { reviewed: true } });
        this.toast('Änderungen werden übernommen – der Job wird neu verarbeitet');
        this.rv = null;
        await this.openJob(this.job.id, true);
      } catch (e) { this.toast(e.message, 'error'); if (this.rv) this.rv.busy = false; }
    },
    async rvDiscard() {
      if (!confirm('Scan verwerfen? Es wird nichts abgelegt.')) return;
      await this.run(() => api(`/api/jobs/${this.job.id}/cancel`, { method: 'POST' }), 'Verworfen');
      this.rv = null;
      await this.openJob(this.job.id, true);
    },

    // ----------------------------------------------------------- Dashboard
    // Layout: jede Kachel hat eine feste Startspalte (x, 0–3 im 4-Spalten-Raster) und Breite (w).
    // In Listenreihenfolge rutscht jede Kachel in ihrer Spalte so weit nach oben wie möglich –
    // Kacheln einer Spalte schließen also lückenlos an, unabhängig von der Nachbarspalte.
    initMasonry() {
      const grid = document.getElementById('tilegrid');
      if (!grid) return setTimeout(() => this.initMasonry(), 100);
      this._grid = grid;
      let queued = false;
      const schedule = () => {
        if (queued) return;
        queued = true;
        requestAnimationFrame(() => { queued = false; if (!this._drag) this.layoutTiles(); });
      };
      this._scheduleLayout = schedule;
      const ro = new ResizeObserver(schedule);
      const watch = () => { ro.disconnect(); for (const el of grid.querySelectorAll(':scope > .tile')) ro.observe(el); schedule(); };
      new MutationObserver(watch).observe(grid, { childList: true });
      window.addEventListener('resize', schedule);
      grid.classList.add('masonry');
      watch();
    },
    relayout() { if (this._scheduleLayout) this.$nextTick(() => this._scheduleLayout()); },
    gridCols() {
      if (!this._grid) return 4;
      // Aufgelöste Spaltenbreiten zählen („171px 171px“). Bei ausgeblendetem Raster liefert der
      // Browser nur die Formel („repeat(2, minmax(0, 1fr))“) – dann die Spaltenzahl der CSS-Regeln nehmen.
      const tpl = getComputedStyle(this._grid).gridTemplateColumns;
      if (/^[\d.]+px( [\d.]+px)*$/.test(tpl.trim())) return tpl.trim().split(' ').length;
      return matchMedia('(max-width: 380px)').matches ? 1 : matchMedia('(max-width: 899px)').matches ? 2 : 4;
    },
    // 4-Spalten-Position auf die aktuelle Spaltenzahl abbilden
    mapTile(t, cols) {
      if (t.type === 'heading') return { w: cols, x: 0 };   // Überschrift: immer ganze Zeile
      // Desktop 4 Spalten → Handy 2 Spalten: Breite halbieren, aufrunden (1→1, 2→1, 3→2, 4→2)
      // Integrations-Kachel braucht Platz für die Auswahlfelder: auf schmalen Bildschirmen immer ganze Zeile
      const w = t.type === 'integration' && cols < 4 ? cols : Math.max(1, Math.min(cols, Math.ceil((t.w || 1) * cols / 4)));
      let x = (t.x === undefined || t.x === null) ? null : t.x;
      if (x !== null) x = Math.max(0, Math.min(x, cols - w));
      return { w, x };
    },
    computeLayout(list, cols, heights) {
      if (cols >= 4) return this.layout4(list, heights);
      // Weniger Spalten (Handy/Tablet): Reihenfolge wie auf dem Desktop lesen
      // (oben nach unten, links nach rechts) und dann lückenlos auffüllen.
      // So landet z. B. bei drei Kacheln nebeneinander die dritte links in der nächsten Reihe.
      const desk = this.layout4(list, heights, true);
      const order = [...list].sort((a, b) => (desk[a.id].top - desk[b.id].top) || (desk[a.id].x - desk[b.id].x));
      const GAP = 12, bottoms = new Array(cols).fill(0), pos = {}, TOL = 24;
      for (const t of order) {
        const { w } = this.mapTile(t, cols);
        let x = 0, bestTop = Infinity;
        for (let c = 0; c <= cols - w; c++) {
          const top = Math.max(...bottoms.slice(c, c + w));
          if (top < bestTop - TOL) { bestTop = top; x = c; }   // bei fast gleicher Höhe links bevorzugen
        }
        if (t.type === 'heading') x = 0;
        const top = Math.max(...bottoms.slice(x, x + w));
        const h = heights[t.id] || 0;
        pos[t.id] = { x, w, top, h };
        for (let c = x; c < x + w; c++) bottoms[c] = top + h + GAP;
      }
      return pos;
    },
    // Desktop-Layout (4 Spalten); readonly: keine Startspalten festschreiben
    layout4(list, heights, readonly = false) {
      const cols = 4, GAP = 12, bottoms = new Array(cols).fill(0), pos = {};
      for (const t of list) {
        let { w, x } = this.mapTile(t, cols);
        if (x === null) {   // noch keine Spalte: kürzeste passende Stelle
          let best = 0, bestTop = Infinity;
          for (let c = 0; c <= cols - w; c++) { const top = Math.max(...bottoms.slice(c, c + w)); if (top < bestTop) { bestTop = top; best = c; } }
          x = best;
          if (!readonly) t.x = best;
        }
        const top = Math.max(...bottoms.slice(x, x + w));
        const h = heights[t.id] || 0;
        pos[t.id] = { x, w, top, h };
        for (let c = x; c < x + w; c++) bottoms[c] = top + h + GAP;
      }
      return pos;
    },
    measureTiles() {
      const h = {};
      for (const el of this._grid.querySelectorAll(':scope > .tile')) h[el.dataset.id] = el.offsetHeight;
      return h;
    },
    applyLayout(pos) {
      for (const el of this._grid.querySelectorAll(':scope > .tile')) {
        const p = pos[el.dataset.id];
        if (!p) continue;
        el.style.gridColumn = `${p.x + 1} / span ${p.w}`;
        el.style.gridRow = `${p.top + 1} / span ${Math.max(1, p.h)}`;
      }
    },
    // Kachel eines ausgeblendeten Scanners (Simulator aus) – bleibt gespeichert, wird nur nicht gezeigt
    tileHidden(t) {
      const sid = t.config && t.config.scanner_id;
      return sid != null && (this.status.hidden_scanners || []).includes(+sid);
    },
    layoutTiles() {
      // Nicht rechnen, solange die Übersicht ausgeblendet ist (anderer Bereich geöffnet) –
      // beim Zurückkehren wird neu berechnet
      if (!this._grid || !this._grid.offsetParent || !this._grid.clientWidth) return;
      const cols = this.gridCols();
      this._pos = this.computeLayout(this.tiles.filter(t => !this.tileHidden(t)), cols, this.measureTiles());
      this.applyLayout(this._pos);
    },

    // Freies Ziehen im Bearbeitungsmodus (Maus und Touch über Pointer Events)
    startDrag(ev, t) {
      if (!this.editMode || (ev.button !== undefined && ev.button > 0) || ev.target.closest('.tile-tools, .tile-edit, .tile-resize')) return;
      // Touch: nur über den Griff verschieben – sonst ließe sich im Bearbeitungsmodus nicht scrollen
      if (ev.pointerType && ev.pointerType !== 'mouse' && !ev.target.closest('.tile-grip')) return;
      const el = ev.currentTarget, r = el.getBoundingClientRect();
      ev.preventDefault();
      const d = { t, el, grabX: ev.clientX - r.left, grabY: ev.clientY - r.top, sx: ev.clientX, sy: ev.clientY,
        px: ev.clientX, py: ev.clientY, moved: false, order: null, x: t.x, idx: this.tiles.indexOf(t) };
      this._drag = d;
      try { el.setPointerCapture(ev.pointerId); } catch (e) {}
      const ghost = document.getElementById('tileghost');
      const move = (e) => {
        d.px = e.clientX; d.py = e.clientY;
        if (!d.moved) {
          if (Math.hypot(e.clientX - d.sx, e.clientY - d.sy) < 6) return;
          d.moved = true; el.classList.add('dragging'); ghost.style.display = 'block';
          const loop = () => {   // Rand-Scrollen + Position nachführen
            if (!this._drag) return;
            if (d.py < 90) window.scrollBy(0, -14); else if (d.py > window.innerHeight - 70) window.scrollBy(0, 14);
            this.dragUpdate();
            d.raf = requestAnimationFrame(loop);
          };
          d.raf = requestAnimationFrame(loop);
        }
      };
      const up = () => {
        el.removeEventListener('pointermove', move); el.removeEventListener('pointerup', up); el.removeEventListener('pointercancel', up);
        cancelAnimationFrame(d.raf);
        this.dragEnd();
      };
      el.addEventListener('pointermove', move);
      el.addEventListener('pointerup', up);
      el.addEventListener('pointercancel', up);
    },
    dragUpdate() {
      const d = this._drag, grid = this._grid, GAP = 12;
      if (!d || !d.moved) return;
      const cols = this.gridCols(), gr = grid.getBoundingClientRect();
      const colW = (gr.width - (cols - 1) * GAP) / cols;
      const heights = this.measureTiles();
      const { w } = this.mapTile(d.t, cols);
      const left = d.px - gr.left - d.grabX, top = d.py - gr.top - d.grabY;
      const nx = Math.max(0, Math.min(Math.round(left / (colW + GAP)), cols - w));
      const x4 = cols === 4 ? nx : Math.max(0, Math.min(Math.round(nx * 4 / cols), 4 - Math.min(d.t.w, 4)));
      const others = this.tiles.filter(x => x.id !== d.t.id);
      const me = { id: d.t.id, type: d.t.type, w: d.t.w, x: d.t.type === 'heading' ? 0 : x4 };
      let best = null;
      for (let i = 0; i <= others.length; i++) {
        const list = [...others.slice(0, i), me, ...others.slice(i)].map(x => ({ id: x.id, type: x.type, w: x.w, x: x.x }));
        const pos = this.computeLayout(list, cols, heights);
        // Abstand der Oberkante zur Zeigerposition; bei Gleichstand möglichst wenig umsortieren
        const score = Math.abs(pos[me.id].top - top) + Math.abs(i - d.idx) * 0.01;
        if (!best || score < best.score) best = { score, list, pos };
      }
      d.order = best.list.map(x => x.id); d.x = me.x;
      this.applyLayout(best.pos);
      const p = best.pos[me.id], ghost = document.getElementById('tileghost');
      ghost.style.gridColumn = `${p.x + 1} / span ${p.w}`;
      ghost.style.gridRow = `${p.top + 1} / span ${Math.max(1, p.h)}`;
      d.el.style.transform = `translate(${left - d.el.offsetLeft}px, ${top - d.el.offsetTop}px)`;
    },
    dragEnd() {
      const d = this._drag;
      this._drag = null;
      document.getElementById('tileghost').style.display = 'none';
      if (!d) return;
      d.el.classList.remove('dragging');
      d.el.style.transform = '';
      if (d.moved && d.order) {
        const byId = Object.fromEntries(this.tiles.map(t => [t.id, t]));
        byId[d.t.id].x = d.x;
        this.tiles = d.order.map(id => byId[id]);
      }
      this.relayout();
    },
    tileId() { return Math.random().toString(36).slice(2, 10); },
    async loadDashboard() {
      const d = await api('/api/dashboard');
      this.tiles = d.tiles || this.defaultTiles();
      // Einrichtungshilfe (Agent, Scanner, Speicherziele …) betrifft nur Admins
      if (!this.isAdmin()) this.tiles = this.tiles.filter(t => t.type !== 'welcome');
    },
    defaultTiles() {
      const t = [{ id: this.tileId(), type: 'welcome', w: 4, x: 0, config: {} }, { id: this.tileId(), type: 'progress', w: 2, config: {} }];
      for (const p of this.integrationProfiles()) t.push({ id: this.tileId(), type: 'integration', w: 2, config: { profile_id: p.id } });
      for (const sc of this.status.scanners) {
        t.push({ id: this.tileId(), type: 'scanner', w: 1, config: { scanner_id: sc.id } });
        for (const b of sc.buttons) t.push({ id: this.tileId(), type: 'scanprofile', w: 1, config: { scanner_id: sc.id, profile_id: b.profile_id } });
      }
      t.push({ id: this.tileId(), type: 'recent_jobs', w: 2, config: {} }, { id: this.tileId(), type: 'services', w: 2, config: {} });
      // doppelte Scanprofile (gleiches Profil auf mehreren Tasten) entfernen
      const seen = new Set();
      return t.filter(x => { if (x.type !== 'scanprofile') return true; const k = x.config.scanner_id + ':' + x.config.profile_id; if (seen.has(k)) return false; seen.add(k); return true; });
    },
    startEdit() {
      this.tilesBackup = clone(this.tiles);
      this.editMode = true;
      this.relayout();
    },
    cancelEdit() { this._drag = null; this.tiles = this.tilesBackup || this.tiles; this.editMode = false; this.at = null; this.relayout(); },
    async saveEdit() {
      const r = await this.run(() => api('/api/dashboard', { method: 'PUT', body: { tiles: this.tiles } }), 'Dashboard gespeichert');
      if (r) { this.editMode = false; this.at = null; this.relayout(); }
    },
    resetDashboard() { if (confirm('Standard-Kacheln wiederherstellen?')) { this.tiles = this.defaultTiles(); this.relayout(); } },
    removeTile(t) { this.tiles = this.tiles.filter(x => x.id !== t.id); this.relayout(); },
    tileWidthLabel(t) {
      const cols = this._grid ? this.gridCols() : 4;
      return `${this.mapTile(t, cols).w}/${cols}`;
    },
    // Breite durch Ziehen am rechten Rand; rastet auf Spalten ein
    startResize(ev, t) {
      if (!this.editMode || t.type === 'heading') return;
      const el = ev.currentTarget.closest('.tile'), grid = this._grid, GAP = 12;
      const cols = this.gridCols();
      if (cols < 2) return this.toast('Auf sehr schmalen Bildschirmen ist jede Kachel einspaltig');
      const gr = grid.getBoundingClientRect(), colW = (gr.width - (cols - 1) * GAP) / cols;
      const x = (this._pos[t.id] || this.mapTile(t, cols)).x || 0;
      const startW4 = t.w;
      // Nachbarn in derselben Reihe (Desktop) merken: sie weichen beim Verbreitern nach rechts aus
      const startPos = clone(this._pos), me0 = startPos[t.id] || { top: 0, h: 0 };
      const startX = Object.fromEntries(this.tiles.map(o => [o.id, o.x]));
      const rowMates = cols >= 4 ? this.tiles.filter(o => {
        const p = startPos[o.id];
        return o.id !== t.id && o.type !== 'heading' && p && p.x > x && p.top < me0.top + me0.h && p.top + p.h > me0.top;
      }).sort((a, b) => startPos[a.id].x - startPos[b.id].x) : [];
      this.resizeId = t.id;
      try { ev.currentTarget.setPointerCapture(ev.pointerId); } catch (e) {}
      const target = ev.currentTarget;
      const move = (e) => {
        const right = e.clientX - gr.left;
        let n = Math.round((right + GAP / 2) / (colW + GAP)) - x;
        n = Math.max(1, Math.min(cols - x, n));
        let w4;
        if (cols >= 4) w4 = n;
        else {
          // Handy: 1/2 ↔ Desktop 1–2, 2/2 ↔ Desktop 3–4. Unverändert gelassene Breite behält den Desktop-Wert,
          // eine geänderte wird auf die volle Entsprechung gesetzt (1/2 → 2/4, 2/2 → 4/4).
          const cur = Math.ceil(startW4 * cols / 4);
          w4 = n === cur ? startW4 : Math.min(4, Math.round(n * 4 / cols));
        }
        if (w4 !== t.w) {
          t.w = w4;
          if (t.x !== undefined && t.x !== null && t.x + t.w > 4) t.x = 4 - t.w;
          let next = x + t.w;
          for (const o of rowMates) {
            const ox = startX[o.id] ?? startPos[o.id].x;
            if (ox >= next) { o.x = ox; next = ox + o.w; continue; }   // hat ohnehin Platz → ursprüngliche Spalte
            if (next + o.w <= 4) { o.x = next; next += o.w; } else { o.x = ox; }
          }
          this.$nextTick(() => this.layoutTiles());
        }
      };
      const up = () => {
        target.removeEventListener('pointermove', move); target.removeEventListener('pointerup', up); target.removeEventListener('pointercancel', up);
        this.resizeId = null;
        this.relayout();
      };
      target.addEventListener('pointermove', move);
      target.addEventListener('pointerup', up);
      target.addEventListener('pointercancel', up);
    },
    tileDefaultTitle(a) {
      if (a.type === 'scanner') return (this.scannerById(a.scanner_id) || {}).name || 'Scannername';
      if (a.type === 'integration') return (this.profiles.find(p => p.id === +a.profile_id) || {}).name || 'Profilname';
      return { welcome: 'Willkommen bei smart-scan', progress: 'Scan-Fortschritt', recent_jobs: 'Letzte Jobs', services: 'Dienste',
        stats: '30 Tage', buttons: 'Tastendrücke' }[a.type] || '';
    },
    openEditTile(t) {
      const c = t.config || {};
      this.at = { editId: t.id, type: t.type, w: t.w, scanner_id: c.scanner_id || '', profile_id: c.profile_id || '',
        label: (t.type === 'scanprofile' ? c.label : c.title) || '', color: c.color || '', text: c.text || '' };
    },
    resizeTile(t) {
      t.w = t.w >= 4 ? 1 : t.w + 1;
      if (t.x !== undefined && t.x !== null && t.x + t.w > 4) t.x = 4 - t.w;
      this.relayout();
    },
    tileTypeInfo(type) { return this.TILE_TYPES.find(x => x.type === type) || { label: type }; },
    openAddTile(type = 'scanprofile', profileId = '') { this.at = { type, text: '', w: 0, scanner_id: type === 'integration' ? '' : (this.status.scanners[0] || {}).id || '', profile_id: profileId, label: '', color: '' }; },
    async pinIntegrationProfile(p) {
      // Kachel für ein Integrationsprofil direkt anlegen und speichern
      if (this.tiles.some(t => t.type === 'integration' && +t.config.profile_id === p.id)) return this.toast('Kachel ist schon auf der Übersicht');
      this.tiles.push({ id: this.tileId(), type: 'integration', w: 2, config: { profile_id: p.id } });
      await this.run(() => api('/api/dashboard', { method: 'PUT', body: { tiles: this.tiles } }), 'Kachel auf der Übersicht angelegt');
    },
    addTile() {
      const a = this.at, info = this.tileTypeInfo(a.type), config = {};
      if (a.type === 'scanprofile' || a.type === 'scanner') {
        if (!a.scanner_id) return this.toast('Bitte einen Scanner wählen', 'error');
        config.scanner_id = +a.scanner_id;
      }
      if (a.type === 'integration') {
        if (!a.profile_id) return this.toast('Bitte ein Integrationsprofil wählen', 'error');
        config.profile_id = +a.profile_id;
        if (a.scanner_id) config.scanner_id = +a.scanner_id;
        if ((a.label || '').trim()) config.title = a.label.trim();
      } else if (a.type === 'scanprofile') {
        if (!a.profile_id) return this.toast('Bitte ein Profil wählen', 'error');
        config.profile_id = +a.profile_id;
        if (a.label) config.label = a.label;
      } else if (a.type !== 'heading' && a.type !== 'integration' && (a.label || '').trim()) {
        config.title = a.label.trim();
      }
      if (a.type === 'heading') {
        if (!(a.text || '').trim()) return this.toast('Bitte einen Text eingeben', 'error');
        config.text = a.text.trim();
      }
      if (a.color) config.color = a.color;
      const w = a.type === 'heading' ? 4 : (a.w || info.w);
      if (a.editId) {
        const t = this.tiles.find(x => x.id === a.editId);
        if (t) {
          t.config = config;
          t.w = w;
          if (t.x !== undefined && t.x !== null && t.x + t.w > 4) t.x = 4 - t.w;
        }
        this.at = null;
        return this.relayout();
      }
      this.tiles.push({ id: this.tileId(), type: a.type, w, ...(a.type === 'heading' ? { x: 0 } : {}), config });
      this.at = null;
      this.relayout();
      this.$nextTick(() => { const el = document.getElementById('tilegrid'); if (el) el.lastElementChild?.scrollIntoView({ behavior: 'smooth', block: 'center' }); });
    },
    async pinProfile(scanner, profile) {
      // Außerhalb des Bearbeitungsmodus direkt speichern
      if (this.tiles.some(t => t.type === 'scanprofile' && t.config.scanner_id === scanner.id && t.config.profile_id === profile.id))
        return this.toast('Ist bereits auf dem Dashboard');
      const tiles = [...clone(this.tiles), { id: this.tileId(), type: 'scanprofile', w: 1, config: { scanner_id: scanner.id, profile_id: profile.id } }];
      const r = await this.run(() => api('/api/dashboard', { method: 'PUT', body: { tiles } }), `„${profile.name}“ auf dem Dashboard abgelegt`);
      if (r) this.tiles = tiles;
    },
    scannerById(id) { return this.status.scanners.find(s => s.id == id); },
    // Profil-Buttons einheitlich in der Akzentfarbe; eine im Kachel-Dialog gewählte Farbe hat Vorrang
    tileColor(t) { return (t.config && t.config.color) || PROFILE_COLOR; },
    profileColor(p) { return PROFILE_COLOR; },
    // Scannen nur, wenn der Scanner wirklich bereit ist (Standby weckt der Scan auf) – nicht bei Fehler,
    // „wird geprüft“, ausgeschaltet, Agent offline, belegt oder umgezogen
    scannerReady(sc) { return !!(sc && sc.enabled && ['ready', 'standby'].includes(sc.status.state)); },
    spReady(t) { return this.scannerReady(this.scannerById(t.config.scanner_id)) && !!this.profileById(t.config.profile_id); },
    spBlocked(t) {
      const sc = this.scannerById(t.config.scanner_id);
      if (!sc) return 'Scanner wurde entfernt';
      if (!this.profileById(t.config.profile_id)) return 'Profil wurde gelöscht';
      if (!sc.enabled) return 'Scanner ist deaktiviert';
      return this.scannerReady(sc) ? '' : 'Scanner nicht bereit: ' + sc.status.label;
    },
    spLabel(t) { return this.scannerShortLabel(this.scannerById(t.config.scanner_id)); },
    // Kurzer Scannerstatus für Kacheln: „Name · aus“
    scannerShortLabel(sc) {
      if (!sc) return 'Scanner fehlt';
      const short = { ready: 'bereit', standby: 'Standby', busy: 'scannt …', off: 'aus', unknown: 'Agent offline', error: 'Fehler', checking: 'wird geprüft …', moved: 'anderer Agent' }[sc.status.state] || '';
      return `${sc.name} · ${short}`;
    },
    profileById(id) { return this.profiles.find(p => p.id == id); },
    async runProfile(scannerId, profileId) {
      if (this.editMode) return;
      const sc = this.scannerById(scannerId);
      if (!sc) return;
      const r = await this.run(() => api('/api/scan', { method: 'POST', body: { scanner_id: sc.id, profile_id: +profileId } }),
        'Scan gestartet – bitte Papier einlegen');
      if (r) this.loadJobs();
    },
    setupSteps() {
      return [
        { done: this.status.agents.length > 0, html: 'Agent am Scanner starten – Anleitung unter <a href="#system">System</a>' },
        { done: this.profiles.length > 0, html: '<a href="#profiles">Profile</a> anlegen, am schnellsten über „Vorlagen“ oder per Import' },
        { done: this.targets.length > 0, html: '<a href="#targets">Speicherziel</a> anlegen, z. B. Nextcloud (optional)' },
        { done: this.status.scanners.length > 0, html: '<a href="#scanners">Scanner hinzufügen</a> und die Tasten belegen' },
        { done: this.status.workers.length > 0, html: 'Processor (OCR) verbinden – unter <a href="#system">System</a>' },
      ];
    },
    progressJobs() {
      const recent = Date.now() - 10 * 60 * 1000;
      return this.jobs.filter(j => this.active(j) || j.state === 'review' || (j.finished_at && new Date(j.finished_at + 'Z').getTime() > recent)).slice(0, 8);
    },
    jobPercent(j) {
      if (['done', 'partial'].includes(j.state)) return 100;
      if (['pending', 'scanning', 'uploading', 'queued'].includes(j.state)) return null;  // unbestimmt
      return j.percent;
    },
    buttonsOn(scanner, profile) {
      return (scanner.buttons || []).filter(b => b.profile_id === profile.id)
        .map(b => b.button + ' ' + this.functionLabel(b.function)).join(', ');
    },
    // Profile-Seite: „Global“ (gelten für alle Scanner), danach je Scanner nur dessen eigene Profile
    profileGroups() {
      const std = this.stdProfiles();
      const known = new Set(this.status.scanners.map(s => s.id));
      const groups = [{ key: 'global', global: true, scanner: null, profiles: std.filter(p => !p.scanner_ids.length) }];
      for (const sc of this.status.scanners)
        groups.push({ key: 'sc' + sc.id, scanner: sc, profiles: std.filter(p => p.scanner_ids.includes(sc.id)) });
      const orphan = std.filter(p => p.scanner_ids.length && !p.scanner_ids.some(id => known.has(id)));
      if (orphan.length) groups.push({ key: 'orphan', scanner: null, profiles: orphan, orphan: true });
      return groups;
    },
    // Geltungsbereich eines Profils: [Symbol, Text] – global, mehrere Scanner, ein Scanner
    profileScope(p) {
      const n = (p.scanner_ids || []).length;
      return !n ? ['globe', 'Gilt für alle Scanner'] : n > 1 ? ['layers', `Gilt für ${n} Scanner`] : ['scanner', 'Gilt für einen Scanner'];
    },
    // Tastenbelegungen eines globalen Profils über alle Scanner („Büro: scan“)
    globalButtons(p) {
      const many = this.status.scanners.length > 1;
      return this.status.scanners.map(sc => [sc, this.buttonsOn(sc, p)]).filter(x => x[1])
        .map(([sc, b]) => 'Taste ' + b + (many ? ' · ' + sc.name : ''));
    },
    // Globales Profil scannen/anheften: bei einem Scanner direkt, sonst Scanner auswählen
    globalAction(kind, p) {
      const scs = this.status.scanners.filter(s => !p.scanner_ids.length || p.scanner_ids.includes(s.id));
      if (!scs.length) return this.toast('Kein passender Scanner', 'error');
      if (scs.length === 1) return kind === 'run' ? this.runProfile(scs[0].id, p.id) : this.pinProfile(scs[0], p);
      this.scPick = { kind, profile: p, scanners: scs };
    },
    scPickDo(sc) {
      const { kind, profile } = this.scPick;
      this.scPick = null;
      kind === 'run' ? this.runProfile(sc.id, profile.id) : this.pinProfile(sc, profile);
    },
    // Gemeinsame Standardprofile (Admin) – eigene Profile eines Benutzers haben einen Besitzer
    stdProfiles() { return this.profiles.filter(p => (p.kind || 'standard') !== 'integration' && p.owner_id == null); },
    stdProfilesFor(sc) { return this.profilesFor(sc).filter(p => (p.kind || 'standard') !== 'integration' && p.owner_id == null); },
    ownProfiles() { return this.profiles.filter(p => (p.kind || 'standard') !== 'integration' && p.owner_id != null && p.owner_id === this.me.id); },
    integrationProfiles() { return this.profiles.filter(p => p.kind === 'integration'); },
    canEditProfile(p) { return (p.kind === 'integration' || p.owner_id != null) ? p.owner_id === this.me.id : this.isAdmin(); },
    // sc: Scanner, unter dem das Profil geöffnet wurde (für den Hinweis „gilt für alle Scanner“)
    openProfile(p, sc = null) {
      if (!this.canEditProfile(p)) return this.toast('Standardprofile ändern nur Admins', 'error');
      this.newProfileWizard(p);
      this.pw.fromScanner = sc ? { id: sc.id, name: sc.name } : null;
      this.pw.asCopy = null;
    },
    pwSharedHint() {
      const pw = this.pw;
      return !!(pw && pw.edit && !pw.asCopy && (pw.data.kind || 'standard') === 'standard' && pw.data.owner_id == null && this.isAdmin() && !pw.data.scanner_ids.length
                && this.status.scanners.length > 1);
    },
    pwOtherScanners() {
      const from = this.pw.fromScanner;
      const names = this.status.scanners.filter(s => !from || s.id !== from.id).map(s => `„${s.name}“`);
      return names.length > 1 ? names.slice(0, -1).join(', ') + ' und ' + names[names.length - 1] : (names[0] || '');
    },
    // Für den Knopf „eigenes Profil nur für …“: der Scanner, unter dem geöffnet wurde, sonst alle (max. 3)
    pwForkTargets() {
      const from = this.pw.fromScanner;
      return from ? [from] : this.status.scanners.slice(0, 3).map(s => ({ id: s.id, name: s.name }));
    },
    // Statt das gemeinsame Profil zu ändern: aktuellen Stand (inkl. schon gemachter Änderungen) als neues
    // Profil nur für diesen Scanner speichern – das Original bleibt unverändert
    pwForkForScanner(sc) {
      const pw = this.pw;
      pw.fromScanner = sc;
      const keys = (this.status.scanners.find(s => s.id === sc.id) || {}).buttons || [];
      pw.asCopy = { from: pw.data.name, keys: keys.some(b => b.profile_id === pw.id) };
      pw.data.name = `${pw.data.name} – ${sc.name}`;
      pw.data.scanner_ids = [sc.id];
      if (pw.data.settings) delete pw.data.settings.preset;
    },
    pwUndoFork() {
      const pw = this.pw;
      pw.data.name = pw.asCopy.from;
      pw.data.scanner_ids = [];
      pw.asCopy = null;
    },

    // ------------------------------------------------------------- Helfer
    // Immer nur eine Meldung: eine neue ersetzt die vorige (Fehler werden nicht von einer
    // gleichzeitig kommenden Erfolgsmeldung verdrängt)
    toast(msg, kind = 'info') {
      const cur = this.toasts[0];
      if (cur && cur.kind === 'error' && kind !== 'error' && Date.now() - cur.at < 2500) return;
      const t = { id: Math.random(), msg, kind, at: Date.now() };
      this.toasts = [t];
      clearTimeout(this._toastTimer);
      this._toastTimer = setTimeout(() => { this.toasts = this.toasts.filter(x => x.id !== t.id); }, kind === 'error' ? 8000 : 4000);
    },
    async run(fn, okMsg) {
      try { const r = await fn(); if (okMsg) this.toast(okMsg); return r; }
      catch (e) { this.toast(e.message, 'error'); }
    },
    fmtDate(s) { if (!s) return ''; const d = new Date(s.endsWith('Z') ? s : s + 'Z'); return d.toLocaleString('de-DE', { dateStyle: 'short', timeStyle: 'medium' }); },
    fmtSize(b) { if (!b) return ''; return b > 1048576 ? (b / 1048576).toFixed(1) + ' MB' : Math.round(b / 1024) + ' kB'; },
    ago(s) {
      const d = (Date.now() - new Date(s + 'Z').getTime()) / 1000;
      if (d < 60) return `vor ${Math.round(d)} s`; if (d < 3600) return `vor ${Math.round(d / 60)} min`;
      return `vor ${Math.round(d / 3600)} h`;
    },
    active(j) { return ['pending', 'scanning', 'uploading', 'queued', 'processing', 'delivering'].includes(j.state); },
    activeJobs() { return this.jobs.filter(j => this.active(j)); },
    profileName(id) { const p = this.profiles.find(p => p.id == id); return p ? p.name : `#${id}`; },
    targetName(id) { const t = this.targets.find(t => t.id == id); return t ? t.name : `#${id}`; },
    targetType(type) { return this.targetTypes.find(t => t.type === type) || { fields: [] }; },
    // Speicherziele nach Kategorie (Cloud, Netzwerk, DMS, Versand) – Reihenfolge wie vom Server vorgegeben
    targetCategories() {
      const cats = [];
      for (const t of this.targetTypes) {
        if (!cats.some(c => c.key === t.category)) {
          cats.push({ key: t.category, label: t.category_label, icon: t.category_icon, color: t.category_color,
                      types: this.targetTypes.filter(x => x.category === t.category) });
        }
      }
      return cats;
    },
    targetWhere(t) {
      const c = t.config || {};
      return (t.type === 'email' ? c.recipients : '') || c.url || c.host || c.server || c.path || c.bucket || '';
    },
    integrationGroups() {
      const types = [...new Set(this.integrations.map(i => i.type))];
      return types.map(type => { const t = this.integrationType(type); return { type, label: t.label, color: t.color, icon: t.icon, items: this.integrations.filter(i => i.type === type) }; });
    },
    targetGroups() {
      return this.targetCategories().map(c => ({ ...c, targets: this.targets.filter(t => this.targetType(t.type).category === c.key) }))
        .filter(g => g.targets.length);
    },
    profilesFor(scanner) { return this.profiles.filter(p => !p.scanner_ids.length || p.scanner_ids.includes(scanner.id)); },
    statusClass(st) { return 'st-' + (st ? st.state : 'unknown'); },
    pageBadge(p) {
      const a = p.analysis || {};
      if (p.override === 'keep') return { text: 'Manuell behalten', cls: 'b-keep' };
      if (p.override === 'remove') return { text: 'Manuell entfernt', cls: 'b-remove' };
      if (!a.analysed) return { text: a.keep === undefined ? 'Noch nicht analysiert' : 'Nicht geprüft', cls: 'b-neutral' };
      if (a.keep === false) return { text: 'Leer – entfernt' + (a.uncertain ? ' (unsicher)' : ''), cls: 'b-remove' };
      return { text: a.blank ? 'Leer – behalten' : 'Inhalt erkannt' + (a.uncertain ? ' (unsicher)' : ''), cls: 'b-keep' };
    },

    // ------------------------------------------------------------- Scannen
    async quickScan(sc) {
      if (this.editMode) return;
      const pid = this.quick[sc.id] || sc.default_profile_id || (this.stdProfilesFor(sc)[0] || {}).id;
      if (!pid) return this.toast('Bitte zuerst ein Profil anlegen', 'error');
      const r = await this.run(() => api('/api/scan', { method: 'POST', body: { scanner_id: sc.id, profile_id: +pid } }),
        'Scan gestartet – bitte Papier einlegen');
      if (r) await this.loadJobs();
    },
    async cancelJob(j) { await this.run(() => api(`/api/jobs/${j.id}/cancel`, { method: 'POST' }), 'Abgebrochen'); },
    async redeliverJob(j) { await this.run(() => api(`/api/jobs/${j.id}/redeliver`, { method: 'POST' }), 'Ablage wird wiederholt'); this.openJob(j.id); },
    async reprocessJob(j) { await this.run(() => api(`/api/jobs/${j.id}/reprocess`, { method: 'POST' }), 'Neu eingereiht'); this.openJob(j.id); },
    // Jobliste: Zeile nach links wischen → Löschen-Button
    swipeStart(ev, j) {
      if (this.active(j) || (ev.pointerType === 'mouse' && ev.button !== 0)) return;
      const row = ev.currentTarget, x0 = ev.clientX, y0 = ev.clientY, W = 96;
      const base = this.swipeOpen === j.id ? -W : 0;
      let mode = null, dx = base;
      const move = (e) => {
        const mx = e.clientX - x0, my = e.clientY - y0;
        if (!mode) {
          if (Math.abs(mx) < 8 && Math.abs(my) < 8) return;
          mode = Math.abs(mx) > Math.abs(my) * 1.2 ? 'h' : 'v';   // senkrecht = normal scrollen
          if (mode !== 'h') return end();
          try { row.setPointerCapture(e.pointerId); } catch (err) {}
          row.classList.add('dragging'); row.parentElement.classList.add('swiping');
          if (this.swipeOpen && this.swipeOpen !== j.id) this.swipeOpen = null;
        }
        dx = Math.max(-W * 1.3, Math.min(0, base + mx));
        row.style.transform = `translateX(${dx}px)`;
      };
      const end = () => {
        row.removeEventListener('pointermove', move); row.removeEventListener('pointerup', end); row.removeEventListener('pointercancel', end);
        if (mode === 'h') {
          row.classList.remove('dragging'); row.style.transform = '';
          const box = row.parentElement; clearTimeout(box._swT);
          box._swT = setTimeout(() => box.classList.remove('swiping'), 250);   // erst nach dem Zurückgleiten ausblenden
          this.swipeOpen = dx < -W * 0.4 ? j.id : null;
          row._swiped = Date.now();   // folgenden Klick nicht als „öffnen“ werten
        }
      };
      row.addEventListener('pointermove', move); row.addEventListener('pointerup', end); row.addEventListener('pointercancel', end);
    },
    swipeClick(ev, j) {
      const row = ev.currentTarget;
      if ((row._swiped && Date.now() - row._swiped < 400) || this.swipeOpen === j.id) {
        ev.preventDefault();          // nach dem Wischen oder bei offener Zeile: nur schließen
        if (this.swipeOpen === j.id && !(row._swiped && Date.now() - row._swiped < 400)) this.swipeOpen = null;
      }
    },
    async swipeDelete(j) {
      this.swipeOpen = null;
      const r = await this.run(() => api(`/api/jobs/${j.id}`, { method: 'DELETE' }), `Job „${j.profile_name}“ gelöscht`);
      if (r) this.jobs = this.jobs.filter(x => x.id !== j.id);
    },
    async deleteJob(j) {
      if (!confirm('Job inkl. Rohdaten löschen?')) return;
      await this.run(() => api(`/api/jobs/${j.id}`, { method: 'DELETE' }), 'Gelöscht');
      this.go('jobs');
    },
    // ----------------------------------------------------- Scanner-Wizard
    newScannerWizard(existing = null) {
      this.sw = {
        step: 1, edit: !!existing, id: existing ? existing.id : null, options: null, optLoading: false,
        showAllOptions: false, lastPress: null, manual: { button: 'scan', function: '', profile_id: '' },
        overrideKey: '', overrideVal: '',
        data: existing ? clone({ name: existing.name, agent_id: existing.agent_id, device: existing.device,
          vendor: existing.vendor, model: existing.model, enabled: existing.enabled, buttons: existing.buttons,
          paper_trigger: existing.paper_trigger || {}, overrides: existing.overrides || {},
          default_profile_id: existing.default_profile_id })
          : { name: '', agent_id: '', device: '', vendor: '', model: '', enabled: true, buttons: [],
            paper_trigger: { enabled: false, profile_id: '', delay_s: 3 }, overrides: { device_options: {} },
            default_profile_id: null },
      };
      if (!this.sw.data.overrides.device_options) this.sw.data.overrides.device_options = {};
      if (existing) { this.sw.step = 2; this.sw.maxStep = 5; this.loadScannerOptions(true); }
    },
    // Fujitsu: Funktionstaste am Display (1–9, C). Das Backend liefert eine Zahl 0–15;
    // zweistellige Werte entsprechen der Hex-Ziffer am Display (12 → „C“).
    FUNCTION_CHOICES: [1, 2, 3, 4, 5, 6, 7, 8, 9, 12],
    functionLabel(v) {
      if (v === null || v === undefined || v === '') return 'beliebig';
      const n = +v;
      return n >= 10 && n <= 15 ? n.toString(16).toUpperCase() : String(n);
    },
    liveFunction(agentId, device) {
      const a = this.status.agents.find(x => x.id === agentId);
      const st = a && a.states ? a.states[device] : null;
      return st && st.function !== undefined ? st.function : null;
    },
    mappedProfile(buttons, button, fn) {
      const exact = buttons.find(b => b.button === button && b.function !== null && b.function !== undefined && b.function !== '' && +b.function === +fn);
      const any = buttons.find(b => b.button === button && (b.function === null || b.function === undefined || b.function === ''));
      const m = exact || any;
      return m ? this.profileName(m.profile_id) : null;
    },
    displayHint(sc) {
      // „Display 3 → Scan: S/W Dokument · Send to: –“
      const fn = sc.fn_display;
      if (fn === null || fn === undefined) return '';
      const parts = this.swButtonsFor(sc.buttons).map(b => `${b === 'scan' ? 'Scan' : (b === 'email' ? 'Send to' : b)}: ${this.mappedProfile(sc.buttons, b, fn) || '–'}`);
      return `Display ${this.functionLabel(fn)} → ${parts.join(' · ')}`;
    },
    swButtonsFor(buttons) { const s = new Set(['scan', ...buttons.map(b => b.button)]); return [...s]; },
    suggestScriptMapping() {
      // Belegung wie im bisherigen scanbd-Script: Scan + Funktion 1–5
      const byName = n => (this.profiles.find(p => p.name === n) || {}).id;
      const four = ['Halbton (Diffusion)', 'Kreuzschraffur (Dither)', 'Halbton / Kreuzschraffur'].find(n => byName(n)) || 'S/W Stapel mit Trennblatt';
      const plan = [[1, 'S/W Dokument'], [2, 'Farbe'], [3, 'Graustufen'], [4, four], [5, 'Belege / Auto-Länge']];
      const missing = plan.filter(([, n]) => !byName(n)).map(([, n]) => n);
      if (missing.length === plan.length) return this.toast('Zuerst unter Profile → „Vorlagen“ die passenden Vorlagen hinzufügen', 'error');
      let added = 0;
      for (const [fn, name] of plan) {
        const pid = byName(name);
        if (!pid) continue;
        const ex = this.sw.data.buttons.find(b => b.button === 'scan' && +b.function === fn);
        if (ex) ex.profile_id = pid; else { this.sw.data.buttons.push({ button: 'scan', function: fn, profile_id: pid }); added++; }
      }
      this.sw.data.buttons.sort((a, b) => (a.button + String(a.function ?? 0).padStart(2, '0')).localeCompare(b.button + String(b.function ?? 0).padStart(2, '0')));
      this.toast(`Belegung übernommen${missing.length ? ' – fehlende Profile: ' + missing.join(', ') : ''}`);
    },
    swSteps() {
      return [
        { title: 'Gerät wählen', short: 'Gerät', desc: 'Scanner, den einer der verbundenen Agents gefunden hat.' },
        { title: 'Allgemein', desc: 'Name, Status und Standard-Profil.' },
        { title: 'Tasten belegen', short: 'Tasten', desc: 'Welche Taste (und Funktionsnummer am Display) welches Profil startet.' },
        { title: 'Automatik & Geräte-Optionen', short: 'Automatik', desc: 'Scan beim Einlegen und Optionen nur für diesen Scanner.' },
        { title: 'Prüfen & speichern', short: 'Prüfen', desc: 'Alles auf einen Blick – „Ändern“ springt direkt zum Schritt.' },
      ];
    },
    // Im Bearbeitungsmodus jeder Schritt, sonst bereits besuchte; ohne Gerät nur Schritt 1
    swCanGo(n) { return n >= 1 && n <= 5 && (n === 1 || !!this.sw.data.device) && (this.sw.edit || n <= (this.sw.maxStep || 1)); },
    swGo(n) {
      if (n < 1 || n > 5 || (!this.sw.data.device && n > 1)) return;
      if (n > 1 && !this.sw.data.name) return this.toast('Bitte einen Namen eingeben', 'error');
      this.sw.step = n; this.sw.maxStep = Math.max(this.sw.maxStep || 1, n);
      this.$nextTick(() => document.querySelector('.sheet-body')?.scrollTo(0, 0));
    },
    swReview() {
      const d = this.sw.data;
      return [
        { step: 2, label: 'Name', value: d.name + (d.enabled ? '' : ' (inaktiv)') },
        { step: 1, label: 'Gerät', value: `${d.device} · Agent ${this.agentDisplay(d.agent_id)}` },
        { step: 2, label: 'Standard-Profil', value: d.default_profile_id ? this.profileName(d.default_profile_id) : '–' },
        { step: 3, label: 'Tasten', value: d.buttons.map(b => `${b.button} ${this.functionLabel(b.function)} → ${this.profileName(b.profile_id)}`).join(', ') || 'keine' },
        { step: 4, label: 'Auto-Scan', value: d.paper_trigger.enabled ? `${this.profileName(d.paper_trigger.profile_id)} nach ${d.paper_trigger.delay_s || 3} s` : 'aus' },
        { step: 4, label: 'Geräte-Optionen', value: Object.entries(d.overrides.device_options).map(([k, v]) => k + '=' + v).join(', ') || 'keine' },
      ];
    },
    unconfiguredDevices() {
      const used = new Set(this.status.scanners.filter(s => !this.sw || s.id !== this.sw.id).map(s => s.agent_id + '|' + s.device));
      const out = [];
      for (const a of this.status.agents) for (const d of a.devices || [])
        out.push({ agent: a, dev: d, used: used.has(a.id + '|' + d.name) });
      return out;
    },
    pickDevice(a, d) {
      const multi = this.status.agents.length > 1;
      Object.assign(this.sw.data, { agent_id: a.id, device: d.name, vendor: d.vendor, model: d.model,
        name: this.sw.data.name || (`${d.vendor} ${d.model}`.trim() + (multi ? ` (${a.display})` : '')) });
      this.sw.options = null;
      this.sw.step = 2; this.sw.maxStep = Math.max(this.sw.maxStep || 1, 2); this.loadScannerOptions(true);
    },
    async loadScannerOptions(request = false) {
      if (!this.sw) return;
      const { agent_id, device } = this.sw.data;
      this.sw.optLoading = true;
      if (request) await this.run(() => api(`/api/agents/${encodeURIComponent(agent_id)}/describe`, { method: 'POST', body: { device } }));
      const r = await api(`/api/agents/${encodeURIComponent(agent_id)}/options?device=${encodeURIComponent(device)}`);
      if (r && r.options) { this.sw.options = r; this.sw.optLoading = false; }
      else setTimeout(() => this.sw && this.sw.optLoading && this.loadScannerOptions(false), 2500);
    },
    swButtons() {
      const o = (this.sw.options || {}).options || [];
      const state = ['page-loaded', 'top-edge', 'cover-open', 'power-save', 'double-feed', 'omr-df', 'card-loaded', 'manual-feed', 'ink-low', 'function'];
      const b = o.filter(x => x.sensor && x.type === 'bool' && !state.includes(x.name) && !x.name.endsWith('-paper')).map(x => x.name);
      return b.length ? b : ['scan', 'email'];
    },
    swHasFunction() { return ((this.sw.options || {}).options || []).some(o => o.name === 'function'); },
    swSensors() { return ((this.sw.options || {}).options || []).filter(o => o.sensor); },
    swSettable() { return ((this.sw.options || {}).options || []).filter(o => !o.sensor && o.type !== 'group' && o.type !== 'button'); },
    commitDraftMapping() {
      const m = this.sw.manual;
      if (!m.button || !m.profile_id) return;
      const f = m.function === '' || m.function === null || m.function === undefined ? null : +m.function;
      const ex = this.sw.data.buttons.find(b => b.button === m.button && (b.function ?? null) === f);
      if (ex) { ex.profile_id = +m.profile_id; this.toast(`Belegung ${m.button} / ${this.functionLabel(f)} aktualisiert`); }
      else this.sw.data.buttons.push({ button: m.button, function: f, profile_id: +m.profile_id });
      this.sw.manual = { button: m.button, function: '', profile_id: '' };   // neue leere Zeile
    },
    isDuplicateMapping(b) {
      const f = b.function ?? null;
      return this.sw.data.buttons.filter(x => x.button === b.button && (x.function ?? null) === f).length > 1;
    },
    swButtonOptions(current) { const o = this.swButtons(); return o.includes(current) ? o : [current, ...o]; },
    functionOptions(current) {
      const o = [...this.FUNCTION_CHOICES];
      if (current !== null && current !== undefined && current !== '' && !o.includes(+current)) o.push(+current);
      return o;
    },
    addMapping(button, func, profile_id) {
      if (!profile_id) return this.toast('Bitte ein Profil wählen', 'error');
      const f = (func === '' || func === null || func === undefined) ? null : +func;
      if (this.sw.data.buttons.some(b => b.button === button && (b.function ?? null) === f))
        return this.toast(`Taste ${button} / Funktion ${this.functionLabel(f)} ist bereits belegt`, 'error');
      this.sw.data.buttons.push({ button, function: f, profile_id: +profile_id });
      this.sw.data.buttons.sort((a, b) => (a.button + (a.function ?? 0)).localeCompare(b.button + (b.function ?? 0)));
    },
    async simulateButton(button, func) {
      await this.run(() => api(`/api/agents/${encodeURIComponent(this.sw.data.agent_id)}/simulate-button`, { method: 'POST',
        body: { button, function: func === '' ? null : +func } }));
    },
    addOverride() {
      if (!this.sw.overrideKey) return;
      this.sw.data.overrides.device_options[this.sw.overrideKey] = this.sw.overrideVal;
      this.sw.overrideKey = ''; this.sw.overrideVal = '';
    },
    async saveScanner() {
      this.commitDraftMapping();
      if (this.sw.overrideKey && this.sw.overrideVal !== '') this.addOverride();
      if (this.sw.data.buttons.some(b => this.isDuplicateMapping(b))) return this.toast('Doppelte Tastenbelegung – bitte korrigieren', 'error');
      const d = clone(this.sw.data);
      d.buttons = d.buttons.map(b => ({ button: b.button, function: b.function === '' || b.function === undefined ? null : b.function, profile_id: +b.profile_id }));
      if (d.paper_trigger) d.paper_trigger.profile_id = d.paper_trigger.profile_id ? +d.paper_trigger.profile_id : null;
      d.default_profile_id = d.default_profile_id ? +d.default_profile_id : null;
      const r = await this.run(() => this.sw.edit
        ? api(`/api/scanners/${this.sw.id}`, { method: 'PUT', body: d })
        : api('/api/scanners', { method: 'POST', body: d }), 'Scanner gespeichert');
      if (r) { this.sw = null; this.loadStatus(); }
    },
    async deleteScanner(sc) {
      if (!confirm(`Scanner „${sc.name}“ entfernen?`)) return;
      await this.run(() => api(`/api/scanners/${sc.id}`, { method: 'DELETE' }), 'Entfernt');
      this.loadStatus();
    },
    agentGroups() {
      // Scanner nach Agent (= Raspberry Pi / Standort) gruppieren, inkl. noch nicht eingerichteter Geräte
      const groups = this.status.agents.map(a => ({
        agent: a, scanners: this.status.scanners.filter(sc => sc.agent_id === a.id),
        free: (a.devices || []).filter(d => !this.status.scanners.some(sc => sc.agent_id === a.id && sc.device === d.name)),
      }));
      const known = new Set(this.status.agents.map(a => a.id));
      const orphan = this.status.scanners.filter(sc => !known.has(sc.agent_id));
      if (orphan.length) groups.push({ agent: null, scanners: orphan, free: [] });
      return groups;
    },
    // Auf-/Zuklappen (Agents standardmäßig offen, Scanner-Details standardmäßig zu); im Browser gemerkt
    isCollapsed(kind, id, def = false) { const v = this.collapsed[kind + ':' + id]; return v === undefined ? def : v; },
    toggleCollapse(kind, id, def = false) {
      this.collapsed = { ...this.collapsed, [kind + ':' + id]: !this.isCollapsed(kind, id, def) };
      try { localStorage.setItem('ss_collapsed', JSON.stringify(this.collapsed)); } catch (e) {}
    },
    agentSubline(g) {
      const a = g.agent;
      const n = g.scanners.length, cnt = n === 1 ? '1 Scanner' : `${n} Scanner`;
      const neu = g.free.length ? ` · ${g.free.length} neu` : '';
      if (!a) return cnt;
      const ident = a.name !== a.display ? a.name : (a.hostname && a.hostname !== a.display ? a.hostname : '');
      return [a.online ? 'online' : 'offline ' + this.ago(a.last_seen), ident, cnt + neu, 'v' + a.version]
        .filter(Boolean).join(' · ');
    },
    scannerSubline(sc) {
      const parts = [sc.status.label.replace(/^Eingeschaltet und bereit$/, 'bereit').replace(/^Eingeschaltet – /, '').replace(/^Eingeschaltet \((.+)\)$/, '$1')];
      if (!sc.enabled) parts.push('deaktiviert');
      const fn = sc.fn_display;
      if (fn !== null && fn !== undefined) {
        const prof = this.mappedProfile(sc.buttons, 'scan', fn);
        if (prof) parts.push(`Display ${this.functionLabel(fn)} → ${prof}`);
      } else if (sc.buttons.length) {
        parts.push(sc.buttons.length === 1 ? '1 Taste belegt' : `${sc.buttons.length} Tasten belegt`);
      }
      return parts.join(' · ');
    },
    buttonLabel(b) { return { scan: 'Scan', email: 'Send to', copy: 'Copy', file: 'File', ocr: 'OCR' }[b] || b; },
    sortedButtons(btns) {
      // Scan-Taste zuerst, dann nach Funktionsnummer (1–9, C …), „beliebig“ ans Ende
      const rank = (b) => (b.button === 'scan' ? 0 : 1) * 1000 + (b.function === null || b.function === undefined ? 999 : +b.function);
      return [...(btns || [])].sort((a, b) => rank(a) - rank(b));
    },
    scannerModel(sc) {
      // Hersteller/Modell nur zeigen, wenn es nicht schon im Namen steht
      const m = [sc.vendor, sc.model].filter(Boolean).join(' ');
      const norm = (x) => (x || '').toLowerCase().replace(/[^a-z0-9]/g, '');
      if (!m || (sc.model && norm(sc.name).includes(norm(sc.model).replace(/dj$|s$/, '')))) return '';
      return m;
    },
    agentDisplay(id) { const a = this.status.agents.find(a => a.id === id); return a ? a.display : id; },
    onlineCount(list) {
      const on = list.filter(n => n.online).length;
      return list.length ? `${on} von ${list.length} online` : '';
    },
    agentDevices(n) {
      const d = (n.devices || []).map(x => `${x.vendor} ${x.model}`.trim());
      if (d.length) return d.join(', ');
      return n.scanners === 1 ? '1 Scanner' : (n.scanners || 0) + ' Scanner';
    },
    workerState(n) {
      if (!n.online) return 'offline ' + this.ago(n.last_seen);
      const slots = n.slots || 1, run = n.running || 0;
      if (!run) return slots > 1 ? `frei · ${slots} parallel` : 'frei';
      return slots > 1 ? `${run} von ${slots} belegt` : 'arbeitet';
    },
    // Processor-Priorität: Zeile am Griff ziehen (Maus und Touch). Die Zeilen werden während
    // des Ziehens nur verschoben (transform) und erst beim Loslassen neu sortiert.
    wkStart(ev, n) {
      if (ev.pointerType === 'mouse' && ev.button !== 0) return;
      ev.preventDefault();
      const list = this.$refs.wklist, rows = [...list.querySelectorAll('.row.wk')];
      const from = rows.findIndex(r => r.dataset.id === n.id);
      if (from < 0) return;
      const boxes = rows.map(r => r.getBoundingClientRect()), h = boxes[from].height, y0 = ev.clientY;
      let to = from;
      this.wkDrag = { id: n.id };
      const grip = ev.currentTarget;
      try { grip.setPointerCapture(ev.pointerId); } catch (e) {}
      const move = (e) => {
        const dy = Math.max(boxes[0].top - boxes[from].top, Math.min(boxes[boxes.length - 1].bottom - boxes[from].bottom, e.clientY - y0));
        const mid = boxes[from].top + h / 2 + dy;
        to = boxes.findIndex(b => mid <= b.top + b.height / 2);
        if (to < 0) to = boxes.length - 1;
        if (to > from && mid < boxes[to].top + boxes[to].height / 2) to--;
        rows.forEach((r, i) => {
          if (i === from) r.style.transform = `translateY(${dy}px)`;
          else if (from < to && i > from && i <= to) r.style.transform = `translateY(${-h}px)`;
          else if (to < from && i >= to && i < from) r.style.transform = `translateY(${h}px)`;
          else r.style.transform = '';
        });
      };
      const end = async () => {
        grip.removeEventListener('pointermove', move); grip.removeEventListener('pointerup', end); grip.removeEventListener('pointercancel', end);
        rows.forEach(r => { r.style.transition = 'none'; r.style.transform = ''; });
        requestAnimationFrame(() => rows.forEach(r => { r.style.transition = ''; }));
        this.wkDrag = null;
        if (to === from) return;
        const ws = [...this.status.workers];
        ws.splice(to, 0, ws.splice(from, 1)[0]);
        this.status.workers = ws.map((w, i) => ({ ...w, prio: i + 1 }));
        await this.run(() => api('/api/workers/order', { method: 'PUT', body: { ids: ws.map(w => w.id) } }), 'Priorität gespeichert');
      };
      grip.addEventListener('pointermove', move); grip.addEventListener('pointerup', end); grip.addEventListener('pointercancel', end);
    },
    // ------------------------------------------------------ Integrationen
    async loadIntegrations() { try { this.integrations = await api('/api/integrations'); } catch (e) {} },
    integrationType(t) { return this.integrationTypes.find(x => x.type === t) || { label: t, fields: [], object_kinds: [], scan_fields: [], variables: [], icon: 'plug', color: '#5a6878' }; },
    integrationById(id) { return this.integrations.find(i => i.id === +id); },
    integrationObjects(integ, kind) { return ((integ && integ.objects) || {})[kind] || []; },
    tagStyle(o) { return o && o.color ? `--tagc:${o.color}; --tagt:${o.text_color || '#000'}` : ''; },
    async openIntegration(id) {
      try { this.integ = await api(`/api/integrations/${id}`); }
      catch (e) { this.integ = null; this.toast(e.message, 'error'); return this.go('integrations'); }
      const kinds = this.integrationType(this.integ.type).object_kinds;
      if (!kinds.some(k => k.key === this.integTab)) this.integTab = (kinds[0] || {}).key || '';
      this.integQ = '';
    },
    integFiltered() {
      if (!this.integ) return [];
      const q = this.integQ.trim().toLowerCase();
      return this.integrationObjects(this.integ, this.integTab).filter(o => !q || o.name.toLowerCase().includes(q));
    },
    async syncIntegration(i) {
      const r = await this.run(() => api(`/api/integrations/${i.id}/sync`, { method: 'POST' }), 'Abgleich abgeschlossen');
      if (r) { if (this.integ && this.integ.id === r.id) this.integ = r; await this.loadIntegrations(); }
    },
    async deleteIntegration(i) {
      if (!confirm(`Integration „${i.name}“ löschen?`)) return;
      const r = await this.run(() => api(`/api/integrations/${i.id}`, { method: 'DELETE' }), 'Integration gelöscht');
      if (r) { await this.loadIntegrations(); this.go('integrations'); }
    },
    async addIntegrationObject(integ, kind, name) {
      name = (name || '').trim();
      if (!name) return null;
      try {
        const o = await api(`/api/integrations/${integ.id}/objects`, { method: 'POST', body: { kind, name } });
        await this.loadIntegrations();
        if (this.integ && this.integ.id === integ.id) this.integ = await api(`/api/integrations/${integ.id}`);
        this.toast(`„${o.name}“ angelegt`);
        return o;
      } catch (e) { this.toast(e.message, 'error'); return null; }
    },
    async integNewObject() {
      const kind = this.integrationType(this.integ.type).object_kinds.find(k => k.key === this.integTab) || {};
      const name = prompt(`Neuer ${kind.label_one || 'Eintrag'} in „${this.integ.name}“:`, this.integQ);
      if (name) await this.addIntegrationObject(this.integ, this.integTab, name);
    },
    fmtNum(n) { return n == null ? '–' : Number(n).toLocaleString('de-DE'); },
    fmtBytes(n) {
      if (n == null) return '–';
      const u = ['B', 'KB', 'MB', 'GB', 'TB']; let i = 0; n = +n;
      while (n >= 1024 && i < u.length - 1) { n /= 1024; i++; }
      return n.toLocaleString('de-DE', { maximumFractionDigits: 1 }) + ' ' + u[i];
    },
    integMetaRows(i) {
      const m = i.meta || {};
      const rows = [
        ['Adresse', m.url], ['Paperless-Version', m.version], ['API-Version', m.api_version],
        ['Benutzer in Paperless', m.user ? m.user + (m.user_name ? ' (' + m.user_name + ')' : '') + (m.is_superuser ? ' · Superuser' : '') : ''],
        ['Dokumente', m.documents_total != null ? this.fmtNum(m.documents_total) : ''],
        ['Im Posteingang', m.documents_inbox != null ? this.fmtNum(m.documents_inbox) : ''],
        ['Erkannte Zeichen', m.character_count != null ? this.fmtNum(m.character_count) : ''],
        ['Server', m.server_os], ['Speicher frei', m.storage_total ? this.fmtBytes(m.storage_available) + ' von ' + this.fmtBytes(m.storage_total) : ''],
        ['Letzter Abgleich', this.fmtWhen(i.synced_at)],
      ];
      return rows.filter(r => r[1]);
    },
    // Wizard: Integration anlegen / bearbeiten
    newIntegrationWizard(existing = null) {
      const types = this.integrationTypes;
      const type = existing ? existing.type : '';
      const cfg = {};
      if (type) for (const f of this.integrationType(type).fields) cfg[f.name] = existing.config[f.name];
      this.iw = { step: existing ? 2 : 1, edit: !!existing, id: existing ? existing.id : null, type, name: existing ? existing.name : '',
                  config: cfg, test: null, testing: false, saving: false };
    },
    iwSteps() { return [{ title: 'Art' }, { title: 'Verbindung' }, { title: 'Prüfen & Import', short: 'Prüfen' }, { title: 'Name' }]; },
    iwPick(t) {
      this.iw.type = t.type; this.iw.config = {};
      for (const f of t.fields) this.iw.config[f.name] = f.default ?? '';
      this.iw.step = 2;
    },
    iwMissing() { return this.integrationType(this.iw.type).fields.filter(f => f.required && !this.iw.config[f.name]).map(f => f.label); },
    async iwTest() {
      this.iw.testing = true; this.iw.test = null;
      try { this.iw.test = { ok: true, ...(await api('/api/integrations/test', { method: 'POST', body: { type: this.iw.type, config: this.iw.config, id: this.iw.id } })) }; }
      catch (e) { this.iw.test = { ok: false, error: e.message }; }
      this.iw.testing = false;
      if (this.iw.test.ok && !this.iw.name) {
        const host = (this.iw.config.url || '').replace(/^https?:\/\//, '').split(/[/:]/)[0];
        this.iw.name = this.integrationType(this.iw.type).label + (host ? ' (' + host.split('.')[0] + ')' : '');
      }
    },
    async iwGo(n) {
      if (n < 1 || n > 4) return;
      if (n === 1 && this.iw.edit) return;
      if (n >= 2 && !this.iw.type) return this.toast('Bitte zuerst die Art wählen', 'error');
      if (n >= 3 && this.iwMissing().length) return this.toast('Bitte ausfüllen: ' + this.iwMissing().join(', '), 'error');
      if (n === 4 && !(this.iw.test && this.iw.test.ok)) return this.toast('Die Verbindung muss zuerst funktionieren', 'error');
      this.iw.step = n;
      if (n === 3) await this.iwTest();
    },
    async iwSave() {
      this.iw.saving = true;
      const body = { type: this.iw.type, name: this.iw.name, config: this.iw.config };
      const r = await this.run(() => this.iw.edit ? api(`/api/integrations/${this.iw.id}`, { method: 'PUT', body })
        : api('/api/integrations', { method: 'POST', body }), this.iw.edit ? 'Integration gespeichert' : 'Integration angelegt');
      this.iw.saving = false;
      if (r) {
        this.iw = null; await this.loadIntegrations();
        if (this.route === 'integration' && +this.routeArg === r.id) this.openIntegration(r.id); else this.go('integration', r.id);
      }
    },

    // ------------------------------------------------------- Mein Konto
    async loadAccount() {
      if (this.me.auth_disabled) return;
      try { this.account = { ...(await api('/api/account')), pw: {} }; } catch (e) { this.account = null; }
      try { this.apiKeys = await api('/api/account/api-keys'); } catch (e) { this.apiKeys = []; }
    },
    // ------------------------------------------------ API-Schlüssel (nur lesend, /api/v1)
    async createApiKey() {
      const name = prompt('Wofür ist der Schlüssel? (z. B. „Home Assistant“)', '');
      if (name === null) return;
      const r = await this.run(() => api('/api/account/api-keys', { method: 'POST', body: { name } }));
      if (r) { this.apiKeyNew = r; this.apiKeys = await api('/api/account/api-keys'); }
    },
    async renameApiKey(k) {
      const name = prompt('Neuer Name:', k.name);
      if (!name) return;
      await this.run(() => api(`/api/account/api-keys/${k.id}`, { method: 'PATCH', body: { name } }), 'Umbenannt');
      this.apiKeys = await api('/api/account/api-keys');
    },
    async deleteApiKey(k) {
      if (!confirm(`API-Schlüssel „${k.name}“ widerrufen? Programme, die ihn nutzen, bekommen danach keinen Zugriff mehr.`)) return;
      await this.run(() => api(`/api/account/api-keys/${k.id}`, { method: 'DELETE' }), 'Schlüssel widerrufen');
      this.apiKeys = await api('/api/account/api-keys');
    },
    apiBase() { return location.origin; },
    async saveAccount() {
      const r = await this.run(() => api('/api/account', { method: 'PUT', body: { display_name: this.account.display_name, email: this.account.email } }), 'Gespeichert');
      if (r) this.me = await api('/api/me');
    },
    async changePassword() {
      const f = this.account.pw || {};
      if ((f.new || '') !== (f.repeat || '')) return this.toast('Die neuen Passwörter stimmen nicht überein', 'error');
      const r = await this.run(() => api('/api/account/password', { method: 'POST', body: { current: f.current || '', new: f.new || '' } }), 'Passwort geändert – andere Sitzungen wurden abgemeldet');
      if (r) this.loadAccount();
    },
    async startTotp() { this.recoveryCodes = null; this.totpSetup = { ...(await api('/api/account/totp/setup', { method: 'POST' })), code: '' }; },
    async enableTotp() {
      try {
        const r = await api('/api/account/totp/enable', { method: 'POST', body: { ticket: this.totpSetup.ticket, code: this.totpSetup.code } });
        this.totpSetup = null; this.recoveryCodes = r.recovery_codes; this.toast('Zwei-Faktor-Anmeldung aktiviert');
        await this.loadAccount(); this.me = await api('/api/me');
      } catch (e) { this.toast(e.message, 'error'); }
    },
    async disableTotp() {
      const code = prompt('Zum Abschalten einen aktuellen Code aus der App (oder einen Wiederherstellungscode) eingeben:');
      if (!code) return;
      const r = await this.run(() => api('/api/account/totp/disable', { method: 'POST', body: { code } }), 'Zwei-Faktor-Anmeldung ausgeschaltet');
      if (r) { this.recoveryCodes = null; this.loadAccount(); this.me = await api('/api/me'); }
    },
    async newRecoveryCodes() {
      const code = prompt('Aktuellen Code aus der Authenticator-App eingeben:');
      if (!code) return;
      try { this.recoveryCodes = (await api('/api/account/totp/recovery', { method: 'POST', body: { code } })).recovery_codes; this.loadAccount(); }
      catch (e) { this.toast(e.message, 'error'); }
    },
    async addPasskey() {
      if (!this.passkeySupported()) return this.toast('Dieser Browser unterstützt keine Passkeys', 'error');
      const name = prompt('Name für diesen Passkey (z. B. „iPhone“ oder „YubiKey“):', /iPhone|iPad/.test(navigator.userAgent) ? 'iPhone' : /Android/.test(navigator.userAgent) ? 'Android' : 'Passkey');
      if (name === null) return;
      try {
        const opts = await api('/api/account/passkeys/begin', { method: 'POST' });
        const cred = await navigator.credentials.create({ publicKey: waCreationOptions(opts) });
        await api('/api/account/passkeys/finish', { method: 'POST', body: { credential: waCredentialJSON(cred), name } });
        this.toast('Passkey hinzugefügt'); this.loadAccount();
      } catch (e) {
        this.toast(e.name === 'NotAllowedError' ? 'Abgebrochen' : e.name === 'InvalidStateError' ? 'Dieser Passkey ist schon registriert' : (e.message || String(e)), 'error');
      }
    },
    async renamePasskey(pk) {
      const name = prompt('Neuer Name:', pk.name);
      if (!name) return;
      await this.run(() => api(`/api/account/passkeys/${pk.id}`, { method: 'PATCH', body: { name } }), 'Umbenannt');
      this.loadAccount();
    },
    async deletePasskey(pk) {
      if (!confirm(`Passkey „${pk.name}“ entfernen?`)) return;
      await this.run(() => api(`/api/account/passkeys/${pk.id}`, { method: 'DELETE' }), 'Passkey entfernt');
      this.loadAccount();
    },
    fmtWhen(iso) { return iso ? new Date(iso + (/Z|[+-]\d\d:\d\d$/.test(iso) ? '' : 'Z')).toLocaleString('de-DE', { dateStyle: 'short', timeStyle: 'short' }) : 'nie'; },
    LOGIN_METHODS: { password: 'Passwort', 'password+2fa': 'Passwort + 2FA', passkey: 'Passkey', oidc: 'SSO (OIDC)' },

    // --------------------------------------------------- Administration
    async loadAdmin() {
      try {
        const [u, a] = await Promise.all([api('/api/admin/users'), api('/api/admin/auth-settings')]);
        this.users = u; this.authSet = { ...a, oidcTest: null };
      } catch (e) { this.toast(e.message, 'error'); }
    },
    userForm(u = null) {
      this.uf = u ? { ...u, password: '', edit: true } : { username: '', display_name: '', email: '', role: 'user', password: '', disabled: false, edit: false, scanner_ids: null };
      this.uf.scanner_access = this.uf.scanner_ids == null ? 'all' : 'selected';
      this.uf.scanner_sel = [...(this.uf.scanner_ids || [])];
    },
    ufToggleScanner(id) {
      const a = this.uf.scanner_sel, i = a.indexOf(id);
      if (i >= 0) a.splice(i, 1); else a.push(id);
    },
    userScannerBadge(u) {
      if (u.role === 'admin' || u.scanner_ids == null) return '';
      const n = u.scanner_ids.filter(id => this.status.scanners.some(s => s.id === id)).length;
      return n ? n + ' Scanner' : 'kein Scanner';
    },
    async saveUser() {
      const f = this.uf, body = { username: f.username, display_name: f.display_name, email: f.email, role: f.role, password: f.password, disabled: f.disabled,
        scanner_access: f.scanner_access, scanner_ids: f.scanner_sel };
      const r = await this.run(() => f.edit ? api(`/api/admin/users/${f.id}`, { method: 'PUT', body }) : api('/api/admin/users', { method: 'POST', body }),
        f.edit ? 'Benutzer gespeichert' : 'Benutzer angelegt');
      if (r) { this.uf = null; this.loadAdmin(); if (f.id === this.me.id) this.me = await api('/api/me'); }
    },
    async deleteUser(u) {
      if (!confirm(`Benutzer „${u.username}“ löschen? Seine Integrationen, eigenen Profile, Speicherziele, API-Schlüssel und sein Dashboard werden mit gelöscht.`)) return;
      const r = await this.run(() => api(`/api/admin/users/${u.id}`, { method: 'DELETE' }), 'Benutzer gelöscht');
      if (r) { this.uf = null; this.loadAdmin(); }
    },
    async reset2fa(u) {
      if (!confirm(`2FA und alle Passkeys von „${u.username}“ zurücksetzen? Der Benutzer wird abgemeldet.`)) return;
      const r = await this.run(() => api(`/api/admin/users/${u.id}/reset-2fa`, { method: 'POST' }), 'Zurückgesetzt');
      if (r) { this.loadAdmin(); this.uf = null; }
    },
    async saveAuthSettings() {
      const a = this.authSet;
      const r = await this.run(() => api('/api/admin/auth-settings', { method: 'PUT', body: { local_login: a.local_login, passkeys: a.passkeys, require_2fa: a.require_2fa, oidc: a.oidc } }), 'Anmelde-Einstellungen gespeichert');
      if (r) { this.loadAdmin(); this.authCfg = await api('/api/auth/config'); }
    },
    async testOidc() {
      this.authSet.oidcTest = { busy: true };
      try { this.authSet.oidcTest = { ok: true, ...(await api('/api/admin/auth-settings/oidc-test', { method: 'POST', body: { issuer: this.authSet.oidc.issuer, verify_tls: this.authSet.oidc.verify_tls } })) }; }
      catch (e) { this.authSet.oidcTest = { ok: false, error: e.message }; }
    },

    // ---------------------------------------------- Kachel: Integration
    tileIntegProfile(t) { return this.profiles.find(p => p.id === +t.config.profile_id && p.kind === 'integration'); },
    tileIntegration(t) { const p = this.tileIntegProfile(t); return p ? this.integrationById(p.integration_id) : null; },
    tileState(t) {
      // Auswahl je Kachel – startet mit der Vorauswahl des Profils
      if (!this.tileInteg[t.id]) {
        const p = this.tileIntegProfile(t), d = ((p && p.settings.integration) || {}).defaults || {};
        const vals = {};
        const integ = this.tileIntegration(t);
        for (const f of integ ? this.integrationType(integ.type).scan_fields : []) vals[f.key] = f.multi ? [...(d[f.key] || [])] : (d[f.key] ?? null);
        this.tileInteg[t.id] = { values: vals, more: false };
      }
      return this.tileInteg[t.id];
    },
    tileIntegDirty(t) {
      const p = this.tileIntegProfile(t), d = ((p && p.settings.integration) || {}).defaults || {}, v = this.tileState(t).values;
      return Object.keys(v).some(k => JSON.stringify(Array.isArray(v[k]) ? [...v[k]].sort() : v[k] ?? null)
        !== JSON.stringify(Array.isArray(v[k]) ? [...(d[k] || [])].sort() : d[k] ?? null));
    },
    tileResetValues(t) { const sc = (this.tileInteg[t.id] || {}).sc; delete this.tileInteg[t.id]; this.tileState(t).sc = sc; },
    tileScanner(t) {
      const p = this.tileIntegProfile(t);
      const list = this.tileScanners(t);
      const sid = t.config.scanner_id || (this.tileInteg[t.id] || {}).sc || (p && p.scanner_ids.length === 1 ? p.scanner_ids[0] : null);
      return this.scannerById(sid) || list.find(sc => this.scannerReady(sc)) || list[0] || null;
    },
    tileScanners(t) {
      const p = this.tileIntegProfile(t);
      return this.status.scanners.filter(sc => !p || !p.scanner_ids.length || p.scanner_ids.includes(sc.id));
    },
    tileToggleTag(t, key, id) {
      const v = this.tileState(t).values;
      v[key] = (v[key] || []).includes(id) ? v[key].filter(x => x !== id) : [...(v[key] || []), id];
    },
    // ---------------------------------------------- Auswahl-Popup mit Live-Suche
    pickerName(integ, f, id) {
      if (id == null || id === '') return '';
      const o = this.integrationObjects(integ, f.kind).find(o => o.id === id);
      return o ? o.name : '#' + id;
    },
    openPicker(t, f) {
      const ig = this.tileIntegration(t);
      if (!ig) return;
      const ty = this.integrationType(ig.type);
      this.pk = { t, f, ig, q: '', hi: 0, busy: false, limit: 150, color: t.config.color || ty.color || 'var(--accent)' };
      // Viele Einträge → gleich tippen können; bei kurzen Listen auf dem Handy keine Tastatur über die Liste schieben
      const many = this.integrationObjects(ig, f.kind).length > 12;
      this.$nextTick(() => { if (this.$refs.pkq && (many || matchMedia('(pointer: fine)').matches)) this.$refs.pkq.focus({ preventScroll: true }); });
    },
    closePicker() { this.pk = null; },
    pickerObj(id) { return this.integrationObjects(this.pk.ig, this.pk.f.kind).find(o => o.id === id); },
    pickerValue() {
      const v = this.tileState(this.pk.t).values[this.pk.f.key];
      return this.pk.f.multi ? (v || []) : (v ?? null);
    },
    pickerIsOn(id) { const v = this.pickerValue(); return this.pk.f.multi ? v.includes(id) : v === id; },
    _norm(x) { return [...String(x || '')].map(c => c.normalize('NFD')[0].toLowerCase()).join(''); },
    _recentKey() { return `smartscan.recent.${this.pk.ig.id}.${this.pk.f.kind}`; },
    _recent() { try { return JSON.parse(localStorage.getItem(this._recentKey()) || '[]'); } catch (e) { return []; } },
    _remember(id) {
      try { localStorage.setItem(this._recentKey(), JSON.stringify([id, ...this._recent().filter(x => x !== id)].slice(0, 8))); } catch (e) {}
    },
    pickerSections() {
      const all = this.integrationObjects(this.pk.ig, this.pk.f.kind), q = this._norm(this.pk.q.trim());
      const hits = q ? all.filter(o => this._norm(o.name).includes(q)) : all.slice();
      const rank = o => (q && this._norm(o.name).startsWith(q) ? 0 : 1);
      hits.sort((a, b) => rank(a) - rank(b) || (b.document_count || 0) - (a.document_count || 0) || a.name.localeCompare(b.name, 'de'));
      const secs = [];
      let rest = hits;
      if (all.length > 8) {
        const byId = new Map(hits.map(o => [o.id, o]));
        const rec = this._recent().map(id => byId.get(id)).filter(Boolean).slice(0, 5);
        if (rec.length) { secs.push({ id: 'r', label: 'Zuletzt verwendet', items: rec }); rest = hits.filter(o => !rec.includes(o)); }
      }
      this.pk._hidden = Math.max(0, rest.length - this.pk.limit);
      if (rest.length) secs.push({ id: 'a', label: secs.length ? (q ? 'Weitere Treffer' : 'Alle') : (q ? '' : ''), items: rest.slice(0, this.pk.limit) });
      return secs;
    },
    pickerFlat() { return this.pickerSections().flatMap(s => s.items); },
    pickerHidden() { this.pickerSections(); return this.pk._hidden; },
    pickerHl(name) {
      const esc = x => x.replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
      const q = this._norm(this.pk.q.trim());
      const i = q ? this._norm(name).indexOf(q) : -1;
      if (i < 0) return esc(name);
      return esc(name.slice(0, i)) + '<b>' + esc(name.slice(i, i + q.length)) + '</b>' + esc(name.slice(i + q.length));
    },
    pickerKindLabel() {
      const k = this.integrationType(this.pk.ig.type).object_kinds.find(k => k.key === this.pk.f.kind) || {};
      return k.label_one || this.pk.f.label;
    },
    pickerCanCreate() {
      const q = this.pk.q.trim();
      return !!q && !this.integrationObjects(this.pk.ig, this.pk.f.kind).some(o => o.name.toLowerCase() === q.toLowerCase());
    },
    pickerChoose(o) {
      const v = this.tileState(this.pk.t).values, key = this.pk.f.key;
      if (this.pk.f.multi) { if (o) this.pickerToggle(o.id); return; }
      // Erneutes Tippen auf die aktuelle Auswahl hebt sie auf
      const off = o && v[key] === o.id;
      v[key] = o && !off ? o.id : null;
      if (o && !off) this._remember(o.id);
      this.closePicker();
    },
    pickerToggle(id) {
      const v = this.tileState(this.pk.t).values, key = this.pk.f.key, cur = v[key] || [];
      const on = cur.includes(id);
      v[key] = on ? cur.filter(x => x !== id) : [...cur, id];
      if (!on) this._remember(id);
      // nach dem Anhaken weitersuchen: Suchfeld leeren, Fokus bleibt
      if (!on && this.pk.q) { this.pk.q = ''; this.pk.hi = 0; this.$nextTick(() => this.$refs.pkq && this.$refs.pkq.focus({ preventScroll: true })); }
    },
    pickerClear() { this.tileState(this.pk.t).values[this.pk.f.key] = []; },
    pickerMove(d) {
      const n = this.pickerFlat().length;
      if (!n) return;
      this.pk.hi = (this.pk.hi + d + n) % n;
      this.$nextTick(() => { const el = this.$refs.pklist && this.$refs.pklist.querySelector('.pk-row.hi'); if (el) el.scrollIntoView({ block: 'nearest' }); });
    },
    pickerEnter() {
      const list = this.pickerFlat();
      if (this.pk.q && list.length) return this.pickerChoose(list[Math.min(this.pk.hi, list.length - 1)]);
      if (this.pickerCanCreate()) return this.pickerCreate();
      if (this.pk.f.multi) this.closePicker();
    },
    async pickerCreate() {
      if (this.pk.busy) return;
      this.pk.busy = true;
      const pk = this.pk;
      const o = await this.addIntegrationObject(pk.ig, pk.f.kind, pk.q);
      if (!this.pk) return;
      this.pk.busy = false;
      this.pk.ig = this.tileIntegration(pk.t) || pk.ig;   // Liste nach dem Anlegen neu
      if (o) { if (pk.f.multi) { this.pickerToggle(o.id); this.pk.q = ''; } else this.pickerChoose(o); }
    },
    tileIntegReady(t) { return !!(this.tileIntegProfile(t) && this.tileIntegration(t) && this.scannerReady(this.tileScanner(t))); },
    tileIntegBlocked(t) {
      if (!this.tileIntegProfile(t)) return 'Profil gibt es nicht mehr';
      if (!this.tileIntegration(t)) return 'Integration gibt es nicht mehr';
      const sc = this.tileScanner(t);
      if (!sc) return 'Kein Scanner eingerichtet';
      return this.scannerReady(sc) ? '' : 'Scanner nicht bereit: ' + sc.status.label;
    },
    async tileIntegScan(t) {
      if (this.editMode || !this.tileIntegReady(t)) return;
      const sc = this.tileScanner(t), p = this.tileIntegProfile(t), st = this.tileState(t);
      const r = await this.run(() => api('/api/scan', { method: 'POST', body: { scanner_id: sc.id, profile_id: p.id, integration_values: st.values } }),
        'Scan gestartet – bitte Papier einlegen');
      if (r) { this.tileResetValues(t); await this.loadJobs(); }
    },
    jobIntegration(j) {
      const i = (j.trigger || {}).integration;
      if (!i) return null;
      const type = this.integrationType(i.type);
      return { name: i.name, rows: type.scan_fields.map(f => ({ label: f.label, names: ((i.values || {})[f.key] || {}).names || [] })).filter(r => r.names.length) };
    },

    // ---------------------------------------------------- Performance-Test
    BENCH_STATE: { waiting: 'wartet', running: 'läuft', done: 'fertig', failed: 'fehlgeschlagen', cancelled: 'abgebrochen' },
    benchEligible(w) { return w.online && w.benchmark; },
    async openBench() {
      const r = await api('/api/benchmark');
      const d = r.benchmark;
      const prof = this.profiles.find(p => (p.settings || {}).preset === 's-w-dokument') || this.profiles[0];
      this.bench = { step: 1, data: d, sel: this.status.workers.filter(w => this.benchEligible(w)).map(w => w.id),
                     profile_id: prof ? prof.id : '', mode: 'schnell', busy: false, timer: null };
      if (d && d.state === 'running') { this.bench.step = 2; this.benchPoll(); }
      else if (d && Object.values(d.nodes || {}).some(n => n.result)) this.bench.step = 3;
    },
    closeBench() { if (this.bench) clearInterval(this.bench.timer); this.bench = null; },
    benchPoll() {
      clearInterval(this.bench.timer);
      const b = this.bench;
      b.timer = setInterval(async () => {
        if (this.bench !== b) return clearInterval(b.timer);
        try {
          const r = await api('/api/benchmark');
          b.data = r.benchmark;
          if (b.data && b.data.state !== 'running') { clearInterval(b.timer); b.step = 3; this.loadStatus(); }
        } catch (e) {}
      }, 1500);
    },
    async startBench() {
      const b = this.bench;
      b.busy = true;
      try {
        const r = await api('/api/benchmark', { method: 'POST', body: { node_ids: b.sel, profile_id: b.profile_id || null, mode: b.mode } });
        b.data = r.benchmark; b.step = 2; this.benchPoll();
      } catch (e) { this.toast(e.message || 'Test konnte nicht gestartet werden', 'error'); }
      b.busy = false;
    },
    async cancelBench() {
      const r = await api('/api/benchmark', { method: 'DELETE' });
      if (this.bench) this.bench.data = r.benchmark;
    },
    nodeName(id) { const w = this.status.workers.find(x => x.id === id); return w ? (w.display || w.name) : id.replace(/^worker:/, ''); },
    benchSystem(si) {
      if (!si) return '';
      return [si.cpu_model, si.cpus + ' Kerne', si.mem_available_mb ? (si.mem_available_mb / 1024).toFixed(1).replace('.', ',') + ' GB frei' : '', si.arch].filter(Boolean).join(' · ');
    },
    benchElapsed(t) {
      const sec = Math.max(0, Math.round(Date.now() / 1000 - t));
      return Math.floor(sec / 60) + ':' + String(sec % 60).padStart(2, '0') + ' min';
    },
    benchSec(v) { return v == null ? '–' : (v >= 10 ? Math.round(v) : v.toLocaleString('de-DE', { maximumFractionDigits: 1 })) + ' s'; },
    benchMax(n) { return Math.max(...n.result.scenarios.map(r => r.jobs_per_min), 0.0001); },
    benchIsCurrent(id, r) {
      const w = this.status.workers.find(x => x.id === id);
      return !!w && (w.slots || 1) === r.concurrency && w.ocr_jobs === r.ocr_jobs;
    },
    benchEnv(rec) { return `WORKER_CONCURRENCY: ${rec.concurrency}\nOCR_JOBS: ${rec.ocr_jobs}`; },
    benchCurPrio(id) { const i = this.status.workers.findIndex(w => w.id === id); return i < 0 ? 0 : i + 1; },
    benchPrioOrder() {
      const best = this.bench.data.priority.map(p => p.id);
      return [...best.filter(id => this.status.workers.some(w => w.id === id)),
              ...this.status.workers.map(w => w.id).filter(id => !best.includes(id))];
    },
    benchPrioApplied() { return this.benchPrioOrder().join() === this.status.workers.map(w => w.id).join(); },
    async benchApplyPrio() {
      const ids = this.benchPrioOrder();
      await this.run(() => api('/api/workers/order', { method: 'PUT', body: { ids } }), 'Priorität übernommen');
      await this.loadStatus();
    },
    // Log eines Agents/Processors im Popup (Live-Aktualisierung alle 3 s)
    // ------------------------------------------------ Detailfenster Agent/Processor
    async openNode(n) {
      this.nodeView = { id: n.id, data: { ...n, sys: null }, tab: 'overview', loading: true, timer: null };
      await this.loadNode();
      this.nodeView && (this.nodeView.timer = setInterval(() => this.loadNode(), 20000));
    },
    closeNode() { if (this.nodeView) clearInterval(this.nodeView.timer); this.nodeView = null; },
    async loadNode() {
      const nv = this.nodeView;
      if (!nv) return;
      try {
        const r = await api(`/api/nodes/${encodeURIComponent(nv.id)}/sysinfo`);
        if (this.nodeView !== nv) return;
        const live = [...this.status.agents, ...this.status.workers].find(x => x.id === nv.id) || {};
        nv.data = { ...live, ...r, running: live.running ?? r.running, slots: live.slots ?? r.slots };
      } catch (e) { if (this.nodeView === nv && !nv.data.sys) this.toast(e.message, 'error'); }
      finally { if (this.nodeView === nv) nv.loading = false; }
    },
    nodeTabs() {
      const n = this.nodeView.data;
      return n.kind === 'agent'
        ? [['overview', 'Übersicht'], ['system', 'System'], ['software', 'Software'], ['devices', 'Scanner']]
        : [['overview', 'Übersicht'], ['system', 'System'], ['software', 'Software'], ['stats', 'Statistik']];
    },
    fmtUptime(s) {
      if (s == null) return '–';
      const d = Math.floor(s / 86400), h = Math.floor(s % 86400 / 3600), m = Math.floor(s % 3600 / 60);
      return d ? `${d} Tg. ${h} Std.` : h ? `${h} Std. ${m} Min.` : `${m} Min.`;
    },
    agoEpoch(t) {
      if (!t) return '–';
      const d = Date.now() / 1000 - t;
      return d < 90 ? `vor ${Math.max(1, Math.round(d))} s` : d < 5400 ? `vor ${Math.round(d / 60)} min` : `vor ${Math.round(d / 3600)} h`;
    },
    nodeTiles() {
      const s = (this.nodeView.data || {}).sys;
      if (!s) return [];
      const num = (v, d = 0) => v == null ? '–' : (+v).toLocaleString('de-DE', { maximumFractionDigits: d });
      const tiles = [];
      tiles.push({ k: 'cpu', label: 'CPU', value: s.cpu_pct == null ? '–' : num(s.cpu_pct) + ' %', pct: s.cpu_pct,
                   sub: (s.load ? 'Last ' + num(s.load[0], 2) + ' · ' : '') + (s.cores || '?') + ' Kerne', cls: s.cpu_pct > 85 ? 'w' : '' });
      if (s.mem_total) {
        const used = s.mem_total - (s.mem_available || 0), pct = 100 * used / s.mem_total;
        tiles.push({ k: 'mem', label: 'Arbeitsspeicher', value: this.fmtBytes(used) + ' / ' + this.fmtBytes(s.mem_total),
                     sub: num(pct) + ' % belegt', pct, cls: pct > 85 ? 'w' : '' });
      }
      if (s.temp_c != null) {
        const thr = s.throttled && s.throttled.now && s.throttled.now.length;
        tiles.push({ k: 'temp', label: 'Temperatur', value: num(s.temp_c) + ' °C', pct: s.temp_c,
                     sub: thr ? s.throttled.now.join(', ') : (s.throttled ? 'kein Drosseln' : 'CPU'), cls: s.temp_c >= 75 || thr ? 'w' : '' });
      } else {
        tiles.push({ k: 'up', label: 'Laufzeit', value: this.fmtUptime(s.process_uptime), sub: 'Host ' + this.fmtUptime(s.host_uptime), pct: null });
      }
      if (s.disk) {
        const pct = 100 * (1 - s.disk.free / s.disk.total);
        tiles.push({ k: 'disk', label: 'Speicher frei', value: this.fmtBytes(s.disk.free), sub: 'von ' + this.fmtBytes(s.disk.total) + ' (' + s.disk.path + ')',
                     pct, cls: s.disk.free < 2 * 1024 ** 3 ? 'w' : '' });
      }
      return tiles;
    },
    nodeRows(tab) {
      const n = this.nodeView.data, s = n.sys || {}, sw = s.software || {};
      const rows = [];
      const add = (k, v, cls = '') => { if (v != null && v !== '' && !(Array.isArray(v) && !v.length)) rows.push([k, Array.isArray(v) ? v.join(', ') : String(v), cls]); };
      if (tab === 'overview') {
        add('IP-Adresse', n.ip ? n.ip + (n.ip_note ? ' (' + n.ip_note + ')' : '') : (n.ip_note || '–'), 'mono');
        if (n.ip_seen && n.ip_seen !== n.ip && !['127.0.0.1', '::1'].includes(n.ip_seen)) add('Gesehen vom Controller', n.ip_seen, 'mono');
        add('Gerät', [s.model || s.cpu, s.arch].filter(Boolean).join(' · '));
        if (s.process_uptime != null) add('Laufzeit', (n.kind === 'agent' ? 'Agent ' : 'Processor ') + this.fmtUptime(s.process_uptime) + ' · Host ' + this.fmtUptime(s.host_uptime));
        if (n.kind === 'agent') add('Scanner', this.agentDevices(n));
        else add('Einstellungen', sw.concurrency ? `${sw.concurrency} parallel × ${sw.ocr_jobs} OCR-Threads` : (n.slots ? n.slots + ' parallel' : ''));
        if (s.throttled && s.throttled.since_boot && s.throttled.since_boot.length) add('Seit dem Start', s.throttled.since_boot.join(', '), 'warn');
      } else if (tab === 'system') {
        add('Hostname', s.hostname); add('Gerät', s.model); add('CPU', s.cpu); add('Kerne', s.cores); add('Architektur', s.arch);
        add('Kernel', s.kernel); add('Betriebssystem', s.os ? s.os + (s.container ? ' (Container)' : '') : '');
        add('Arbeitsspeicher', s.mem_total ? this.fmtBytes(s.mem_total) : '');
        add('Last (1 / 5 / 15 min)', s.load ? s.load.map(x => x.toLocaleString('de-DE')).join(' / ') : '');
        add('Laufzeit Host', s.host_uptime != null ? this.fmtUptime(s.host_uptime) : '');
        add('Eigene Adressen', s.ips, 'mono'); add('HOST_IP', s.host_ip, 'mono');
        if (s.throttled) add('Drosselung', s.throttled.now.length ? s.throttled.now.join(', ') : 'keine' + (s.throttled.since_boot.length ? ' (seit Start: ' + s.throttled.since_boot.join(', ') + ')' : ''), s.throttled.now.length ? 'warn' : '');
      } else if (tab === 'software') {
        if (n.kind === 'agent') {
          add('Agent', sw.agent || n.version); add('Backend', sw.backend === 'sane' ? 'SANE' : (sw.backend === 'sim' ? 'Simulator' : sw.backend));
          add('SANE', sw.sane); add('SANE-Backends', sw.sane_backends);
        } else {
          add('Processor', sw.processor || n.version); add('ocrmypdf', sw.ocrmypdf); add('Tesseract', sw.tesseract);
          add('OCR-Sprachen', sw.tesseract_langs); add('Ghostscript', sw.ghostscript);
          if (sw.jbig2 != null) add('JBIG2 (Größe „minimal“)', sw.jbig2 ? 'verfügbar' : 'fehlt');
          add('Parallele Jobs', sw.concurrency); add('OCR-Threads je Job', sw.ocr_jobs);
        }
        add('Python', s.python);
      } else if (tab === 'stats') {
        const st = n.stats || {};
        add('Gerade in Arbeit', (n.running || 0) + ' von ' + (n.slots || 1));
        add('Jobs heute', st.jobs_today); add('Jobs gesamt', st.jobs_total);
        add('Seiten gesamt', st.pages_total != null ? st.pages_total.toLocaleString('de-DE') : null);
      }
      if (!rows.length) rows.push(['', 'Keine Angaben', 'muted']);
      return rows;
    },
    nodeDevices() {
      const n = this.nodeView.data;
      const found = n.devices || [], cfg = Array.isArray(n.scanners) ? n.scanners : [];
      const out = cfg.map(sc => {
        const present = found.some(d => d.name === sc.device);
        return { device: sc.device, name: sc.name, sub: sc.device, state: !sc.enabled ? 'deaktiviert' : present ? 'verbunden' : 'nicht gefunden',
                 cls: !sc.enabled ? '' : present ? 'b-keep' : 'b-remove' };
      });
      for (const d of found) if (!cfg.some(sc => sc.device === d.name))
        out.push({ device: d.name, name: `${d.vendor || ''} ${d.model || ''}`.trim() || d.name, sub: d.name, state: 'nicht eingerichtet', cls: '' });
      return out;
    },

    async openLog(n) {
      this.logView = { node: n, lines: [], level: 'all', q: '', live: true, stick: true, loading: true, timer: null };
      await this.loadLog();
      this.logView.timer = setInterval(() => { if (this.logView && this.logView.live) this.loadLog(); }, 3000);
    },
    closeLog() { if (this.logView) clearInterval(this.logView.timer); this.logView = null; },
    async loadLog() {
      const lv = this.logView;
      if (!lv) return;
      try {
        const r = await api(`/api/nodes/${encodeURIComponent(lv.node.id)}/log?limit=1500`);
        if (this.logView !== lv) return;
        const changed = r.lines.length !== lv.lines.length || (r.lines.length && r.lines[r.lines.length - 1].t !== lv.lines[lv.lines.length - 1].t);
        lv.lines = r.lines; lv.loading = false;
        if (changed) this.$nextTick(() => this.logScroll());
      } catch (e) { lv.loading = false; }
    },
    logLines() {
      const lv = this.logView;
      if (!lv) return [];
      const rank = { debug: 0, info: 1, warning: 2, error: 3, critical: 3 };
      const min = lv.level === 'error' ? 3 : lv.level === 'warning' ? 2 : 0, q = lv.q.trim().toLowerCase();
      // Zusammengehörige Zeilen eines Jobs („Job 1a2b3c4d …“, beim Agent „Scan 1a2b3c4d …“) bekommen
      // abwechselnd eine von zwei dezenten Hintergrundfarben – in der Reihenfolge ihres ersten Auftretens
      // Derselbe Job kann mehrfach laufen („Neu verarbeiten“): jeder Durchlauf ist eine eigene Gruppe.
      // Neuer Durchlauf bei „übernommen“ oder nach einer Abschlusszeile (fertig/fehlgeschlagen/…)
      const groups = {}, closed = {}, run = {};
      let n = 0;
      return lv.lines.filter(e => (rank[e.level] ?? 1) >= min && (!q || e.msg.toLowerCase().includes(q))).map(e => {
        const m = e.job ? null : /\b(?:Job|Scan|Offline-Job) ([0-9a-f]{8})\b/.exec(e.msg);
        const job = e.job || (m && m[1]);
        if (!job) return { ...e, g: '' };
        if (!(job in run) || closed[job] || /\bübernommen\b/.test(e.msg)) {
          if (!(job in run) || closed[job] || run[job].lines) { run[job] = { id: job + ':' + n, lines: 0 }; groups[run[job].id] = n++ % 2; }
          closed[job] = false;
        }
        run[job].lines++;
        if (/\b(fertig|fehlgeschlagen|abgebrochen|übertragen|verworfen)\b/.test(e.msg)) closed[job] = true;
        return { ...e, job, g: 'jg' + groups[run[job].id] };
      });
    },
    logScroll(force) {
      const box = this.$refs.logbox;
      if (box && (force || this.logView.stick)) box.scrollTop = box.scrollHeight;
    },
    logTime(t) {   // immer mit Datum → gleich breite Zeitspalte
      const d = new Date(t * 1000);
      return d.toLocaleDateString('de-DE', { day: '2-digit', month: '2-digit' }) + ' ' + d.toLocaleTimeString('de-DE');
    },
    async clearLog() {
      if (!confirm('Log leeren?')) return;
      await this.run(() => api(`/api/nodes/${encodeURIComponent(this.logView.node.id)}/log`, { method: 'DELETE' }), 'Log geleert');
      if (this.logView) this.logView.lines = [];
    },
    async renameNode(n) {
      const label = prompt(`Bezeichnung/Standort für „${n.name}“ (leer = Name des Agents):`, n.label || '');
      if (label === null) return;
      await this.run(() => api(`/api/nodes/${encodeURIComponent(n.id)}`, { method: 'PATCH', body: { label } }), 'Gespeichert');
      this.loadStatus();
    },
    async moveScanner(sc, agentId, device = null) {
      const target = this.agentDisplay(agentId);
      if (!confirm(`„${sc.name}“ inkl. Tastenbelegung an Agent „${target}“ umziehen?`)) return;
      await this.run(() => api(`/api/scanners/${sc.id}/move`, { method: 'POST', body: { agent_id: agentId, device } }), 'Scanner umgezogen');
      this.loadStatus();
    },
    setupDevice(a, d) { this.newScannerWizard(); this.pickDevice(a, d); },
    async discover(agent) { await this.run(() => api(`/api/agents/${encodeURIComponent(agent.id)}/discover`, { method: 'POST' }), 'Suche gestartet'); },

    // ------------------------------------------------------ Profil-Wizard
    newProfileWizard(existing = null, forScanner = null, integrationId = null) {
      const base = existing ? clone(existing) : { name: '', description: '', settings: clone(this.defaults.defaults), scanner_ids: forScanner ? [forScanner] : [],
        kind: integrationId ? 'integration' : 'standard', integration_id: integrationId || null };
      base.kind = base.kind || 'standard';
      if (!base.settings.output.formats) base.settings.output.formats = ['pdf'];
      this.pw = { step: 1, maxStep: existing ? 8 : 1, edit: !!existing, id: existing ? existing.id : null, data: base, preview: null,
        devKey: '', devVal: '', preset: null, varGroup: 'Datum & Zeit', openAdv: false, newTarget: { target_id: '', path: '{year}' } };
      if (existing) this.refreshPreview();
    },
    applyPreset(p) {
      this.pw.preset = p.key;
      this.pw.data.settings = clone(p.settings);
      delete this.pw.data.settings.preset;   // eigenes Profil, keine Vorlage
      if (!this.pw.data.name) this.pw.data.name = p.name;
      if (!this.pw.data.description) this.pw.data.description = p.description;
    },
    pwNeedsBlank() { const s = this.pw.data.settings; return s.scan.duplex === 'auto' || s.processing.split === 'blank_sheet'; },
    pwSteps() {
      return [
        { title: 'Grunddaten', desc: 'Name, optionale Vorlage und für welche Scanner das Profil gilt.' },
        { title: 'Scannen', desc: 'Was der Scanner liefert: Farbe, Seiten, Auflösung und Format.' },
        { title: 'Leerseiten & Stapel', short: 'Leerseiten', desc: 'Leere Rückseiten entfernen und Stapel in mehrere Dokumente aufteilen.' },
        { title: 'Bild verbessern', short: 'Bild', desc: 'Ausrichten, Ränder entfernen, Farbe und Hintergrund.' },
        { title: 'OCR & Formate', short: 'Formate', desc: 'Texterkennung und welche Dateien erzeugt werden.' },
        { title: 'Dateiname', desc: 'Wie die Dateien heißen – mit Variablen wie Datum oder erster Textzeile.' },
        this.pw && this.pw.data.kind === 'integration'
          ? { title: 'Integration', desc: 'Das Dokument geht an die Integration – optional mit Vorauswahl für die Kachel.' }
          : { title: 'Ablage', desc: 'Wohin die fertigen Dateien geschickt werden.' },
        { title: 'Prüfen & speichern', short: 'Prüfen', desc: 'Alles auf einen Blick – „Ändern“ springt direkt zum Schritt.' },
      ];
    },
    pwCanGo(n) { return n >= 1 && n <= 8 && (this.pw.edit || n <= this.pw.maxStep); },
    pwGo(n) {
      if (n < 1 || n > 8) return;
      if (n > 1 && !this.pw.data.name) return this.toast('Bitte einen Namen eingeben', 'error');
      if (n > 1 && this.pw.data.kind === 'integration' && !this.pw.data.integration_id) return this.toast('Bitte eine Integration auswählen', 'error');
      this.pw.step = n; this.pw.maxStep = Math.max(this.pw.maxStep, n);
      if (n >= 6) this.refreshPreview();
      if (n === 6 && !this.pw.varPicked) {   // Integrationsprofil: zuerst die Variablen der Integration zeigen
        const integ = this.pw.data.kind === 'integration' && this.pwIntegration();
        this.pw.varGroup = integ ? this.integrationType(integ.type).label : 'Datum & Zeit';
      }
      this.$nextTick(() => document.querySelector('.sheet-body')?.scrollTo(0, 0));
    },
    pwReview() {
      const s = this.pw.data.settings, pr = s.processing;
      const img = [pr.deskew && 'ausrichten', pr.rotate && 'drehen', pr.edges && 'Ränder',
        pr.clean && 'unpaper', ['color', 'auto'].includes(s.scan.color) && pr.white_balance && 'Weißabgleich',
        ['color', 'gray', 'auto'].includes(s.scan.color) && pr.background !== 'aus' && `Hintergrund ${pr.background}`].filter(Boolean);
      return [
        { step: 1, label: 'Art', value: this.pw.data.kind === 'integration' ? 'Integration: ' + ((this.pwIntegration() || {}).name || '–') : 'Standard' },
        { step: 1, label: 'Name', value: this.pw.data.name + (this.pw.data.description ? ' – ' + this.pw.data.description : '') },
        { step: 1, label: 'Scanner', value: this.pw.data.scanner_ids.length ? this.pw.data.scanner_ids.map(id => (this.scannerById(id) || { name: '#' + id }).name).join(', ') : 'alle' },
        { step: 2, label: 'Scannen', value: this.profileSummary(s) },
        { step: 3, label: 'Leerseiten', value: (this.pwNeedsBlank() ? 'Empfindlichkeit ' + s.blank.sensitivity : 'keine Erkennung') + (pr.split === 'blank_sheet' ? ' · Stapel aufteilen' : '') },
        { step: 4, label: 'Bild', value: img.join(', ') || 'unverändert' },
        { step: 5, label: 'OCR & Formate', value: (pr.ocr ? 'OCR ' + pr.languages : 'ohne OCR') + ' · ' + s.output.formats.map(f => f.toUpperCase()).join(', ') + (pr.pdfa ? ' · PDF/A' : '') + (s.output.review ? ' · vor dem Ablegen prüfen' : '') + ' · Dateigröße ' + (COMPRESSION_LABELS[pr.compression || 'normal'] || pr.compression) },
        { step: 6, label: 'Dateiname', value: this.pw.preview && this.pw.preview.ok ? this.previewFiles().join(', ') : s.output.filename },
        this.pw.data.kind === 'integration'
          ? { step: 7, label: 'Integration', value: ((this.pwIntegration() || {}).name || '–') + (this.pwDefaultsSummary() ? ' · Vorauswahl: ' + this.pwDefaultsSummary() : '') }
          : { step: 7, label: 'Ablage', value: s.output.targets.map(t => this.targetName(t.target_id) + (t.path ? ' / ' + t.path : '')).join(', ') || 'nur Webinterface' },
      ];
    },
    // ------------------------------------------- Integrationsprofil (Wizard)
    pwIntegration() { return this.pw && this.integrations.find(i => i.id === +this.pw.data.integration_id); },
    pwDefaults() {
      const st = this.pw.data.settings;
      st.integration = st.integration || {};
      st.integration.defaults = st.integration.defaults || {};
      return st.integration.defaults;
    },
    pwDefaultIds(key) { const v = (((this.pw.data.settings.integration || {}).defaults) || {})[key]; return v == null ? [] : (Array.isArray(v) ? v : [v]); },
    pwDefault(key, val) { this.pwDefaults()[key] = val; },
    pwToggleDefault(key, id) {
      const d = this.pwDefaults(), cur = this.pwDefaultIds(key);
      d[key] = cur.includes(id) ? cur.filter(x => x !== id) : [...cur, id];
    },
    pwDefaultsSummary() {
      const integ = this.pwIntegration();
      if (!integ) return '';
      return this.integrationType(integ.type).scan_fields.map(f => {
        const names = this.pwDefaultIds(f.key).map(id => (this.integrationObjects(integ, f.kind).find(o => o.id === id) || { name: '#' + id }).name);
        return names.length ? f.label + ' ' + names.join(', ') : '';
      }).filter(Boolean).join(' · ');
    },
    toggleFormat(id) {
      const f = this.pw.data.settings.output.formats, i = f.indexOf(id);
      if (i >= 0) { if (f.length > 1) f.splice(i, 1); else this.toast('Mindestens ein Format ist nötig', 'error'); }
      else f.push(id);
    },
    formatHint() {
      const f = this.pw.data.settings.output.formats, s = this.pw.data.settings;
      const h = [];
      if (f.includes('txt') && !s.processing.ocr) h.push('Für TXT muss OCR (Schritt Verarbeitung) aktiv sein.');
      if (f.some(x => ['jpg', 'png', 'tiff'].includes(x))) h.push('Bilder werden – wie im PDF – begradigt und gedreht exportiert.');
      return h.join(' ') || 'Mehrere Formate gleichzeitig möglich; alle Dateien gehen an jedes Speicherziel (Paperless erhält nur das PDF bzw. das beste Format).';
    },
    variableGroups() {
      const g = {};
      const integ = this.pw && this.pw.data.kind === 'integration' && this.pwIntegration();
      if (integ) {   // Variablen der Integration zuerst
        const t = this.integrationType(integ.type);
        g[t.label] = (t.variables || []).map(v => ({ ...v, group: t.label }));
      }
      for (const v of (this.defaults.variables || [])) (g[v.group] = g[v.group] || []).push(v);
      return Object.entries(g).map(([name, vars]) => ({ name, vars }));
    },
    insertVar(name) {
      const el = this.$refs.fname, o = this.pw.data.settings.output;
      const start = el && el.selectionStart != null ? el.selectionStart : o.filename.length;
      const end = el && el.selectionEnd != null ? el.selectionEnd : start;
      // direkt hinter einer anderen Variable mit „_“ trennen
      const tok = (o.filename[start - 1] === '}' ? '_' : '') + '{' + name + '}';
      o.filename = o.filename.slice(0, start) + tok + o.filename.slice(end);
      this.$nextTick(() => { if (el) { el.focus(); el.setSelectionRange(start + tok.length, start + tok.length); } });
      this.refreshPreview();
    },
    async refreshPreview() {
      if (!this.pw) return;
      const integ = this.pw.data.kind === 'integration' && this.pwIntegration();
      try { this.pw.preview = await api('/api/naming/preview', { method: 'POST', body: { template: this.pw.data.settings.output.filename, profile: this.pw.data.name, integration_type: integ ? integ.type : null } }); }
      catch (e) { this.pw.preview = { ok: false, error: e.message }; }
    },
    previewFiles() {
      const p = this.pw.preview, o = this.pw.data.settings.output;
      if (!p || !p.ok) return [];
      const out = [];
      for (const f of o.formats) {
        if (f === 'pdf' || f === 'txt') out.push(`${p.basename}.${f}`);
        else if (f === 'tiff') out.push(`${p.basename}.tif`);
      }
      const imgs = o.formats.filter(f => f === 'jpg' || f === 'png');
      if (imgs.length) {
        if (o.zip_pages) out.push(`${p.basename}.zip`);
        else for (const f of imgs) out.push(`${p.page_example || p.basename + '_001'}.${f} …`);
      }
      return out;
    },
    filenamePreview() {
      const t = this.pw.data.settings.output.filename || '';
      const now = new Date(); const pad = n => String(n).padStart(2, '0');
      const date = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
      const time = `${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`;
      let s = t.replace(/\{now:[^}]*\}/g, `${date}_${time}`).replace('{date}', date).replace('{time}', time)
        .replace('{year}', now.getFullYear()).replace('{month}', pad(now.getMonth() + 1)).replace('{day}', pad(now.getDate()))
        .replace('{profile}', this.pw.data.name || 'Profil').replace('{scanner}', 'Scanner').replace('{job}', '1a2b3c4d')
        .replace('{pages}', '3').replace('{n}', '1');
      return s.endsWith('.pdf') ? s : s + '.pdf';
    },
    addDevOpt() {
      if (!this.pw.devKey) return;
      this.pw.data.settings.scan.device_options[this.pw.devKey] = this.pw.devVal;
      this.pw.devKey = ''; this.pw.devVal = '';
    },
    profileTarget(id) { return this.pw.data.settings.output.targets.find(x => +x.target_id === +id); },
    toggleProfileTarget(id) {
      const list = this.pw.data.settings.output.targets, i = list.findIndex(x => +x.target_id === +id);
      if (i >= 0) list.splice(i, 1); else list.push({ target_id: +id, path: '{year}' });
    },
    subfolderPreview(path) {
      if (!path) return 'Basisordner des Ziels';
      const now = new Date(), pad = n => String(n).padStart(2, '0');
      return path.replace(/\{year\}/g, now.getFullYear()).replace(/\{month\}/g, pad(now.getMonth() + 1)).replace(/\{day\}/g, pad(now.getDate()))
        .replace(/\{profile\}/g, this.pw.data.name || 'Profil').replace(/\{scanner\}/g, 'Scanner').replace(/\{agent\}/g, 'Büro') + '/';
    },
    closeTargetForm() {
      this.tf = null;
      if (this._afterTarget && this._pwKeep) { this.pw = this._pwKeep; this._pwKeep = null; this._afterTarget = false; }
    },
    pwNewTarget() {
      // Profil-Wizard bleibt offen; das neue Ziel wird nach dem Speichern automatisch ausgewählt
      this._pwKeep = this.pw; this.pw = null; this.newTargetForm(); this._afterTarget = true;
    },
    addProfileTarget() {
      if (!this.pw.newTarget.target_id) return;
      this.pw.data.settings.output.targets.push({ target_id: +this.pw.newTarget.target_id, path: this.pw.newTarget.path });
      this.pw.newTarget = { target_id: '', path: '{year}' };
    },
    toggleScannerRestriction(id) {
      const a = this.pw.data.scanner_ids; const i = a.indexOf(id);
      if (i >= 0) a.splice(i, 1); else a.push(id);
    },
    async saveProfile() {
      if (this.pw.devKey && this.pw.devVal !== '') this.addDevOpt();
      const d = clone(this.pw.data);
      const s = d.settings;
      s.scan.resolution = +s.scan.resolution; s.scan.brightness = +s.scan.brightness || 0; s.scan.contrast = +s.scan.contrast || 0;
      s.scan.threshold = s.scan.threshold === '' || s.scan.threshold === null ? null : +s.scan.threshold;
      for (const k of ['ink_ratio', 'block_density', 'text_components'])
        s.blank[k] = s.blank[k] === '' || s.blank[k] === null || s.blank[k] === undefined ? null : +s.blank[k];
      s.blank.margin_mm = +s.blank.margin_mm; s.processing.optimize = +s.processing.optimize;
      s.processing.jpeg_quality = +s.processing.jpeg_quality;
      const r = await this.run(() => this.pw.edit && !this.pw.asCopy
        ? api(`/api/profiles/${this.pw.id}`, { method: 'PUT', body: d })
        : api('/api/profiles', { method: 'POST', body: d }), this.pw.asCopy ? 'Neues Profil angelegt' : 'Profil gespeichert');
      if (r) { this.pw = null; this.loadProfiles(); }
    },
    async duplicateProfile(p) { await this.run(() => api(`/api/profiles/${p.id}/duplicate`, { method: 'POST' }), 'Kopie angelegt'); this.loadProfiles(); },
    async deleteProfile(p) {
      if (!confirm(`Profil „${p.name}“ löschen?`)) return false;
      const r = await this.run(() => api(`/api/profiles/${p.id}`, { method: 'DELETE' }), 'Gelöscht'); this.loadProfiles();
      return !!r;
    },
    // Vorlagen einzeln hinzufügen / entfernen
    presetProfile(pr) {
      return this.profiles.find(p => p.settings.preset === pr.key) || this.profiles.find(p => !p.settings.preset && p.name === pr.name);
    },
    async addPreset(pr) {
      this.busyPreset = pr.key;
      const r = await this.run(() => api(`/api/presets/${encodeURIComponent(pr.key)}`, { method: 'POST' }), `„${pr.name}“ hinzugefügt`);
      this.busyPreset = null;
      if (r) await this.loadProfiles();
    },
    async removePreset(pr) {
      const p = this.presetProfile(pr);
      if (!p) return;
      const changed = p.name !== pr.name ? ` (als „${p.name}“)` : '';
      if (!confirm(`Vorlage „${pr.name}“${changed} wieder entfernen? Das zugehörige Profil wird gelöscht – auch eigene Anpassungen daran.`)) return;
      this.busyPreset = pr.key;
      const r = await this.run(() => api(`/api/profiles/${p.id}`, { method: 'DELETE' }), `„${pr.name}“ entfernt`);
      this.busyPreset = null;
      if (r) await this.loadProfiles();
    },
    // Export / Import
    openExport() { this.exp = { ids: this.profiles.map(p => p.id) }; },
    async doExport() {
      try {
        const r = await fetch(`/api/profiles/export?ids=${this.exp.ids.join(',')}`);
        if (!r.ok) throw new Error(`HTTP ${r.status}`);
        const blob = await r.blob();
        const name = (r.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/)?.[1] || 'smart-scan-profile.json';
        const a = Object.assign(document.createElement('a'), { href: URL.createObjectURL(blob), download: name });
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(a.href), 2000);
        this.toast(`${this.exp.ids.length} Profil${this.exp.ids.length === 1 ? '' : 'e'} exportiert`);
        this.exp = null;
      } catch (e) { this.toast('Export fehlgeschlagen: ' + e.message, 'error'); }
    },
    async readImport(ev) {
      const f = ev.target.files[0];
      ev.target.value = '';
      if (!f) return;
      try {
        const data = JSON.parse(await f.text());
        if (data.format !== 'smart-scan-profiles' || !Array.isArray(data.profiles)) throw new Error('Keine smart-scan-Profildatei');
        if (!data.profiles.length) throw new Error('Die Datei enthält keine Profile');
        this.imp = { file: f.name, data, names: data.profiles.map(p => p.name), conflict: 'copy', result: null };
      } catch (e) { this.toast('Import nicht möglich: ' + (e instanceof SyntaxError ? 'ungültige JSON-Datei' : e.message), 'error'); }
    },
    async doImport() {
      const r = await this.run(() => api('/api/profiles/import', { method: 'POST', body: { data: this.imp.data, names: this.imp.names, conflict: this.imp.conflict } }));
      if (r) { this.imp.result = r; await this.loadProfiles(); }
    },
    profileSummary(s) {
      const parts = [COLOR_LABELS[s.scan.color].split(' (')[0], `${s.scan.resolution} dpi`,
        { auto: 'Rückseite autom.', duplex: 'beidseitig', simplex: 'einseitig' }[s.scan.duplex], s.scan.paper === 'auto' ? 'Auto-Länge' : s.scan.paper];
      if (s.processing.ocr) parts.push('OCR ' + s.processing.languages);
      if (s.processing.split === 'blank_sheet') parts.push('Trennblatt');
      if (s.processing.compression && s.processing.compression !== 'normal') parts.push('Dateigröße ' + s.processing.compression);
      const f = (s.output && s.output.formats) || ['pdf'];
      if (f.length !== 1 || f[0] !== 'pdf') parts.push(f.map(x => x.toUpperCase()).join('+'));
      return parts.join(' · ');
    },

    // ------------------------------------------------ Speicherziel-Formular
    newTargetForm(existing = null) {
      const type = existing ? existing.type : 'webdav';
      this.tf = { edit: !!existing, id: existing ? existing.id : null, testing: false, result: null,
        data: existing ? clone(existing) : { name: '', type, config: {} } };
      this.fillTargetDefaults();
    },
    fillTargetDefaults() {
      for (const f of this.targetType(this.tf.data.type).fields)
        if (this.tf.data.config[f.name] === undefined && f.default !== null) this.tf.data.config[f.name] = f.default;
    },
    async testTarget() {
      this.tf.testing = true; this.tf.result = null;
      try { this.tf.result = await api('/api/targets/test', { method: 'POST', body: { type: this.tf.data.type, config: this.tf.data.config, id: this.tf.id } }); }
      catch (e) { this.tf.result = { ok: false, message: e.message }; }
      this.tf.testing = false;
    },
    async saveTarget() {
      const r = await this.run(() => this.tf.edit
        ? api(`/api/targets/${this.tf.id}`, { method: 'PUT', body: this.tf.data })
        : api('/api/targets', { method: 'POST', body: this.tf.data }), 'Speicherziel gespeichert');
      if (r) {
        this.tf = null; await this.loadTargets();
        if (this._afterTarget && this._pwKeep) {
          this.pw = this._pwKeep; this._pwKeep = null; this._afterTarget = false;
          if (r.id && !this.profileTarget(r.id)) this.pw.data.settings.output.targets.push({ target_id: +r.id, path: '{year}' });
        }
      }
    },
    async deleteTarget(t) {
      if (!confirm(`Speicherziel „${t.name}“ löschen?`)) return false;
      const r = await this.run(() => api(`/api/targets/${t.id}`, { method: 'DELETE' }), 'Gelöscht'); this.loadTargets();
      return !!r;
    },

    // ------------------------------------------------------------ System
    async deleteNode(n) {
      if (!confirm(`${n.kind === 'agent' ? 'Agent' : 'Worker'} „${n.name}“ aus der Liste entfernen?`)) return;
      await this.run(() => api(`/api/nodes/${encodeURIComponent(n.id)}`, { method: 'DELETE' })); this.loadStatus();
    },
    agentCompose() {
      const url = location.origin;
      return `services:\n  agent:\n    image: ghcr.io/andrem1987/smart-scan-agent:latest\n    restart: unless-stopped\n    privileged: true            # USB-Zugriff auf Scanner\n    volumes:\n      - /dev/bus/usb:/dev/bus/usb\n      - /run/udev:/run/udev:ro\n      - ./spool:/spool\n    environment:\n      CONTROLLER_URL: ${url}\n      NODE_TOKEN: ${this.setup ? this.setup.node_token : '…'}\n      AGENT_NAME: buero-pi        # pro Pi ein eigener Name`;
    },
    processorCompose() {
      const url = location.origin;
      return `services:\n  processor:\n    image: ghcr.io/andrem1987/smart-scan-processor:latest\n    restart: unless-stopped\n    environment:\n      CONTROLLER_URL: ${url}\n      NODE_TOKEN: ${this.setup ? this.setup.node_token : '…'}\n      WORKER_NAME: ocr-server     # optional, Standard: Containername\n      WORKER_CONCURRENCY: 1       # parallele Jobs`;
    },
    copy(text) { navigator.clipboard.writeText(text).then(() => this.toast('In die Zwischenablage kopiert')); },
  };
}
