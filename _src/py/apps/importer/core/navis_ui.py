"""Navisworks models in the database (menu "Navisworks" of the PMS MANAGER Importer, added 2026-11-25).

    Upload     .nwd / .nwf / .nwc files -> nav.Model + nav.ModelChunk (8 MB pieces, streamed by tools\\ppcsql.exe putfile,
               so a 500 MB model never has to fit in memory); same name + size + date already stored = skipped
    List       every stored model: date from the file name, size, who / when, "latest" mark, note
    Download   any stored model back to a file (getfile); Note; Delete (pieces go with it)
Schema: sql\\15_navisworks.sql.  Needs the built-in SQL helper (tools\\ppcsql.exe) - always there in the one-file app.
"""
import datetime as dt, os, queue, re, subprocess, threading, tkinter as tk
from tkinter import ttk, filedialog, messagebox, simpledialog

from ppc import db
import docs_ui as D

EXT = ('.nwd', '.nwf', '.nwc')
NAME = re.compile(r'^(?P<proj>[A-Za-z0-9]+)[_\- ]+(?P<y>20\d\d)[-._](?P<m>\d{1,2})[-._](?P<d>\d{1,2})')
SQL_FILE = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'sql', '15_navisworks.sql')


def parse_name(fn):
    m = NAME.match(fn)
    if not m:
        return None, None
    try:
        return m['proj'], dt.date(int(m['y']), int(m['m']), int(m['d']))
    except ValueError:
        return m['proj'], None


def human(n):
    n = float(n)
    for u in ('B', 'KB', 'MB', 'GB'):
        if n < 1024 or u == 'GB':
            return f'{n:.0f} {u}' if u == 'B' else f'{n:.1f} {u}'
        n /= 1024


def ensure_schema():
    if db.query("SELECT CASE WHEN OBJECT_ID('nav.ModelChunk') IS NULL THEN 0 ELSE 1 END")[0][0] != '1':
        db.run_file(SQL_FILE)


def helper(*args, on_line=None):
    """run ppcsql.exe <args>; every output line goes to on_line; returns (exit code, stderr text)"""
    p = subprocess.Popen([db.HELPER] + [str(a) for a in args], env=db._env(), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, encoding='utf-8', errors='replace', creationflags=db.NOWIN)
    err = []
    t = threading.Thread(target=lambda: err.append(p.stderr.read()), daemon=True)
    t.start()
    for line in p.stdout:
        if on_line:
            on_line(line.rstrip())
    rc = p.wait()
    t.join(5)
    return rc, ''.join(err).strip()


RELEASE_REFS = (('Release', 'ExeSha256'), ('ReleaseFile', 'Sha256'), ('AppReleaseFile', 'Sha256'))


def release_guard():
    """keep stored contents an app release still uses; only the release tables this database has (Soleh's may have none)"""
    got = db.query('SELECT ' + ', '.join(f"CASE WHEN OBJECT_ID('sitemon.{t}') IS NULL THEN 0 ELSE 1 END" for t, _ in RELEASE_REFS))[0]
    return ''.join(f' AND NOT EXISTS (SELECT 1 FROM sitemon.{t} x WHERE x.{c} = b.Sha256)' for (t, c), g in zip(RELEASE_REFS, got) if str(g) == '1')


def upload_one(path, note, say, progress):
    """store one file; returns 'stored' / 'skipped' / raises"""
    fn = os.path.basename(path)
    st = os.stat(path)
    ext = os.path.splitext(fn)[1].lower()
    mod = dt.datetime.fromtimestamp(st.st_mtime).replace(microsecond=0)
    proj, mdate = parse_name(fn)
    dup = db.query(f"SELECT TOP 1 ModelID FROM nav.Model WHERE Status='stored' AND FileName={db.lit(fn)} AND SizeBytes={st.st_size} "
                   f"AND FileModified={db.lit(mod)}")
    if dup:
        say(f'{fn}: already stored (model {dup[0][0]}, same size and date) - skipped')
        return 'skipped'
    mid = int(db.query(
        "INSERT nav.Model (FileName, Ext, Project, ModelDate, SizeBytes, FileModified, SourcePath, Note) VALUES "
        f"({db.lit(fn)}, {db.lit(ext)}, {db.lit(proj)}, {db.lit(mdate)}, {st.st_size}, {db.lit(mod)}, {db.lit(path)}, {db.lit(note or None)}); "
        "SELECT SCOPE_IDENTITY();")[0][0])
    say(f'{fn}: uploading {human(st.st_size)} as model {mid} ...')
    sha = {}

    def line(s):
        a = s.split('\t')
        if a[0] == 'PROGRESS' and len(a) == 3:
            progress(fn, int(a[1]), int(a[2]))
        elif a[0] == 'SHA256' and len(a) == 3:
            sha['h'], sha['n'] = a[1], int(a[2])
    try:
        rc, err = helper('putfile', path, mid, 8, on_line=line)
        if rc != 0 or 'h' not in sha:
            raise RuntimeError(err or 'upload stopped')
        db.query(f"UPDATE nav.Model SET Sha256=0x{sha['h']}, ChunkCount={sha['n']}, Status='stored' WHERE ModelID={mid}")
    except Exception:
        try:
            db.query(f'DELETE FROM nav.Model WHERE ModelID={mid}')       # half-uploaded pieces go with it
        except Exception:
            pass
        raise
    say(f'{fn}: stored (model {mid}, {sha["n"]} pieces)')
    return 'stored'


