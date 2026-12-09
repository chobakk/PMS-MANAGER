"""MOM & Letters register (added 2026-11-25): an Excel-like table of every MOM and letter

    one row per MOM / letter (Word + signed PDF of one number = one row), with Status / Owner / Reply due / Note that the team
    keeps here, the open / overdue action items of the MOM, the number of attachments, and "Found in" = where the search words
    were found (name, Word text, scanned text read by OCR, action table).  Click a row: the text inside, the Excel sheets, the
    attachments and the linked files on the right (search words marked).

    Search:   words   "phrase"   a OR b   -without   no:0617  name:  text:  action:
    Buttons:  update from the folder · read scans (OCR) · export the table · export everything about the MOMs and letters
"""
import datetime as dt, os, threading, time, tkinter as tk
from tkinter import ttk, filedialog, messagebox

import docs_ui as U
import app_tools as T
from ppc import db
from ppc import docindex as DI
from ppc import momdata as M
from ppc.dates import jalali_to_gregorian

MOM_ROOT = DI.OFFICE + r'\3-MOM & Letter'
COLS = ['Status', 'Kind', 'Date', 'Persian', 'No.', 'Party', 'Subject', 'Files', 'Att.', 'Actions open/all', 'Overdue', 'Next due',
        'Reply due', 'Owner', 'Note', 'Found in']
WIDTHS = {'Status': 82, 'Kind': 55, 'Date': 82, 'Persian': 78, 'No.': 140, 'Party': 105, 'Subject': 330, 'Files': 48, 'Att.': 38,
          'Actions open/all': 90, 'Overdue': 58, 'Next due': 82, 'Reply due': 82, 'Owner': 100, 'Note': 180, 'Found in': 380,
          '_stretch': ('Subject',)}
STATUS_FILTER = ['All', 'Open', 'In progress', 'Closed', 'No action', '(not set)']
HELP = ('Search words\n'
        '  safety hse           all the words\n'
        '  "land handover"      the exact phrase\n'
        '  safety OR hse        one of them\n'
        '  -draft               without the word\n'
        '  no:0617              only in the number / file name      name:اخطار\n'
        '  text:تعدیل           only inside the files (Word text, scans)      action:ASME   only in the action tables\n\n'
        'Persian and Arabic spellings (ي ی, ك ک) and digits (۱ ١ 1) are found together.\n\n'
        'Status (your decision, saved in the database for the whole team)\n'
        '  Open / In progress / Closed / No action. Grey "Open"/"Closed" without bold = worked out from the MOM action table.\n'
        '  Red row = overdue action or reply due date passed.\n\n'
        'Attachments (Att.)\n'
        '  files named "… پیوست نامه شماره 0669 …", and documents that name each other (in the file name or inside the text).\n'
        '  They are listed on the right under 📎 Attachments & linked and can be copied together with the letter.')


def parse_date(t):
    t = (t or '').strip().translate(DI.FA_DIGITS).replace('/', '-').replace('.', '-')
    if not t:
        return ''
    try:
        y, m, d = [int(x) for x in t.split('-')]
        if y < 1700:
            return jalali_to_gregorian(y, m, d).isoformat()
        return dt.date(y, m, d).isoformat()
    except (ValueError, TypeError):
        raise ValueError(f'"{t}" is not a date (use 2026-11-25 or 1405/09/05)')


