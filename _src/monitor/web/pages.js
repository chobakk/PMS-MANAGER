'use strict';
/* pages: Dashboard, PMS Overall, Contractors PMS */

const PAGES = [];
const page = (id, title, icon, group, fn, sub) => PAGES.push({ id, title, icon, group, fn, sub });
const ctrNow = () => CTR[S.ctr] || CTR.all;
/* the plan reported in each daily file up to the data date, then the current baseline curve */
const mergePlan = (hist, fut) => {
  const h = hist.filter(x => isNum(x[1]));
  const last = h.length ? h[h.length - 1][0] : '';
  return h.concat(fut.filter(x => x[0] > last));
};

/* project or contractor S-curve series: {plan, act, base = current baseline} */
async function curveFor(ck) {
  const c = CTR[ck] || CTR.all;
  if (!c.ids) {
    const t = await api('curve');
    const h = rows(t.sets[0]), f = rows(t.sets[1]);
    const base = f.map(r => [r.d, r.p]);
    return { base, plan: mergePlan(h.map(r => [r.d, r.p]), base), act: h.filter(r => isNum(r.a)).map(r => [r.d, r.a]) };
  }
  const t = await api('ccurve', { c: c.ids[0] });
  const past = rows(t.past), fut = rows(t.plan);
  const base = fut.map(r => [r.d, r.p]);
  return { base, plan: mergePlan(past.map(r => [r.d, r.p]), base), act: past.map(r => [r.d, r.a]) };
}

/* a sortable list of progress bars: name, weight, actual, plan, variance */
function plist(g, label) {
  if (!g.length) return '';
  return `<div class="slist"><div class="prow shead"><span class="n"><button data-k="n">${label}</button> <button data-k="w">weight</button></span><span></span><button class="v" data-k="a">Actual</button><button class="v" data-k="p">Plan</button><button class="v" data-k="v">Var.</button></div>` +
    g.map(x => `<div class="prow" data-n="${esc(x.k)}" data-w="${x.w}" data-a="${x.act}" data-p="${x.plan}" data-v="${x.act - x.plan}"><span class="n" title="${esc(x.k)}">${esc(x.k)} <span class="mut small">${pct(x.w, 1)}</span></span>${pbar(x.act, x.plan)}<span class="v">${pct(x.act, 1)}</span><span class="v mut">${pct(x.plan, 1)}</span><span class="v ${cls(x.act - x.plan)}">${spct(x.act - x.plan, 1)}</span></div>`).join('') + '</div>';
}

/* present manpower (day + night shift) per day per contractor */
function mpPresent(r) { return r.sh === 'D' || r.sh === 'N'; }