class NavisWindow(D.Panel):
    COLS = [('id', 'ID', 50), ('file', 'File', 300), ('date', 'Model date', 130), ('mb', 'MB', 70), ('late', 'Latest', 60),
            ('up', 'Uploaded', 140), ('by', 'By', 130), ('note', 'Note', 260)]

    def __init__(self, parent):
        D.Panel.__init__(self, parent, 'Navisworks models')
        self.busy = False
        self.q = queue.Queue()            # worker threads never touch Tk: they put callables here, the main thread runs them
        self.pump()
        self.header('Navisworks models', 'Navisworks files kept in the database, and the 3D map the Site Monitor shows')
        bar = ttk.Frame(self)
        bar.pack(fill='x', padx=10, pady=(4, 2))
        self.b_up = ttk.Button(bar, text='Upload Navisworks files ...', command=self.upload)
        self.b_up.pack(side='left')
        self.b_3d = ttk.Button(bar, text='Import units to the 3D map ...', command=self.detail3d)
        self.b_3d.pack(side='left', padx=(6, 0))
        self.b_x3d = ttk.Button(bar, text='Delete the 3D map ...', command=self.clear3d)
        self.b_x3d.pack(side='left', padx=(6, 0))
        ttk.Button(bar, text='Download ...', command=self.download).pack(side='left', padx=6)
        ttk.Button(bar, text='Note ...', command=self.edit_note).pack(side='left')
        ttk.Button(bar, text='Delete file', command=self.delete).pack(side='left', padx=6)
        ttk.Button(bar, text='Refresh', command=self.load).pack(side='left')
        self.v_all = tk.BooleanVar(value=False)
        ttk.Checkbutton(bar, text='all versions (default: newest of each model)', variable=self.v_all, command=self.load).pack(side='left', padx=12)
        tf, self.tree = D.make_tree(self, [c[1] for c in self.COLS], {c[1]: c[2] for c in self.COLS}, height=14)
        tf.pack(fill='both', expand=True, padx=10, pady=4)
        self.tree.bind('<Double-1>', lambda e: self.download())
        self.prog = ttk.Progressbar(self, maximum=100)
        self.prog.pack(fill='x', padx=10)
        self.msgs = self.textbox(self, height=7)
        self.msgs.pack(fill='x', padx=10, pady=(4, 10))
        self.load()

    # ---- helpers
    def pump(self):
        try:
            while True:
                self.q.get_nowait()()
        except queue.Empty:
            pass
        if self.winfo_exists():
            self.after(100, self.pump)

    def say(self, s):
        def put():
            self.msgs.insert('end', s + '\n')
            self.msgs.see('end')
        self.q.put(put)

    def set_prog(self, fn, done, total):
        self.q.put(lambda: self.prog.configure(value=100.0 * done / max(total, 1)))

    def sel_id(self):
        s = self.tree.selection()
        if not s:
            messagebox.showinfo('Navisworks', 'Click a model in the list first.')
            return None
        return int(self.tree.item(s[0], 'values')[0])

    def run_bg(self, fn, done=None):
        def work():
            try:
                r = fn()
                err = None
            except Exception as e:
                r, err = None, e
            self.q.put(lambda: self._finished(r, err, done))
        threading.Thread(target=work, daemon=True).start()

    def _finished(self, r, err, done):
        if not self.winfo_exists():
            return
        self.busy = False
        self.prog.configure(value=0)
        if err:
            self.say(f'ERROR: {err}')
            messagebox.showerror('Navisworks', str(err))
        elif done:
            done(r)
        self.load()

    # ---- list
    def load(self):
        if self.busy:
            return

        where = '' if self.v_all.get() else 'AND IsLatest = 1'      # Tk variables are read here, in the main thread

        def q():
            ensure_schema()
            return db.query("SELECT ModelID, FileName, ISNULL(CONVERT(varchar(10), ModelDate, 23), ''), SizeMB, IsLatest, "
                            "CONVERT(varchar(16), UploadedAt, 120), UploadedBy, ISNULL(Note, '') FROM nav.vModel "
                            f"WHERE Status = 'stored' {where} ORDER BY ISNULL(ModelDate, CAST(UploadedAt AS date)) DESC, ModelID DESC")

        def show(rows):
            D.fill(self.tree, [[r[0], r[1], D.both(r[2]), r[3], '✔' if r[4] == '1' else '', r[5], r[6], r[7]] for r in rows])
            if not rows and not getattr(self, 'told', False):     # a 3D map built from a file on this PC leaves this list empty: say why, once
                self.told = True
                self.say('No Navisworks files are stored in the database yet. The 3D map is kept separately: building it reads the file '
                         'on this PC and does not store the file itself. Use "Upload Navisworks files ..." to keep a copy here.')
        self.run_bg(q, show)

    # ---- upload
    def upload(self, paths=None):
        if self.busy:
            return
        if not db.USE_HELPER:
            messagebox.showerror('Navisworks', 'This needs the built-in SQL helper (tools\\ppcsql.exe).')
            return
        paths = paths or filedialog.askopenfilenames(title='Navisworks files', filetypes=[('Navisworks', '*.nwd *.nwf *.nwc'), ('All files', '*.*')])
        if not paths:
            return
        note = simpledialog.askstring('Navisworks', 'A note for these files (optional, e.g. "after clash check"):', parent=self) or ''
        self.busy = True
        self.b_up.state(['disabled'])
        self.msgs.insert('end', f'--- {len(paths)} file(s) ---\n')

        def work():
            ensure_schema()
            res = {'stored': 0, 'skipped': 0, 'failed': 0}
            for p in paths:
                try:
                    res[upload_one(os.path.normpath(p), note, self.say, self.set_prog)] += 1
                except Exception as e:
                    res['failed'] += 1
                    self.say(f'{os.path.basename(p)}: FAILED - {e}')
            return res

        def done(res):
            self.b_up.state(['!disabled'])
            self.say(f"Done: {res['stored']} stored, {res['skipped']} already there, {res['failed']} failed.")
            if res['stored'] and messagebox.askyesno('Navisworks', 'Also extract the full 3D detail (every triangle, 1 cm) of the newest uploaded file into the database now? (about 1.5 hours)'):
                self.after(100, lambda: self.detail3d(os.path.normpath(paths[-1])))
        self.run_bg(work, done)
        self.after(200, lambda: self.b_up.state(['!disabled']) if not self.busy else None)

    def detail3d(self, path=None):
        """every triangle of the model (1 cm) -> one file per unit -> sitemon.Model3D; the Site Monitor's 3D page shows it"""
        if self.busy:
            return
        path = path or filedialog.askopenfilename(title='Navisworks file with the units for the 3D map', filetypes=[('Navisworks', '*.nwd *.nwf'), ('All files', '*.*')])
        if not path:
            return
        units = pick_units(self)
        if units is False:
            return
        which = 'ALL units' if units is None else f'{len(units)} unit(s): ' + ', '.join(units[:12]) + (' ...' if len(units) > 12 else '')
        if not messagebox.askyesno('Import units to the 3D map', f'{which}\n\nNavisworks reads the file and every triangle of every equipment, structure, pipe, '
                                   'steel, civil and electrical object of these units is stored in the database (highest detail: 1 cm, nothing dropped).\n\n'
                                   'The 3D map in the database will hold exactly these units: units you did not pick are removed from it, so the map stays light and smooth.\n'
                                   'About 1.5 hours for a 500 MB model with all units (less with fewer units). Start?'):
            return
        self.busy = True
        self.b_up.state(['disabled'])
        self.b_3d.state(['disabled'])
        self.msgs.insert('end', f'--- full 3D detail: {os.path.basename(path)} ---\n')

        def work():
            import sys
            sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), 'nav3d'))
            import build_model3d
            build_model3d.run(os.path.normpath(path), self.say, units=units)
            return True

        def done(_):
            self.b_up.state(['!disabled'])
            self.b_3d.state(['!disabled'])
            self.say('Full 3D detail finished.')
        self.run_bg(work, done)

    def clear3d(self):
        """delete every 3D file (all units, overview boxes, tag list) from the database; the Navisworks models above stay"""
        if self.busy:
            return
        try:
            rows = db.query("SELECT COUNT(*), ISNULL(SUM(CAST(Size AS bigint)), 0) / 1048576 FROM sitemon.Model3D")
        except Exception:
            rows = [['0', '0']]
        n, mb = rows[0][0], rows[0][1]
        if n in ('0', 0):
            messagebox.showinfo('3D map', 'There is no 3D map in the database.')
            return
        if not messagebox.askyesno('Delete whole 3D map', f'Delete the whole 3D map from the database?\n\n{n} files ({mb} MB unzipped): every unit, the overview and the tag list.\n'
                                   'The Site Monitor\'s 3D Model and 2D Plan pages will have no model until you upload a new one with "Full 3D detail".\n'
                                   'The Navisworks files in the list above are NOT touched. This cannot be undone.', icon='warning', default='no'):
            return
        self.busy = True
        save_units()          # remember the unit names for the next upload's picker

        def work():
            r = db.query("SET NOCOUNT ON; DECLARE @gone TABLE (Sha256 char(64)); "
                         "DELETE FROM sitemon.Model3D OUTPUT deleted.Sha256 INTO @gone; "
                         "DELETE b FROM sitemon.Blob b WHERE b.Sha256 IN (SELECT Sha256 FROM @gone) AND NOT EXISTS (SELECT 1 FROM sitemon.Model3D x WHERE x.Sha256 = b.Sha256) "
                         + release_guard() + "; SELECT COUNT(*) FROM @gone")
            return r[-1][0] if r else '?'
        self.run_bg(work, lambda k: self.say(f'3D map deleted: {k} files removed from the database.'))

    # ---- download / note / delete
    def download(self):
        mid = self.sel_id()
        if mid is None or self.busy:
            return
        fn = self.tree.item(self.tree.selection()[0], 'values')[1]
        ext = os.path.splitext(fn)[1]
        out = filedialog.asksaveasfilename(title='Save the model as', initialfile=fn, defaultextension=ext)
        if not out:
            return
        self.busy = True

        def work():
            def line(s):
                a = s.split('\t')
                if a[0] == 'PROGRESS' and len(a) == 3:
                    self.set_prog(fn, int(a[1]), int(a[2]))
            rc, err = helper('getfile', mid, out, on_line=line)
            if rc != 0:
                raise RuntimeError(err or 'download failed')
            n, want = os.path.getsize(out), int(db.query(f'SELECT SizeBytes FROM nav.Model WHERE ModelID={mid}')[0][0])
            if n != want:
                raise RuntimeError(f'size differs: {n} bytes written, {want} expected')
            self.say(f'{fn}: saved to {out} ({human(n)})')
            return out
        self.run_bg(work, lambda p: messagebox.showinfo('Navisworks', f'Saved:\n{p}'))

    def edit_note(self):
        mid = self.sel_id()
        if mid is None:
            return
        old = self.tree.item(self.tree.selection()[0], 'values')[7]
        s = simpledialog.askstring('Navisworks', 'Note:', initialvalue=old, parent=self)
        if s is not None:
            self.run_bg(lambda: db.query(f'UPDATE nav.Model SET Note={db.lit(s or None)} WHERE ModelID={mid}'))

    def delete(self):
        mid = self.sel_id()
        if mid is None:
            return
        v = self.tree.item(self.tree.selection()[0], 'values')
        if messagebox.askyesno('Navisworks', f'Delete {v[1]} ({v[3]} MB) from the database?\nThe original file on the share is not touched.'):
            self.run_bg(lambda: db.query(f'DELETE FROM nav.Model WHERE ModelID={mid}'), lambda r: self.say(f'{v[1]}: deleted from the database'))


