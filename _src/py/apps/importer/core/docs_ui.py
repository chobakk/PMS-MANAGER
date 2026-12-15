"""Document windows of the PMS MANAGER Importer (added 2026-11-18)

    MOM & Letters      every MOM / letter / land handover / interface minute, by date, number, party; read a MOM in the
                       window (Word text and tables), open the signed PDF, see the files linked to it
    Invoices (WPA)     every invoice: CSM claim vs employer approval vs our daily PMS on the period end, per activity
    Contractors        the contractors' own daily files (separate database PPC_Soleh_Docs): pick a day, see each
                       contractor's Excel + signed PDF of that day, a month map of what came in, the Excel inside
    Document library   everything else (weekly reports, heavy lift, remain, 6 month plan, holds, remain analysis,
                       monthly reports, presentations, planning, contracts ...), searchable, exportable
    Update the library new / changed files of the shares into the two libraries (ppc/docindex.py)
"""
import datetime as dt, os, re, shutil, subprocess, threading, time, tkinter as tk
from tkinter import ttk, filedialog, messagebox

from ppc import db
from ppc import docindex as DI
import app_tools as T

TEAL, ORANGE, GREEN, RED, GREY = '#1f6f8b', '#e8542b', '#0a7a0a', '#c00000', '#9aa4ad'
EXCEL_EXT = ('.xlsx', '.xlsm', '.xlsb', '.xls')
ICON = {'.pdf': '📕', '.xlsx': '📗', '.xlsm': '📗', '.xlsb': '📗', '.xls': '📗', '.docx': '📘', '.doc': '📘',
        '.pptx': '📙', '.ppt': '📙', '.jpg': '🖼', '.jpeg': '🖼', '.png': '🖼', '.tif': '🖼'}
TYPES = [('All types', None), ('PDF', ('.pdf',)), ('Excel', EXCEL_EXT), ('Word', ('.docx', '.doc')),
         ('PowerPoint', ('.pptx', '.ppt')), ('Pictures', ('.jpg', '.jpeg', '.png', '.tif'))]
CAT_LABEL = {'MOM': 'MOM', 'Letter': 'Letter', 'Template': 'Blank format', 'Invoice': 'Invoice (WPA)',
             'WeeklyReport': 'Weekly report', 'DailyReport': 'Daily report', 'MonthlyReport': 'Monthly report',
             'Presentation': 'Presentation', 'SubcontractorReport': 'Subcontractor report', 'ReportOther': 'Other report',
             'Office': 'Office', 'ContractorDaily': 'Contractor daily', 'ContractorOther': 'Contractor other'}
TOPIC_LABEL = {'HeavyLift': 'Heavy lift', 'RemainAnalysis': 'Remain analysis', 'Remain': 'Remain', 'SixMonthPlan': '6 Month plan',
               'Hold': 'Holds', 'DWGStatus': 'DWG status', 'AnchorBolt': 'Anchor bolt', 'Manpower': 'Manpower',
               'Concrete': 'Concrete', 'Piling': 'Piling', 'Mobilization': 'Mobilization', 'Procurement': 'Procurement',
               'SCurve': 'S-curve', 'Punch': 'Punch list', 'Invoice': 'Invoice'}
FA = re.compile(r'[\u0600-\u06ff]')
FA_FONT = None          # set by extras.install when Vazirmatn / IRANSans is available


# ------------------------------------------------------------------ helpers
def jal(d):
    return T.jalali(d) if d and d not in ('NULL', '') else ''


def both(d):
    return f'{d}  ({jal(d)})' if d and d not in ('NULL', '') else ''


def nn(v):
    return '' if v in (None, 'NULL') else v


def pct(v, digits=2):
    try:
        return f'{float(v) * 100:.{digits}f}%'
    except (TypeError, ValueError):
        return ''


def open_file(path):
    if not os.path.exists(path):
        messagebox.showwarning('Not found', f'The file is not there any more (or its drive is not connected):\n\n{path}')
        return
    os.startfile(path)


def show_in_folder(path):
    if os.path.exists(path):
        subprocess.Popen(['explorer', '/select,', os.path.normpath(path)])
    elif os.path.isdir(os.path.dirname(path)):
        os.startfile(os.path.dirname(path))
    else:
        messagebox.showwarning('Not found', f'The folder is not reachable:\n\n{os.path.dirname(path)}')


def make_tree(parent, cols, widths=None, height=12, anchors=None):
    f = ttk.Frame(parent)
    t = ttk.Treeview(f, columns=[c for c in cols], show='headings', height=height, selectmode='extended')
    for i, c in enumerate(cols):
        t.heading(c, text=c, command=lambda c=c: sort_tree(t, c))
        t.column(c, width=(widths or {}).get(c, 110), anchor=(anchors or {}).get(c, 'w'), stretch=c in ((widths or {}).get('_stretch') or ()))
    ys = ttk.Scrollbar(f, orient='vertical', command=t.yview)
    xs = ttk.Scrollbar(f, orient='horizontal', command=t.xview)
    t.configure(yscrollcommand=ys.set, xscrollcommand=xs.set)
    t.grid(row=0, column=0, sticky='nsew')
    ys.grid(row=0, column=1, sticky='ns')
    xs.grid(row=1, column=0, sticky='ew')
    f.rowconfigure(0, weight=1)
    f.columnconfigure(0, weight=1)
    t.tag_configure('odd', background=_odd())
    return f, t


def _odd():
    try:
        import __main__
        return getattr(__main__, 'ODD_BG', ['#e9f1f5'])[0]
    except Exception:
        return '#e9f1f5'


def sort_tree(t, col):
    rows = [(t.set(i, col), i) for i in t.get_children('')]
    rev = getattr(t, '_rev', {}).get(col, False)

    def key(v):
        s = v[0].replace('%', '').replace(',', '')
        try:
            return (0, float(s), '')
        except ValueError:
            return (1, 0, v[0].lower())
    rows.sort(key=key, reverse=rev)
    for n, (_, i) in enumerate(rows):
        t.move(i, '', n)
        t.item(i, tags=('odd',) if n % 2 else ())
    t._rev = dict(getattr(t, '_rev', {}), **{col: not rev})


def fill(t, rows, iids=None):
    t.delete(*t.get_children())
    for n, r in enumerate(rows):
        t.insert('', 'end', iid=iids[n] if iids else None, values=r, tags=('odd',) if n % 2 else ())


def theme_of(w):
    try:
        return w._root().settings.get('theme', 'light')
    except Exception:
        return 'light'


def pick_dates(parent, start, end, on_apply, days_fn=None, range_mode=True, title='Pick dates'):
    import datepicker
    datepicker.use_theme(theme_of(parent))

    def mm():
        ds = sorted(days_fn()) if days_fn else []
        return (ds[0], ds[-1]) if ds else (None, None)
    return datepicker.DateRangePicker(parent, start, end, on_apply, range_mode=range_mode, min_max=mm,
                                      data_days=days_fn, title=title)


def bg(win, fn, done, *a):
    """fn(*a) in the background, done(result) in the window (via the app's queue)"""
    app = win._root()
    if hasattr(app, 'bg'):
        app.bg(fn, lambda r: done(r) if win.winfo_exists() else None, *a)
        return

    def work():
        try:
            r = fn(*a)
        except Exception as e:
            r = e
        win.after(0, lambda: done(r))
    threading.Thread(target=work, daemon=True).start()


def lib_ready(database):
    try:
        return int(db.query("SELECT CASE WHEN OBJECT_ID('doc.Files') IS NULL THEN 0 ELSE 1 END", database=database)[0][0]) == 1
    except Exception:
        return False


class _Look:
    def _look(self, parent):
        self.app = parent._root()
        self.dark = theme_of(parent) == 'dark'
        self.BG = '#1f2428' if self.dark else '#ffffff'
        self.FG = '#e6e6e6' if self.dark else '#222222'
        self.MUT = '#9aa4ad' if self.dark else '#666666'
        self.ACC = '#6cb6d9' if self.dark else TEAL
        self.configure(bg=self.BG)
        try:      # 2026-11-25: Persian texts / dark colours for this page or window once it is built (ui_look.py)
            import ui_look
            ui_look.later(self)
        except Exception:
            pass

    def header(self, text, sub=''):
        f = tk.Frame(self, bg=self.BG)
        f.pack(fill='x', padx=12, pady=(10, 2))
        tk.Label(f, text=text, font=('Segoe UI', 15, 'bold'), fg=self.ACC, bg=self.BG).pack(side='left')
        self.v_sub = tk.StringVar(value=sub)
        tk.Label(f, textvariable=self.v_sub, font=('Segoe UI', 9), fg=self.MUT, bg=self.BG).pack(side='left', padx=12, pady=(6, 0))
        tk.Frame(self, height=2, bg=ORANGE).pack(fill='x', padx=12, pady=(0, 6))
        return f

    def textbox(self, parent, **kw):
        t = tk.Text(parent, wrap='word', relief='flat', padx=12, pady=10, bg='#2a3036' if self.dark else '#fbfcfd',
                    fg=self.FG, insertbackground=self.FG, font=('Segoe UI', 10), **kw)
        t.tag_configure('h1', font=('Segoe UI', 14, 'bold'), foreground=self.ACC, spacing3=4)
        t.tag_configure('h2', font=('Segoe UI', 11, 'bold'), foreground=ORANGE, spacing1=8, spacing3=3)
        t.tag_configure('meta', font=('Segoe UI', 9), foreground=self.MUT, spacing3=2)
        t.tag_configure('rtl', justify='right', font=(FA_FONT, 11) if FA_FONT else None)      # Vazirmatn when loaded
        t.tag_configure('tbl', font=('Segoe UI', 9), lmargin1=18, lmargin2=18, spacing1=1)
        t.tag_configure('hit', background='#ffe08a', foreground='#222')
        return t


class Window(_Look, tk.Toplevel):
    """a sized, themed top-level window (dialogs)"""
    def __init__(self, parent, title, size='1250x760'):
        tk.Toplevel.__init__(self, parent)
        self.title(title)
        self.geometry(size)
        self.minsize(700, 420)
        self._look(parent)
        self.bind('<Escape>', lambda e: self.destroy())


class Panel(_Look, tk.Frame):
    """the same pages as a tab of the main window (Home / Progress / Analysis style)"""
    def __init__(self, parent, title, size=None):
        tk.Frame.__init__(self, parent)
        self.name = title
        self._look(parent)

    def title(self, *a):
        return self.name


def popup(parent, title, make, size='1250x760'):
    """a panel in its own window"""
    w = Window(parent, title, size)
    p = make(w)
    p.pack(fill='both', expand=True)
    return p


