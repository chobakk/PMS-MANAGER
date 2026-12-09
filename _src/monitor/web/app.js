'use strict';
/* start-up: navigation, contractor switch, date button, theme, live updates, settings */
function setWatched(w) { let d = document.getElementById('watchBanner'); if (w) { if (!d) { d = document.createElement('div'); d.id = 'watchBanner'; d.title = 'An administrator is viewing your screen.'; d.setAttribute('role', 'img'); d.setAttribute('aria-label', d.title); d.style.cssText = 'position:fixed;top:8px;right:8px;width:12px;height:12px;border-radius:50%;background:#d9534f;box-shadow:0 0 0 2px #fff;z-index:99999'; document.body.prepend(d); } } else if (d) d.remove(); }

function applyTheme() { document.documentElement.dataset.theme = S.theme; }
/* menu line icons (ui.css), one per page id; page() keeps its old emoji for other lists */
const NAVICO = { dash: 'home', pms: 'layers', cpms: 'building', qty: 'bricks', mp: 'users', mc: 'truck', cmp: 'compare', mom: 'doc', pdf: 'file', map: 'map', m3d: 'cube', p2d: 'frame' };
for (const k of ['cpms', 'mom', 'pdf', 'p2d']) { const i = PAGES.findIndex(p => p.id === k); if (i >= 0) PAGES.splice(i, 1); }      // pages Soleh does not use
function buildNav() {
  let g = null, h = '';
  for (const p of PAGES) {
    if (p.admin && !(S.user && S.user.role === 'Admin')) continue;
    if (p.group !== g) { g = p.group; h += `<div class="grp">${esc(g)}</div>`; }
    h += `<a href="#${p.id}" data-p="${p.id}"><i class="ico i-${NAVICO[p.id] || 'file'}"></i>${esc(p.title)}</a>`;
  }
  $('#nav').innerHTML = h;
}
function buildCtr() {
  const seg = $('#ctrSeg');
  seg.innerHTML = Object.values(CTR).map(c => `<button data-k="${c.key}" class="${S.ctr === c.key ? 'on' : ''}"><span class="dot" style="background:${c.color}"></span>${esc(c.short)}</button>`).join('');
  seg.onclick = e => { const b = e.target.closest('button'); if (!b) return; S.ctr = b.dataset.k; buildCtr(); if (window.track) track('action', 'filter', 'contractor ' + S.ctr); render(); };
}
let _rtok = 0;
const KEPT = new Map();      // menus stay open: page id -> its finished #view node
const viewSig = () => JSON.stringify([S.ctr, S.unit, S.a, S.b, S.range, S.theme, S.stamp, document.documentElement.lang, innerWidth]);
async function render() {
  const id = (location.hash || '#dash').slice(1);
  let p = PAGES.find(x => x.id === id) || PAGES[0];
  if (p.admin && !(S.user && S.user.role === 'Admin')) p = PAGES[0];
  S.page = p.id;
  if (window.track) track('page', p.id, p.title);
  $('#unitWrap').style.display = ['mom', 'pdf', 'map'].includes(p.id) || p.admin ? 'none' : '';
  const noUnit = ['mp', 'mc'].includes(p.id);     // manpower / machinery are reported per contractor, not per unit
  $('#unitSel').disabled = noUnit; $('#unitWrap').title = noUnit ? tr('Manpower and machinery are reported per contractor, not per unit') : '';
  $('#unitWrap').style.opacity = noUnit ? .5 : 1;
  $$('#nav a').forEach(a => a.classList.toggle('on', a.dataset.p === p.id));
  $('#pgTitle').textContent = p.title;
  $('#pgSub').textContent = '';
  setDateLabel();
  // a fresh #view for every render: a slow earlier page keeps painting its own detached one, never this one
  const old = $('#view'), menu = S._menu; S._menu = false;
  const tok = ++_rtok;
  const st = old.scrollTop;
  if (old.dataset.done && old.dataset.p !== p.id) KEPT.set(old.dataset.p, { v: old, st, sig: viewSig(), sub: $('#pgSub').innerHTML });
  const k = KEPT.get(p.id); KEPT.delete(p.id);
  if (menu && k && k.sig === viewSig()) { old.replaceWith(k.v); k.v.scrollTop = k.st; $('#pgSub').innerHTML = k.sub; return; }
  const v = old.cloneNode(false); delete v.dataset.done; v.dataset.p = p.id;
  v.innerHTML = loading();
  old.replaceWith(v);
  if (!S.days.length && !p.admin && !['rep', 'map'].includes(p.id)) { v.innerHTML = `<div class="empty">${tr('No daily reports loaded yet. Import a daily PMS file with the Importer first.')}</div>`; return; }      // empty database: a plain note instead of "Could not load"
  try { await p.fn(v); if (tok === _rtok) v.dataset.done = '1'; } catch (e) { if (tok === _rtok) v.innerHTML = errBox(e); console.error(e); }
  if (S._keepScroll) { v.scrollTop = st; S._keepScroll = false; }
}

