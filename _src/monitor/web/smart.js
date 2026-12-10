'use strict';
/* smart search: one box (top bar, Ctrl+K) over everything + the same matching in every page's own search box;
   right-click menus to follow an activity to where it shows and what it changes */

/* ---------------- matching ---------------- */
// lower case, Persian / Arabic digits to 0-9, Arabic ي ك to Persian ی ک, no zero-width joiners
const norm = s => String(s == null ? '' : s).toLowerCase()
  .replace(/[۰-۹]/g, c => '۰۱۲۳۴۵۶۷۸۹'.indexOf(c)).replace(/[٠-٩]/g, c => '٠١٢٣٤٥٦٧٨٩'.indexOf(c))
  .replace(/ي/g, 'ی').replace(/ك/g, 'ک').replace(/[‌‏‎]/g, '');
const squash = s => norm(s).replace(/[\s\-_/.,()&]+/g, '');
/* every word must be found; "tk20314" finds "TK-20314", "u40" finds unit 40, "-word" excludes, "a|b" means either */
function smartMatch(hay, q) {
  const words = norm(q).trim().split(/\s+/).filter(Boolean);
  if (!words.length) return true;
  const h = norm(hay), hs = squash(hay);
  return words.every(w => {
    if (w.startsWith('-') && w.length > 1) return !h.includes(w.slice(1));
    return w.split('|').some(x => {
      if (!x) return false;
      if (h.includes(x) || (squash(x) && hs.includes(squash(x)))) return true;
      const m = x.match(/^u(nit)?(\d+)$/);
      return !!m && new RegExp('(^|\\D)' + m[2] + '(\\D|$)').test(h);
    });
  });
}
const SEARCH_HELP = 'Words in any order · TK20314 = TK-20314 · u40 = unit 40 · -word leaves it out · a|b = either';

/* ---------------- right-click menu ---------------- */
function ctxMenu(ev, items) { CTX.show(ev, items); }

/* ---------------- going to a row ---------------- */
function gotoPMS(id, why) {
  PF.focus = id; PF.q = ''; PF.u = ''; PF.di = ''; PF.moved = false;
  if (why) toast(why);
  if (location.hash === '#pms') render(); else location.hash = '#pms';
}
async function findContractorRow(ids) {
  const d = asOf(), sn = await apiRows('csnaps');
  for (const sheet of Object.keys(SHEETS)) {
    const s = sn.filter(r => r.sheet === sheet && r.d <= d).pop();
    if (!s) continue;
    const t = rows(await api('cpms', { sid: s.sid, sheet }));
    const hit = t.find(r => ids.includes(r.id));
    if (hit) return { sheet, id: hit.id };
  }
  return null;
}
async function gotoContractor(ids) {
  toast('Looking for it in the contractors\' sheets ...');
  const r = await findContractorRow(ids.filter(Boolean));
  if (!r) { toast('Not found in the contractors\' sheets of this date.'); return; }
  CF.sheet = r.sheet; CF.focus = r.id; CF.q = ''; CF.u = ''; CF.di = ''; CF.moved = false;
  if (!(CTR[S.ctr] || CTR.all).sheets || !(CTR[S.ctr].sheets || []).includes(r.sheet)) { S.ctr = SHEETS[r.sheet].ctr; buildCtr(); }
  if (location.hash === '#cpms') render(); else location.hash = '#cpms';
}
function gotoQty(tag, sheet) {
  QF.view = 'status'; QF.q = tag; QF.onlyWork = false;
  if (sheet) QF.sheet = sheet;
  if (location.hash === '#qty') render(); else location.hash = '#qty';
}

