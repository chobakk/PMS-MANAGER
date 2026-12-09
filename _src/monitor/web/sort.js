'use strict';
/* click any column header of any table to sort it (click again = reverse). Grouped tables sort inside each group;
   total rows stay at the bottom. The choice is remembered per page and table, and comes back after a refresh. */

const SORT = {};                       // key -> {col, dir}
const sortKey = (tbl) => S.page + '|' + [...document.querySelectorAll('#view table.t')].indexOf(tbl) + '|' + tbl.rows[0].innerText.replace(/[▲▼]/g, '').slice(0, 60);

function cellVal(td) {
  if (!td) return null;
  const t = (td.dataset.v != null ? td.dataset.v : td.innerText).trim();
  if (t === '' || t === '–' || t === '·' || t === '-') return null;
  const n = t.replace(/[,%\s]/g, '').replace(/^\+/, '').replace(/[۰-۹]/g, c => '۰۱۲۳۴۵۶۷۸۹'.indexOf(c));
  if (/^-?\d+(\.\d+)?$/.test(n)) return parseFloat(n);
  return t.toLowerCase();
}
function cmpVals(a, b, dir) {
  if (a === null && b === null) return 0;
  if (a === null) return 1;                    // empty cells always last
  if (b === null) return -1;
  if (typeof a === 'number' && typeof b === 'number') return (a - b) * dir;
  if (typeof a === 'number') return -1 * dir;
  if (typeof b === 'number') return 1 * dir;
  return a.localeCompare(b, 'fa') * dir;
}

/* which column each header cell stands for (rowspan / colspan aware); only single-column cells sort */
function headerMap(table) {
  const grid = [], out = new Map();
  const rows = [...table.tHead.rows];
  rows.forEach((tr, r) => {
    grid[r] = grid[r] || [];
    let c = 0;
    for (const th of tr.cells) {
      while (grid[r][c]) c++;
      const rs = th.rowSpan || 1, cs = th.colSpan || 1;
      for (let i = 0; i < rs; i++) for (let j = 0; j < cs; j++) { grid[r + i] = grid[r + i] || []; grid[r + i][c + j] = th; }
      if (cs === 1) out.set(th, c);
      c += cs;
    }
  });
  return out;
}

function sortTable(table, col, dir) {
  const body = table.tBodies[0];
  if (!body) return;
  const all = [...body.rows];
  const isFixed = tr => tr.classList.contains('tot');
  const isGroup = tr => tr.classList.contains('sub') || [...tr.cells].some(td => td.classList.contains('grp'));
  const fixed = all.filter(isFixed);
  const segs = [];
  let cur = { head: null, items: [] };
  for (const tr of all) {
    if (isFixed(tr)) continue;
    if (isGroup(tr)) { segs.push(cur); cur = { head: tr, items: [] }; }
    else cur.items.push(tr);
  }
  segs.push(cur);
  const cellAt = (tr, c) => { let i = 0; for (const td of tr.cells) { const cs = td.colSpan || 1; if (c < i + cs) return cs === 1 ? td : null; i += cs; } return null; };
  const key = tr => cellVal(cellAt(tr, col));
  const sortList = l => l.map(tr => [key(tr), tr]).sort((x, y) => cmpVals(x[0], y[0], dir)).map(x => x[1]);
  const heads = segs.filter(s => s.head);
  // groups themselves follow the same column when their header row has a value in it
  if (heads.length > 1 && heads.every(s => cellAt(s.head, col))) {
    const first = segs[0].head ? null : segs.shift();
    segs.sort((x, y) => cmpVals(key(x.head), key(y.head), dir));
    if (first) segs.unshift(first);
  }
  const frag = document.createDocumentFragment();
  for (const s of segs) { if (s.head) frag.appendChild(s.head); sortList(s.items).forEach(tr => frag.appendChild(tr)); }
  fixed.forEach(tr => frag.appendChild(tr));
  body.appendChild(frag);
}

function markHeader(table, th, dir) {
  table.querySelectorAll('th .si').forEach(x => x.remove());
  const s = document.createElement('span');
  s.className = 'si';
  s.textContent = dir > 0 ? ' ▲' : ' ▼';
  th.appendChild(s);
}

function prepTable(table) {
  if (table.classList.contains('pms') || table.dataset.sortReady || !table.tHead) return;
  table.dataset.sortReady = 1;
  const map = headerMap(table);
  for (const [th] of map) { th.classList.add('sort'); th.title = (th.title ? th.title + ' · ' : '') + 'click to sort'; }
  const k = sortKey(table), st = SORT[k];
  if (st) { const th = [...map].find(([, c]) => c === st.col); if (th) { sortTable(table, st.col, st.dir); markHeader(table, th[0], st.dir); } }
}

document.addEventListener('click', e => {
  const th = e.target.closest('table.t th');
  if (!th) return;
  const table = th.closest('table');
  if (table.classList.contains('pms')) return;          // the PMS trees sort themselves (pms.js)
  const map = headerMap(table);
  if (!map.has(th)) return;
  const col = map.get(th), k = sortKey(table);
  const prev = SORT[k];
  const dir = prev && prev.col === col ? -prev.dir : (th.classList.contains('r') ? -1 : 1);   // numbers: biggest first
  SORT[k] = { col, dir };
  sortTable(table, col, dir);
  markHeader(table, th, dir);
});

/* every table that appears gets ready (and its remembered order) */
new MutationObserver(() => document.querySelectorAll('#view table.t:not([data-sort-ready])').forEach(prepTable))
  .observe(document.documentElement, { childList: true, subtree: true });

/* sortable lists (progress by unit / discipline): <div class="slist"> with a .shead of buttons data-k and .prow data-* values */
document.addEventListener('click', e => {
  const b = e.target.closest('.shead [data-k]');
  if (!b) return;
  const box = b.closest('.slist'), k = b.dataset.k;
  const dir = box.dataset.k === k ? -(+box.dataset.dir || 1) : (k === 'n' ? 1 : -1);
  box.dataset.k = k; box.dataset.dir = dir;
  const rowsL = [...box.querySelectorAll('.prow')];
  rowsL.sort((x, y) => cmpVals(k === 'n' ? x.dataset.n.toLowerCase() : +x.dataset[k], k === 'n' ? y.dataset.n.toLowerCase() : +y.dataset[k], dir)).forEach(r => box.appendChild(r));
  box.querySelectorAll('.shead [data-k]').forEach(x => x.classList.toggle('on', x === b));
  box.querySelectorAll('.shead .si').forEach(x => x.remove());
  b.insertAdjacentHTML('beforeend', `<span class="si">${dir > 0 ? ' ▲' : ' ▼'}</span>`);
});
