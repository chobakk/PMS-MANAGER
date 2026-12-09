'use strict';
/* pages: Quantities (concrete / piling / steel), Manpower, Machinery, Compare two days, MOM */

/* ======================================================================== QUANTITIES */
const QS = { 'Concrete Pouring': { u: 'm³', icon: '🧱' }, 'Piling': { u: 'piles', icon: '📍' }, 'Steel Structure': { u: 'ton', icon: '🏗' } };
const QF = { sheet: 'Concrete Pouring', view: 'status', onlyWork: false };
const MEAS = ['Estimate', 'DWG Received', 'Material Received', 'Front', 'Done', 'Remain'];
function pivotTags(list) {
  const out = new Map(), occ = new Map();
  for (const r of list) {
    const base = [r.u, r.cat, r.tg, r.it, r.sd].join('|');
    const ok = r.sid + '|' + r.m + '|' + base;
    const i = (occ.get(ok) || 0); occ.set(ok, i + 1);
    const key = base + '|' + i;
    let x = out.get(r.sid + '#' + key);
    if (!x) out.set(r.sid + '#' + key, x = { key, sid: r.sid, u: r.u, cat: r.cat, tg: r.tg, it: r.it, sd: r.sd, sc: r.sc, pr: r.pr, rm: r.rm, r: r.r, m: {} });
    x.m[r.m] = (x.m[r.m] || 0) + (r.v || 0);
    if (r.sc && !x.sc) x.sc = r.sc;
  }
  return [...out.values()];
}
const unitSort = (a, b) => (parseFloat(a) || 999) - (parseFloat(b) || 999) || String(a).localeCompare(String(b));
const ctrLabel = t => { const c = ctrOfText(t); return c ? c.short : (t || 'not set'); };

page('qty', 'Concrete · Piling · Steel', '🧱', 'Site quantities', async (v) => {
  const c = ctrNow(), q = QS[QF.sheet];
  v.innerHTML = `<div class="tabs" id="qTabs"></div><div class="bar"><span class="seg" id="qView"><button data-k="status" class="${QF.view === 'status' ? 'on' : ''}">Quantities for the picked dates</button><button data-k="log" class="${QF.view === 'log' ? 'on' : ''}">Daily log · who did what</button></span><span class="sp"></span><span id="qStamp" class="mut small"></span></div><div id="qBody">${loading()}</div>`;
  tabs($('#qTabs'), Object.keys(QS).map(k => [k, QS[k].icon + ' ' + tr(k)]), QF.sheet, k => { QF.sheet = k; render(); });
  $('#qView').onclick = e => { const b = e.target.closest('button'); if (b) { QF.view = b.dataset.k; render(); } };
  let sn;
  try { sn = (await apiRows('tsnaps')).filter(r => r.sheet === QF.sheet); } catch (e) { $('#qBody').innerHTML = errBox(e); return; }
  if (QF.view === 'log') return qtyLog(sn, c, q);
  // the picked day (or the last day of the picked period), the file before it (= "that day") and the file before the period starts
  const isRange = S.range && S.a !== S.b;
  const d = asOf();
  const cur = sn.filter(r => r.d <= d).pop();
  if (!cur) { $('#qBody').innerHTML = `<div class="empty">No ${esc(QF.sheet)} sheet on or before ${jstr(d)}.</div>`; return; }
  const prev = sn.filter(r => r.d < cur.d).pop();
  const base = isRange ? sn.filter(r => r.d < S.a).pop() : prev;          // what was done before the period
  const pa = isRange ? S.a : cur.d;
  const nd = D.diff(pa, cur.d) + 1;
  const lbl = isRange ? `${jstr(pa)} → ${jstr(cur.d)}` : jstr(cur.d);
  $('#pgSub').innerHTML = `${esc(QF.sheet)} · every tag of the sheet, in the sheet's own order · up to <b class="jd">${jstr(cur.d)}</b> (${D.en(cur.d)})${isRange ? ` · work in the dates <b class="jd">${jstr(pa)}</b> → <b class="jd">${jstr(cur.d)}</b> (${nd} days)` : ''}${cur.d !== d ? ` <span class="pill y">no file on ${jstr(d)}: newest before it</span>` : ''}`;
  $('#qStamp').innerHTML = `last file ${esc(cur.f)} · loaded ${esc(cur.loaded)} by ${esc(cur.who)}`;
  let list;
  try { list = pivotTags(await apiRows('tagq', { sheet: QF.sheet, sid: cur.sid, psid: prev ? prev.sid : cur.sid, bsid: base ? base.sid : cur.sid })); } catch (e) { $('#qBody').innerHTML = errBox(e); return; }
  const doneIn = sid => new Map(list.filter(x => x.sid === sid).map(x => [x.key, x.m.Done || 0]));
  const dPrev = prev ? doneIn(prev.sid) : new Map(), dBase = base ? doneIn(base.sid) : new Map();
  let now = list.filter(x => x.sid === cur.sid).sort((a, b) => a.r - b.r);          // the sheet's own row order
  for (const x of now) {
    const dn = x.m.Done || 0;
    x.day = dn - (dPrev.get(x.key) || 0);                    // done that day (the last day alone)
    x.per = isRange ? dn - (dBase.get(x.key) || 0) : x.day;  // done in the picked dates only
    x.cum = dn;                                              // whole project up to the date
    x.ctr = ctrLabel(x.sc); x.co = ctrOfText(x.sc);
  }
  if (c.ids) now = now.filter(x => x.co === c);
  if (S.unit) now = now.filter(x => String(x.u) === S.unit);
  // every tag stays, even with nothing done or nothing remaining. Order of the columns: estimate, today, up to now, remain, the rest
  const cols = [['Estimate', x => x.m.Estimate || 0, 0], ['Done that day', x => x.day, 1], ...(isRange ? [['Done in the dates', x => x.per, 1]] : []), ['Done up to the date', x => x.cum, 0], ['Remain', x => x.m.Remain || 0, 0],
    ['DWG Received', x => x.m['DWG Received'] || 0, 0], ['Material Received', x => x.m['Material Received'] || 0, 0], ['Front', x => x.m.Front || 0, 0]];
  const byC = new Map();
  for (const x of now) if (x.day) byC.set(x.ctr, (byC.get(x.ctr) || 0) + x.day);
  const T = f => sum(now.map(f));
  const estT = T(x => x.m.Estimate), cumT = T(x => x.cum);
  $('#qBody').innerHTML = `<div class="totstrip"><div class="tt0"><span>${esc(tr('Totals of every column'))}</span><b>${now.length} tags</b></div>${cols.map(c2 => `<div class="${c2[0] === 'Done that day' ? 'hl' : ''}"><span>${esc(tr(c2[0]))}</span><b>${qnum(T(c2[1]))} <small class="mut">${q.u}</small></b></div>`).join('')}<div><span>${esc(tr('% done'))}</span><b>${estT ? pct(cumT / estT, 1) : '–'}</b></div></div>
    <div class="bar"><input id="qq" title="${esc(SEARCH_HELP)}" placeholder="Smart search: tag, unit, contractor ..." value="${esc(QF.q || '')}" style="width:240px"><label><input type="checkbox" id="qt" ${QF.onlyWork ? 'checked' : ''}> only tags with work in these dates</label>
      <span class="mut small">${byC.size ? 'Done that day by ' + [...byC.entries()].filter(e => e[1]).sort((x, y) => y[1] - x[1]).map(([k, val]) => `${esc(k)} <b>${qnum(val)}</b>`).join(' · ') : ''}</span><span class="sp"></span><button class="btn" id="qCsv">⇩ Excel (CSV)</button></div>
    <div class="tw" id="qT"></div>`;
  const draw = () => {
    const f = now.filter(x => (!QF.onlyWork || x.per) && smartMatch(`unit ${x.u} ${x.tg} ${x.cat || ''} ${x.ctr} ${x.sc || ''} ${x.it || ''} ${x.sd || ''} ${x.rm || ''}`, QF.q || ''));
    const cell = (val, main) => `<td class="num">${isNum(val) ? (main && val !== 0 ? `<b class="${val > 0 ? 'up' : 'down'}">${qnum(val)}</b>` : val === 0 ? '<span class="mut">0</span>' : qnum(val)) : '<span class="mut">·</span>'}</td>`;
    let h = `<table class="t"><thead><tr><th>Unit</th><th>Category</th><th>Tag</th><th>Item / side</th><th>Contractor</th>${cols.map(c2 => `<th class="r">${c2[0]}</th>`).join('')}<th class="r">% done</th><th>Remark</th></tr></thead><tbody>`;
    h += f.map(x => `<tr><td>${esc(x.u || '')}</td><td>${esc(x.cat || '')}</td><td><b>${esc(x.tg || '')}</b></td><td class="mut">${esc([x.it, x.sd].filter(Boolean).join(' · '))}</td><td>${x.co ? `<span class="pill" style="color:${x.co.color}">${esc(x.co.short)}</span>` : `<span class="mut">${esc(x.sc || '')}</span>`}</td>
        ${cols.map(c2 => cell(c2[1](x), c2[2])).join('')}<td class="num">${x.m.Estimate ? pct(x.cum / x.m.Estimate, 0) + miniBar(x.cum / x.m.Estimate) : ''}</td><td class="mut small">${esc(x.rm || '')}</td></tr>`).join('');
    if (!f.length) h += `<tr><td colspan="${7 + cols.length}" class="empty">no tag matches these filters${QF.onlyWork ? ' · untick "only tags with work" to see every tag' : ''}</td></tr>`;
    h += `<tr class="tot"><td colspan="5">Total · ${f.length} tags</td>${cols.map(c2 => cell(sum(f.map(c2[1])), c2[2])).join('')}<td></td><td></td></tr></tbody></table>`;
    $('#qT').innerHTML = h;
    $('#qCsv').onclick = () => csv(`${QF.sheet} ${pa} ${cur.d}`, ['Unit', 'Category', 'Tag', 'Item', 'Side', 'Contractor'].concat(cols.map(c2 => c2[0]), ['Remark']), f.map(x => [x.u, x.cat, x.tg, x.it, x.sd, x.sc].concat(cols.map(c2 => c2[1](x)), [x.rm])));
  };
  let to;
  $('#qq').oninput = e => { clearTimeout(to); to = setTimeout(() => { QF.q = e.target.value; draw(); }, 200); };
  $('#qt').onchange = e => { QF.onlyWork = e.target.checked; draw(); };
  draw();
});

