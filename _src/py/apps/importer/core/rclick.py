"""Right-click menu of the importer: what it offers depends on the widget under the pointer (added 2026-11-28).
site_access.attach() calls fill() for every pop-up menu, also the ones a window already has."""
import csv
import re
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

_NUM = re.compile(r'^[-+]?[\d,]*\.?\d+\s*%?$')

_NOSUM = re.compile(r'\b(id|no|phone|code|key|username|lvl|round|date|year)\b|#', re.I)


def short(s, n=34):
    s = ' '.join(str(s).split())
    return s if len(s) <= n else s[:n - 1] + '…'


def safe(v):
    """one cell for the clipboard / CSV: no line breaks, and text that starts like a formula must not run in Excel"""
    s = ' '.join(str(v).split())
    return "'" + s if s[:1] in ('=', '+', '-', '@') and not _NUM.match(s) else s


def tsv(rows):
    return '\r\n'.join('\t'.join(safe(v) for v in r) for r in rows)


def summary(values):
    """(count, sum, average, min, max) of the numbers of a column; None when there are fewer than two or they are %"""
    full = [str(v).strip() for v in values if str(v).strip() not in ('', '-', '–')]
    nums = [v for v in full if _NUM.match(v)]
    if len(nums) < 2 or len(nums) < len(full) * 0.6 or any(s.endswith('%') for s in nums):
        return None
    x = [float(s.replace(',', '')) for s in nums]
    return len(x), sum(x), sum(x) / len(x), min(x), max(x)


def _clip(w, text):
    w.clipboard_clear()
    w.clipboard_append(text)


def _add(m, label, cmd, on=True):
    m.add_command(label=label, command=cmd, state='normal' if on else 'disabled')


def _sep(m):
    end = m.index('end')
    if end is not None and m.type(end) != 'separator':
        m.add_separator()


# ------------------------------------------------------------------ tables
def _all_rows(t, parent=''):
    for i in t.get_children(parent):
        yield i
        yield from _all_rows(t, i)


def table_data(t):
    """(column ids, headings, row ids) as the table shows them now"""
    show = str(t.cget('show'))
    cols = [str(c) for c in t['displaycolumns']]
    if cols == ['#all']:
        cols = [str(c) for c in t['columns']]
    if 'tree' in show:
        cols = ['#0'] + cols
    return cols, [str(t.heading(c, 'text')) for c in cols], list(_all_rows(t))


def _vals(t, row, cols):
    return [t.item(row, 'text') if c == '#0' else t.set(row, c) for c in cols]


def _double_click(t, x, y):
    for when in (1000, 1060):
        t.event_generate('<Button-1>', x=x, y=y, time=when)
        t.event_generate('<ButtonRelease-1>', x=x, y=y, time=when + 20)