/* ======================================================================== DASHBOARD */
page('dash', 'Dashboard', '⌂', 'Overview', async (v) => {
  const d = asOf(), s = snapFor(d), c = ctrNow();
  $('#pgSub').innerHTML = `Daily PMS of <b class="jd">${jstr(s.d)}</b> (${D.en(s.d)}) · ${esc(c.name)}`;
  v.innerHTML = `
  <div class="grid g4" id="kpis">${'<div class="card kpi"><div class="loading" style="padding:20px"></div></div>'.repeat(4)}</div>
  <div class="grid g21 mt"><div class="card"><h3>S-curve · ${esc(c.short)} <span class="h-r"><label><input type="checkbox" id="dMA"> monthly actual bars</label></span></h3><div id="dCurve" style="min-height:360px">${loading()}</div></div>
    <div class="card"><h3>Contractors today <span class="h-r jd">${jstr(s.d)}</span></h3><div id="dCtr">${loading()}</div></div></div>
  <div class="grid g3 mt"><div class="card"><h3>Daily jobs &amp; values <span class="h-r">today · this month · total</span></h3><div id="dJobs" class="feed" style="max-height:380px">${loading()}</div></div>
    <div class="card"><h3>Major activities of the day</h3><div id="dNarr" class="feed" style="max-height:380px">${loading()}</div></div>
    <div class="card"><h3>Top progress today <span class="h-r">weighted</span></h3><div id="dTop" class="feed" style="max-height:380px">${loading()}</div></div></div>
  <div class="grid g2 mt"><div class="card"><h3>Progress by unit <span class="h-r legend"><span><i style="background:var(--plan);opacity:.5"></i>plan</span><span><i style="background:var(--acc)"></i>actual</span></span></h3><div id="dUnits">${loading()}</div></div>
    <div class="card"><h3>Progress by discipline</h3><div id="dDisc">${loading()}</div></div></div>
  <div class="grid g2 mt"><div class="card"><h3>Manpower · last 30 days <span class="h-r">present (day + night)</span></h3><div id="dMp">${loading()}</div></div>
    <div class="card"><h3>Machinery · last 30 days</h3><div id="dMc">${loading()}</div></div></div>`;

  const a30 = D.add(s.d, -29);
  const P = {
    nodes: overallPMS(s.sid), curve: curveFor(S.ctr), mp: apiRows('mpday', { a: a30, b: s.d }), mc: apiRows('mcday', { a: a30, b: s.d }),
    cd: apiRows('cdaily', { sid: s.sid }), narr: apiRows('narr', { sid: s.sid }), site: apiRows('site', { sid: s.sid }),
    spi: apiRows('spi'), croot: apiRows('croot'),
  };
  const safe = (p, el, fn) => p.then(fn).catch(e => { const x = $(el); if (x) x.innerHTML = errBox(e); });

  // KPIs
  safe(Promise.all([P.nodes, P.curve, P.mp, P.mc]), '#kpis', ([nodes, cv, mp, mc]) => {
    const f = filterCtr(nodes, c.ids);
    let pc, ac, at, pt;
    if (!c.ids) { const r = f.find(n => !n.depth); pc = r.pc; ac = r.ac; at = r.at; pt = r.pt; }
    else { const g = groupBy(f, () => 1)[0] || {}; pc = g.plan; ac = g.act; at = g.today; pt = g.ptoday; }
    const a7 = valAt(cv.act, D.add(s.d, -7)), a30v = valAt(cv.act, D.add(s.d, -30));
    const spi = pc ? ac / pc : null;
    const mpD = mp.filter(r => r.d === s.d), mcD = mc.filter(r => r.d === s.d);
    const inC = r => !c.ids || c.ids.includes(r.c);
    const pres = sum(mpD.filter(r => inC(r) && mpPresent(r)).map(r => r.n)), dir = sum(mpD.filter(r => inC(r) && mpPresent(r) && r.di === 'Direct').map(r => r.n));
    const work = sum(mcD.filter(r => inC(r) && (r.st === 'D' || r.st === 'N')).map(r => r.n)), allm = sum(mcD.filter(inC).map(r => r.n));
    const mpSer = [...new Set(mp.map(r => r.d))].sort().map(dd => sum(mp.filter(r => r.d === dd && inC(r) && mpPresent(r)).map(r => r.n)));
    const last = cv.plan.length ? cv.plan[cv.plan.length - 1][0] : null;
    $('#kpis').innerHTML = `
      <div class="card kpi" style="--kc:var(--act)"><div class="lab">Actual progress</div><div class="val">${pct(ac)}</div>
        <div class="foot">today <b class="${cls(at)}">${spct(at, 3)}</b> · 7 days <b>${spct(isNum(a7) ? valAt(cv.act, s.d) - a7 : null, 2)}</b></div>${spark(cv.act.slice(-60).map(x => x[1]), 'var(--act)')}</div>
      <div class="card kpi" style="--kc:var(--plan)"><div class="lab">Planned progress</div><div class="val">${pct(pc)}</div>
        <div class="foot">plan today ${spct(pt, 3)} · plan finish <span class="jd">${last ? jstr(last) : '–'}</span></div>${spark(cv.plan.filter(x => x[0] <= s.d).slice(-60).map(x => x[1]), 'var(--plan)')}</div>
      <div class="card kpi" style="--kc:${isNum(spi) && spi >= 1 ? 'var(--good)' : 'var(--bad)'}"><div class="lab">Variance · SPI</div><div class="val ${cls(ac - pc)}">${spct(ac - pc)}</div>
        <div class="foot">SPI <b class="${isNum(spi) ? (spi >= 0.98 ? 'up' : spi >= 0.9 ? 'warn' : 'down') : ''}">${isNum(spi) ? spi.toFixed(3) : '–'}</b> · 30 days gained ${spct(isNum(a30v) ? valAt(cv.act, s.d) - a30v : null)}</div></div>
      <div class="card kpi" style="--kc:var(--acc)"><div class="lab">On site today</div><div class="val">${num(pres)}<small>people</small></div>
        <div class="foot">direct ${num(dir)} · indirect ${num(pres - dir)} · machines ${num(work)}/${num(allm)} working</div>${spark(mpSer, 'var(--acc)')}</div>`;
  });

  // S-curve
  const drawCurve = () => safe(P.curve, '#dCurve', cv => scurve($('#dCurve'), { base: cv.base, plan: cv.plan, act: cv.act.filter(x => x[0] <= s.d), dataDate: s.d, h: 360, monthlyActual: $('#dMA') && $('#dMA').checked }));
  drawCurve();
  $('#dMA').onchange = drawCurve;

  // contractors
  safe(Promise.all([P.nodes, P.spi, P.croot, P.mp, P.cd]), '#dCtr', ([nodes, spi, croot, mp, cd]) => {
    const list = Object.values(CTR).filter(x => x.ids);
    $('#dCtr').innerHTML = list.map(x => {
      const g = groupBy(filterCtr(nodes, x.ids), () => 1)[0] || {};
      const sp = spi.filter(r => r.c === x.spi && r.d <= s.d).sort((a, b) => a.d < b.d ? -1 : 1);
      const lastSpi = sp.length ? sp[sp.length - 1] : null;
      const sheetRows = croot.filter(r => x.sheets.includes(r.sheet) && r.d <= s.d);
      const bySheet = {};
      for (const r of sheetRows) bySheet[r.sheet] = r;
      const sh = Object.values(bySheet);
      const mpx = sum(mp.filter(r => r.d === s.d && x.ids.includes(r.c) && mpPresent(r)).map(r => r.n));
      const jobs = cd.filter(r => x.ids.includes(r.c) && r.ty === 'Actual QTY' && r.tv > 0);
      const spiv = lastSpi ? lastSpi.spi : null;
      return `<div class="ctr"><div style="position:relative;width:120px;height:120px">${donut(g.act, g.plan, 120, x.color)}<div style="position:absolute;inset:0;display:flex;flex-direction:column;align-items:center;justify-content:center"><b style="font-size:15px">${pct(g.act, 1)}</b><span class="mut" style="font-size:10.5px">plan ${pct(g.plan, 1)}</span></div></div>
        <div><div class="nm"><span style="width:10px;height:10px;border-radius:3px;background:${x.color}"></span>${esc(x.name)} ${isNum(spiv) ? `<span class="pill ${spiv >= .95 ? 'g' : spiv >= .8 ? 'y' : 'r'}">SPI ${spiv.toFixed(2)} · ${esc(lastSpi.wl)}</span>` : ''}</div>
        <div class="meta"><span>in our PMS</span><b>${pct(g.act, 2)}</b><span>on site</span><b>${num(mpx)}</b>
        ${sh.map(r => `<span>${esc(r.sheet)} sheet</span><b>${pct(r.ac, 1)}${isNum(r.at) && r.at > 0 ? ` <span class="up small">${spct(r.at, 2)}</span>` : ''}</b>`).join('')}</div>
        <div class="small mut" style="margin-top:4px">${jobs.length ? 'today: ' + jobs.slice(0, 4).map(j => `${esc(j.jp)} <b style="color:var(--fg)">${qnum(j.tv)}</b> ${esc(j.uom || '')}`).join(' · ') : 'no quantities reported today'}</div></div></div>`;
    }).join('');
  });

  // daily jobs and values
  safe(P.cd, '#dJobs', cd => {
    const r = cd.filter(x => x.ty === 'Actual QTY' && (!c.ids || c.ids.includes(x.c)) && (x.tv || x.mq));
    const by = new Map();
    for (const x of r) { if (!by.has(x.ct)) by.set(x.ct, []); by.get(x.ct).push(x); }
    $('#dJobs').innerHTML = r.length ? [...by.entries()].map(([k, l]) => `<div class="small" style="font-weight:700;color:var(--acc);margin:6px 0 2px">${esc(k)}</div>
      <table class="t" style="font-size:12px"><tbody>${l.map(x => `<tr><td>${esc(x.jp)} <span class="mut">${esc(x.uom || '')}</span></td><td class="num"><b class="${x.tv > 0 ? 'up' : ''}">${qnum(x.tv)}</b></td><td class="num mut">${qnum(x.mq)}</td><td class="num mut">${qnum(x.td)}</td></tr>`).join('')}</tbody></table>`).join('')
      : '<div class="empty">no quantities in this daily file</div>';
  });
  safe(Promise.all([P.narr, P.site]), '#dNarr', ([n, site]) => {
    const st = site[0];
    $('#dNarr').innerHTML = (st ? `<div class="small mut" style="margin-bottom:6px">Report ${esc(st.rn || '')} · ${esc(st.w || '')} ${esc(st.t1 || '')}${st.t2 ? ' / ' + esc(st.t2) : ''}</div>` : '') +
      (n.length ? n.map((x, i) => `<div class="it"><span class="bul">${i + 1}</span><div>${esc(x.t)}${x.u ? ` <span class="pill">U${esc(x.u)}</span>` : ''}</div></div>`).join('') : '<div class="empty">no narrative in this daily file</div>');
  });
  safe(P.nodes, '#dTop', nodes => {
    const f = filterCtr(nodes, c.ids).filter(n => !n.hasKids && n.at > 0).sort((a, b) => b.at * b.WF - a.at * a.WF).slice(0, 14);
    $('#dTop').innerHTML = f.length ? f.map(n => `<div class="it" data-id="${esc(n.id)}" style="cursor:context-menu" title="right-click for more"><span class="bul" style="background:var(--orgL);color:var(--org)">${esc(n.u || '·')}</span><div style="flex:1;min-width:0"><div style="white-space:nowrap;overflow:hidden;text-overflow:ellipsis" title="${esc(n.nm)}">${esc(n.nm)} <span class="mut small">${esc(n.tg || '')}</span></div>
      <div class="small mut">${esc(n.di || '')} · now ${pct(n.ac, 1)} · today <b class="up">${spct(n.at, 2)}</b> · project ${spct(n.at * n.WF, 4)}</div></div></div>`).join('') : '<div class="empty">no progress recorded on this day</div>';
  });
  $('#dTop').oncontextmenu = e => { const it = e.target.closest('[data-id]'); if (!it) return; P.nodes.then(ns => { const n = ns.find(x => x.id === it.dataset.id); activityMenu(e, it.dataset.id, { node: n, notPms: true }); }); e.preventDefault(); };
  $('#dTop').onclick = e => { const it = e.target.closest('[data-id]'); if (it) gotoPMS(it.dataset.id); };
  safe(P.nodes, '#dUnits', nodes => {
    const g = groupBy(filterCtr(nodes, c.ids), n => n.u ? `Unit ${n.u}${n.un ? ' · ' + n.un : ''}` : null).sort((a, b) => b.w - a.w).slice(0, 14);
    $('#dUnits').innerHTML = plist(g, 'Unit') || '<div class="empty">no units</div>';
  });
  safe(P.nodes, '#dDisc', nodes => {
    const g = groupBy(filterCtr(nodes, c.ids), n => n.di).sort((a, b) => b.w - a.w).slice(0, 14);
    $('#dDisc').innerHTML = plist(g, 'Discipline') || '<div class="empty">no disciplines</div>';
  });
  safe(Promise.all([P.mp, api('contractors')]), '#dMp', ([mp, ct]) => {
    const names = Object.fromEntries(rows(ct).map(r => [r.id, r.name]));
    const days = [...new Set(mp.map(r => r.d))].sort();
    const ids = [...new Set(mp.filter(r => !c.ids || c.ids.includes(r.c)).map(r => r.c))].sort((a, b) => a - b);
    stackBars($('#dMp'), { cats: days, h: 230, labels: true, series: ids.map((id, i) => ({ name: names[id] || id, color: cColor(id), vals: days.map(dd => sum(mp.filter(r => r.d === dd && r.c === id && mpPresent(r)).map(r => r.n))) })) });
  });
  safe(P.mc, '#dMc', mc => {
    const days = [...new Set(mc.map(r => r.d))].sort();
    const inC = r => !c.ids || c.ids.includes(r.c);
    const st = [['D', 'Working (day)', '#2bb3a3'], ['N', 'Working (night)', '#4f9fe8'], ['I', 'Idle', '#e0b13c'], ['R', 'Repair', '#e0607e']];
    stackBars($('#dMc'), { cats: days, h: 230, labels: true, series: st.map(([k, n, col]) => ({ name: n, color: col, vals: days.map(dd => sum(mc.filter(r => r.d === dd && r.st === k && inC(r)).map(r => r.n))) })) });
  });
});

