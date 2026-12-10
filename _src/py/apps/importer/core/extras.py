"""✨ Insights tab, Ctrl+K search, dossiers, reports, letters, toast, splash, help (2026-11-18). Data: ppc/insights.py"""
import datetime as dt, os, threading, tkinter as tk
from tkinter import ttk, filedialog, messagebox

from ppc import db
from ppc import insights as I
import app_tools as T
import docs_ui as U
import chartfx
import ui_look
from docs_ui import Panel, Window, make_tree, fill, bg, pct, jal, popup, tile, _export_rows, open_file, TEAL, ORANGE, RED, GREEN

LEVEL_COL = {'red': RED, 'amber': '#c98a00', 'green': '#2e9e4f'}


def num(v, d=2):
    x = I.f(v)
    return '' if x is None else (f'{x:,.0f}' if abs(x) >= 100 else f'{x:,.{d}f}')


# ------------------------------------------------------------------ recent + favourites (kept in the app settings)
def remember(app, kind, key, label):
    try:
        rec = [r for r in app.settings.get('recent', []) if r[:2] != [kind, key]]
        app.settings['recent'] = [[kind, key, label]] + rec[:19]
        app.store_settings()
    except Exception:
        pass


def toggle_star(app, kind, key, label):
    st = app.settings.setdefault('stars', [])
    if any(r[:2] == [kind, key] for r in st):
        app.settings['stars'] = [r for r in st if r[:2] != [kind, key]]
    else:
        st.append([kind, key, label])
    try:
        app.store_settings()
    except Exception:
        pass


def open_item(app, kind, key, label=''):
    if kind in ('Activity', 'Tag', 'Invoice line'):
        DossierWindow(app, key)
    elif kind == 'Contractor':
        ContractorDossier(app, key)
    elif kind in ('Document', 'Inside a document', 'MOM action', 'Contractor file'):
        cnt = key.startswith('c')
        fid = int(key[1:] if cnt else key)
        r = db.query(f"SELECT Path FROM doc.Files WHERE FileID = {fid}", database=I.CNT if cnt else I.MAIN)
        if r:
            open_file(r[0][0])
    remember(app, kind, key, label or key)


# ------------------------------------------------------------------ toast + splash + help
def toast(app, text, color=TEAL, ms=4500):
    try:
        w = tk.Toplevel(app)
        w.overrideredirect(True)
        w.attributes('-topmost', True)
        f = tk.Frame(w, bg=color)
        f.pack(fill='both', expand=True)
        tk.Label(f, text=text, bg=color, fg='white', font=('Segoe UI', 10, 'bold'), padx=18, pady=12, justify='left', wraplength=380).pack()
        w.update_idletasks()
        x = app.winfo_rootx() + app.winfo_width() - w.winfo_width() - 24
        y = app.winfo_rooty() + app.winfo_height() - w.winfo_height() - 40
        w.geometry(f'+{x}+{y}')
        try:
            w.attributes('-alpha', 0.0)
            for i in range(1, 11):
                w.after(i * 25, lambda a=i / 10: w.winfo_exists() and w.attributes('-alpha', a * 0.96))
        except tk.TclError:
            pass
        w.bind('<Button-1>', lambda e: w.destroy())
        w.after(ms, lambda: w.winfo_exists() and w.destroy())
    except Exception:
        pass


def splash(root):
    """a small start-up window while the main window is built; returns close()"""
    try:
        s = tk.Toplevel(root)
        s.overrideredirect(True)
        s.attributes('-topmost', True)
        W, H = 460, 200
        s.geometry(f'{W}x{H}+{(s.winfo_screenwidth() - W) // 2}+{(s.winfo_screenheight() - H) // 2}')
        c = tk.Canvas(s, width=W, height=H, highlightthickness=0, bg=TEAL)
        c.pack()
        c.create_text(W / 2, 70, text='PMS MANAGER Importer', fill='white', font=('Segoe UI', 24, 'bold'))
        c.create_text(W / 2, 108, text='Soleh Iran', fill='#d7eef5', font=('Segoe UI', 10))
        c.create_rectangle(80, 150, W - 80, 156, fill='#17576d', outline='')
        bar = c.create_rectangle(80, 150, 80, 156, fill=ORANGE, outline='')
        state = {'x': 0}

        def step():
            if not s.winfo_exists():
                return
            state['x'] = (state['x'] + 9) % (W - 160)
            c.coords(bar, 80, 150, 80 + state['x'], 156)
            s.after(30, step)
        step()
        s.update()
        return lambda: s.winfo_exists() and s.destroy()
    except Exception:
        return lambda: None


SHORTCUTS = [('Ctrl+K', 'Search everything (activities, tags, documents, text inside documents, invoices, contractors\' files)'),
             ('Ctrl+N', "Add this week's new files"), ('Ctrl+O', 'Add files'), ('Ctrl+Shift+O', 'Add folder (tables + documents found by themselves)'),
             ('Ctrl+Enter', 'Import'), ('Ctrl+P', 'Preview the selected file'), ('F5', 'Refresh the page'), ('Delete', 'Remove from the list'),
             ('Ctrl+1 … Ctrl+9', 'Go to tab 1 … 9'), ('Ctrl+D', 'Dossier of an activity / tag'), ('Ctrl+R', 'One-click report'),
             ('F1 or ?', 'This help'), ('Esc', 'Close a window')]


def help_window(app):
    w = Window(app, 'Keyboard shortcuts', '640x480')
    w.header('⌨ Keyboard shortcuts')
    for k, t in SHORTCUTS:
        r = tk.Frame(w, bg=w.BG)
        r.pack(fill='x', padx=18, pady=3)
        tk.Label(r, text=k, bg='#e9f1f5' if not w.dark else '#2a3036', fg=w.ACC, font=('Consolas', 10, 'bold'), width=16, anchor='w', padx=6).pack(side='left')
        tk.Label(r, text=t, bg=w.BG, fg=w.FG, font=('Segoe UI', 10), anchor='w').pack(side='left', padx=10)


