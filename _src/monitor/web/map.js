'use strict';
/* Plot Map: the unit plot-plan PDFs (vector, rendered by PDF.js) + tag search.
   Search a tag -> the sheet of its unit opens, the tag's marked outline is zoomed to and pulses.
   Outlines are marked once on the sheet (drag a rectangle) and kept in this browser; Export / Import moves them between PCs. */

const MAPS = {
  sheets: [
    { u: '52', t: 'Unit 52', d: '1071-52-ED-PI-PLP-0501-B0' }, { u: '53', t: 'Unit 53', d: '1071-53-ED-PI-PLP-0501-A7' },
    { u: '66', t: 'Unit 66', d: '1071-66-ED-PI-PLP-0501-B1' }, { u: '68', t: 'Unit 68', d: '1071-68-ED-PI-PLP-0501-A7' },
    { u: '86', t: 'Unit 86', d: '1071-86-ED-PI-PLP-0501-B1' }, { u: '91', t: 'Unit 91', d: '1071-91-ED-PI-PLP-0501-B0' },
    { u: '92', t: 'Unit 92', d: '1071-92-ED-PI-PLP-0501-B0' }],
  sheet: '91', pageNo: 1, tags: null, pdfjs: null, docs: {}, locs: null,
  v: { z: 1, x: 0, y: 0, w: 1, h: 1, ar: 1.4 }, mark: null, sel: null, showAll: false
};
MAPS.ink = { tool: null, color: '#e8142b', size: 4, cur: null };
const INK_BTN = { pen: '#mpPen', rect: '#mpRect', oval: '#mpOval', tube: '#mpTube', eraser: '#mpEr', note: '#mpNote' };
const inkDraws = t => ['pen', 'rect', 'oval', 'tube'].includes(t);
function inkOutline(c) {            // the line a stroke really covers, in page fractions; shapes keep only their two drag corners
  if (c.k !== 'rect' && c.k !== 'oval') return c.pts;
  const [[x0, y0], [x1, y1]] = c.pts;
  if (c.k === 'rect') return [[x0, y0], [x1, y0], [x1, y1], [x0, y1], [x0, y0]];
  return Array.from({ length: 65 }, (_, i) => { const a = i / 64 * 2 * Math.PI; return [(x0 + x1) / 2 + (x1 - x0) / 2 * Math.cos(a), (y0 + y1) / 2 + (y1 - y0) / 2 * Math.sin(a)]; });
}
function segDist(px, py, ax, ay, bx, by) { const dx = bx - ax, dy = by - ay, t = Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / (dx * dx + dy * dy || 1))); return Math.hypot(px - ax - t * dx, py - ay - t * dy); }
function inkPrefsLoad() { try { Object.assign(MAPS.ink, JSON.parse(UD.get('mapinkprefs') || '{}'), { tool: null, cur: null }); } catch (e) { } }
inkPrefsLoad();
function inkAll() { if (!MAPS.inks) { try { MAPS.inks = JSON.parse(UD.get('mapink') || '{}'); } catch (e) { MAPS.inks = {}; } } return MAPS.inks; }
const inkKey = () => MAPS.sheet + '_' + MAPS.pageNo;
const inkList = () => inkAll()[inkKey()] || (inkAll()[inkKey()] = []);
function inkSave() { UD.set('mapink', JSON.stringify(MAPS.inks || {})); UD.set('mapinkprefs', JSON.stringify({ color: MAPS.ink.color, size: MAPS.ink.size })); }
let _inkRaf = 0; const inkRedraw = () => { if (_inkRaf) return; _inkRaf = requestAnimationFrame(() => { _inkRaf = 0; mapOverlay(); }); };
/* undo (Ctrl+Z): the sheet's strokes as they were before each draw / erase / clear, kept for this visit */
const inkHist = () => { const h = MAPS.hist || (MAPS.hist = {}); return h[inkKey()] || (h[inkKey()] = []); };
function inkKeep(snap) { const h = inkHist(); h.push(snap || JSON.stringify(inkList())); if (h.length > 50) h.shift(); }
function inkUndo() {
  const s = inkHist().pop();
  if (s) inkAll()[inkKey()] = JSON.parse(s); else inkList().pop();      // nothing kept (older drawings): remove the last stroke
  inkSave(); mapOverlay();
}
function inkTool(t) {
  MAPS.ink.tool = MAPS.ink.tool === t ? null : t;
  if (MAPS.ink.tool) MAPS.mark = null;
  const vp = $('#mpVp'); if (vp) { vp.classList.toggle('inking', inkDraws(MAPS.ink.tool)); vp.classList.toggle('erasing', MAPS.ink.tool === 'eraser'); vp.classList.toggle('noting', MAPS.ink.tool === 'note'); vp.classList.toggle('marking', !!MAPS.mark); }
  for (const [k, id] of Object.entries(INK_BTN)) $(id) && $(id).classList.toggle('on', MAPS.ink.tool === k);
  $('#mpHand') && $('#mpHand').classList.toggle('on', !MAPS.ink.tool);
}
function inkEraseAt(p) {
  const v = MAPS.v, r = MAPS.ink.size * 1.6 + 6, L = inkList(); let hit = false;
  const sx = v.w * v.z, sy = v.h * v.z, before = JSON.stringify(L);
  for (let i = L.length - 1; i >= 0; i--) {
    const o = inkOutline(L[i]), rr = r + (L[i].k === 'tube' ? L[i].w * sx * 1.5 : 0);
    if (o.some((q, j) => { const n = o[j + 1] || q; return segDist(p.x * sx, p.y * sy, q[0] * sx, q[1] * sy, n[0] * sx, n[1] * sy) < rr; })) { L.splice(i, 1); hit = true; }
  }
  if (hit) { if (!MAPS.erased) { MAPS.erased = true; inkKeep(before); } inkSave(); inkRedraw(); }      // one undo step per eraser drag
}
/* ---------------- my notes (private, saved in the signed-in person's own save file) ---------------- */
MAPS.showNotes = true;
const NOTE_COLORS = ['#f5c518', '#ff8a65', '#81c784', '#64b5f6', '#ba68c8'];
function noteAll() { if (!MAPS.notes) { try { MAPS.notes = JSON.parse(UD.get('mapnotes') || '{}'); } catch (e) { MAPS.notes = {}; } } return MAPS.notes; }
const noteList = () => noteAll()[inkKey()] || (noteAll()[inkKey()] = []);
const noteSave = () => UD.set('mapnotes', JSON.stringify(MAPS.notes || {}));
const noteCount = () => Object.values(noteAll()).reduce((n, l) => n + l.length, 0);
let _ntSig = '';
function noteRender() {
  const box = $('#mpNotes'); if (!box) return;
  const L = MAPS.showNotes ? noteList() : [], sig = inkKey() + '|' + JSON.stringify(L) + '|' + (MAPS.noteEd ? MAPS.noteEd.id : '');
  if (sig === _ntSig) return; _ntSig = sig;
  box.innerHTML = L.map(n => `<div class="nt${MAPS.noteEd && MAPS.noteEd.id === n.id ? ' on' : ''}" data-id="${esc(n.id)}" style="left:${n.x * 100}%;top:${n.y * 100}%;--nc:${esc(n.c || NOTE_COLORS[0])}"><span class="ntp">📝</span><span class="ntt">${esc((n.t || '').split('\n')[0].slice(0, 28))}</span></div>`).join('');
}
function noteClose(keep) {
  const ed = $('#mpNoteEd'); const n = MAPS.noteEd; MAPS.noteEd = null; if (ed) ed.remove();
  if (n && !keep && !(n.t || '').trim()) { const L = noteList(), i = L.findIndex(x => x.id === n.id); if (i >= 0) { L.splice(i, 1); noteSave(); } }   // an empty new note is dropped
  _ntSig = ''; mapOverlay(); const b = $('#mpNL'); if (b) b.textContent = '📋 My notes (' + noteCount() + ')';
}
function noteOpen(n) {
  noteClose(true); MAPS.noteEd = n;
  const vp = $('#mpVp'), v = MAPS.v; if (!vp) return;
  const px = v.x + n.x * v.w * v.z, py = v.y + n.y * v.h * v.z;
  const ed = document.createElement('div'); ed.id = 'mpNoteEd'; ed.className = 'mp-ned';
  ed.innerHTML = `<div class="ned-h"><b>📝 My note</b><span class="mut small">${esc(n.tag ? n.tag + ' · ' : '')}${esc(MAPS.sheet)}${n.at ? ' · ' + esc(n.at.slice(0, 10)) : ''}</span><button class="btn sm" id="ntX" title="Close">✕</button></div>
    <textarea id="ntT" placeholder="Write a note for yourself … (only you can see it)" spellcheck="false">${esc(n.t || '')}</textarea>
    <div class="ned-f"><span class="ned-sw">${NOTE_COLORS.map(c => `<i data-c="${c}" class="${c === (n.c || NOTE_COLORS[0]) ? 'on' : ''}" style="background:${c}"></i>`).join('')}</span>
      <button class="btn sm" id="ntDel">🗑 Delete</button><button class="btn sm pri" id="ntOk">Save</button></div>`;
  vp.appendChild(ed);
  const W = ed.offsetWidth || 280, H = ed.offsetHeight || 190;
  ed.style.left = Math.max(6, Math.min((v.W || vp.clientWidth) - W - 6, px + 14)) + 'px'; ed.style.top = Math.max(6, Math.min((v.H || vp.clientHeight) - H - 6, py - 20)) + 'px';
  ['mousedown', 'wheel', 'dblclick'].forEach(t => ed.addEventListener(t, e => e.stopPropagation()));
  const ta = $('#ntT', ed); ta.focus(); ta.setSelectionRange(ta.value.length, ta.value.length);
  const commit = () => { n.t = ta.value.trim(); n.edited = new Date().toISOString(); noteSave(); };
  ta.oninput = () => { n.t = ta.value; noteSave(); };
  ta.onkeydown = e => { e.stopPropagation(); if (e.key === 'Escape') { commit(); noteClose(); } else if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) { commit(); noteClose(); } };
  $('.ned-sw', ed).onclick = e => { const i = e.target.closest('i'); if (!i) return; n.c = i.dataset.c; $$('.ned-sw i', ed).forEach(x => x.classList.toggle('on', x === i)); noteSave(); _ntSig = ''; noteRender(); };
  $('#ntOk', ed).onclick = () => { commit(); noteClose(); };
  $('#ntX', ed).onclick = () => { commit(); noteClose(); };
  $('#ntDel', ed).onclick = () => { const L = noteList(), i = L.findIndex(x => x.id === n.id); if (i >= 0) L.splice(i, 1); noteSave(); MAPS.noteEd = null; noteClose(true); toast('Note deleted'); };
  _ntSig = ''; noteRender();
}
function noteAdd(p) {
  const n = { id: Date.now().toString(36) + Math.random().toString(36).slice(2, 5), x: p.x, y: p.y, t: '', c: NOTE_COLORS[0], tag: MAPS.sel ? MAPS.sel.tag : '', at: new Date().toISOString() };
  noteList().push(n); inkTool(null); noteOpen(n);
}
function noteListView() {
  const info = $('#mpInfo'); if (!info) return; const all = noteAll();
  const rows = [], draw = f => {
    const q = (f || '').toLowerCase().trim(), h = rows.filter(r => !q || (r.n.t + ' ' + (r.n.tag || '') + ' ' + r.s).toLowerCase().includes(q))
      .map(r => `<div class="nl-r" data-s="${esc(r.u)}" data-p="${r.p}" data-id="${esc(r.n.id)}"><i style="background:${esc(r.n.c || NOTE_COLORS[0])}"></i><div><div class="nl-t">${esc((r.n.t || '(empty)').slice(0, 140))}</div><div class="mut small">${esc(r.s)}${r.n.tag ? ' · ' + esc(r.n.tag) : ''} · ${esc((r.n.at || '').slice(0, 10))}</div></div></div>`).join('');
    $('#nlBody').innerHTML = h || '<div class="mut small" style="padding:10px">No notes yet. Press <b>📝 Note</b>, then click the map where you want to leave one.</div>';
  };
  for (const [k, l] of Object.entries(all)) { const [u, pg] = k.split('_'); const sh = sheetOf(u); for (const n of l) rows.push({ n, u, p: +pg || 1, s: (sh ? sh.t : 'Sheet ' + u) + (+pg > 1 ? ' p' + pg : '') }); }
  rows.sort((a, b) => (b.n.at || '').localeCompare(a.n.at || ''));
  info.innerHTML = `<div class="mi-h"><b>📋 My notes</b><span class="mut small">${rows.length} · only visible to you</span></div><div class="mi-s"><input id="nlQ" placeholder="search my notes …" style="width:100%"></div><div id="nlBody" class="nl"></div>`;
  draw(''); $('#nlQ').oninput = e => draw(e.target.value);
  $('#nlBody').onclick = async e => {
    const r = e.target.closest('.nl-r'); if (!r) return; MAPS.sel = null;
    await mapOpenSheet(r.dataset.s, +r.dataset.p); mapOverlay();
    const n = (noteAll()[r.dataset.s + '_' + r.dataset.p] || []).find(x => x.id === r.dataset.id); if (!n) return;
    const st = $('#mpStage'); if (st) { st.style.transition = 'transform .45s ease'; setTimeout(() => st && (st.style.transition = ''), 500); }
    mapStop(); const v = MAPS.v; v.z = Math.max(v.z, 4); v.x = v.W / 2 - n.x * v.w * v.z; v.y = v.H / 2 - n.y * v.h * v.z; mapApply(); noteOpen(n);
  };
}
const mkey = s => String(s || '').toUpperCase().replace(/[\s\-_/.]+/g, '');
function mapLocs() {
  if (!MAPS.locs) { try { MAPS.locs = JSON.parse(UD.get('maplocs') || '{}'); } catch (e) { MAPS.locs = {}; } }
  return MAPS.locs;
}
function mapSave() { UD.set('maplocs', JSON.stringify(MAPS.locs || {})); }

