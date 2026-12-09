'use strict';
/* MOM & Letters register: the same table as the PMS MANAGER Importer (one row per MOM / letter, status, owner, actions, attachments,
   search inside the files with "Found in") - read only here: the team's status / owner / note are edited in the Importer.
   Also: the search syntax, and an Excel with everything about the MOMs and letters. */

const RF = { kind: 'All', status: 'All', party: 'All', q: '', inside: true, live: '', open: false, late: false, att: false, noset: false, sel: null, useDates: false };
const MR = { groups: [], hl: [], files: new Map(), shown: [], att: null };
const MOM_STATUSES = ['Open', 'In progress', 'Closed', 'No action'];

/* ---------- search words: spellings, syntax ---------- */
const FA_D = '۰۱۲۳۴۵۶۷۸۹', AR_D = '٠١٢٣٤٥٦٧٨٩';
function momVariants(term) {
  let t = '';
  for (const c of term || '') {
    let i = FA_D.indexOf(c); if (i < 0) i = AR_D.indexOf(c);
    t += i >= 0 ? String(i) : c === 'ي' || c === 'ى' ? 'ی' : c === 'ك' ? 'ک' : c === 'ة' || c === 'ۀ' ? 'ه' : c;
  }
  const o = [t];
  if (t.includes('‌')) o.push(t.replace(/‌/g, ' '), t.replace(/‌/g, ''));
  if (/[یک]/.test(t)) o.push(t.replace(/ی/g, 'ي').replace(/ک/g, 'ك'));
  if (/\d/.test(t)) o.push(t.replace(/\d/g, d => FA_D[d]), t.replace(/\d/g, d => AR_D[d]));
  return [...new Set(o.filter(Boolean))].slice(0, 6);
}
function momParse(text) {
  const cl = [];
  let join = false;
  const rx = /(-?)(?:(\w+):)?"([^"]+)"|(-?)(?:(\w+):)?(\S+)/gu;
  let m;
  while ((m = rx.exec(text || ''))) {
    const quoted = m[3] != null;
    const neg = quoted ? m[1] : m[4], f = quoted ? m[2] : m[5];
    let term = quoted ? m[3] : m[6];
    if (!quoted && term === 'OR' && !neg && !f) { join = true; continue; }
    let field = (f || '').toLowerCase();
    if (!['no', 'name', 'text', 'action'].includes(field)) { if (f) term = f + ':' + term; field = ''; }
    const last = cl[cl.length - 1];
    if (join && last && !neg && !last.neg) last.alts.push([term, field]);
    else cl.push({ alts: [[term, field]], neg: !!neg });
    join = false;
  }
  return cl;
}
const momWords = q => momParse(q).filter(c => !c.neg).flatMap(c => c.alts.map(a => a[0]));
function momSnippet(text, words, width = 70) {
  const t = (text || '').replace(/\s+/g, ' ').trim(), low = t.toLowerCase();
  let best = null;
  for (const w of words) for (const v of momVariants(w)) { const i = low.indexOf(v.toLowerCase()); if (i >= 0 && (!best || i < best[0])) best = [i, v.length]; }
  if (!best) return t.slice(0, 2 * width);
  const a = Math.max(0, best[0] - width), e = best[0] + best[1] + width;
  return (a ? '…' : '') + t.slice(a, e) + (e < t.length ? '…' : '');
}
function hlHtml(text, words) {
  const h = esc(text);
  const vs = [...new Set(words.flatMap(momVariants).map(v => esc(v)))].filter(v => v.length > 0).sort((a, b) => b.length - a.length);
  if (!vs.length) return h;
  const rx = new RegExp(vs.map(v => v.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|'), 'gi');
  return h.replace(rx, x => `<mark>${x}</mark>`);
}

/* ---------- the register rows (same rules as the Importer) ---------- */
const digitsAscii = s => (s || '').replace(/[۰-۹]/g, c => FA_D.indexOf(c)).replace(/[٠-٩]/g, c => AR_D.indexOf(c));
const dirOf = p => (p || '').replace(/[\\/][^\\/]*$/, '');
function momSubject(name, no, first) {
  const stem = name.replace(/\.[^.]*$/, '');
  let s = stem;
  if (no && stem.toUpperCase().startsWith(no.toUpperCase())) s = stem.slice(no.length);
  s = s.replace(/^\s*(cc\b)?\s*[-–:]*\s*/i, '').trim().replace(/^PDF_/, '').trim();
  if (s.length < 4 && first) return first.slice(0, 110);
  return s || stem;
}
function momAttachIndex(F, L, R) {
  const out = new Map();
  const add = (a, b, how, back) => {
    a = +a; b = +b;
    if (a === b) return;
    for (const [x, y, h] of [[a, b, how], [b, a, back]]) { if (!out.has(x)) out.set(x, new Map()); out.get(x).set(h + '|' + y, [h, y]); }
  };
  L.forEach(r => add(r.a, r.b, 'Mentions (name)', 'Mentioned in (name)'));
  R.forEach(r => add(r.a, r.b, 'Text mentions', 'Mentioned in (text)'));
  const byNo = new Map();
  for (const f of F) for (const key of new Set([f.no, (f.no || '').replace(/^\D*0*/, '')])) if (key && key.length >= 3) { if (!byNo.has(key)) byNo.set(key, []); byNo.get(key).push(f); }
  const rx = /(?:پیوست|ضمیمه|attach\w*|annex\w*|enclos\w*)[^0-9]{0,40}(\d{3,8})/i;
  for (const f of F) {
    const m = rx.exec(digitsAscii(f.nm));
    if (!m) continue;
    const dir = dirOf(f.path);
    for (const key of [m[1], m[1].replace(/^0+/, '')]) for (const t of byNo.get(key) || []) {
      const td = dirOf(t.path);
      if (t.id !== f.id && (td === dir || dir.startsWith(td) || td.startsWith(dir))) add(t.id, f.id, 'Attachment', 'Attachment of');
    }
  }
  return out;
}
function momBuild(sets, q) {
  const [F, T, A, G, L, R, M, S, AC, X] = sets.map(rows);
  const words = momWords(q);
  const matched = q.trim() && momParse(q).length ? new Set(M.map(x => x.id)) : null;
  const texts = new Map(T.map(x => [x.id, x.n])), acts = new Map(A.map(x => [x.id, x])), reg = new Map(G.map(x => [x.id, x]));
  const att = momAttachIndex(F, L, R);
  MR.files = new Map(F.map(f => [f.id, f]));
  X.forEach(x => MR.files.set(x.id, { id: x.id, cat: x.cat, d: x.d, nm: x.nm, path: x.path, ext: x.ext }));
  const snip = new Map();
  for (const x of S) if (!snip.has(x.id)) snip.set(x.id, `[${x.kd === 'ocr' ? 'scan ' + x.ptt : x.kd === 'table' ? 'table' : 'text'}] ` + momSnippet(x.t, words));
  for (const x of AC) if (!snip.has(x.id)) snip.set(x.id, '[action] ' + momSnippet(x.ds, words));
  const groups = new Map();
  for (const f of F) {
    const key = f.cat + '|' + (f.no ? f.no.toUpperCase() : 'F' + f.id);
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(f);
  }
  const out = [];
  for (const mem of groups.values()) {
    const ids = mem.map(m => m.id).sort((a, b) => a - b);
    if (matched && !ids.some(i => matched.has(i))) continue;
    mem.sort((a, b) => ((/^\.docx?$/.test(a.ext) ? 0 : 1) - (/^\.docx?$/.test(b.ext) ? 0 : 1)) || a.id - b.id);
    const p = mem[0], gid = ids[0];
    const ag = ids.map(i => acts.get(i)).filter(Boolean);
    const aTot = ag.reduce((s, x) => s + x.tot, 0), aOpen = ag.reduce((s, x) => s + (x.op || 0), 0), aLate = ag.reduce((s, x) => s + (x.od || 0), 0);
    const nxt = ag.map(x => x.nx).filter(Boolean).sort()[0] || '';
    const r = reg.get(gid);
    const attSet = new Set();
    ids.forEach(i => (att.get(i) ? [...att.get(i).values()] : []).forEach(([h, t]) => { if (!ids.includes(t)) attSet.add(t); }));
    const status = r && r.st ? r.st : '';
    const auto = !status && aTot ? (aOpen ? 'Open' : 'Closed') : '';
    out.push({
      gid, view: p.id, ids, kind: p.cat, group: p.sub || '', party: p.party || (mem.find(m => m.party) || {}).party || '', date: p.d || '', no: p.no || '', name: p.nm,
      subject: momSubject(p.nm, p.no, ag[0] && ag[0].fa), files: mem.map(m => m.nm), paths: mem.map(m => m.path), exts: [...new Set(mem.map(m => (m.ext || '').replace('.', '')))].sort(),
      nFiles: mem.length, nAtt: attSet.size, aTot, aOpen, aLate, nextDue: nxt, status: status || auto, statusSet: !!status, owner: r ? r.ow || '' : '', replyDue: r ? r.rd || '' : '',
      note: r ? r.nt || '' : '', nText: ids.reduce((s, i) => s + (texts.get(i) || 0), 0), ocr: mem.some(m => m.ocr != null),
      found: ids.map(i => snip.get(i)).find(Boolean) || (matched ? 'name / number / folder' : ''),
    });
  }
  out.sort((a, b) => (b.date + b.no).localeCompare(a.date + a.no));
  MR.att = att;
  return out;
}
function momAttachments(g) {
  const found = new Map();
  for (const i of g.ids) for (const [h, t] of (MR.att.get(i) ? [...MR.att.get(i).values()] : [])) if (!g.ids.includes(t)) { if (!found.has(t)) found.set(t, new Set()); found.get(t).add(h); }
  const out = [];
  for (const [id, hs] of found) { const f = MR.files.get(id); if (f) out.push({ how: [...hs].sort().join(' + '), id, d: f.d || '', nm: f.nm }); }
  return out.sort((a, b) => (a.how.startsWith('Attachment') ? 0 : 1) - (b.how.startsWith('Attachment') ? 0 : 1) || a.d.localeCompare(b.d) || a.nm.localeCompare(b.nm));
}

/* ---------- the page ---------- */
const momRow = g => [g.status + (g.status && !g.statusSet ? ' ·' : ''), g.kind, g.date, g.date ? jstr(g.date) : '', g.no, g.party, g.subject, g.nFiles, g.nAtt || '', g.aTot ? `${g.aOpen}/${g.aTot}` : '', g.aLate || '', g.nextDue, g.replyDue, g.owner, g.note, g.found];
const MOM_COLS = ['Status', 'Kind', 'Date', 'Persian', 'No.', 'Party', 'Subject', 'Files', 'Att.', 'Actions open/all', 'Overdue', 'Next due', 'Reply due', 'Owner', 'Note', 'Found in'];

async function momRegister(el) {
  el.innerHTML = `<div class="bar">
    <span class="seg" id="rKind">${[['All', 'All'], ['MOM', 'MOM'], ['Letter', 'Letters']].map(([k, l]) => `<button data-k="${k}" class="${RF.kind === k ? 'on' : ''}">${l}</button>`).join('')}</span>
    <select id="rStatus">${['All', ...MOM_STATUSES, '(not set)'].map(x => `<option ${RF.status === x ? 'selected' : ''}>${x}</option>`).join('')}</select>
    <select id="rParty"><option>All</option></select>
    <label><input type="checkbox" id="rOpen" ${RF.open ? 'checked' : ''}> open actions</label><label><input type="checkbox" id="rLate" ${RF.late ? 'checked' : ''}> overdue</label>
    <label><input type="checkbox" id="rAtt" ${RF.att ? 'checked' : ''}> with attachments</label><label><input type="checkbox" id="rNoset" ${RF.noset ? 'checked' : ''}> no status yet</label>
    <label><input type="checkbox" id="rDates" ${RF.useDates ? 'checked' : ''}> only the picked dates</label></div>
    <div class="bar"><input id="rq" placeholder='🔎 words  "phrase"  a OR b  -without  no:  name:  text:  action:' value="${esc(RF.q)}" style="width:340px" title="Search words: safety hse = all the words; &quot;land handover&quot; = the phrase; a OR b; -draft = without; no:0617 only in the number / name; text:... only inside the files; action:... only in the action tables. Persian / Arabic spellings are found together.">
    <label><input type="checkbox" id="rIn" ${RF.inside ? 'checked' : ''}> inside the files (Word, scans, actions)</label><button class="btn" id="rGo">Search</button>
    <input id="rLive" placeholder="Filter the table ..." value="${esc(RF.live)}" style="width:170px"><span class="sp"></span><span id="rN" class="mut"></span>
    <button class="btn" id="rCsv">⇩ Table (CSV)</button><button class="btn" id="rXl">⇩ Everything (Excel)</button><button class="btn" id="rXs">⇩ Excel of the rows shown</button></div>
    <div id="rBody">${loading()}</div>`;
  const res = await api('momreg', { q: RF.q, inside: RF.inside ? 1 : 0 }).catch(e => { $('#rBody').innerHTML = errBox(e); return null; });
  if (!res) return;
  MR.groups = momBuild(res.sets, RF.q);
  MR.hl = momWords(RF.q);
  const parties = [...new Set(MR.groups.map(g => g.party).filter(Boolean))].sort();
  $('#rParty').innerHTML = '<option>All</option>' + parties.map(p => `<option ${RF.party === p ? 'selected' : ''}>${esc(p)}</option>`).join('');
  const pickSel = () => MR.groups.find(g => g.gid === RF.sel);
  const draw = () => {
    const today = D.today();
    const a = RF.useDates && S.range ? S.a : null, b = RF.useDates ? asOf() : null;
    const live = RF.live.trim().toLowerCase().split(/\s+/).filter(Boolean);
    MR.shown = MR.groups.filter(g => {
      if (RF.kind !== 'All' && g.kind !== RF.kind) return false;
      if (RF.party !== 'All' && g.party !== RF.party) return false;
      if (a && (!g.date || g.date < a)) return false;
      if (b && (!g.date || g.date > b)) return false;
      if (RF.status !== 'All' && (RF.status === '(not set)' ? g.statusSet : g.status !== RF.status)) return false;
      if (RF.open && !g.aOpen) return false;
      if (RF.late && !(g.aLate || (g.replyDue && g.replyDue < today && !['Closed', 'No action'].includes(g.status)))) return false;
      if (RF.att && !g.nAtt) return false;
      if (RF.noset && g.statusSet) return false;
      if (live.length) { const hay = momRow(g).join(' ').toLowerCase(); if (!live.every(w => hay.includes(w))) return false; }
      return true;
    });
    const late = MR.shown.filter(g => g.aLate).length, nact = MR.shown.reduce((s, g) => s + g.aOpen, 0);
    $('#rN').innerHTML = `${MR.shown.length} of ${MR.groups.length} · ${nact} open action(s)${late ? ` · <span class="down">${late} overdue</span>` : ''}`;
    $('#rBody').innerHTML = `<div class="split"><div class="tw" id="rList"><table class="t"><thead><tr>${MOM_COLS.map(c => `<th>${c}</th>`).join('')}</tr></thead><tbody>
      ${MR.shown.map(g => {
        const lt = g.aLate || (g.replyDue && g.replyDue < today && !['Closed', 'No action'].includes(g.status));
        const st = g.status ? `<span class="pill ${g.status === 'Closed' ? 'g' : g.status === 'In progress' ? 'y' : g.status === 'Open' ? 'b' : ''}">${esc(g.status)}${g.statusSet ? '' : ' ·'}</span>` : '';
        return `<tr data-id="${g.gid}" class="${RF.sel === g.gid ? 'sel' : ''}" style="cursor:pointer;${lt ? 'color:var(--bad)' : g.status === 'Closed' || g.status === 'No action' ? 'color:var(--mut)' : ''}">
          <td data-v="${esc(g.status)}">${st}</td><td>${esc(g.kind)}</td><td>${esc(g.date)}</td><td class="jd">${g.date ? jstr(g.date) : ''}</td><td>${esc(g.no)}</td><td>${esc(g.party)}</td>
          <td class="wrap" style="unicode-bidi:plaintext;min-width:260px">${esc(g.subject)}</td><td class="num">${g.nFiles}</td><td class="num">${g.nAtt || ''}</td><td class="num" data-v="${g.aOpen}">${g.aTot ? g.aOpen + '/' + g.aTot : ''}</td>
          <td class="num">${g.aLate || ''}</td><td>${esc(g.nextDue)}</td><td>${esc(g.replyDue)}</td><td>${esc(g.owner)}</td><td class="wrap">${esc(g.note)}</td><td class="wrap small" style="unicode-bidi:plaintext;min-width:240px">${hlHtml(g.found, MR.hl)}</td></tr>`;
      }).join('')}${MR.shown.length ? '' : '<tr><td colspan="16" class="empty">nothing found</td></tr>'}</tbody></table></div>
      <div class="card docview" id="oDoc"><div class="empty">Click a row to read the MOM / letter, see its attachments and the text inside.</div></div></div>`;
    $('#rList').onclick = e => { const tr = e.target.closest('tr[data-id]'); if (!tr) return; $$('tr.sel', $('#rList')).forEach(x => x.classList.remove('sel')); tr.classList.add('sel'); RF.sel = +tr.dataset.id; const g = pickSel(); if (g) showDoc(g.view, g); };
    const cur = pickSel();
    if (cur && MR.shown.includes(cur)) showDoc(cur.view, cur);
  };
  draw();
  const go = () => { RF.q = $('#rq').value; RF.inside = $('#rIn').checked; render(); };
  $('#rGo').onclick = go;
  $('#rq').onkeydown = e => { if (e.key === 'Enter') go(); };
  $('#rIn').onchange = go;
  $('#rKind').onclick = e => { const x = e.target.closest('button'); if (x) { RF.kind = x.dataset.k; $$('button', $('#rKind')).forEach(b => b.classList.toggle('on', b === x)); draw(); } };
  $('#rStatus').onchange = e => { RF.status = e.target.value; draw(); };
  $('#rParty').onchange = e => { RF.party = e.target.value; draw(); };
  for (const [id, k] of [['rOpen', 'open'], ['rLate', 'late'], ['rAtt', 'att'], ['rNoset', 'noset'], ['rDates', 'useDates']]) $('#' + id).onchange = e => { RF[k] = e.target.checked; draw(); };
  $('#rLive').oninput = e => { RF.live = e.target.value; clearTimeout(RF._t); RF._t = setTimeout(draw, 200); };
  $('#rCsv').onclick = () => csv('MOM and letters register ' + D.today(), MOM_COLS, MR.shown.map(momRow));
  $('#rXl').onclick = () => momExcel(MR.groups);
  $('#rXs').onclick = () => momExcel(MR.shown);
}

/* ---------- Excel of everything (one workbook, several sheets) ---------- */
async function momExcel(groups) {
  toast('Preparing the Excel ...');
  let full;
  try { full = (await api('momfull')).sets.map(rows); } catch (e) { toast('⚠ ' + esc(e.message), 7000); return; }
  const ids = new Set(groups.flatMap(g => g.ids)), byId = new Map();
  groups.forEach(g => g.ids.forEach(i => byId.set(i, g)));
  const fileOf = i => MR.files.get(i) || {};
  const j = d => d ? jstr(d) : '';
  const reg = groups.map(g => [g.date, j(g.date), g.kind, g.no, g.party, g.group, g.subject, g.status, g.owner, g.replyDue, g.note, g.nFiles, g.exts.join(', '), g.nAtt, g.aTot, g.aOpen, g.aLate, g.nextDue, g.nText, g.ocr ? 'yes' : '', g.files.join(' | '), g.paths[0]]);
  const acts = full[0].filter(a => ids.has(a.id)).map(a => { const g = byId.get(a.id); return [a.due || a.dt || '', j(a.due), a.dt, a.kd, a.st, a.resp, a.ds, a.sec, a.ino, g.date, g.no, g.party, a.note]; });
  const files = [];
  for (const g of groups) for (const i of g.ids) { const f = fileOf(i); files.push([f.d || '', j(f.d), f.cat, f.sub || '', f.party || '', f.no || '', f.nm, (f.ext || '').replace('.', ''), '', f.cr || '', f.ocr == null ? '' : f.ocr, '', f.path]); }
  const att = [];
  for (const g of groups) for (const x of momAttachments(g)) att.push([g.date, g.kind, g.no, g.subject, x.how, x.d, x.nm, (MR.files.get(x.id) || {}).path || '']);
  const text = full[1].filter(t => ids.has(t.id)).map(t => { const g = byId.get(t.id); return [g.date, g.no, g.party, t.kd === 'ocr' ? 'scan (OCR)' : t.kd, t.pt, t.ptt, (t.t || '').replace(/\s+/g, ' ').slice(0, 32000), fileOf(t.id).nm || '']; });
  const pr = {};
  for (const g of groups) {
    const k = g.party || '(none)', p = pr[k] || (pr[k] = [0, 0, 0, 0, 0, 0]);
    p[g.kind === 'MOM' ? 0 : 1]++; p[2] += g.aTot; p[3] += g.aOpen; p[4] += g.aLate; p[5] += ['Open', 'In progress'].includes(g.status) ? 1 : 0;
  }
  const byParty = Object.entries(pr).sort((a, b) => b[1][0] + b[1][1] - a[1][0] - a[1][1]).map(([k, v]) => [k, ...v]);
  xlsxDownload('MOM and letters - everything ' + D.today(), [
    ['Register', ['Date', 'Persian date', 'Kind', 'No.', 'Party', 'Group', 'Subject', 'Status', 'Owner', 'Reply due', 'Note', 'Files', 'Types', 'Attachments', 'Actions', 'Open actions', 'Overdue', 'Next due', 'Text rows', 'Scanned', 'File names', 'Path'], reg],
    ['Action items', ['Due', 'Persian due', 'Due text', 'Kind', 'Status', 'Responsible', 'Action', 'Section', 'Item', 'MOM date', 'MOM no.', 'Party', 'Note'], acts],
    ['Files', ['Date', 'Persian date', 'Kind', 'Group', 'Party', 'No.', 'Name', 'Type', 'KB', 'Text rows', 'OCR pages', 'Note', 'Path'], files],
    ['Attachments', ['Date', 'Kind', 'No.', 'Subject', 'How linked', 'Attachment date', 'Attachment', 'Path'], att],
    ['Full text', ['Date', 'No.', 'Party', 'Kind', 'Part', 'Title', 'Text', 'File'], text],
    ['By party', ['Party', 'MOMs', 'Letters', 'Actions', 'Open actions', 'Overdue', 'Open / in progress documents'], byParty]]);
  toast(`Excel ready: ${reg.length} MOM / letters, ${acts.length} actions, ${text.length} text rows`);
}

/* a small .xlsx writer (stored zip, inline strings) */
const CRC_T = (() => { const t = new Uint32Array(256); for (let n = 0; n < 256; n++) { let c = n; for (let k = 0; k < 8; k++) c = c & 1 ? 0xEDB88320 ^ (c >>> 1) : c >>> 1; t[n] = c >>> 0; } return t; })();
const crc32 = b => { let c = 0xFFFFFFFF; for (let i = 0; i < b.length; i++) c = CRC_T[(c ^ b[i]) & 255] ^ (c >>> 8); return (c ^ 0xFFFFFFFF) >>> 0; };
function zipStore(files) {
  const enc = new TextEncoder(), parts = [], cd = [];
  let off = 0;
  for (const [name, data] of files) {
    const nb = enc.encode(name), db = typeof data === 'string' ? enc.encode(data) : data, crc = crc32(db);
    const h = new DataView(new ArrayBuffer(30));
    h.setUint32(0, 0x04034b50, true); h.setUint16(4, 20, true); h.setUint16(6, 0x0800, true); h.setUint32(14, crc, true); h.setUint32(18, db.length, true); h.setUint32(22, db.length, true); h.setUint16(26, nb.length, true);
    parts.push(new Uint8Array(h.buffer), nb, db);
    const c = new DataView(new ArrayBuffer(46));
    c.setUint32(0, 0x02014b50, true); c.setUint16(4, 20, true); c.setUint16(6, 20, true); c.setUint16(8, 0x0800, true); c.setUint32(16, crc, true); c.setUint32(20, db.length, true); c.setUint32(24, db.length, true); c.setUint16(28, nb.length, true); c.setUint32(42, off, true);
    cd.push(new Uint8Array(c.buffer), nb);
    off += 30 + nb.length + db.length;
  }
  const cdLen = cd.reduce((s, x) => s + x.length, 0);
  const e = new DataView(new ArrayBuffer(22));
  e.setUint32(0, 0x06054b50, true); e.setUint16(8, files.length, true); e.setUint16(10, files.length, true); e.setUint32(12, cdLen, true); e.setUint32(16, off, true);
  return new Blob([...parts, ...cd, new Uint8Array(e.buffer)], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
}
function xlsxDownload(name, sheets) {
  const X = s => String(s).replace(/[\u0000-\u0008\u000B\u000C\u000E-\u001F]/g, '').replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
  const col = i => { let s = ''; for (i++; i > 0; i = Math.floor((i - 1) / 26)) s = String.fromCharCode(65 + (i - 1) % 26) + s; return s; };
  const cell = (r, i, v, hdr) => {
    const ref = col(i) + r;
    if (v == null || v === '') return '';
    const s = String(v);
    if (!hdr && /^-?\d+(\.\d+)?$/.test(s) && !(s.length > 1 && s[0] === '0' && !s.includes('.'))) return `<c r="${ref}"><v>${s}</v></c>`;
    return `<c r="${ref}" t="inlineStr"${hdr ? ' s="1"' : ''}><is><t xml:space="preserve">${X(s.slice(0, 32000))}</t></is></c>`;
  };
  const files = [
    ['[Content_Types].xml', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/><Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/><Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>' + sheets.map((s, i) => `<Override PartName="/xl/worksheets/sheet${i + 1}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>`).join('') + '</Types>'],
    ['_rels/.rels', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>'],
    ['xl/_rels/workbook.xml.rels', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">' + sheets.map((s, i) => `<Relationship Id="rId${i + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet${i + 1}.xml"/>`).join('') + `<Relationship Id="rId${sheets.length + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>`],
    ['xl/workbook.xml', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>' + sheets.map((s, i) => `<sheet name="${X(s[0])}" sheetId="${i + 1}" r:id="rId${i + 1}"/>`).join('') + '</sheets></workbook>'],
    ['xl/styles.xml', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><fonts count="2"><font><sz val="10"/><name val="Calibri"/></font><font><b/><sz val="10"/><name val="Calibri"/></font></fonts><fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills><borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs><cellXfs count="2"><xf/><xf fontId="1" applyFont="1"/></cellXfs></styleSheet>'],
  ];
  sheets.forEach(([n, head, data], k) => {
    const body = [`<row r="1">${head.map((h, i) => cell(1, i, h, true)).join('')}</row>`];
    data.forEach((r, n2) => body.push(`<row r="${n2 + 2}">${r.map((v, i) => cell(n2 + 2, i, v)).join('')}</row>`));
    files.push([`xl/worksheets/sheet${k + 1}.xml`, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><sheetData>' + body.join('') + '</sheetData></worksheet>']);
  });
  const a = document.createElement('a');
  a.href = URL.createObjectURL(zipStore(files));
  a.download = name + '.xlsx';
  a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 8000);
}