# ------------------------------------------------------------------ the content of one file
class ContentPane(ttk.Frame):
    """right side: what the file is, its linked files, and what is inside (Excel sheets / Word text)"""
    def __init__(self, parent, win, database):
        super().__init__(parent)
        self.win, self.database = win, database
        self.cur = None
        top = ttk.Frame(self)
        top.pack(fill='x')
        self.b_open = ttk.Button(top, text='Open the file', command=lambda: self.cur and open_file(self.cur['Path']))
        self.b_open.pack(side='left', padx=(0, 4))
        ttk.Button(top, text='Show in folder', command=lambda: self.cur and show_in_folder(self.cur['Path'])).pack(side='left', padx=4)
        ttk.Button(top, text='Export what is inside to Excel ...', command=self.export_content).pack(side='left', padx=4)
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill='both', expand=True, pady=(6, 0))
        # reading view
        rf = ttk.Frame(self.nb)
        self.txt = win.textbox(rf)
        sb = ttk.Scrollbar(rf, command=self.txt.yview)
        self.txt.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        self.txt.pack(fill='both', expand=True)
        self.nb.add(rf, text=' Read ')
        # sheets
        sf = ttk.Frame(self.nb)
        bar = ttk.Frame(sf)
        bar.pack(fill='x', pady=3)
        ttk.Label(bar, text='Sheet').pack(side='left', padx=(2, 4))
        self.v_sheet = tk.StringVar()
        self.cb_sheet = ttk.Combobox(bar, textvariable=self.v_sheet, state='readonly', width=40)
        self.cb_sheet.pack(side='left')
        self.cb_sheet.bind('<<ComboboxSelected>>', lambda e: self.load_sheet())
        self.v_sinfo = tk.StringVar()
        ttk.Label(bar, textvariable=self.v_sinfo, foreground=GREY).pack(side='left', padx=8)
        self.grid_holder = ttk.Frame(sf)
        self.grid_holder.pack(fill='both', expand=True)
        self.nb.add(sf, text=' Excel sheets ')
        # links
        lf = ttk.Frame(self.nb)
        f, self.links = make_tree(lf, ['How', 'Date', 'Name', 'Folder'], {'How': 120, 'Date': 150, 'Name': 330, 'Folder': 400}, 10)
        f.pack(fill='both', expand=True)
        self.links.bind('<Double-1>', lambda e: self.open_link())
        ttk.Label(lf, text='Double-click opens the file. Same number = the Word and signed PDF of one MOM / letter; '
                  'Same day = a contractor\'s Excel and its signed PDF.', foreground=GREY).pack(anchor='w', pady=3)
        lb = ttk.Frame(lf)
        lb.pack(fill='x')
        ttk.Button(lb, text='Open all', command=self.open_all_links).pack(side='left', padx=(0, 4))
        ttk.Button(lb, text='Copy this file + all of them to a folder ...', command=self.copy_bundle).pack(side='left', padx=4)
        self.nb.add(lf, text=' Linked files ')
        self.link_paths = {}
        self.hl = []                      # words to mark in the reading view (the search words)

    def show(self, fid):
        self._tok = tok = getattr(self, '_tok', 0) + 1
        bg(self.win, self._fetch, lambda r: self._shown(r) if tok == self._tok else None, fid)

    def _fetch(self, fid):
        q = lambda s: db.query(s, database=self.database)
        cols = ['FileID', 'Category', 'SubCategory', 'Party', 'Unit', 'Topic', 'Path', 'Name', 'Ext', 'SizeKB',
                'CONVERT(varchar(10), DocDate, 23)', 'DateSource', 'DocNo', 'CONVERT(varchar(10), WeekDate, 23)', 'ContentOf',
                'ContentRows', 'ContentNote', 'CONVERT(varchar(16), Modified, 120)']
        r = q(f"SELECT {', '.join(cols)} FROM doc.Files WHERE FileID = {int(fid)}")
        if not r:
            return None
        keys = ['FileID', 'Category', 'SubCategory', 'Party', 'Unit', 'Topic', 'Path', 'Name', 'Ext', 'SizeKB', 'DocDate',
                'DateSource', 'DocNo', 'WeekDate', 'ContentOf', 'ContentRows', 'ContentNote', 'Modified']
        info = {k: (None if v == 'NULL' else v) for k, v in zip(keys, r[0])}
        owner = info['ContentOf'] or info['FileID']
        info['sheets'] = [x[0] for x in q(f"SELECT Sheet FROM doc.Sheet WHERE FileID = {owner} GROUP BY Sheet ORDER BY MIN(RowNo), Sheet")] \
            if info['Ext'] in EXCEL_EXT else []
        info['text'] = q(f"SELECT Part, ISNULL(PartTitle, ''), Kind, REPLACE(REPLACE(Text, CHAR(10), ' '), CHAR(9), ' ') FROM doc.Text "
                         f"WHERE FileID = {owner} ORDER BY ISNULL(Seq, Part * 1000), Part") if info['Ext'] in ('.docx', '.pptx', '.pdf') else []
        info['links'] = q("SELECT DISTINCT l.Kind, CONVERT(varchar(10), f.DocDate, 23), f.Name, f.Folder, f.Path, f.FileID FROM doc.Link l "
                          f"JOIN doc.Files f ON f.FileID = l.ToFileID WHERE l.FileID = {int(fid)} AND f.Missing = 0 ORDER BY 1, 2")
        info['owner'] = owner
        info['attach'] = []
        if info['Category'] in ('MOM', 'Letter') and self.database == DI.MAIN_DB:
            try:
                from ppc import momdata
                ids = {int(fid)} | {int(x[5]) for x in info['links'] if x[0] in ('SameNumber', 'SameName')}
                info['attach'] = momdata.attachments(sorted(ids))
            except Exception:
                info['attach'] = []
        return info

    def _shown(self, info):
        if isinstance(info, Exception) or not info:
            return
        self.cur = info
        t = self.txt
        t.configure(state='normal')
        t.delete('1.0', 'end')
        title = os.path.splitext(info['Name'])[0]
        t.insert('end', title + '\n', ('h1', 'rtl') if FA.search(title) else ('h1',))
        meta = [f"{CAT_LABEL.get(info['Category'], info['Category'])}" + (f" · {info['SubCategory']}" if info['SubCategory'] else '')]
        if info['DocDate']:
            meta.append(f"Date {both(info['DocDate'])}" + ('' if info['DateSource'] in ('name', 'folder', 'folders') else f"  [{info['DateSource']}]"))
        if info['DocNo']:
            meta.append(f"No. {info['DocNo']}")
        if info['Party']:
            meta.append(f"Party {info['Party']}")
        if info['Unit']:
            meta.append(info['Unit'])
        if info['WeekDate']:
            meta.append(f"Weekly meeting {both(info['WeekDate'])}")
        t.insert('end', '   ·   '.join(meta) + '\n', 'meta')
        t.insert('end', f"{info['Path']}\nsaved {info['Modified']}, {int(info['SizeKB'] or 0):,} KB\n", 'meta')
        if info['text'] and info['Ext'] == '.pdf':
            t.insert('end', '\nText read from the scan (OCR - check against the PDF):\n', 'h2')
            for part, ptitle, kind, text in info['text']:
                t.insert('end', f'{ptitle}\n', 'meta')
                t.insert('end', text.strip() + '\n', ('rtl',) if FA.search(text) else ())
        elif info['text']:
            last = None
            for part, ptitle, kind, text in info['text']:
                if ptitle and ptitle != last:
                    t.insert('end', ptitle + '\n', ('h2', 'rtl') if FA.search(ptitle) else ('h2',))
                    last = ptitle
                if not text.strip():
                    continue
                tags = ('tbl',) if kind == 'table' else ()
                line = ('•  ' if kind == 'table' else '') + text.strip()
                t.insert('end', line + '\n', tags + (('rtl',) if FA.search(line) else ()))
        elif info['Ext'] == '.pdf':
            t.insert('end', '\nThis is a PDF (often the signed scan). Press "Open the file" to read it.\n', 'h2')
            words = [x for x in info['links'] if x[2].lower().endswith(('.docx', '.xlsx', '.xlsb', '.xlsm'))]
            if words:
                t.insert('end', 'Its Word / Excel version is in "Linked files":\n', 'meta')
                for x in words[:6]:
                    t.insert('end', f'   {ICON.get(os.path.splitext(x[2])[1].lower(), "")} {x[2]}\n', 'meta')
        elif info['sheets']:
            t.insert('end', f"\nExcel with {len(info['sheets'])} sheet(s): " + ', '.join(info['sheets'][:30]) +
                     '\nSee the "Excel sheets" tab.\n', 'meta')
        elif info['Ext'] in EXCEL_EXT + ('.docx', '.pptx'):
            t.insert('end', '\n' + (info['ContentNote'] or 'What is inside is not loaded yet (Import files tab > Add folder).') + '\n', 'meta')
        t.configure(state='disabled')
        self.cb_sheet.configure(values=info['sheets'])
        self.v_sheet.set(info['sheets'][0] if info['sheets'] else '')
        for w in self.grid_holder.winfo_children():
            w.destroy()
        self.v_sinfo.set('')
        if info['sheets']:
            self.load_sheet()
        self.link_paths = {}
        links = [(k, d, n, f, p, i) for k, d, n, f, p, i in info['links']]
        have = {x[4] for x in links}
        for how, fid, d, name, folder, path, ext in info.get('attach', []):
            if path not in have:
                links.append(('📎 ' + how, d, name, folder, path, fid))
        fill(self.links, [(k, both(d), n, f) for k, d, n, f, p, i in links])
        for iid, x in zip(self.links.get_children(), links):
            self.link_paths[iid] = x[4]
        self.nb.tab(2, text=(f' 📎 Attachments & linked ({len(links)}) ' if info.get('attach') else f' Linked files ({len(links)}) '))
        self.mark_words()
        self.nb.select(1 if info['sheets'] and not info['text'] else 0)

    def load_sheet(self):
        if not self.cur or not self.v_sheet.get():
            return
        owner, sheet = self.cur['owner'], self.v_sheet.get()
        cols = ', '.join(f'C{i}' for i in range(1, DI.NCOL + 1))
        bg(self.win, lambda: db.query(f"SELECT RowNo, {cols} FROM doc.Sheet WHERE FileID = {owner} AND Sheet = {db.lit(sheet)} ORDER BY RowNo",
                                      database=self.database), self._sheet_rows)

    def _sheet_rows(self, rows):
        for w in self.grid_holder.winfo_children():
            w.destroy()
        if isinstance(rows, Exception):
            return
        rows = [[('' if v == 'NULL' else v) for v in r] for r in rows]
        used = [i for i in range(1, DI.NCOL + 1) if any(r[i] for r in rows)]
        from app_tools import _colname
        names = ['Row'] + [_colname(i - 1) for i in used]
        f, tr = make_tree(self.grid_holder, names, dict({'Row': 50}, **{n: 120 for n in names[1:]}), 20)
        f.pack(fill='both', expand=True)
        fill(tr, [[r[0]] + [r[i] for i in used] for r in rows])
        self.v_sinfo.set(f'{len(rows)} rows, {len(used)} columns' + (f'  (kept: first {DI.MAXROWS} rows)' if len(rows) >= DI.MAXROWS else ''))

    def open_link(self):
        for i in self.links.selection():
            open_file(self.link_paths.get(i, ''))

    def open_all_links(self):
        for i in self.links.get_children()[:15]:
            open_file(self.link_paths.get(i, ''))

    def copy_bundle(self):
        if not self.cur:
            return
        d = filedialog.askdirectory(title='Copy this file and its attachments / linked files to ...', parent=self.win)
        if not d:
            return
        paths = [self.cur['Path']] + [self.link_paths[i] for i in self.links.get_children() if i in self.link_paths]

        def work():
            n = 0
            for p in dict.fromkeys(paths):
                if os.path.exists(p):
                    dst, k = os.path.join(d, os.path.basename(p)), 1
                    while os.path.exists(dst):
                        b, e = os.path.splitext(os.path.basename(p))
                        dst, k = os.path.join(d, f'{b} ({k}){e}'), k + 1
                    shutil.copy2(p, dst)
                    n += 1
            return n
        bg(self.win, work, lambda n: messagebox.showerror('Copy', str(n)) if isinstance(n, Exception) else (messagebox.showinfo('Copy', f'{n} file(s) copied.'), os.startfile(d)))

    def mark_words(self):
        """mark the search words in the reading view and jump to the first one"""
        t = self.txt
        t.tag_remove('hit', '1.0', 'end')
        first = None
        try:
            from ppc import momdata
            vs = [v for w in self.hl for v in momdata.variants(w)]
        except Exception:
            vs = list(self.hl)
        for v in vs:
            pos = '1.0'
            while True:
                pos = t.search(v, pos, 'end', nocase=True)
                if not pos:
                    break
                end = f'{pos}+{len(v)}c'
                t.tag_add('hit', pos, end)
                if first is None or t.compare(pos, '<', first):
                    first = pos
                pos = end
        if first:
            t.see(first)

    def export_content(self):
        if not self.cur:
            return
        info = self.cur
        if not info['sheets'] and not info['text']:
            messagebox.showinfo('Export', 'Nothing inside this file is in the library (PDF / picture): use "Open the file".')
            return
        p = filedialog.asksaveasfilename(defaultextension='.xlsx', initialfile=os.path.splitext(info['Name'])[0] + ' (from library).xlsx',
                                         filetypes=[('Excel', '*.xlsx')], parent=self.win)
        if not p:
            return

        def work():
            sheets = []
            if info['sheets']:
                cols = ', '.join(f'C{i}' for i in range(1, DI.NCOL + 1))
                for s in info['sheets']:
                    rows = db.query(f"SELECT {cols} FROM doc.Sheet WHERE FileID = {info['owner']} AND Sheet = {db.lit(s)} ORDER BY RowNo",
                                    database=self.database)
                    rows = [[('' if v == 'NULL' else v) for v in r] for r in rows]
                    sheets.append((s, [T._colname(i) for i in range(DI.NCOL)], rows))
            else:
                sheets.append(('Text', ['Part', 'Title', 'Kind', 'Text'], info['text']))
            T.rows_to_xlsx_multi(p, sheets)
            return p
        bg(self.win, work, lambda r: messagebox.showerror('Export', str(r)) if isinstance(r, Exception) else os.startfile(r))