# ------------------------------------------------------------------ Ctrl+K search
class SearchWindow(Window):
    def __init__(self, app):
        super().__init__(app, 'Search everything', '1100x640')
        self.app = app
        self.header('🔍 Search everything', 'activity ID, tag, letter / MOM number, file name, words inside documents, invoice lines')
        bar = tk.Frame(self, bg=self.BG)
        bar.pack(fill='x', padx=12)
        self.v = tk.StringVar()
        e = ttk.Entry(bar, textvariable=self.v, font=('Segoe UI', 13))
        e.pack(side='left', fill='x', expand=True, ipady=4)
        e.focus_set()
        e.bind('<Return>', lambda ev: self.go())
        e.bind('<Down>', lambda ev: (self.tree.focus_set(), self.tree.selection_set(self.tree.get_children()[:1])))
        ttk.Button(bar, text='Search', command=self.go).pack(side='left', padx=6)
        self.v_info = tk.StringVar(value='type and press Enter · double-click a result to open it · ☆ = favourite')
        tk.Label(self, textvariable=self.v_info, bg=self.BG, fg=self.MUT, anchor='w').pack(fill='x', padx=12, pady=4)
        cols = ['What', 'Code / name', 'Text', 'More']
        f, self.tree = make_tree(self, cols, {'What': 120, 'Code / name': 260, 'Text': 480, 'More': 200, '_stretch': ('Text',)}, 18)
        f.pack(fill='both', expand=True, padx=12, pady=(0, 6))
        self.tree.bind('<Double-1>', lambda ev: self.open())
        self.tree.bind('<Return>', lambda ev: self.open())
        b = tk.Frame(self, bg=self.BG)
        b.pack(fill='x', padx=12, pady=(0, 8))
        ttk.Button(b, text='Open', command=self.open).pack(side='left')
        ttk.Button(b, text='☆ Favourite', command=self.star).pack(side='left', padx=6)
        self.keys = {}
        rec = app.settings.get('stars', []) + app.settings.get('recent', [])[:10]
        if rec:
            self.show([[('☆ ' if r in app.settings.get('stars', []) else '↺ ') + r[0], r[2], '', '', r[1]] for r in rec], 'favourites and recently opened')

    def go(self):
        t = self.v.get()
        self.v_info.set('searching ...')
        bg(self, lambda: I.search(t), lambda r: self.v_info.set(str(r)[:200]) if isinstance(r, Exception) else self.show(r, f'{len(r)} result(s) for "{t}"'))

    def show(self, rows, info):
        self.keys = {}
        self.tree.delete(*self.tree.get_children())
        for n, r in enumerate(rows):
            iid = self.tree.insert('', 'end', values=r[:4], tags=('odd',) if n % 2 else ())
            self.keys[iid] = (r[0].lstrip('☆↺ '), r[4], r[1])
        self.v_info.set(info)

    def open(self):
        for i in self.tree.selection():
            k = self.keys.get(i)
            if k:
                open_item(self.app, *k)

    def star(self):
        for i in self.tree.selection():
            k = self.keys.get(i)
            if k:
                toggle_star(self.app, *k)
                toast(self.app, f'☆ {k[2]} - favourites changed', ms=1800)


# ------------------------------------------------------------------ dossiers
class DossierWindow(Window):
    def __init__(self, app, key):
        super().__init__(app, f'Dossier {key}', '1300x800')
        self.app = app
        self.header(f'📁 {key}', 'everything about this activity / tag: progress, invoices, 6M / remain / DWG tables, documents')
        self.v_info = tk.StringVar(value='collecting ...')
        top = tk.Frame(self, bg=self.BG)
        top.pack(fill='x', padx=12)
        tk.Label(top, textvariable=self.v_info, bg=self.BG, fg=self.FG, anchor='w').pack(side='left')
        ttk.Button(top, text='☆ Favourite', command=lambda: (toggle_star(app, 'Activity', key, key), toast(app, 'favourites changed', ms=1500))).pack(side='right')
        self.tiles = tk.Frame(self, bg=self.BG)
        self.tiles.pack(fill='x', padx=8, pady=6)
        self.k = {n: tile(self.tiles, t, c, self.dark) for n, t, c in (('n', 'Activities', TEAL), ('plan', 'Plan', TEAL), ('act', 'Actual', ORANGE),
                                                                        ('spi', 'SPI', '#7a5cc4'), ('inv', 'Invoice lines', '#2f8f5b'), ('docs', 'Documents', '#5b6770'))}
        nb = ttk.Notebook(self)
        nb.pack(fill='both', expand=True, padx=12, pady=(0, 10))
        spec = {'acts': ('Activities', ['Activity ID', 'Name', 'Unit', 'Unit name', 'Discipline', 'Tag', 'Plan start', 'Plan finish', 'WF', 'Plan', 'Actual', 'SPI']),
                'daily': ('Daily progress', ['Day', 'Activity ID', 'Today', 'Cumulative', 'Plan cum']),
                'inv': ('Invoices', ['Invoice', 'Sheet', 'Period to', 'Activity ID', 'This CSM', 'This approved', 'Cum approved']),
                'tables': ('6M / remain / DWG / other tables', ['Table', 'Newest week', 'Rows']),
                'docs': ('Documents & MOM', ['Kind', 'Name / text', 'Date', 'Path'])}
        self.t = {}
        for k, (title, cols) in spec.items():
            fr = ttk.Frame(nb)
            nb.add(fr, text=f' {title} ')
            f, t = make_tree(fr, cols, {c: 110 for c in cols} | {'Name': 260, 'Name / text': 520, 'Path': 300, 'Table': 360, '_stretch': ('Name', 'Name / text')}, 12)
            f.pack(fill='both', expand=True)
            self.t[k] = t
        self.t['docs'].bind('<Double-1>', lambda e: [open_file(self.t['docs'].set(i, 'Path')) for i in self.t['docs'].selection()])
        remember(app, 'Activity', key, key)
        bg(self, lambda: I.dossier(key), self.done)

    def done(self, d):
        if isinstance(d, Exception):
            self.v_info.set(f'{type(d).__name__}: {str(d)[:200]}')
            return
        A = d.get('activities', [])
        if not A:
            self.v_info.set('nothing found with this Activity ID / tag')
            return
        leaf = [a for a in A if a[13] in ('1', 'True')] or A
        self.v_info.set(f'{len(A)} activit{"y" if len(A) == 1 else "ies"} · {A[0][3]} · {A[0][4]}')
        w = sum(I.f(a[8]) or 0 for a in leaf) or 1
        self.k['n'](str(len(A)), A[0][5] or A[0][0])
        self.k['plan'](pct(sum((I.f(a[8]) or 0) * (I.f(a[9]) or 0) for a in leaf) / w), 'weighted')
        self.k['act'](pct(sum((I.f(a[8]) or 0) * (I.f(a[10]) or 0) for a in leaf) / w), 'weighted')
        spis = [I.f(a[11]) for a in leaf if I.f(a[11]) is not None]
        self.k['spi'](f'{min(spis):.2f}' if spis else '-', 'lowest')
        self.k['inv'](str(len(d.get('invoices', []))), '')
        self.k['docs'](str(len(d.get('docs', []))), '')
        fill(self.t['acts'], [a[:9] + [pct(a[9]), pct(a[10]), num(a[11])] for a in A])
        fill(self.t['daily'], [[x[0], x[1], pct(x[2]), pct(x[3]), pct(x[4])] for x in d.get('daily', [])])
        fill(self.t['inv'], [x[:4] + [num(v) for v in x[4:]] for x in d.get('invoices', [])])
        fill(self.t['tables'], d.get('tables', []))
        fill(self.t['docs'], d.get('docs', []))


