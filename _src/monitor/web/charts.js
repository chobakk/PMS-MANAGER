'use strict';
/* charts drawn as SVG: S-curve (Shamsi months, monthly plan bars with labels + cumulative lines), lines, stacked bars, donut, sparkline */

const css = v => getComputedStyle(document.documentElement).getPropertyValue(v).trim();

/* value of a sorted [[date, v]] series at a date (the last value on or before it) */
function valAt(ser, d) {
  let lo = 0, hi = ser.length - 1, r = null;
  while (lo <= hi) { const m = (lo + hi) >> 1; if (ser[m][0] <= d) { r = ser[m][1]; lo = m + 1; } else hi = m - 1; }
  return r;
}
function jMonths(from, to) {
  const out = [];
  let d = from, cur = null;
  while (d <= to) {
    const [y, m] = g2j(d);
    const k = y * 100 + m;
    if (!cur || cur.k !== k) { cur = { k, y, m, a: d, b: d }; out.push(cur); } else cur.b = d;
    d = D.add(d, 1);
  }
  return out;
}

function scurve(el, o) {
  const W = Math.max(el.clientWidth || 800, 420), H = o.h || 360;
  const plan = o.plan || [], act = o.act || [];
  if (!plan.length && !act.length) { el.innerHTML = '<div class="empty">no S-curve data</div>'; return; }
  const from = o.from || (plan[0] || act[0])[0], to = o.to || (plan[plan.length - 1] || act[act.length - 1])[0];
  const dd = o.dataDate || (act.length ? act[act.length - 1][0] : null);
  const ms = jMonths(from, to);
  // what was done before the first month shown (for the whole project: the value of the first daily file)
  const pBefore = valAt(plan, D.add(from, -1)) ?? (plan.length ? plan[0][1] : 0), aBefore = valAt(act, D.add(from, -1)) ?? (act.length ? act[0][1] : 0);
  let pp = pBefore, pa = aBefore;
  for (const m of ms) {
    m.cp = valAt(plan, m.b); m.mp = m.cp != null ? m.cp - pp : null; if (m.cp != null) pp = m.cp;
    // bars from the current baseline: the reported curve steps down at a re-baseline, which gave negative (hidden) months
    const b0 = valAt(o.base || [], D.add(m.a, -1)); if (b0 != null) m.mp = valAt(o.base, m.b) - b0;
    const ae = dd && m.b > dd ? (m.a <= dd ? dd : null) : m.b;
    m.ca = ae ? valAt(act, ae) : null; m.ma = m.ca != null ? m.ca - pa : null; if (m.ca != null) pa = m.ca;
    m.partial = ae && ae !== m.b;
  }
  const L = 46, R = 50, T = 26, B = 84;
  const cw = (W - L - R) / ms.length;
  const maxM = Math.max(0.0001, ...ms.map(m => Math.max(m.mp || 0, o.monthlyActual ? (m.ma || 0) : 0)));
  const yM = v => H - B - (H - T - B) * v / (maxM * 1.28);
  let cmin = 0, cmax = 1;
  if (o.zoom) {
    const vals = ms.flatMap(m => [m.cp, m.ca]).filter(isNum);
    cmin = Math.max(0, Math.min(...vals) - 0.01); cmax = Math.min(1, Math.max(...vals) + 0.01);
    if (cmax - cmin < 0.02) { cmax = Math.min(1, cmin + 0.02); }
  }
  const yC = v => H - B - (H - T - B) * (v - cmin) / (cmax - cmin);
  const cP = css('--plan'), cA = css('--act'), fg = css('--fg');
  let s = `<svg class="ch" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}">`;
  // grid on the cumulative axis
  const step = (cmax - cmin) > 0.5 ? 0.1 : (cmax - cmin) > 0.2 ? 0.05 : (cmax - cmin) > 0.06 ? 0.01 : 0.005;
  for (let v = Math.ceil(cmin / step) * step; v <= cmax + 1e-9; v += step) {
    s += `<line class="gl" x1="${L}" x2="${W - R}" y1="${yC(v)}" y2="${yC(v)}"/><text x="${W - R + 6}" y="${yC(v) + 3}">${(v * 100).toFixed(step < 0.01 ? 1 : 0)}%</text>`;
  }
  const ms2 = maxM * 1.28, st2 = ms2 > 0.1 ? 0.02 : ms2 > 0.04 ? 0.01 : ms2 > 0.02 ? 0.005 : 0.002;
  for (let v = 0; v <= ms2 + 1e-9; v += st2) s += `<text x="${L - 6}" y="${yM(v) + 3}" text-anchor="end">${(v * 100).toFixed(st2 < 0.01 ? 1 : 0)}%</text>`;
  s += `<text x="${L - 6}" y="${T - 10}" text-anchor="end" style="font-size:12px">monthly</text><text x="${W - R + 6}" y="${T - 10}" style="font-size:12px">cumulative</text>`;
  const narrow = cw < 30;
  // where the cumulative lines and the data-date labels sit: a bar label that would touch them is left out (the tooltip has it)
  const ddi = dd ? ms.findIndex(m => dd >= m.a && dd <= m.b) : -1, ddx = ddi >= 0 ? L + (ddi + 1) * cw : -1;
  const busy = (i, top, bot) => {
    const xc = L + i * cw + cw / 2, m = ms[i];
    const hit = y => y >= top - 4 && y <= bot + 4;
    if ([m.cp, m.ca].some(v => isNum(v) && hit(yC(Math.max(cmin, Math.min(cmax, v)))))) return true;
    if (ddi < 0 || xc < ddx - 130 || xc > ddx + 2) return false;
    const e = ms[ddi];
    return (isNum(e.ca) && top < yC(e.ca) - 2 && bot > yC(e.ca) - 24) || (isNum(e.cp) && top < yC(e.cp) + 22 && bot > yC(e.cp) + 2);
  };
  ms.forEach((m, i) => {
    const x = L + i * cw;
    const bw = Math.max(2, cw * (o.monthlyActual ? 0.38 : 0.62));
    const bx = o.monthlyActual ? x + cw / 2 - bw - 1 : x + (cw - bw) / 2;
    if (isNum(m.mp) && m.mp > 0) {
      s += `<rect x="${bx}" y="${yM(m.mp)}" width="${bw}" height="${H - B - yM(m.mp)}" rx="2" fill="${cP}" opacity=".55"/>`;
      const t = `${(m.mp * 100).toFixed(1)}%`, y0 = yM(m.mp) - 4;
      if ((!narrow || cw > 13) && !busy(i, narrow ? y0 - t.length * 6.5 : y0 - 11, y0)) s += narrow
        ? `<text transform="translate(${bx + bw / 2 + 3},${yM(m.mp) - 4}) rotate(-90)" class="halo" style="font-size:11px;fill:${fg}">${t}</text>`
        : `<text x="${bx + bw / 2}" y="${yM(m.mp) - 4}" text-anchor="middle" class="halo" style="font-size:11px;fill:${fg}">${t}</text>`;
    }
    if (o.monthlyActual && isNum(m.ma) && m.ma > 0) {
      s += `<rect x="${x + cw / 2 + 1}" y="${yM(m.ma)}" width="${bw}" height="${H - B - yM(m.ma)}" rx="2" fill="${cA}" opacity=".75"/>`;
      if (!narrow) s += `<text x="${x + cw / 2 + 1 + bw / 2}" y="${yM(m.ma) - 4}" text-anchor="middle" style="font-size:11px;fill:${cA}">${(m.ma * 100).toFixed(1)}%</text>`;
    }
    const lab = `${JM[m.m - 1]} ${String(m.y).slice(2)}`;
    s += `<text transform="translate(${x + cw / 2 + 3},${H - B + 8}) rotate(-90)" text-anchor="end" style="font-family:Vazirmatn;font-size:12px">${lab}</text>`;
  });
  s += `<line class="ax" x1="${L}" x2="${W - R}" y1="${H - B}" y2="${H - B}"/>`;
  const line = (key, col, wdt) => {
    const pts = ms.map((m, i) => isNum(m[key]) ? [L + i * cw + cw / 2, yC(Math.max(cmin, Math.min(cmax, m[key])))] : null).filter(Boolean);
    if (pts.length < 1) return '';
    let r = `<polyline points="${pts.map(p => p.join(',')).join(' ')}" fill="none" stroke="${col}" stroke-width="${wdt}" stroke-linejoin="round"/>`;
    if (pts.length < 70) r += pts.map(p => `<circle cx="${p[0]}" cy="${p[1]}" r="2.6" fill="${col}"/>`).join('');
    return r;
  };
  s += line('cp', cP, 2.4) + line('ca', cA, 3);
  // data date marker
  if (dd && dd >= from && dd <= to) {
    const i = ms.findIndex(m => dd >= m.a && dd <= m.b);
    if (i >= 0) {
      const m = ms[i], x = L + i * cw + cw * ((D.diff(m.a, dd) + 1) / (D.diff(m.a, m.b) + 1));
      s += `<line x1="${x}" x2="${x}" y1="${T}" y2="${H - B}" stroke="${css('--gold')}" stroke-dasharray="4 3"/>`;
      const last = ms[i];
      s += `<text x="${x + 5}" y="${T + 8}" class="halo" style="fill:${css('--gold')};font-weight:600">data date ${jstr(dd)}</text>`;
      if (isNum(last.ca)) s += `<text x="${x - 6}" y="${yC(last.ca) - 8}" text-anchor="end" class="halo" style="font-weight:700;font-size:13.5px;fill:${cA}">actual ${pct(last.ca)}</text>`;
      if (isNum(last.cp)) s += `<text x="${x - 6}" y="${yC(last.cp) + 16}" text-anchor="end" class="halo" style="font-weight:600;font-size:13px;fill:${cP}">plan ${pct(last.cp)}</text>`;
    }
  }
  ms.forEach((m, i) => { s += `<rect data-i="${i}" x="${L + i * cw}" y="${T}" width="${cw}" height="${H - T - B}" fill="transparent"/>`; });
  s += '</svg>';
  el.innerHTML = s + `<div class="legend" style="margin-top:4px"><span><i style="background:${cP};opacity:.55"></i>monthly plan${o.base && o.base.length ? ' (current baseline)' : ''}</span>${o.monthlyActual ? `<span><i style="background:${cA}"></i>monthly actual</span>` : ''}<span><i style="background:${cP};height:3px"></i>cumulative plan</span><span><i style="background:${cA};height:3px"></i>cumulative actual</span></div>`;
  const svg = el.firstElementChild;
  svg.onmousemove = e => {
    const r = e.target.closest('rect[data-i]');
    if (!r) return tip(null);
    const m = ms[+r.dataset.i];
    tip(`<b class="fa">${JM[m.m - 1]} ${m.y}</b> <span class="mut">${jstr(m.a)} → ${jstr(m.b)}</span>
      <div class="row"><span><i class="sw" style="background:${cP}"></i>plan this month</span><b>${pct(m.mp)}</b></div>
      <div class="row"><span><i class="sw" style="background:${cA}"></i>actual this month${m.partial ? ' (so far)' : ''}</span><b>${pct(m.ma)}</b></div>
      <div class="row"><span>cumulative plan</span><b>${pct(m.cp)}</b></div><div class="row"><span>cumulative actual</span><b>${pct(m.ca)}</b></div>
      ${isNum(m.ca) && isNum(m.cp) ? `<div class="row"><span>variance</span><b class="${cls(m.ca - m.cp)}">${spct(m.ca - m.cp)}</b></div>` : ''}`, e);
  };
  svg.onmouseleave = () => tip(null);
}