# ------------------------------------------------------------------ the library / MOM window
class LibraryWindow(Panel):
    """search the library; preset = dict(cats=[...], topic=..., title=..., database=...)"""
    def __init__(self, parent, title='Document library', cats=None, topic=None, database=None, kinds=None, sub='', kind0='All'):
        self.kind0 = kind0
        super().__init__(parent, title)
        self.database = database or DI.MAIN_DB
        self.cats, self.topic0, self.kinds = cats, topic, kinds
        self.rng = (None, None)
        self.paths = {}
        self.header(title, sub)
        if not lib_ready(self.database):
            ttk.Label(self, text='Nothing loaded yet: Import files tab > Add folder (the folder of the documents), then Import.', foreground=RED,
                      font=('Segoe UI', 11)).pack(pady=30)
            return
        self.build()
        self.after(100, self.load_choices)

    # filters ----------------------------------------------------------
    def build(self):
        bar = ttk.Frame(self)
        bar.pack(fill='x', padx=12)
        r1 = ttk.Frame(bar)
        r1.pack(fill='x', pady=2)
        self.v_kind = tk.StringVar(value=self.kind0)
        if self.kinds:
            for lab in ['All'] + [k for k, _ in self.kinds]:
                ttk.Radiobutton(r1, text=lab, value=lab, variable=self.v_kind, command=self.load_choices).pack(side='left', padx=(0, 10))
            ttk.Separator(r1, orient='vertical').pack(side='left', fill='y', padx=6)
        ttk.Button(r1, text='📅 Dates ...', command=self.pick).pack(side='left')
        self.v_rng = tk.StringVar(value='any date')
        ttk.Label(r1, textvariable=self.v_rng, foreground=self.ACC).pack(side='left', padx=6)
        ttk.Button(r1, text='✕', width=3, command=lambda: self.set_rng(None, None)).pack(side='left')
        ttk.Label(r1, text='   Party').pack(side='left')
        self.v_party = tk.StringVar(value='All')
        self.cb_party = ttk.Combobox(r1, textvariable=self.v_party, state='readonly', width=20)
        self.cb_party.pack(side='left', padx=4)
        ttk.Label(r1, text='Group').pack(side='left', padx=(8, 0))
        self.v_group = tk.StringVar(value='All')
        self.cb_group = ttk.Combobox(r1, textvariable=self.v_group, state='readonly', width=24)
        self.cb_group.pack(side='left', padx=4)
        if not self.cats or len(self.cats) > 3:
            ttk.Label(r1, text='Kind').pack(side='left', padx=(8, 0))
            self.v_cat = tk.StringVar(value='All')
            self.cb_cat = ttk.Combobox(r1, textvariable=self.v_cat, state='readonly', width=20)
            self.cb_cat.pack(side='left', padx=4)
            self.cb_cat.bind('<<ComboboxSelected>>', lambda e: self.search())
        else:
            self.v_cat = None
        r2 = ttk.Frame(bar)
        r2.pack(fill='x', pady=2)
        ttk.Label(r2, text='Topic').pack(side='left')
        self.v_topic = tk.StringVar(value=TOPIC_LABEL.get(self.topic0, 'All'))
        self.cb_topic = ttk.Combobox(r2, textvariable=self.v_topic, state='readonly', width=18,
                                     values=['All'] + list(TOPIC_LABEL.values()))
        self.cb_topic.pack(side='left', padx=4)
        ttk.Label(r2, text='Type').pack(side='left', padx=(8, 0))
        self.v_type = tk.StringVar(value='All types')
        cb = ttk.Combobox(r2, textvariable=self.v_type, state='readonly', width=12, values=[t for t, _ in TYPES])
        cb.pack(side='left', padx=4)
        ttk.Label(r2, text='Number').pack(side='left', padx=(8, 0))
        self.v_no = tk.StringVar()
        e1 = ttk.Entry(r2, textvariable=self.v_no, width=16)
        e1.pack(side='left', padx=4)
        ttk.Label(r2, text='Words  ("phrase"  OR  -without  no:  name:  text:  action:)').pack(side='left', padx=(8, 0))
        self.v_q = tk.StringVar()
        e2 = ttk.Entry(r2, textvariable=self.v_q, width=28)
        e2.pack(side='left', padx=4)
        self.v_inside = tk.BooleanVar(value=bool(self.cats and 'MOM' in self.cats))
        ttk.Checkbutton(r2, text='also inside the files (text, scans, actions)', variable=self.v_inside).pack(side='left', padx=4)
        ttk.Button(r2, text='Search', command=self.search).pack(side='left', padx=6)
        ttk.Button(r2, text='Clear', command=self.clear).pack(side='left')
        for w in (e1, e2):
            w.bind('<Return>', lambda e: self.search())
        for c in (self.cb_party, self.cb_group, self.cb_topic, cb):
            c.bind('<<ComboboxSelected>>', lambda e: self.search())

        pw = ttk.PanedWindow(self, orient='horizontal')
        pw.pack(fill='both', expand=True, padx=12, pady=6)
        left = ttk.Frame(pw)
        cols = ['Date', 'Persian', 'No.', 'Party', 'Group', 'Title', 'Type']
        f, self.tree = make_tree(left, cols, {'Date': 85, 'Persian': 80, 'No.': 150, 'Party': 105, 'Group': 120, 'Title': 330, 'Type': 50,
                                              '_stretch': ('Title',)}, 20)
        f.pack(fill='both', expand=True)
        self.tree.bind('<<TreeviewSelect>>', lambda e: self.on_pick())
        self.tree.bind('<Double-1>', lambda e: self.open_sel())
        b = ttk.Frame(left)
        b.pack(fill='x', pady=(4, 0))
        ttk.Button(b, text='Open', command=self.open_sel).pack(side='left')
        ttk.Button(b, text='Copy the files to a folder ...', command=self.copy_sel).pack(side='left', padx=4)
        ttk.Button(b, text='Export the list to Excel ...', command=self.export_list).pack(side='left', padx=4)
        self.v_n = tk.StringVar()
        ttk.Label(b, textvariable=self.v_n, foreground=GREY).pack(side='right')
        pw.add(left, weight=3)
        self.pane = ContentPane(pw, self, self.database)
        pw.add(self.pane, weight=2)

    def base_where(self):
        w = ['f.Missing = 0']
        if self.cats:
            w.append('f.Category IN (' + ','.join(db.lit(c) for c in self.cats) + ')')
        if self.kinds and self.v_kind.get() != 'All':
            w.append('(' + dict(self.kinds)[self.v_kind.get()] + ')')
        if self.v_cat is not None and self.v_cat.get() != 'All':
            code = next((k for k, v in CAT_LABEL.items() if v == self.v_cat.get()), self.v_cat.get())
            w.append(f'f.Category = {db.lit(code)}')
        return w

    def load_choices(self):
        bw = ' AND '.join(self.base_where())

        def work():
            q = lambda s: db.query(s, database=self.database)
            parties = q(f"SELECT Party, COUNT(*) FROM doc.Files f WHERE {bw} AND Party IS NOT NULL GROUP BY Party ORDER BY COUNT(*) DESC")
            groups = q(f"SELECT SubCategory, COUNT(*) FROM doc.Files f WHERE {bw} AND SubCategory IS NOT NULL GROUP BY SubCategory ORDER BY COUNT(*) DESC")
            cats = q(f"SELECT Category, COUNT(*) FROM doc.Files f WHERE {bw} GROUP BY Category ORDER BY COUNT(*) DESC")
            return parties, groups, cats
        bg(self, work, self._choices)

    def _choices(self, r):
        if isinstance(r, Exception):
            self.v_sub.set(f'database: {str(r)[:120]}')
            return
        parties, groups, cats = r
        self.cb_party.configure(values=['All'] + [p for p, n in parties[:60]])
        self.cb_group.configure(values=['All'] + [g for g, n in groups[:80]])
        if self.v_cat is not None:
            self.cb_cat.configure(values=['All'] + [CAT_LABEL.get(c, c) for c, n in cats])
        total = sum(int(n) for c, n in cats)
        self.v_sub.set(f'{total:,} files in the library' + (' (' + ', '.join(f'{n} {CAT_LABEL.get(c, c)}' for c, n in cats[:6]) + ')' if cats else ''))
        self.search()

    def where(self):
        w = self.base_where()
        a, b = self.rng
        if a:
            w.append(f"f.DocDate BETWEEN '{a.isoformat()}' AND '{(b or a).isoformat()}'")
        if self.v_party.get() not in ('All', ''):
            w.append(f'f.Party = {db.lit(self.v_party.get())}')
        if self.v_group.get() not in ('All', ''):
            w.append(f'f.SubCategory = {db.lit(self.v_group.get())}')
        tp = next((k for k, v in TOPIC_LABEL.items() if v == self.v_topic.get()), None)
        if tp:
            w.append(f'f.Topic = {db.lit(tp)}')
        ty = dict(TYPES).get(self.v_type.get())
        if ty:
            w.append('f.Ext IN (' + ','.join(db.lit(x) for x in ty) + ')')
        no = self.v_no.get().strip()
        if no:
            w.append(f"(f.DocNo LIKE {db.lit('%' + no + '%')} OR f.Name LIKE {db.lit('%' + no + '%')})")
        self.hl = []
        if self.v_q.get().strip():
            from ppc import momdata
            cond, self.hl = momdata.search_where(self.v_q.get(), self.v_inside.get())
            if cond:
                w.append(cond)
        return ' AND '.join(w)

    def search(self):
        sql = (f"SELECT TOP 5000 f.FileID, CONVERT(varchar(10), f.DocDate, 23), f.DocNo, f.Party, f.SubCategory, f.Title, f.Ext, f.Path "
               f"FROM doc.Files f WHERE {self.where()} ORDER BY f.DocDate DESC, f.Name")
        self.v_n.set('searching ...')
        self._tok = tok = getattr(self, '_tok', 0) + 1
        bg(self, lambda: db.query(sql, database=self.database), lambda r: self._results(r) if tok == self._tok else None)

    def _results(self, rows):
        if isinstance(rows, Exception):
            self.v_n.set(str(rows)[:150])
            return
        self.paths = {r[0]: r[7] for r in rows}
        fill(self.tree, [(nn(d), jal(d), nn(no), nn(p), nn(g), t, ICON.get(e, '') + ' ' + e.strip('.')) for fid, d, no, p, g, t, e, path in rows],
             iids=[r[0] for r in rows])
        self.v_n.set(f'{len(rows):,} files' + ('  (first 5000 - narrow the search)' if len(rows) >= 5000 else ''))

    def clear(self):
        self.rng = (None, None)
        self.v_rng.set('any date')
        for v in (self.v_party, self.v_group, self.v_topic):
            v.set('All')
        self.v_type.set('All types')
        self.v_no.set('')
        self.v_q.set('')
        self.search()

    def set_rng(self, a, b):
        self.rng = (a, b)
        self.v_rng.set(f'{a.isoformat()} ({jal(a.isoformat())}) → {(b or a).isoformat()} ({jal((b or a).isoformat())})' if a else 'any date')
        self.search()

    def pick(self):
        bw = ' AND '.join(self.base_where())

        def days():
            return {dt.date.fromisoformat(r[0]) for r in db.query(
                f"SELECT DISTINCT CONVERT(varchar(10), DocDate, 23) FROM doc.Files f WHERE {bw} AND DocDate IS NOT NULL",
                database=self.database) if r and r[0] != 'NULL'}
        pick_dates(self, self.rng[0], self.rng[1], lambda a, b: self.set_rng(a, b), days, True, f'{self.title()}: dates')

    def on_pick(self):
        sel = self.tree.selection()
        if len(sel) == 1:
            self.pane.hl = list(getattr(self, 'hl', []))
            self.pane.show(sel[0])

    def open_sel(self):
        sel = self.tree.selection()[:10]
        for i in sel:
            open_file(self.paths.get(i, ''))

    def copy_sel(self):
        sel = self.tree.selection() or self.tree.get_children()
        if not sel:
            return
        d = filedialog.askdirectory(title=f'Copy {len(sel)} file(s) to ...', parent=self)
        if not d:
            return
        paths = [self.paths[i] for i in sel if i in self.paths]

        def work():
            n = 0
            for p in paths:
                if os.path.exists(p):
                    dst = os.path.join(d, os.path.basename(p))
                    k = 1
                    while os.path.exists(dst):
                        b, e = os.path.splitext(os.path.basename(p))
                        dst = os.path.join(d, f'{b} ({k}){e}')
                        k += 1
                    shutil.copy2(p, dst)
                    n += 1
            return n
        self.v_n.set(f'copying {len(paths)} file(s) ...')
        bg(self, work, lambda n: (self.v_n.set(f'{n} file(s) copied to {d}'), os.startfile(d)) if not isinstance(n, Exception)
           else messagebox.showerror('Copy', str(n)))

    def export_list(self):
        p = filedialog.asksaveasfilename(defaultextension='.xlsx', initialfile=f'{self.title()} list.xlsx', filetypes=[('Excel', '*.xlsx')], parent=self)
        if not p:
            return
        sql = (f"SELECT CONVERT(varchar(10), f.DocDate, 23), f.DocNo, f.Category, f.SubCategory, f.Party, f.Unit, f.Topic, f.Name, f.Ext, "
               f"f.SizeKB, CONVERT(varchar(10), f.WeekDate, 23), f.Path FROM doc.Files f WHERE {self.where()} ORDER BY f.DocDate DESC, f.Name")

        def work():
            rows = [[('' if v == 'NULL' else v) for v in r] for r in db.query(sql, database=self.database)]
            for r in rows:
                r.insert(1, jal(r[0]))
            T.rows_to_xlsx(p, 'Files', ['Date', 'Persian date', 'No.', 'Kind', 'Group', 'Party', 'Unit', 'Topic', 'Name', 'Type', 'KB',
                                        'Weekly meeting', 'Path'], rows)
            return p
        bg(self, work, lambda r: messagebox.showerror('Export', str(r)) if isinstance(r, Exception) else os.startfile(r))


def mom_window(parent):
    return LibraryWindow(parent, 'MOM & Letters', cats=['MOM', 'Letter', 'Template'],
                         kinds=[('MOM', "f.Category = 'MOM'"), ('Letters', "f.Category = 'Letter'"), ('Blank formats', "f.Category = 'Template'")],
                         sub='3-MOM & Letter: minutes of meeting, letters, land handover, interface')


WEEKLY_KINDS = [('Weekly reports', "f.Category = 'WeeklyReport'"), ('Heavy lift', "f.Topic = 'HeavyLift'"),
                ('Remain', "f.Topic = 'Remain'"), ('Remain analysis', "f.Topic = 'RemainAnalysis'"),
                ('6 Month plan', "f.Topic = 'SixMonthPlan'"), ('Holds', "f.Topic = 'Hold'")]


def weekly_window(parent, kind='Weekly reports'):
    return LibraryWindow(parent, 'Weekly reports & plans', kinds=WEEKLY_KINDS, kind0=kind,
                         sub='7-Weekly Report + every folder: heavy lift, remain, remain analysis, 6 month plan, holds')


