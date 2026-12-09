'use strict';
/* PMS MANAGER: Reports page. Pick sections, take the period from the date button at the top, save as PDF (print) or Excel.
   Uses the same API calls as the Dashboard; the language follows the app's EN / FA switch. */

Object.assign(FA, {
  'Reports': 'گزارش‌ها', 'Report': 'گزارش', 'Sections': 'بخش‌ها', 'Progress & S-curve': 'پیشرفت و منحنی S', 'Daily activities': 'فعالیت‌های روزانه',
  'Manpower & machinery': 'نیروی انسانی و ماشین‌آلات', 'PMS item list': 'فهرست آیتم‌های PMS', 'PMS levels up to': 'سطوح PMS تا',
  'Make report': 'ساخت گزارش', '⇩ PDF': '⇩ PDF', '⇩ Excel': '⇩ اکسل', 'Period': 'دوره', 'Generated': 'تاریخ تهیه',
  'Choose the period with the date button at the top (a single day or a range).': 'دوره را با دکمه تاریخ بالای صفحه انتخاب کنید (یک روز یا بازه).',
  'No daily reports loaded yet. Import a daily PMS file with the Importer first.': 'هنوز هیچ گزارش روزانه‌ای بارگذاری نشده است. ابتدا یک فایل PMS روزانه را با Importer وارد کنید.',
  'Actual progress': 'پیشرفت واقعی', 'Planned progress': 'پیشرفت برنامه‌ای', 'Variance': 'انحراف', 'SPI': 'SPI', 'Gained in period': 'پیشرفت در دوره',
  'By unit': 'بر اساس یونیت', 'By discipline': 'بر اساس دیسیپلین', 'Weight': 'وزن', 'Actual': 'واقعی', 'Plan': 'برنامه', 'Remaining': 'باقیمانده',
  'Discipline': 'دیسیپلین', 'Activity': 'فعالیت', 'Level': 'سطح', 'Date': 'تاریخ', 'Persian date': 'تاریخ شمسی', 'Category': 'دسته', 'Job': 'کار',
  'UoM': 'واحد', 'Quantity': 'مقدار', 'Total in period': 'جمع در دوره', 'To date': 'تا امروز', 'Quantities': 'مقادیر', 'Activities of the day': 'فعالیت‌های روز',
  'Present': 'حاضر', 'Direct': 'مستقیم', 'Indirect': 'غیرمستقیم', 'Machines working': 'ماشین‌آلات فعال', 'Machines on site': 'ماشین‌آلات در کارگاه',
  'nothing in this period': 'در این دوره چیزی ثبت نشده', 'Item': 'مورد', 'Value': 'مقدار',
});

const RPF = { sec: { prog: true, act: true, mm: true, pms: false }, lvl: 3 };
const RSEC = [['prog', 'Progress & S-curve'], ['act', 'Daily activities'], ['mm', 'Manpower & machinery'], ['pms', 'PMS item list']];

(() => {      // printing: only the report, light colours, nothing cut off
  const st = document.createElement('style');
  st.textContent = `@media print {
    #side, #top, #toast, .no-print { display: none !important; }
    html, body, #main, #view { height: auto !important; overflow: visible !important; display: block !important; background: #fff !important; }
    #view { padding: 0 !important; } .card { break-inside: avoid; box-shadow: none !important; } .rp-sec { break-before: page; } .rp-sec.first { break-before: auto; }
    @page { size: A4 landscape; margin: 12mm; } }
  .rp-head { display: flex; align-items: center; gap: 14px; margin-bottom: 12px; } .rp-head img { height: 46px; }
  .rp-kv { display: grid; grid-template-columns: repeat(5, minmax(0, 1fr)); gap: 10px; } .rp-kv div { border: 1px solid var(--line); border-radius: 10px; padding: 8px 10px; }
  .rp-kv b { display: block; font-size: 18px; } table.rp { width: 100%; border-collapse: collapse; font-size: 12px; }
  table.rp th, table.rp td { border-bottom: 1px solid var(--line); padding: 4px 6px; text-align: start; } table.rp td.n { text-align: right; direction: ltr; white-space: nowrap; }`;
  document.head.appendChild(st);
})();