/* ======================================================================== PMS OVERALL */
const PF = { u: '', di: '', moved: false };
/* rows under the P6-level row keep their plan on that row: show no plan / variance there (filtered views roll them up) */
const noPlan = n => !!n.belowPlan;
const NP = '<span class="mut" title="planned on the P6 row above">·</span>';
page('pms', 'PMS Overall', '▤', 'PMS', async (v) => {
  if (PF.focus2) { PF.focus = PF.focus2; PF.focus2 = null; }
  else PF.u = S.unit || '';
  const d = asOf(), s = snapFor(d), c = ctrNow();
  $('#pgSub').innerHTML = `CSM-DR-P2 · PMS-Overall of <b class="jd">${jstr(s.d)}</b> (${D.en(s.d)}) · ${esc(c.name)}`;
  v.innerHTML = loading();
  let nodes;
  try { nodes = await overallPMS(s.sid); } catch (e) { v.innerHTML = errBox(e); return; }
  const in3d = await m3dKeys();
  const units = [...new Set(nodes.filter(n => n.u).map(n => n.u))].sort((a, b) => (parseFloat(a) || 999) - (parseFloat(b) || 999));
  const discs = [...new Set(nodes.filter(n => n.di).map(n => n.di))].sort();
  v.innerHTML = `<div class="bar"><input id="pq" title="${esc(SEARCH_HELP)}" placeholder="Smart search: ID, activity, tag, unit, discipline ..." style="width:230px" value="${esc(PF.q || '')}">
    <select id="pu"><option value="">All units</option>${units.map(u => `<option ${PF.u === u ? 'selected' : ''}>${esc(u)}</option>`).join('')}</select>
    <select id="pd"><option value="">All disciplines</option>${discs.map(u => `<option ${PF.di === u ? 'selected' : ''}>${esc(u)}</option>`).join('')}</select>
    <label><input type="checkbox" id="pm" ${PF.moved ? 'checked' : ''}> only progress today</label>
    <span class="seg" id="lvls">${[1, 2, 3, 4, 5, 6, 7].map(l => `<button data-l="${l}">L${l}</button>`).join('')}</span>
    <button class="btn" id="pAll">Expand all</button><button class="btn ${PF.back ? 'on' : ''}" id="pBack">⇤ Back columns</button><span class="sp"></span>
    <span class="mut small" id="pInfo"></span><button class="btn" id="pCsv">⇩ Excel (CSV)</button></div>
    <div id="pSum" class="grid g4" style="margin-bottom:12px"></div>
    <div class="tw pmsw" id="pT"></div>
    <div class="note" style="margin-top:6px">File ${esc(s.f)} · loaded ${esc(s.loaded)} by ${esc(s.who)} · file saved ${esc(s.modified || '')}${c.ids ? ' · contractor view: only the activities assigned to ' + esc(c.short) + ' in the PMS, rolled up by W.F' : ''}</div>`;
  const build = () => {
    let f = filterCtr(nodes, c.ids);
    if (PF.u || PF.di || PF.moved) f = filterLeaves(f, n => (!PF.u || n.u === PF.u) && (!PF.di || n.di === PF.di) && (!PF.moved || n.at > 0));
    const root = f.filter(n => !n.depth);
    const g = groupBy(f, () => 1)[0] || {};
    const top = !c.ids && !PF.u && !PF.di && !PF.moved ? root.find(n => n.lvl === 1) : null;
    const A = top ? top.ac : g.act, P = top ? top.pc : g.plan, T = top ? top.at : g.today, PT = top ? top.pt : g.ptoday;
    $('#pSum').innerHTML = `<div class="card kpi" style="--kc:var(--act)"><div class="lab">Actual · up to now</div><div class="val">${pct(A)}</div><div class="foot">up to last ${pct(top ? top.al : null)} </div></div>
      <div class="card kpi" style="--kc:var(--plan)"><div class="lab">Plan · up to now</div><div class="val">${pct(P)}</div><div class="foot">today plan ${spct(PT, 3)}</div></div>
      <div class="card kpi"><div class="lab">Variance</div><div class="val ${cls(A - P)}">${spct(A - P)}</div><div class="foot">SPI ${P ? (A / P).toFixed(3) : '–'}</div></div>
      <div class="card kpi" style="--kc:var(--good)"><div class="lab">Today</div><div class="val up">${spct(T, 3)}</div><div class="foot">${f.filter(n => !n.hasKids && n.at > 0).length} activities moved · W.F ${pct(g.w, 2)}</div></div>`;
    const P2 = v => pct(v, 2);
    const tt = new TreeTable({
      el: $('#pT'), nodes: f, in3d, startLevel: PF.level || 3, showBack: PF.back,
      back: [
        { label: 'Activity ID', back: 1, f: n => esc(n.id) }, { label: 'Unit', back: 1, f: n => esc(n.u || '') }, { label: 'Tag', back: 1, f: n => esc(n.tg || '') },
        { label: 'Discipline', back: 1, f: n => esc(n.di || '') }, { label: 'Sub Contractor', back: 1, f: n => esc(n.sc || (n.eff != null && ctrOfId(n.eff) ? ctrOfId(n.eff).short : '')) },
        { label: 'Plan Start', back: 1, f: n => n.ps ? `<span class="jd">${jstr(n.ps)}</span>` : '' }, { label: 'Plan Finish', back: 1, f: n => n.pf ? `<span class="jd">${jstr(n.pf)}</span>` : '' },
        { label: 'Actual Start', back: 1, f: n => n.ast ? `<span class="jd">${jstr(n.ast)}</span>` : '' }, { label: 'Actual Finish', back: 1, f: n => n.aft ? `<span class="jd">${jstr(n.aft)}</span>` : '' }],
      cols: [
        { label: 'W.V%', r: 1, f: n => pct(n.WV, 2), title: 'weight within its parent' }, { label: 'W.F%', r: 1, f: n => pct(n.WF, 4), title: 'weight in the whole project' },
        { band: 'Today', label: 'Plan%', r: 1, f: n => noPlan(n) ? NP : P2(n.pt) }, { band: 'Today', label: 'Actual%', r: 1, f: n => isNum(n.at) && n.at > 0 ? `<b>${P2(n.at)}</b>` : P2(n.at) },
        { band: 'Up to Now', label: 'Plan%', r: 1, f: n => noPlan(n) ? NP : P2(n.pc), x: n => noPlan(n) ? '' : n.pc }, { band: 'Up to Now', label: 'Actual%', r: 1, f: n => P2(n.ac) + miniBar(n.ac), x: n => n.ac },
        { band: 'Remain', label: 'Remain%', r: 1, f: n => isNum(n.ac) ? P2(Math.max(0, 1 - n.ac)) : '', x: n => isNum(n.ac) ? 1 - n.ac : '' },
        { band: 'Up to Last', label: 'Plan%', r: 1, f: n => noPlan(n) ? NP : P2(n.pl) }, { band: 'Up to Last', label: 'Actual%', r: 1, f: n => P2(n.al) },
        { label: 'Variance%', r: 1, title: 'actual − plan, only on rows that carry a plan', f: n => !noPlan(n) && isNum(n.ac) && isNum(n.pc) ? `<span class="${cls(n.ac - n.pc)}">${spct(n.ac - n.pc)}</span>` : NP, x: n => !noPlan(n) && isNum(n.ac) && isNum(n.pc) ? n.ac - n.pc : '' },
        { label: 'SPI', r: 1, f: n => !noPlan(n) && n.pc > 0 ? (n.ac / n.pc).toFixed(2) : NP, x: n => !noPlan(n) && n.pc > 0 ? n.ac / n.pc : '' }],
      onRender: k => $('#pInfo').textContent = `${k.toLocaleString()} rows shown of ${f.length.toLocaleString()}`,
    });
    tt.q = PF.q || '';
    tt.sort = PF.sort; tt.onSort = st => PF.sort = st;
    if (PF.open) tt.open = PF.open;
    if (PF.focus) {
      if (!f.some(n => n.id === PF.focus) && c.ids) { S.ctr = 'all'; buildCtr(); PF.focus2 = PF.focus; PF.focus = null; render(); return; }
      tt.focus = PF.focus; PF.focus = null; PF.open = tt.open;
    }
    tt.o.onCtx = (e, n) => activityMenu(e, n.id, { node: n });
    tt.render();
    $('#lvls').onclick = e => { const b = e.target.closest('button'); if (!b) return; PF.level = +b.dataset.l; tt.setLevel(PF.level); PF.open = tt.open; tt.render(); };
    $('#pAll').onclick = () => { tt.expandAll(); PF.open = tt.open; tt.render(); };
    $('#pBack').onclick = e => { PF.back = tt.showBack = !tt.showBack; e.target.classList.toggle('on', tt.showBack); tt.render(); };
    $('#pCsv').onclick = () => tt.exportCsv(`PMS Overall ${s.d}${c.ids ? ' ' + c.short : ''}`);
    let to;
    $('#pq').oninput = e => { clearTimeout(to); to = setTimeout(() => { PF.q = tt.q = e.target.value; tt.render(); }, 250); };
    PF.tt = tt;
  };
  $('#pu').onchange = e => { PF.u = S.unit = e.target.value; syncUnit(); PF.open = null; build(); };
  $('#pd').onchange = e => { PF.di = e.target.value; PF.open = null; build(); };
  $('#pm').onchange = e => { PF.moved = e.target.checked; PF.open = null; if (PF.moved) PF.level = 7; build(); };
  build();
});