# ------------------------------------------------------------------ invoices
class InvoiceWindow(Panel):
    def __init__(self, parent):
        super().__init__(parent, 'Invoices (WPA)', '1300x780')
        self.header('Invoices (WPA)', '2-WPA: what CSM claimed, what the employer approved, and our daily PMS on the period end')
        try:
            ok = int(db.query("SELECT CASE WHEN OBJECT_ID('inv.Invoice') IS NULL THEN 0 ELSE 1 END")[0][0])
        except Exception:
            ok = 0
        if not ok:
            ttk.Label(self, text='No invoices yet: Import files tab > Add folder > 2-WPA, then Import.', foreground=RED, font=('Segoe UI', 11)).pack(pady=30)
            return
        self.cur = None
        pw = ttk.PanedWindow(self, orient='horizontal')
        pw.pack(fill='both', expand=True, padx=12, pady=6)
        left = ttk.Frame(pw)
        ttk.Label(left, text='Invoices (the final file of each)', font=('Segoe UI', 10, 'bold')).pack(anchor='w')
        f, self.inv = make_tree(left, ['No.', 'Package', 'WPA', 'Period end', 'Persian', 'Sheet', 'Lines', 'Final'],
                                {'No.': 40, 'Package': 95, 'WPA': 40, 'Period end': 85, 'Persian': 75, 'Sheet': 200, 'Lines': 50, 'Final': 45}, 14)
        f.pack(fill='both', expand=True)
        self.inv.bind('<<TreeviewSelect>>', lambda e: self.pick())
        self.v_head = tk.StringVar()
        tk.Label(left, textvariable=self.v_head, font=('Segoe UI', 10), fg=self.FG, bg=self.BG, justify='left', anchor='w',
                 wraplength=520).pack(fill='x', pady=6)
        ttk.Label(left, text='Files of this invoice (Excel, PDF sent, approval letter)', font=('Segoe UI', 10, 'bold')).pack(anchor='w', pady=(6, 0))
        f2, self.files = make_tree(left, ['Name', 'Folder'], {'Name': 330, 'Folder': 260}, 8)
        f2.pack(fill='both', expand=True)
        self.files.bind('<Double-1>', lambda e: [open_file(self.fpaths.get(i, '')) for i in self.files.selection()])
        self.fpaths = {}
        bx = ttk.Frame(left)
        bx.pack(fill='x', pady=4)
        ttk.Button(bx, text='How an invoice is built ...', command=self.explain).pack(side='left')
        ttk.Button(bx, text='📝 Draft the next invoice ...', command=lambda: popup(self, 'Next invoice draft', DraftPanel, '1300x760')).pack(side='left', padx=6)
        pw.add(left, weight=2)
        right = ttk.Frame(pw)
        bar = ttk.Frame(right)
        bar.pack(fill='x')
        ttk.Label(bar, text='Find').pack(side='left')
        self.v_f = tk.StringVar()
        e = ttk.Entry(bar, textvariable=self.v_f, width=24)
        e.pack(side='left', padx=4)
        e.bind('<Return>', lambda ev: self.show_lines())
        self.v_diff = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text='only where claimed ≠ approved', variable=self.v_diff, command=self.show_lines).pack(side='left', padx=6)
        self.v_top = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text='only unit level and above', variable=self.v_top, command=self.show_lines).pack(side='left', padx=6)
        ttk.Button(bar, text='Export to Excel ...', command=self.export).pack(side='right')
        cols = ['Activity ID', 'Activity', 'W.F', 'Last approved', 'This claimed', 'This approved', 'Cum claimed', 'Cum approved',
                'Our PMS actual', 'Approved - PMS']
        f3, self.lines = make_tree(right, cols, {'Activity ID': 120, 'Activity': 280, 'W.F': 60, 'Last approved': 85, 'This claimed': 85,
                                                 'This approved': 85, 'Cum claimed': 85, 'Cum approved': 85, 'Our PMS actual': 90,
                                                 'Approved - PMS': 90, '_stretch': ('Activity',)}, 26,
                                   {c: 'e' for c in cols[2:]})
        f3.pack(fill='both', expand=True, pady=4)
        self.lines.tag_configure('diff', foreground=ORANGE)
        self.v_ln = tk.StringVar()
        ttk.Label(right, textvariable=self.v_ln, foreground=GREY).pack(anchor='w')
        pw.add(right, weight=3)
        self.after(100, self.load)

    def load(self):
        sql = ("SELECT InvoiceKey, InvoiceNo, Package, WPANo, CONVERT(varchar(10), PeriodTo, 23), Sheet, Lines, IsFinal FROM inv.vInvoiceLatest "
               "ORDER BY InvoiceNo DESC, Package, CASE WHEN Sheet LIKE 'WPA%' THEN 0 WHEN Sheet = 'PMS' THEN 1 ELSE 2 END, Sheet")
        bg(self, lambda: db.query(sql), self._loaded)

    def _loaded(self, rows):
        if isinstance(rows, Exception):
            self.v_head.set(str(rows)[:200])
            return
        fill(self.inv, [(nn(n), p, nn(w), nn(d), jal(d), s, l, '✔' if f == '1' else '') for k, n, p, w, d, s, l, f in rows], iids=[r[0] for r in rows])
        self.meta = {r[0]: r for r in rows}
        n_inv = len({(r[1], r[2]) for r in rows})
        self.v_sub.set(f'{n_inv} invoices (Overall + Storage Tanks), {len(rows)} sheets')
        if rows:
            self.inv.selection_set(rows[0][0])

    def pick(self):
        sel = self.inv.selection()
        if not sel:
            return
        self.cur = sel[0]
        k, n, p, w, d, s, l, f = self.meta[self.cur]
        self.show_lines()

        def work():
            top = db.query(f"SELECT TOP 1 ActivityID, Activity, CumCSM, CumApproved, ThisCSM, ThisApproved, PMSActualCum, CONVERT(varchar(10), PMSDate, 23), "
                           f"CONVERT(varchar(10), PeriodFrom, 23) FROM inv.vInvoiceVsPMS v WHERE EXISTS (SELECT 1 FROM inv.Invoice i WHERE i.InvoiceKey = {int(k)} "
                           f"AND i.Package = v.Package AND i.InvoiceNo = v.InvoiceNo AND i.Sheet = v.Sheet) ORDER BY RowNo")
            files = db.query(f"SELECT Name, Folder, Path FROM doc.Files WHERE Category = 'Invoice' AND Missing = 0 AND Unit = {db.lit(f'Invoice {int(n):02d}' if n not in ('NULL', '') else '')} "
                             f"AND SubCategory = {db.lit(p)} ORDER BY CASE WHEN Name LIKE 'EX-%' THEN 0 ELSE 1 END, Folder, Name")
            return top, files
        bg(self, work, self._head)

    def _head(self, r):
        if isinstance(r, Exception):
            return
        top, files = r
        k, n, p, w, d, s, l, f = self.meta[self.cur]
        txt = f'Invoice {n} · {p} · WPA {w} · period to {both(d)}'
        if top:
            aid, act, cc, ca, tc, ta, pms, pd, pf = top[0]
            txt += (f'\n{nn(aid)} {nn(act)}\nThis period: claimed {pct(tc)}, approved {pct(ta)}\n'
                    f'Cumulative: claimed {pct(cc)}, approved {pct(ca)}' + (f', our daily PMS {pct(pms)} on {both(pd)}' if pms not in ('NULL', None) else ''))
        self.v_head.set(txt)
        self.fpaths = {}
        fill(self.files, [(ICON.get(os.path.splitext(a)[1].lower(), '') + ' ' + a, os.path.basename(b)) for a, b, c in files])
        for iid, x in zip(self.files.get_children(), files):
            self.fpaths[iid] = x[2]

    def lines_sql(self):
        k = int(self.cur)
        w = [f"EXISTS (SELECT 1 FROM inv.Invoice i WHERE i.InvoiceKey = {k} AND i.Package = v.Package AND i.InvoiceNo = v.InvoiceNo AND i.Sheet = v.Sheet)"]
        if self.v_diff.get():
            w.append('ABS(ISNULL(v.ThisCSM, 0) - ISNULL(v.ThisApproved, 0)) > 0.00001')
        if self.v_top.get():
            w.append("(v.ActivityID IS NULL OR LEN(v.ActivityID) - LEN(REPLACE(v.ActivityID, '.', '')) <= 3)")
        for word in self.v_f.get().split():
            lk = db.lit('%' + word + '%')
            w.append(f'(v.ActivityID LIKE {lk} OR v.Activity LIKE {lk})')
        return ("SELECT v.ActivityID, v.Activity, v.WF, v.LastApproved, v.ThisCSM, v.ThisApproved, v.CumCSM, v.CumApproved, v.PMSActualCum, "
                f"v.ApprovedMinusPMS FROM inv.vInvoiceVsPMS v WHERE {' AND '.join(w)} ORDER BY v.RowNo")

    def show_lines(self):
        if not self.cur:
            return
        bg(self, lambda: db.query(self.lines_sql()), self._lines)

    def _lines(self, rows):
        if isinstance(rows, Exception):
            self.v_ln.set(str(rows)[:200])
            return
        self.lines.delete(*self.lines.get_children())
        for n, r in enumerate(rows):
            vals = [nn(r[0]), nn(r[1]), pct(r[2], 3)] + [pct(x) for x in r[3:]]
            tags = ['odd'] if n % 2 else []
            try:
                if abs(float(r[4] if r[4] != 'NULL' else 0) - float(r[5] if r[5] != 'NULL' else 0)) > 1e-5:
                    tags.append('diff')
            except ValueError:
                pass
            self.lines.insert('', 'end', values=vals, tags=tags)
        self.v_ln.set(f'{len(rows)} rows · orange = this period claimed ≠ approved · "Our PMS actual" = our daily PMS on the period end '
                      '(same Activity ID)')

    def export(self):
        if not self.cur:
            return
        k, n, p, w, d, s, l, f = self.meta[self.cur]
        path = filedialog.asksaveasfilename(defaultextension='.xlsx', initialfile=f'Invoice {n} {p} WPA {w} vs PMS.xlsx',
                                            filetypes=[('Excel', '*.xlsx')], parent=self)
        if not path:
            return
        sql = self.lines_sql()

        def work():
            rows = [[('' if v == 'NULL' else v) for v in r] for r in db.query(sql)]
            for r in rows:
                for i in range(2, len(r)):
                    if r[i] != '':
                        r[i] = f'{float(r[i]) * 100:.4f}%'
            T.rows_to_xlsx(path, f'Invoice {n} {p}'[:31], ['Activity ID', 'Activity', 'W.F', 'Last approved', 'This claimed', 'This approved',
                                                         'Cum claimed', 'Cum approved', 'Our PMS actual', 'Approved - PMS'], rows)
            return path
        bg(self, work, lambda r: messagebox.showerror('Export', str(r)) if isinstance(r, Exception) else os.startfile(r))

    def explain(self):
        from ppc import invoices
        w = Window(self, 'How an invoice is built', '760x520')
        t = w.textbox(w)
        t.pack(fill='both', expand=True)
        t.insert('end', 'How an invoice (WPA) is built\n', 'h1')
        t.insert('end', (invoices.__doc__ or '').split('Tables')[0].strip())
        t.configure(state='disabled')