def _table(app, m, t, x_root, y_root):
    x, y = x_root - t.winfo_rootx(), y_root - t.winfo_rooty()
    cols, heads, rows = table_data(t)
    if not cols:
        return
    n = t.identify_column(x)
    n = int(n[1:] or 0) if n.startswith('#') else 0
    ci = n if 'tree' in str(t.cget('show')) else n - 1
    col = cols[ci] if 0 <= ci < len(cols) else None
    row = t.identify_row(y)
    heading = t.identify_region(x, y) == 'heading'
    if row and row not in t.selection() and str(t.cget('selectmode')) != 'none':
        t.selection_set(row)
    sel = list(t.selection())

    def copy_rows(ids, head=False):
        _clip(t, tsv(([heads] if head else []) + [_vals(t, i, cols) for i in ids]))

    if row and col:
        v = _vals(t, row, [col])[0]
        if str(v).strip():
            _add(m, f'📋 Copy “{short(v)}”', lambda: _clip(t, str(v)))
    if sel:
        _add(m, f'↔ Copy the selected rows ({len(sel)})' if len(sel) > 1 else '↔ Copy this row', lambda: copy_rows(sel))
    if col and rows:
        name = heads[ci] or 'this column'
        values = [_vals(t, i, [col])[0] for i in rows]
        if heading and t.heading(col, 'command'):
            cmd = t.heading(col, 'command')
            _add(m, f'⇅ Sort by “{short(name)}”', lambda: t.tk.call(cmd))
        _add(m, f'↕ Copy column “{short(name)}”', lambda: _clip(t, tsv([[name]] + [[v] for v in values])))
        s = None if _NOSUM.search(name) else summary(values)
        if s:
            text = f'{name}\n\nSum  {s[1]:,.2f}\nAverage  {s[2]:,.2f}\nMinimum  {s[3]:,.2f}\nMaximum  {s[4]:,.2f}\n\n{s[0]} numbers'
            _add(m, f'Σ Sum {s[1]:,.2f}  ({s[0]} numbers)', lambda: messagebox.showinfo('Column', text, parent=t.winfo_toplevel()))
    _sep(m)
    if row and t.bind('<Double-1>'):
        _add(m, '↗ Open  (double-click)', lambda: _double_click(t, x, y))
    if rows and str(t.cget('selectmode')) == 'extended':
        _add(m, f'☑ Select all ({len(rows)})', lambda: t.selection_set(rows))
    if any(t.get_children(i) for i in t.get_children('')):
        _add(m, '▾ Expand all', lambda: [t.item(i, open=True) for i in rows])
        _add(m, '▸ Collapse all', lambda: [t.item(i, open=False) for i in rows])
    _add(m, '▦ Copy the table (paste in Excel)', lambda: copy_rows(rows, True), bool(rows))

    def save():
        path = filedialog.asksaveasfilename(parent=t.winfo_toplevel(), defaultextension='.csv', filetypes=[('Excel CSV', '*.csv')], initialfile='table.csv')
        if not path:
            return
        try:
            with open(path, 'w', newline='', encoding='utf-8-sig') as f:
                w = csv.writer(f)
                w.writerow([safe(h) for h in heads])
                w.writerows([safe(v) for v in _vals(t, i, cols)] for i in rows)
        except OSError as e:
            messagebox.showerror('Not saved', str(e), parent=t.winfo_toplevel())

    _add(m, '⇩ Save the table for Excel (CSV) ...', save, bool(rows))


# ------------------------------------------------------------------ text boxes
def _text(m, w):
    editable = str(w.cget('state')) == 'normal'
    has = bool(w.tag_ranges('sel'))
    if editable:
        _add(m, '✂ Cut', lambda: w.event_generate('<<Cut>>'), has)
    _add(m, '📋 Copy', lambda: w.event_generate('<<Copy>>'), has)
    if editable:
        _add(m, '📥 Paste', lambda: (w.focus_set(), w.event_generate('<<Paste>>')))
        if int(w.cget('undo') or 0):
            _add(m, '↶ Undo', lambda: w.event_generate('<<Undo>>'))
    _sep(m)
    _add(m, '☑ Select all', lambda: (w.focus_set(), w.tag_add('sel', '1.0', 'end-1c')))
    _add(m, '▦ Copy everything', lambda: _clip(w, w.get('1.0', 'end-1c')))

    def save():
        path = filedialog.asksaveasfilename(parent=w.winfo_toplevel(), defaultextension='.txt', filetypes=[('Text', '*.txt')])
        if not path:
            return
        try:
            with open(path, 'w', encoding='utf-8-sig') as f:
                f.write(w.get('1.0', 'end-1c'))
        except OSError as e:
            messagebox.showerror('Not saved', str(e), parent=w.winfo_toplevel())

    _add(m, '⇩ Save as a text file ...', save)


