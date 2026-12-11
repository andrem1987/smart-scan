/* smart-scan Weboberfläche (Alpine.js) */

const STATE_LABELS = {
  pending: 'Wartet auf Scanner', scanning: 'Scannt', uploading: 'Überträgt', queued: 'In Warteschlange',
  processing: 'Verarbeitung', delivering: 'Ablage', done: 'Fertig', partial: 'Teilweise abgelegt',
  failed: 'Fehler', cancelled: 'Abgebrochen',
};
const STEP_LABELS = {
  create: 'Angelegt', pending: 'Auftrag gesendet', scanning: 'Scannen', uploading: 'Übertragen', queued: 'Warteschlange',
  download: 'Seiten laden', analyse: 'Leerseiten-Erkennung', pdf: 'PDF erstellen', ocr: 'OCR',
  delivery: 'Ablage', done: 'Abgeschlossen', retention: 'Aufbewahrung',
};
const COLOR_LABELS = { bw: 'Schwarz/Weiß (empfohlen für Text)', gray: 'Graustufen', color: 'Farbe',
  lineart: 'Hardware-Lineart (Scanner binarisiert)', halftone: 'Halbton (Raster)' };
const DUPLEX_LABELS = { auto: 'Automatisch erkennen, ob die Rückseite beschrieben ist',
  duplex: 'Immer beidseitig (alle Seiten behalten)', simplex: 'Nur Vorderseite' };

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

