'use strict';
/* sign-in, change of the first password, the access log hook, "report a bug / suggest" on right-click, and the contractor PDFs page.
   Users, passwords, access log and reports are managed ONLY in the Access Manager app (not here). */

/* ======================================================================== sign-in */
S.user = null;
let _loginRes = null;
window.onNeedLogin = () => { if (!$('#login')) ensureLogin(true); };

function loginBox(inner) {
  let el = $('#login');
  if (!el) { el = document.createElement('div'); el.id = 'login'; document.body.appendChild(el); }
  el.innerHTML = `<div class="lg"><img src="/img/logo_full.png" alt=""><h2>PMS MANAGER Site Monitor</h2><div class="lgs">Abadan Refinery Upgrading Project · Soleh Iran</div>${inner}</div>`;
  return el;
}
async function dbStatus() {
  const el = document.getElementById('ldb'); if (!el) return;
  el.textContent = 'Database: checking…';
  try {
    const r = await api('dbtest', {}, { nocache: true });
    el.innerHTML = r.ok ? '<span class="ok">● Database connected</span> · v' + esc(r.version) : '<span class="no">● Database not reachable</span> · v' + esc(r.version) + '<br>' + esc(r.error || '') + '<br>Server tried: ' + esc(r.server || '');
  } catch (e) { el.textContent = e.message; }
}
function ensureLogin(force) {
  return new Promise(async resolve => {
    let s;
    try { s = await api('session', {}, { nocache: true }); } catch (e) { resolve(); return; }
    if (!s.accounts) { S.user = null; resolve(); return; }       // no account exists yet: open
    if (s.in && !s.must && !force) { S.user = s; showUserChip(); resolve(); return; }
    const done = (u) => { S.user = u; const el = $('#login'); if (el) el.remove(); showUserChip(); resolve(); };
    const askChange = (old) => {
      const el = loginBox(`<div class="lgs2">Welcome. For your safety choose a new password now (at least 6 characters).</div>
        <div class="f"><span>Old password</span><input id="lgOld" type="password" value="${esc(old || '')}"></div>
        <div class="f"><span>New password</span><input id="lgNew" type="password"></div>
        <div class="f"><span>Repeat the new password</span><input id="lgNew2" type="password"></div>
        <div id="lgMsg" class="lgm"></div><div class="btns"><button class="btn pri" id="lgGo">Save and continue</button></div>`);
      const go = async () => {
        const n1 = $('#lgNew', el).value, n2 = $('#lgNew2', el).value;
        if (n1 !== n2) { $('#lgMsg', el).textContent = 'The two new passwords are not the same.'; return; }
        try { await api('changepw', { old: $('#lgOld', el).value, pw: n1 }, { nocache: true }); const s2 = await api('session', {}, { nocache: true }); done(s2); }
        catch (e) { $('#lgMsg', el).textContent = e.message; }
      };
      $('#lgGo', el).onclick = go;
      el.onkeydown = e => { if (e.key === 'Enter') go(); };
      $('#lgNew', el).focus();
    };
    if (s.in && s.must) { askChange(''); return; }
    if (s.saved && !force) { try { const r = await api('autologin', {}, { nocache: true }); if (r.must) { askChange(''); return; } done(r); return; } catch (e) { /* saved password no longer works: ask again */ } }
    const el = loginBox(`<input id="lgU" autocomplete="username" placeholder="Username" aria-label="Username">
      <input id="lgP" type="password" autocomplete="current-password" placeholder="Password" aria-label="Password" title="Your first password is your phone number; you will be asked to change it. After 5 wrong passwords the account is locked for 15 minutes. Every sign-in and every failed attempt is recorded.">
      <label class="lgr" title="The password is kept encrypted for your Windows account only"><input type="checkbox" id="lgRem"> Remember me on this PC</label>
      <div id="ldb"></div><div id="lgMsg" class="lgm"></div><button class="btn pri" id="lgGo">Sign in</button><button class="btn" id="lgConn">Connection…</button>`);
    $('#lgConn', el).onclick = () => settings(dbStatus);
    dbStatus();
    let pw = '';
    const go = async () => {
      pw = $('#lgP', el).value;
      $('#lgMsg', el).textContent = '';
      $('#lgGo', el).disabled = true;
      try {
        const r = await api('login', { user: $('#lgU', el).value, pw }, { nocache: true, post: 'user=' + encodeURIComponent($('#lgU', el).value) + '&pw=' + encodeURIComponent(pw) + ($('#lgRem', el).checked ? '&remember=1' : '') });
        if (r.must) askChange(pw); else done(r);
      } catch (e) { $('#lgMsg', el).textContent = '⚠ ' + e.message; $('#lgP', el).value = ''; $('#lgP', el).focus(); }
      $('#lgGo', el).disabled = false;
    };
    $('#lgGo', el).onclick = go;
    el.onkeydown = e => { if (e.key === 'Enter') go(); };
    $('#lgU', el).focus();
  });
}
function showUserChip() {
  const c = $('#userChip');
  if (!S.user || !S.user.user) { c.classList.add('hidden'); return; }
  c.classList.remove('hidden');
  c.innerHTML = `<b>👤 ${esc(S.user.name || S.user.user)}</b><span>${esc(S.user.role)}</span><button class="ghost sm" id="ucPw">Change password</button><button class="ghost sm" id="ucOut">Sign out</button>`;
  $('#ucOut').onclick = async () => { await UD.leave(); await api('logout', {}, { nocache: true }); location.reload(); };
  $('#ucPw').onclick = () => {
    const el = modal(`<div class="dlg"><h2>Change password</h2><div class="f"><span>Old password</span><input id="cpO" type="password"></div><div class="f"><span>New password</span><input id="cpN" type="password"></div>
      <div class="f"><span>Repeat the new password</span><input id="cpN2" type="password"></div><div id="cpM" class="note"></div><div class="btns"><button class="btn" id="cpX">Cancel</button><button class="btn pri" id="cpS">Save</button></div></div>`);
    $('#cpX', el).onclick = closeModal;
    $('#cpS', el).onclick = async () => {
      if ($('#cpN', el).value !== $('#cpN2', el).value) { $('#cpM', el).textContent = 'The two new passwords are not the same.'; return; }
      try { await api('changepw', { old: $('#cpO', el).value, pw: $('#cpN', el).value }, { nocache: true }); closeModal(); toast('✔ Password changed'); } catch (e) { $('#cpM', el).textContent = e.message; }
    };
  };
}