/* ======================================================================== CONTRACTORS PMS */
const CF = { sheet: null, di: '', moved: false };
const estOf = n => isNum(n.en) && n.en > 0 ? n.en : (isNum(n.ec) && n.ec > 0 ? n.ec : null);
page('cpms', 'Contractors PMS', '▦', 'PMS', async (v) => {
  const d = asOf(), c = ctrNow();
  CF.u = S.unit || '';
  const sheets = c.ids ? c.sheets : Object.keys(SHEETS);
  if (!sheets.includes(CF.sheet)) CF.sheet = sheets[0];
  v.innerHTML = `<div class="tabs" id="cTabs"></div><div id="cBody">${loading()}</div>`;
  let sn;
  try { sn = await apiRows('csnaps'); } catch (e) { $('#cBody').innerHTML = errBox(e); return; }
  const forSheet = sh => sn.filter(r => r.sheet === sh && r.d <= d).pop();
  tabs($('#cTabs'), sheets.map(sh => [sh, `<span style="display:inline-block;width:8px;height:8px;border-radius:2px;margin-right:6px;background:${CTR[SHEETS[sh].ctr].color}"></span>${esc(SHEETS[sh].label)}`, forSheet(sh) ? jstr(forSheet(sh).d) : 'no data']), CF.sheet, k => { CF.sheet = k; CF.open = null; render(); });
  const snap = forSheet(CF.sheet);
  const day = snap && S.days.find(x => x.sid === snap.sid);
  if (!snap) { $('#cBody').innerHTML = `<div class="empty">The daily PMS has no ${esc(CF.sheet)} sheet on or before ${jstr(d)}.<br>First day with this sheet: ${jstr((sn.find(r => r.sheet === CF.sheet) || {}).d)}</div>`; return; }
  $('#pgSub').innerHTML = `${esc(SHEETS[CF.sheet].label)} · daily PMS of <b class="jd">${jstr(snap.d)}</b> (${D.en(snap.d)})${snap.d !== d ? ` <span class="pill y">no file on ${jstr(d)}: showing the newest before it</span>` : ''}`;
  if (!_acts) _acts = api('acts').then(t => new Map(rows(t).map(r => [r.k, r])));
  let res;
  try { res = await contractorPMS(snap.sid, CF.sheet, snap.d); } catch (e) { $('#cBody').innerHTML = errBox(e); return; }
  const nodes = res.nodes;
  const in3d = await m3dKeys();
  const roots = nodes.filter(n => !n.depth);
  const leaves = nodes.filter(n => !n.hasKids);
  const gsum = sum(roots.map(r => r.g || 0));
  const wavg = k => { let s = 0, w = 0; for (const r of roots) if (isNum(r[k])) { s += (r.g || 1) * r[k]; w += (r.g || 1); } return w ? s / w : null; };
  const A = roots.length === 1 ? roots[0].ac : wavg('ac'), P = roots.length === 1 ? roots[0].plan : wavg('plan'), T = roots.length === 1 ? roots[0].at : wavg('at');
  const CP = roots.length === 1 ? roots[0].cp : wavg('cp');
  const moved = leaves.filter(n => n.qt > 0 || n.at > 0);
  const units = [...new Set(leaves.filter(n => n.u).map(n => n.u))].sort();
  const discs = [...new Set(leaves.filter(n => n.di).map(n => n.di))].sort();
  if (!discs.includes(CF.di)) CF.di = '';
  $('#cBody').innerHTML = `<div class="grid g4" style="margin-bottom:12px">
      <div class="card kpi" style="--kc:var(--act)"><div class="lab">Actual · up to now</div><div class="val">${pct(A)}</div><div class="foot">sheet's own figure${roots[0] && isNum(roots[0].cp) ? ` · contractor claims ${pct(roots[0].cp)}` : ''}</div></div>
      <div class="card kpi" style="--kc:var(--plan)"><div class="lab">Contractor's own %</div><div class="val">${pct(CP)}</div><div class="foot">Subcontractor Pro% in the sheet</div></div>
      <div class="card kpi"><div class="lab">Ours − contractor's</div><div class="val ${cls(A - CP)}">${isNum(CP) ? spct(A - CP) : '–'}</div><div class="foot">the sheet's Var% column</div></div>
      <div class="card kpi" style="--kc:var(--good)"><div class="lab">Today</div><div class="val up">${spct(T, 3)}</div><div class="foot">${moved.length} items with work today</div></div></div>
    <div class="bar"><input id="cq" title="${esc(SEARCH_HELP)}" placeholder="Smart search: ID, task, tag, unit ..." style="width:220px" value="${esc(CF.q || '')}">
      <select id="cu"><option value="">All units</option>${units.map(u => `<option ${CF.u === u ? 'selected' : ''}>${esc(u)}</option>`).join('')}</select>
      <select id="cd"><option value="">All disciplines</option>${discs.map(u => `<option ${CF.di === u ? 'selected' : ''}>${esc(u)}</option>`).join('')}</select>
      <label><input type="checkbox" id="cm" ${CF.moved ? 'checked' : ''}> only work today</label>
      <span class="seg" id="clv">${[1, 2, 3, 4, 5, 6, 7, 8].map(l => `<button data-l="${l}">L${l}</button>`).join('')}</span>
      <button class="btn" id="cAll">Expand all</button><button class="btn ${CF.back ? 'on' : ''}" id="cBack">⇤ Back columns</button><span class="sp"></span><span class="mut small" id="cInfo"></span><button class="btn" id="cCsv">⇩ Excel (CSV)</button></div>
    <div class="tw pmsw" id="cT"></div>
    <div class="note" style="margin-top:6px">${day ? `File ${esc(day.f)} · loaded ${esc(day.loaded)} by ${esc(day.who)} · ` : ''}The daily contractor sheets carry no plan, so there is no plan / variance here: Var% compares our actual with the contractor's own percentage, as in the sheet.</div>`;
  const build = () => {
    let f = nodes;
    if (CF.u || CF.di || CF.moved) {
      const keep = new Set();
      for (const n of nodes) if (!n.hasKids && (!CF.u || n.u === CF.u) && (!CF.di || n.di === CF.di) && (!CF.moved || n.qt > 0 || n.at > 0)) { keep.add(n); n.anc.forEach(a => keep.add(a)); }
      f = nodes.filter(n => keep.has(n));
    }
    const P2 = v => pct(v, 2);
    const tt = new TreeTable({
      el: $('#cT'), nodes: f, contractor: true, in3d, colors: LVLC_C, startLevel: CF.level || (CF.sheet === 'FRJE' ? 1 : 4), showBack: CF.back,
      back: [{ label: 'Activity ID', back: 1, f: n => esc(n.id) }, { label: 'Unit', back: 1, f: n => esc(n.u || '') }, { label: 'Tag', back: 1, f: n => esc(n.tg || '') },
        { label: 'Disc.', back: 1, f: n => esc(n.di || '') }, { label: 'Work Package', back: 1, f: n => esc(n.wp || '') },
        { label: 'Plan Start', back: 1, f: n => n.ps ? `<span class="jd">${jstr(n.ps)}</span>` : '' }, { label: 'Plan Finish', back: 1, f: n => n.pf ? `<span class="jd">${jstr(n.pf)}</span>` : '' }],
      cols: [
        { label: 'UOM', f: n => esc(n.uom || '') },
        { label: 'W.V', r: 1, f: n => isNum(n.wv) ? pct(n.wv, 2) : '' }, { label: 'W.F', r: 1, f: n => isNum(n.wf) ? pct(n.wf, res.gk === 'wf' ? 4 : 2) : '' },
        { band: 'Estimate', label: 'Contract', r: 1, f: n => qnum(n.ec) }, { band: 'Estimate', label: 'New', r: 1, f: n => qnum(n.en) },
        { band: 'Work Quantity', label: 'Today', r: 1, f: n => n.qt > 0 ? `<b class="up">${qnum(n.qt)}</b>` : qnum(n.qt) },
        { band: 'Work Quantity', label: 'Up to Now', r: 1, f: n => qnum(n.qc) },
        { band: 'Work Quantity', label: 'Remain', r: 1, f: n => { const e = estOf(n); return isNum(e) ? qnum(Math.max(0, e - (n.qc || 0))) : ''; }, x: n => { const e = estOf(n); return isNum(e) ? e - (n.qc || 0) : ''; } },
        { band: 'Work Quantity', label: 'Up to Last', r: 1, f: n => qnum(n.ql) },
        { band: 'Today', label: 'Actual%', r: 1, f: n => n.at > 0 ? `<b>${P2(n.at)}</b>` : P2(n.at) },
        { band: 'Up to Now', label: 'Actual%', r: 1, f: n => P2(n.ac) + miniBar(n.ac), x: n => n.ac },
        { band: 'Remain', label: 'Remain%', r: 1, f: n => isNum(n.ac) ? P2(Math.max(0, 1 - n.ac)) : '', x: n => isNum(n.ac) ? 1 - n.ac : '' },
        { band: 'Up to Last', label: 'Actual%', r: 1, f: n => P2(n.al) },
        { label: 'Subcon. Pro%', r: 1, f: n => P2(n.cp), title: "the contractor's own percentage", x: n => n.cp },
        { label: 'Var% (ours − contractor)', r: 1, f: n => isNum(n.ac) && isNum(n.cp) ? `<span class="${cls(n.ac - n.cp)}">${spct(n.ac - n.cp)}</span>` : '–', x: n => isNum(n.ac) && isNum(n.cp) ? n.ac - n.cp : '' },
        { label: 'Actual Start', f: n => n.ast ? `<span class="jd">${jstr(n.ast)}</span>` : '' }, { label: 'Actual Finish', f: n => n.aft ? `<span class="jd">${jstr(n.aft)}</span>` : '' }]
        .concat(nodes.some(n => n.rm) ? [{ label: 'Remark', f: n => esc(n.rm || '') }] : []),
      onRender: k => $('#cInfo').textContent = `${k.toLocaleString()} rows shown of ${f.length.toLocaleString()}`,
    });
    tt.q = CF.q || '';
    tt.sort = CF.sort; tt.onSort = st => CF.sort = st;
    if (CF.focus) { tt.focus = CF.focus; CF.focus = null; }
    tt.o.onCtx = (e, n) => ctxMenu(e, [
      { icon: '▤', label: 'Show the linked activity in PMS Overall', run: async () => { const acts = await _acts; const hit = [...acts.values()].find(a => a.sca === n.id) || (n.tg && [...acts.values()].find(a => a.tg === n.tg && a.leaf)); if (hit) gotoPMS(hit.id); else toast('No overall PMS activity is linked to ' + esc(n.id)); } },
      n.tg ? { icon: '▤', label: `Site quantities of ${n.tg}`, run: () => gotoQty(n.tg) } : null,
      n.tg ? { icon: '⌕', label: `Search everything for ${n.tg}`, run: () => openSearch(n.tg) } : null,
      '-', { icon: '⧉', label: 'Copy the activity ID', run: () => navigator.clipboard.writeText(n.id).then(() => toast('Copied ' + esc(n.id))) }]);
    tt.render();
    $('#clv').onclick = e => { const b = e.target.closest('button'); if (!b) return; CF.level = +b.dataset.l; tt.setLevel(CF.level); tt.render(); };
    $('#cAll').onclick = () => { tt.expandAll(); tt.render(); };
    $('#cBack').onclick = e => { CF.back = tt.showBack = !tt.showBack; e.target.classList.toggle('on', tt.showBack); tt.render(); };
    $('#cCsv').onclick = () => tt.exportCsv(`${CF.sheet} ${snap.d}`);
    let to;
    $('#cq').oninput = e => { clearTimeout(to); to = setTimeout(() => { CF.q = tt.q = e.target.value; tt.render(); }, 250); };
  };
  $('#cu').onchange = e => { CF.u = S.unit = e.target.value; syncUnit(); build(); };
  $('#cd').onchange = e => { CF.di = e.target.value; build(); };
  $('#cm').onchange = e => { CF.moved = e.target.checked; if (CF.moved) CF.level = 8; build(); };
  build();
});