/* live: the database is checked every 45 s; a new daily file / document refreshes the page */
async function poll(first) {
  const L = $('#live');
  try {
    const s = await api('stamp', {}, { nocache: true });
    L.className = 'live ok';
    L.querySelector('span').innerHTML = `Live · last load ${esc((s.loaded || '').slice(5, 16))}`;
    L.title = `Connected to ${s.server}\nchecked ${s.now}`;
    if (s.upd) offerUpdate(s.upd);
    if (S.stamp && s.stamp !== S.stamp) {
      S.mem.clear(); _acts = null; _ix = null;
      const before = maxDay();
      await loadDays(true);
      warm();
      if (maxDay() !== before) { if (!S.pin || S.b === before) { S.a = S.b = maxDay(); } toast(`📥 New daily PMS in the database: <b class="jd">${jstr(maxDay())}</b>`); }
      else toast('🔄 The database was updated — the page shows the new figures.');
      if ($('#modal').classList.contains('hidden')) { S._keepScroll = true; render(); }
    }
    S.stamp = s.stamp;
    return true;
  } catch (e) {
    L.className = 'live bad';
    L.querySelector('span').textContent = 'database not reachable';
    L.title = e.message;
    if (first) throw e;
    return false;
  }
}

function settings(done) {       // done: called from the sign-in screen, where no data may be loaded yet
  api('status', {}, { nocache: true }).then(st => {
    const el = modal(`<div class="dlg"><h2>⚙ Database connection</h2>
      <div class="f"><span>Server</span><input id="sSrv" value="${esc(st.server)}"></div>
      <div class="f"><span>Sign in with</span><select id="sAuth"><option value="windows" ${st.auth !== 'sql' ? 'selected' : ''}>My Windows login (${esc(st.me)})</option><option value="sql" ${st.auth === 'sql' ? 'selected' : ''}>A SQL Server login</option></select></div>
      <div class="f sqlf"><span>User</span><input id="sUser" value="${esc(st.user || '')}"></div>
      <div class="f sqlf"><span>Password</span><input id="sPw" type="password" placeholder="(unchanged)"></div>
      <div class="note">Database ${esc(st.database)} · read only: the viewer never writes to the database. The password is kept encrypted for your Windows account only.</div>
      <div id="sMsg" class="note" style="margin-top:8px"></div>
      <div class="btns"><button class="btn" id="sCancel">Close</button><button class="btn pri" id="sSave">Connect</button></div></div>`);
    const tog = () => $$('.sqlf', el).forEach(x => x.style.display = $('#sAuth', el).value === 'sql' ? '' : 'none');
    tog(); $('#sAuth', el).onchange = tog;
    $('#sCancel', el).onclick = closeModal;
    $('#sSave', el).onclick = async () => {
      $('#sMsg', el).textContent = 'connecting ...';
      const body = new URLSearchParams({ server: $('#sSrv', el).value, auth: $('#sAuth', el).value, user: $('#sUser', el).value, pw: $('#sPw', el).value }).toString();
      try {
        await api('setconn', {}, { post: body, nocache: true });
        S.mem.clear(); _acts = null; closeModal(); toast('✔ Connected'); if (done) { done(); return; } await loadDays(true); poll(); render();
      } catch (e) { $('#sMsg', el).innerHTML = `<span class="down">${esc(e.message)}</span>`; }
    };
  });
}