/* lines over dates: series [{name, color, pts:[[date, v]]}] */
function lineChart(el, o) {
  const W = Math.max(el.clientWidth || 600, 300), H = o.h || 220;
  const all = o.series.flatMap(s => s.pts);
  if (!all.length) { el.innerHTML = '<div class="empty">no data</div>'; return; }
  const xs = all.map(p => p[0]).sort(), d0 = xs[0], d1 = xs[xs.length - 1], span = Math.max(1, D.diff(d0, d1));
  const vals = all.map(p => p[1]).filter(isNum);
  let lo = o.min0 ? 0 : Math.min(...vals), hi = Math.max(...vals);
  if (hi === lo) { hi = lo + (o.pct ? 0.01 : 1); }
  const pad = (hi - lo) * 0.08; if (!o.min0) lo -= pad; hi += pad;
  const L = 52, R = 14, T = 14, B = 30;
  const X = d => L + (W - L - R) * D.diff(d0, d) / span, Y = v => H - B - (H - T - B) * (v - lo) / (hi - lo);
  const f = o.fmt || (o.pct ? (v => pct(v, 1)) : (v => num(v)));
  let s = `<svg class="ch" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}">`;
  for (let i = 0; i <= 4; i++) { const v = lo + (hi - lo) * i / 4; s += `<line class="gl" x1="${L}" x2="${W - R}" y1="${Y(v)}" y2="${Y(v)}"/><text x="${L - 6}" y="${Y(v) + 3}" text-anchor="end">${f(v)}</text>`; }
  const nt = Math.min(8, span + 1);
  for (let i = 0; i < nt; i++) { const d = D.add(d0, Math.round(span * i / Math.max(1, nt - 1))); s += `<text x="${X(d)}" y="${H - 10}" text-anchor="middle" class="jd" style="font-family:Vazirmatn">${jstr(d).slice(span > 300 ? 0 : 5)}</text>`; }
  for (const sr of o.series) {
    const p = sr.pts.filter(q => isNum(q[1]));
    if (!p.length) continue;
    if (sr.area) s += `<polygon points="${X(p[0][0])},${H - B} ${p.map(q => X(q[0]) + ',' + Y(q[1])).join(' ')} ${X(p[p.length - 1][0])},${H - B}" fill="${sr.color}" opacity=".12"/>`;
    s += `<polyline points="${p.map(q => X(q[0]) + ',' + Y(q[1])).join(' ')}" fill="none" stroke="${sr.color}" stroke-width="${sr.w || 2.2}" ${sr.dash ? 'stroke-dasharray="5 4"' : ''} stroke-linejoin="round"/>`;
  }
  s += `<line class="hl" x1="0" x2="0" y1="${T}" y2="${H - B}" stroke="${css('--mut')}" stroke-dasharray="3 3" style="display:none"/></svg>`;
  el.innerHTML = s + (o.legend !== false ? `<div class="legend">${o.series.map(sr => `<span><i style="background:${sr.color}"></i>${esc(sr.name)}</span>`).join('')}</div>` : '');
  const svg = el.firstElementChild, hl = $('.hl', svg);
  svg.onmousemove = e => {
    const bb = svg.getBoundingClientRect(), x = (e.clientX - bb.left) * W / bb.width;
    const d = D.add(d0, Math.round((x - L) / (W - L - R) * span));
    if (d < d0 || d > d1) { hl.style.display = 'none'; return tip(null); }
    hl.setAttribute('x1', X(d)); hl.setAttribute('x2', X(d)); hl.style.display = '';
    tip(`<b>${both(d)}</b>` + o.series.map(sr => { const v = valAt(sr.pts, d); return `<div class="row"><span><i class="sw" style="background:${sr.color}"></i>${esc(sr.name)}</span><b>${v == null ? '–' : f(v)}</b></div>`; }).join(''), e);
  };
  svg.onmouseleave = () => { hl.style.display = 'none'; tip(null); };
}

