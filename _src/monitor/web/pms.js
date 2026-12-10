'use strict';
/* the PMS trees (overall + contractors): data assembly, roll-ups, and the level-coloured tree table */

const LVLC = { 1: '#9DB7B4', 2: '#002060', 3: '#D9D9D9', 4: '#B8DA8D', 5: '#F7A67B', 6: '#4ED5C7', 7: '#D44865', 8: '#ffffff' };
const LVLC_C = Object.assign({}, LVLC, { 2: '#475A8D' });

/* order rows as a tree: parent before children, siblings in their own order; fills depth / kids / anc */
function treeOrder(list, idKey = 'id', parKey = 'p', sortKey) {
  const by = new Map(list.map(n => [n[idKey], n]));
  const kids = new Map();
  const roots = [];
  for (const n of list) {
    const p = n[parKey];
    if (p && p !== n[idKey] && by.has(p)) { if (!kids.has(p)) kids.set(p, []); kids.get(p).push(n); } else roots.push(n);
  }
  const srt = a => sortKey ? a.sort((x, y) => (x[sortKey] ?? 1e9) - (y[sortKey] ?? 1e9)) : a;
  const out = [];
  const walk = (n, depth, anc) => {
    n.depth = depth; n.anc = anc; n.kids = kids.get(n[idKey]) || []; n.hasKids = n.kids.length > 0;
    out.push(n);
    const a2 = anc.concat([n]);
    for (const c of srt(n.kids)) walk(c, depth + 1, a2);
  };
  for (const r of srt(roots)) walk(r, 0, []);
  return out;
}

/* ---------------- overall PMS of one daily file ---------------- */
let _acts = null;
async function overallPMS(sid) {
  const key = 'opms' + sid;
  if (S.mem.has(key)) return S.mem.get(key);
  const pr = (async () => {
    if (!_acts) _acts = api('acts').then(t => new Map(rows(t).map(r => [r.k, r])));
    const [acts, pm] = await Promise.all([_acts, api('pms', { sid })]);
    const list = [];
    for (const r of rows(pm)) {
      const a = acts.get(r.k);
      if (!a || a.lvl == null) continue;          // a stray row ('x') in the PMS
      list.push(Object.assign({}, a, r));
    }
    const ordered = treeOrder(list, 'id', 'p', 'r');
    for (const n of ordered) n.eff = n.c != null ? n.c : (n.anc.length ? n.anc[n.anc.length - 1].eff : null);
    // In the PMS the plan (and sometimes the actual) sits on the P6-level row; the rows under it show 0.
    // e* = the values that really apply to a row: those of the nearest row (itself or above) that carries them;
    // rows above every plan-bearing row keep their own (the sheet's own roll-up).
    for (const n of ordered) {
      n.authP = n.pc > 0 && !n.kids.some(k => k.pc > 0);
      n.authA = n.ac > 0 && !n.kids.some(k => k.ac > 0);
    }
    // rows under the P6-level row have no plan of their own (the sheet shows 0): no plan / variance for them
    for (const n of ordered) n.belowPlan = n.anc.some(a => a.authP);
    for (const n of ordered) {
      const chain = [n].concat(n.anc.slice().reverse());
      const sp = chain.find(x => x.authP), sa = chain.find(x => x.authA);
      n.ePc = sp ? sp.pc : n.pc; n.ePl = sp ? sp.pl : n.pl; n.ePt = sp ? sp.pt : n.pt;
      n.eAc = sa ? sa.ac : n.ac; n.eAl = sa ? sa.al : n.al; n.eAt = sa ? sa.at : n.at;
      if (!n.hasKids && sa === n) n.eAt = n.at;
    }
    // true share of the project: local weights (W.V) normalised among brothers, multiplied down the tree
    const roots = ordered.filter(x => !x.depth), rw = sum(roots.map(r => r.WF > 0 ? r.WF : 0));
    for (const n of ordered) {
      if (!n.depth) n.gw = rw > 0 ? (n.WF > 0 ? n.WF : 0) / rw : 1 / roots.length;
      if (!n.hasKids) continue;
      let tot = sum(n.kids.map(k => k.WV > 0 ? k.WV : 0));
      const useWF = !(tot > 0);
      if (useWF) tot = sum(n.kids.map(k => k.WF > 0 ? k.WF : 0));
      for (const k of n.kids) { const x = useWF ? k.WF : k.WV; k.gw = tot > 0 ? n.gw * (x > 0 ? x : 0) / tot : n.gw / n.kids.length; }
    }
    for (const n of ordered) n.nLeaves = n.hasKids ? 0 : 1;
    for (let i = ordered.length - 1; i >= 0; i--) { const n = ordered[i], p = n.anc[n.anc.length - 1]; if (p) p.nLeaves += n.nLeaves; }
    return ordered;
  })();
  S.mem.set(key, pr);
  pr.catch(() => S.mem.delete(key));
  return pr;
}