class ContractorDossier(Window):
    def __init__(self, app, party):
        super().__init__(app, f'Contractor {party}', '1300x800')
        self.app, self.party = app, party
        self.header(f'🏗 {party}', 'weekly SPI, manpower, their own numbers, missing reports, open actions, letters')
        bar = tk.Frame(self, bg=self.BG)
        bar.pack(fill='x', padx=12)
        ttk.Button(bar, text='✉ Draft a letter (Persian) ...', command=lambda: LetterWindow(app, party)).pack(side='left')
        ttk.Button(bar, text='📋 Open actions to Excel ...', command=self.actions_xlsx).pack(side='left', padx=6)
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill='both', expand=True, padx=12, pady=8)
        spec = {'spi': ('Weekly SPI', ['Package', 'Week', 'Week end', 'Plan', 'Actual', 'SPI']), 'mp': ('Manpower (our PMS)', ['Day', 'Headcount']),
                'own': ('Their own numbers', ['Day', 'Manpower', 'Machinery', 'Their actual %']), 'gaps': ('Missing reports (30 days)', ['Day', 'Unit', 'What']),
                'actions': ('Open MOM actions', ['Meeting', 'Date', 'Section', 'Item', 'Description', 'Responsible', 'Due']),
                'letters': ('MOM & letters', ['Kind', 'No.', 'Name', 'Date', 'Path'])}
        self.t = {}
        for k, (title, cols) in spec.items():
            fr = ttk.Frame(self.nb)
            self.nb.add(fr, text=f' {title} ')
            f, t = make_tree(fr, cols, {c: 120 for c in cols} | {'Description': 460, 'Name': 360, 'Path': 300, '_stretch': ('Description', 'Name')}, 14)
            f.pack(fill='both', expand=True)
            self.t[k] = t
        self.t['letters'].bind('<Double-1>', lambda e: [open_file(self.t['letters'].set(i, 'Path')) for i in self.t['letters'].selection()])
        remember(app, 'Contractor', party, party)
        self.d = {}
        bg(self, lambda: I.contractor_dossier(party), self.done)

    def done(self, d):
        if isinstance(d, Exception):
            self.v_sub.set(str(d)[:200])
            return
        self.d = d
        fill(self.t['spi'], [x[:3] + [num(x[3]), num(x[4]), num(x[5])] for x in d.get('spi', [])])
        fill(self.t['mp'], [[x[0], num(x[1])] for x in d.get('mp', [])])
        fill(self.t['own'], [[x[0], num(x[1]), num(x[2]), pct(x[3])] for x in d.get('own', [])])
        fill(self.t['gaps'], [[str(v) for v in (g if isinstance(g, (list, tuple)) else [g])][:3] for g in d.get('gaps', [])])
        fill(self.t['actions'], [[str(v) for v in a][:7] for a in d.get('actions', [])])
        fill(self.t['letters'], d.get('letters', []))

    def actions_xlsx(self):
        cols = ['Meeting', 'Date', 'Section', 'Item', 'Description', 'Responsible', 'Due']
        _export_rows(self, f'{self.party} open actions', cols, [[str(v) for v in a][:7] for a in self.d.get('actions', [])])


class LetterWindow(Window):
    def __init__(self, app, party):
        super().__init__(app, f'Letter to {party}', '820x640')
        self.header(f'✉ Letter to {party}', 'a draft from missing reports and open actions - check it, then copy')
        bar = tk.Frame(self, bg=self.BG)
        bar.pack(fill='x', padx=12)
        self.v_lang = tk.StringVar(value='fa')
        for t, v in (('فارسی', 'fa'), ('English', 'en')):
            ttk.Radiobutton(bar, text=t, value=v, variable=self.v_lang, command=lambda: self.load(party)).pack(side='left', padx=4)
        ttk.Button(bar, text='Copy', command=self.copy).pack(side='right')
        self.txt = self.textbox(self)
        self.txt.pack(fill='both', expand=True, padx=12, pady=8)
        self.load(party)

    def load(self, party):
        self.txt.delete('1.0', 'end')
        self.txt.insert('end', 'writing ...')
        lang = self.v_lang.get()
        bg(self, lambda: I.letter_draft(party, lang), self.show)

    def show(self, t):
        self.txt.delete('1.0', 'end')
        self.txt.insert('end', str(t), ('rtl',) if self.v_lang.get() == 'fa' else ())

    def copy(self):
        self.clipboard_clear()
        self.clipboard_append(self.txt.get('1.0', 'end').strip())
        toast(self._root(), 'Letter copied - paste it in Word or Outlook', ms=2200)