/* how a change of one activity between two days shows on every level above it */
async function showEffect(id, sa, sb) {
  const el = modal(`<div class="dlg" style="width:min(1200px,95vw)"><h2>Where the change of ${esc(id)} shows</h2><div id="efBody">${loading()}</div><div class="btns"><button class="btn" id="efPms">Open in PMS Overall</button><button class="btn pri" onclick="closeModal()">Close</button></div></div>`);
  $('#efPms', el).onclick = () => { closeModal(); gotoPMS(id); };
  try {
    const [nb, na] = await Promise.all([overallPMS(sb.sid), overallPMS(sa.sid)]);
    const n = nb.find(x => x.id === id);
    if (!n) { $('#efBody', el).innerHTML = '<div class="empty">not in the PMS of this day</div>'; return; }
    const A = new Map(na.map(x => [x.id, x]));
    const o = A.get(id);
    const d = (n.eAc ?? n.ac ?? 0) - (o ? (o.eAc ?? o.ac ?? 0) : 0);
    const chain = n.anc.concat([n]);
    $('#efBody', el).innerHTML = `<div class="note" style="margin-bottom:8px">From <b class="jd">${jstr(sa.d)}</b> to <b class="jd">${jstr(sb.d)}</b> · this activity moved <b class="${cls(d)}">${spct(d, 2)}</b> · its share of the project ${pct(n.gw, 4)}</div>
      <div class="tw" style="max-height:60vh"><table class="t"><thead><tr><th class="c">LVL</th><th>Row</th><th class="r">Actual ${jstr(sa.d)}</th><th class="r">Actual ${jstr(sb.d)}</th><th class="r">Change of the row</th><th class="r">From this activity</th><th class="r">Share of the row's change</th><th class="r">Plan</th><th class="r">Variance</th></tr></thead><tbody>
      ${chain.map(x => {
        const y = A.get(x.id), a0 = y ? y.ac : null, a1 = x.ac, ch = isNum(a1) && isNum(a0) ? a1 - a0 : null;
        const from = x.gw ? d * n.gw / x.gw : null;
        return `<tr class="${x === n ? 'sel' : ''}" data-id="${esc(x.id)}"><td class="c">${x.lvl}</td><td style="padding-left:${6 + x.depth * 10}px">${esc(x.nm)} <span class="mut small">${esc(x.id)}</span></td><td class="num">${pct(a0)}</td><td class="num">${pct(a1)}</td>
          <td class="num ${cls(ch)}">${spct(ch, 3)}</td><td class="num"><b class="${cls(from)}">${spct(from, 4)}</b></td><td class="num">${isNum(ch) && Math.abs(ch) > 1e-9 && isNum(from) ? pct(from / ch, 0) : '–'}</td><td class="num">${pct(x.pc)}</td><td class="num ${cls(x.ac - x.pc)}">${spct(x.ac - x.pc)}</td></tr>`;
      }).join('')}</tbody></table></div><div class="note" style="margin-top:6px">Click a row to open it in PMS Overall. "From this activity" = the activity's change × its weight inside that row.</div>`;
    $('#efBody', el).onclick = e => { const tr = e.target.closest('tr[data-id]'); if (tr) { closeModal(); gotoPMS(tr.dataset.id); } };
  } catch (e) { $('#efBody', el).innerHTML = errBox(e); }
}

/* the right-click menu of an overall PMS activity (Compare two days, PMS Overall, Dashboard lists) */
function activityMenu(ev, id, ctx = {}) {
  const n = ctx.node;
  ctxMenu(ev, [
    ctx.notPms ? { icon: '▤', label: 'Show it in PMS Overall', run: () => gotoPMS(id) } : null,
    ctx.sa && ctx.sb ? { icon: '⤴', label: 'Where the change shows (every level above it)', run: () => showEffect(id, ctx.sa, ctx.sb) } : null,
    !ctx.sa ? { icon: '⤴', label: 'Its change since the day before', run: () => { const sb = snapFor(asOf()), sa = prevSnap(sb); if (sa) showEffect(id, sa, sb); } } : null,
    { icon: '▦', label: 'Find it in the contractors\' sheets', run: () => gotoContractor([n && n.sca, id, n && n.tg]) },
    n && n.tg && !n.hasKids ? { icon: '▤', label: `Site quantities of ${n.tg}`, run: () => gotoQty(n.tg) } : null,
    n && n.tg && !n.hasKids ? { icon: '⌕', label: `Search everything for ${n.tg}`, run: () => openSearch(n.tg) } : null,
    '-',
    { icon: '⧉', label: 'Copy the activity ID', run: () => { navigator.clipboard.writeText(id).then(() => toast('Copied ' + esc(id))); } },
  ]);
}