UNITS_FILE = os.path.join(db.DATA_DIR, 'nav3d_units.json')


def map_units():
    """units already on the 3D map (one file each in the database)"""
    try:
        return [r[0][:-4] for r in db.query("SELECT Name FROM sitemon.Model3D WHERE Name LIKE '%.bin' AND Name <> 'model3d.bin'")]
    except Exception:
        return []


def known_units():
    """unit names the plug-in uses ("52", "CIVIL_SITE"): the units on the 3D map, else the list saved before the last delete,
    else the project's unit numbers from the database (a new database has no 3D map yet, and the picker must still list units)"""
    import json
    got = map_units()
    if got:
        return got
    try:
        got = json.load(open(UNITS_FILE, encoding='utf-8'))
        if got:
            return got
    except Exception:
        pass
    try:
        return [r[0] for r in db.query("SELECT UnitCode FROM dim.Unit WHERE UnitCode NOT LIKE '%[^0-9]%' AND LEN(UnitCode) = 2 "
                                       "UNION SELECT DISTINCT UnitCode FROM dim.Activity WHERE UnitCode NOT LIKE '%[^0-9]%' AND LEN(UnitCode) = 2")
                if r and r[0]]
    except Exception:
        return []


def save_units():
    import json
    u = map_units()
    if u:
        os.makedirs(os.path.dirname(UNITS_FILE), exist_ok=True)
        json.dump(u, open(UNITS_FILE, 'w', encoding='utf-8'))