page('rep', 'Reports', '📑', 'Reports', async (v) => {
  if (!S.days.length) { v.innerHTML = `<div class="empty">${tr('No daily reports loaded yet. Import a daily PMS file with the Importer first.')}</div>`; return; }
  const b = asOf(), a = S.range ? S.a : b;
  $('#pgSub').innerHTML = `${tr('Period')}: <b class="jd">${jstr(a)}</b>${a !== b ? ` – <b class="jd">${jstr(b)}</b>` : ''} (${D.en(a)}${a !== b ? ' – ' + D.en(b) : ''})`;
  v.innerHTML = `<div class="card no-print"><div class="bar" style="flex-wrap:wrap;gap:12px">
      <b>${tr('Sections')}:</b>${RSEC.map(([k, t]) => `<label><input type="checkbox" data-k="${k}" ${RPF.sec[k] ? 'checked' : ''}> ${tr(t)}</label>`).join('')}
      <label>${tr('PMS levels up to')} <select id="rpLvl">${[1, 2, 3, 4, 5, 6, 7].map(n => `<option ${RPF.lvl === n ? 'selected' : ''}>${n}</option>`).join('')}</select></label>
      <span class="sp"></span><button class="btn" id="rpPdf">${tr('⇩ PDF')}</button><button class="btn" id="rpXl">${tr('⇩ Excel')}</button></div>
      <div class="small mut" style="margin-top:6px">${tr('Choose the period with the date button at the top (a single day or a range).')}</div></div>
    <div id="rpOut" class="mt">${loading()}</div>`;
  $$('input[data-k]', v).forEach(x => x.onchange = () => { RPF.sec[x.dataset.k] = x.checked; render(); });
  $('#rpLvl').onchange = e => { RPF.lvl = +e.target.value; render(); };

  const R = await buildReport(a, b);
  const out = $('#rpOut'); if (!out) return;
  const logo = ($('.brand img') || {}).src || '';
  out.innerHTML = `<div class="rp-head">${logo ? `<img src="${esc(logo)}" alt="">` : ''}<div><h2 style="margin:0">${tr('Report')} · Soleh Iran</h2>
      <div class="mut">${tr('Period')}: ${both(a)}${a !== b ? ' — ' + both(b) : ''} · ${tr('Generated')}: ${both(D.today())}</div></div></div>` +
    R.html.map((h, i) => `<div class="rp-sec${i ? '' : ' first'}">${h}</div>`).join('');
  for (const f of R.after) f();
  $('#rpPdf').onclick = () => {      // the print dialog's "Save as PDF" / "Microsoft Print to PDF" makes the file
    const t = S.theme; S.theme = 'light'; applyTheme();
    window.addEventListener('afterprint', () => { S.theme = t; applyTheme(); }, { once: true });
    if (window.track) track('action', 'report', 'PDF ' + a + ' ' + b);
    window.print();
  };
  $('#rpXl').onclick = () => { if (window.track) track('action', 'report', 'Excel ' + a + ' ' + b); xlsxDownload(`Soleh Iran report ${a}${a !== b ? ' to ' + b : ''}`, R.sheets); };
});