async function mapTags() {
  if (MAPS.tags) return MAPS.tags;
  const m = new Map();
  try {
    for (const r of rows(await api('acts'))) {
      if (!r.tg || !String(r.tg).trim()) continue;
      const tag = String(r.tg).trim(), k = mkey(tag);
      let e = m.get(k); if (!e) m.set(k, e = { k, tag, units: new Set(), acts: [] });
      if (r.u != null) e.units.add(String(r.u));
      if (r.leaf) e.acts.push(r);
    }
  } catch (e) { console.error(e); }
  for (const [k, l] of Object.entries(mapLocs())) if (!m.has(k)) m.set(k, { k, tag: l.tag || k, units: new Set(l.sheet ? [l.sheet] : []), acts: [] });
  const inferU = tg => { const x = String(tg).match(/(?:^|[\s\-])(\d{2})\d{0,3}(?=$|[\s\-\/A-Za-z])/); return x ? x[1] : ''; };
  for (const e of m.values()) if (!e.units.size) { const u = inferU(e.tag); if (u) e.units.add(u); }
  try { MAPS.pos = await (await fetch('/tagpos.json')).json(); } catch (e) { MAPS.pos = {}; }
  for (const [k, v] of Object.entries(MAPS.pos || {})) { if (!m.has(k)) m.set(k, { k, tag: v.t, units: new Set([v.u]), acts: [] }); else if (!m.get(k).units.size) m.get(k).units.add(v.u); }
  MAPS.tags = [...m.values()].sort((a, b) => a.tag.localeCompare(b.tag, 'en', { numeric: true }));
  return MAPS.tags;
}
const sheetOf = u => MAPS.sheets.find(s => s.u === String(u));
function editDist1(a, b) {         // true when a and b differ by at most one character (typo tolerance)
  if (a === b) return true; if (Math.abs(a.length - b.length) > 1) return false;
  let i = 0, j = 0, d = 0;
  while (i < a.length && j < b.length) { if (a[i] === b[j]) { i++; j++; continue; } if (++d > 1) return false; if (a.length > b.length) i++; else if (a.length < b.length) j++; else { i++; j++; } }
  return d + (a.length - i) + (b.length - j) <= 1;
}
function mapSuggest(q) {
  const s = mkey(q); if (!s) return [];
  const out = [];
  for (const e of MAPS.tags) {
    const k = e.k; let sc = 0;
    if (k === s) sc = 100; else if (k.startsWith(s)) sc = 80 - Math.min(20, k.length - s.length);
    else if (k.includes(s)) sc = 60; else if (s.length >= 3 && editDist1(k.slice(0, s.length), s)) sc = 30;
    else if (typeof smartMatch === 'function' && q.trim().length > 2 && e.acts.some(a => smartMatch(a.nm || '', q))) sc = 15;
    if (sc) out.push({ e, sc });
  }
  return out.sort((a, b) => b.sc - a.sc || a.e.tag.localeCompare(b.e.tag, 'en', { numeric: true })).slice(0, 12);
}