# ------------------------------------------------------------------ contractors
class ContractorWindow(Panel):
    """pick a day: every contractor's Excel + signed PDF of that day, a month map, and the Excel inside"""
    def __init__(self, parent):
        super().__init__(parent, "Contractors' daily files", '1340x820')
        self.database = DI.CNT_DB
        self.header("Contractors' daily files", f'separate database {DI.CNT_DB} - never mixed into our main database')
        if not lib_ready(self.database):
            ttk.Label(self, text='Nothing loaded yet: Import files tab > Add folder > the contractor folder (File > Folders), then Import.', foreground=RED,
                      font=('Segoe UI', 11)).pack(pady=30)
            return
        self.day = dt.date.today()
        self.party = 'All'
        self.paths = {}
        top = tk.Frame(self, bg=self.BG)
        top.pack(fill='x', padx=12)
        ttk.Button(top, text='◀', width=3, command=lambda: self.go(-1)).pack(side='left')
        self.v_day = tk.StringVar()
        b = tk.Label(top, textvariable=self.v_day, font=('Segoe UI', 13, 'bold'), fg='white', bg=TEAL, padx=14, pady=4, cursor='hand2')
        b.pack(side='left', padx=4)
        b.bind('<Button-1>', lambda e: self.pick())
        ttk.Button(top, text='▶', width=3, command=lambda: self.go(1)).pack(side='left')
        ttk.Button(top, text='Today', command=lambda: self.set_day(dt.date.today())).pack(side='left', padx=8)
        ttk.Button(top, text='Latest with files', command=self.latest).pack(side='left')
        ttk.Button(top, text='⚠ Missing reports ...', command=lambda: popup(self, 'Missing reports', lambda w: GapsPanel(w, self.party), '1100x700')).pack(side='left', padx=(16, 4))
        ttk.Button(top, text='⚖ Compare with our daily PMS ...', command=lambda: popup(self, 'Compare', lambda w: ComparePanel(w, self.party, self.day), '1300x760')).pack(side='left')
        self.v_kind = tk.StringVar(value='daily')
        ttk.Radiobutton(top, text='Daily reports', value='daily', variable=self.v_kind, command=self.refresh).pack(side='right')
        ttk.Radiobutton(top, text='All their files', value='all', variable=self.v_kind, command=self.refresh).pack(side='right', padx=6)
        self.chips = tk.Frame(self, bg=self.BG)
        self.chips.pack(fill='x', padx=12, pady=(6, 2))
        # month map
        mf = tk.Frame(self, bg=self.BG)
        mf.pack(fill='x', padx=12, pady=4)
        self.cv = tk.Canvas(mf, height=120, bg=self.BG, highlightthickness=0)
        self.cv.pack(fill='x', expand=True)
        self.cv.bind('<Button-1>', self.map_click)
        self.cv.bind('<Configure>', lambda e: self.draw_map())
        leg = tk.Frame(self, bg=self.BG)
        leg.pack(fill='x', padx=12)
        for col, txt in ((TEAL, 'Excel + PDF'), ('#7fb6c9', 'Excel only'), (ORANGE, 'PDF only'), ('#d5dbe0' if not self.dark else '#3a4148', 'nothing')):
            tk.Label(leg, text='  ', bg=col).pack(side='left', padx=(0, 3))
            tk.Label(leg, text=txt, bg=self.BG, fg=self.MUT, font=('Segoe UI', 8)).pack(side='left', padx=(0, 12))
        tk.Label(leg, text='click a square to open that day', bg=self.BG, fg=self.MUT, font=('Segoe UI', 8)).pack(side='right')
        pw = ttk.PanedWindow(self, orient='horizontal')
        pw.pack(fill='both', expand=True, padx=12, pady=6)
        left = ttk.Frame(pw)
        cols = ['Contractor', 'Unit', 'File', 'Type', 'Where']
        f, self.tree = make_tree(left, cols, {'Contractor': 110, 'Unit': 130, 'File': 300, 'Type': 55, 'Where': 150, '_stretch': ('File',)}, 14)
        f.pack(fill='both', expand=True)
        self.tree.tag_configure('pdf', foreground=RED if not self.dark else '#f08a8a')
        self.tree.tag_configure('xls', foreground=GREEN if not self.dark else '#7fd17f')
        self.tree.bind('<<TreeviewSelect>>', lambda e: self.on_pick())
        self.tree.bind('<Double-1>', lambda e: [open_file(self.paths.get(i, '')) for i in self.tree.selection()])
        bb = ttk.Frame(left)
        bb.pack(fill='x', pady=4)
        ttk.Button(bb, text='Open', command=lambda: [open_file(self.paths.get(i, '')) for i in self.tree.selection()]).pack(side='left')
        ttk.Button(bb, text='Open Excel + PDF of the day', command=self.open_all).pack(side='left', padx=4)
        ttk.Button(bb, text='Copy the day\'s files to a folder ...', command=self.copy_day).pack(side='left', padx=4)
        ttk.Button(bb, text='Search all their files ...', command=lambda: popup(self, "Contractors' files (search)", lambda w: LibraryWindow(
            w, "Contractors' files (search)", database=DI.CNT_DB, sub=f'{DI.CNT_DB}: {DI.SUBCON} + {DI.SCAN_DAILY}'))).pack(side='left', padx=4)
        self.v_near = tk.StringVar()
        self.lb_near = tk.Label(left, textvariable=self.v_near, fg=ORANGE, bg=self.BG, font=('Segoe UI', 10), anchor='w', justify='left')
        self.lb_near.pack(fill='x')
        self.near = ttk.Frame(left)
        self.near.pack(fill='x')
        pw.add(left, weight=3)
        self.pane = ContentPane(pw, self, self.database)
        pw.add(self.pane, weight=3)
        self.after(100, self.load_parties)

    def kind_where(self):
        return "Category = 'ContractorDaily'" if self.v_kind.get() == 'daily' else "Category LIKE 'Contractor%'"

    def load_parties(self):
        bg(self, lambda: db.query(f"SELECT Party, COUNT(*), CONVERT(varchar(10), MAX(DocDate), 23) FROM doc.Files WHERE Missing = 0 AND {self.kind_where()} "
                                  "AND Party IS NOT NULL GROUP BY Party ORDER BY COUNT(*) DESC", database=self.database), self._parties)

    def _parties(self, rows):
        if isinstance(rows, Exception):
            self.v_sub.set(str(rows)[:150])
            return
        for w in self.chips.winfo_children():
            w.destroy()
        self.parties = [r[0] for r in rows if int(r[1]) >= 3][:12]
        self.v_party = tk.StringVar(value=self.party)
        for p in ['All'] + self.parties:
            n = next((r[1] for r in rows if r[0] == p), sum(int(r[1]) for r in rows))
            rb = tk.Radiobutton(self.chips, text=f' {p}  {int(n):,} ', value=p, variable=self.v_party, indicatoron=False, command=self.chip,
                                font=('Segoe UI', 9), bg='#2a3036' if self.dark else '#eef3f6', fg=self.FG, selectcolor=TEAL,
                                activebackground=TEAL, relief='flat', bd=0, padx=6, pady=3, cursor='hand2')
            rb.pack(side='left', padx=(0, 6))
        self.latest(first=True)

    def chip(self):
        self.party = self.v_party.get()
        for w in self.chips.winfo_children():
            w.configure(fg='white' if w.cget('value') == self.party else self.FG)
        self.refresh()

    def latest(self, first=False):
        pw = '' if self.party == 'All' else f' AND Party = {db.lit(self.party)}'
        bg(self, lambda: db.query(f"SELECT CONVERT(varchar(10), MAX(DocDate), 23) FROM doc.Files WHERE Missing = 0 AND {self.kind_where()}{pw} "
                                  "AND DateSource IN ('name', 'folder', 'folders', 'by number') AND DocDate <= CAST(GETDATE() AS date)",
                                  database=self.database),
           lambda r: self.set_day(dt.date.fromisoformat(r[0][0]) if not isinstance(r, Exception) and r and r[0][0] != 'NULL' else dt.date.today()))
        if first:
            self.chip()

    def set_day(self, d):
        self.day = d
        self.v_day.set(f"  {d.strftime('%a %d %b %Y')}   ·   {jal(d.isoformat())}  ")
        self.refresh()

    def go(self, n):
        self.set_day(self.day + dt.timedelta(days=n))

    def pick(self):
        pw = '' if self.party == 'All' else f' AND Party = {db.lit(self.party)}'

        def days():
            return {dt.date.fromisoformat(r[0]) for r in db.query(
                f"SELECT DISTINCT CONVERT(varchar(10), DocDate, 23) FROM doc.Files WHERE Missing = 0 AND {self.kind_where()}{pw} AND DocDate IS NOT NULL",
                database=self.database) if r and r[0] != 'NULL'}
        pick_dates(self, self.day, self.day, lambda a, b: self.set_day(a), days, False, "Contractors' files of the day")

    def refresh(self):
        d = self.day.isoformat()
        pw = '' if self.party == 'All' else f' AND Party = {db.lit(self.party)}'
        m0 = self.day.replace(day=1)
        m1 = (m0 + dt.timedelta(days=32)).replace(day=1) - dt.timedelta(days=1)

        def work():
            q = lambda s: db.query(s, database=self.database)
            files = q(f"SELECT FileID, Party, Unit, Name, Ext, SubCategory, Path FROM doc.Files WHERE Missing = 0 AND {self.kind_where()}{pw} "
                      f"AND DocDate = '{d}' ORDER BY Party, Unit, CASE WHEN Ext = '.pdf' THEN 1 ELSE 0 END, Name")
            month = q(f"SELECT Party, CONVERT(varchar(10), DocDate, 23), SUM(CASE WHEN Ext IN ('.xlsx','.xlsm','.xlsb','.xls') THEN 1 ELSE 0 END), "
                      f"SUM(CASE WHEN Ext = '.pdf' THEN 1 ELSE 0 END) FROM doc.Files WHERE Missing = 0 AND {self.kind_where()}{pw} "
                      f"AND DocDate BETWEEN '{m0.isoformat()}' AND '{m1.isoformat()}' GROUP BY Party, DocDate")
            near = []
            if not files:
                near = q(f"SELECT (SELECT CONVERT(varchar(10), MAX(DocDate), 23) FROM doc.Files WHERE Missing = 0 AND {self.kind_where()}{pw} AND DocDate < '{d}'), "
                         f"(SELECT CONVERT(varchar(10), MIN(DocDate), 23) FROM doc.Files WHERE Missing = 0 AND {self.kind_where()}{pw} AND DocDate > '{d}')")
            return files, month, near
        self._tok = tok = getattr(self, '_tok', 0) + 1
        bg(self, work, lambda r: self._refreshed(r) if tok == self._tok else None)      # only the newest answer

    def _refreshed(self, r):
        if isinstance(r, Exception):
            self.v_sub.set(str(r)[:200])
            return
        files, month, near = r
        self.paths = {x[0]: x[6] for x in files}
        self.tree.delete(*self.tree.get_children())
        for n, (fid, p, u, name, e, sub, path) in enumerate(files):
            tag = 'pdf' if e == '.pdf' else ('xls' if e in EXCEL_EXT else '')
            self.tree.insert('', 'end', iid=fid, values=(nn(p), nn(u), ICON.get(e, '') + ' ' + name, e.strip('.'), sub.split(' - ')[0]),
                             tags=(tag,) + (('odd',) if n % 2 else ()))
        for w in self.near.winfo_children():
            w.destroy()
        if files:
            ex = sum(1 for x in files if x[4] in EXCEL_EXT)
            pdf = sum(1 for x in files if x[4] == '.pdf')
            self.v_near.set(f'{len(files)} file(s) on this day: {ex} Excel, {pdf} PDF')
            first = next((x[0] for x in files if x[4] in EXCEL_EXT), files[0][0])
            self.tree.selection_set(first)
        else:
            self.v_near.set('Nothing on this day' + ('' if self.party == 'All' else f' from {self.party}') + '.')
            if near:
                a, b = near[0]
                if a not in ('NULL', ''):
                    ttk.Button(self.near, text=f'◀ {a} ({jal(a)})', command=lambda: self.set_day(dt.date.fromisoformat(a))).pack(side='left', padx=(0, 6))
                if b not in ('NULL', ''):
                    ttk.Button(self.near, text=f'{b} ({jal(b)}) ▶', command=lambda: self.set_day(dt.date.fromisoformat(b))).pack(side='left')
        self.month = month
        self.draw_map()

    def draw_map(self):
        cv = self.cv
        cv.delete('all')
        if not hasattr(self, 'month'):
            return
        parties = self.parties if self.party == 'All' else [self.party]
        m0 = self.day.replace(day=1)
        ndays = ((m0 + dt.timedelta(days=32)).replace(day=1) - m0).days
        W = max(cv.winfo_width(), 700)
        lw = 120
        cw = max(10, min(30, (W - lw - 10) // ndays))
        rh = 16
        cv.configure(height=22 + rh * max(1, len(parties)) + 4)
        have = {}
        for p, d, x, pdf in self.month:
            have[(p, d)] = (int(x), int(pdf))
        none = '#3a4148' if self.dark else '#d5dbe0'
        for i in range(ndays):
            d = m0 + dt.timedelta(days=i)
            x = lw + i * cw
            wk = d.weekday() == 4                  # Friday
            cv.create_text(x + cw / 2, 9, text=str(i + 1), font=('Segoe UI', 7, 'bold' if d == self.day else 'normal'),
                           fill=ORANGE if wk else (self.ACC if d == self.day else self.MUT))
        self.map_cells = []
        for r, p in enumerate(parties):
            y = 20 + r * rh
            cv.create_text(lw - 6, y + rh / 2, text=p, anchor='e', font=('Segoe UI', 8), fill=self.FG)
            for i in range(ndays):
                d = m0 + dt.timedelta(days=i)
                x = lw + i * cw
                xls, pdf = have.get((p, d.isoformat()), (0, 0))
                col = TEAL if xls and pdf else ('#7fb6c9' if xls else (ORANGE if pdf else none))
                cv.create_rectangle(x + 1, y + 2, x + cw - 1, y + rh - 2, fill=col, outline='')
                self.map_cells.append((x, y, x + cw, y + rh, d, p))
        i = (self.day - m0).days
        x = lw + i * cw
        cv.create_rectangle(x, 18, x + cw, 20 + rh * max(1, len(parties)), outline=ORANGE, width=2)
        cv.create_text(6, 9, text=self.day.strftime('%B %Y'), anchor='w', font=('Segoe UI', 8, 'bold'), fill=self.ACC)

    def map_click(self, e):
        for x0, y0, x1, y1, d, p in getattr(self, 'map_cells', []):
            if x0 <= e.x < x1 and y0 <= e.y < y1:
                if self.party != 'All' or True:
                    self.set_day(d)
                return

    def on_pick(self):
        sel = self.tree.selection()
        if len(sel) == 1:
            self.pane.show(sel[0])

    def open_all(self):
        for p in list(self.paths.values())[:12]:
            if p.lower().endswith(EXCEL_EXT + ('.pdf',)):
                open_file(p)

    def copy_day(self):
        if not self.paths:
            return
        d = filedialog.askdirectory(title='Copy the files of the day to ...', parent=self)
        if not d:
            return
        n = 0
        for p in self.paths.values():
            if os.path.exists(p):
                shutil.copy2(p, os.path.join(d, os.path.basename(p)))
                n += 1
        messagebox.showinfo('Copied', f'{n} file(s) copied to {d}', parent=self)


# ------------------------------------------------------------------ update
class UpdateDialog(Window):
    def __init__(self, parent):
        super().__init__(parent, 'Update the document library', '900x560')
        self.header('Update the document library', 'new and changed files only; the first run reads everything (hours)')
        o = ttk.Frame(self)
        o.pack(fill='x', padx=12)
        self.v_cnt, self.v_main, self.v_content = tk.BooleanVar(value=True), tk.BooleanVar(value=True), tk.BooleanVar(value=True)
        ttk.Checkbutton(o, text=f"Contractors' files -> {DI.CNT_DB} (separate)", variable=self.v_cnt).pack(side='left', padx=(0, 12))
        ttk.Checkbutton(o, text=f'Office files (MOM, letters, invoices, weekly ...) -> {DI.MAIN_DB}', variable=self.v_main).pack(side='left', padx=(0, 12))
        ttk.Checkbutton(o, text='read what is inside (Excel / Word)', variable=self.v_content).pack(side='left')
        b = ttk.Frame(self)
        b.pack(fill='x', padx=12, pady=6)
        self.b_go = ttk.Button(b, text='Start', command=self.start)
        self.b_go.pack(side='left')
        self.b_stop = ttk.Button(b, text='Stop', command=self.stop, state='disabled')
        self.b_stop.pack(side='left', padx=6)
        self.txt = self.textbox(self, height=20)
        self.txt.configure(font=('Consolas', 9))
        self.txt.pack(fill='both', expand=True, padx=12, pady=6)
        self.stop_flag = False
        self.q = []
        self.after(300, self.pump)

    def log(self, s):
        self.q.append(s)

    def pump(self):
        while self.q:
            self.txt.insert('end', self.q.pop(0) + '\n')
            self.txt.see('end')
        if self.winfo_exists():
            self.after(300, self.pump)

    def start(self):
        self.stop_flag = False
        self.b_go.configure(state='disabled')
        self.b_stop.configure(state='normal')
        opts = dict(main=self.v_main.get(), cnt=self.v_cnt.get(), content=self.v_content.get())

        def work():
            t0 = time.time()
            try:
                DI.run(log=self.log, stop=lambda: self.stop_flag, **opts)
                self.log(f'Finished in {int(time.time() - t0) // 60} min.')
            except Exception as e:
                self.log(f'FAILED: {type(e).__name__}: {e}')
            finally:
                self.after(0, lambda: (self.b_go.configure(state='normal'), self.b_stop.configure(state='disabled')))
        threading.Thread(target=work, daemon=True).start()

    def stop(self):
        self.stop_flag = True
        self.log('Stopping after the current batch ...')


# ------------------------------------------------------------------ 2026-11-18: trackers and checks
def _export_rows(win, name, cols, rows):
    p = filedialog.asksaveasfilename(defaultextension='.xlsx', initialfile=f'{name}.xlsx', filetypes=[('Excel', '*.xlsx')], parent=win)
    if not p:
        return

    def work():
        T.rows_to_xlsx(p, name[:31], cols, [[('' if v in (None, 'NULL') else v) for v in r] for r in rows])
        return p
    bg(win, work, lambda r: messagebox.showerror('Export', str(r)) if isinstance(r, Exception) else os.startfile(r))


class ActionPanel(Panel):
    """every action item of every MOM: due date, who, what, from which meeting - mark done / add a note"""
    def __init__(self, parent):
        super().__init__(parent, 'MOM actions')
        self.header('MOM action tracker', 'the action table of every MOM (Date | Responsible | Description): open, overdue, done')
        self.rng = (None, None)
        bar = ttk.Frame(self)
        bar.pack(fill='x', padx=12)
        self.v_state = tk.StringVar(value='open')
        for lab, v in (('Open', 'open'), ('Overdue', 'overdue'), ('Done', 'done'), ('All', 'all')):
            ttk.Radiobutton(bar, text=lab, value=v, variable=self.v_state, command=self.load).pack(side='left', padx=(0, 8))
        ttk.Separator(bar, orient='vertical').pack(side='left', fill='y', padx=6)
        ttk.Label(bar, text='Party').pack(side='left')
        self.v_party = tk.StringVar(value='All')
        self.cb_party = ttk.Combobox(bar, textvariable=self.v_party, state='readonly', width=18)
        self.cb_party.pack(side='left', padx=4)
        self.cb_party.bind('<<ComboboxSelected>>', lambda e: self.load())
        ttk.Button(bar, text='📅 Meeting dates ...', command=self.pick).pack(side='left', padx=6)
        self.v_rng = tk.StringVar(value='any date')
        ttk.Label(bar, textvariable=self.v_rng, foreground=self.ACC).pack(side='left')
        ttk.Label(bar, text='  Words').pack(side='left')
        self.v_q = tk.StringVar()
        e = ttk.Entry(bar, textvariable=self.v_q, width=22)
        e.pack(side='left', padx=4)
        e.bind('<Return>', lambda ev: self.load())
        ttk.Button(bar, text='Search', command=self.load).pack(side='left')
        cols = ['Due', 'Persian due', 'Status', 'Responsible', 'Action', 'Section', 'Meeting', 'No.', 'Party', 'Note']
        f, self.tree = make_tree(self, cols, {'Due': 85, 'Persian due': 85, 'Status': 70, 'Responsible': 130, 'Action': 520, 'Section': 140,
                                              'Meeting': 85, 'No.': 150, 'Party': 100, 'Note': 160, '_stretch': ('Action',)}, 22)
        f.pack(fill='both', expand=True, padx=12, pady=6)
        self.tree.tag_configure('late', foreground=RED if not self.dark else '#f08a8a')
        self.tree.tag_configure('done', foreground=GREY)
        self.tree.bind('<Double-1>', lambda e: self.open_mom())
        b = ttk.Frame(self)
        b.pack(fill='x', padx=12, pady=(0, 6))
        ttk.Button(b, text='✔ Mark done', command=lambda: self.mark('done')).pack(side='left')
        ttk.Button(b, text='↺ Open again', command=lambda: self.mark('open')).pack(side='left', padx=4)
        ttk.Button(b, text='Note ...', command=self.note).pack(side='left', padx=4)
        ttk.Button(b, text='Open the MOM', command=self.open_mom).pack(side='left', padx=4)
        ttk.Button(b, text='Export to Excel ...', command=lambda: _export_rows(self, 'MOM actions', cols, self.rows_shown)).pack(side='left', padx=4)
        self.v_n = tk.StringVar()
        ttk.Label(b, textvariable=self.v_n, foreground=GREY).pack(side='right')
        self.keys, self.rows_shown = {}, []
        self.after(150, self.first)

    def first(self):
        def work():
            DI.ensure(DI.MAIN_DB)
            return db.query("SELECT f.Party, COUNT(*) FROM doc.MomAction a JOIN doc.Files f ON f.FileID = a.FileID "
                            "WHERE f.Party IS NOT NULL GROUP BY f.Party ORDER BY 2 DESC", database=DI.MAIN_DB)
        bg(self, work, lambda r: (self.cb_party.configure(values=['All'] + [x[0] for x in r]) if not isinstance(r, Exception) else None, self.load()))

    def pick(self):
        pick_dates(self, self.rng[0], self.rng[1], lambda a, b: (setattr(self, 'rng', (a, b)), self.v_rng.set(f'{jal(a.isoformat())} → {jal(b.isoformat())}'),
                                                                 self.load()), None, True, 'MOM actions: meeting dates')

    def load(self):
        import ppc.features as F
        a, b = self.rng
        args = (self.v_state.get(), None if self.v_party.get() == 'All' else self.v_party.get(), self.v_q.get(), a, b)
        self._tok = tok = getattr(self, '_tok', 0) + 1
        bg(self, lambda: F.actions(*args), lambda r: self._loaded(r) if tok == self._tok else None)

    def _loaded(self, rows):
        if isinstance(rows, Exception):
            self.v_n.set(str(rows)[:160])
            return
        self.tree.delete(*self.tree.get_children())
        self.keys, self.rows_shown = {}, []
        today = dt.date.today().isoformat()
        late = 0
        for n, r in enumerate(rows):
            fid, tno, rno, due, duetxt, kind, st, resp, sec, ino, desc, mdate, dno, party, name, path, note = r
            due = nn(due)
            vals = (due or duetxt or kind, jal(due) if due else '', st, nn(resp), ' '.join(desc.split()), nn(sec), nn(mdate), nn(dno) or name[:40], nn(party), note)
            tags = ['odd'] if n % 2 else []
            if st == 'open' and due and due < today:
                tags.append('late')
                late += 1
            if st == 'done':
                tags.append('done')
            iid = f'{fid}_{tno}_{rno}'
            self.tree.insert('', 'end', iid=iid, values=vals, tags=tags)
            self.keys[iid] = (fid, tno, rno, path, note)
            self.rows_shown.append(vals)
        self.v_n.set(f'{len(rows)} action(s)' + (f', {late} overdue (red)' if late else '') + ' · double-click opens the MOM')
        self.v_sub.set(f'{len(rows)} shown · the action table of every MOM (Date | Responsible | Description)')

    def mark(self, status, note=None):
        import ppc.features as F
        sel = [self.keys[i] for i in self.tree.selection() if i in self.keys]
        if not sel:
            return
        bg(self, lambda: [F.set_action(f, t, r, status, note if note is not None else n) for f, t, r, p, n in sel], lambda r: self.load())

    def note(self):
        from tkinter import simpledialog
        sel = [self.keys[i] for i in self.tree.selection() if i in self.keys]
        if not sel:
            return
        t = simpledialog.askstring('Note', 'Note for the selected action(s):', initialvalue=sel[0][4], parent=self)
        if t is not None:
            cur = self.tree.set(self.tree.selection()[0], 'Status')
            self.mark(cur if cur in ('open', 'done') else 'open', t)

    def open_mom(self):
        for i in self.tree.selection()[:3]:
            if i in self.keys:
                open_file(self.keys[i][3])


def mom_tab(parent):
    """MOM & Letters tab = the documents + the action tracker"""
    fr = ttk.Frame(parent)
    nb = ttk.Notebook(fr)
    nb.pack(fill='both', expand=True)
    reg_holder = ttk.Frame(nb)
    nb.add(reg_holder, text='  📊 Register (table)  ')
    lib = mom_window(nb)
    nb.add(lib, text='  Documents  ')
    holder = ttk.Frame(nb)
    nb.add(holder, text='  ✅ Action tracker  ')
    state = {'p': None, 'r': None}

    def changed(e=None):
        if nb.select() == str(reg_holder) and state['r'] is None:
            import mom_adv
            state['r'] = mom_adv.register_tab(reg_holder)
            state['r'].pack(fill='both', expand=True)
        if nb.select() == str(holder) and state['p'] is None:
            state['p'] = ActionPanel(holder)
            state['p'].pack(fill='both', expand=True)
    fr.after(200, changed)
    nb.bind('<<NotebookTabChanged>>', changed)
    fr.v_kind, fr.load_choices = lib.v_kind, lib.load_choices
    return fr


class GapsPanel(Panel):
    """days a contractor sent nothing, an Excel without its signed PDF, or a PDF only"""
    def __init__(self, parent, party=None):
        super().__init__(parent, 'Missing reports')
        self.header("Contractors' missing daily reports", 'between their first and last report; Fridays skipped')
        bar = ttk.Frame(self)
        bar.pack(fill='x', padx=12)
        ttk.Label(bar, text='Contractor').pack(side='left')
        self.v_party = tk.StringVar(value=party or 'All')
        self.cb = ttk.Combobox(bar, textvariable=self.v_party, state='readonly', width=18)
        self.cb.pack(side='left', padx=4)
        self.cb.bind('<<ComboboxSelected>>', lambda e: self.load())
        self.v_days = tk.StringVar(value='60')
        ttk.Label(bar, text='  last').pack(side='left')
        sp = ttk.Combobox(bar, textvariable=self.v_days, values=['30', '60', '90', '180', '365', 'all'], width=5, state='readonly')
        sp.pack(side='left', padx=4)
        sp.bind('<<ComboboxSelected>>', lambda e: self.load())
        ttk.Label(bar, text='days').pack(side='left')
        self.v_fri = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text='skip Fridays', variable=self.v_fri, command=self.load).pack(side='left', padx=10)
        self.v_kind = tk.StringVar(value='all')
        for lab, v in (('All problems', 'all'), ('No report', 'no report'), ('Excel without PDF', 'Excel only'), ('PDF only', 'PDF only')):
            ttk.Radiobutton(bar, text=lab, value=v, variable=self.v_kind, command=self.show).pack(side='left', padx=(0, 6))
        cols = ['Date', 'Persian', 'Day', 'Contractor', 'Unit', 'Problem', 'Excel', 'PDF']
        self.cols = cols
        f, self.tree = make_tree(self, cols, {'Date': 90, 'Persian': 85, 'Day': 45, 'Contractor': 120, 'Unit': 160, 'Problem': 220, 'Excel': 50,
                                              'PDF': 50, '_stretch': ('Problem',)}, 20)
        f.pack(fill='both', expand=True, padx=12, pady=6)
        self.tree.tag_configure('none', foreground=RED if not self.dark else '#f08a8a')
        self.tree.tag_configure('half', foreground=ORANGE)
        b = ttk.Frame(self)
        b.pack(fill='x', padx=12, pady=(0, 6))
        ttk.Button(b, text='Export to Excel ...', command=lambda: _export_rows(self, 'Missing reports', cols, self.shown)).pack(side='left')
        self.v_n = tk.StringVar()
        ttk.Label(b, textvariable=self.v_n, foreground=GREY).pack(side='right')
        self.rows, self.shown = [], []
        bg(self, lambda: db.query("SELECT DISTINCT Party FROM doc.Files WHERE Category = 'ContractorDaily' AND Party IS NOT NULL", database=DI.CNT_DB),
           lambda r: self.cb.configure(values=['All'] + sorted(x[0] for x in r)) if not isinstance(r, Exception) else None)
        self.after(100, self.load)

    def load(self):
        import ppc.features as F
        d = self.v_days.get()
        start = None if d == 'all' else dt.date.today() - dt.timedelta(days=int(d))
        party = None if self.v_party.get() == 'All' else self.v_party.get()
        self.v_n.set('looking ...')
        bg(self, lambda: F.gaps(party, start, None, self.v_fri.get()), self._loaded)

    def _loaded(self, rows):
        if isinstance(rows, Exception):
            self.v_n.set(str(rows)[:160])
            return
        self.rows = rows
        self.show()

    def show(self):
        k = self.v_kind.get()
        rows = [r for r in self.rows if k == 'all' or r[3].startswith(k)]
        self.tree.delete(*self.tree.get_children())
        self.shown = []
        for n, (d, p, u, prob, x, pdf) in enumerate(rows):
            vals = (d.isoformat(), jal(d.isoformat()), d.strftime('%a'), p, u, prob, x, pdf)
            self.shown.append(vals)
            self.tree.insert('', 'end', values=vals, tags=(['odd'] if n % 2 else []) + ['none' if prob == 'no report' else 'half'])
        c = {}
        for r in rows:
            c[r[3]] = c.get(r[3], 0) + 1
        self.v_n.set(f'{len(rows)} day(s): ' + ', '.join(f'{v} {k2}' for k2, v in c.items()))


class ComparePanel(Panel):
    """a contractor's own daily Excel of a day vs what we entered in our daily PMS"""
    def __init__(self, parent, party=None, day=None):
        super().__init__(parent, 'Compare')
        self.header('Their daily Excel vs our daily PMS', 'by Activity ID: today, cumulative and progress %')
        self.day = day or dt.date.today()
        bar = ttk.Frame(self)
        bar.pack(fill='x', padx=12)
        ttk.Label(bar, text='Contractor').pack(side='left')
        self.v_party = tk.StringVar(value=party if party and party != 'All' else 'Soleh Iran')
        self.cb = ttk.Combobox(bar, textvariable=self.v_party, state='readonly', width=18,
                               values=['Soleh Iran', 'Farjud-Sekaf', 'Ehdas', 'Exir Sanaat', 'IGC'])
        self.cb.pack(side='left', padx=4)
        ttk.Button(bar, text='◀', width=3, command=lambda: self.go(-1)).pack(side='left', padx=(10, 0))
        self.v_day = tk.StringVar()
        ttk.Button(bar, textvariable=self.v_day, command=self.pick).pack(side='left', padx=2)
        ttk.Button(bar, text='▶', width=3, command=lambda: self.go(1)).pack(side='left')
        self.v_prob = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text='only differences', variable=self.v_prob, command=self.load).pack(side='left', padx=10)
        ttk.Button(bar, text='Compare', command=self.load).pack(side='left')
        self.v_info = tk.StringVar()
        tk.Label(self, textvariable=self.v_info, bg=self.BG, fg=self.FG, wraplength=1100, justify='left', anchor='w').pack(fill='x', padx=12, pady=4)
        cols = ['Result', 'Activity ID', 'Activity', 'Their today', 'Our today', 'Their cumulative', 'Our cumulative', 'Their %', 'Our %',
                'Their sheet', 'Our sheet']
        self.cols = cols
        f, self.tree = make_tree(self, cols, {'Result': 120, 'Activity ID': 150, 'Activity': 260, 'Their today': 80, 'Our today': 80,
                                              'Their cumulative': 95, 'Our cumulative': 95, 'Their %': 70, 'Our %': 70, 'Their sheet': 90,
                                              'Our sheet': 80, '_stretch': ('Activity',)}, 20, {c: 'e' for c in cols[3:9]})
        f.pack(fill='both', expand=True, padx=12, pady=4)
        self.tree.tag_configure('differs', foreground=RED if not self.dark else '#f08a8a')
        self.tree.tag_configure('only', foreground=ORANGE)
        b = ttk.Frame(self)
        b.pack(fill='x', padx=12, pady=(0, 6))
        ttk.Button(b, text='Export to Excel ...', command=lambda: _export_rows(self, f'{self.v_party.get()} {self.day} vs PMS', cols, self.shown)).pack(side='left')
        self.shown = []
        self.set_day(self.day)

    def set_day(self, d):
        self.day = d
        self.v_day.set(f'{d.isoformat()}  ({jal(d.isoformat())})')
        self.load()

    def go(self, n):
        self.set_day(self.day + dt.timedelta(days=n))

    def pick(self):
        def days():
            return {dt.date.fromisoformat(r[0]) for r in db.query(
                f"SELECT DISTINCT CONVERT(varchar(10), DocDate, 23) FROM doc.Files WHERE Party = {db.lit(self.v_party.get())} AND Missing = 0 "
                "AND Ext IN ('.xlsx', '.xlsm', '.xlsb') AND DocDate IS NOT NULL", database=DI.CNT_DB) if r and r[0] != 'NULL'}
        pick_dates(self, self.day, self.day, lambda a, b: self.set_day(a), days, False, 'Compare: day')

    def load(self):
        import ppc.features as F
        self.v_info.set('reading their file and our daily PMS ...')
        args = (self.v_party.get(), self.day, self.v_prob.get())
        self._tok = tok = getattr(self, '_tok', 0) + 1
        bg(self, lambda: F.compare_contractor(*args), lambda r: self._done(r) if tok == self._tok else None)

    def _done(self, r):
        if isinstance(r, Exception):
            self.v_info.set(f'{type(r).__name__}: {str(r)[:300]}')
            return
        rows, info = r
        self.v_info.set(info)
        self.tree.delete(*self.tree.get_children())
        self.shown = []
        num = lambda v: '' if v is None else (f'{v:,.3f}'.rstrip('0').rstrip('.') if abs(v) >= 1 or v == 0 else f'{v:.4f}')
        for n, x in enumerate(rows):
            vals = (x[0], x[1], x[2], num(x[3]), num(x[4]), num(x[5]), num(x[6]), pct(x[7]) if x[7] is not None else '',
                    pct(x[8]) if x[8] is not None else '', x[9] or '', x[10] or '')
            self.shown.append(vals)
            tag = 'differs' if x[0] == 'differs' else ('only' if x[0].startswith('only') else '')
            self.tree.insert('', 'end', values=vals, tags=(['odd'] if n % 2 else []) + ([tag] if tag else []))


