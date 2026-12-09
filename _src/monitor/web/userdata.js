'use strict';
/* Per-user "save file". Everything a person sets up in the viewer (map marks, drawings, notes, calibration, theme, language)
   is kept in the database under THEIR username (table sitemon.UserData), so it follows them to any PC.
   localStorage is only a fast cache / offline buffer. Nobody can change another person's data, and none of it touches the shared maps. */
const UD = {
  keys: ['ppcv2', 'mapink', 'mapinkprefs', 'maplocs', 'mapcal', 'mapnotes'],
  on: false, user: null, t: null, busy: false, state: 'local',
  _ls(f) { try { return f(); } catch (e) { return null; } },
  get(k) { return this._ls(() => localStorage.getItem(k)); },
  dirty() { try { return JSON.parse(localStorage.getItem('ud_dirty') || '[]'); } catch (e) { return []; } },
  setDirty(l) { this._ls(() => localStorage.setItem('ud_dirty', JSON.stringify(l))); },
  set(k, str) {
    this._ls(() => localStorage.setItem(k, str));
    if (!this.on) return;
    const d = this.dirty(); if (!d.includes(k)) { d.push(k); this.setDirty(d); }
    this.status('saving');
    clearTimeout(this.t); this.t = setTimeout(() => this.flush(), 900);
  },
  status(s) { this.state = s; const el = document.getElementById('udState'); if (el) el.textContent = s === 'saved' ? '☁ saved to your account' : s === 'saving' ? '☁ saving …' : s === 'error' ? '⚠ not saved yet — will retry' : ''; },
  async flush() {
    if (this.busy || !this.on) return;
    this.busy = true;
    try {
      for (const k of this.dirty()) {
        const j = this.get(k); if (j == null) { this.setDirty(this.dirty().filter(x => x !== k)); continue; }
        await api('udput', {}, { nocache: true, post: 'k=' + encodeURIComponent(k) + '&n=' + j.length + '&j=' + encodeURIComponent(j) });
        this.setDirty(this.dirty().filter(x => x !== k));
      }
      this.status('saved');
    } catch (e) { this.status('error'); clearTimeout(this.t); this.t = setTimeout(() => this.flush(), 15000); }
    this.busy = false;
    if (this.dirty().length && this.state !== 'error') { clearTimeout(this.t); this.t = setTimeout(() => this.flush(), 300); }
  },
  /* after sign-in: the account's save file wins; things only on this PC (first run, or made offline) are uploaded */
  async load() {
    try {
      const r = await api('udget', {}, { nocache: true, fresh: true });
      if (r.anon || !r.user) return;
      const owner = this.get('ud_owner');
      if (owner && owner !== r.user) { this.keys.forEach(k => this._ls(() => localStorage.removeItem(k))); this.setDirty([]); }   // cache of another person
      this._ls(() => localStorage.setItem('ud_owner', r.user));
      this.user = r.user;
      const dirty = this.dirty();
      for (const k of this.keys) {
        const s = r.d[k];
        if (s && !dirty.includes(k)) this._ls(() => localStorage.setItem(k, s.j));
        else if (this.get(k) != null && !dirty.includes(k)) dirty.push(k);                                  // only here -> upload
      }
      this.setDirty(dirty); this.on = true;
      if (dirty.length) this.flush(); else this.status('saved');
    } catch (e) { /* offline or no accounts: keep working from the local cache */ }
  },
  /* sign-out: remove this person's cache from the PC */
  async leave() {
    try { if (this.on && this.dirty().length) { clearTimeout(this.t); await this.flush(); } } catch (e) { }
    this.keys.forEach(k => this._ls(() => localStorage.removeItem(k))); this._ls(() => localStorage.removeItem('ud_owner')); this.setDirty([]);
  }
};
addEventListener('pagehide', () => { if (UD.on && UD.dirty().length) { for (const k of UD.dirty()) { const j = UD.get(k); if (j != null && j.length < 60000) try { navigator.sendBeacon('/api/udput', new Blob(['k=' + encodeURIComponent(k) + '&n=' + j.length + '&j=' + encodeURIComponent(j)], { type: 'application/x-www-form-urlencoded' })); } catch (e) { } } } });