/* stacked bars: cats = dates, series [{name, color, vals}] */
function stackBars(el, o) {
  const W = Math.max(el.clientWidth || 600, 300), H = o.h || 220;
  const n = o.cats.length;
  if (!n) { el.innerHTML = '<div class="empty">no data</div>'; return; }
  const tot = o.cats.map((c, i) => sum(o.series.map(s => s.vals[i])));
  const hi = (Math.max(0, ...tot) || 1) * 1.12;
  const L = 48, R = 10, T = 16, B = 28, bw = (W - L - R) / n;
  const Y = v => H - B - (H - T - B) * v / hi;
  const f = o.fmt || (v => num(v));
  let s = `<svg class="ch" viewBox="0 0 ${W} ${H}" width="${W}" height="${H}">`;
  for (let i = 0; i <= 4; i++) { const v = hi * i / 4; s += `<line class="gl" x1="${L}" x2="${W - R}" y1="${Y(v)}" y2="${Y(v)}"/><text x="${L - 6}" y="${Y(v) + 3}" text-anchor="end">${f(v)}</text>`; }
  o.cats.forEach((c, i) => {
    let base = 0;
    const x = L + i * bw + Math.min(2, bw * 0.15), w = Math.max(1, bw - Math.min(4, bw * 0.3));
    o.series.forEach(sr => {
      const v = sr.vals[i] || 0;
      if (v > 0) { s += `<rect x="${x}" y="${Y(base + v)}" width="${w}" height="${Y(base) - Y(base + v)}" fill="${sr.color}"/>`; base += v; }
    });
    if (o.labels && bw > 26 && tot[i]) s += `<text x="${x + w / 2}" y="${Y(tot[i]) - 3}" text-anchor="middle" style="font-size:9.5px">${f(tot[i])}</text>`;
    if (i % Math.max(1, Math.ceil(n / Math.max(2, (W - L - R) / 48))) === 0) s += `<text x="${x + w / 2}" y="${H - 10}" text-anchor="middle" style="font-family:Vazirmatn">${o.catLabel ? o.catLabel(c) : jstr(c).slice(5)}</text>`;
    s += `<rect data-i="${i}" x="${L + i * bw}" y="${T}" width="${bw}" height="${H - T - B}" fill="transparent"/>`;
  });
  s += '</svg>';
  el.innerHTML = s + `<div class="legend">${o.series.map(sr => `<span><i style="background:${sr.color}"></i>${esc(sr.name)}</span>`).join('')}</div>`;
  const svg = el.firstElementChild;
  svg.onmousemove = e => {
    const r = e.target.closest('rect[data-i]');
    if (!r) return tip(null);
    const i = +r.dataset.i;
    tip(`<b>${o.catLabel ? o.catLabel(o.cats[i]) : both(o.cats[i])}</b><div class="row"><span>total</span><b>${f(tot[i])}</b></div>` +
      o.series.map(sr => `<div class="row"><span><i class="sw" style="background:${sr.color}"></i>${esc(sr.name)}</span><b>${f(sr.vals[i] || 0)}</b></div>`).join(''), e);
  };
  svg.onmouseleave = () => tip(null);
}