/* keep only some leaves (a contractor's, a unit's ...) and their parents. A row whose whole branch is kept shows
   the sheet's own figures; a row only partly kept is rolled up again from what is kept, weighted by project share. */
const FLD = ['pl', 'al', 'pt', 'at', 'pc', 'ac'], EF = { pl: 'ePl', al: 'eAl', pt: 'ePt', at: 'eAt', pc: 'ePc', ac: 'eAc' };
function filterCtr(nodes, ids) { return ids ? filterLeaves(nodes, n => ids.includes(n.eff)) : nodes; }
function filterLeaves(nodes, pred) {
  const keep = new Map();
  for (const n of nodes) if (!n.hasKids && pred(n)) { keep.set(n, (keep.get(n) || 0) + 1); n.anc.forEach(a => keep.set(a, (keep.get(a) || 0) + 1)); }
  const out = nodes.filter(n => keep.has(n)).map(n => Object.assign({}, n, { full: keep.get(n) === n.nLeaves }));
  const by = new Map(out.map(n => [n.id, n]));
  for (const n of out) { n.anc = n.anc.map(a => by.get(a.id)).filter(Boolean); n.kids = []; }
  for (const n of out) { const p = n.anc[n.anc.length - 1]; if (p) p.kids.push(n); }
  for (const n of out) n.hasKids = n.kids.length > 0;
  const roll = n => {
    if (n.full) { for (const f of FLD) n[f] = isNum(n[EF[f]]) ? n[EF[f]] : n[f]; n.w = n.gw || 0; }
    else {
      n.kids.forEach(roll);
      n.w = sum(n.kids.map(k => k.w));
      for (const f of FLD) {
        let s = 0, ww = 0;
        for (const k of n.kids) if (isNum(k[f])) { s += k.w * k[f]; ww += k.w; }
        n[f] = ww > 0 ? s / ww : null;
      }
    }
    if (n.full) n.kids.forEach(roll);
  };
  out.filter(n => !n.anc.length).forEach(roll);
  for (const n of out) { n.WF = n.w; const p = n.anc[n.anc.length - 1]; n.WV = p && p.w ? n.w / p.w : 1; }
  return out;
}

/* plan / actual grouped by a key of the leaves (unit, discipline ...): the biggest rows whose leaves all share
   one key count with their own sheet figures, weighted by their share of the project */
function groupBy(nodes, keyFn) {
  const keys = new Map();
  for (let i = nodes.length - 1; i >= 0; i--) {
    const n = nodes[i];
    let k;
    if (!n.hasKids) { k = keyFn(n); k = k == null || k === '' ? null : k; }
    else { const ks = new Set(n.kids.map(c => keys.get(c))); k = ks.size === 1 ? [...ks][0] : undefined; }
    keys.set(n, k);
  }
  const g = new Map();
  for (const n of nodes) {
    const k = keys.get(n);
    if (k == null) continue;
    const p = n.anc[n.anc.length - 1];
    if (p && keys.get(p) === k) continue;          // its parent already counts
    const w = n.w ?? n.gw ?? n.WF;
    if (!w) continue;
    const v = f => n.full === undefined ? (isNum(n[EF[f]]) ? n[EF[f]] : (n[f] || 0)) : (isNum(n[f]) ? n[f] : 0);
    let x = g.get(k);
    if (!x) g.set(k, x = { k, w: 0, p: 0, a: 0, t: 0, pt: 0, n: 0 });
    x.w += w; x.p += w * v('pc'); x.a += w * v('ac'); x.t += w * v('at'); x.pt += w * v('pt'); x.n++;
  }
  return [...g.values()].map(x => ({ k: x.k, w: x.w, plan: x.p / x.w, act: x.a / x.w, today: x.t / x.w, ptoday: x.pt / x.w, n: x.n }));
}

