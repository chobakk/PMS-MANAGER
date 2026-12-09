'use strict';
/* Right-click menu: what it offers depends on what is under the pointer.
   The same file is in the 3 web apps (PPC-Viewer, PMS-Desk, Access-Manager): keep the copies identical.
   CTX.items(target)  generic entries      CTX.show(event, items)  draw a menu      CTX.install({ extra, tail, skip }) */
window.CTX = (function () {
  const clean = s => String(s == null ? '' : s).replace(/[▸▾▶▼►•]/g, '').replace(/\s+/g, ' ').trim();
  const short = (s, n = 32) => s.length > n ? s.slice(0, n - 1) + '…' : s;
  const q = s => '“' + short(s) + '”';
  const seen = e => !!e && e.getClientRects().length > 0;
  const textOf = e => clean(e.innerText !== undefined ? e.innerText : e.textContent);
  const isNumText = s => /^[-+−]?[\d,]*\.?\d+\s*%?$/.test(s);
  // a cell that starts like a formula must not run when pasted / opened in Excel
  const safe = s => /^[=+\-@]/.test(s) && !isNumText(s) ? "'" + s : s;
  const tsv = m => m.map(r => r.map(v => safe(v)).join('\t')).join('\r\n');
  const csv = m => '﻿' + m.map(r => r.map(v => '"' + safe(v).replace(/"/g, '""') + '"').join(',')).join('\r\n');

  function stats(texts) {
    const full = texts.filter(s => s && s !== '-' && s !== '–'), l = full.filter(isNumText), pc = l.filter(s => s.endsWith('%')).length;
    if (l.length < 2 || l.length < full.length * 0.6) return null;      // a few numbers in a text column are not a total
    const v = l.map(s => parseFloat(s.replace(/[,%\s]/g, '').replace('−', '-'))), sum = v.reduce((a, b) => a + b, 0);
    return { n: v.length, sum: pc ? null : sum, avg: sum / v.length, min: Math.min(...v), max: Math.max(...v), pc: pc > 0 };
  }

  function say(msg, ms = 2600) {
    const d = document.createElement('div'); d.className = 'ctxsay'; d.setAttribute('role', 'status'); d.textContent = msg;
    document.querySelectorAll('.ctxsay').forEach(x => x.remove()); document.body.appendChild(d); setTimeout(() => d.remove(), ms);
  }
  function copy(text, what) {
    navigator.clipboard.writeText(text).then(() => say('✔ Copied ' + (what || q(clean(text)))), () => say('Could not copy.'));
  }
  function save(name, text) {
    const a = document.createElement('a'); a.href = URL.createObjectURL(new Blob([text], { type: 'text/csv' }));
    a.download = (name.replace(/[\\/:*?"<>|]+/g, ' ').trim() || 'table') + '.csv'; a.click(); say('⇩ Saved ' + a.download);
  }

  /* the table as a plain grid: g[row][column] = cell, merged cells repeat */
  function grid(table) {
    const g = [];
    Array.from(table.rows).forEach((tr, y) => {
      g[y] = g[y] || []; let x = 0;
      for (const c of tr.cells) {
        while (g[y][x]) x++;
        for (let i = 0; i < c.rowSpan; i++) for (let j = 0; j < c.colSpan; j++) (g[y + i] = g[y + i] || [])[x + j] = c;
        x += c.colSpan;
      }
    });
    return g;
  }
  const cellText = c => { if (!c) return ''; const i = c.querySelector('input:not([type=checkbox]),select,textarea'); return i ? clean(i.value) : textOf(c); };
  function matrix(table, g) {
    return Array.from(table.rows).map((tr, y) => !seen(tr) ? null : Array.from(g[y] || [], (c, x) => c && c !== (g[y][x - 1]) && c !== (g[y - 1] || [])[x] ? cellText(c) : '')).filter(r => r);
  }
  const isHead = tr => tr.parentElement.tagName === 'THEAD';
  const colName = (table, g, x) => [...new Set(Array.from(table.rows).map((tr, y) => isHead(tr) ? cellText(g[y][x]) : '').filter(s => s))].join(' · ');
  const isTree = table => table.classList.contains('pms') || !!table.querySelector('tbody tr.hk, tbody tr.L1');

  function cellItems(table, cell) {
    const g = grid(table), out = [];
    const y = cell ? cell.parentElement.rowIndex : -1, x = cell ? g[y].indexOf(cell) : -1;
    const title = clean(document.querySelector('#pgTitle,#ttl') ? document.querySelector('#pgTitle,#ttl').textContent : 'table');
    if (cell) {
      const v = cellText(cell), col = colName(table, g, x), head = isHead(cell.parentElement);
      if (head) {
        if (cell.onclick || getComputedStyle(cell).cursor === 'pointer') out.push({ icon: '⇅', label: 'Sort by this column', run: () => cell.click() });
      } else {
        if (v) out.push({ icon: '📋', label: 'Copy ' + q(v), run: () => copy(v) });
        const row = [...new Set(g[y])].map(cellText);
        out.push({ icon: '↔', label: 'Copy this row', run: () => copy(tsv([row]), 'the row') });
      }
      const body = () => Array.from(table.rows).map((tr, i) => ({ tr, c: g[i][x] })).filter(r => !isHead(r.tr));
      const shown = () => body().filter(r => seen(r.tr) && r.c);
      if (x >= 0 && body().length) {
        out.push({ icon: '↕', label: col ? 'Copy column ' + q(col) : 'Copy this column', run: () => copy(tsv((col ? [[col]] : []).concat(shown().map(r => [cellText(r.c)]))), 'the column') });
        // totals of a level tree would count the same quantity on every level
        const s = !isTree(table) && !/\b(id|no|phone|code|key|username|lvl|round|date|year)\b|#/i.test(col) && stats(shown().filter(r => !r.tr.matches('.tot,.sub,.grp')).map(r => cellText(r.c)));
        if (s) {
          const f = n => n.toLocaleString('en-US', { maximumFractionDigits: 2 }) + (s.pc ? '%' : '');
          out.push({ icon: 'Σ', label: s.sum === null ? `Average ${f(s.avg)}  (${s.n} numbers)` : `Sum ${f(s.sum)}  (${s.n} numbers)`,
            run: () => say(`${col || 'Column'}: ${s.sum === null ? '' : 'sum ' + f(s.sum) + ' · '}average ${f(s.avg)} · min ${f(s.min)} · max ${f(s.max)} · ${s.n} numbers`, 8000) });
        }
        if (!head && v && body().length > 1) {
          const hide = keep => () => { for (const r of body()) if (!!(r.c && cellText(r.c) === v) !== keep) r.tr.classList.add('cx-hide'); say(table.querySelectorAll('tr.cx-hide').length + ' rows hidden. Right-click the table to show them again.', 5000); };
          out.push('-', { icon: '🔽', label: 'Show only rows with ' + q(v), run: hide(true) }, { icon: '🚫', label: 'Hide rows with ' + q(v), run: hide(false) });
        }
      }
    }
    const hidden = table.querySelectorAll('tr.cx-hide');
    if (hidden.length) out.push({ icon: '👁', label: `Show all rows (${hidden.length} hidden)`, run: () => hidden.forEach(r => r.classList.remove('cx-hide')) });
    out.push('-', { icon: '▦', label: 'Copy the table (paste in Excel)', run: () => copy(tsv(matrix(table, g)), 'the table') },
      { icon: '⇩', label: 'Save the table for Excel (CSV)', run: () => save(title, csv(matrix(table, g))) });
    return out;
  }

  /* what the row itself can do: open it, and every button or link in it */
  function rowItems(cell, tr) {
    const out = [];
    if (getComputedStyle(cell).cursor === 'pointer') out.push({ icon: '↗', label: tr.classList.contains('hk') ? 'Open / close this row' : 'Open', run: () => cell.click() });
    for (const b of Array.from(tr.querySelectorAll('button, a[href], [data-go]')).slice(0, 8)) {
      const l = clean(textOf(b) || b.title);
      if (l.length > 1 && !b.disabled && !b.matches('[data-u],[data-d]') && seen(b)) out.push({ icon: '•', label: short(l, 40), run: () => b.click() });
    }
    return out;
  }

  function items(target) {
    const t = target && target.nodeType === 1 ? target : target && target.parentElement;
    if (!t) return [];
    const out = [], add = (...a) => { if (a.length) { if (out.length) out.push('-'); out.push(...a); } };
    const sel = String(getSelection() || '').trim();
    const cell = t.closest('td,th'), box = t.closest('.card,.tw,.gridw');
    let table = cell ? cell.closest('table') : t.closest('table') || (box && box.querySelectorAll('table').length === 1 ? box.querySelector('table') : null);
    const nav = t.closest('#nav a, #nav button');
    const word = clean(sel || (cell && !isHead(cell.parentElement) ? cellText(cell) : ''));
    if (sel) add({ icon: '📋', label: 'Copy the selected text', run: () => copy(sel) });
    if (nav) add({ icon: '↗', label: 'Open ' + q(textOf(nav)), run: () => nav.click() });
    if (cell && !isHead(cell.parentElement)) add(...rowItems(cell, cell.parentElement));
    const find = Array.from(document.querySelectorAll('#view input[type=search], #view input[placeholder*="earch"], #tools input[placeholder*="earch"]')).find(seen);
    if (find) {
      const f = v => () => { find.value = v; find.dispatchEvent(new Event('input', { bubbles: true })); find.dispatchEvent(new Event('change', { bubbles: true })); };
      const s = [];
      if (word && word.length <= 60 && word !== find.value) s.push({ icon: '🔍', label: 'Search this page for ' + q(word), run: f(word) });
      if (find.value) s.push({ icon: '✖', label: 'Clear the search', run: f('') });
      add(...s);
    }
    if (table) add(...cellItems(table, cell));
    if (!cell && !sel && !nav) {
      const el = t.closest('a,button,h1,h2,h3,h4,.kpi,.pill,label,li,p,.note,.mu,.mut'), v = el ? textOf(el) : '';
      if (v && v.length < 400) {
        const a = [{ icon: '📋', label: 'Copy ' + q(v), run: () => copy(v) }];
        if (el.matches('a,button') && !el.disabled) a.unshift({ icon: '↗', label: q(v), run: () => el.click() });
        add(...a);
      }
    }
    // empty space of a page: the page's own buttons
    if (!cell && !nav && !t.closest('#modal')) {
      const own = Array.from(document.querySelectorAll('#tools button, #view .bar button, #view .acts button, #view .acts2 button'))
        .filter(b => !b.disabled && seen(b) && textOf(b).length > 1 && !/^↻/.test(textOf(b)) && !b.closest('.lvbtn,.seg')).slice(0, 7);
      add(...own.map(b => ({ icon: '▸', label: short(textOf(b), 40), run: () => b.click() })));
    }
    return out;
  }

  /* drop empty, doubled and trailing separators and entries that appear twice */
  function tidy(list) {
    const out = [], had = new Set();
    for (const it of list) {
      if (!it) continue;
      if (it === '-') { if (out.length && out[out.length - 1] !== '-') out.push(it); }
      else if (!had.has(it.label)) { had.add(it.label); out.push(it); }
    }
    if (out[out.length - 1] === '-') out.pop();
    return out;
  }

  const close = () => document.querySelectorAll('.ctx').forEach(x => x.remove());
  function show(ev, list) {
    ev.preventDefault(); close(); list = tidy(list);
    if (!list.length) return;
    const m = document.createElement('div'); m.className = 'ctx'; m.setAttribute('role', 'menu');
    for (const it of list) {
      if (it === '-') { m.appendChild(document.createElement('hr')); continue; }
      const b = document.createElement('button'), i = document.createElement('span'), l = document.createElement('bdi');
      b.setAttribute('role', 'menuitem'); i.textContent = it.icon || ''; l.textContent = it.label; b.append(i, l);
      b.onclick = e => { e.stopPropagation(); close(); it.run(); };
      m.appendChild(b);
    }
    m.oncontextmenu = e => { e.preventDefault(); e.stopPropagation(); };
    m.onkeydown = e => {
      const all = Array.from(m.querySelectorAll('button')), i = all.indexOf(document.activeElement);
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') { e.preventDefault(); all[(i + (e.key === 'ArrowDown' ? 1 : i < 0 ? 0 : -1) + all.length) % all.length].focus(); }
      else if (e.key === 'Escape') { e.stopPropagation(); close(); }
    };
    document.body.appendChild(m);
    m.style.left = Math.max(4, Math.min(ev.clientX, innerWidth - m.offsetWidth - 8)) + 'px';
    m.style.top = Math.max(4, Math.min(ev.clientY, innerHeight - m.offsetHeight - 8)) + 'px';
    m.tabIndex = -1; m.focus({ preventScroll: true });
  }

  function install(o = {}) {
    document.addEventListener('contextmenu', e => {
      // text boxes keep the normal menu (cut, copy, paste, undo)
      if (e.defaultPrevented || e.target.closest('input,textarea,select,[contenteditable="true"],#login,#splash') || (o.skip && o.skip(e))) return;
      const list = tidy([...(o.extra ? o.extra(e.target) : []), '-', ...items(e.target), '-', ...(o.tail ? o.tail(e.target) : [])]);
      if (list.length) show(e, list);
    });
  }

  addEventListener('mousedown', e => { if (!e.target.closest || !e.target.closest('.ctx')) close(); }, true);
  addEventListener('scroll', e => { if (!e.target.closest || !e.target.closest('.ctx')) close(); }, true);
  addEventListener('keydown', e => { if (e.key === 'Escape') close(); });
  addEventListener('blur', close); addEventListener('resize', close);
  const st = document.createElement('style');
  st.textContent = `.ctx{position:fixed;z-index:10000;background:var(--panel,var(--p,#fff));color:var(--fg,#222);border:1px solid var(--line,var(--ln,#ccd));border-radius:12px;box-shadow:0 18px 50px rgba(0,0,0,.35);padding:5px;min-width:240px;max-width:360px;max-height:calc(100vh - 12px);overflow:auto;outline:0;animation:ctxin .09s ease-out}
.ctx button{display:flex;gap:9px;align-items:center;width:100%;text-align:start;border:0;background:transparent;color:inherit;padding:5px 10px;border-radius:7px;font:inherit;font-size:12.5px;cursor:pointer;white-space:nowrap}
.ctx button:hover,.ctx button:focus{background:rgba(43,179,163,.18);outline:0}.ctx button span{width:18px;flex:none;text-align:center}.ctx button bdi{overflow:hidden;text-overflow:ellipsis}
.ctx hr{border:0;border-top:1px solid var(--line,var(--ln,#ccd));margin:3px 6px}
.ctxsay{position:fixed;bottom:18px;left:50%;transform:translateX(-50%);z-index:10001;background:#14323a;color:#fff;padding:9px 16px;border-radius:9px;font-size:12.5px;box-shadow:0 8px 24px rgba(0,0,0,.35);max-width:90vw}
tr.cx-hide{display:none!important}
@keyframes ctxin{from{opacity:0;transform:translateY(-3px)}}`;
  document.head.appendChild(st);

  return { items, show, install, close, copy, say, clean, short, quote: q, _test: { safe, stats, grid, tidy } };
})();