class EditDialog(U.Window):
    def __init__(self, parent, rows, on_ok):
        super().__init__(parent, f'Status, owner, reply date, note - {len(rows)} selected', '520x330')
        self.on_ok = on_ok
        r0 = rows[0]
        f = ttk.Frame(self)
        f.pack(fill='both', expand=True, padx=14, pady=12)
        f.columnconfigure(1, weight=1)
        ttk.Label(f, text=(r0['no'] or r0['name'])[:70] + ('  + %d more' % (len(rows) - 1) if len(rows) > 1 else ''),
                  font=('Segoe UI', 10, 'bold')).grid(row=0, column=0, columnspan=2, sticky='w', pady=(0, 8))
        same = lambda k: r0[k] if all(r[k] == r0[k] for r in rows) else ''
        self.v_st = tk.StringVar(value=same('status') if rows[0]['status_set'] else '')
        self.v_ow = tk.StringVar(value=same('owner'))
        self.v_rd = tk.StringVar(value=same('reply_due'))
        for i, (lab, w) in enumerate((('Status', ttk.Combobox(f, textvariable=self.v_st, values=[''] + M.STATUSES, state='readonly')),
                                      ('Owner (who follows it up)', ttk.Entry(f, textvariable=self.v_ow)),
                                      ('Reply / due date', ttk.Entry(f, textvariable=self.v_rd))), 1):
            ttk.Label(f, text=lab).grid(row=i, column=0, sticky='w', pady=3)
            w.grid(row=i, column=1, sticky='ew', pady=3, padx=6)
        ttk.Label(f, text='  2026-11-25  or  1405/09/05', foreground=U.GREY).grid(row=4, column=1, sticky='w')
        ttk.Label(f, text='Note').grid(row=5, column=0, sticky='nw', pady=3)
        self.t = tk.Text(f, height=5, wrap='word', font=('Segoe UI', 10))
        self.t.grid(row=5, column=1, sticky='nsew', pady=3, padx=6)
        self.t.insert('1.0', same('note'))
        f.rowconfigure(5, weight=1)
        b = ttk.Frame(self)
        b.pack(fill='x', padx=14, pady=(0, 12))
        ttk.Button(b, text='Save', command=self.ok).pack(side='right')
        ttk.Button(b, text='Cancel', command=self.destroy).pack(side='right', padx=6)

    def ok(self):
        try:
            rd = parse_date(self.v_rd.get())
        except ValueError as e:
            messagebox.showwarning('Date', str(e), parent=self)
            return
        self.on_ok(dict(status=self.v_st.get() or None, owner=self.v_ow.get().strip(), reply_due=rd, note=self.t.get('1.0', 'end').strip()))
        self.destroy()