/* ======================================================================== access log hook */
let _lastTrack = '';
function track(ev, page, detail) {
  if (!S.user || !S.user.user) return;
  const k = ev + '|' + page + '|' + detail;
  if (ev === 'page' && k === _lastTrack) return;
  _lastTrack = k;
  const qs = new URLSearchParams({ ev, page: page || '', detail: (detail || '') + (ev === 'page' ? ' · ' + (S.lang) : '') }).toString();
  fetch('/api/track?' + qs).catch(() => { });
}
/* the date, the search box and the filters are logged when they change (not on every key) */
let _tq; document.addEventListener('change', e => { const t = e.target; if (t && t.tagName === 'SELECT' && t.id !== 'langSel') track('action', S.page, 'chose ' + (t.id || 'a list') + ' = ' + (t.value || '').slice(0, 40)); });
document.addEventListener('input', e => { const t = e.target; if (t && t.tagName === 'INPUT' && t.type === 'text' && t.id !== 'gs') { clearTimeout(_tq); _tq = setTimeout(() => track('action', S.page, 'searched "' + (t.value || '').slice(0, 40) + '"'), 1500); } });

/* ======================================================================== report a bug / suggest (right-click) */
function describeTarget(el) {
  const out = [];
  const td = el && el.closest ? el.closest('td,th') : null;
  if (td) {
    const tr = td.parentElement, tbl = td.closest('table');
    if (tbl && tbl.tHead) {
      let idx = [...tr.children].indexOf(td), head = '';
      try { const hm = headerMap(tbl); for (const [th, c] of hm) if (c === idx && th.closest('thead')) head = th.innerText.replace(/[▲▼]/g, '').trim(); } catch (e) { }
      if (head) out.push('Column: ' + head);
    }
    const first = [...tr.children].slice(0, 3).map(x => x.innerText.trim()).filter(Boolean).join(' | ');
    if (first) out.push('Row: ' + first.slice(0, 100));
    const v = td.innerText.trim();
    if (v) out.push('Value: ' + v.slice(0, 60));
  } else if (el && el.closest) {
    const card = el.closest('.card,.kpi,.bar,.tabs');
    const h = card && (card.querySelector('h3,.lab') || card);
    if (h) out.push('Section: ' + h.innerText.trim().split('\n')[0].slice(0, 80));
    const tx = (el.innerText || '').trim().split('\n')[0];
    if (tx) out.push('Text: ' + tx.slice(0, 80));
  }
  return out.join(' · ');
}
/* what exactly was under the pointer: the cell or element, its section, and the pointer position inside it (0..1) */
function clickSpot() {
  const c = _lastCtx;
  if (!c || !c.el || !c.el.closest) return { tx: '', sec: '', tag: '', fx: 0.5, fy: 0.5 };
  let el = c.el.closest('td,th,button,a,label,.kpi,.card,h3,.lab,.val,.pill,span,div') || c.el;
  const r = el.getBoundingClientRect();
  const card = el.closest('.card,.kpi,.bar,.tabs,.tw');
  const h = card && (card.querySelector('h3,.lab') || null);
  return { tx: (el.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 80), sec: h ? h.innerText.trim().split('\n')[0].slice(0, 80) : '', tag: el.tagName.toLowerCase(),
    fx: r.width ? Math.max(0, Math.min(1, (c.x - r.left) / r.width)) : 0.5, fy: r.height ? Math.max(0, Math.min(1, (c.y - r.top) / r.height)) : 0.5 };
}
/* the filters, searches and picks of each page live in these objects */
const pageFilters = p => ({ pms: { PF }, cpms: { CF }, qty: { QF }, mp: { MF }, mc: { KF }, pdf: { PDFF }, cmp: { XF }, mom: { OF, RF } })[p] || {};
/* everything needed to show the same place to the administrator (the Access Manager / the Monitor read this JSON) */
function reportCtx(title, row, col) {
  const o = Object.assign({ v: 1 }, clickSpot(), { p: S.page, pg: title, c: S.ctr, u: S.unit || '', a: S.a, b: S.b, r: S.range ? 1 : 0, lang: S.lang, row, col });
  const el = _lastCtx && _lastCtx.el;
  const tre = el && el.closest && el.closest('tr[data-id]');
  if (tre) o.rid = tre.dataset.id;
  if (el && el.closest && el.closest('#gsWrap')) o.gs = $('#gs').value;
  o.st = {};
  for (const [n, f] of Object.entries(pageFilters(S.page)))
    o.st[n] = Object.fromEntries(Object.entries(f).filter(([k, v]) => !/^(_|focus)/.test(k) && ['string', 'number', 'boolean'].includes(typeof v) && v !== '').map(([k, v]) => [k, typeof v === 'string' ? v.slice(0, 200) : v]));
  // search boxes and ticks that differ from how the page drew them
  o.in = {};
  for (const i of $$('#view input[id]')) {
    if (i.type === 'checkbox') { if (i.checked !== i.defaultChecked) o.in[i.id] = i.checked; }
    else if (['text', 'search', ''].includes(i.getAttribute('type') || '') && i.value && i.value !== i.defaultValue) o.in[i.id] = i.value.slice(0, 120);
  }
  if (S.page === 'map') { o.ms = MAPS.sheet; o.mp = MAPS.pageNo; if (MAPS.sel) o.tk = MAPS.sel.k; }
  if (S.page === 'm3d' || S.page === 'p2d') {
    o.mu = M3.unit || '';
    const m = M3.data && M3.sel >= 0 && M3.data.meta.tags[M3.sel];
    if (MAPS.sel) o.tk = MAPS.sel.k; else if (m) o.tk = m.k;
  }
  // the database column holds 1000 characters: give up the least useful parts first
  for (const k of ['tx', 'sec', 'row', 'in', 'st']) { if (JSON.stringify(o).length <= 1000) break; delete o[k]; }
  return JSON.stringify(o);
}
function feedbackDlg(kind, target) {
  const title = (PAGES.find(p => p.id === S.page) || {}).title || S.page;
  // everything needed to show the same place to the administrator (the Access Manager / the Monitor read this JSON)
  const rowTxt = (target.match(/Row: ([^·]*)/) || [])[1], colTxt = (target.match(/Column: ([^·]*)/) || [])[1];
  const ctx = reportCtx(title, (rowTxt || '').trim(), (colTxt || '').trim());
  const el = modal(`<div class="dlg"><h2>${kind === 'bug' ? '🐞 Report a bug' : '💡 Suggest something'}</h2>
    <div class="note">Page: <b>${esc(title)}</b>${target ? '<br>' + esc(target) : ''}</div>
    <div class="f"><span>What is wrong / what would you like?</span><textarea id="fbT" rows="5" style="width:100%"></textarea></div>
    <div id="fbM" class="note"></div><div class="btns"><button class="btn" id="fbX">Cancel</button><button class="btn pri" id="fbS">Send</button></div></div>`);
  $('#fbX', el).onclick = closeModal;
  $('#fbT', el).focus();
  $('#fbS', el).onclick = async () => {
    try { await api('feedback', { kind, page: title, target, text: $('#fbT', el).value, ctx }, { nocache: true }); closeModal(); toast('✔ Thank you - sent to the administrator'); }
    catch (e) { $('#fbM', el).textContent = e.message; }
  };
}
const _ctx0 = ctxMenu;
let _lastCtx = null;
/* every right-click menu: the page's own entries, then what fits the thing under the pointer, then the app's */
ctxMenu = function (ev, items) {
  _lastCtx = { el: ev.target, x: ev.clientX, y: ev.clientY };
  const el = ev.target, t = describeTarget(el), inModal = !!el.closest('#modal');
  const cell = el.closest('td');
  const word = CTX.clean(String(getSelection() || '') || (cell ? cell.innerText : ''));
  const tag = (S.page === 'map' || S.page === 'm3d' || S.page === 'p2d') && MAPS.sel ? MAPS.sel.k : '';
  const app = [];
  if (!inModal && word.length > 1 && word.length <= 60 && /[A-Za-z\u0600-\u06FF]/.test(word)) app.push({ icon: '🔎', label: 'Search everything for ' + CTX.quote(word), run: () => openSearch(word) });
  if (tag) app.push({ icon: '🧱', label: 'Site quantities of ' + tag, run: () => gotoQty(tag) }, { icon: '🔎', label: 'Search everything for ' + tag, run: () => openSearch(tag) }, { icon: '📋', label: 'Copy the tag ' + tag, run: () => CTX.copy(tag) });
  const page = inModal || cell ? [] : [
    { icon: '↻', label: 'Refresh from the database  (F5)', run: () => $('#btnRefresh').click() },
    { icon: '🔍', label: 'Search everything  (Ctrl+K)', run: () => openSearch() },
    { icon: '⟲', label: 'Clear filters · show all data', run: () => $('#btnClear').click() },
    { icon: '◐', label: 'Light / dark', run: () => $('#btnTheme').click() }];
  const report = inModal ? [] : [
    { icon: '🐞', label: tr('Report a bug here'), run: () => feedbackDlg('bug', t) },
    { icon: '💡', label: tr('Suggest something'), run: () => feedbackDlg('idea', t) }];
  return _ctx0(ev, [...(items || []), '-', ...app, '-', ...CTX.items(el), '-', ...page, '-', ...report]);
};
document.addEventListener('contextmenu', e => {
  if (e.defaultPrevented) return;
  const t = e.target;
  if (t && t.closest && t.closest('input,textarea,select,[contenteditable="true"],#login,#splash')) return;
  ctxMenu(e, []);
});
/* map and 3D model: a right DRAG moves the picture (their own code), a right CLICK without moving opens the menu */
let _rdown = null;
addEventListener('mousedown', e => { if (e.button === 2) _rdown = { x: e.clientX, y: e.clientY }; }, true);
addEventListener('contextmenu', e => {
  const t = e.target;
  if (!t.closest || !t.closest('.mp-vp') || t.closest('.mp-ned,input,textarea')) return;
  if (_rdown && Math.hypot(e.clientX - _rdown.x, e.clientY - _rdown.y) > 5) return;
  const el = t;
  setTimeout(() => ctxMenu({ target: el, clientX: e.clientX, clientY: e.clientY, preventDefault() { } }, []), 0);
}, true);