/* ---------------- global search ---------------- */
let _ix = null, _ixKey = '';
async function searchIndex() {
  const d = asOf(), key = d + '|' + S.stamp;
  if (_ix && _ixKey === key) return _ix;
  _ixKey = key;
  _ix = (async () => {
    const s = snapFor(d);
    const [nodes, csn, tsn, trades, mach] = await Promise.all([overallPMS(s.sid), apiRows('csnaps'), apiRows('tsnaps'), apiRows('trades'), apiRows('machines')]);
    const items = [];
    for (const n of nodes) items.push({ g: 'PMS Overall', icon: '▤', id: n.id, t: n.nm, sub: [n.id, n.u ? 'Unit ' + n.u : '', n.di, n.tg, 'L' + n.lvl, 'actual ' + pct(n.ac, 1)].filter(Boolean).join(' · '), hay: `${n.id} ${n.nm} ${n.tg || ''} unit ${n.u || ''} ${n.un || ''} ${n.di || ''} ${n.sc || ''}`, go: () => gotoPMS(n.id), node: n });
    const cs = await Promise.all(Object.keys(SHEETS).map(async sh => { const x = csn.filter(r => r.sheet === sh && r.d <= d).pop(); return x ? [sh, rows(await api('cpms', { sid: x.sid, sheet: sh }))] : [sh, []]; }));
    for (const [sh, l] of cs) for (const r of l) items.push({ g: 'Contractors PMS', icon: '▦', t: r.nm, sub: [SHEETS[sh].label, r.id, r.u ? 'Unit ' + r.u : '', r.tg, r.uom].filter(Boolean).join(' · '), hay: `${sh} ${r.id} ${r.nm} ${r.tg || ''} unit ${r.u || ''} ${r.di || ''} ${r.wp || ''}`, go: () => { CF.sheet = sh; CF.focus = r.id; CF.q = ''; CF.u = ''; CF.di = ''; CF.moved = false; if (S.ctr !== 'all' && SHEETS[sh].ctr !== S.ctr) { S.ctr = SHEETS[sh].ctr; buildCtr(); } location.hash === '#cpms' ? render() : (location.hash = '#cpms'); } });
    const ts = await Promise.all(Object.keys(QS).map(async sh => { const x = tsn.filter(r => r.sheet === sh && r.d <= d).pop(); return x ? [sh, pivotTags(await apiRows('tagq', { sheet: sh, sid: x.sid, psid: x.sid, bsid: x.sid }))] : [sh, []]; }));
    for (const [sh, l] of ts) for (const r of l) items.push({ g: 'Site quantities', icon: QS[sh].icon, t: r.tg, sub: [sh, 'Unit ' + r.u, r.sc, `done ${qnum(r.m.Done)} / ${qnum(r.m.Estimate)} ${QS[sh].u}`].filter(Boolean).join(' · '), hay: `${sh} ${r.tg} unit ${r.u} ${r.cat || ''} ${r.sc || ''} ${r.it || ''} ${r.sd || ''}`, go: () => gotoQty(r.tg, sh) });
    for (const t of trades) items.push({ g: 'Manpower job titles', icon: '◎', t: t.tn, sub: `${t.gn} · ${t.di}`, hay: `${t.tn} ${t.gn} ${t.di}`, go: () => { MF.tab = 'job'; MF.q = t.tn; location.hash === '#mp' ? render() : (location.hash = '#mp'); } });
    for (const m of mach) items.push({ g: 'Machinery', icon: '▣', t: m.mn, sub: `${m.cl || ''} ${m.di || ''}`, hay: `${m.mn} ${m.cl || ''} ${m.di || ''} ${m.mc}`, go: () => { KF.q = m.mn; location.hash === '#mc' ? render() : (location.hash = '#mc'); } });
    for (const p of PAGES) items.push({ g: 'Pages', icon: p.icon, t: p.title, sub: p.group, hay: `${p.title} ${p.group}`, go: () => location.hash = '#' + p.id });
    return items;
  })();
  _ix.catch(() => { _ix = null; });
  return _ix;
}
const GROUPS = ['Pages', 'PMS Overall', 'Contractors PMS', 'Site quantities', 'MOM & letters', 'MOM actions', 'Manpower job titles', 'Machinery'];
let _stok = 0;
async function runSearch(q) {
  const box = $('#gsPanel');
  if (!q.trim()) { box.innerHTML = `<div class="gs-help">${SEARCH_HELP}<br>Searches activities, tags (concrete, piling, steel), job titles, machines and pages.</div>`; return; }
  const tok = ++_stok;
  box.innerHTML = loading('Searching ...');
  try {
    const [ix, docs, acts] = await Promise.all([searchIndex(), [], []]);
    if (tok !== _stok) return;
    const hits = ix.filter(x => smartMatch(x.hay, q));
    for (const d of docs.slice(0, 40)) hits.push({ g: 'MOM & letters', icon: '≡', t: d.ti || d.nm, sub: [d.cat, d.no, d.party, d.d ? jstr(d.d) : ''].filter(Boolean).join(' · '), go: () => { OF.tab = 'docs'; OF.sel = d.id; OF.q = q; OF.useDates = false; OF.kind = 'All'; OF.party = 'All'; location.hash === '#mom' ? render() : (location.hash = '#mom'); } });
    for (const a of acts.slice(0, 40)) hits.push({ g: 'MOM actions', icon: '✓', t: (a.ds || '').replace(/\s+/g, ' ').slice(0, 140), sub: [a.st, a.resp, a.due ? 'due ' + jstr(a.due) : '', a.no].filter(Boolean).join(' · '), go: () => { OF.tab = 'act'; OF.q = q; OF.state = 'all'; OF.useDates = false; OF.party = 'All'; location.hash === '#mom' ? render() : (location.hash = '#mom'); } });
    _gsHits = hits;
    let h = '', i = 0;
    for (const g of GROUPS) {
      const l = hits.filter(x => x.g === g);
      if (!l.length) continue;
      h += `<div class="gs-g">${esc(g)} <span>${l.length}</span></div>` + l.slice(0, g === 'PMS Overall' || g === 'Contractors PMS' ? 8 : 6).map(x => `<div class="gs-i" data-i="${hits.indexOf(x)}"><span class="ic">${x.icon}</span><div><div class="tt" dir="auto">${esc(x.t)}</div><div class="ss" dir="auto">${esc(x.sub || '')}</div></div></div>`).join('');
      i++;
    }
    box.innerHTML = h || `<div class="gs-help">Nothing found for “${esc(q)}”.<br>${SEARCH_HELP}</div>`;
    const first = $('.gs-i', box); if (first) first.classList.add('on');
  } catch (e) { box.innerHTML = errBox(e); }
}
let _gsHits = [];
function openSearch(q) {
  const inp = $('#gs');
  inp.value = q || inp.value;
  inp.focus();
  $('#gsPanel').classList.remove('hidden');
  runSearch(inp.value);
}
function initSearch() {
  const inp = $('#gs'), panel = $('#gsPanel');
  let to;
  inp.addEventListener('focus', () => { panel.classList.remove('hidden'); runSearch(inp.value); searchIndex(); });
  inp.addEventListener('input', () => { clearTimeout(to); to = setTimeout(() => runSearch(inp.value), 280); });
  inp.addEventListener('keydown', e => {
    const all = $$('.gs-i', panel), cur = all.findIndex(x => x.classList.contains('on'));
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
      e.preventDefault();
      const n = Math.max(0, Math.min(all.length - 1, cur + (e.key === 'ArrowDown' ? 1 : -1)));
      all.forEach((x, i) => x.classList.toggle('on', i === n));
      if (all[n]) all[n].scrollIntoView({ block: 'nearest' });
    } else if (e.key === 'Enter' && all[cur]) { pick(+all[cur].dataset.i); }
    else if (e.key === 'Escape') { panel.classList.add('hidden'); inp.blur(); }
  });
  const pick = i => { const x = _gsHits[i]; panel.classList.add('hidden'); inp.blur(); if (x) x.go(); };
  panel.addEventListener('mousedown', e => { const it = e.target.closest('.gs-i'); if (it) { e.preventDefault(); pick(+it.dataset.i); } });
  panel.addEventListener('contextmenu', e => { const it = e.target.closest('.gs-i'); if (!it) return; const x = _gsHits[+it.dataset.i]; if (x && x.node) { panel.classList.add('hidden'); activityMenu(e, x.node.id, { node: x.node, notPms: true }); } });
  document.addEventListener('mousedown', e => { if (!e.target.closest('#gsWrap')) panel.classList.add('hidden'); });
  addEventListener('keydown', e => { if ((e.ctrlKey && e.key.toLowerCase() === 'k') || (e.key === '/' && !/INPUT|TEXTAREA|SELECT/.test(document.activeElement.tagName))) { e.preventDefault(); openSearch(); } });
}