async function qtyLog(sn, c, q) {
  let a = S.a, b = S.b;
  if (!S.range || a === b) { b = asOf(); a = D.add(b, -29); }
  $('#pgSub').innerHTML = `${esc(QF.sheet)} · work entered per day · <b class="jd">${jstr(a)}</b> → <b class="jd">${jstr(b)}</b>${!S.range ? ' <span class="mut">(the last 30 days up to the picked day; pick a date range for other days)</span>' : ''}`;
  $('#qStamp').innerHTML = '';
  let list;
  try { list = await apiRows('taglog', { sheet: QF.sheet, a, b }); } catch (e) { $('#qBody').innerHTML = errBox(e); return; }
  const snaps = new Map(sn.map(r => [r.sid, r]));
  const days = [...new Set(list.map(r => r.d))].sort();
  const byDay = new Map();
  for (const r of list) {
    const k = [r.u, r.cat, r.tg, r.it, r.sd].join('|');
    if (!byDay.has(r.d)) byDay.set(r.d, new Map());
    const m = byDay.get(r.d);
    const o = m.get(k) || { u: r.u, cat: r.cat, tg: r.tg, it: r.it, sd: r.sd, sc: r.sc, v: 0, sid: r.sid };
    o.v += r.v || 0;
    m.set(k, o);
  }
  const ev = [];
  for (let i = 1; i < days.length; i++) {
    if (days[i] < a) continue;
    const p = byDay.get(days[i - 1]), n = byDay.get(days[i]);
    for (const [k, x] of n) {
      const dv = x.v - (p.get(k) ? p.get(k).v : 0);
      if (Math.abs(dv) > 1e-9) ev.push({ d: days[i], prevd: days[i - 1], u: x.u, tg: x.tg, cat: x.cat, it: x.it, sd: x.sd, sc: x.sc, co: ctrOfText(x.sc), dv, cum: x.v, sn: snaps.get(x.sid) });
    }
  }
  const evs = ev.filter(x => (!c.ids || x.co === c) && (!S.unit || String(x.u) === S.unit)).sort((x, y) => x.d < y.d ? 1 : x.d > y.d ? -1 : unitSort(x.u, y.u));
  const shown = days.filter(x => x >= a);
  const names = [...new Set(ev.map(x => x.co ? x.co.short : (x.sc || 'not set')))];
  $('#qBody').innerHTML = `<div class="card"><h3>Done per day by contractor <span class="h-r">${q.u} · change between two daily files</span></h3><div id="qLogC"></div></div>
    <div class="bar mt"><input id="qlq" title="${esc(SEARCH_HELP)}" placeholder="Smart search: tag, unit, contractor, date ..." style="width:260px" value="${esc(QF.q || '')}"><span class="sp"></span><span class="mut small">${evs.length} entries</span><button class="btn" id="qlCsv">⇩ Excel (CSV)</button></div><div class="tw" id="qLogT"></div>`;
  stackBars($('#qLogC'), { cats: shown, h: 220, labels: true, fmt: v => qnum(v), series: names.filter(nm => !c.ids || nm === c.short).map((nm, i) => ({ name: nm, color: (Object.values(CTR).find(x => x.short === nm) || {}).color || PAL[(i + 4) % PAL.length], vals: shown.map(dd => sum(ev.filter(x => x.d === dd && (x.co ? x.co.short : (x.sc || 'not set')) === nm && x.dv > 0).map(x => x.dv))) })) });
  const draw = (w = '') => {
    const ws = w.toLowerCase().split(/\s+/).filter(Boolean);
    const f = evs.filter(x => smartMatch(`unit ${x.u} ${x.tg} ${x.sc || ''} ${x.co ? x.co.short + ' ' + x.co.name : ''} ${x.it || ''} ${x.sd || ''} ${jstr(x.d)} ${x.d}`, w));
    let last = null;
    $('#qLogT').innerHTML = `<table class="t"><thead><tr><th>Date</th><th>Contractor</th><th>Unit</th><th>Tag</th><th>Item / side</th><th class="r">Done that day</th><th class="r">Done so far</th><th>Entered in</th><th>Loaded (time stamp)</th></tr></thead><tbody>` +
      f.map(x => { const g = x.d !== last; last = x.d; return (g ? `<tr class="sub"><td colspan="5"><span class="jd">${jstr(x.d)}</span> · ${D.wd(x.d)} ${D.en(x.d)}</td><td class="num">${qnum(sum(f.filter(y => y.d === x.d).map(y => y.dv)))}</td><td colspan="3"></td></tr>` : '') +
        `<tr><td class="jd">${jstr(x.d)}</td><td>${x.co ? `<span class="pill" style="color:${x.co.color}">${esc(x.co.short)}</span>` : esc(x.sc || 'not set')}</td><td>${esc(x.u || '')}</td><td><b>${esc(x.tg || '')}</b></td><td class="mut">${esc([x.it, x.sd].filter(Boolean).join(' · '))}</td>
        <td class="num"><b class="${x.dv > 0 ? 'up' : 'down'}">${snum(x.dv, x.dv % 1 ? 1 : 0)}</b></td><td class="num">${qnum(x.cum)}</td><td class="mut small">${esc(x.sn ? x.sn.f : '')}</td><td class="mut small">${esc(x.sn ? x.sn.loaded + ' · ' + x.sn.who : '')}</td></tr>`; }).join('') +
      (f.length ? '' : `<tr><td colspan="9" class="empty">no work entered in these days</td></tr>`) + '</tbody></table>';
    $('#qlCsv').onclick = () => csv(`${QF.sheet} log ${a} ${b}`, ['Date', 'Persian date', 'Contractor', 'Unit', 'Tag', 'Item', 'Side', 'Done that day', 'Done so far', 'File', 'Loaded'], f.map(x => [x.d, jstr(x.d), x.co ? x.co.short : x.sc, x.u, x.tg, x.it, x.sd, x.dv, x.cum, x.sn && x.sn.f, x.sn && x.sn.loaded]));
  };
  $('#qlq').oninput = e => { QF.q = e.target.value; draw(e.target.value); };
  draw(QF.q || '');
}