# ------------------------------------------------------------------ the Insights tab
class TodayPanel(Panel):
    def __init__(self, parent):
        super().__init__(parent, 'Today')
        self.header('Today', 'what needs attention - click an alert or a contractor to open it')
        bar = tk.Frame(self, bg=self.BG)
        bar.pack(fill='x', padx=12)
        ttk.Button(bar, text='↻', width=3, command=self.load).pack(side='right')
        ttk.Button(bar, text='Refresh numbers from the reports', command=lambda: (self.v_sub.set('refreshing the numbers ...'), bg(self, lambda: (I.refresh_cache(log=lambda m: None), I.brief())[1], self.done))).pack(side='right', padx=6)
        ttk.Button(bar, text='🔍 Search (Ctrl+K)', command=lambda: SearchWindow(self.app)).pack(side='left')
        ttk.Button(bar, text='📄 One-click report', command=lambda: report(self.app)).pack(side='left', padx=6)
        ttk.Button(bar, text='📁 Dossier of an activity / tag ...', command=lambda: ask_dossier(self.app)).pack(side='left')
        ttk.Button(bar, text='📋 Persian summary (copy)', command=lambda: __import__('mgmt_reports').show_brief(self.app)).pack(side='left', padx=6)
        self.tiles = tk.Frame(self, bg=self.BG)
        self.tiles.pack(fill='x', padx=8, pady=8)
        self.k = {n: tile(self.tiles, t, c, self.dark) for n, t, c in (('day', 'Data date', TEAL), ('act', 'Actual', ORANGE), ('plan', 'Plan', TEAL),
                                                                        ('wk', 'Last 7 reports', '#2f8f5b'), ('mp', 'Manpower', '#7a5cc4'), ('mom', 'Open MOM actions', RED))}
        body = tk.Frame(self, bg=self.BG)
        body.pack(fill='both', expand=True, padx=12)
        left = tk.Frame(body, bg=self.BG)
        left.pack(side='left', fill='both', expand=True)
        tk.Label(left, text='Attention', bg=self.BG, fg=self.ACC, font=('Segoe UI', 12, 'bold')).pack(anchor='w')
        self.alerts = tk.Frame(left, bg=self.BG)
        self.alerts.pack(fill='x', pady=(2, 8))
        tk.Label(left, text='Top delays (click for the dossier)', bg=self.BG, fg=self.ACC, font=('Segoe UI', 12, 'bold')).pack(anchor='w')
        f, self.t_del = make_tree(left, ['Activity ID', 'Activity', 'Unit', 'Weighted variance'], {'Activity ID': 170, 'Activity': 320, 'Unit': 60,
                                                                                                  'Weighted variance': 120, '_stretch': ('Activity',)}, 6)
        f.pack(fill='both', expand=True)
        self.t_del.bind('<Double-1>', lambda e: [DossierWindow(self.app, self.t_del.set(i, 'Activity ID')) for i in self.t_del.selection()])
        right = tk.Frame(body, bg=self.BG)
        right.pack(side='left', fill='both', padx=(12, 0))
        tk.Label(right, text='Contractors (double-click)', bg=self.BG, fg=self.ACC, font=('Segoe UI', 12, 'bold')).pack(anchor='w')
        f, self.t_c = make_tree(right, ['Contractor', 'Package', 'SPI', 'Week before'], {'Contractor': 130, 'Package': 110, 'SPI': 60, 'Week before': 80}, 7)
        f.pack(fill='both', expand=True)
        self.t_c.bind('<Double-1>', lambda e: [ContractorDossier(self.app, self.t_c.set(i, 'Contractor')) for i in self.t_c.selection()])
        tk.Label(right, text='☆ Favourites  ·  ↺ recently opened', bg=self.BG, fg=self.ACC, font=('Segoe UI', 12, 'bold')).pack(anchor='w', pady=(8, 0))
        f, self.t_r = make_tree(right, ['What', 'Name'], {'What': 110, 'Name': 260}, 6)
        f.pack(fill='both', expand=True)
        self.t_r.bind('<Double-1>', lambda e: self.open_recent())
        self.after(100, self.load)

    def load(self):
        self.recent()
        if not I.cache_ready():
            self.v_sub.set('first time: copying the report numbers (a few minutes, only once) ...')
            bg(self, lambda: (I.refresh_cache(log=lambda m: None), I.brief())[1], self.done)
            return
        bg(self, I.brief, self.done)

    def recent(self):
        st, rec = self.app.settings.get('stars', []), self.app.settings.get('recent', [])
        self.rk = {}
        self.t_r.delete(*self.t_r.get_children())
        for r in st + [x for x in rec if x not in st][:12]:
            iid = self.t_r.insert('', 'end', values=(('☆ ' if r in st else '↺ ') + r[0], r[2]))
            self.rk[iid] = r

    def open_recent(self):
        for i in self.t_r.selection():
            r = self.rk.get(i)
            if r:
                open_item(self.app, *r)

    def done(self, b):
        if isinstance(b, Exception):
            self.v_sub.set(f'{type(b).__name__}: {str(b)[:200]}')
            return
        self.k['day'](jal(b.get('day')), b.get('day', ''))
        self.k['act'](pct(b.get('actual')), '')
        self.k['plan'](pct(b.get('plan')), f"gap {pct((b.get('actual') or 0) - (b.get('plan') or 0))}")
        self.k['wk'](pct((b.get('actual') or 0) - (b.get('actual_week_ago') or 0)) if b.get('actual_week_ago') is not None else '-', 'project progress')
        self.k['mp'](num(b.get('mp')), f"week before {num(b.get('mp_avg'))}")
        a = b.get('actions')
        self.k['mom'](str(a[0]) if a else '-', f'{a[1]} past due' if a else 'MOM actions not loaded')
        for w in self.alerts.winfo_children():
            w.destroy()
        for lv, t in b['alerts']:
            r = tk.Frame(self.alerts, bg=self.BG)
            r.pack(fill='x', pady=1)
            tk.Frame(r, bg=LEVEL_COL[lv], width=6).pack(side='left', fill='y')
            tk.Label(r, text='  ' + t, bg='#2a3036' if self.dark else '#f6f8fa', fg=self.FG, font=('Segoe UI', 10), anchor='w', padx=4, pady=4).pack(side='left', fill='x', expand=True)
        fill(self.t_del, [[x[0], x[1], x[2], num(x[3], 4)] for x in b.get('delays', [])])
        fill(self.t_c, [[x[0], x[1], num(x[2]), num(x[3])] for x in b.get('spi', [])])
        if any(lv == 'red' for lv, t in b['alerts']):
            toast(self.app, f"{sum(1 for lv, t in b['alerts'] if lv == 'red')} thing(s) need attention today", RED)