/* ---------------- PDF ---------------- */
async function mapLib() {
  if (MAPS.pdfjs) return MAPS.pdfjs;
  const lib = await import('/vendor/pdf.min.mjs');
  lib.GlobalWorkerOptions.workerSrc = '/vendor/pdf.worker.min.mjs';
  return MAPS.pdfjs = lib;
}
async function mapDoc(u) {
  if (!MAPS.docs[u]) MAPS.docs[u] = mapLib().then(l => l.getDocument('/maps/' + u + '.pdf').promise);
  return MAPS.docs[u];
}
let _mapRT = 0;
async function mapRender(wantPx) {
  const tok = ++_mapRT, cv = $('#mpCv'); if (!cv) return;
  const doc = await mapDoc(MAPS.sheet);
  MAPS.pages = doc.numPages;
  const pg = await doc.getPage(Math.min(MAPS.pageNo, doc.numPages));
  const vp1 = pg.getViewport({ scale: 1 });
  MAPS.v.ar = vp1.width / vp1.height;
  const px = Math.min(9000, Math.max(2400, wantPx || 3200));
  const vp = pg.getViewport({ scale: px / vp1.width });
  const off = document.createElement('canvas'); off.width = Math.round(vp.width); off.height = Math.round(vp.height);
  await pg.render({ canvasContext: off.getContext('2d'), viewport: vp, background: '#ffffff' }).promise;
  if (tok !== _mapRT || !$('#mpCv')) return;
  cv.width = off.width; cv.height = off.height; cv.getContext('2d').drawImage(off, 0, 0);
  MAPS.px = px; mapLayout();
}