/* a wide table must end inside the window, else its horizontal slider is out of reach */
function fitTable(el) {
  if (!el || !el.classList.contains('pmsw')) return;
  const view = document.getElementById('view'), top = el.getBoundingClientRect().top + (view ? view.scrollTop : 0);
  el.style.maxHeight = Math.max(320, innerHeight - top - 16) + 'px';
}
addEventListener('resize', () => document.querySelectorAll('.tw.pmsw').forEach(fitTable));

/* ---------------- contractor PMS sheet ---------------- */
async function contractorPMS(sid, sheet, asof) {
  const t = await api('cpms', { sid, sheet });
  const list = rows(t);
  const ordered = treeOrder(list, 'id', 'p', 'k');
  // which column is the global weight? the one whose leaves add up closest to 1
  const leaves = ordered.filter(n => !n.hasKids);
  const sv = sum(leaves.map(l => l.wv)), sf = sum(leaves.map(l => l.wf));
  const gk = Math.abs(sv - 1) <= Math.abs(sf - 1) ? 'wv' : 'wf';
  const hasW = leaves.some(l => isNum(l[gk]) && l[gk] > 0);
  // plan % from the plan dates (the sheet's own plan columns are empty in the daily files)
  const lin = n => {
    if (!n.ps || !n.pf) return null;
    if (asof < n.ps) return 0;
    if (asof >= n.pf) return 1;
    return (D.diff(n.ps, asof) + 1) / (D.diff(n.ps, n.pf) + 1);
  };
  for (const n of leaves) { n.plan = lin(n); n.g = hasW ? (n[gk] || 0) : (n.ec || n.en || 1); }
  const roll = n => {
    if (!n.hasKids) return [n];
    const ls = n.kids.flatMap(roll);
    let s = 0, w = 0;
    for (const l of ls) if (isNum(l.plan)) { s += l.g * l.plan; w += l.g; }
    n.plan = w > 0 ? s / w : null;
    n.g = sum(ls.map(l => l.g));
    if (!hasW && !isNum(n.ac)) { let a = 0; for (const l of ls) a += l.g * (l.ac || 0); n.ac = n.g ? a / n.g : null; }
    return ls;
  };
  ordered.filter(n => !n.depth).forEach(roll);
  for (const n of ordered) n.var = isNum(n.ac) && isNum(n.plan) ? n.ac - n.plan : null;
  return { nodes: ordered, gk, hasW };
}