class ComparePanelAll(Panel):
    def __init__(self, parent):
        super().__init__(parent, 'All contractors vs us')
        self.header('⚖ All contractors vs our daily PMS', 'every contractor that sent an Excel that day, by Activity ID')
        bar = tk.Frame(self, bg=self.BG)
        bar.pack(fill='x', padx=12)
        self.day = dt.date.today() - dt.timedelta(days=1)
        ttk.Button(bar, text='◀', width=3, command=lambda: self.set(self.day - dt.timedelta(days=1))).pack(side='left')
        self.v_day = tk.StringVar()
        ttk.Label(bar, textvariable=self.v_day, font=('Segoe UI', 11, 'bold')).pack(side='left', padx=6)
        ttk.Button(bar, text='▶', width=3, command=lambda: self.set(self.day + dt.timedelta(days=1))).pack(side='left')
        ttk.Button(bar, text='Compare', command=self.load).pack(side='left', padx=8)
        self.v_info = tk.StringVar(value='pick a day and press Compare (reads their Excel of that day for every contractor)')
        tk.Label(self, textvariable=self.v_info, bg=self.BG, fg=self.MUT, anchor='w').pack(fill='x', padx=12, pady=4)
        f, self.t = make_tree(self, ['Contractor', 'Activities', 'Same', 'Differ', 'Only one side', 'Note'], {'Contractor': 140, 'Note': 520, '_stretch': ('Note',)}, 6)
        f.pack(fill='x', padx=12)
        self.t.bind('<<TreeviewSelect>>', lambda e: self.detail())
        cols = ['Activity ID', 'Activity', 'Their today', 'Our today', 'Their cum', 'Our cum', 'Their %', 'Our %']
        f, self.t2 = make_tree(self, cols, {'Activity ID': 150, 'Activity': 300, '_stretch': ('Activity',)}, 12)
        f.pack(fill='both', expand=True, padx=12, pady=6)
        self.res = []
        self.set(self.day, False)

    def set(self, d, go=True):
        self.day = d
        self.v_day.set(f'{d}  ({jal(d.isoformat())})')
        if go:
            self.load()

    def load(self):
        self.v_info.set('reading ...')
        d = self.day
        bg(self, lambda: I.compare_all(d), self.done)

    def done(self, r):
        if isinstance(r, Exception):
            self.v_info.set(str(r)[:200])
            return
        self.res = r
        self.v_info.set(f'{len(r)} contractor(s) sent an Excel on {self.day}' if r else f'no contractor Excel in the library for {self.day}')
        fill(self.t, [[x[0], x[1], x[2], x[3], x[4], x[5][:200]] for x in r])

    def detail(self):
        sel = self.t.selection()
        if not sel:
            return
        x = self.res[self.t.index(sel[0])]
        fill(self.t2, [[d[1], d[2], num(d[3]), num(d[4]), num(d[5]), num(d[6]), pct(d[7]), pct(d[8])] for d in x[6]])


class ForecastPanel(Panel):
    def __init__(self, parent):
        super().__init__(parent, 'Forecast')
        self.header('Forecast', 'when does the project finish at the recent pace?')
        self.tiles = tk.Frame(self, bg=self.BG)
        self.tiles.pack(fill='x', padx=8, pady=6)
        self.k = {n: tile(self.tiles, t, c, self.dark) for n, t, c in (('now', 'Actual now', ORANGE), ('pf', 'Plan finish', TEAL),
                                                                        (30, 'At 30-day pace', '#7a5cc4'), (90, 'At 90-day pace', '#2f8f5b'),
                                                                        (180, 'At 180-day pace', '#5b6770'), ('need', 'Needed per week', RED))}
        self.cv = tk.Canvas(self, bg=self.BG, highlightthickness=0)
        self.cv.pack(fill='both', expand=True, padx=12, pady=8)
        self.cv.bind('<Configure>', lambda e: self.draw())
        self.fc = None
        self.zoom = chartfx.Zoom(self.cv, self._full, self.draw, lambda: (50, 20))
        bg(self, I.forecast, self.done)

    def _full(self):
        fc = self.fc
        if not fc or not fc.get('curve'):
            return None
        end = max([fc['curve'][-1][0]] + [r[1] for r in fc['rates'].values() if r[1]])
        return fc['curve'][0][0].toordinal(), end.toordinal()

    def done(self, fc):
        if isinstance(fc, Exception) or not fc:
            self.v_sub.set(str(fc)[:200] if fc else 'not enough data')
            return
        self.fc = fc
        self.k['now'](pct(fc['actual']), f"plan {pct(fc['plan'])}")
        self.k['pf'](jal(fc['plan_finish'].isoformat()), fc['plan_finish'].isoformat())
        for n in (30, 90, 180):
            r = fc['rates'].get(n)
            self.k[n](jal(r[1].isoformat()) if r and r[1] else 'never', f'{r[0] * 7:.2%} / week' if r else '')
        self.k['need'](f"{fc['needed_rate'] * 7:.2%}", 'to finish on plan')
        self.zoom.view = None
        self._grown = False
        self.draw()

    def draw(self, frac=None):
        c, fc = self.cv, self.fc
        if frac is None and fc and not getattr(self, '_grown', True):
            self._grown = True
            return chartfx.grow(c, self.draw)
        frac = 1.0 if frac is None else frac
        c.delete('all')
        if not fc:
            return
        P = ui_look.chart_pal(self)
        c.configure(bg=P['bg'])
        w, h = max(c.winfo_width(), 300), max(c.winfo_height(), 200)
        L, R, T_, B = 50, 20, 20, 30
        rows = fc['curve']
        a0, a1 = self.zoom.get() or self._full()
        span = max(a1 - a0, 1)
        X = lambda d: L + (w - L - R) * (d.toordinal() - a0) / span
        Y = lambda v: h - B - (h - B - T_) * (v or 0)
        xmax = L + (w - L - R) * frac
        pl = [v for d, p, a in rows if p is not None and X(d) <= xmax for v in (X(d), Y(p))]
        ac = [v for d, p, a in rows if a is not None and X(d) <= xmax for v in (X(d), Y(a))]
        if len(pl) > 3:
            c.create_line(*pl, fill=P['plan'], width=2)
        if len(ac) > 3:
            c.create_line(*ac, fill=P['act'], width=3)
        if frac >= 1:
            for n, col in ((30, '#9b7fe0' if self.dark else '#7a5cc4'), (90, '#5cc27f' if self.dark else '#2f8f5b'), (180, '#aab4bc' if self.dark else '#5b6770')):
                r = fc['rates'].get(n)
                if r and r[1]:
                    c.create_line(X(fc['day']), Y(fc['actual']), X(r[1]), Y(1), fill=col, dash=(5, 3), width=2)
                    c.create_text(X(r[1]), Y(1) - 8, text=f'{n}d: {jal(r[1].isoformat())}', fill=col, font=('Segoe UI', 8, 'bold'))
        c.create_rectangle(0, 0, L - 1, h, fill=P['bg'], outline='')
        c.create_rectangle(w - R + 1, 0, w, h, fill=P['bg'], outline='')
        for i in range(5):
            y = Y(i / 4)
            c.create_line(L, y, w - R, y, fill=P['grid'], tags='grid')
            c.create_text(L - 6, y, text=f'{i * 25}%', anchor='e', fill=P['axis'], font=('Segoe UI', 8))
        c.tag_lower('grid')
        d0, d1 = dt.date.fromordinal(int(a0)), dt.date.fromordinal(int(a1))
        if span > 1000:
            ticks = [dt.date(y, 1, 1) for y in range(d0.year, d1.year + 2)]
            lab = lambda d: str(d.year)
        else:
            every = 3 if span > 400 else 1
            ticks, m = [], dt.date(d0.year, d0.month, 1)
            while m <= d1:
                if (m.month - 1) % every == 0:
                    ticks.append(m)
                m = dt.date(m.year + (m.month == 12), m.month % 12 + 1, 1)
            lab = lambda d: d.strftime('%b %Y') + '\n' + jal(d.isoformat())[:7]
        for d in ticks:
            if d0 <= d <= d1:
                c.create_text(X(d), h - B + 4, text=lab(d), fill=P['axis'], font=('Segoe UI', 7), anchor='n', justify='center')
        c.create_text(w - R, 4, text=self.zoom.hint(), anchor='ne', fill=P['axis'], font=('Segoe UI', 7))