/* ---------------- view (pan / zoom) ---------------- */
// stage = the page at zoom 1 fitted in the viewport; v.z scales it, v.x / v.y translate it
function mapLayout() {
  const vp = $('#mpVp'), st = $('#mpStage'); if (!vp || !st) return;
  const W = vp.clientWidth, H = vp.clientHeight, ar = MAPS.v.ar;
  const w = Math.min(W, H * ar), h = w / ar;
  MAPS.v.w = w; MAPS.v.h = h; MAPS.v.W = W; MAPS.v.H = H;
  st.style.width = w + 'px'; st.style.height = h + 'px';
  mapApply();
}
function mapApply() {
  const v = MAPS.v, st = $('#mpStage'); if (!st) return;
  st.style.transform = `translate(${v.x}px,${v.y}px) scale(${v.z})`;
  const k = 1 / v.z; st.style.setProperty('--k', k);
  const zl = $('#mpZoom'); if (zl) zl.textContent = Math.round(v.z * 100) + '%';
  clearTimeout(MAPS._rt);
  MAPS._rt = setTimeout(() => { const need = v.w * v.z * (devicePixelRatio || 1); if (need > (MAPS.px || 0) * 1.1 || (need < (MAPS.px || 0) * .4 && MAPS.px > 3300)) mapRender(need * 1.25); }, 250);
}
/* smooth movement: the view eases towards a goal; a new goal just replaces the old one */
function mapStop() { cancelAnimationFrame(MAPS.anim); MAPS.anim = 0; MAPS.to = null; }
function mapGlide(to, tau) {
  MAPS.to = to; MAPS.tau = tau || 70; const st = $('#mpStage'); if (st) st.style.transition = '';
  if (MAPS.anim) return;
  let t0 = performance.now();
  const f = now => {
    if (!MAPS.to || !$('#mpStage')) return mapStop();
    const v = MAPS.v, g = MAPS.to, k = 1 - Math.exp(-Math.max(0, now - t0) / MAPS.tau); t0 = now;
    for (const q of ['x', 'y', 'z']) v[q] += (g[q] - v[q]) * k;          // same k for all three keeps the point under the mouse still
    if (Math.abs(g.x - v.x) + Math.abs(g.y - v.y) < .4 && Math.abs(g.z / v.z - 1) < .001) { Object.assign(v, g); mapStop(); }
    else MAPS.anim = requestAnimationFrame(f);
    mapApply();
  };
  MAPS.anim = requestAnimationFrame(f);
}
function mapZoomBy(f, mx, my) {     // zoom about a viewport point (default: the centre)
  const v = MAPS.v, b = MAPS.to || v, nz = Math.min(60, Math.max(.6, b.z * f)); if (mx == null) { mx = v.W / 2; my = v.H / 2; }
  mapGlide({ x: mx - (mx - b.x) * nz / b.z, y: my - (my - b.y) * nz / b.z, z: nz });
}
function mapPanBy(dx, dy, tau) { const b = MAPS.to || MAPS.v; mapGlide({ x: b.x + dx, y: b.y + dy, z: b.z }, tau); }
function mapKey(e) {                // arrows move, + / - zoom, 0 fits
  if (!$('#mpVp') || e.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName) && !/^(range|color|checkbox)$/.test(e.target.type)) return;
  if (e.ctrlKey || e.metaKey) { if (e.code === 'KeyZ' && !e.shiftKey) { e.preventDefault(); inkUndo(); } return; }   // e.code: works with a Persian keyboard too
  if (e.target.type === 'range') return;
  const s = e.shiftKey ? 360 : 120, mv = { ArrowLeft: [s, 0], ArrowRight: [-s, 0], ArrowUp: [0, s], ArrowDown: [0, -s] }[e.key];
  if (mv) mapPanBy(mv[0], mv[1], 90); else if (e.key === '+' || e.key === '=') mapZoomBy(1.4); else if (e.key === '-') mapZoomBy(1 / 1.4); else if (e.key === '0') mapFit(); else return;
  e.preventDefault();
}
function mapFit() { mapStop(); const v = MAPS.v; v.z = 1; v.x = (v.W - v.w) / 2; v.y = (v.H - v.h) / 2; mapApply(); }
function mapZoomTo(box, anim) {   // box in page fractions
  mapStop(); const v = MAPS.v, pad = 1.6;
  const bw = Math.max(box.w, 0.01) * v.w * pad, bh = Math.max(box.h, 0.01) * v.h * pad;
  const z = Math.min(40, Math.max(1, Math.min(v.W / bw, v.H / bh)));
  const cx = (box.x + box.w / 2) * v.w, cy = (box.y + box.h / 2) * v.h;
  const st = $('#mpStage'); if (anim && st) { st.style.transition = 'transform .45s ease'; setTimeout(() => st && (st.style.transition = ''), 500); }
  v.z = z; v.x = v.W / 2 - cx * z; v.y = v.H / 2 - cy * z; mapApply();
}
function mapPt(ev) {                // mouse -> page fractions
  const r = $('#mpStage').getBoundingClientRect();
  return { x: Math.min(1, Math.max(0, (ev.clientX - r.left) / r.width)), y: Math.min(1, Math.max(0, (ev.clientY - r.top) / r.height)) };
}
function mapBind() {
  const vp = $('#mpVp'); let drag = null;
  vp.onwheel = e => {
    e.preventDefault(); const r = vp.getBoundingClientRect();
    mapZoomBy(Math.exp(-e.deltaY * 0.0016), e.clientX - r.left, e.clientY - r.top);
  };
  vp.onmousedown = e => {
    if (e.button > 2) return;
    mapStop();
    if (e.button !== 0) drag = { sx: e.clientX, sy: e.clientY, x: MAPS.v.x, y: MAPS.v.y };   // right / middle drag moves, whatever tool is on
    else if (MAPS.mark) { const p = mapPt(e); MAPS.mark.a = p; MAPS.mark.b = p; mapOverlay(); drag = { mark: true }; }
    else if (inkDraws(MAPS.ink.tool)) { const p = mapPt(e), t = MAPS.ink.tool; MAPS.ink.cur = { c: MAPS.ink.color, w: MAPS.ink.size / (MAPS.v.w * MAPS.v.z), pts: [[p.x, p.y]] }; if (t !== 'pen') { MAPS.ink.cur.k = t; MAPS.ink.cur.pts.push([p.x, p.y]); } drag = { pen: true }; inkRedraw(); }
    else if (MAPS.ink.tool === 'eraser') { MAPS.erased = false; inkEraseAt(mapPt(e)); drag = { eraser: true }; }
    else if (MAPS.ink.tool === 'note') { noteAdd(mapPt(e)); e.preventDefault(); return; }
    else drag = { sx: e.clientX, sy: e.clientY, x: MAPS.v.x, y: MAPS.v.y, ev: { clientX: e.clientX, clientY: e.clientY } };
    e.preventDefault();
  };
  window.onmousemove = e => {
    if (!drag) return;
    if (drag.pen) { const p = mapPt(e), c = MAPS.ink.cur, l = c.pts[c.pts.length - 1]; if (c.k) { c.pts[1] = [p.x, p.y]; inkRedraw(); } else if (Math.hypot((p.x - l[0]) * MAPS.v.w * MAPS.v.z, (p.y - l[1]) * MAPS.v.h * MAPS.v.z) > 1.5) { c.pts.push([p.x, p.y]); inkRedraw(); } }
    else if (drag.eraser) inkEraseAt(mapPt(e));
    else if (drag.mark) { MAPS.mark.b = mapPt(e); mapOverlay(); }
    else { if (Math.abs(e.clientX - drag.sx) + Math.abs(e.clientY - drag.sy) > 4) drag.moved = true; const now = performance.now(), dt = Math.max(8, now - (drag.t || now - 16)); drag.vx = .7 * (e.clientX - (drag.lx ?? drag.sx)) / dt + .3 * (drag.vx || 0); drag.vy = .7 * (e.clientY - (drag.ly ?? drag.sy)) / dt + .3 * (drag.vy || 0); drag.t = now; drag.lx = e.clientX; drag.ly = e.clientY; MAPS.v.x = drag.x + e.clientX - drag.sx; MAPS.v.y = drag.y + e.clientY - drag.sy; mapApply(); }
  };
  window.onmouseup = () => {
    if (!drag) return; const m = drag.mark, d0 = drag; drag = null;
    if (d0.pen) { let c = MAPS.ink.cur; MAPS.ink.cur = null; if (c && c.k && Math.hypot((c.pts[1][0] - c.pts[0][0]) * MAPS.v.w * MAPS.v.z, (c.pts[1][1] - c.pts[0][1]) * MAPS.v.h * MAPS.v.z) < 4) c = null; if (c) { if (c.pts.length === 1) c.pts.push([c.pts[0][0] + 0.00001, c.pts[0][1]]); inkKeep(); inkList().push(c); inkSave(); } mapOverlay(); return; }
    if (d0.eraser) return;
    if (!m && d0.moved && performance.now() - d0.t < 80) mapPanBy(d0.vx * 120, d0.vy * 120, 120);   // a flick keeps gliding
    if (!m && d0.moved !== true && d0.ev) { mapClickAt(d0.ev); return; }
    if (m && MAPS.mark) {
      const { a, b } = MAPS.mark, box = { x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), w: Math.abs(a.x - b.x), h: Math.abs(a.y - b.y) };
      if (box.w < 0.002 || box.h < 0.002) { MAPS.mark.a = MAPS.mark.b = null; mapOverlay(); return; }
      const t = MAPS.mark.tag, L = mapLocs(); const l = L[t.k] || (L[t.k] = { tag: t.tag, sheet: MAPS.sheet, boxes: [] });
      l.sheet = MAPS.sheet; l.page = MAPS.pageNo; l.boxes.push(box); mapSave();
      MAPS.mark = null; mapSelect(t, true); toast(`📍 ${esc(t.tag)} marked on sheet ${MAPS.sheet}`);
    }
  };
  vp.ondblclick = e => { if (!MAPS.mark && !MAPS.ink.tool) mapFit(); };
  vp.oncontextmenu = e => { if (!e.target.closest('.mp-ned')) e.preventDefault(); };
  addEventListener('keydown', mapKey);
  addEventListener('resize', () => { if ($('#mpVp')) mapLayout(); });
}