class DraftPanel(Panel):
    """the next WPA: last invoice's lines + this period's claim from our daily PMS"""
    def __init__(self, parent):
        super().__init__(parent, 'Next invoice draft')
        self.header('Next invoice (WPA) draft', 'the last final invoice + our daily PMS on the period end; values only - check and copy into the invoice')
        self.day = dt.date.today()
        bar = ttk.Frame(self)
        bar.pack(fill='x', padx=12)
        self.v_pkg = tk.StringVar(value='Overall')
        for p in ('Overall', 'Storage Tanks'):
            ttk.Radiobutton(bar, text=p, value=p, variable=self.v_pkg, command=self.load).pack(side='left', padx=(0, 8))
        ttk.Label(bar, text='Period end').pack(side='left', padx=(10, 4))
        self.v_day = tk.StringVar()
        ttk.Button(bar, textvariable=self.v_day, command=self.pick).pack(side='left')
        self.v_top = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text='only unit level and above', variable=self.v_top, command=self.show).pack(side='left', padx=10)
        ttk.Button(bar, text='Export the draft to Excel ...', command=self.export).pack(side='right')
        self.v_info = tk.StringVar()
        tk.Label(self, textvariable=self.v_info, bg=self.BG, fg=self.FG, wraplength=1100, justify='left', anchor='w').pack(fill='x', padx=12, pady=4)
        self.holder = ttk.Frame(self)
        self.holder.pack(fill='both', expand=True, padx=12, pady=4)
        self.cols, self.rows = [], []
        self.v_day.set(f'{self.day}  ({jal(self.day.isoformat())})')
        self.after(100, self.load)

    def pick(self):
        pick_dates(self, self.day, self.day, lambda a, b: (setattr(self, 'day', a), self.v_day.set(f'{a}  ({jal(a.isoformat())})'), self.load()),
                   None, False, 'Invoice draft: period end')

    def load(self):
        import ppc.features as F
        self.v_info.set('building the draft ...')
        args = (self.v_pkg.get(), self.day)
        bg(self, lambda: F.invoice_draft(*args), self._done)

    def _done(self, r):
        if isinstance(r, Exception):
            self.v_info.set(f'{type(r).__name__}: {str(r)[:300]}')
            return
        self.cols, self.rows, info = r
        self.v_info.set(info)
        self.show()

    def show(self):
        for w in self.holder.winfo_children():
            w.destroy()
        if not self.cols:
            return
        f, t = make_tree(self.holder, self.cols, dict({c: 110 for c in self.cols}, **{'Activity ID': 140, 'Activity': 320, 'Source': 200,
                                                                                    '_stretch': ('Activity',)}), 22, {c: 'e' for c in self.cols[2:7]})
        f.pack(fill='both', expand=True)
        rows = [r for r in self.rows if not self.v_top.get() or not r[0] or r[0].count('.') <= 3]
        fill(t, [(r[0], r[1], pct(r[2], 3), pct(r[3], 4), pct(r[4]), pct(r[5]), pct(r[6]), r[7]) for r in rows])

    def export(self):
        if not self.rows:
            return
        rows = [[r[0], r[1]] + [('' if v is None else f'{v * 100:.6f}%') for v in r[2:7]] + [r[7]] for r in self.rows]
        _export_rows(self, f'WPA draft {self.v_pkg.get()} {self.day}', self.cols, rows)