/* ======================================================================== MANPOWER */
const MF = { tab: 'sum', mode: 'whole', di: 'all', rest: false, per: 'avg' };
function rangeDays() {
  let a = S.range ? S.a : asOf(), b = asOf();
  if (D.diff(a, b) > 400) a = D.add(b, -400);
  return [a, b];
}
page('mp', 'Manpower', '👷', 'Resources', async (v) => {
  const [a, b] = rangeDays(), c = ctrNow();
  v.innerHTML = `<div class="tabs" id="mTabs"></div><div id="mBody">${loading()}</div>`;
  tabs($('#mTabs'), [['sum', 'Whole / Direct-Indirect'], ['job', 'Job titles']], MF.tab, k => { MF.tab = k; render(); });
  let mp, trades, cts;
  try { [mp, trades, cts] = await Promise.all([apiRows('mp', { a, b }), apiRows('trades'), apiRows('contractors')]); } catch (e) { $('#mBody').innerHTML = errBox(e); return; }
  const T = new Map(trades.map(t => [t.tc, t])), names = Object.fromEntries(cts.map(x => [x.id, x.name]));
  for (const r of mp) { const t = T.get(r.tc) || {}; r.di = t.di || 'Other'; r.gn = t.gn || 'Other'; r.tn = t.tn || r.tc; r.so = t.so || 999; }
  const data = mp.filter(r => !c.ids || c.ids.includes(r.c));
  const days = [...new Set(mp.map(r => r.d))].sort(), nd = Math.max(1, days.length);
  const isRange = days.length > 1;
  const per = isRange && MF.per === 'avg' ? (x => x / nd) : (x => x);
  const fmt = x => num(per(x), isRange && MF.per === 'avg' ? 1 : 0);
  $('#pgSub').innerHTML = isRange ? `<b class="jd">${jstr(a)}</b> → <b class="jd">${jstr(b)}</b> · ${nd} daily files · ${MF.per === 'avg' ? 'average per day' : 'man-days (sum)'}` : `Daily PMS of <b class="jd">${jstr(days[0] || b)}</b> · ${esc(c.name)}`;
  const ids = [...new Set(data.map(r => r.c))].sort((x, y) => x - y);
  const pres = r => r.sh === 'D' || r.sh === 'N';
  const perBar = isRange ? `<span class="seg" id="mPer"><button data-k="avg" class="${MF.per === 'avg' ? 'on' : ''}">Average / day</button><button data-k="sum" class="${MF.per === 'sum' ? 'on' : ''}">Man-days</button></span>` : '';
  if (MF.tab === 'sum') {
    const S_ = f => sum(data.filter(f).map(r => r.n));
    const rowsC = ids.map(id => {
      const f = r => r.c === id;
      return { id, name: names[id] || id, dP: S_(r => f(r) && pres(r) && r.di === 'Direct'), iP: S_(r => f(r) && pres(r) && r.di === 'Indirect'), dR: S_(r => f(r) && r.sh === 'R' && r.di === 'Direct'), iR: S_(r => f(r) && r.sh === 'R' && r.di === 'Indirect'),
        day: S_(r => f(r) && r.sh === 'D'), night: S_(r => f(r) && r.sh === 'N'), rest: S_(r => f(r) && r.sh === 'R'), loc: S_(r => f(r) && pres(r) && r.loc), non: S_(r => f(r) && pres(r) && !r.loc) };
    });
    const tot = k => sum(rowsC.map(x => x[k]));
    const whole = MF.mode === 'whole';
    $('#mBody').innerHTML = `<div class="bar"><span class="seg" id="mMode"><button data-k="whole" class="${whole ? 'on' : ''}">Whole work</button><button data-k="di" class="${!whole ? 'on' : ''}">Direct / Indirect</button></span>${perBar}<span class="sp"></span><button class="btn" id="mCsv">⇩ Excel (CSV)</button></div>
      <div class="grid g4" style="margin-bottom:12px">
        <div class="card kpi"><div class="lab">Present (day + night)</div><div class="val">${fmt(tot('day') + tot('night'))}</div><div class="foot">day ${fmt(tot('day'))} · night ${fmt(tot('night'))}</div></div>
        <div class="card kpi" style="--kc:var(--plan)"><div class="lab">Direct present</div><div class="val">${fmt(tot('dP'))}</div><div class="foot">${pct(tot('dP') / (tot('dP') + tot('iP') || 1), 0)} of present</div></div>
        <div class="card kpi" style="--kc:var(--act)"><div class="lab">Indirect present</div><div class="val">${fmt(tot('iP'))}</div><div class="foot">local ${fmt(tot('loc'))} · non-local ${fmt(tot('non'))}</div></div>
        <div class="card kpi" style="--kc:var(--warn)"><div class="lab">On rest</div><div class="val">${fmt(tot('rest'))}</div><div class="foot">total incl. rest ${fmt(tot('day') + tot('night') + tot('rest'))}</div></div></div>
      <div class="grid g2"><div class="card"><h3>By contractor</h3><div class="tw" style="max-height:none"><table class="t"><thead><tr><th>Contractor</th>${whole
        ? '<th class="r">Day</th><th class="r">Night</th><th class="r">Present</th><th class="r">Rest</th><th class="r">Total</th><th class="r">Local</th><th class="r">Non-local</th>'
        : '<th class="r">Direct</th><th class="r">Indirect</th><th class="r">Present</th><th class="r">Direct rest</th><th class="r">Indirect rest</th>'}</tr></thead><tbody>
        ${rowsC.map(x => `<tr><td><span style="display:inline-block;width:9px;height:9px;border-radius:2px;margin-right:6px;background:${cColor(x.id)}"></span>${esc(x.name)}</td>${whole
          ? `<td class="num">${fmt(x.day)}</td><td class="num">${fmt(x.night)}</td><td class="num"><b>${fmt(x.day + x.night)}</b></td><td class="num">${fmt(x.rest)}</td><td class="num">${fmt(x.day + x.night + x.rest)}</td><td class="num">${fmt(x.loc)}</td><td class="num">${fmt(x.non)}</td>`
          : `<td class="num">${fmt(x.dP)}</td><td class="num">${fmt(x.iP)}</td><td class="num"><b>${fmt(x.dP + x.iP)}</b></td><td class="num">${fmt(x.dR)}</td><td class="num">${fmt(x.iR)}</td>`}</tr>`).join('')}
        <tr class="tot"><td>Total</td>${whole ? `<td class="num">${fmt(tot('day'))}</td><td class="num">${fmt(tot('night'))}</td><td class="num">${fmt(tot('day') + tot('night'))}</td><td class="num">${fmt(tot('rest'))}</td><td class="num">${fmt(tot('day') + tot('night') + tot('rest'))}</td><td class="num">${fmt(tot('loc'))}</td><td class="num">${fmt(tot('non'))}</td>`
          : `<td class="num">${fmt(tot('dP'))}</td><td class="num">${fmt(tot('iP'))}</td><td class="num">${fmt(tot('dP') + tot('iP'))}</td><td class="num">${fmt(tot('dR'))}</td><td class="num">${fmt(tot('iR'))}</td>`}</tr></tbody></table></div></div>
        <div class="card"><h3>${isRange ? 'Present per day' : 'Present · last 30 days'}</h3><div id="mChart">${loading()}</div></div></div>`;
    $('#mMode').onclick = e => { const x = e.target.closest('button'); if (x) { MF.mode = x.dataset.k; render(); } };
    $('#mCsv').onclick = () => csv(`Manpower ${a} ${b}`, ['Contractor', 'Day', 'Night', 'Rest', 'Direct present', 'Indirect present', 'Direct rest', 'Indirect rest', 'Local present', 'Non-local present'], rowsC.map(x => [x.name, per(x.day), per(x.night), per(x.rest), per(x.dP), per(x.iP), per(x.dR), per(x.iR), per(x.loc), per(x.non)]));
    const chartData = isRange ? Promise.resolve(data) : apiRows('mpday', { a: D.add(b, -29), b }).then(r => r.filter(x => !c.ids || c.ids.includes(x.c)));
    chartData.then(cd => {
      const dd = [...new Set(cd.map(r => r.d))].sort();
      const series = whole ? [...new Set(cd.map(r => r.c))].sort((x, y) => x - y).map((id, i) => ({ name: names[id] || id, color: cColor(id), vals: dd.map(x => sum(cd.filter(r => r.d === x && r.c === id && pres(r)).map(r => r.n))) }))
        : [['Direct', 'var(--plan)'], ['Indirect', 'var(--act)']].map(([k, col]) => ({ name: k, color: css(col.slice(4, -1)), vals: dd.map(x => sum(cd.filter(r => r.d === x && r.di === k && pres(r)).map(r => r.n))) }));
      stackBars($('#mChart'), { cats: dd, h: 270, labels: true, series });
    }).catch(e => $('#mChart').innerHTML = errBox(e));
  } else {
    const fl = r => (MF.di === 'all' || r.di === MF.di) && (MF.rest || pres(r));
    const d2 = data.filter(fl);
    const tr = new Map();
    for (const t of trades) if (MF.di === 'all' || t.di === MF.di) tr.set(t.tc, { tc: t.tc, tn: t.tn, gn: t.gn || 'Other', di: t.di || 'Other', so: t.so || 999, by: {}, t: 0 });     // every job title of the sheet, even with nobody
    for (const r of d2) { let x = tr.get(r.tc); if (!x) tr.set(r.tc, x = { tc: r.tc, tn: r.tn, gn: r.gn, di: r.di, so: r.so, by: {}, t: 0 }); x.by[r.c] = (x.by[r.c] || 0) + r.n; x.t += r.n; }
    const list = [...tr.values()].sort((x, y) => x.so - y.so);
    const groups = [...new Set(list.map(x => x.di + '|' + x.gn))];
    $('#mBody').innerHTML = `<div class="bar"><span class="seg" id="mDi">${[['all', 'All'], ['Direct', 'Direct'], ['Indirect', 'Indirect']].map(([k, l]) => `<button data-k="${k}" class="${MF.di === k ? 'on' : ''}">${l}</button>`).join('')}</span>
      <label><input type="checkbox" id="mRest" ${MF.rest ? 'checked' : ''}> include people on rest</label>${perBar}<input id="mq" title="${esc(SEARCH_HELP)}" placeholder="Smart search: job title, group ..." style="width:220px" value="${esc(MF.q || '')}"><span class="sp"></span><button class="btn" id="mCsv">⇩ Excel (CSV)</button></div>
      <div class="tw" id="mT"></div>`;
    const draw = (w = '') => {
      const f = list.filter(x => smartMatch(`${x.tn} ${x.gn} ${x.di} ${x.tc}`, w));
      let h = `<table class="t"><thead><tr><th>Job title</th><th>D/I</th>${ids.map(id => `<th class="r">${esc(names[id] || id)}</th>`).join('')}<th class="r">Total</th></tr></thead><tbody>`;
      for (const g of groups) {
        const l = f.filter(x => x.di + '|' + x.gn === g);
        if (!l.length) continue;
        h += `<tr class="sub"><td>${esc(g.split('|')[1])}</td><td class="mut">${esc(g.split('|')[0])}</td>${ids.map(id => `<td class="num">${fmt(sum(l.map(x => x.by[id])))}</td>`).join('')}<td class="num">${fmt(sum(l.map(x => x.t)))}</td></tr>`;
        h += l.map(x => `<tr><td style="padding-left:22px">${esc(x.tn)}</td><td class="mut small">${esc(x.di)}</td>${ids.map(id => `<td class="num">${x.by[id] ? fmt(x.by[id]) : '<span class="mut">·</span>'}</td>`).join('')}<td class="num"><b>${fmt(x.t)}</b></td></tr>`).join('');
      }
      h += `<tr class="tot"><td>Total</td><td></td>${ids.map(id => `<td class="num">${fmt(sum(f.map(x => x.by[id])))}</td>`).join('')}<td class="num">${fmt(sum(f.map(x => x.t)))}</td></tr></tbody></table>`;
      $('#mT').innerHTML = h;
      $('#mCsv').onclick = () => csv(`Manpower job titles ${a} ${b}`, ['Group', 'Job title', 'Direct/Indirect'].concat(ids.map(id => names[id] || id), ['Total']), f.map(x => [x.gn, x.tn, x.di].concat(ids.map(id => per(x.by[id] || 0)), [per(x.t)])));
    };
    $('#mDi').onclick = e => { const x = e.target.closest('button'); if (x) { MF.di = x.dataset.k; render(); } };
    $('#mRest').onchange = e => { MF.rest = e.target.checked; render(); };
    $('#mq').oninput = e => { MF.q = e.target.value; draw(e.target.value); };
    draw(MF.q || '');
  }
  const pb = $('#mPer');
  if (pb) pb.onclick = e => { const x = e.target.closest('button'); if (x) { MF.per = x.dataset.k; render(); } };
});