function mapClickAt(ev) {         // a click on a marked outline selects its tag
  if (MAPS.calib) { calClick(ev); return; }
  const p = mapPt(ev), L = mapLocs(); let hit = null, ha = 9;
  for (const l of Object.values(L)) if (l.sheet === MAPS.sheet && (l.page || 1) === MAPS.pageNo) for (const b of l.boxes || []) if (p.x >= b.x && p.x <= b.x + b.w && p.y >= b.y && p.y <= b.y + b.h && b.w * b.h < ha) { ha = b.w * b.h; hit = l; }
  if (!hit) return;
  const t = MAPS.tags.find(x => x.k === mkey(hit.tag)); if (t) mapSelect(t);
}
/* ---------------- placing tags from the 3D model (Navisworks) ----------------
   tagpos.json holds plant coordinates (E, N, metres) of every tag found in the model. Two clicks on a sheet fix the
   transform (scale + rotation + shift) and every tag of that unit is placed at once. */
const calStore = () => { try { return JSON.parse(UD.get('mapcal') || '{}'); } catch (e) { return {}; } };
function calStart() {
  const u = MAPS.sheet, P = MAPS.pos || {};
  const c = Object.entries(P).filter(([k, v]) => v.u === u).map(([k, v]) => ({ k, t: v.t, E: (v.b[0] + v.b[2]) / 2, N: (v.b[1] + v.b[3]) / 2, sz: Math.max(v.b[2] - v.b[0], v.b[3] - v.b[1]) }))
    .filter(x => x.sz >= 2.5 && x.sz <= 16 && /^(TK|V|R|C|SK|E|DR|F)-/.test(x.t)).sort((a, b) => b.sz - a.sz).slice(0, 14);
  if (c.length < 2) { toast('The 3D model has no coordinates for this unit'); return; }
  let best = null; for (const a of c) for (const b of c) { const d = Math.hypot(a.E - b.E, a.N - b.N) * Math.min(a.sz, b.sz); if (a.k < b.k && (!best || d > best.d)) best = { d, a, b }; }
  inkTool(null); MAPS.mark = null;
  MAPS.calib = { refs: [best.a, best.b], pts: [] };
  $('#mpVp').classList.add('marking'); calBanner(); mapOverlay();
}
function calBanner() {
  const c = MAPS.calib, info = $('#mpInfo'); if (!c || !info) return;
  const r = c.refs[c.pts.length];
  info.innerHTML = `<div class="mi-h"><b>📐 Place tags from the 3D model</b></div>
    <div class="mi-s">Step ${c.pts.length + 1} of 2 — zoom in and <b>click the centre of ${esc(r.t)}</b> on the sheet.</div>
    <div class="mi-s mut">Model position: E ${r.E.toFixed(1)} · N ${r.N.toFixed(1)}<br>The drawings print E / N beside each equipment, so you can find it by those numbers. Pick the equipment itself, not its label.</div>
    <div class="mi-s"><button class="btn sm" id="calCancel">Cancel</button></div>`;
  $('#calCancel').onclick = calStop;
}
function calStop() { MAPS.calib = null; const vp = $('#mpVp'); if (vp) vp.classList.remove('marking'); mapOverlay(); const info = $('#mpInfo'); if (info && !MAPS.sel) info.innerHTML = ''; if (MAPS.sel) mapSelect(MAPS.sel); }
function calClick(ev) {
  const c = MAPS.calib, p = mapPt(ev); c.pts.push(p); mapOverlay();
  if (c.pts.length < 2) { calBanner(); return; }
  const ar = MAPS.v.ar, [a, b] = c.refs, [p1, p2] = c.pts;
  const dX = p1.x - p2.x, dY = (p1.y - p2.y) / ar, dE = a.E - b.E, dN = a.N - b.N, n = dE * dE + dN * dN;
  const cr = (dX * dE - dY * dN) / n, ci = (dX * dN + dY * dE) / n;          // page = c * conj(E + iN) + t
  const tx = p1.x - (cr * a.E + ci * a.N), ty = p1.y / ar - (ci * a.E - cr * a.N);
  const cal = calStore(); cal[MAPS.sheet + '_' + MAPS.pageNo] = { cr, ci, tx, ty }; UD.set('mapcal', JSON.stringify(cal));
  MAPS.calib = null; $('#mpVp').classList.remove('marking');
  const n2 = calApply(MAPS.sheet, MAPS.pageNo);
  toast(`📐 ${n2} tags placed on sheet ${MAPS.sheet} from the 3D model`);
  MAPS.showAll = true; const ck = $('#mpAll'); if (ck) ck.checked = true;
  mapOverlay(); if (MAPS.drawList) MAPS.drawList();
  const info = $('#mpInfo'); if (MAPS.sel) mapSelect(MAPS.sel); else if (info) info.innerHTML = `<div class="mi-s">✔ <b>${n2}</b> tags placed. Check a few against the drawing; if they are off, press <b>📐 Place from model</b> again and click more carefully (zoom in first).</div>`;
}
function calApply(sheet, page) {
  const cal = calStore()[sheet + '_' + page]; if (!cal) return 0;
  const ar = MAPS.v.ar, L = mapLocs(); let n = 0;
  for (const [k, v] of Object.entries(MAPS.pos || {})) {
    if (v.u !== sheet) continue;
    const xs = [], ys = [];
    for (const E of [v.b[0], v.b[2]]) for (const N of [v.b[1], v.b[3]]) { xs.push(cal.cr * E + cal.ci * N + cal.tx); ys.push((cal.ci * E - cal.cr * N + cal.ty) * ar); }
    let x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
    const cx = (x0 + x1) / 2, cy = (y0 + y1) / 2, w = Math.max(x1 - x0, 0.006), h = Math.max(y1 - y0, 0.006 * ar);
    if (cx < 0 || cx > 1 || cy < 0 || cy > 1) continue;               // outside this sheet (another sheet of the unit)
    const old = L[k]; if (old && !old.auto) continue;                  // never overwrite a hand-made mark
    L[k] = { tag: v.t, sheet, page, boxes: [{ x: cx - w / 2, y: cy - h / 2, w, h }], auto: true }; n++;
  }
  mapSave(); return n;
}
/* ---------------- overlay ---------------- */
function mapOverlay() {
  const svg = $('#mpOv'); if (!svg) return;
  const L = mapLocs(), parts = [], ar = MAPS.v.ar;
  const path = c => 'M' + inkOutline(c).map(q => (q[0] * 1000).toFixed(2) + ' ' + (q[1] * 1000 / ar).toFixed(2)).join('L');
  for (const c of inkList().concat(MAPS.ink.cur ? [MAPS.ink.cur] : [])) {   // see-through marker: the drawing stays readable underneath
    const d = path(c), line = (col, w, op) => parts.push(`<path d="${d}" fill="none" stroke="${esc(col)}" stroke-width="${(w * 1000).toFixed(3)}" stroke-linecap="round" stroke-linejoin="round" opacity="${op}"/>`);
    if (c.k === 'tube') { line(c.c, c.w * 3, .4); line('#ffffff', c.w * 1.4, .55); } else line(c.c, c.w, .4);
  }
  const draw = (b, cls, label) => `<rect class="${cls}" x="${b.x * 1000}" y="${b.y * 1000 / MAPS.v.ar}" width="${b.w * 1000}" height="${b.h * 1000 / MAPS.v.ar}" vector-effect="non-scaling-stroke"/>` +
    (label ? `<text x="${b.x * 1000}" y="${b.y * 1000 / MAPS.v.ar - 3}" class="lb">${esc(label)}</text>` : '');
  if (MAPS.showAll) for (const l of Object.values(L)) if (l.sheet === MAPS.sheet && (l.page || 1) === MAPS.pageNo && (l.boxes || []).length && !(MAPS.sel && mkey(l.tag) === MAPS.sel.k)) for (const b of l.boxes) parts.push(draw(b, 'bx'));
  if (MAPS.sel) { const l = L[MAPS.sel.k]; if (l && l.sheet === MAPS.sheet && (l.page || 1) === MAPS.pageNo) for (const b of l.boxes || []) parts.push(draw(b, 'bx sel', MAPS.sel.tag)); }
  if (MAPS.mark && MAPS.mark.a) { const a = MAPS.mark.a, b = MAPS.mark.b; parts.push(draw({ x: Math.min(a.x, b.x), y: Math.min(a.y, b.y), w: Math.abs(a.x - b.x), h: Math.abs(a.y - b.y) }, 'bx mk')); }
  if (MAPS.calib) for (const q of MAPS.calib.pts) parts.push(`<circle class="cal" cx="${q.x * 1000}" cy="${q.y * 1000 / MAPS.v.ar}"/>`);
  svg.setAttribute('viewBox', `0 0 1000 ${1000 / MAPS.v.ar}`);
  svg.innerHTML = parts.join(''); noteRender();
}