class RegisterPanel(U.Panel):
    def __init__(self, parent):
        super().__init__(parent, 'MOM & Letters register')
        self.header('MOM & Letters register', 'one row per MOM / letter · status, owner, actions, attachments · search inside the files')
        self.rng = (None, None)
        self.groups, self.shown, self.hl = [], [], []
        self.by_gid = {}
        self.job, self.stop_flag, self.log_q = None, False, []
        self.paths_of = {}
        self._tok = 0
        self.build()
        self.after(150, self.reload)
        self.after(400, self.poll)
        self.after(900, self.ocr_info)

    # ------------------------------------------------------------ layout
    def build(self):
        bar = ttk.Frame(self)
        bar.pack(fill='x', padx=12)
        r1 = ttk.Frame(bar)
        r1.pack(fill='x', pady=2)
        self.v_kind = tk.StringVar(value='All')
        for lab, v in (('All', 'All'), ('MOM', 'MOM'), ('Letters', 'Letter')):
            ttk.Radiobutton(r1, text=lab, value=v, variable=self.v_kind, command=self.reload).pack(side='left', padx=(0, 8))
        ttk.Separator(r1, orient='vertical').pack(side='left', fill='y', padx=6)
        ttk.Label(r1, text='Status').pack(side='left')
        self.v_status = tk.StringVar(value='All')
        cb = ttk.Combobox(r1, textvariable=self.v_status, values=STATUS_FILTER, state='readonly', width=11)
        cb.pack(side='left', padx=4)
        cb.bind('<<ComboboxSelected>>', lambda e: self.render())
        ttk.Label(r1, text='Party').pack(side='left', padx=(6, 0))
        self.v_party = tk.StringVar(value='All')
        self.cb_party = ttk.Combobox(r1, textvariable=self.v_party, state='readonly', width=20, values=['All'])
        self.cb_party.pack(side='left', padx=4)
        self.cb_party.bind('<<ComboboxSelected>>', lambda e: self.reload())
        ttk.Button(r1, text='📅 Dates ...', command=self.pick).pack(side='left', padx=(8, 0))
        self.v_rng = tk.StringVar(value='any date')
        ttk.Label(r1, textvariable=self.v_rng, foreground=self.ACC).pack(side='left', padx=6)
        ttk.Button(r1, text='✕', width=3, command=lambda: self.set_rng(None, None)).pack(side='left')
        self.flags = {}
        for key, lab in (('open', 'open actions'), ('late', 'overdue'), ('att', 'with attachments'), ('noset', 'no status yet')):
            v = tk.BooleanVar(value=False)
            self.flags[key] = v
            ttk.Checkbutton(r1, text=lab, variable=v, command=self.render).pack(side='left', padx=(10, 0))

        r2 = ttk.Frame(bar)
        r2.pack(fill='x', pady=2)
        ttk.Label(r2, text='🔎 Search').pack(side='left')
        self.v_q = tk.StringVar()
        e = ttk.Entry(r2, textvariable=self.v_q, width=42)
        e.pack(side='left', padx=4)
        e.bind('<Return>', lambda ev: self.reload())
        self.v_inside = tk.BooleanVar(value=True)
        ttk.Checkbutton(r2, text='inside the files too (Word, scans, actions)', variable=self.v_inside).pack(side='left', padx=4)
        ttk.Button(r2, text='Search', command=self.reload).pack(side='left', padx=4)
        ttk.Button(r2, text='Clear', command=self.clear).pack(side='left')
        ttk.Button(r2, text='?', width=3, command=lambda: messagebox.showinfo('Register help', HELP, parent=self)).pack(side='left', padx=4)
        ttk.Label(r2, text='   Filter the table').pack(side='left')
        self.v_live = tk.StringVar()
        ttk.Entry(r2, textvariable=self.v_live, width=22).pack(side='left', padx=4)
        self.v_live.trace_add('write', lambda *a: self.render())

        r3 = ttk.Frame(bar)
        r3.pack(fill='x', pady=2)
        ttk.Button(r3, text='📥 Update from the folder', command=self.update_folder).pack(side='left')
        ttk.Button(r3, text='🔎 Read scans (OCR)', command=self.run_ocr).pack(side='left', padx=4)
        self.b_fa = ttk.Button(r3, text='🌐 Install Persian OCR', command=self.install_fa)
        self.b_fa.pack(side='left')
        self.b_stop = ttk.Button(r3, text='⏹ Stop', command=self.stop, state='disabled')
        self.b_stop.pack(side='left')
        self.v_ocr = tk.StringVar(value='OCR: checking ...')
        ttk.Label(r3, textvariable=self.v_ocr, foreground=U.GREY).pack(side='left', padx=10)
        self.v_job = tk.StringVar()
        ttk.Label(r3, textvariable=self.v_job, foreground=U.ORANGE).pack(side='left', padx=4)

        pw = ttk.PanedWindow(self, orient='horizontal')
        pw.pack(fill='both', expand=True, padx=12, pady=6)
        left = ttk.Frame(pw)
        f, self.tree = U.make_tree(left, COLS, WIDTHS, 20)
        f.pack(fill='both', expand=True)
        self.tree.tag_configure('late', foreground=U.RED if not self.dark else '#f08a8a')
        self.tree.tag_configure('closed', foreground=U.GREY)
        self.tree.tag_configure('prog', foreground='#b86a00' if not self.dark else '#e8a24a')
        self.tree.bind('<<TreeviewSelect>>', lambda e: self.on_pick())
        self.tree.bind('<Double-1>', lambda e: self.open_sel())
        self.tree.bind('<Button-3>', self.menu)
        b = ttk.Frame(left)
        b.pack(fill='x', pady=(4, 0))
        for lab, st in (('Open', 'Open'), ('In progress', 'In progress'), ('✔ Closed', 'Closed'), ('No action', 'No action')):
            ttk.Button(b, text=lab, command=lambda s=st: self.set_status(s)).pack(side='left', padx=(0, 3))
        ttk.Button(b, text='Edit ...', command=self.edit).pack(side='left', padx=(6, 3))
        ttk.Button(b, text='Open the files', command=self.open_sel).pack(side='left', padx=3)
        ttk.Button(b, text='Export table ...', command=self.export_table).pack(side='left', padx=(10, 3))
        ttk.Button(b, text='Export everything ...', command=lambda: self.export_all(False)).pack(side='left', padx=3)
        ttk.Button(b, text='… of the rows shown', command=lambda: self.export_all(True)).pack(side='left', padx=3)
        self.v_n = tk.StringVar()
        ttk.Label(b, textvariable=self.v_n, foreground=U.GREY).pack(side='right')
        pw.add(left, weight=3)
        self.pane = U.ContentPane(pw, self, DI.MAIN_DB)
        pw.add(self.pane, weight=2)

    # ------------------------------------------------------------ data
    def clear(self):
        self.v_q.set('')
        self.v_live.set('')
        self.v_status.set('All')
        for v in self.flags.values():
            v.set(False)
        self.v_party.set('All')
        self.rng = (None, None)
        self.v_rng.set('any date')
        self.reload()

    def set_rng(self, a, b):
        self.rng = (a, b)
        self.v_rng.set(f'{a.isoformat()} ({U.jal(a.isoformat())}) → {(b or a).isoformat()} ({U.jal((b or a).isoformat())})' if a else 'any date')
        self.reload()

    def pick(self):
        def days():
            return {dt.date.fromisoformat(g['date']) for g in self.groups if g['date']}
        U.pick_dates(self, self.rng[0], self.rng[1], lambda a, b: self.set_rng(a, b), days, True, 'MOM & Letters: dates')

    def reload(self):
        k = self.v_kind.get()
        kinds = M.KINDS if k == 'All' else (k,)
        args = (kinds, self.v_q.get(), self.v_inside.get(), None if self.v_party.get() == 'All' else self.v_party.get(), self.rng[0], self.rng[1])
        self._tok += 1
        tok = self._tok
        self.v_n.set('loading ...')
        U.bg(self, lambda: M.register(*args), lambda r: self._loaded(r) if tok == self._tok else None)

    def _loaded(self, r):
        if isinstance(r, Exception):
            self.v_n.set(str(r)[:200])
            return
        self.groups, self.hl = r
        self.by_gid = {g['gid']: g for g in self.groups}
        if self.v_party.get() == 'All':
            ps = sorted({g['party'] for g in self.groups if g['party']})
            self.cb_party.configure(values=['All'] + ps)
        self.render()

    def keep(self, g):
        st = self.v_status.get()
        if st != 'All':
            if st == '(not set)':
                if g['status_set']:
                    return False
            elif g['status'] != st:
                return False
        fl = {k: v.get() for k, v in self.flags.items()}
        today = dt.date.today().isoformat()
        if fl['open'] and not g['a_open']:
            return False
        if fl['late'] and not (g['a_late'] or (g['reply_due'] and g['reply_due'] < today and g['status'] not in ('Closed', 'No action'))):
            return False
        if fl['att'] and not g['n_att']:
            return False
        if fl['noset'] and g['status_set']:
            return False
        live = self.v_live.get().strip().lower()
        if live:
            hay = ' '.join(self.row(g)).lower()
            if not all(w in hay for w in live.split()):
                return False
        return True

    def row(self, g):
        st = g['status'] + ('' if g['status_set'] or not g['status'] else ' ·')
        return (st, {'MOM': 'MOM', 'Letter': 'Letter'}.get(g['kind'], g['kind']), g['date'], U.jal(g['date']), g['no'], g['party'], g['subject'],
                g['n_files'], g['n_att'] or '', f"{g['a_open']}/{g['a_tot']}" if g['a_tot'] else '', g['a_late'] or '', g['next_due'],
                g['reply_due'], g['owner'], g['note'].replace('\n', ' '), g['found'])

    def render(self):
        sel = set(self.tree.selection())
        self.shown = [g for g in self.groups if self.keep(g)]
        today = dt.date.today().isoformat()
        t = self.tree
        t.delete(*t.get_children())
        for n, g in enumerate(self.shown):
            tags = ['odd'] if n % 2 else []
            if g['a_late'] or (g['reply_due'] and g['reply_due'] < today and g['status'] not in ('Closed', 'No action')):
                tags.append('late')
            elif g['status'] in ('Closed', 'No action'):
                tags.append('closed')
            elif g['status'] == 'In progress':
                tags.append('prog')
            t.insert('', 'end', iid=str(g['gid']), values=self.row(g), tags=tags)
        keep = [i for i in sel if t.exists(i)]
        if keep:
            t.selection_set(keep)
        late = sum(1 for g in self.shown if g['a_late'])
        nact = sum(g['a_open'] for g in self.shown)
        self.v_n.set(f'{len(self.shown)} of {len(self.groups)} · {nact} open action(s)' + (f' · {late} overdue' if late else ''))
        self.v_sub.set('one row per MOM / letter · double-click opens the files · right-click for status')

    def sel_groups(self):
        return [self.by_gid[int(i)] for i in self.tree.selection() if int(i) in self.by_gid]

    def on_pick(self):
        s = self.sel_groups()
        if len(s) == 1:
            self.pane.hl = list(self.hl)
            self.pane.show(s[0]['view'])

    def open_sel(self):
        for g in self.sel_groups()[:4]:
            for p in g['paths'][:3]:
                U.open_file(p)

    def menu(self, e):
        i = self.tree.identify_row(e.y)
        if i and i not in self.tree.selection():
            self.tree.selection_set(i)
        m = tk.Menu(self, tearoff=0)
        for st in M.STATUSES:
            m.add_command(label=st, command=lambda s=st: self.set_status(s))
        m.add_command(label='Clear my status', command=lambda: self.set_status(None, clear=True))
        m.add_separator()
        m.add_command(label='Edit owner / date / note ...', command=self.edit)
        m.add_command(label='Open the files', command=self.open_sel)
        m.tk_popup(e.x_root, e.y_root)

    # ------------------------------------------------------------ status
    def set_status(self, st, clear=False):
        self.save(dict(status=st), clear=clear)

    def edit(self):
        s = self.sel_groups()
        if s:
            EditDialog(self, s, lambda kw: self.save(kw))

    def save(self, kw, clear=False):
        s = self.sel_groups()
        if not s:
            return
        gids = [g['gid'] for g in s]
        U.bg(self, lambda: M.set_register(gids, clear=clear, **kw), lambda r: self.saved(r, s, kw, clear))

    def saved(self, r, s, kw, clear):
        if isinstance(r, Exception):
            messagebox.showerror('Save', str(r)[:400], parent=self)
            return
        for g in s:
            if clear:
                g.update(status='', status_set=False, owner='', reply_due='', note='')
            else:
                if kw.get('status') is not None:
                    g.update(status=kw['status'], status_set=True)
                for k in ('owner', 'reply_due', 'note'):
                    if kw.get(k) is not None:
                        g[k] = kw[k]
        self.render()

    # ------------------------------------------------------------ jobs: update, OCR
    def ocr_info(self):
        def shown(r):
            if isinstance(r, Exception):
                self.v_ocr.set('OCR: ' + str(r)[:80])
                return
            self.v_ocr.set('OCR: ' + r['text'])
            if r['persian']:
                self.b_fa.pack_forget()
        U.bg(self, M.ocr_status, shown)

    def install_fa(self):
        if messagebox.askokcancel('Install Persian OCR', 'Adds the Persian OCR language pack of Windows (needs internet, a few minutes).\n'
                                  'Windows will ask you to allow administrator access - press Yes there.', parent=self):
            self.start_job('Installing Persian OCR', lambda log: M.install_persian_ocr(log))

    def start_job(self, label, fn):
        if self.job:
            messagebox.showinfo('Busy', f'"{self.job}" is still running (Stop it first).', parent=self)
            return
        self.job, self.stop_flag = label, False
        self.b_stop.configure(state='normal')
        self.v_job.set(label + ' ...')

        def work():
            try:
                fn(lambda s: self.log_q.append(str(s)))
                self.log_q.append('\x00done')
            except Exception as e:
                self.log_q.append(f'\x00error: {str(e)[:200]}')
        threading.Thread(target=work, daemon=True).start()

    def poll(self):
        if not self.winfo_exists():
            return
        while self.log_q:
            s = self.log_q.pop(0)
            if s.startswith('\x00'):
                self.job = None
                self.b_stop.configure(state='disabled')
                self.v_job.set('stopped' if self.stop_flag else ('finished' if s == '\x00done' else s[1:]))
                self.ocr_info()
                self.reload()
            else:
                self.v_job.set(s.strip()[:150])
        self.after(500, self.poll)

    def stop(self):
        self.stop_flag = True
        self.v_job.set('stopping after the current file ...')

    def update_folder(self):
        def fn(log):
            DI.index_folders([MOM_ROOT], log=log, stop=lambda: self.stop_flag)
            if not self.stop_flag:
                M.build_text_refs(log)
        self.start_job('Reading the MOM & Letter folder', fn)

    def run_ocr(self):
        st = M.ocr_status()
        msg = (f'Read the text of the scanned PDFs and pictures of the MOMs and letters.\nEngine: {st["text"]}\n\n'
               'Only files not read yet (or read with a weaker engine) are done. It runs in the background; you can keep working and Stop it at any time.')
        if not st['persian']:
            msg += '\n\nPersian is NOT available on this PC, so Persian scans will come out empty or wrong.'
        if not st['persian'] and messagebox.askyesno('Persian OCR', 'Persian is not installed for OCR on this PC.\nInstall it now (Windows asks for administrator permission)?', parent=self):
            return self.install_fa()
        if messagebox.askokcancel('Read scans (OCR)', msg, parent=self):
            self.start_job('OCR of scans', lambda log: M.ocr_run(log=log, stop=lambda: self.stop_flag))

    # ------------------------------------------------------------ export
    def export_table(self):
        if not self.shown:
            return
        p = filedialog.asksaveasfilename(defaultextension='.xlsx', initialfile=f'MOM and letters register {dt.date.today()}.xlsx',
                                         filetypes=[('Excel', '*.xlsx')], parent=self)
        if not p:
            return
        rows = [[str(v) for v in self.row(g)] for g in self.shown]
        U.bg(self, lambda: T.rows_to_xlsx(p, 'Register', COLS, rows) and p,
             lambda r: messagebox.showerror('Export', str(r)) if isinstance(r, Exception) else os.startfile(p))

    def export_all(self, only_shown):
        p = filedialog.asksaveasfilename(defaultextension='.xlsx', initialfile=f'MOM and letters - everything {dt.date.today()}.xlsx',
                                         filetypes=[('Excel', '*.xlsx')], parent=self)
        if not p:
            return
        groups = list(self.shown) if only_shown else None
        self.v_n.set('exporting everything ...')
        U.bg(self, lambda: M.export_all(p, groups), lambda r: (messagebox.showerror('Export', str(r)[:500], parent=self) if isinstance(r, Exception)
                                                               else (self.v_n.set('exported'), os.startfile(p))))


def register_tab(parent):
    return RegisterPanel(parent)