/* ======================================================================== CONTRACTOR PDFs */
const PDFF = { party: 'All', q: '', sel: null };
page('pdf', 'Contractor PDFs', '📕', 'Documents', async (v) => {
  const a = S.range ? S.a : '', b = asOf();
  v.innerHTML = `<div class="bar"><select id="pParty"><option>All</option></select><input id="pq" placeholder="Search name, contractor ..." value="${esc(PDFF.q)}" style="width:220px"><span class="sp"></span><span id="pN" class="mut"></span></div>
    <div class="split"><div class="tw" id="pList">${loading()}</div><div class="card docview" id="pView" style="padding:0"><div class="empty">Click a PDF to read it here.</div></div></div>`;
  $('#pgSub').innerHTML = `Hard copies (signed PDF) of the contractors' daily reports · ${a ? `<b class="jd">${jstr(a)}</b> → ` : 'up to '}<b class="jd">${jstr(b)}</b> · the PMS MANAGER Importer stores them in the database`;
  let sets;
  try { sets = (await api('pdfs', { a, b, party: PDFF.party, q: PDFF.q })).sets.map(rows); } catch (e) { $('#pList').innerHTML = errBox(e); return; }
  const [list, parties] = sets;
  $('#pParty').innerHTML = '<option>All</option>' + parties.map(p => `<option ${PDFF.party === p.p ? 'selected' : ''}>${esc(p.p)}</option>`).join('');
  $('#pParty').onchange = e => { PDFF.party = e.target.value; render(); };
  $('#pq').onchange = e => { PDFF.q = e.target.value; render(); };
  $('#pN').textContent = `${list.length}${list.length >= 2000 ? '+' : ''} PDFs · ${list.filter(x => x.stored).length} stored in the database`;
  let last = null;
  $('#pList').innerHTML = `<table class="t"><thead><tr><th>Date</th><th>Persian</th><th>Contractor</th><th>Unit</th><th>File</th><th class="r">KB</th><th>In database</th></tr></thead><tbody>` +
    list.map(x => { const g = x.d !== last; last = x.d; return `<tr data-id="${x.id}" class="${PDFF.sel === x.id ? 'sel' : ''}" style="cursor:pointer"><td>${g ? esc(x.d) : '<span class="mut">″</span>'}</td><td class="jd">${g ? jstr(x.d) : ''}</td><td>${esc(x.party || '')}</td><td>${esc(x.u || '')}</td><td class="wrap">${esc(x.nm)}</td><td class="num">${num(x.kb)}</td><td>${x.stored ? '<span class="up">✔</span>' : '<span class="mut" title="only on the share">share</span>'}</td></tr>`; }).join('') +
    (list.length ? '' : '<tr><td colspan="7" class="empty">no PDF for these filters</td></tr>') + '</tbody></table>';
  const show = id => { PDFF.sel = id; $('#pView').innerHTML = `<iframe src="/file/pdf?id=${id}#toolbar=1" style="width:100%;height:100%;min-height:70vh;border:0;background:#fff"></iframe>`; };
  $('#pList').onclick = e => { const tr = e.target.closest('tr[data-id]'); if (!tr) return; $$('tr.sel', $('#pList')).forEach(x => x.classList.remove('sel')); tr.classList.add('sel'); show(+tr.dataset.id); track('action', 'pdf', 'opened ' + tr.children[4].innerText.slice(0, 60)); };
  if (PDFF.sel && list.some(x => x.id === PDFF.sel)) show(PDFF.sel);
});