class ProductivityPanel(Panel):
    def __init__(self, parent):
        super().__init__(parent, 'Productivity')
        self.header('⚙ Productivity', 'progress gained per 1,000 man-days (project per week; contractors over the last 4 weeks)')
        self.cv = tk.Canvas(self, height=240, bg=self.BG, highlightthickness=0)
        self.cv.pack(fill='x', padx=12, pady=6)
        self.cv.bind('<Configure>', lambda e: self.draw())
        self.zoom = chartfx.Zoom(self.cv, lambda: (0, len([x for x in self.p if x[3] is not None])) if len([x for x in self.p if x[3] is not None]) > 2 else None,
                                 self.draw, lambda: (40, 20), min_span=3)
        f, self.t = make_tree(self, ['Week', 'Progress gained', 'Man-days', 'Per 1,000 man-days'], {'Week': 120}, 8)
        f.pack(fill='both', expand=True, padx=12)
        f, self.t2 = make_tree(self, ['Contractor', 'Progress (4 weeks)', 'Man-days (4 weeks)', 'Per 1,000 man-days'], {'Contractor': 160}, 6)
        f.pack(fill='both', expand=True, padx=12, pady=6)
        self.p = []
        bg(self, I.productivity, self.done)

    def done(self, r):
        if isinstance(r, Exception):
            self.v_sub.set(str(r)[:200])
            return
        self.p, con = r
        fill(self.t, [[w, pct(g, 3), num(md), num(x, 4)] for w, g, md, x in self.p])
        fill(self.t2, [[c, num(g, 4), num(md), num(x, 4)] for c, g, md, x in con])
        self.zoom.view = None
        self._grown = False
        self.draw()

    def draw(self, frac=None):
        c = self.cv
        if frac is None and self.p and not getattr(self, '_grown', True):
            self._grown = True
            return chartfx.grow(c, self.draw)
        frac = 1.0 if frac is None else frac
        c.delete('all')
        Pal = ui_look.chart_pal(self)
        c.configure(bg=Pal['bg'])
        P = [x for x in self.p if x[3] is not None]
        if not P:
            return
        v = self.zoom.view
        if v:
            P = P[int(v[0]):int(round(v[1]))] or P
        w, h = max(c.winfo_width(), 300), 240
        top = max(x[3] for x in P) or 1
        bw = (w - 60) / len(P)
        for i, (wk, g, md, x) in enumerate(P):
            x0 = 40 + i * bw
            y = h - 30 - (h - 50) * max(x, 0) / top * frac
            c.create_rectangle(x0 + 3, y, x0 + bw - 3, h - 30, fill=Pal['plan'] if x >= 0 else RED, outline='')
            c.create_text(x0 + bw / 2, h - 18, text=jal(wk)[5:], fill=Pal['axis'], font=('Segoe UI', 8))
            if frac >= 1:
                c.create_text(x0 + bw / 2, y - 8, text=f'{x:.3f}', fill=Pal['axis'], font=('Segoe UI', 7))
        c.create_text(w - 20, 4, text=self.zoom.hint(), anchor='ne', fill=Pal['axis'], font=('Segoe UI', 7))


class SixMPanel(Panel):
    def __init__(self, parent):
        super().__init__(parent, '6M tracking')
        self.header('📅 6 Month Plan tracking', "the newest 6M plan's activities against our daily PMS - most behind first (double-click: dossier)")
        cols = ['Activity ID', 'Activity', 'Unit', 'Discipline', 'Tag', 'Plan', 'Actual', 'SPI', 'Plan finish']
        f, self.t = make_tree(self, cols, {'Activity ID': 160, 'Activity': 300, '_stretch': ('Activity',)}, 22)
        f.pack(fill='both', expand=True, padx=12, pady=6)
        self.t.bind('<Double-1>', lambda e: [DossierWindow(self.app, self.t.set(i, 'Activity ID')) for i in self.t.selection()])
        ttk.Button(self, text='Export to Excel ...', command=lambda: _export_rows(self, '6M tracking', cols, self.rows)).pack(anchor='w', padx=12, pady=(0, 8))
        self.rows = []
        bg(self, I.sixm_tracking, self.done)

    def done(self, r):
        if isinstance(r, Exception):
            self.v_sub.set(str(r)[:200])
            return
        wk, rows = r
        self.v_sub.set(f'6M plan of week {wk} ({jal(wk)}) - {len(rows)} activities linked to our PMS' if wk else 'no 6M plan loaded')
        self.rows = [x[:5] + [pct(x[5]), pct(x[6]), num(x[7]), x[8]] for x in rows]
        fill(self.t, self.rows)


class RemainPanel(Panel):
    def __init__(self, parent):
        super().__init__(parent, 'Remain & holds')
        self.header('🔁 Remain & holds - this week vs last week', 'what was added, what was closed, what changed')
        self.box = tk.Frame(self, bg=self.BG)
        self.box.pack(fill='both', expand=True, padx=12, pady=6)
        bg(self, I.remain_hold, self.done)

    def done(self, r):
        if isinstance(r, Exception):
            self.v_sub.set(str(r)[:200])
            return
        for name, d in r.items():
            lf = ttk.LabelFrame(self.box, text=f' {name} ', padding=6)
            lf.pack(side='left', fill='both', expand=True, padx=4)
            if not d:
                ttk.Label(lf, text='not loaded').pack()
                continue
            ttk.Label(lf, text=f"weeks {' vs '.join(d['weeks'])}: {d.get('n_new', 0)} now, {d.get('n_old', 0)} before", font=('Segoe UI', 9, 'bold')).pack(anchor='w')
            nb = ttk.Notebook(lf)
            nb.pack(fill='both', expand=True)
            for lab, rows in ((f"＋ added ({len(d['added'])})", [[x.replace('|', '  ·  ')] for x in d['added']]),
                              (f"✓ gone ({len(d['gone'])})", [[x.replace('|', '  ·  ')] for x in d['gone']]),
                              (f"Δ changed ({len(d['changed'])})", [[k.replace('|', '  ·  '), pct(a), pct(b)] for k, a, b in d['changed']])):
                fr = ttk.Frame(nb)
                nb.add(fr, text=lab)
                cols = ['Item'] + (['Before', 'Now'] if lab.startswith('Δ') else [])
                f, t = make_tree(fr, cols, {'Item': 520, '_stretch': ('Item',)}, 14)
                f.pack(fill='both', expand=True)
                fill(t, rows)