/* the one button that clears everything: every filter, the search words, the dates -> all the data up to the newest day */
function clearAll() {
  S.ctr = 'all'; S.unit = ''; S.range = false; S.pin = false; S.a = S.b = maxDay();
  QF.q = ''; QF.onlyWork = false; PF.q = ''; PF.u = ''; PF.di = ''; PF.moved = false; PF.sort = null; PF.open = null; CF.q = ''; CF.u = ''; CF.di = ''; CF.moved = false; CF.sort = null;
  MF.q = ''; MF.di = 'all'; MF.rest = false; KF.q = ''; OF.q = ''; OF.party = 'All'; OF.useDates = false;
  if (window.PDFF) { PDFF.q = ''; PDFF.party = 'All'; }
  buildCtr(); syncUnit(); setDateLabel();
  if (window.track) track('action', 'filter', 'clear all filters');
  toast('Filters cleared · showing all the data up to ' + jstr(maxDay()));
  render();
}
async function initUnits() {
  try {
    const acts = rows(await api('acts'));
    S.units = [...new Set(acts.filter(r => r.u).map(r => String(r.u)))].sort((a, b) => (parseFloat(a) || 999) - (parseFloat(b) || 999) || a.localeCompare(b));
  } catch (e) { S.units = []; }
  const sel = $('#unitSel');
  sel.innerHTML = `<option value="">${esc(tr('All units'))}</option>` + S.units.map(u => `<option value="${esc(u)}">${esc(u)}</option>`).join('');
  sel.value = S.unit || '';
  sel.onchange = () => { S.unit = sel.value; PF.u = S.unit; CF.u = S.unit; if (window.track) track('action', 'filter', 'unit ' + (S.unit || 'all')); render(); };
}
function syncUnit() { const sel = $('#unitSel'); if (sel) sel.value = S.unit || ''; }

async function boot() {
  loadState();
  applyTheme();
  initLang();
  await ensureLogin();
  await UD.load(); loadState(); applyTheme(); applyLang();   // the signed-in person's own save file (theme, language, map marks, notes ...)
  buildNav();
  buildCtr();
  $('#btnClear').onclick = clearAll;
  $('#dateBtn').onclick = () => openPicker();
  initSearch();
  $('#btnRefresh').onclick = () => { S.mem.clear(); _acts = null; loadDays(true).then(render).then(warm); toast('Refreshed from the database'); };
  $('#btnTheme').onclick = () => { S.theme = S.theme === 'dark' ? 'light' : 'dark'; applyTheme(); saveState(); render(); };
  $('#btnSettings').onclick = () => settings();
  $('#nav').addEventListener('click', e => { const a = e.target.closest('a[data-p]'); if (a && a.dataset.p !== S.page) S._menu = true; });
  addEventListener('hashchange', render);
  addEventListener('keydown', e => { if (e.key === 'F5') { e.preventDefault(); $('#btnRefresh').click(); } if (e.key === 'Escape') closeModal(); });
  let rt; addEventListener('resize', () => { clearTimeout(rt); rt = setTimeout(() => { S._keepScroll = true; render(); }, 350); });
  try {
    $('#spmsg').textContent = 'connecting to the PPC database ...';
    await poll(true);
    $('#spmsg').textContent = 'reading the daily PMS list ...';
    await loadDays();
    initUnits();
    if (!S.pin) { S.range = false; S.a = S.b = maxDay(); }
    $('#splash').classList.add('gone');
    setTimeout(() => $('#splash').remove(), 600);
    await render();
    whatsNew();
    warm();
  } catch (e) {
    $('#spmsg').innerHTML = `<span style="color:#ff9b9b">${esc(e.message)}</span><br><br><button class="btn pri" onclick="settings()">⚙ Connection settings</button> <button class="btn" onclick="location.reload()">Try again</button>`;
    $('.sp-bar').style.display = 'none';
    whatsNew();
  }
  setInterval(poll, 45000);
  setInterval(() => fetch('/api/ping').catch(() => { }), 20000);
  setInterval(() => fetch('/api/viewtick').then(r => r.json()).then(j => { if (j.login && window.onNeedLogin) { window.onNeedLogin(); setTimeout(() => { const m = document.getElementById('lgMsg'); if (m) m.textContent = j.error; }, 1500); } setWatched(j.watched); }).catch(() => { }), 2000);
}
boot();