function app() {
  return {
    // ------------------------------------------------------------- Zustand
    ready: false, loggedIn: false, me: {}, login: { username: 'admin', password: '', error: '' },
    route: 'dashboard', routeArg: null,
    status: { scanners: [], agents: [], workers: [], queue: {} },
    jobs: [], job: null, profiles: [], targets: [], targetTypes: [], defaults: null, stats: {},
    toasts: [], buttonEvents: [], quick: {}, setup: null,
    jobFilter: '', overlayFor: {}, debugImages: 'pixelated', feedbackDays: 30,
    STATE_LABELS, STEP_LABELS, COLOR_LABELS, DUPLEX_LABELS,
    sw: null, pw: null, tf: null,   // Wizards: Scanner, Profil, Speicherziel
    es: null,

    async init() {
      window.addEventListener('unauthorized', () => { this.loggedIn = false; });
      window.addEventListener('hashchange', () => this.applyHash());
      try { this.me = await api('/api/me'); this.loggedIn = true; await this.afterLogin(); }
      catch (e) { this.loggedIn = false; }
      this.ready = true;
    },
    async doLogin() {
      this.login.error = '';
      try {
        await api('/api/login', { method: 'POST', body: { username: this.login.username, password: this.login.password } });
        this.me = await api('/api/me'); this.loggedIn = true; await this.afterLogin();
      } catch (e) { this.login.error = e.message; }
    },
    async logout() { await api('/api/logout', { method: 'POST' }); location.reload(); },
    async afterLogin() {
      await Promise.all([this.loadStatus(), this.loadProfiles(), this.loadTargets(), this.loadJobs(),
        api('/api/target-types').then(t => this.targetTypes = t),
        api('/api/profile-defaults').then(d => this.defaults = d)]);
      this.applyHash();
      this.connectEvents();
      setInterval(() => this.loadStatus(), 4000);
    },
    connectEvents() {
      if (this.es) this.es.close();
      this.es = new EventSource('/api/events');
      this.es.addEventListener('job', (ev) => this.onJobEvent(JSON.parse(ev.data)));
      this.es.addEventListener('job_deleted', (ev) => { const d = JSON.parse(ev.data); this.jobs = this.jobs.filter(j => j.id !== d.id); });
      this.es.addEventListener('status', () => this.loadStatus());
      this.es.addEventListener('button', (ev) => {
        const d = JSON.parse(ev.data);
        this.buttonEvents.unshift(d); this.buttonEvents = this.buttonEvents.slice(0, 20);
        if (this.sw && this.sw.step === 3 && d.device === this.sw.data.device) this.sw.lastPress = d;
        this.toast(`Taste „${d.button}“${d.function != null ? ' / Funktion ' + d.function : ''}: ${d.action}`);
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
    applyHash() {
      const [r, arg] = (location.hash.replace(/^#/, '') || 'dashboard').split('/');
      this.route = r; this.routeArg = arg || null;
      if (r === 'job' && arg) this.openJob(arg);
      if (r === 'jobs') this.loadJobs();
      if (r === 'system') { api('/api/setup-info').then(s => this.setup = s); api('/api/stats').then(s => this.stats = s); }
      if (r === 'dashboard') api('/api/stats').then(s => this.stats = s);
    },

    // --------------------------------------------------------------- Laden
    async loadStatus() { try { this.status = await api('/api/status'); } catch (e) {} },
    async loadProfiles() { this.profiles = await api('/api/profiles'); },
    async loadTargets() { this.targets = await api('/api/targets'); },
    async loadJobs() {
      const q = this.jobFilter ? `&state=${this.jobFilter}` : '';
      this.jobs = await api(`/api/jobs?limit=100${q}`);
    },
    async openJob(id, silent = false) {
      try { this.job = await api(`/api/jobs/${id}`); }
      catch (e) { if (!silent) this.toast(e.message, 'error'); }
    },

    // ------------------------------------------------------------- Helfer
    toast(msg, kind = 'info') {
      const t = { id: Math.random(), msg, kind };
      this.toasts.push(t);
      setTimeout(() => { this.toasts = this.toasts.filter(x => x.id !== t.id); }, kind === 'error' ? 8000 : 4000);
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
      const pid = this.quick[sc.id] || sc.default_profile_id || (this.profilesFor(sc)[0] || {}).id;
      if (!pid) return this.toast('Bitte zuerst ein Profil anlegen', 'error');
      const r = await this.run(() => api('/api/scan', { method: 'POST', body: { scanner_id: sc.id, profile_id: +pid } }),
        'Scan gestartet – bitte Papier einlegen');
      if (r) { await this.loadJobs(); this.go('job', r.id); }
    },
    async cancelJob(j) { await this.run(() => api(`/api/jobs/${j.id}/cancel`, { method: 'POST' }), 'Abgebrochen'); },
    async reprocessJob(j) { await this.run(() => api(`/api/jobs/${j.id}/reprocess`, { method: 'POST' }), 'Neu eingereiht'); this.openJob(j.id); },
    async deleteJob(j) {
      if (!confirm('Job inkl. Rohdaten löschen?')) return;
      await this.run(() => api(`/api/jobs/${j.id}`, { method: 'DELETE' }), 'Gelöscht');
      this.go('jobs');
    },
    async setOverride(p, value) {
      await this.run(() => api(`/api/jobs/${this.job.id}/pages/${p.index}`, { method: 'PATCH', body: { override: value } }));
      p.override = value;
    },
    async setFeedback(p, expected) {
      const note = expected ? prompt('Optionale Notiz für die Analyse (z. B. „nur Stempel auf der Rückseite“):', (p.feedback || {}).note || '') : '';
      if (note === null) return;
      await this.run(() => api(`/api/jobs/${this.job.id}/pages/${p.index}`, { method: 'PATCH',
        body: { feedback_expected: expected || 'none', feedback_note: note || '' } }), expected ? 'Feedback gespeichert' : 'Feedback entfernt');
      p.feedback = expected ? { expected, note } : {};
    },
    async markWrong(p) {
      const a = p.analysis || {};
      const expected = (a.keep === false || a.blank) ? 'content' : 'blank';
      await this.setFeedback(p, expected);
      // Gleich passend korrigieren, damit „Neu verarbeiten“ das richtige Ergebnis liefert
      await this.setOverride(p, expected === 'content' ? 'keep' : 'remove');
    },
    debugUrl(job) { return `/api/jobs/${job.id}/debug-bundle?images=${this.debugImages}`; },
    feedbackDebugUrl() { return `/api/debug-bundle?days=${this.feedbackDays}&images=${this.debugImages}`; },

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
      if (existing) { this.sw.step = 2; this.loadScannerOptions(true); }
    },
    unconfiguredDevices() {
      const used = new Set(this.status.scanners.map(s => s.agent_id + '|' + s.device));
      const out = [];
      for (const a of this.status.agents) for (const d of a.devices || [])
        out.push({ agent: a, dev: d, used: used.has(a.id + '|' + d.name) });
      return out;
    },
    pickDevice(a, d) {
      Object.assign(this.sw.data, { agent_id: a.id, device: d.name, vendor: d.vendor, model: d.model,
        name: this.sw.data.name || `${d.vendor} ${d.model}`.trim() });
      this.sw.step = 2; this.loadScannerOptions(true);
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
    addMapping(button, func, profile_id) {
      if (!profile_id) return this.toast('Bitte ein Profil wählen', 'error');
      const f = (func === '' || func === null || func === undefined) ? null : +func;
      if (this.sw.data.buttons.some(b => b.button === button && (b.function ?? null) === f))
        return this.toast('Diese Taste/Funktion ist bereits belegt', 'error');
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
      const d = clone(this.sw.data);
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
    async discover(agent) { await this.run(() => api(`/api/agents/${encodeURIComponent(agent.id)}/discover`, { method: 'POST' }), 'Suche gestartet'); },

    // ------------------------------------------------------ Profil-Wizard
    newProfileWizard(existing = null) {
      const base = existing ? clone(existing) : { name: '', description: '', settings: clone(this.defaults.defaults), scanner_ids: [] };
      this.pw = { step: 1, edit: !!existing, id: existing ? existing.id : null, data: base,
        devKey: '', devVal: '', advanced: false, newTarget: { target_id: '', path: '{year}' } };
    },
    applyPreset(p) {
      this.pw.data.settings = clone(p.settings);
      if (!this.pw.data.name) this.pw.data.name = p.name;
      if (!this.pw.data.description) this.pw.data.description = p.description;
    },
    pwNeedsBlank() { const s = this.pw.data.settings; return s.scan.duplex === 'auto' || s.processing.split === 'blank_sheet'; },
    pwSteps() { return ['Grunddaten', 'Scan', 'Leerseiten', 'Verarbeitung', 'Ablage', 'Prüfen']; },
    pwNext() { this.pw.step++; if (this.pw.step === 3 && !this.pwNeedsBlank()) this.pw.step++; },
    pwPrev() { this.pw.step--; if (this.pw.step === 3 && !this.pwNeedsBlank()) this.pw.step--; },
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
      const d = clone(this.pw.data);
      const s = d.settings;
      s.scan.resolution = +s.scan.resolution; s.scan.brightness = +s.scan.brightness || 0; s.scan.contrast = +s.scan.contrast || 0;
      s.scan.threshold = s.scan.threshold === '' || s.scan.threshold === null ? null : +s.scan.threshold;
      for (const k of ['ink_ratio', 'block_density', 'text_components'])
        s.blank[k] = s.blank[k] === '' || s.blank[k] === null || s.blank[k] === undefined ? null : +s.blank[k];
      s.blank.margin_mm = +s.blank.margin_mm; s.processing.optimize = +s.processing.optimize;
      s.processing.jpeg_quality = +s.processing.jpeg_quality;
      const r = await this.run(() => this.pw.edit
        ? api(`/api/profiles/${this.pw.id}`, { method: 'PUT', body: d })
        : api('/api/profiles', { method: 'POST', body: d }), 'Profil gespeichert');
      if (r) { this.pw = null; this.loadProfiles(); }
    },
    async duplicateProfile(p) { await this.run(() => api(`/api/profiles/${p.id}/duplicate`, { method: 'POST' }), 'Kopie angelegt'); this.loadProfiles(); },
    async deleteProfile(p) {
      if (!confirm(`Profil „${p.name}“ löschen?`)) return;
      await this.run(() => api(`/api/profiles/${p.id}`, { method: 'DELETE' }), 'Gelöscht'); this.loadProfiles();
    },
    async createPresetProfiles() {
      for (const p of this.defaults.presets) {
        if (this.profiles.some(x => x.name === p.name)) continue;
        await api('/api/profiles', { method: 'POST', body: { name: p.name, description: p.description, settings: p.settings, scanner_ids: [] } });
      }
      await this.loadProfiles(); this.toast('Vorlagen angelegt');
    },
    profileSummary(s) {
      const parts = [COLOR_LABELS[s.scan.color].split(' (')[0], `${s.scan.resolution} dpi`,
        { auto: 'Rückseite autom.', duplex: 'beidseitig', simplex: 'einseitig' }[s.scan.duplex], s.scan.paper === 'auto' ? 'Auto-Länge' : s.scan.paper];
      if (s.processing.ocr) parts.push('OCR ' + s.processing.languages);
      if (s.processing.split === 'blank_sheet') parts.push('Trennblatt');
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
      if (r) { this.tf = null; this.loadTargets(); }
    },
    async deleteTarget(t) {
      if (!confirm(`Speicherziel „${t.name}“ löschen?`)) return;
      await this.run(() => api(`/api/targets/${t.id}`, { method: 'DELETE' }), 'Gelöscht'); this.loadTargets();
    },

    // ------------------------------------------------------------ System
    async deleteNode(n) {
      if (!confirm(`${n.kind === 'agent' ? 'Agent' : 'Worker'} „${n.name}“ aus der Liste entfernen?`)) return;
      await this.run(() => api(`/api/nodes/${encodeURIComponent(n.id)}`, { method: 'DELETE' })); this.loadStatus();
    },
    agentCompose() {
      const url = location.origin;
      return `services:\n  agent:\n    image: ghcr.io/andrem1987/smart-scan-agent:latest\n    restart: unless-stopped\n    privileged: true            # USB-Zugriff auf Scanner\n    volumes:\n      - /dev/bus/usb:/dev/bus/usb\n      - /run/udev:/run/udev:ro\n      - ./spool:/spool\n    environment:\n      CONTROLLER_URL: ${url}\n      NODE_TOKEN: ${this.setup ? this.setup.node_token : '…'}\n      AGENT_NAME: scanner-pi`;
    },
    processorCompose() {
      const url = location.origin;
      return `services:\n  processor:\n    image: ghcr.io/andrem1987/smart-scan-processor:latest\n    restart: unless-stopped\n    environment:\n      CONTROLLER_URL: ${url}\n      NODE_TOKEN: ${this.setup ? this.setup.node_token : '…'}\n      WORKER_NAME: ocr-server\n      WORKER_CONCURRENCY: 1`;
    },
    copy(text) { navigator.clipboard.writeText(text).then(() => this.toast('In die Zwischenablage kopiert')); },
  };
}