class HealthPanel(Panel):
    def __init__(self, parent):
        super().__init__(parent, 'Database health')
        self.header('🩺 Database health', 'size, tables, empty tables, missing days, duplicate files, backups')
        bar = tk.Frame(self, bg=self.BG)
        bar.pack(fill='x', padx=12)
        ttk.Button(bar, text='💾 Back up the database now', command=self.backup).pack(side='left')
        ttk.Button(bar, text='↻', width=3, command=self.load).pack(side='right')
        self.tiles = tk.Frame(self, bg=self.BG)
        self.tiles.pack(fill='x', padx=8, pady=6)
        self.k = {n: tile(self.tiles, t, c, self.dark) for n, t, c in (('size', 'Main database', TEAL), ('cnt', 'Contractor database', '#2f8f5b'),
                                                                        ('miss', 'Missing days', ORANGE), ('dup', 'Duplicate files', '#7a5cc4'),
                                                                        ('bk', 'Last backup', RED))}
        pw = tk.Frame(self, bg=self.BG)
        pw.pack(fill='both', expand=True, padx=12, pady=6)
        f, self.t1 = make_tree(pw, ['Schema', 'Rows', 'Tables'], {'Schema': 120}, 14)
        f.pack(side='left', fill='both', expand=True)
        f, self.t2 = make_tree(pw, ['Newest loads', 'Type', 'File'], {'Newest loads': 140, 'File': 340, '_stretch': ('File',)}, 14)
        f.pack(side='left', fill='both', expand=True, padx=8)
        self.txt = self.textbox(pw, height=10, width=40)
        self.txt.pack(side='left', fill='both', expand=True)
        self.load()

    def load(self):
        bg(self, I.health, self.done)

    def done(self, h):
        if isinstance(h, Exception):
            self.v_sub.set(str(h)[:200])
            return
        self.k['size'](f"{h['size_mb']:,} MB", db.DATABASE)
        self.k['cnt'](f"{h['cnt_mb']:,} MB", I.CNT)
        self.k['miss'](str(len(h['missing_days'])), 'days without daily PMS')
        self.k['dup'](str(h['dup_extra']), f"extra copies in {h['dup_groups']} groups")
        self.k['bk'](h['last_backup'][0] if h['last_backup'] else 'never', (h['last_backup'][1][-40:] if h['last_backup'] else 'press Back up'))
        fill(self.t1, [[x[0], f'{int(x[1]):,}', x[2]] for x in h['schemas']])
        fill(self.t2, h['loads'])
        self.txt.delete('1.0', 'end')
        self.txt.insert('end', 'Empty tables\n', 'h2')
        self.txt.insert('end', ('\n'.join(h['empty']) or 'none') + '\n')
        self.txt.insert('end', 'Days without daily PMS\n', 'h2')
        self.txt.insert('end', (', '.join(h['missing_days']) or 'none') + '\n')

    def backup(self):
        if not messagebox.askyesno('Back up', f'Make a full backup of {db.DATABASE} now (in SQL Server\'s own backup folder)?\nIt can take a few minutes.', parent=self):
            return
        toast(self.app, 'Backup started ...')
        bg(self, I.backup, lambda r: (messagebox.showerror('Backup', str(r)[:400], parent=self) if isinstance(r, Exception)
                                       else (toast(self.app, f'Backup done:\n{r}', GREEN, 7000), self.load())))


class ReportsPanel(Panel):
    def __init__(self, parent):
        super().__init__(parent, 'Reports & letters')
        self.header('📄 Reports & letters', 'one-click report, letters to contractors, open actions for the meeting')
        g = tk.Frame(self, bg=self.BG)
        g.pack(fill='x', padx=12, pady=10)
        P = lambda text, cmd, col=TEAL: __import__('__main__').pill(g, text, cmd, col) if hasattr(__import__('__main__'), 'pill') else ttk.Button(g, text=text, command=cmd)
        P('📄 Report (web page / PDF)', lambda: report(self.app)).pack(side='left', padx=4)
        P('📊 Report (Excel)', lambda: report(self.app, 'xlsx')).pack(side='left', padx=4)
        P('✉ Letter to a contractor', self.letter, ORANGE).pack(side='left', padx=4)
        P('📋 Open actions for the meeting', self.actions, '#5b6770').pack(side='left', padx=4)
        P('🏗 Contractor dossier', self.dossier, '#5b6770').pack(side='left', padx=4)
        tk.Label(self, text='The web-page report opens in your browser: Ctrl+P → "Save as PDF" makes the PDF.', bg=self.BG, fg=self.MUT).pack(anchor='w', padx=14)

    def party(self, title):
        from tkinter import simpledialog
        parts = ['Soleh Iran', 'Farjud-Sekaf', 'Ehdas', 'Exir Sanaat', 'IGC']
        return simpledialog.askstring(title, 'Contractor (' + ', '.join(parts) + '):', initialvalue=parts[0], parent=self)

    def letter(self):
        p = self.party('Letter')
        if p:
            LetterWindow(self.app, p)

    def dossier(self):
        p = self.party('Dossier')
        if p:
            ContractorDossier(self.app, p)

    def actions(self):
        from ppc import features as F
        p = self.party('Open actions (leave empty for all)')
        if p is None:
            return
        cols = ['Meeting', 'Date', 'Section', 'Item', 'Description', 'Responsible', 'Due']
        bg(self, lambda: F.actions('open', party=p or None), lambda r: messagebox.showerror('Actions', str(r)) if isinstance(r, Exception)
           else _export_rows(self, f'open actions {p or "all"}', cols, [[str(v) for v in a][:7] for a in r]))