def _entry(m, w):
    state = str(w.cget('state'))
    editable = state == 'normal'
    secret = bool(str(w.cget('show')))
    has = bool(w.selection_present())
    on = state != 'disabled'
    _add(m, '✂ Cut', lambda: w.event_generate('<<Cut>>'), editable and has and not secret)
    _add(m, '📋 Copy', lambda: w.event_generate('<<Copy>>') if w.selection_present() else _clip(w, w.get()), on and not secret and bool(w.get()))
    _add(m, '📥 Paste', lambda: (w.focus_set(), w.event_generate('<<Paste>>')), editable)
    _sep(m)
    _add(m, '☑ Select all', lambda: (w.focus_set(), w.selection_range(0, 'end')), on and bool(w.get()))
    _add(m, '✖ Clear', lambda: w.delete(0, 'end'), editable and bool(w.get()))


def _listbox(m, w):
    sel = w.curselection()
    items = w.get(0, 'end')
    _add(m, '📋 Copy the selected', lambda: _clip(w, '\r\n'.join(str(w.get(i)) for i in sel)), bool(sel))
    _add(m, '▦ Copy the whole list', lambda: _clip(w, '\r\n'.join(map(str, items))), bool(items))
    if str(w.cget('selectmode')) in ('multiple', 'extended'):
        _add(m, '☑ Select all', lambda: (w.selection_set(0, 'end'), w.event_generate('<<ListboxSelect>>')), bool(items))
        _add(m, '☐ Clear the selection', lambda: (w.selection_clear(0, 'end'), w.event_generate('<<ListboxSelect>>')), bool(sel))


# ------------------------------------------------------------------ the buttons around the pointer, the tabs
def _buttons(w):
    for c in w.winfo_children():
        if isinstance(c, tk.Toplevel) or not c.winfo_ismapped():
            continue
        if isinstance(c, (ttk.Button, tk.Button)):
            yield c
        else:
            yield from _buttons(c)


def nearby_buttons(w, levels):
    """the buttons of the smallest area around the widget that has any"""
    for _ in range(levels):
        if w is None:
            break
        found = [b for b in _buttons(w) if str(b.cget('text')).strip() and str(b.cget('state')) != 'disabled']
        if found:
            return found[:10]
        if isinstance(w, (tk.Tk, tk.Toplevel)) or w.master is None or isinstance(w.master, ttk.Notebook):
            break
        w = w.master
    return []


def fill(app, m, w, x_root, y_root, own=False):
    """add to menu m what fits widget w. own = the window already built this menu, only the general entries are added"""
    if isinstance(w, ttk.Treeview):
        _sep(m)
        _table(app, m, w, x_root, y_root)
    elif isinstance(w, tk.Text):
        _sep(m)
        _text(m, w)
    elif isinstance(w, (tk.Entry, ttk.Entry)):          # ttk.Combobox and Spinbox are entries too
        _sep(m)
        _entry(m, w)
    elif isinstance(w, tk.Listbox):
        _sep(m)
        _listbox(m, w)
    else:
        try:
            text = str(w.cget('text')).strip()
        except tk.TclError:
            text = ''
        if text and not isinstance(w, (ttk.Button, tk.Button)):
            _sep(m)
            _add(m, f'📋 Copy “{short(text)}”', lambda: _clip(w, text))
    if own or isinstance(w, (tk.Entry, ttk.Entry)):
        return
    buttons = nearby_buttons(w, 3 if isinstance(w, (ttk.Treeview, tk.Text, tk.Listbox)) else 2)
    if buttons:
        _sep(m)
        for b in buttons:
            _add(m, '▸ ' + short(b.cget('text'), 44), b.invoke)
    nb = getattr(app, 'nb', None)
    if w.winfo_toplevel() is app and nb is not None:
        _sep(m)
        go = tk.Menu(m, tearoff=0)
        for t in nb.tabs():
            if str(nb.tab(t, 'state')) != 'hidden':
                go.add_command(label=str(nb.tab(t, 'text')).strip(), command=lambda t=t: nb.select(t))
        m.add_cascade(label='➜ Go to', menu=go)
        if hasattr(app, 'refresh_current'):
            _add(m, '↻ Refresh this page  (F5)', app.refresh_current)