/* ---------------- selecting a tag ---------------- */
async function mapOpenSheet(u, page) {
  if (MAPS.sheet !== u || MAPS.pageNo !== (page || 1) || !MAPS.rendered) {
    noteClose(); MAPS.sheet = u; MAPS.pageNo = page || 1; MAPS.rendered = true;
    $$('#mpSheets button').forEach(b => b.classList.toggle('on', b.dataset.u === u));
    if (MAPS.drawList) MAPS.drawList();
    $('#mpBusy').classList.remove('hidden');
    try { await mapRender(3200); mapFit(); $('#mpBusy').classList.add('hidden'); }
    catch (e) { const b = $('#mpBusy'); b.classList.remove('hidden'); b.innerHTML = '⚠ Could not draw the sheet<br><small>' + esc(e && e.message || e) + '</small>'; MAPS.rendered = false; }
    const pg = $('#mpPage'); if (pg) pg.innerHTML = MAPS.pages > 1 ? Array.from({ length: MAPS.pages }, (_, i) => `<button data-p="${i + 1}" class="${i + 1 === MAPS.pageNo ? 'on' : ''}">p${i + 1}</button>`).join('') : '';
  }
}
async function mapSelect(t, keepMark) {
  MAPS.sel = t; if (MAPS.drawList) MAPS.drawList(); if (!keepMark) MAPS.mark = null;
  const L = mapLocs()[t.k], units = [...t.units];
  const u = (L && L.sheet) || (units.find(x => sheetOf(x)) || null);
  const info = $('#mpInfo');
  if (u) await mapOpenSheet(u, L && L.page);
  mapOverlay();
  const hasBox = L && L.sheet === MAPS.sheet && (L.boxes || []).length;
  if (hasBox) { const b = L.boxes[0]; mapZoomTo(b, true); const rs = $$('#mpOv rect.sel'); rs.forEach(r => { r.classList.remove('pulse'); void r.getBoundingClientRect(); r.classList.add('pulse'); }); }
  const sh = u ? sheetOf(u) : null;
  const acts = t.acts.slice(0, 40);
  const PP = MAPS.pos && MAPS.pos[t.k];
  info.innerHTML = `<div class="mi-h"><b>${esc(t.tag)}</b>${units.map(x => `<span class="pill b">Unit ${esc(x)}</span>`).join(' ')}</div>
    ${PP ? `<div class="mi-s mut">3D model: E ${((PP.b[0] + PP.b[2]) / 2).toFixed(1)} · N ${((PP.b[1] + PP.b[3]) / 2).toFixed(1)} · ${(PP.b[2] - PP.b[0]).toFixed(1)} × ${(PP.b[3] - PP.b[1]).toFixed(1)} m</div>` : ''}
    ${hasBox ? `<div class="mi-s">📍 ${L.auto ? 'Placed from the 3D model on' : 'Marked on'} <b>${esc(sh.t)}</b> (${L.boxes.length} outline${L.boxes.length > 1 ? 's' : ''}) <button class="btn sm" id="miGo">Zoom</button> <button class="btn sm" id="miDel">Remove</button></div>`
      : u ? `<div class="mi-s warn">On <b>${esc(sh.t)}</b> — its outline is not marked yet. <button class="btn sm pri" id="miMark">✏ Mark on map</button></div>`
        : `<div class="mi-s warn">No plot-plan sheet loaded for ${units.length ? 'unit ' + esc(units.join(', ')) : 'this tag'}. Pick a sheet above and mark it manually.<br><button class="btn sm pri" id="miMark">✏ Mark on current sheet</button></div>`}
    ${hasBox ? '<div class="mi-s"><button class="btn sm" id="miMore">＋ add another outline</button></div>' : ''}
    <div class="mi-a" id="miDet"><div class="mut small">${acts.length ? 'loading progress …' : 'No activities in the database for this tag.'}</div></div>`;
  if (acts.length) mapDetail(t);
  const startMark = () => { inkTool(null); MAPS.mark = { tag: t, a: null, b: null }; $('#mpVp').classList.add('marking'); toast('Drag a rectangle around ' + esc(t.tag) + ' on the sheet'); };
  const bm = $('#miMark'), bmo = $('#miMore'), bg = $('#miGo'), bd = $('#miDel');
  if (bm) bm.onclick = startMark; if (bmo) bmo.onclick = startMark;
  if (bg) bg.onclick = () => mapZoomTo(L.boxes[0], true);
  if (bd) bd.onclick = () => { delete mapLocs()[t.k]; mapSave(); mapSelect(t); };
  if (window.track) track('action', 'map', 'tag ' + t.tag);
}