{ const i = PAGES.findIndex(p => p.id === 'pdf'), j = PAGES.findIndex(p => p.id === 'mom'); if (i > j) { const [pp] = PAGES.splice(i, 1); PAGES.splice(j + 1, 0, pp); } }

/* ======================================================================== "go to the place of a report" (--goto file) */
let _gotoBusy = false;
async function pollGoto() {
  if (_gotoBusy || !S.user) return;
  try { const g = await api('goto', {}, { nocache: true }); if (g && !g.none) { _gotoBusy = true; try { await applyGoto(g); } finally { _gotoBusy = false; } } } catch (e) { }
}
async function applyGoto(g) {
  let p = g.p;
  if (!PAGES.find(x => x.id === p)) { const t = PAGES.find(x => x.title === g.pg); p = t ? t.id : null; }
  if (!p) { toast('The place of this report is not known (an older report).'); return; }
  closeModal();
  S.ctr = CTR[g.c] ? g.c : 'all'; buildCtr();
  S.unit = g.u || ''; PF.u = CF.u = S.unit; syncUnit();
  if (g.a) { S.range = !!g.r && g.a !== (g.b || g.a); S.a = g.a; S.b = g.b || g.a; S.pin = true; setDateLabel(); }
  if (g.qs) QF.sheet = g.qs; if (g.qv) QF.view = g.qv; if (g.cs) CF.sheet = g.cs; if (g.mt) MF.tab = g.mt; if (g.kt) KF.tab = g.kt;
  QF.q = PF.q = CF.q = MF.q = KF.q = ''; QF.onlyWork = false; PF.moved = false; CF.moved = false;
  PF.level = CF.level = undefined; PF.back = CF.back = false; PF.open = CF.open = PF.sort = null; PF.di = CF.di = '';
  const F = pageFilters(p);
  for (const [n, v] of Object.entries(g.st || {})) if (F[n]) Object.assign(F[n], v);
  const searched = F.PF ? PF.q : F.CF ? CF.q : '';
  if (g.rid && !searched) { if (p === 'pms') PF.focus = g.rid; if (p === 'cpms') CF.focus = g.rid; }     // opens the closed levels above the row (it would clear a search)
  if (p === 'map') { MAPS.sel = null; if (g.ms) { MAPS.sheet = g.ms; MAPS.pageNo = g.mp || 1; } }
  if (p === 'm3d' || p === 'p2d') { MAPS.sel = null; M3.sel = -1; }
  toast(`📍 Showing what the user saw: <b>${esc((PAGES.find(x => x.id === p) || {}).title || p)}</b>`);
  if (location.hash !== '#' + p) history.replaceState(null, '', '#' + p);     // no hashchange: render once and wait until the page is ready
  await render();
  await restorePicks(p, g);
  if (g.gs) openSearch(g.gs); else if (g.row || g.rid || g.col || g.tx || g.sec) flashPlace(g);
}
/* the tag picked on a map and the words typed in boxes that no filter object remembers */
async function restorePicks(p, g) {
  if (p === 'm3d' || p === 'p2d') { const b = $$('#m3Units button').find(x => x.dataset.u === (g.mu || '')); if (b && M3.data) b.click(); }
  if (g.tk) {
    const t = (MAPS.tags || []).find(x => x.k === g.tk);
    if (p === 'map' && t) await mapSelect(t);
    else if ((p === 'm3d' || p === 'p2d') && M3.data) {
      const i = M3.data.meta.tags.findIndex(x => x.k === g.tk);
      if (t) m3dSelectTag(t, true); else if (i >= 0) m3dSelectModelTag(i, -1, true);
    }
  }
  for (const [id, v] of Object.entries(g.in || {})) {
    const i = $$('#view input[id]').find(x => x.id === id);
    if (!i) continue;
    if (typeof v === 'boolean') { if (i.checked !== v) { i.checked = v; i.dispatchEvent(new Event('change')); } }
    else if (i.value !== v) { i.focus(); i.value = v; i.dispatchEvent(new Event('input')); }
  }
  await new Promise(r => setTimeout(r, 500));     // the search boxes redraw after a short pause
}
function findSpot(g) {
  // 1) a table row (+ the column cell)
  const trs = $$('#view tbody tr');
  const hit = (g.rid && trs.find(tr => tr.dataset.id === g.rid)) || (g.row ? trs.find(tr => [...tr.children].slice(0, 3).map(x => x.innerText.trim()).filter(Boolean).join(' | ') === g.row) : null);
  if (hit) {
    let cell = null;
    const tbl = hit.closest('table');
    if (g.col && tbl && tbl.tHead) { try { const hm = headerMap(tbl); for (const [th, c] of hm) if (th.innerText.replace(/[▲▼]/g, '').trim() === g.col && hit.children[c]) cell = hit.children[c]; } catch (e) { } }
    return { row: hit, el: cell || hit };
  }
  // 2) any other element: the one whose text is exactly what the user clicked (inside the same section when known)
  if (g.tx) {
    const scope = g.sec ? ($$('#view h3, #view .lab').find(x => x.innerText.trim().split('\n')[0].slice(0, 80) === g.sec) || {}).parentElement : null;
    const all = $$('*', scope && scope.closest ? (scope.closest('.card,.kpi,.bar,.tabs,.tw') || $('#view')) : $('#view'));
    const ok = all.filter(e => e.children.length < 4 && (e.innerText || '').trim().replace(/\s+/g, ' ').slice(0, 80) === g.tx && (!g.tag || e.tagName.toLowerCase() === g.tag));
    if (ok.length) return { el: ok[0] };
  }
  if (g.sec) { const h = $$('#view h3, #view .lab').find(x => x.innerText.trim().split('\n')[0].slice(0, 80) === g.sec); if (h) return { el: h.closest('.card,.kpi') || h }; }
  return null;
}
/* a pulsing ring around the element and a dot exactly where the pointer was; it stays until the next click or 20 s */
function markPlace(el, g) {
  $$('.spotmark').forEach(x => x.remove());
  el.scrollIntoView({ block: 'center', inline: 'center' });
  setTimeout(() => {
    const r = el.getBoundingClientRect();
    const ring = document.createElement('div');
    ring.className = 'spotmark ring';
    ring.style.cssText = `left:${r.left - 6}px;top:${r.top - 6}px;width:${r.width + 12}px;height:${r.height + 12}px`;
    const dot = document.createElement('div');
    dot.className = 'spotmark dot';
    dot.style.cssText = `left:${r.left + (isNum(g.fx) ? g.fx : .5) * r.width}px;top:${r.top + (isNum(g.fy) ? g.fy : .5) * r.height}px`;
    const lab = document.createElement('div');
    lab.className = 'spotmark lab';
    lab.textContent = '📍 the user right-clicked here';
    lab.style.cssText = `left:${Math.max(8, r.left)}px;top:${Math.max(8, r.top - 30)}px`;
    document.body.append(ring, dot, lab);
    const off = () => { $$('.spotmark').forEach(x => x.remove()); removeEventListener('mousedown', off, true); };
    setTimeout(off, 20000); setTimeout(() => addEventListener('mousedown', off, true), 600);
  }, 350);
}
function flashPlace(g) {
  let tries = 0, searched = false;
  const t = setInterval(() => {
    tries++;
    const f = findSpot(g);
    if (f) {
      clearInterval(t);
      if (f.row) f.row.classList.add('flash');
      markPlace(f.el, g);
      return;
    }
    if (g.row && !searched && tries === 6) {       // not on screen (a closed tree, a filter): put the row's own words in the page's search box
      const box = $('#qq') || $('#pq') || $('#cq');
      const w = g.row.split(' | ').find(x => /[A-Za-z]/.test(x)) || g.row.split(' | ')[0];
      if (box && w) { box.value = w; box.dispatchEvent(new Event('input')); searched = true; }
    }
    if (tries > 44) { clearInterval(t); toast('The place is not on the page any more (the data changed)' + (g.row ? ': ' + esc(g.row) : '')); }
  }, 500);
}
addEventListener('hashchange', () => { if (!_gotoBusy) document.querySelectorAll('.spotmark').forEach(x => x.parentNode && x.parentNode.removeChild(x)); });
setInterval(pollGoto, 2000);