/* two rings: actual (outer) vs plan (inner) */
function donut(a, p, size = 150, col) {
  const r1 = size / 2 - 8, r2 = r1 - 13, c = size / 2;
  const arc = (r, v) => { const L = 2 * Math.PI * r; return `stroke-dasharray="${L * Math.max(0, Math.min(1, v || 0))} ${L}"`; };
  return `<svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" style="transform:rotate(-90deg)">
    <circle cx="${c}" cy="${c}" r="${r1}" fill="none" stroke="var(--bg2)" stroke-width="11"/>
    <circle cx="${c}" cy="${c}" r="${r1}" fill="none" stroke="${col || 'var(--act)'}" stroke-width="11" stroke-linecap="round" ${arc(r1, a)}/>
    <circle cx="${c}" cy="${c}" r="${r2}" fill="none" stroke="var(--bg2)" stroke-width="7"/>
    <circle cx="${c}" cy="${c}" r="${r2}" fill="none" stroke="var(--plan)" stroke-width="7" stroke-linecap="round" ${arc(r2, p)} opacity=".8"/></svg>`;
}
function spark(vals, color = 'var(--acc)', w = 90, h = 28) {
  const v = vals.filter(isNum);
  if (v.length < 2) return '';
  const lo = Math.min(...v), hi = Math.max(...v), r = hi - lo || 1;
  const pts = v.map((x, i) => `${(i / (v.length - 1) * w).toFixed(1)},${(h - 2 - (x - lo) / r * (h - 4)).toFixed(1)}`).join(' ');
  return `<svg class="spark" width="${w}" height="${h}"><polyline points="${pts}" fill="none" stroke="${color}" stroke-width="1.8"/></svg>`;
}
function pbar(a, p) {
  return `<div class="pb">${isNum(p) ? `<i class="p" style="width:${Math.min(100, p * 100)}%"></i>` : ''}<i class="a" style="width:${Math.min(100, (a || 0) * 100)}%"></i></div>`;
}