/* ---------------- page ---------------- */
page('map', '2D Plot Map', '🗺', 'Map', async (v) => {
  $('#pgSub').textContent = 'Search a tag — the unit plot plan opens and the tag is shown';
  v.innerHTML = `<div class="mp">
    <div class="mp-side">
      <div class="mp-srch"><input id="mpQ" autocomplete="off" placeholder="Tag name … e.g. TK-9101, P-5201" spellcheck="false"><div id="mpSug" class="mp-sug hidden"></div></div>
      <div class="mp-lh"><b id="mpCnt"></b><label class="mp-chk"><input type="checkbox" id="mpOnly"> all units</label></div>
      <div id="mpList" class="mp-list"></div>

      <div class="mp-foot"><label class="mp-chk"><input type="checkbox" id="mpAll"> show every marked tag</label>
        <label class="mp-chk"><input type="checkbox" id="mpSN" checked> show my notes</label> <button class="btn sm" id="mpNL"></button> <span id="udState" class="mut small"></span><br>
        <button class="btn sm" id="mpExp">⬇ Export marks + drawings</button> <button class="btn sm" id="mpImp">⬆ Import</button><input type="file" id="mpFile" accept=".json" class="hidden"></div>
    </div>
    <div class="mp-main">
      <div class="mp-bar"><div class="seg" id="mpSheets">${MAPS.sheets.map(s => `<button data-u="${s.u}" class="${s.u === MAPS.sheet ? 'on' : ''}">${s.t}</button>`).join('')}</div><span id="mpPage" class="seg"></span>
        <span class="mp-ink"><button class="btn sm" id="mpHand" title="Hand: drag to move the sheet">✋ Hand</button><button class="btn sm" id="mpPen" title="Draw on the map (see-through marker)">✎ Pen</button><button class="btn sm" id="mpRect" title="Drag to draw a rectangle">▭ Box</button><button class="btn sm" id="mpOval" title="Drag to draw a circle or oval">◯ Circle</button><button class="btn sm" id="mpTube" title="Drag from one end to the other to draw a tube / pipe">═ Tube</button><button class="btn sm" id="mpEr" title="Erase strokes">⌫ Eraser</button><button class="btn sm" id="mpNote" title="Leave a private note on the map: click where it belongs">📝 Note</button>
          <span id="mpSw">${['#e8142b', '#2f6db5', '#1f9d55', '#f5a623', '#111111'].map(c => `<i data-c="${c}" style="background:${c}"></i>`).join('')}</span>
          <input type="color" id="mpCol" title="Color"><input type="range" id="mpSz" min="1" max="40" title="Brush size"><span id="mpSzv" class="mut small"></span>
          <button class="btn sm" id="mpUndo" title="Undo (Ctrl+Z)">↶</button><button class="btn sm" id="mpClr" title="Clear drawings on this sheet">🗑</button></span>
        <button class="btn sm pri" id="mpCal" title="Click two known tags on this sheet; every tag of the unit is then placed from the 3D model">📐 Place from model</button>
        <span class="mp-z"><button class="btn sm" id="mpIn">＋</button><span id="mpZoom">100%</span><button class="btn sm" id="mpOut">－</button><button class="btn sm" id="mpFit">⤢ Fit</button></span></div>
      <div id="mpVp" class="mp-vp"><div id="mpStage" class="mp-stage"><canvas id="mpCv"></canvas><svg id="mpOv" preserveAspectRatio="none"></svg><div id="mpNotes"></div></div>
        <div id="mpBusy" class="mp-busy hidden">drawing the sheet …</div></div>
    </div>
    <div class="mp-right">      <div id="mpInfo" class="mp-info"><div class="mut small" style="padding:10px">Pick a tag from the list on the left (or search it): its full database detail appears here. If the tag has no outline on the sheet yet, mark it once with <b>✏ Mark on map</b>.</div></div></div></div>`;
  MAPS.hist = null; MAPS.inks = null; MAPS.locs = null; MAPS.notes = null; MAPS.tags = null; _ntSig = ''; MAPS.noteEd = null; inkPrefsLoad();   // the signed-in person's own save file
  const vp = $('#mpVp'); MAPS.rendered = false;
  mapBind();
  $('#mpSheets').onclick = e => { const b = e.target.closest('button'); if (b) { MAPS.sel = null; mapOpenSheet(b.dataset.u, 1).then(mapOverlay); } };
  $('#mpPage').onclick = e => { const b = e.target.closest('button'); if (b) { MAPS.rendered = false; mapOpenSheet(MAPS.sheet, +b.dataset.p).then(mapOverlay); } };
  const sync = () => { $('#mpCol').value = MAPS.ink.color; $('#mpSz').value = MAPS.ink.size; $('#mpSzv').textContent = MAPS.ink.size + 'px'; $$('#mpSw i').forEach(i => i.classList.toggle('on', i.dataset.c === MAPS.ink.color)); };
  sync(); inkTool(MAPS.ink.tool); if (MAPS.ink.tool) inkTool(MAPS.ink.tool);
  $('#mpNote').onclick = () => inkTool('note'); $('#mpNL').textContent = '📋 My notes (' + noteCount() + ')'; $('#mpNL').onclick = noteListView;
  $('#mpSN').onchange = e => { MAPS.showNotes = e.target.checked; _ntSig = ''; mapOverlay(); }; UD.status(UD.state);
  $('#mpNotes').onmousedown = e => { const t = e.target.closest('.nt'); if (!t) return; e.stopPropagation(); e.preventDefault(); const n = noteList().find(x => x.id === t.dataset.id); if (n) noteOpen(n); };
  for (const [k, id] of Object.entries(INK_BTN)) if (k !== 'note') $(id).onclick = () => inkTool(k);
  $('#mpCol').oninput = e => { MAPS.ink.color = e.target.value; if (!inkDraws(MAPS.ink.tool)) inkTool('pen'); sync(); inkSave(); };
  $('#mpSw').onclick = e => { const i = e.target.closest('i'); if (!i) return; MAPS.ink.color = i.dataset.c; if (!inkDraws(MAPS.ink.tool)) inkTool('pen'); sync(); inkSave(); };
  $('#mpSz').oninput = e => { MAPS.ink.size = +e.target.value; sync(); inkSave(); };
  $('#mpUndo').onclick = inkUndo; $('#mpHand').onclick = () => inkTool(null);
  $('#mpClr').onclick = () => { if (!inkList().length || !confirm('Delete all drawings on this sheet?')) return; inkKeep(); inkAll()[inkKey()] = []; inkSave(); mapOverlay(); };
  $('#mpCal').onclick = () => MAPS.calib ? calStop() : calStart();
  $('#mpIn').onclick = () => mapZoomBy(1.5); $('#mpOut').onclick = () => mapZoomBy(1 / 1.5); $('#mpFit').onclick = mapFit;
  $('#mpAll').checked = MAPS.showAll; $('#mpAll').onchange = e => { MAPS.showAll = e.target.checked; mapOverlay(); };
  $('#mpExp').onclick = () => { const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([JSON.stringify({ locs: mapLocs(), ink: inkAll(), notes: noteAll() }, null, 1)], { type: 'application/json' })); a.download = 'plot-map-marks.json'; a.click(); };
  $('#mpImp').onclick = () => $('#mpFile').click();
  $('#mpFile').onchange = async e => { try { const j = JSON.parse(await e.target.files[0].text()); if (j.locs || j.ink || j.notes) { Object.assign(mapLocs(), j.locs || {}); Object.assign(inkAll(), j.ink || {}); Object.assign(noteAll(), j.notes || {}); inkSave(); noteSave(); } else Object.assign(mapLocs(), j); mapSave(); MAPS.tags = null; await mapTags(); mapOverlay(); toast('✔ Marks imported'); } catch (x) { toast('Not a valid marks file'); } };
  // search box
  const q = $('#mpQ'), sug = $('#mpSug'); let cur = [], hi = 0;
  const show = () => {
    cur = mapSuggest(q.value);
    if (!q.value.trim()) { sug.classList.add('hidden'); return; }
    hi = 0; sug.classList.remove('hidden');
    sug.innerHTML = cur.length ? cur.map((x, i) => { const l = mapLocs()[x.e.k]; return `<div class="sg${i === 0 ? ' hi' : ''}" data-i="${i}"><b>${esc(x.e.tag)}</b><span class="mut">${[...x.e.units].map(u => 'U' + esc(u)).join(' ')}</span>${l ? '<span class="pill g">📍</span>' : ''}</div>`; }).join('')
      : '<div class="sg mut">No tag matches — check the spelling</div>';
  };
  const pick = i => { const x = cur[i]; if (!x) return; sug.classList.add('hidden'); q.value = ''; drawList(); mapSelect(x.e); };
  q.oninput = show; q.onfocus = show;
  q.onkeydown = e => {
    if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); hi = Math.max(0, Math.min(cur.length - 1, hi + (e.key === 'ArrowDown' ? 1 : -1))); $$('.sg', sug).forEach((d, i) => d.classList.toggle('hi', i === hi)); }
    else if (e.key === 'Enter') pick(hi); else if (e.key === 'Escape') sug.classList.add('hidden');
  };
  sug.onmousedown = e => { const d = e.target.closest('.sg[data-i]'); if (d) { e.preventDefault(); pick(+d.dataset.i); } };
  q.onblur = () => setTimeout(() => sug.classList.add('hidden'), 120);
  await mapTags();
  const drawList = () => {
    const L = mapLocs(), f = q.value.trim(), only = !$('#mpOnly').checked; let n = 0, g = null, h = '';
    for (const e of MAPS.tags) {
      const us = [...e.units]; if (only && !us.includes(MAPS.sheet)) continue;
      if (f && !(mkey(e.tag).includes(mkey(f)) || smartMatch(e.tag + ' ' + us.join(' '), f))) continue;
      const u = us[0] || 'none'; if (u !== g) { g = u; h += `<div class="ml-g">${u === 'none' ? 'No unit' : 'Unit ' + esc(u)}${u !== 'none' && !sheetOf(u) ? ' <span class="mut">· no sheet</span>' : ''}</div>`; }
      h += `<div class="ml-r${MAPS.sel === e ? ' on' : ''}" data-k="${esc(e.k)}"><b>${esc(e.tag)}</b>${L[e.k] ? '<span class="pill g">📍</span>' : ''}<span class="mut">${e.acts.length || ''}</span></div>`; n++;
    }
    $('#mpCnt').textContent = n + ' tags'; $('#mpList').innerHTML = h || '<div class="mut small" style="padding:10px">No tag matches.</div>';
  };
  MAPS.drawList = drawList; drawList();
  $('#mpOnly').onchange = drawList;
  $('#mpList').onclick = e => { const r = e.target.closest('.ml-r'); if (!r) return; const t = MAPS.tags.find(x => x.k === r.dataset.k); if (t) mapSelect(t); };
  q.addEventListener('input', drawList);
  await mapOpenSheet(MAPS.sheet, MAPS.pageNo); mapOverlay();
  if (MAPS.sel) mapSelect(MAPS.sel);
});