def report(app, kind='html'):
    if kind == 'html':
        p = os.path.join(os.environ.get('TMP') or __import__('tempfile').gettempdir(), f'PPC report {dt.date.today()}.html')
        toast(app, 'Making the report ...', ms=2500)
        bg(app, lambda: I.report_html(p), lambda r: messagebox.showerror('Report', str(r)[:400]) if isinstance(r, Exception) else os.startfile(r))
    else:
        p = filedialog.asksaveasfilename(defaultextension='.xlsx', initialfile=f'PPC report {dt.date.today()}.xlsx', filetypes=[('Excel', '*.xlsx')])
        if p:
            toast(app, 'Making the report ...', ms=2500)
            bg(app, lambda: I.report_xlsx(p), lambda r: messagebox.showerror('Report', str(r)[:400]) if isinstance(r, Exception) else os.startfile(r))


def ask_dossier(app):
    from tkinter import simpledialog
    k = simpledialog.askstring('Dossier', 'Activity ID or tag (e.g. V-5202):', parent=app)
    if k:
        DossierWindow(app, k.strip())


PAGES = [(' Today ', TodayPanel), (' ⚖ All contractors vs us ', ComparePanelAll), (' Forecast ', ForecastPanel),
         (' ⚙ Productivity ', ProductivityPanel), (' 📅 6M tracking ', SixMPanel), (' 🔁 Remain & holds ', RemainPanel),
         (' 📄 Reports & letters ', ReportsPanel), (' 🩺 Database health ', HealthPanel)]


# ------------------------------------------------------------------ plugins (plugins\*.py: each has install(api))
HOOKS = {'page': [], 'menu': [], 'startup': [], 'after_import': [], 'home_card': []}


class PluginAPI:
    """what a plugin may use:  add_page(title, PanelClass)  -> a page in ✨ Insights
                                add_menu(label, fn(app))    -> Tools > More ...
                                on_startup(fn(app))         -> 3 s after the window shows
                                after_import(fn(app, jobs, ok, bad, log))  -> background thread after every import run
       helpers: extras (this module: toast, Panel, make_tree, fill, bg, tile ...), insights (ppc.insights), db"""
    def __init__(self, name):
        self.name = name

    def add_page(self, title, cls):
        HOOKS['page'].append((title, cls))

    def add_menu(self, label, fn):
        HOOKS['menu'].append((label, fn))

    def on_startup(self, fn):
        HOOKS['startup'].append(fn)

    def after_import(self, fn):
        HOOKS['after_import'].append(fn)


def load_plugins():
    import importlib.util, glob, traceback
    here = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'plugins')
    for fp in sorted(glob.glob(os.path.join(here, '*.py'))):
        name = os.path.splitext(os.path.basename(fp))[0]
        if name.startswith('_'):
            continue
        try:
            spec = importlib.util.spec_from_file_location('plugins.' + name, fp)
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            mod.install(PluginAPI(name))
        except Exception:
            print(f'plugin {name} not loaded:')
            traceback.print_exc()


def run_after_import(app, jobs, ok, bad, log):
    for fn in HOOKS['after_import']:
        try:
            fn(app, jobs, ok, bad, log)
        except Exception as e:
            log(f'note: {getattr(fn, "__module__", "plugin")}: {type(e).__name__}: {str(e)[:200]}')


def insights_tab(parent):
    fr = ttk.Frame(parent)
    nb = ttk.Notebook(fr)
    nb.pack(fill='both', expand=True)
    holders = []
    for title, cls in PAGES + HOOKS['page']:
        h = ttk.Frame(nb)
        nb.add(h, text=title)
        holders.append([h, cls, None])

    def changed(e=None):
        for x in holders:
            if nb.select() == str(x[0]) and x[2] is None:
                x[2] = x[1](x[0])
                x[2].pack(fill='both', expand=True)
    nb.bind('<<NotebookTabChanged>>', changed)
    fr.nb = nb
    return fr


def install(app):
    """the ✨ Insights tab (first after Home), keys, help, toast on import done, sidebar look"""
    load_plugins()
    app.tab_insights = None      # the ✨ Insights tab was removed 2026-11-25
    k = app.bind_all
    k('<Control-k>', lambda e: SearchWindow(app))
    k('<Control-K>', lambda e: SearchWindow(app))
    k('<Control-d>', lambda e: ask_dossier(app))
    k('<Control-r>', lambda e: report(app))
    k('<F1>', lambda e: help_window(app))
    k('<question>', lambda e: help_window(app) if not isinstance(e.widget, (tk.Entry, ttk.Entry, tk.Text, ttk.Combobox)) else None)
    for i in range(1, 10):
        k(f'<Control-Key-{i}>', lambda e, i=i: app.nb.select(app.nb.tabs()[i - 1]) if len(app.nb.tabs()) >= i else None)
    # Persian text: a nicer font when one is installed
    try:      # the app's own copy of Vazirmatn (assets\fonts), loaded only for this program - nothing installed in Windows
        import ctypes, glob
        for fp in glob.glob(os.path.join(os.path.dirname(os.path.abspath(__file__)), 'assets', 'fonts', '*.ttf')):
            ctypes.windll.gdi32.AddFontResourceExW(fp, 0x10, 0)
    except Exception:
        pass
    try:
        import tkinter.font as tkf
        fams = set(tkf.families(app))
        for fam in ('Vazirmatn', 'Vazir', 'IRANSans', 'Sahel'):
            if fam in fams:
                app.option_add('*Text.font', (fam, 10))
                U.FA_FONT = fam
                break
    except Exception:
        pass
    # 2026-11-24: Reports menu (monthly PowerPoint, export everything, Persian summary); Persian + dark for later windows / tabs
    try:
        import mgmt_reports
        mgmt_reports.add_menu(app, app.nametowidget(app.cget('menu')))
    except Exception as e:
        print('Reports menu:', e)
    try:
        ui_look.install(app)
    except Exception as e:
        print('ui_look:', e)
    # plugin menus and start-up hooks
    if HOOKS['menu']:
        try:
            more = tk.Menu(app, tearoff=0)
            for label, fn in HOOKS['menu']:
                more.add_command(label=label, command=lambda fn=fn: fn(app))
            app.nametowidget(app.cget('menu')).add_cascade(label='More', menu=more)
        except Exception as e:
            print('plugin menu:', e)
    for fn in HOOKS['startup']:
        app.after(3000, lambda fn=fn: _safe(fn, app))


def _safe(fn, *a):
    try:
        fn(*a)
    except Exception as e:
        print('plugin start-up:', e)