/* the selected sections as HTML (+ chart drawers run after insertion) and as Excel sheets [name, head, rows] */
async function buildReport(a, b) {
  const html = [], sheets = [], after = [];
  const T = s => tr(s), P = v => isNum(v) ? +(v * 100).toFixed(3) : '';      // Excel: percentages as numbers (0-100)
  const tbl = (head, rowsH, numCols = []) => rowsH.length ? `<table class="rp"><thead><tr>${head.map((h, i) => `<th${numCols.includes(i) ? ' style="text-align:right"' : ''}>${esc(T(h))}</th>`).join('')}</tr></thead>
    <tbody>${rowsH.map(r => `<tr>${r.map((c, i) => `<td${numCols.includes(i) ? ' class="n"' : ''}>${c}</td>`).join('')}</tr>`).join('')}</tbody></table>` : `<div class="empty">${T('nothing in this period')}</div>`;
  const xHead = h => h.map(T);
  const inP = S.days.filter(x => x.d >= a && x.d <= b);
  const sEnd = snapFor(b), before = S.days.filter(x => x.d < a).pop();
  const needNodes = RPF.sec.prog || RPF.sec.pms;
  const [nEnd, nStart] = needNodes ? await Promise.all([overallPMS(sEnd.sid), before ? overallPMS(before.sid) : null]) : [];
  const startBy = new Map((nStart || []).map(n => [n.id, n]));

  if (RPF.sec.prog) {
    const r = nEnd.find(n => !n.depth) || {}, r0 = nStart ? nStart.find(n => !n.depth) || {} : { ac: 0 };
    const gain = isNum(r.ac) ? r.ac - (r0.ac || 0) : null, spi = r.pc ? r.ac / r.pc : null;
    const grp = (fn, lab) => {
      const g1 = groupBy(nEnd, fn).sort((x, y) => y.w - x.w), g0 = new Map(nStart ? groupBy(nStart, fn).map(x => [x.k, x]) : []);
      return g1.map(x => ({ k: x.k, w: x.w, act: x.act, plan: x.plan, gain: x.act - ((g0.get(x.k) || {}).act || 0) }));
    };
    const units = grp(n => n.u ? `Unit ${n.u}${n.un ? ' · ' + n.un : ''}` : null), discs = grp(n => n.di);
    const gH = ['Weight', 'Actual', 'Plan', 'Variance', 'Gained in period'];
    const gRow = x => [esc(x.k), pct(x.w, 1), pct(x.act, 2), pct(x.plan, 2), spct(x.act - x.plan, 2), spct(x.gain, 2)];
    html.push(`<div class="card"><h3>${T('Progress & S-curve')}</h3>
      <div class="rp-kv"><div>${T('Actual progress')}<b>${pct(r.ac)}</b></div><div>${T('Planned progress')}<b>${pct(r.pc)}</b></div>
      <div>${T('Variance')}<b class="${cls(r.ac - r.pc)}">${spct(r.ac - r.pc)}</b></div><div>${T('SPI')}<b>${isNum(spi) ? spi.toFixed(3) : '–'}</b></div><div>${T('Gained in period')}<b>${spct(gain)}</b></div></div>
      <div id="rpCurve" class="mt" style="min-height:320px"></div></div>
      <div class="grid g2 mt"><div class="card"><h3>${T('By unit')}</h3>${tbl(['Unit'].concat(gH), units.map(gRow), [1, 2, 3, 4, 5])}</div>
      <div class="card"><h3>${T('By discipline')}</h3>${tbl(['Discipline'].concat(gH), discs.map(gRow), [1, 2, 3, 4, 5])}</div></div>`);
    const cv = await curveFor('all').catch(() => null);
    if (cv) after.push(() => scurve($('#rpCurve'), { base: cv.base, plan: cv.plan, act: cv.act.filter(x => x[0] <= b), dataDate: b, h: 320 }));
    sheets.push([T('Progress'), xHead(['Item', 'Value']), [[T('Actual progress'), P(r.ac)], [T('Planned progress'), P(r.pc)], [T('Variance'), P(r.ac - r.pc)], [T('SPI'), isNum(spi) ? +spi.toFixed(4) : ''], [T('Gained in period'), P(gain)]]]);
    const gX = x => [x.k, P(x.w), P(x.act), P(x.plan), P(x.act - x.plan), P(x.gain)];
    sheets.push([T('By unit'), xHead(['Unit'].concat(gH)).map((h, i) => i ? h + ' %' : h), units.map(gX)]);
    sheets.push([T('By discipline'), xHead(['Discipline'].concat(gH)).map((h, i) => i ? h + ' %' : h), discs.map(gX)]);
    if (cv) { const pm = new Map(cv.plan), am = new Map(cv.act); sheets.push([T('S-curve'), xHead(['Date', 'Persian date', 'Plan', 'Actual']).map((h, i) => i > 1 ? h + ' %' : h), [...new Set([...pm.keys(), ...am.keys()])].sort().map(d => [d, jstr(d), P(pm.get(d)), P(am.get(d))])]); }
  }

  if (RPF.sec.act) {
    // shortcut: one request pair per day in the period; fine for weeks / months, slow for a year or more
    const per = await Promise.all(inP.map(s => Promise.all([apiRows('cdaily', { sid: s.sid }), apiRows('narr', { sid: s.sid })]).then(([cd, n]) => ({ d: s.d, cd: cd.filter(x => x.ty === 'Actual QTY' && x.tv), n }))));
    const tot = new Map();
    for (const p of per) for (const x of p.cd) { const k = [x.ct, x.jp, x.uom || ''].join('|'); const t = tot.get(k) || { ct: x.ct, jp: x.jp, uom: x.uom || '', q: 0, td: null }; t.q += x.tv || 0; t.td = x.td; tot.set(k, t); }
    const tl = [...tot.values()].sort((x, y) => (x.ct || '').localeCompare(y.ct || '') || (x.jp || '').localeCompare(y.jp || ''));
    html.push(`<div class="card"><h3>${T('Daily activities')} · ${T('Quantities')}</h3>${tbl(['Category', 'Job', 'UoM', 'Total in period', 'To date'], tl.map(t => [esc(t.ct || ''), esc(t.jp || ''), esc(t.uom), qnum(t.q), qnum(t.td)]), [3, 4])}</div>` +
      per.filter(p => p.cd.length || p.n.length).map(p => `<div class="card mt"><h3>${both(p.d)}</h3>
        ${p.n.length ? `<div class="small" style="margin-bottom:6px"><b>${T('Activities of the day')}:</b><ol style="margin:4px 0">${p.n.map(x => `<li>${esc(x.t)}${x.u ? ` <span class="pill">U${esc(x.u)}</span>` : ''}</li>`).join('')}</ol></div>` : ''}
        ${p.cd.length ? tbl(['Category', 'Job', 'UoM', 'Quantity'], p.cd.map(x => [esc(x.ct || ''), esc(x.jp || ''), esc(x.uom || ''), qnum(x.tv)]), [3]) : ''}</div>`).join(''));
    sheets.push([T('Quantities total'), xHead(['Category', 'Job', 'UoM', 'Total in period', 'To date']), tl.map(t => [t.ct, t.jp, t.uom, t.q, t.td])]);
    sheets.push([T('Quantities by day'), xHead(['Date', 'Persian date', 'Category', 'Job', 'UoM', 'Quantity']), per.flatMap(p => p.cd.map(x => [p.d, jstr(p.d), x.ct, x.jp, x.uom || '', x.tv]))]);
    sheets.push([T('Activities of the day'), xHead(['Date', 'Persian date', 'Unit', 'Activity']), per.flatMap(p => p.n.map(x => [p.d, jstr(p.d), x.u || '', x.t]))]);
  }

  if (RPF.sec.mm) {
    const [mp, mc] = await Promise.all([apiRows('mpday', { a, b }), apiRows('mcday', { a, b })]);
    const days = [...new Set(mp.map(r => r.d).concat(mc.map(r => r.d)))].sort();
    const row = d => { const m = mp.filter(r => r.d === d && mpPresent(r)), k = mc.filter(r => r.d === d);
      return { d, pres: sum(m.map(r => r.n)), dir: sum(m.filter(r => r.di === 'Direct').map(r => r.n)), work: sum(k.filter(r => r.st === 'D' || r.st === 'N').map(r => r.n)), all: sum(k.map(r => r.n)) }; };
    const L = days.map(row);
    html.push(`<div class="card"><h3>${T('Manpower & machinery')}</h3><div class="grid g2"><div id="rpMp"></div><div id="rpMc"></div></div>
      ${tbl(['Date', 'Persian date', 'Present', 'Direct', 'Indirect', 'Machines working', 'Machines on site'], L.map(x => [D.en(x.d), jstr(x.d), num(x.pres), num(x.dir), num(x.pres - x.dir), num(x.work), num(x.all)]), [2, 3, 4, 5, 6])}</div>`);
    after.push(() => {
      stackBars($('#rpMp'), { cats: days, h: 200, labels: true, series: [{ name: T('Direct'), color: '#2bb3a3', vals: L.map(x => x.dir) }, { name: T('Indirect'), color: '#4f9fe8', vals: L.map(x => x.pres - x.dir) }] });
      stackBars($('#rpMc'), { cats: days, h: 200, labels: true, series: [{ name: T('Machines working'), color: '#2bb3a3', vals: L.map(x => x.work) }, { name: T('Machines on site'), color: '#e0b13c', vals: L.map(x => x.all - x.work) }] });
    });
    sheets.push([T('Manpower & machinery'), xHead(['Date', 'Persian date', 'Present', 'Direct', 'Indirect', 'Machines working', 'Machines on site']), L.map(x => [x.d, jstr(x.d), x.pres, x.dir, x.pres - x.dir, x.work, x.all])]);
  }

  if (RPF.sec.pms) {
    const list = nEnd.filter(n => (n.lvl || n.depth + 1) <= RPF.lvl);
    const g = n => { const s0 = startBy.get(n.id); return isNum(n.eAc) ? n.eAc - (s0 && isNum(s0.eAc) ? s0.eAc : 0) : null; };
    const H = ['Level', 'Activity', 'Unit', 'Discipline', 'Weight', 'Actual', 'Plan', 'Variance', 'Gained in period', 'Remaining'];
    html.push(`<div class="card"><h3>${T('PMS item list')} · ${T('PMS levels up to')} ${RPF.lvl}</h3>${tbl(H, list.map(n => [n.lvl || n.depth + 1,
      `<span style="padding-inline-start:${n.depth * 12}px">${esc(n.nm || n.id)}</span>`, esc(n.u || ''), esc(n.di || ''), pct(n.gw, 3), pct(n.eAc, 2), n.belowPlan ? '·' : pct(n.ePc, 2),
      n.belowPlan ? '·' : spct(n.eAc - n.ePc, 2), spct(g(n), 2), pct(isNum(n.eAc) ? 1 - n.eAc : null, 2)]), [4, 5, 6, 7, 8, 9])}</div>`);
    sheets.push([T('PMS item list'), xHead(H).map((h, i) => i > 3 ? h + ' %' : h), list.map(n => [n.lvl || n.depth + 1, '  '.repeat(n.depth) + (n.nm || n.id), n.u || '', n.di || '',
      P(n.gw), P(n.eAc), n.belowPlan ? '' : P(n.ePc), n.belowPlan ? '' : P(n.eAc - n.ePc), P(g(n)), P(isNum(n.eAc) ? 1 - n.eAc : null)])]);
  }
  if (!html.length) html.push(`<div class="empty">${T('Sections')}: –</div>`);
  return { html, sheets, after };
}