class StatsPanel(Panel):
    """their own daily numbers over time (cnt.* tables): manpower, machinery, their overall %, and the latest day in detail"""
    SPANS = [('Last 30 days', 30), ('Last 90 days', 90), ('Last 12 months', 365), ('Everything', 0)]

    def __init__(self, parent):
        super().__init__(parent, "Contractors' numbers")
        self.header("📊 Their own numbers", "from the contractors' daily Excels (cnt.* tables in " + DI.CNT_DB + ')')
        self.ok = self._ready()
        if not self.ok:
            tk.Label(self, text="The contractor tables are not built yet.\n\nImport files tab > Add folder > the contractor folder (File > Folders) (or a contractor's "
                               "folder), then Import.\nThe tables are built by themselves after the import.",
                     bg=self.BG, fg=ORANGE, font=('Segoe UI', 12), justify='center').pack(pady=40)
            return
        bar = tk.Frame(self, bg=self.BG)
        bar.pack(fill='x', padx=12)
        tk.Label(bar, text='Contractor', bg=self.BG, fg=self.FG).pack(side='left')
        self.v_party = tk.StringVar()
        self.cb = ttk.Combobox(bar, textvariable=self.v_party, state='readonly', width=20)
        self.cb.pack(side='left', padx=6)
        self.cb.bind('<<ComboboxSelected>>', lambda e: self.load())
        self.v_span = tk.IntVar(value=90)
        for t, v in self.SPANS:
            ttk.Radiobutton(bar, text=t, value=v, variable=self.v_span, command=self.load).pack(side='left', padx=4)
        ttk.Button(bar, text='↻', width=3, command=self.load).pack(side='right')
        ttk.Button(bar, text='Export days to Excel ...', command=lambda: _export_rows(
            self, f'{self.v_party.get()} daily numbers', ['Day', 'Manpower', 'Direct', 'Indirect', 'Machinery', 'Their actual %', 'Their plan %'],
            [(d, m, di, ind, q, pct(a), pct(p)) for d, m, di, ind, q, a, p in self.days])).pack(side='right', padx=6)
        # KPI tiles
        self.tiles = tk.Frame(self, bg=self.BG)
        self.tiles.pack(fill='x', padx=8, pady=(8, 2))
        self.kpi = {}
        for key, title, col in (('day', 'Latest report', TEAL), ('mp', 'Manpower that day', ORANGE), ('avg', 'Average manpower', '#7a5cc4'),
                                ('mc', 'Machinery that day', '#2f8f5b'), ('act', 'Their overall actual', TEAL), ('gap', 'Days without a report', RED)):
            self.kpi[key] = tile(self.tiles, title, col, self.dark)
        # chart
        self.cv = tk.Canvas(self, height=230, bg=self.BG, highlightthickness=0)
        self.cv.pack(fill='both', expand=True, padx=12, pady=4)
        self.cv.bind('<Configure>', lambda e: self.draw())
        self.cv.bind('<Motion>', self.hover)
        self.cv.bind('<Leave>', lambda e: self.cv.delete('hover'))
        import chartfx      # 2026-11-24: grow when drawn, wheel = zoom the days, drag = move, double-click = all
        self.zoom = chartfx.Zoom(self.cv, lambda: (0, self._n()) if len(self.days) > 2 else None, self.draw, lambda: (56, 56), min_span=5)
        self.cv.bind('<ButtonRelease-1>', self.click, add='+')
        # the chosen day in detail
        self.v_detail = tk.StringVar(value='')
        tk.Label(self, textvariable=self.v_detail, bg=self.BG, fg=self.ACC, font=('Segoe UI', 11, 'bold'), anchor='w').pack(fill='x', padx=12)
        nb = ttk.Notebook(self)
        nb.pack(fill='both', expand=True, padx=12, pady=(2, 8))
        spec = {'mp': (' 👷 Manpower ', ['Kind', 'Group', 'Trade', 'Local day', 'Local night', 'Non-local day', 'Non-local night', 'Rest', 'Total']),
                'mc': (' 🚜 Machinery ', ['Category', 'Discipline', 'Machine', 'Day', 'Night', 'Idle', 'Repair']),
                'act': (' ⚙ Activities that moved ', ['Sheet', 'Activity ID', 'Activity', 'UOM', 'Today', 'Up to now', 'Actual %', 'Plan %']),
                'nar': (' 📝 Site activities & concerns ', ['Section', 'Text'])}
        self.trees = {}
        for key, (title, cols) in spec.items():
            fr = ttk.Frame(nb)
            nb.add(fr, text=title)
            widths = {c: 90 for c in cols}
            widths.update({'Trade': 260, 'Machine': 260, 'Activity': 280, 'Text': 900, 'Group': 160, 'Section': 200, '_stretch': ('Trade', 'Machine', 'Activity', 'Text')})
            f, t = make_tree(fr, cols, widths, 8, {c: 'e' for c in cols if c not in ('Kind', 'Group', 'Trade', 'Category', 'Discipline', 'Machine', 'Sheet',
                                                                                       'Activity ID', 'Activity', 'UOM', 'Section', 'Text')})
            f.pack(fill='both', expand=True)
            self.trees[key] = t
        self.days, self.sel = [], None
        self.after(50, self.load_parties)

    def _ready(self):
        try:
            return int(db.query("SELECT CASE WHEN OBJECT_ID('cnt.Report') IS NULL THEN 0 ELSE 1 END", database=DI.CNT_DB)[0][0]) == 1
        except Exception:
            return False

    def load_parties(self):
        bg(self, lambda: db.query("SELECT Party, COUNT(*) FROM cnt.Report WHERE Party IS NOT NULL AND ReportDate IS NOT NULL "
                                  "GROUP BY Party ORDER BY COUNT(*) DESC", database=DI.CNT_DB), self._parties)

    def _parties(self, rows):
        if isinstance(rows, Exception) or not rows:
            self.v_sub.set('no contractor tables yet' if not isinstance(rows, Exception) else str(rows)[:150])
            return
        self.cb.configure(values=[r[0] for r in rows])
        self.v_party.set(rows[0][0])
        self.load()

    def load(self):
        party, span = self.v_party.get(), self.v_span.get()
        if not party:
            return
        since = f" AND ReportDate >= '{(dt.date.today() - dt.timedelta(days=span)).isoformat()}'" if span else ''
        sql = ("SELECT CONVERT(varchar(10), ReportDate, 23), ManpowerToday, DirectToday, IndirectToday, MachineryToday, OverallActual, OverallPlan "
               f"FROM cnt.vDaily WHERE Party = {db.lit(party)}{since} ORDER BY ReportDate")
        self._tok = tok = getattr(self, '_tok', 0) + 1
        bg(self, lambda: db.query(sql, database=DI.CNT_DB), lambda r: self._loaded(r) if tok == self._tok else None)

    def _loaded(self, rows):
        if isinstance(rows, Exception):
            self.v_sub.set(str(rows)[:200])
            return
        f = lambda v: None if v in (None, '', 'NULL') else float(v)
        self.days = [(r[0], f(r[1]), f(r[2]), f(r[3]), f(r[4]), f(r[5]), f(r[6])) for r in rows]
        D = self.days
        if not D:
            for k in self.kpi:
                self.kpi[k]('-', '')
            self.draw()
            return
        last = D[-1]
        mps = [d[1] for d in D if d[1]]
        span_days = (dt.date.fromisoformat(D[-1][0]) - dt.date.fromisoformat(D[0][0])).days + 1
        have = {d[0] for d in D}
        missing = sum(1 for i in range(span_days) if (dt.date.fromisoformat(D[0][0]) + dt.timedelta(days=i)).isoformat() not in have
                      and (dt.date.fromisoformat(D[0][0]) + dt.timedelta(days=i)).weekday() != 4)
        acts = [d for d in D if d[5] is not None]
        self.zoom.view = None
        self._grown = False
        self.kpi['day'](jal(last[0]), last[0])
        self.kpi['mp'](f'{last[1]:,.0f}' if last[1] is not None else '-', f'direct {last[2] or 0:,.0f} / indirect {last[3] or 0:,.0f}')
        self.kpi['avg'](f'{sum(mps) / len(mps):,.0f}' if mps else '-', f'peak {max(mps):,.0f}' if mps else '')
        self.kpi['mc'](f'{last[4]:,.0f}' if last[4] is not None else '-', 'machines / machine-hours as reported')
        self.kpi['act'](pct(acts[-1][5]) if acts else '-', (f'plan {pct(acts[-1][6])}' if acts and acts[-1][6] is not None else 'their top PMS row'))
        self.kpi['gap'](str(missing), f'in {span_days} days (Fridays not counted)')
        self.draw()
        self.show_day(last[0])

    # ---------------------------------------------------------------- chart
    def _geo(self):
        w, h = max(self.cv.winfo_width(), 200), max(self.cv.winfo_height(), 120)
        return w, h, 56, 56, 18, 28            # width, height, left, right, top, bottom

    def _n(self):
        D = self.days
        return max((dt.date.fromisoformat(D[-1][0]) - dt.date.fromisoformat(D[0][0])).days, 1) if D else 1

    def _span(self):
        v = self.zoom.view if hasattr(self, 'zoom') else None
        return v if v else (0, self._n())

    def draw(self, frac=None):
        c = self.cv
        if frac is None and self.days and not getattr(self, '_grown', True):
            import chartfx
            self._grown = True
            return chartfx.grow(c, self.draw)
        frac = 1.0 if frac is None else frac
        c.delete('all')
        D = self.days
        w, h, L, R, T_, B = self._geo()
        grid, axis = ('#3a4148', '#9aa4ad') if self.dark else ('#e3e8ec', '#777')
        if not D:
            c.create_text(w / 2, h / 2, text='no reports in this period', fill=axis, font=('Segoe UI', 11))
            return
        d0 = dt.date.fromisoformat(D[0][0])
        lo, hi = self._span()
        n = max(hi - lo, 1)
        X = lambda d: L + (w - L - R) * ((dt.date.fromisoformat(d) - d0).days - lo) / n
        D = [d for d in D if lo - 1 <= (dt.date.fromisoformat(d[0]) - d0).days <= hi + 1 and X(d[0]) <= L + (w - L - R) * frac + 1] or D[:1]
        top = max([d[1] or 0 for d in D] + [d[4] or 0 for d in D] + [1]) * 1.1
        Y = lambda v: h - B - (h - B - T_) * (v or 0) / top
        Yp = lambda v: h - B - (h - B - T_) * (v or 0)
        for i in range(5):
            y = T_ + (h - B - T_) * i / 4
            c.create_line(L, y, w - R, y, fill=grid)
            c.create_text(L - 6, y, text=f'{top * (4 - i) / 4:,.0f}', anchor='e', fill=axis, font=('Segoe UI', 8))
            c.create_text(w - R + 6, y, text=f'{(4 - i) * 25}%', anchor='w', fill=axis, font=('Segoe UI', 8))
        bw = max(1.5, min(14, (w - L - R) / (n + 1) * 0.7))
        for d in D:
            x = X(d[0])
            if d[1]:
                c.create_rectangle(x - bw / 2, Y(d[1]), x + bw / 2, h - B, fill=ORANGE, outline='', tags=('bar',))
        pts = [(X(d[0]), Y(d[4])) for d in D if d[4] is not None]
        if len(pts) > 1:
            c.create_line(*[v for p in pts for v in p], fill='#2f8f5b', width=2, smooth=True)
        pa = [(X(d[0]), Yp(d[5])) for d in D if d[5] is not None]
        if len(pa) > 1:
            c.create_line(*[v for p in pa for v in p], fill=self.ACC, width=3)
        pp = [(X(d[0]), Yp(d[6])) for d in D if d[6] is not None]
        if len(pp) > 1:
            c.create_line(*[v for p in pp for v in p], fill=self.ACC, width=1, dash=(4, 3))
        step = max(1, len(D) // 8)
        for d in D[::step]:
            c.create_text(X(d[0]), h - B + 12, text=jal(d[0])[2:] if jal(d[0]) else d[0][5:], fill=axis, font=('Segoe UI', 8))
        lx = L + 4
        for col, txt, dash in ((ORANGE, 'manpower', None), ('#2f8f5b', 'machinery', None), (self.ACC, 'their actual %', None), (self.ACC, 'their plan %', (4, 3))):
            c.create_line(lx, 8, lx + 18, 8, fill=col, width=3 if not dash else 1, dash=dash)
            c.create_text(lx + 22, 8, text=txt, anchor='w', fill=axis, font=('Segoe UI', 8))
            lx += 40 + 6 * len(txt)
        if self.sel and L <= X(self.sel) <= w - R:
            x = X(self.sel)
            c.create_line(x, T_, x, h - B, fill=RED, dash=(2, 2))
        c.create_rectangle(0, 0, L - 1, h - B + 2, fill=self.BG, outline='', tags='mask')
        c.create_rectangle(w - R + 1, 0, w, h - B + 2, fill=self.BG, outline='', tags='mask')
        for i in range(5):
            y = T_ + (h - B - T_) * i / 4
            c.create_text(L - 6, y, text=f'{top * (4 - i) / 4:,.0f}', anchor='e', fill=axis, font=('Segoe UI', 8))
            c.create_text(w - R + 6, y, text=f'{(4 - i) * 25}%', anchor='w', fill=axis, font=('Segoe UI', 8))
        c.create_text(w - R, h - 2, text=self.zoom.hint(), anchor='se', fill=axis, font=('Segoe UI', 7))

    def _near(self, e):
        D = self.days
        if not D:
            return None
        w, h, L, R, T_, B = self._geo()
        d0 = dt.date.fromisoformat(D[0][0])
        lo, hi = self._span()
        k = lo + (e.x - L) / max(w - L - R, 1) * (hi - lo)
        return min(D, key=lambda d: abs((dt.date.fromisoformat(d[0]) - d0).days - k))

    def hover(self, e):
        d = self._near(e)
        self.cv.delete('hover')
        if not d:
            return
        txt = f"{d[0]}  {jal(d[0])}\nmanpower {d[1] or 0:,.0f}   machinery {d[4] or 0:,.0f}" + (f'\nactual {pct(d[5])}' if d[5] is not None else '')
        x = min(e.x + 12, self.cv.winfo_width() - 210)
        t = self.cv.create_text(x + 8, e.y + 8, text=txt, anchor='nw', font=('Segoe UI', 9), fill=self.FG if self.dark else '#222', tags='hover')
        bb = self.cv.bbox(t)
        r = self.cv.create_rectangle(bb[0] - 6, bb[1] - 4, bb[2] + 6, bb[3] + 4, fill='#2a3036' if self.dark else '#fffbe6',
                                     outline='#6cb6d9' if self.dark else '#d8c37a', tags='hover')
        self.cv.tag_raise(t, r)

    def click(self, e):
        if getattr(self, 'zoom', None) and self.zoom.dragging:
            return
        d = self._near(e)
        if d:
            self.show_day(d[0])

    def show_day(self, day):
        self.sel = day
        self.draw()
        party = self.v_party.get()
        self.v_detail.set(f'{party} - {day}  ({jal(day)})   ·   click the chart to see another day')
        P = db.lit(party)
        fids = f"(SELECT FileID FROM cnt.Report WHERE Party = {P} AND ReportDate = '{day}')"
        q = {'mp': f"SELECT Kind, Grp, Trade, LocalDay, LocalNight, NonLocalDay, NonLocalNight, ISNULL(LocalRest, 0) + ISNULL(NonLocalRest, 0), Total "
                   f"FROM cnt.Manpower WHERE FileID IN {fids} ORDER BY Kind, RowNo",
             'mc': f"SELECT Category, Discipline, Machine, DayCnt, NightCnt, Idle, Repair FROM cnt.Machinery WHERE FileID IN {fids} ORDER BY RowNo",
             'act': f"SELECT TOP 2000 Sheet, ActivityID, TaskName, UOM, QtyToday, QtyNow, ActPctNow, PlanPctNow FROM cnt.Progress WHERE FileID IN {fids} "
                    "AND (QtyToday > 0 OR ActPctToday > 0) ORDER BY Sheet, RowNo",
             'nar': f"SELECT Section, Text FROM cnt.Narrative WHERE FileID IN {fids} ORDER BY FileID, RowNo"}
        self._dtok = tok = getattr(self, '_dtok', 0) + 1

        def work():
            return {k: db.query(s, database=DI.CNT_DB) for k, s in q.items()}

        def done(r):
            if tok != self._dtok or isinstance(r, Exception):
                return
            numf = lambda v: '' if v in (None, '', 'NULL') else (f'{float(v):,.2f}'.rstrip('0').rstrip('.'))
            for k, rows in r.items():
                out = []
                for x in rows:
                    x = [nn(v) for v in x]
                    if k == 'act':
                        x = x[:4] + [numf(x[4]), numf(x[5]), pct(x[6]) if x[6] else '', pct(x[7]) if x[7] else '']
                    elif k in ('mp', 'mc'):
                        x = [v if i < 3 else numf(v) for i, v in enumerate(x)]
                    out.append(x)
                fill(self.trees[k], out)
        bg(self, work, done)


def tile(parent, title, color, dark=False):
    """a small KPI card with a coloured stripe; returns set(big, small)"""
    BG = '#2a3036' if dark else '#ffffff'
    FG = '#e6e6e6' if dark else '#222'
    MUT = '#9aa4ad' if dark else '#6b7680'
    outer = tk.Frame(parent, bg='#3a4148' if dark else '#dfe5ea')
    outer.pack(side='left', fill='both', expand=True, padx=4, pady=2)
    f = tk.Frame(outer, bg=BG)
    f.pack(fill='both', expand=True, padx=1, pady=1)
    tk.Frame(f, bg=color, width=5).pack(side='left', fill='y')
    box = tk.Frame(f, bg=BG)
    box.pack(side='left', fill='both', expand=True, padx=10, pady=6)
    tk.Label(box, text=title.upper(), bg=BG, fg=MUT, font=('Segoe UI', 8, 'bold'), anchor='w').pack(anchor='w')
    big = tk.Label(box, text='…', bg=BG, fg=color if color != RED else FG, font=('Segoe UI', 17, 'bold'), anchor='w')
    big.pack(anchor='w')
    small = tk.Label(box, text='', bg=BG, fg=MUT, font=('Segoe UI', 8), anchor='w')
    small.pack(anchor='w')

    def set_(b, s=''):
        big.configure(text=b)
        small.configure(text=s)
    return set_


def contractor_tab(parent):
    """Contractors tab = their daily files + their own numbers over time"""
    fr = ttk.Frame(parent)
    nb = ttk.Notebook(fr)
    nb.pack(fill='both', expand=True)
    files = ContractorWindow(nb)
    nb.add(files, text='  📂 Daily files  ')
    holder = ttk.Frame(nb)
    nb.add(holder, text='  📊 Their numbers  ')
    state = {'p': None}

    def changed(e=None):
        if nb.select() == str(holder) and state['p'] is None:
            state['p'] = StatsPanel(holder)
            state['p'].pack(fill='both', expand=True)
    nb.bind('<<NotebookTabChanged>>', changed)
    fr.files, fr.nb, fr.holder = files, nb, holder
    return fr


TABS = [('lib', '  🔍 Documents  ', lambda p: LibraryWindow(p))]     # MOM & Letters, Invoices, Contractors, Weekly & plans removed 2026-11-25


def add_tabs(app, nb, index):
    """the pages as tabs of the main window, built the first time they are opened"""
    app.doc_tabs = {}
    for i, (key, text, make) in enumerate(TABS):
        fr = ttk.Frame(nb)
        nb.insert(index + i, fr, text=text)
        app.doc_tabs[key] = {'frame': fr, 'make': make, 'panel': None}

    def build(key):
        t = app.doc_tabs[key]
        if t['panel'] is None:
            t['panel'] = t['make'](t['frame'])
            t['panel'].pack(fill='both', expand=True)
        return t['panel']

    def changed(e=None):
        sel = nb.select()
        for key, t in app.doc_tabs.items():
            if sel == str(t['frame']):
                build(key)
    nb.bind('<<NotebookTabChanged>>', changed, add='+')
    app.doc_tab_build = build


def show_tab(app, key, kind=None):
    t = app.doc_tabs[key]
    app.nb.select(t['frame'])
    p = app.doc_tab_build(key)
    if kind and hasattr(p, 'v_kind'):
        p.v_kind.set(kind)
        p.load_choices()


def show_cnt_numbers(app):
    fr = show_tab(app, 'cnt') or app.doc_tabs['cnt']['panel']
    try:
        fr.nb.select(fr.holder)
    except Exception:
        pass


def add_menu(app, menubar):
    """the Documents menu of the main window (opens the tabs)"""
    d = tk.Menu(menubar, tearoff=0)
    d.add_command(label='🔍  Search all documents', command=lambda: show_tab(app, 'lib'))
    menubar.add_cascade(label='Documents', menu=d)
    return d