/* ---------------- tree table ---------------- */
class TreeTable {
  /* o: {el, nodes, cols:[{k,label,band,cls,f(n),title}], back:[...], colors, startLevel, name, contractor:bool} */
  constructor(o) {
    this.o = o;
    this.open = new Set();
    this.showBack = !!o.showBack;
    this.q = '';
    this.setLevel(o.startLevel || 3);
  }
  setLevel(l) { this.open = new Set(this.o.nodes.filter(n => n.depth + 1 < l && n.hasKids).map(n => n.id)); this.level = l; }
  expandAll() { this.open = new Set(this.o.nodes.filter(n => n.hasKids).map(n => n.id)); }
  /* the rows in tree order; with a sort chosen, brothers are sorted under their parent */
  order() {
    if (!this.sort) return this.o.nodes;
    const { get, dir } = this.sort;
    const roots = this.o.nodes.filter(n => !n.anc.length);
    const out = [];
    const srt = l => l.map(n => [get(n), n]).sort((a, b) => cmpVals(a[0], b[0], dir)).map(x => x[1]);
    const walk = n => { out.push(n); srt(n.kids || []).forEach(walk); };
    srt(roots).forEach(walk);
    return out;
  }
  visible() {
    const out = [];
    let hideBelow = Infinity;
    const q = this.q.trim();
    let hits = null;
    this.o.nodes.forEach(n => { n.hitSelf = false; });
    if (q) {
      hits = new Set();
      for (const n of this.o.nodes) {
        if (smartMatch(`${n.id} ${n.nm || ''} ${n.tg || ''} unit ${n.u || ''} ${n.un || ''} ${n.di || ''} ${n.sc || ''} ${n.wp || ''} ${n.uom || ''}`, this.q)) { hits.add(n); n.anc.forEach(a => hits.add(a)); n.hitSelf = true; }
      }
    }
    for (const n of this.order()) {
      if (n.depth > hideBelow) continue;
      hideBelow = Infinity;
      if (hits && !hits.has(n)) { hideBelow = n.depth; continue; }
      out.push(n);
      if (n.hasKids && !this.open.has(n.id) && !hits) hideBelow = n.depth;
    }
    this.hits = hits;
    return out;
  }
  render() {
    if (this.focus) {
      const f = this.o.nodes.find(n => n.id === this.focus);
      if (f) { f.anc.forEach(a => this.open.add(a.id)); this.flash = f.id; this.q = ''; }
    }
    const o = this.o, back = this.showBack ? (o.back || []) : [];
    const cols = o.cols;
    const colors = o.colors || LVLC;
    const bands = [];
    for (const c of cols) { const b = c.band || ''; if (bands.length && bands[bands.length - 1].b === b) bands[bands.length - 1].n++; else bands.push({ b, n: 1 }); }
    // the "back of the table" (IDs, unit, tag ...) sits on the left, as in the Excel sheet
    let h = '<table class="t pms' + (o.contractor ? ' c' : '') + '"><thead><tr>' +
      back.map((c, i) => `<th rowspan="2" data-sc="b${i}" class="sort ${c.r ? 'r' : ''}">${esc(c.label)}${this.mark('b' + i)}</th>`).join('') +
      (o.in3d ? '<th rowspan="2" class="c">Map</th>' : '') +
      `<th rowspan="2" data-sc="lvl" class="sort c">LVL${this.mark('lvl')}</th><th rowspan="2" data-sc="nm" class="sort">Activity${this.mark('nm')}</th>` +
      bands.map(b => b.b ? `<th colspan="${b.n}" class="band">${esc(b.b)}</th>` : `<th colspan="${b.n}"></th>`).join('') + '</tr><tr class="h2">' +
      cols.map((c, i) => `<th data-sc="c${i}" class="sort ${c.r ? 'r' : ''}" title="${esc((c.title ? c.title + ' · ' : '') + 'click to sort (inside each parent)')}">${esc(c.label)}${this.mark('c' + i)}</th>`).join('') + '</tr></thead><tbody>';
    const vis = this.visible();
    const parts = [];
    for (const n of vis) {
      const lv = n.lvl || (n.depth + 1);
      const leaf = !n.hasKids;
      const stripes = n.anc.map(a => `<i style="background:${colors[a.lvl || a.depth + 1] || '#ccc'}"></i>`).join('');
      const tg = n.hasKids ? `<span class="tg" data-t="${esc(n.id)}">${this.open.has(n.id) || this.hits ? '▾' : '▸'}</span>` : '<span class="tg no">•</span>';
      const hit = (this.hits && n.hitSelf) || n.id === this.flash;
      parts.push(`<tr data-id="${esc(n.id)}" class="L${Math.min(lv, 7)}${leaf ? ' leaf' : ' hk'}${hit ? ' hit' : ''}">` + back.map(c => `<td class="back">${c.f(n)}</td>`).join('') + (o.in3d ? `<td class="mapc">${n.tg && o.in3d.has(mkey(n.tg)) ? `<button data-map="${esc(n.tg)}" title="Show ${esc(n.tg)} in the 3D model" aria-label="Show ${esc(n.tg)} in the 3D model">◇</button>` : ''}</td>` : '') +
        `<td class="lv lvn">${lv}</td>` +
        `<td class="lv nm" title="${esc(n.nm)}" style="padding-left:${6 + n.depth * 4}px"><span class="stripes">${stripes}</span>${tg}${esc(n.nm || n.id)}</td>` +
        cols.map(c => `<td class="lv ${c.r ? 'num' : ''} ${c.cls ? c.cls(n) : ''}">${c.f(n)}</td>`).join('') + '</tr>');
    }
    h += parts.join('') + '</tbody></table>';
    o.el.innerHTML = h;
    o.el.onclick = e => {
      const m = e.target.closest('[data-map]');
      if (m) { gotoModel(m.dataset.map); return; }
      const h = e.target.closest('th[data-sc]');
      if (h) { this.sortBy(h.dataset.sc); const st = o.el.scrollTop; this.render(); o.el.scrollTop = st; return; }
      let t = e.target.closest('[data-t]');
      if (!t) { const row = e.target.closest('tr.hk[data-id]'); if (!row || String(getSelection()).length) return; t = { dataset: { t: row.dataset.id } }; }      // a click anywhere on a row that has lower levels opens / closes it
      const id = t.dataset.t;
      if (this.open.has(id)) this.open.delete(id); else this.open.add(id);
      const st = o.el.scrollTop;
      this.render();
      o.el.scrollTop = st;
    };
    o.el.oncontextmenu = e => { const tr = e.target.closest('tr[data-id]'); if (tr && o.onCtx) { const n = o.nodes.find(x => x.id === tr.dataset.id); if (n) o.onCtx(e, n); } };
    if (this.focus) {
      const tr = o.el.querySelector(`tr[data-id="${CSS.escape(this.focus)}"]`);
      if (tr) { setTimeout(() => { tr.scrollIntoView({ block: 'center' }); tr.classList.add('flash'); }, 30); }
      this.focus = null;
    }
    fitTable(o.el);
    if (o.onRender) o.onRender(vis.length);
  }
  mark(k) { return this.sort && this.sort.k === k ? `<span class="si">${this.sort.dir > 0 ? ' ▲' : ' ▼'}</span>` : ''; }
  sortBy(k) {
    const o = this.o;
    const strip = v => { const t = String(v).replace(/<[^>]+>/g, '').replace(/&amp;/g, '&').trim(); return cellVal({ dataset: {}, innerText: t }); };
    let get, num = true;
    if (k === 'lvl') get = n => n.lvl || n.depth + 1;
    else if (k === 'nm') { get = n => (n.nm || n.id || '').toLowerCase(); num = false; }
    else {
      const c = k[0] === 'b' ? (o.back || [])[+k.slice(1)] : o.cols[+k.slice(1)];
      get = n => { if (c.x) { const v = c.x(n); return isNum(v) ? v : (v == null || v === '' ? null : String(v).toLowerCase()); } return strip(c.f(n)); };
      num = !!c.r;
    }
    if (this.sort && this.sort.k === k) { if (this.sort.dir === (num ? 1 : -1)) { this.sort = null; return; } this.sort.dir = -this.sort.dir; }   // 3rd click: back to the sheet order
    else this.sort = { k, get, dir: num ? -1 : 1 };
    if (this.onSort) this.onSort(this.sort);
  }
  exportCsv(name) {
    const o = this.o, cols = (o.back || []).concat(o.cols);
    const strip = s => String(s).replace(/<[^>]+>/g, '').replace(/&amp;/g, '&').replace(/&lt;/g, '<').replace(/&gt;/g, '>').replace(/–/g, '');
    csv(name, ['LVL', 'Activity'].concat(cols.map(c => (c.band ? c.band + ' ' : '') + c.label)),
      o.nodes.map(n => [n.lvl || n.depth + 1, '  '.repeat(n.depth) + (n.nm || n.id)].concat(cols.map(c => c.x ? c.x(n) : strip(c.f(n))))));
  }
}
const miniBar = v => isNum(v) ? `<span class="mini"><i style="width:${Math.max(0, Math.min(100, v * 100))}%"></i></span>` : '';