/* ---------------- everything the database knows about a tag ---------------- */
const mpPct = v => isNum(v) ? (v * 100).toFixed(1) + '%' : '–';
const mpDt = s => s ? esc(String(s).slice(0, 10)) : '–';
async function mapDetail(t) {
  const box = $('#miDet'); if (!box) return;
  try {
    const s = snapFor(asOf()), nodes = await overallPMS(s.sid);
    if (MAPS.sel !== t || !$('#miDet')) return;
    const mine = nodes.filter(n => n.tg && mkey(n.tg) === t.k && !n.hasKids);
    if (!mine.length) { box.innerHTML = `<div class="mut small">${t.acts.length} activit${t.acts.length > 1 ? 'ies' : 'y'} in the plan but none in the PMS of ${esc(jstr(s.d))}.</div>`; return; }
    // tag roll-up: weighted by each row's share of the project (gw), equal weights when no share
    let tw = 0, sp = 0, sa = 0, st = 0;
    for (const n of mine) { const w = n.gw > 0 ? n.gw : 1e-9; tw += w; sp += w * (n.ePc || 0); sa += w * (n.eAc || 0); st += w * (n.eAt || 0); }
    const P = sp / tw, A = sa / tw, V = A - P;
    const ctrOf = n => { const c = Object.values(CTR).find(x => x.ids && x.ids.includes(n.eff)); return c ? c.short : ''; };
    const stat = n => (n.eAc || 0) >= 0.9995 ? ['Done', 'g'] : (n.aft ? ['Done', 'g'] : ((n.eAc || 0) > 0 ? ['In progress', 'b'] : ['Not started', '']));
    const head = `<div class="mi-k"><div><span class="mut">Plan</span><b>${mpPct(P)}</b></div><div><span class="mut">Actual</span><b>${mpPct(A)}</b></div><div><span class="mut">Variance</span><b class="${V < -0.0005 ? 'down' : V > 0.0005 ? 'up' : ''}">${isNum(V) ? (V * 100).toFixed(1) + '%' : '–'}</b></div><div><span class="mut">Today</span><b>${mpPct(st / tw)}</b></div></div>
      <div class="mut small" style="padding:2px 0 6px">PMS of <b class="jd">${esc(jstr(s.d))}</b> · ${mine.length} activit${mine.length > 1 ? 'ies' : 'y'}</div>`;
    const body = mine.map(n => { const [lb, cl] = stat(n), v = (n.eAc || 0) - (n.ePc || 0);
      return `<div class="mi-act" data-id="${esc(n.id)}"><div class="mi-an">${esc(n.nm || '')}<span class="pill ${cl}">${lb}</span></div>
      <div class="mi-bar"><i class="pl" style="width:${Math.min(100, (n.ePc || 0) * 100)}%"></i><i class="ac" style="width:${Math.min(100, (n.eAc || 0) * 100)}%"></i></div>
      <div class="mi-g"><span>Plan <b>${mpPct(n.ePc)}</b></span><span>Actual <b>${mpPct(n.eAc)}</b></span><span class="${v < -0.0005 ? 'down' : ''}">Δ <b>${isNum(v) ? (v * 100).toFixed(1) + '%' : '–'}</b></span><span>Today <b>${mpPct(n.eAt)}</b></span></div>
      <div class="mi-g mut"><span>Plan ${mpDt(n.ps)} → ${mpDt(n.pf)}</span><span>Actual ${mpDt(n.ast)} → ${mpDt(n.aft)}</span></div>
      <div class="mi-g mut"><span>${esc(n.di || '')}</span><span>${esc(ctrOf(n))}${n.sc ? ' · ' + esc(n.sc) : ''}</span><span>ID ${esc(n.id)}</span>${n.WF > 0 ? `<span>weight ${(n.gw * 100).toFixed(3)}%</span>` : ''}</div>
      <div class="mi-g"><a href="#pms" class="mi-pms">Open in PMS ›</a></div></div>`; }).join('');
    box.innerHTML = head + body;
    box.onclick = e => { const a = e.target.closest('.mi-pms'); if (!a) return; e.preventDefault(); const d = a.closest('.mi-act'); if (typeof gotoPMS === 'function') gotoPMS(d.dataset.id); else location.hash = '#pms'; };
  } catch (e) { box.innerHTML = `<div class="mut small">Could not load the progress: ${esc(e.message)}</div>`; }
}