/* ======================================================================== MACHINERY */
const KF = { tab: 'whole', per: 'avg' };
const MST = [['D', 'Working (day)'], ['N', 'Working (night)'], ['I', 'Idle'], ['R', 'Repair']];
page('mc', 'Machinery', '🚜', 'Resources', async (v) => {
  const [a, b] = rangeDays(), c = ctrNow();
  v.innerHTML = `<div class="tabs" id="kTabs"></div><div id="kBody">${loading()}</div>`;
  tabs($('#kTabs'), [['whole', 'Whole'], ['ctr', 'By contractor (as in the PMS sheet)']], KF.tab, k => { KF.tab = k; render(); });
  let mc, mach, cts;
  try { [mc, mach, cts] = await Promise.all([apiRows('mc', { a, b }), apiRows('machines'), apiRows('contractors')]); } catch (e) { $('#kBody').innerHTML = errBox(e); return; }
  const M = new Map(mach.map(m => [m.mc, m])), names = Object.fromEntries(cts.map(x => [x.id, x.name]));
  const data = mc.filter(r => !c.ids || c.ids.includes(r.c));
  for (const r of data) { const m = M.get(r.mc) || {}; r.mn = m.mn || r.mc; r.cl = m.cl || 'Other'; r.so = m.so || 999; }
  const days = [...new Set(mc.map(r => r.d))].sort(), nd = Math.max(1, days.length), isRange = nd > 1;
  const per = isRange && KF.per === 'avg' ? (x => x / nd) : (x => x);
  const fmt = x => x ? num(per(x), isRange && KF.per === 'avg' ? 1 : 0) : '<span class="mut">·</span>';
  $('#pgSub').innerHTML = isRange ? `<b class="jd">${jstr(a)}</b> → <b class="jd">${jstr(b)}</b> · ${nd} daily files · ${KF.per === 'avg' ? 'average per day' : 'machine-days'}` : `Daily PMS of <b class="jd">${jstr(days[0] || b)}</b> · ${esc(c.name)}`;
  const machs = new Map();
  for (const m of mach) machs.set(m.mc, { mc: m.mc, mn: m.mn, cl: m.cl || 'Other', so: m.so || 999, st: {}, by: {}, byW: {}, t: 0 });     // every machine of the sheet, even with none on site
  for (const r of data) { let x = machs.get(r.mc); if (!x) machs.set(r.mc, x = { mc: r.mc, mn: r.mn, cl: r.cl, so: r.so, st: {}, by: {}, byW: {}, t: 0 }); x.st[r.st] = (x.st[r.st] || 0) + r.n; x.by[r.c] = (x.by[r.c] || 0) + r.n; if (r.st === 'D' || r.st === 'N') x.byW[r.c] = (x.byW[r.c] || 0) + r.n; x.t += r.n; }
  const list = [...machs.values()].sort((x, y) => x.so - y.so).filter(x => smartMatch(`${x.mn} ${x.cl} ${x.mc}`, KF.q || ''));
  const classes = [...new Set(list.map(x => x.cl))];
  const ids = [...new Set(data.map(r => r.c))].sort((x, y) => x - y);
  const st = k => sum(list.map(x => x.st[k]));
  const perBar = isRange ? `<span class="seg" id="kPer"><button data-k="avg" class="${KF.per === 'avg' ? 'on' : ''}">Average / day</button><button data-k="sum" class="${KF.per === 'sum' ? 'on' : ''}">Machine-days</button></span>` : '';
  let h = `<div class="bar"><input id="kq" title="${esc(SEARCH_HELP)}" placeholder="Smart search: machine, class ..." style="width:220px" value="${esc(KF.q || '')}">${perBar}<span class="sp"></span><button class="btn" id="kCsv">⇩ Excel (CSV)</button></div>
    <div class="grid g4" style="margin-bottom:12px"><div class="card kpi" style="--kc:var(--good)"><div class="lab">Working</div><div class="val">${fmt(st('D') + st('N'))}</div><div class="foot">day ${fmt(st('D'))} · night ${fmt(st('N'))}</div></div>
      <div class="card kpi" style="--kc:var(--warn)"><div class="lab">Idle</div><div class="val">${fmt(st('I'))}</div><div class="foot">&nbsp;</div></div>
      <div class="card kpi" style="--kc:var(--bad)"><div class="lab">Under repair</div><div class="val">${fmt(st('R'))}</div><div class="foot">&nbsp;</div></div>
      <div class="card kpi"><div class="lab">All machines</div><div class="val">${fmt(st('D') + st('N') + st('I') + st('R'))}</div><div class="foot">${list.length} machine types</div></div></div>`;
  if (KF.tab === 'whole') {
    h += `<div class="grid g2"><div class="card"><h3>Per day</h3><div id="kChart"></div></div><div class="tw"><table class="t"><thead><tr><th>Machine</th>${MST.map(m => `<th class="r">${m[1]}</th>`).join('')}<th class="r">Total</th></tr></thead><tbody>`;
    for (const cl of classes) {
      const l = list.filter(x => x.cl === cl);
      h += `<tr class="sub"><td>${esc(cl)}</td>${MST.map(m => `<td class="num">${fmt(sum(l.map(x => x.st[m[0]])))}</td>`).join('')}<td class="num">${fmt(sum(l.map(x => x.t)))}</td></tr>` +
        l.map(x => `<tr><td style="padding-left:22px">${esc(x.mn)}</td>${MST.map(m => `<td class="num">${fmt(x.st[m[0]])}</td>`).join('')}<td class="num"><b>${fmt(x.t)}</b></td></tr>`).join('');
    }
    h += `<tr class="tot"><td>Total</td>${MST.map(m => `<td class="num">${fmt(st(m[0]))}</td>`).join('')}<td class="num">${fmt(sum(list.map(x => x.t)))}</td></tr></tbody></table></div></div>`;
  } else {
    h += `<div class="tw"><table class="t"><thead><tr><th rowspan="2">Machine</th>${ids.map(id => `<th colspan="2" class="band2">${esc(names[id] || id)}</th>`).join('')}<th colspan="2" class="band">Total</th></tr><tr class="h2">${ids.concat(['t']).map(() => '<th class="r">Working</th><th class="r">All</th>').join('')}</tr></thead><tbody>`;
    for (const cl of classes) {
      const l = list.filter(x => x.cl === cl);
      h += `<tr class="sub"><td>${esc(cl)}</td>${ids.map(id => `<td class="num">${fmt(sum(l.map(x => x.byW[id])))}</td><td class="num">${fmt(sum(l.map(x => x.by[id])))}</td>`).join('')}<td class="num">${fmt(sum(l.map(x => (x.st.D || 0) + (x.st.N || 0))))}</td><td class="num">${fmt(sum(l.map(x => x.t)))}</td></tr>` +
        l.map(x => `<tr><td style="padding-left:22px">${esc(x.mn)}</td>${ids.map(id => `<td class="num">${fmt(x.byW[id])}</td><td class="num mut">${fmt(x.by[id])}</td>`).join('')}<td class="num"><b>${fmt((x.st.D || 0) + (x.st.N || 0))}</b></td><td class="num">${fmt(x.t)}</td></tr>`).join('');
    }
    h += `<tr class="tot"><td>Total</td>${ids.map(id => `<td class="num">${fmt(sum(list.map(x => x.byW[id])))}</td><td class="num">${fmt(sum(list.map(x => x.by[id])))}</td>`).join('')}<td class="num">${fmt(st('D') + st('N'))}</td><td class="num">${fmt(sum(list.map(x => x.t)))}</td></tr></tbody></table></div>`;
  }
  $('#kBody').innerHTML = h;
  let kto; $('#kq').oninput = e => { clearTimeout(kto); kto = setTimeout(() => { KF.q = e.target.value; render(); }, 450); };
  if (KF.q) { const i = $('#kq'); i.focus(); i.setSelectionRange(i.value.length, i.value.length); }
  $('#kCsv').onclick = () => csv(`Machinery ${a} ${b}`, ['Class', 'Machine'].concat(MST.map(m => m[1]), ids.map(id => (names[id] || id) + ' all'), ['Total']), list.map(x => [x.cl, x.mn].concat(MST.map(m => per(x.st[m[0]] || 0)), ids.map(id => per(x.by[id] || 0)), [per(x.t)])));
  const pb = $('#kPer');
  if (pb) pb.onclick = e => { const x = e.target.closest('button'); if (x) { KF.per = x.dataset.k; render(); } };
  if ($('#kChart')) {
    const cd = isRange ? Promise.resolve(data) : apiRows('mcday', { a: D.add(b, -29), b }).then(r => r.filter(x => !c.ids || c.ids.includes(x.c)));
    cd.then(rs => {
      const dd = [...new Set(rs.map(r => r.d))].sort();
      const cols = { D: '#2bb3a3', N: '#4f9fe8', I: '#e0b13c', R: '#e0607e' };
      stackBars($('#kChart'), { cats: dd, h: 280, labels: true, series: MST.map(([k, n]) => ({ name: n, color: cols[k], vals: dd.map(x => sum(rs.filter(r => r.d === x && r.st === k).map(r => r.n))) })) });
    });
  }
});

