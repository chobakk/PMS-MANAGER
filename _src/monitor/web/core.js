'use strict';
/* PMS MANAGER Site Monitor - core: helpers, Persian dates, API, state, router, date picker, live updates */

const $ = (s, el = document) => el.querySelector(s);
const $$ = (s, el = document) => [...el.querySelectorAll(s)];
const esc = s => s == null ? '' : String(s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const isNum = v => typeof v === 'number' && isFinite(v);
const pct = (v, d = 2) => isNum(v) ? (v * 100).toFixed(d) + '%' : '–';
const spct = (v, d = 2) => isNum(v) ? (v > 0 ? '+' : '') + (v * 100).toFixed(d) + '%' : '–';
const num = (v, d = 0) => isNum(v) ? v.toLocaleString('en-US', { minimumFractionDigits: d, maximumFractionDigits: d }) : '–';
const snum = (v, d = 0) => isNum(v) ? (v > 0 ? '+' : '') + num(v, d) : '–';
const qnum = v => !isNum(v) ? '–' : Math.abs(v) >= 1000 ? num(v, 0) : Math.abs(v) >= 100 ? num(v, 1) : num(v, 2).replace(/\.?0+$/, '') || '0';
const cls = v => !isNum(v) ? '' : v < -1e-9 ? 'neg' : v > 1e-9 ? 'pos' : '';
const sum = a => a.reduce((s, x) => s + (isNum(x) ? x : 0), 0);
const rows = t => t.rows.map(r => Object.fromEntries(t.cols.map((c, i) => [c, r[i]])));

/* ---------------- dates (ISO strings 'YYYY-MM-DD', UTC) ---------------- */
const D = {
  parse: s => { const [y, m, d] = s.split('-').map(Number); return new Date(Date.UTC(y, m - 1, d)); },
  iso: dt => dt.toISOString().slice(0, 10),
  add: (s, n) => { const d = D.parse(s); d.setUTCDate(d.getUTCDate() + n); return D.iso(d); },
  diff: (a, b) => Math.round((D.parse(b) - D.parse(a)) / 864e5),
  today: () => { const n = new Date(); return D.iso(new Date(Date.UTC(n.getFullYear(), n.getMonth(), n.getDate()))); },
  dow: s => D.parse(s).getUTCDay(),
  en: s => D.parse(s).toLocaleDateString('en-GB', { timeZone: 'UTC', day: 'numeric', month: 'short', year: 'numeric' }),
  wd: s => D.parse(s).toLocaleDateString('en-GB', { timeZone: 'UTC', weekday: 'short' }),
};
const JM = ['فروردین', 'اردیبهشت', 'خرداد', 'تیر', 'مرداد', 'شهریور', 'مهر', 'آبان', 'آذر', 'دی', 'بهمن', 'اسفند'];
const JMe = ['Farvardin', 'Ordibehesht', 'Khordad', 'Tir', 'Mordad', 'Shahrivar', 'Mehr', 'Aban', 'Azar', 'Dey', 'Bahman', 'Esfand'];
const _jf = new Intl.DateTimeFormat('en-US-u-ca-persian-nu-latn', { timeZone: 'UTC', year: 'numeric', month: 'numeric', day: 'numeric' });
const _jc = new Map();
function g2j(s) {
  let r = _jc.get(s);
  if (!r) {
    const p = {};
    for (const x of _jf.formatToParts(D.parse(s))) p[x.type] = x.value;
    r = [parseInt(p.year), parseInt(p.month), parseInt(p.day)];
    _jc.set(s, r);
  }
  return r;
}
const jstr = s => { if (!s) return ''; const [y, m, d] = g2j(s); return `${y}/${String(m).padStart(2, '0')}/${String(d).padStart(2, '0')}`; };
function j2g(y, m, d) {
  let g = D.iso(new Date(Date.UTC(y + 621, m + 1, d)));
  for (let i = 0; i < 80; i++) {
    const [a, b, c] = g2j(g);
    const cmp = (a - y) * 400 + (b - m) * 32 + (c - d);
    if (cmp === 0) return g;
    g = D.add(g, cmp > 0 ? -1 : 1);
  }
  return null;
}
const both = s => s ? `${jstr(s)} · ${D.en(s)}` : '–';
function parseAny(t) {
  t = (t || '').trim().replace(/[۰-۹]/g, c => '۰۱۲۳۴۵۶۷۸۹'.indexOf(c));
  let m = t.match(/^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$/);
  if (m) {
    const y = +m[1], mo = +m[2], d = +m[3];
    if (y < 1700) return j2g(y, mo, d);
    return D.iso(new Date(Date.UTC(y, mo - 1, d)));
  }
  m = t.match(/^(\d{1,2})\/(\d{1,2})\/(\d{4})$/);
  if (m) return D.iso(new Date(Date.UTC(+m[3], +m[1] - 1, +m[2])));
  return null;
}

/* ---------------- contractors ---------------- */
const CTR = {      // one company: the whole database is Soleh Iran's
  all: { key: 'all', name: 'Soleh Iran', short: 'Soleh Iran', ids: null, color: '#2bb3a3' },
};
const SHEETS = {};      // contractors' own sheets: none
const ctrOfId = id => Object.values(CTR).find(c => c.ids && c.ids.includes(id));
const ctrOfText = t => !t ? null : Object.values(CTR).find(c => c.tq && c.tq.test(t));
const cColor = id => (ctrOfId(id) || {}).color || ({ 1: '#e0607e', 2: '#e0b13c', 6: '#5fbf6f', 7: '#36c5d6' })[id] || '#7f8fa6';
const PAL = ['#2bb3a3', '#f08a5d', '#4f9fe8', '#a17be0', '#e0b13c', '#e0607e', '#5fbf6f', '#7f8fa6', '#36c5d6', '#c98b5a'];

/* ---------------- state ---------------- */
const S = {
  page: 'dash', ctr: 'all', unit: '', a: null, b: null, range: false, theme: 'light', lang: 'en',
  days: [], dayIdx: {}, stamp: '', contractors: {}, mem: new Map(),
};
function saveState() { UD.set('ppcv2', JSON.stringify({ theme: S.theme, lang: S.lang })); }
function loadState() { try { const j = JSON.parse(UD.get('ppcv2') || '{}'); if (j.theme) S.theme = j.theme; if (j.lang) S.lang = j.lang; } catch (e) { } }

/* ---------------- API ---------------- */
async function api(name, p = {}, opt = {}) {
  const qs = Object.entries(p).filter(([k, v]) => v != null && v !== '').map(([k, v]) => encodeURIComponent(k) + '=' + encodeURIComponent(v)).join('&');
  const key = name + '?' + qs;
  if (!opt.nocache && !opt.post && !opt.warm) remember(name, p);
  if (!opt.fresh && S.mem.has(key)) return S.mem.get(key);
  const pr = (async () => {
    const r = await fetch('/api/' + key, opt.post ? { method: 'POST', body: opt.post, headers: { 'Content-Type': 'application/x-www-form-urlencoded' } } : {});
    let j;
    try { j = await r.json(); } catch (e) { throw new Error('The viewer lost its connection (' + r.status + '). Close and start the app again.'); }
    if (j.login) { if (window.onNeedLogin) window.onNeedLogin(); throw new Error(j.error || 'Please sign in.'); }
    if (!r.ok || j.error) throw new Error(j.error || ('HTTP ' + r.status));
    return j;
  })();
  if (!opt.nocache) { S.mem.set(key, pr); pr.catch(() => S.mem.delete(key)); }
  return pr;
}
/* preload: the requests this PC's pages made before are read again at start-up (and after a new load), so the menus open at once.
   Dates are remembered relative to the newest daily file. */
const warmList = () => { try { return JSON.parse(localStorage.getItem('ppcwarm') || '[]'); } catch (e) { return []; } };
function remember(name, p) {
  if (!S.days.length) return;
  const rel = v => /^\d{4}-\d\d-\d\d$/.test(v) ? { d: D.diff(maxDay(), v) } : v;
  const q = JSON.stringify([name, Object.entries(p).map(([k, v]) => [k, rel(v)])]);
  try { localStorage.setItem('ppcwarm', JSON.stringify([q, ...warmList().filter(x => x !== q)].slice(0, 60))); } catch (e) { }
}
async function warm() {
  const todo = warmList();
  const one = async () => {
    for (let q; (q = todo.shift());) {
      try { const [n, l] = JSON.parse(q); await api(n, Object.fromEntries(l.map(([k, v]) => [k, v && v.d != null ? D.add(maxDay(), v.d) : v])), { warm: true }); } catch (e) { }
    }
  };
  await Promise.all([one(), one()]);
}
const apiRows = async (n, p) => rows(await api(n, p));

/* the daily file (snapshot) that holds a date: that day, or the newest before it */
function snapFor(d) {
  const ds = S.days;
  if (!ds.length) return null;
  let lo = 0, hi = ds.length - 1, best = null;
  while (lo <= hi) { const m = (lo + hi) >> 1; if (ds[m].d <= d) { best = ds[m]; lo = m + 1; } else hi = m - 1; }
  return best || ds[0];
}
function prevSnap(s) { const i = S.days.indexOf(s); return i > 0 ? S.days[i - 1] : null; }
const asOf = () => S.range ? S.b : S.a;
const maxDay = () => S.days.length ? S.days[S.days.length - 1].d : D.today();
const minDay = () => S.days.length ? S.days[0].d : D.today();

async function loadDays(fresh) {
  const t = await api('days', {}, { fresh });
  const by = {};
  for (const r of rows(t)) by[r.d] = r;              // one file per day: the newest load
  S.days = Object.values(by).sort((x, y) => x.d < y.d ? -1 : 1);
  if (!S.a || !S.pin) { S.a = S.b = maxDay(); if (S.range) S.a = D.add(S.b, -6); }
}

/* ---------------- UI helpers ---------------- */
function toast(msg, ms = 4200) {
  const m = document.createElement('div');
  m.className = 'm';
  m.innerHTML = msg;
  $('#toast').appendChild(m);
  setTimeout(() => m.remove(), ms);
}
let _tip;
function tip(html, ev) {
  if (!_tip) { _tip = document.createElement('div'); _tip.className = 'tip'; document.body.appendChild(_tip); }
  if (!html) { _tip.style.display = 'none'; return; }
  _tip.innerHTML = html;
  _tip.style.display = 'block';
  const w = _tip.offsetWidth, h = _tip.offsetHeight;
  let x = ev.clientX + 16, y = ev.clientY + 14;
  if (x + w > innerWidth - 8) x = ev.clientX - w - 16;
  if (y + h > innerHeight - 8) y = innerHeight - h - 8;
  _tip.style.left = x + 'px'; _tip.style.top = y + 'px';
}
function modal(html, onclick) {
  const m = $('#modal');
  m.innerHTML = html;
  m.classList.remove('hidden');
  m.onclick = e => { if (e.target === m) closeModal(); else if (onclick) onclick(e); };
  return m.firstElementChild;
}
function closeModal() { const m = $('#modal'); m.classList.add('hidden'); m.innerHTML = ''; }
const loading = (t = 'Loading from the PPC database ...') => `<div class="loading">${esc(t)}</div>`;
const errBox = e => `<div class="err"><b>Could not load.</b> ${esc(e && e.message || e)}</div>`;
function csv(name, head, data) {
  if (window.track) track('action', 'export', 'CSV ' + name);
  const q = v => v == null ? '' : /[",\n]/.test(String(v)) ? '"' + String(v).replace(/"/g, '""') + '"' : String(v);
  const txt = '﻿' + [head, ...data].map(r => r.map(q).join(',')).join('\r\n');
  const a = document.createElement('a');
  a.href = URL.createObjectURL(new Blob([txt], { type: 'text/csv;charset=utf-8' }));
  a.download = name + '.csv';
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
}
function tabs(el, list, cur, on) {
  el.innerHTML = list.map(([k, l, n]) => `<button data-k="${esc(k)}" class="${k === cur ? 'on' : ''}">${l}${n != null ? `<span class="n">${n}</span>` : ''}</button>`).join('');
  el.onclick = e => { const b = e.target.closest('button'); if (b) { $$('button', el).forEach(x => x.classList.toggle('on', x === b)); on(b.dataset.k); } };
}

/* ---------------- date picker (the importer's design) ---------------- */
function openPicker(opts = {}) {
  let range = opts.range != null ? opts.range : S.range;
  let A = range ? S.a : asOf(), B = range ? S.b : asOf();
  let view = (B || maxDay()).slice(0, 7) + '-01';
  const has = new Set(S.days.map(x => x.d));
  const el = modal(`<div class="dp"><div class="left"></div><div class="right"></div></div>`);
  const left = $('.left', el), right = $('.right', el);
  const set = (a, b) => { A = a; B = b; if (A && B && A > B) [A, B] = [B, A]; if (B || A) view = (B || A).slice(0, 7) + '-01'; draw(); };
  function drawLeft() {
    const today = D.today(), mx = maxDay(), mn = minDay();
    left.innerHTML = `<div class="sw"><span>Date Range</span><button class="toggle ${range ? 'on' : ''}" data-x="tg"></button></div>
      <button class="pr" data-x="today">Today</button><button class="pr" data-x="yest">Yesterday</button>
      <button class="pr" data-x="min">Min Date <span class="mut small">${jstr(mn)}</span></button><button class="pr" data-x="max">Max Date <span class="mut small">${jstr(mx)}</span></button>
      <button class="pr" data-x="wk">Max Week</button><button class="pr" data-x="mo">Max Month</button>
      <div class="nd"><input type="number" min="1" value="${opts.n1 || 7}" id="dpN1"> days up to today <button data-x="n1">▶</button></div>
      <div class="nd"><input type="number" min="1" value="${opts.n2 || 7}" id="dpN2"> days starting today <button data-x="n2">▶</button></div>
      <div class="foot" style="margin-top:auto">● = a daily PMS is in the database for that day</div>`;
  }
  function drawRight() {
    const y = +view.slice(0, 4), mo = +view.slice(5, 7);
    const first = view, dow = (D.dow(first) + 1) % 7;          // Saturday-first week
    const start = D.add(first, -dow), today = D.today();
    let cells = '';
    for (let w = 0; w < 6; w++) {
      cells += '<tr>';
      for (let i = 0; i < 7; i++) {
        const d = D.add(start, w * 7 + i), j = g2j(d);
        const c = [];
        if (+d.slice(5, 7) !== mo) c.push('out');
        if (i === 6) c.push('we');
        if (d === today) c.push('today');
        if (has.has(d)) c.push('has');
        if (A && B && d >= A && d <= B && A !== B) { c.push('band'); if (d === A) c.push('b0'); if (d === B) c.push('b1'); }
        if (d === A || d === B) c.push('end');
        cells += `<td class="${c.join(' ')}"><span data-d="${d}">${+d.slice(8)}<small>${j[2]}</small></span></td>`;
      }
      cells += '</tr>';
    }
    const months = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
    const yrs = []; for (let k = +minDay().slice(0, 4) - 1; k <= +D.today().slice(0, 4) + 3; k++) yrs.push(k);
    const jv = g2j(D.add(view, 14));
    right.innerHTML = `<div class="acts"><button class="btn" data-x="today">Today</button><button class="btn" data-x="clear">Clear</button><button class="btn pri" data-x="apply">Apply</button></div>
      <div class="boxes"><div style="flex:1"><input id="dpA" value="${A ? A : ''}" placeholder="${range ? 'From' : 'Date'} (2026-11-06 or 1405/08/15)"><div class="j">${A ? both(A) : '&nbsp;'}</div></div>
      ${range ? `<span class="mut">→</span><div style="flex:1"><input id="dpB" value="${B ? B : ''}" placeholder="To"><div class="j">${B ? both(B) : '&nbsp;'}</div></div>` : ''}</div>
      <div class="nav"><button data-x="prev">‹</button><select id="dpM">${months.map((m, i) => `<option value="${i + 1}" ${i + 1 === mo ? 'selected' : ''}>${m}</option>`).join('')}</select>
      <select id="dpY">${yrs.map(k => `<option ${k === y ? 'selected' : ''}>${k}</option>`).join('')}</select><span class="sp"></span><span class="fa mut">${JM[jv[1] - 1]} ${jv[0]}</span><button data-x="next">›</button></div>
      <table><tr>${['Sat', 'Sun', 'Mon', 'Tue', 'Wed', 'Thu', 'Fri'].map((d, i) => `<th class="${i === 6 ? 'we' : ''}">${d}</th>`).join('')}</tr>${cells}</table>
      <div class="foot">${range ? (A && B ? `${D.diff(A, B) + 1} days selected` : 'click the first and the last day') : 'click a day'} · small numbers = Persian day</div>`;
    const inp = (id, isA) => { const x = $(id, right); if (x) x.onchange = () => { const v = parseAny(x.value); if (v) { if (isA) { A = v; if (!range) B = v; } else B = v; set(A, B); } }; };
    inp('#dpA', true); inp('#dpB', false);
    $('#dpM', right).onchange = e => { view = `${y}-${String(e.target.value).padStart(2, '0')}-01`; draw(); };
    $('#dpY', right).onchange = e => { view = `${e.target.value}-${String(mo).padStart(2, '0')}-01`; draw(); };
  }
  function draw() { drawLeft(); drawRight(); }
  el.onclick = e => {
    const t = e.target.closest('[data-x],[data-d]');
    if (!t) return;
    const x = t.dataset.x, mx = maxDay(), today = D.today();
    if (t.dataset.d) {
      const d = t.dataset.d;
      if (!range) set(d, d);
      else if (A && !B) set(A, d);
      else { A = d; B = null; draw(); }
      return;
    }
    if (x === 'tg') { range = !range; if (!range) B = A = (B || A); draw(); }
    else if (x === 'today') range ? set(A || today, today) : set(today, today);
    else if (x === 'yest') { const y = D.add(today, -1); range ? set(y, y) : set(y, y); }
    else if (x === 'min') range ? set(minDay(), B || mx) : set(minDay(), minDay());
    else if (x === 'max') range ? set(A || D.add(mx, -6), mx) : set(mx, mx);
    else if (x === 'wk') { range = true; set(D.add(mx, -6), mx); }
    else if (x === 'mo') { range = true; set(D.add(mx, -29), mx); }
    else if (x === 'n1') { range = true; const n = +$('#dpN1', el).value || 7; set(D.add(today, -(n - 1)), today); }
    else if (x === 'n2') { range = true; const n = +$('#dpN2', el).value || 7; set(today, D.add(today, n - 1)); }
    else if (x === 'prev' || x === 'next') { const d = D.parse(view); d.setUTCMonth(d.getUTCMonth() + (x === 'prev' ? -1 : 1)); view = D.iso(d); draw(); }
    else if (x === 'clear') { A = B = null; draw(); }
    else if (x === 'apply') {
      if (!A) return;
      if (!B) B = A;
      S.range = range && A !== B ? true : range;
      S.a = A; S.b = B;
      if (!S.range) S.b = S.a = (range ? B : A);
      S.pin = true;
      saveState(); closeModal(); setDateLabel(); render();
    }
  };
  draw();
}
function setDateLabel() {
  const l = $('#dateLbl');
  if (S.range && S.a !== S.b) l.innerHTML = `<span class="jd">${jstr(S.a)}</span> → <span class="jd">${jstr(S.b)}</span> <span class="mut small">(${D.diff(S.a, S.b) + 1} days)</span>`;
  else l.innerHTML = `<span class="jd">${jstr(S.a)}</span> <span class="mut small">· ${D.wd(S.a)} ${D.en(S.a)}</span>`;
}