def unit_sort(u):
    return (0, int(u), '') if u.isdigit() else (1, 0, u.upper())


def pick_units(parent):
    """-> list of chosen units, None = all units, False = cancelled"""
    units = sorted(set(known_units()), key=unit_sort)
    w = tk.Toplevel(parent)
    w.title('Units for the 3D map')
    w.transient(parent.winfo_toplevel())
    w.grab_set()
    ttk.Label(w, text='Tick the units you need. Only these go to the 3D map, at full detail (1 cm). Fewer units = a lighter, smoother map.', padding=(12, 10, 12, 4)).pack(anchor='w')
    v_all = tk.BooleanVar(value=False)
    box = ttk.Frame(w, padding=(12, 4))
    box.pack(fill='both', expand=True)
    vs = {}
    for i, u in enumerate(units):
        vs[u] = tk.BooleanVar(value=False)
        ttk.Checkbutton(box, text=u, variable=vs[u]).grid(row=i // 10, column=i % 10, sticky='w', padx=(0, 10))
    if not units:
        ttk.Label(box, text='No unit list yet: type the unit numbers below as they are named in the Navisworks model (e.g. 52, 53), or tick "All units"').grid(row=0, column=0, sticky='w')
    row = ttk.Frame(w, padding=(12, 6))
    row.pack(fill='x')
    ttk.Label(row, text='Other units (comma separated):').pack(side='left')
    e = ttk.Entry(row, width=40)
    e.pack(side='left', padx=6)
    ttk.Checkbutton(row, text='All units', variable=v_all).pack(side='left', padx=12)
    res = {'v': False}

    def ok():
        if v_all.get():
            res['v'] = None
        else:
            sel = [u for u in units if vs[u].get()] + [x.strip() for x in e.get().split(',') if x.strip()]
            if not sel:
                messagebox.showinfo('Units', 'Tick at least one unit, or "All units".', parent=w)
                return
            res['v'] = sorted(set(sel), key=unit_sort)
        w.destroy()
    btn = ttk.Frame(w, padding=(12, 4, 12, 12))
    btn.pack(fill='x')
    ttk.Button(btn, text='Select all', command=lambda: [x.set(True) for x in vs.values()]).pack(side='left')
    ttk.Button(btn, text='Clear', command=lambda: [x.set(False) for x in vs.values()]).pack(side='left', padx=6)
    ttk.Button(btn, text='Cancel', command=w.destroy).pack(side='right')
    ttk.Button(btn, text='Continue ...', command=ok).pack(side='right', padx=6)
    w.wait_window()
    return res['v']


def open_window(app, upload=False, paths=None):
    p = D.popup(app, 'Navisworks models', NavisWindow, '1180x640')
    if upload:
        p.after(300, lambda: p.upload(paths))
    return p


def add_menu(app, menubar):
    n = tk.Menu(menubar, tearoff=0)
    n.add_command(label='Import units to the 3D map (file, units, full detail) ...', command=lambda: open_window(app).detail3d())
    n.add_command(label='Delete the 3D map from the database ...', command=lambda: open_window(app).clear3d())
    n.add_separator()
    n.add_command(label='Upload Navisworks files (.nwd) to the database ...', command=lambda: open_window(app, upload=True))
    n.add_command(label='Stored Navisworks files (list, download, delete) ...', command=lambda: open_window(app))
    menubar.add_cascade(label='Navisworks', menu=n)
    return n