/* ======================================================================== COMPARE TWO DAYS */
const XF = { leaf: true };
page('cmp', 'Compare two days', '🔎', 'Analysis', async (v) => {
  let sb, sa;
  if (S.range && S.a !== S.b) { sa = snapFor(S.a); sb = snapFor(S.b); } else { sb = snapFor(asOf()); sa = prevSnap(sb); }
  const c = ctrNow();
  if (!sa || !sb || sa.sid === sb.sid) { v.innerHTML = `<div class="empty">Pick two different days with the date picker (switch on <b>Date Range</b>): From = first day, To = second day.</div>`; return; }
  $('#pgSub').innerHTML = `From <b class="jd">${jstr(sa.d)}</b> (${D.en(sa.d)}) to <b class="jd">${jstr(sb.d)}</b> (${D.en(sb.d)}) · ${esc(c.name)}`;
  v.innerHTML = `<div class="bar"><button class="btn pri" id="xPick">📅 Pick the two days ...</button><label><input type="checkbox" id="xLeaf" ${XF.leaf ? 'checked' : ''}> lowest level only</label>
    <input id="xq" title="${esc(SEARCH_HELP)}" placeholder="Smart search: ID, activity, unit, 'new delay' ..." style="width:260px"><span class="mut small">right-click a row for more</span><span class="sp"></span><span id="xInfo" class="mut"></span><button class="btn" id="xCsv">⇩ Excel (CSV)</button></div>
    <div class="legend" style="margin-bottom:8px"><span><i style="background:var(--bad)"></i>new delay (was on plan on the first day)</span><span><i style="background:var(--warn)"></i>went back</span></div><div class="tw" id="xT">${loading()}</div>`;
  $('#xPick').onclick = () => openPicker({ range: true });
  $('#xLeaf').onchange = e => { XF.leaf = e.target.checked; render(); };
  let r, nodes, nodesA;
  try { [r, nodes, nodesA] = await Promise.all([apiRows('compare', { a: sa.sid, b: sb.sid, leaf: XF.leaf ? 1 : 0 }), overallPMS(sb.sid), overallPMS(sa.sid)]); } catch (e) { $('#xT').innerHTML = errBox(e); return; }
  const eff = new Map(nodes.map(n => [n.id, n.eff]));
  // plan of a row = the plan of the P6-level row it belongs to (rows under it show 0 in the sheet)
  const pB = new Map(nodes.map(n => [n.id, n.ePc])), pA = new Map(nodesA.map(n => [n.id, n.ePc]));
  const bpl = new Set(nodes.filter(n => n.belowPlan).map(n => n.id));
  for (const x of r) {
    x.np = bpl.has(x.id);   // under the P6-level row: no plan of its own (shown as ·)
    if (isNum(pB.get(x.id))) x.p1 = pB.get(x.id);
    if (isNum(pA.get(x.id))) x.p0 = pA.get(x.id); x.delta = x.a1 - x.a0; x.var = isNum(x.p1) ? x.a1 - x.p1 : null; x.wd = x.delta * (x.wf || 0); x.nd = isNum(x.p1) && x.a1 - x.p1 < -1e-6 && (!isNum(x.p0) || x.a0 - x.p0 >= -1e-6); x.eff = eff.has(x.id) ? eff.get(x.id) : x.c; }
  let list = r.filter(x => (!c.ids || c.ids.includes(x.eff)) && (!S.unit || String(x.u) === S.unit)).sort((p, q) => Math.abs(q.wd) - Math.abs(p.wd));
  const draw = (w = '') => {
    const f = list.filter(x => smartMatch(`${x.id} ${x.nm} unit ${x.u} ${x.di} ${x.nd ? 'new delay' : ''} ${x.delta < 0 ? 'went back' : ''}`, w));
    const up = f.filter(x => x.delta > 0).length, dn = f.filter(x => x.delta < 0).length, nd = f.filter(x => x.nd).length;
    $('#xInfo').innerHTML = `${f.length} changed · <span class="up">${up} forward</span> · <span class="warn">${dn} back</span> · <span class="down">${nd} new delays</span> · weighted ${spct(sum(f.map(x => x.wd)), 3)} of the project`;
    $('#xT').innerHTML = `<table class="t"><thead><tr><th>Activity ID</th><th>Activity</th><th>Unit</th><th>Discipline</th><th class="c">LVL</th><th class="r">Actual <span class="jd">${jstr(sa.d)}</span></th><th class="r">Actual <span class="jd">${jstr(sb.d)}</span></th><th class="r">Change</th><th class="r">Plan</th><th class="r">Variance</th><th class="r">Weighted change</th><th>Note</th></tr></thead><tbody>` +
      f.slice(0, 4000).map(x => `<tr data-id="${esc(x.id)}" style="cursor:context-menu;${x.nd ? 'color:var(--bad)' : x.delta < 0 ? 'color:var(--warn)' : ''}"><td>${esc(x.id)}</td><td class="wrap">${esc(x.nm)}</td><td>${esc(x.u)}</td><td>${esc(x.di)}</td><td class="c">${x.lvl}</td><td class="num">${pct(x.a0, 1)}</td><td class="num">${pct(x.a1, 1)}</td>
        <td class="num"><b class="${cls(x.delta)}">${spct(x.delta, 1)}</b></td><td class="num">${x.np ? NP : pct(x.p1, 1)}</td><td class="num ${x.np ? '' : cls(x.var)}">${x.np ? NP : spct(x.var, 1)}</td><td class="num">${spct(x.wd, 4)}</td><td>${x.nd ? 'new delay' : x.delta < 0 ? 'went back' : ''}</td></tr>`).join('') +
      (f.length ? '' : '<tr><td colspan="12" class="empty">no changes between these two days</td></tr>') + '</tbody></table>';
    $('#xCsv').onclick = () => csv(`Compare ${sa.d} ${sb.d}`, ['Activity ID', 'Activity', 'Unit', 'Discipline', 'LVL', 'Actual from', 'Actual to', 'Change', 'Plan', 'Variance', 'Weighted change', 'Note'], f.map(x => [x.id, x.nm, x.u, x.di, x.lvl, x.a0, x.a1, x.delta, x.p1, x.var, x.wd, x.nd ? 'new delay' : x.delta < 0 ? 'went back' : '']));
  };
  $('#xT').oncontextmenu = e => { const tr = e.target.closest('tr[data-id]'); if (!tr) return; const n = nodes.find(y => y.id === tr.dataset.id); activityMenu(e, tr.dataset.id, { node: n, sa, sb, notPms: true }); };
  $('#xT').ondblclick = e => { const tr = e.target.closest('tr[data-id]'); if (tr) showEffect(tr.dataset.id, sa, sb); };
  $('#xq').oninput = e => draw(e.target.value);
  draw();
});

/* ======================================================================== MOM */
const OF = { tab: 'reg', kind: 'All', party: 'All', q: '', inside: false, state: 'open', useDates: true, sel: null };
page('mom', 'MOM & Letters', '📑', 'Documents', async (v) => {
  const useD = OF.useDates == null ? S.range : OF.useDates;
  const a = useD ? (S.range ? S.a : null) : null, b = useD ? asOf() : null;
  if (OF.tab === 'reg') {
    v.innerHTML = '<div class="tabs" id="oTabs"></div><div id="rWrap"></div>';
    tabs($('#oTabs'), [['reg', '📊 Register (table)'], ['docs', '📄 Documents'], ['act', '✅ Action tracker']], OF.tab, k => { OF.tab = k; render(); });
    $('#pgSub').textContent = 'One row per MOM / letter: status, actions, attachments, search inside the files (read only here)';
    return momRegister($('#rWrap'));
  }
  v.innerHTML = `<div class="tabs" id="oTabs"></div><div class="bar"><select id="oParty"><option>All</option></select>
    ${OF.tab === 'docs' ? `<span class="seg" id="oKind">${['All', 'MOM', 'Letter', 'Template'].map(k => `<button data-k="${k}" class="${OF.kind === k ? 'on' : ''}">${k === 'Letter' ? 'Letters' : k === 'Template' ? 'Blank formats' : k}</button>`).join('')}</span>`
      : `<span class="seg" id="oState">${[['open', 'Open'], ['overdue', 'Overdue'], ['done', 'Done'], ['all', 'All']].map(([k, l]) => `<button data-k="${k}" class="${OF.state === k ? 'on' : ''}">${l}</button>`).join('')}</span>`}
    <input id="oq" placeholder="Words ..." value="${esc(OF.q)}" style="width:200px">${OF.tab === 'docs' ? `<label><input type="checkbox" id="oIn" ${OF.inside ? 'checked' : ''}> search inside the text</label>` : ''}
    <label><input type="checkbox" id="oD" ${useD ? 'checked' : ''}> only the picked dates ${useD ? `<span class="jd mut">(${a ? jstr(a) + ' → ' : 'up to '}${jstr(b)})</span>` : ''}</label><span class="sp"></span><span id="oN" class="mut"></span></div><div id="oBody">${loading()}</div>`;
  tabs($('#oTabs'), [['reg', '📊 Register (table)'], ['docs', '📄 Documents'], ['act', '✅ Action tracker']], OF.tab, k => { OF.tab = k; render(); });
  $('#pgSub').textContent = OF.tab === 'docs' ? 'Minutes of meeting, letters and blank formats (3-MOM & Letter)' : 'The action table of every MOM (read only)';
  apiRows(OF.tab === 'docs' ? 'momparties' : 'momactparties').then(p => { $('#oParty').innerHTML = '<option>All</option>' + p.map(x => `<option ${OF.party === x.p ? 'selected' : ''}>${esc(x.p)}</option>`).join(''); });
  $('#oParty').onchange = e => { OF.party = e.target.value; render(); };
  const k = $('#oKind'); if (k) k.onclick = e => { const x = e.target.closest('button'); if (x) { OF.kind = x.dataset.k; render(); } };
  const s2 = $('#oState'); if (s2) s2.onclick = e => { const x = e.target.closest('button'); if (x) { OF.state = x.dataset.k; render(); } };
  $('#oq').onchange = e => { OF.q = e.target.value; render(); };
  if ($('#oIn')) $('#oIn').onchange = e => { OF.inside = e.target.checked; render(); };
  $('#oD').onchange = e => { OF.useDates = e.target.checked; render(); };
  const prm = { party: OF.party, q: OF.q, a: a || '', b: b || '' };
  if (OF.tab === 'docs') {
    let list;
    try { list = await apiRows('momdocs', Object.assign({ kind: OF.kind, inside: OF.inside ? 1 : 0 }, prm)); } catch (e) { $('#oBody').innerHTML = errBox(e); return; }
    $('#oN').textContent = `${list.length.toLocaleString()} documents`;
    $('#oBody').innerHTML = `<div class="split"><div class="tw" id="oList"><table class="t"><thead><tr><th>Date</th><th>Persian</th><th>No.</th><th>Party</th><th>Type</th><th>Title</th><th class="r">Actions</th></tr></thead><tbody>
      ${list.map(x => `<tr data-id="${x.id}" class="${OF.sel === x.id ? 'sel' : ''}" style="cursor:pointer"><td>${esc(x.d || '')}</td><td class="jd">${x.d ? jstr(x.d) : ''}</td><td>${esc(x.no || '')}</td><td>${esc(x.party || '')}</td><td><span class="pill ${x.cat === 'MOM' ? 'b' : x.cat === 'Letter' ? 'g' : ''}">${esc(x.cat)}</span> <span class="mut small">${esc((x.ext || '').replace('.', ''))}</span></td><td class="wrap" style="unicode-bidi:plaintext;min-width:200px">${esc(x.ti || x.nm)}</td><td class="num">${x.acts || ''}</td></tr>`).join('')}
      ${list.length ? '' : '<tr><td colspan="7" class="empty">nothing found</td></tr>'}</tbody></table></div><div class="card docview" id="oDoc"><div class="empty">Click a document to read it here.</div></div></div>`;
    $('#oList').onclick = e => { const tr = e.target.closest('tr[data-id]'); if (!tr) return; $$('tr.sel', $('#oList')).forEach(x => x.classList.remove('sel')); tr.classList.add('sel'); OF.sel = +tr.dataset.id; showDoc(OF.sel); };
    if (OF.sel && list.some(x => x.id === OF.sel)) showDoc(OF.sel);
  } else {
    let list;
    try { list = await apiRows('momactions', Object.assign({ state: OF.state }, prm)); } catch (e) { $('#oBody').innerHTML = errBox(e); return; }
    const today = D.today();
    const late = list.filter(x => x.st === 'open' && x.due && x.due < today).length;
    $('#oN').innerHTML = `${list.length} actions${late ? ` · <span class="down">${late} overdue</span>` : ''}`;
    $('#oBody').innerHTML = `<div class="tw"><table class="t"><thead><tr><th>Due</th><th>Persian due</th><th>Status</th><th>Responsible</th><th>Action</th><th>Section</th><th>Meeting</th><th>No.</th><th>Party</th><th>Note</th></tr></thead><tbody>
      ${list.map(x => { const lt = x.st === 'open' && x.due && x.due < today; return `<tr data-id="${x.id}" style="cursor:pointer;${lt ? 'color:var(--bad)' : x.st === 'done' ? 'color:var(--mut)' : ''}"><td>${esc(x.due || x.dt || x.kd || '')}</td><td class="jd">${x.due ? jstr(x.due) : ''}</td>
        <td><span class="pill ${x.st === 'done' ? 'g' : lt ? 'r' : x.st === 'open' ? 'y' : ''}">${esc(x.st)}</span></td><td class="rtl" style="text-align:left">${esc(x.resp || '')}</td><td class="wrap rtl" style="text-align:right;min-width:380px">${esc((x.ds || '').replace(/\s+/g, ' '))}</td>
        <td>${esc(x.sec || '')}</td><td class="jd">${x.md ? jstr(x.md) : ''}</td><td>${esc(x.no || x.nm || '')}</td><td>${esc(x.party || '')}</td><td>${esc(x.note || '')}</td></tr>`; }).join('')}
      ${list.length ? '' : '<tr><td colspan="10" class="empty">no actions</td></tr>'}</tbody></table></div>`;
    $('#oBody').onclick = e => { const tr = e.target.closest('tr[data-id]'); if (!tr) return; const m = modal(`<div class="dlg" style="width:900px"><div class="docview" id="oDoc" style="max-height:75vh"></div><div class="btns"><button class="btn" onclick="closeModal()">Close</button></div></div>`); showDoc(+tr.dataset.id); };
  }
});
async function showDoc(id, grp) {
  const el = $('#oDoc');
  if (!el) return;
  el.innerHTML = loading('Reading the document ...');
  try {
    const t = await api('momdoc', { id });
    const f = rows(t.sets[0])[0], tx = rows(t.sets[1]), ac = rows(t.sets[2]);
    if (!f) { el.innerHTML = '<div class="empty">not found</div>'; return; }
    const hl = grp ? MR.hl : [];
    const att = grp ? momAttachments(grp) : [];
    const mine = grp ? grp.ids.map(i => MR.files.get(i)).filter(Boolean) : [];
    el.innerHTML = `<h3>${esc(f.ti || f.nm)} <button class="btn" id="oOpen">Open the file</button></h3>
      <div class="kv"><span>Type</span><b>${esc(f.cat)}${f.sub ? ' · ' + esc(f.sub) : ''}</b><span>Date</span><b>${f.d ? both(f.d) : '–'}</b><span>Number</span><b>${esc(f.no || '–')}</b><span>Party</span><b>${esc(f.party || '–')}</b>
      ${grp && grp.status ? `<span>Status</span><b>${esc(grp.status)}${grp.statusSet ? '' : ' (from the action table)'}${grp.owner ? ' · ' + esc(grp.owner) : ''}${grp.replyDue ? ' · reply due ' + esc(grp.replyDue) : ''}</b>` : ''}
      ${grp && grp.note ? `<span>Note</span><b>${esc(grp.note)}</b>` : ''}<span>File</span><span style="color:var(--fg2);word-break:break-all">${esc(f.path)}</span></div>
      ${mine.length > 1 ? `<div class="bar small">Files of this document: ${mine.map(m => `<button class="btn sm" data-open="${m.id}">${esc((m.ext || '').replace('.', '').toUpperCase())} · ${esc(m.nm.slice(0, 40))}</button>`).join(' ')}</div>` : ''}
      ${att.length ? `<div style="font-weight:700;margin:10px 0 4px">📎 Attachments &amp; linked (${att.length})</div><table class="t" style="margin-bottom:12px"><tbody>${att.map(x => `<tr><td class="small">${esc(x.how)}</td><td class="jd">${x.d ? jstr(x.d) : ''}</td><td class="wrap" style="unicode-bidi:plaintext">${esc(x.nm)}</td><td><button class="btn sm" data-open="${x.id}">Open</button></td></tr>`).join('')}</tbody></table>` : ''}
      ${ac.length ? `<div style="font-weight:700;margin:10px 0 4px">Actions (${ac.length})</div><table class="t" style="margin-bottom:12px"><tbody>${ac.map(x => `<tr><td class="jd">${x.due ? jstr(x.due) : esc(x.dt || '')}</td><td><span class="pill ${x.st === 'done' ? 'g' : 'y'}">${esc(x.st)}</span></td><td class="rtl">${hlHtml(x.resp || '', hl)}</td><td class="wrap rtl">${hlHtml(x.ds || '', hl)}</td></tr>`).join('')}</tbody></table>` : ''}
      ${tx.length ? `<div class="tx">${tx.map(p => (p.ptt ? `<b>${esc(p.ptt)}</b>\n` : '') + hlHtml(p.t, hl)).join('\n\n')}</div>` : '<div class="empty">The text of this file is not in the database. Use “Open the file” (needs access to the PPC share).</div>'}`;
    const open = (i, nm) => api('openfile', { id: i }, { nocache: true }).then(() => toast('Opening ' + esc(nm) + ' ...')).catch(e => toast('⚠ ' + esc(e.message), 7000));
    $('#oOpen').onclick = () => open(id, f.nm);
    $$('[data-open]', el).forEach(b => b.onclick = () => open(+b.dataset.open, b.textContent));
    const first = $('mark', el);
    if (first) first.scrollIntoView({ block: 'center' });
  } catch (e) { el.innerHTML = errBox(e); }
}
