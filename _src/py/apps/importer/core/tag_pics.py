"""Tag pictures (ported from ARUP Universal 2.4.46): dated site photos of a tag in sitemon.TagPhoto (db/40_tag_photos.sql), shown by the
Site Monitor's 3D tag panel. Tags = the Navisworks 3D map's (sitemon.Model3D model3d.json), else the PMS tags (rpt.DimActivity).
Every picture is shrunk first (tools\\tagpic.ps1: 1600 px JPEG + 240 px thumb, EXIF turn applied); originals are never stored.
The pictures live in the progress database (db.DATABASE), which the Site Monitor reads, like sitemon.Model3D.
Self-check:  python tag_pics.py --test
"""
import base64
import datetime as dt
import json
import os
import re
import shutil
import subprocess
import tempfile
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

import site_access as SA
from ppc import db
from sig_import import run_big, TMP, HERE

PICS = ('.jpg', '.jpeg', '.png', '.bmp', '.gif', '.tif', '.tiff')
B64 = "CAST('' AS xml).value('xs:base64Binary(sql:column(\"{0}\"))', 'varchar(max)')"


def tag_key(t):
    """the Site Monitor's mkey (map.js): upper case, no spaces - _ / ."""
    return re.sub(r'[\s\-_/.]+', '', (t or '').strip().upper())


def check_day(s):
    """'yyyy-mm-dd' the picture was taken -> date; not in the future"""
    try:
        d = dt.date.fromisoformat(s.strip())
    except ValueError:
        d = None
    if not d or d > dt.date.today() + dt.timedelta(days=1) or d.year < 2000:
        raise ValueError("The picture's date is not right (yyyy-mm-dd, not in the future).")
    return d


def nav_tags(text):
    """model3d.json -> [unit, tag, key] once per unit + key"""
    out, seen = [], set()
    for t in json.loads(text).get('tags', []):
        k, u = str(t.get('k') or ''), str(t.get('u') or '')
        if k and len(k) <= 120 and (u, k) not in seen:
            seen.add((u, k))
            out.append([u, str(t.get('t') or k), k])
    return out


def load_tags():
    """rows [unit, tag, key, pictures, newest day], and 'navis' or 'pms'"""
    if db.query("SELECT CASE WHEN OBJECT_ID('sitemon.TagPhoto') IS NULL THEN 0 ELSE 1 END")[0][0] == '0':
        raise RuntimeError('Tag pictures are not set up on the database server yet: run db\\40_tag_photos.sql once (ask the database administrator).')
    pics = {r[0]: r for r in db.query("SELECT TagKey, COUNT(*), CONVERT(varchar(10), MAX(TakenOn), 23) FROM sitemon.TagPhoto GROUP BY TagKey")}
    tags, src = None, 'pms'
    if db.query("SELECT CASE WHEN OBJECT_ID('sitemon.Model3D') IS NULL THEN 0 ELSE 1 END")[0][0] == '1':
        fd, path = tempfile.mkstemp(suffix='.json', dir=TMP)
        os.close(fd)
        try:          # the map can be megabytes: straight to a file, not through the row reader
            db.query_to_file("SELECT CAST(DECOMPRESS(b.Content) AS varchar(max)) FROM sitemon.Model3D m JOIN sitemon.Blob b ON b.Sha256 = m.Sha256 "
                             "WHERE m.Name = 'model3d.json'", path, rs='\n', database=db.DATABASE)
            with open(path, encoding='utf-8', errors='replace') as fh:
                text = fh.read().strip()
            if text:
                tags, src = nav_tags(text), 'navis'
        finally:
            os.remove(path)
    if tags is None:
        tags = [['' if r[0] == 'NULL' else r[0], r[1], tag_key(r[1])] for r in
                db.query("SELECT DISTINCT ISNULL(LTRIM(RTRIM(UnitCode)), ''), LTRIM(RTRIM(Tag)) FROM rpt.DimActivity WHERE LTRIM(RTRIM(ISNULL(Tag, ''))) <> ''")]
    seen = set()          # one row per unit + key (two PMS spellings of a tag share a key)
    tags = [t for t in tags if (t[0], t[2]) not in seen and not seen.add((t[0], t[2]))]
    return [t + ([int(pics[t[2]][1]), pics[t[2]][2]] if t[2] in pics else [0, '']) for t in tags], src


def shrink(paths, folder):
    """{input: (photo bytes, thumb bytes) or error text}"""
    listing = os.path.join(folder, 'list.txt')
    outs = {p: (os.path.join(folder, f'{i}p.jpg'), os.path.join(folder, f'{i}t.jpg')) for i, p in enumerate(paths)}
    with open(listing, 'w', encoding='utf-8') as fh:
        fh.write(''.join(f'{p}\t{a}\t{b}\n' for p, (a, b) in outs.items()))
    r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', os.path.join(HERE, 'tools', 'tagpic.ps1'),
                        '-List', listing], capture_output=True, text=True, encoding='utf-8', errors='replace',
                       env=dict(os.environ, TEMP=folder, TMP=folder), creationflags=SA.NOWIN)
    res = {p: (r.stderr or 'the picture could not be prepared').strip()[:300] for p in paths}
    for line in r.stdout.splitlines():
        c = line.split('\t')
        if c[0] == 'OK':
            a, b = outs[c[1]]
            res[c[1]] = (open(a, 'rb').read(), open(b, 'rb').read())
        elif c[0] == 'ERR':
            res[c[1]] = c[2]
    return res


class TagPicsWindow(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.title('Tag pictures')
        self.geometry('1180x620')
        os.makedirs(TMP, exist_ok=True)
        self.work = tempfile.mkdtemp(prefix='tagpic_', dir=TMP)
        self.bind('<Destroy>', lambda e: e.widget is self and shutil.rmtree(self.work, ignore_errors=True))
        self.all, self.sel, self.pics = [], None, []
        self.m = ttk.Label(self, padding=8, wraplength=1150, text='Loading the tags ...')
        self.m.pack(fill='x')
        bar = ttk.Frame(self, padding=(8, 0))
        bar.pack(fill='x')
        ttk.Label(bar, text='Unit').pack(side='left')
        self.unit = ttk.Combobox(bar, width=14, state='readonly')
        self.unit.pack(side='left', padx=(4, 10))
        ttk.Label(bar, text='Search tag').pack(side='left')
        self.q = ttk.Entry(bar, width=24)
        self.q.pack(side='left', padx=(4, 10))
        self.has = tk.BooleanVar()
        ttk.Checkbutton(bar, text='only tags with pictures', variable=self.has, command=self.draw).pack(side='left')
        self.unit.bind('<<ComboboxSelected>>', lambda e: self.draw())
        self.q.bind('<KeyRelease>', lambda e: self.draw())

        mid = ttk.Panedwindow(self, orient='horizontal')
        mid.pack(fill='both', expand=True, padx=8, pady=6)
        left, right = ttk.Frame(mid), ttk.Frame(mid)
        mid.add(left, weight=1)
        mid.add(right, weight=1)
        self.tt = self._tree(left, (('u', 'Unit', 80), ('tag', 'Tag', 260), ('n', 'Pictures', 70), ('last', 'Newest', 90)))
        self.tt.bind('<<TreeviewSelect>>', lambda e: self.pick())
        self.head = ttk.Label(right, text='Click a tag in the list.', font=('Segoe UI', 10, 'bold'))
        self.head.pack(anchor='w')
        add = ttk.Frame(right)
        add.pack(fill='x', pady=4)
        ttk.Label(add, text='Taken on').pack(side='left')
        self.day = ttk.Entry(add, width=11)
        self.day.insert(0, dt.date.today().isoformat())
        self.day.pack(side='left', padx=(4, 8))
        self.note = ttk.Entry(add)
        self.note.pack(side='left', fill='x', expand=True)
        self.b_add = ttk.Button(add, text='Add pictures ...', command=self.add)
        self.b_add.pack(side='left', padx=(8, 0))
        self.tp = self._tree(right, (('d', 'Taken on', 90), ('note', 'Note', 220), ('by', 'Added by', 100), ('at', 'Added at', 130)))
        self.tp.bind('<Double-1>', lambda e: self.open())
        b = ttk.Frame(right)
        b.pack(fill='x')
        ttk.Button(b, text='Open the picture', command=self.open).pack(side='left')
        ttk.Button(b, text='Delete ...', command=self.delete).pack(side='left', padx=6)
        ttk.Label(b, text='The Site Monitor shows them when the tag is opened in the 3D model.').pack(side='right')
        self.run('Loading the tags ...', load_tags, self.loaded)

    def _tree(self, parent, cols):
        fr = ttk.Frame(parent)
        fr.pack(fill='both', expand=True)
        t = ttk.Treeview(fr, columns=[c[0] for c in cols], show='headings', selectmode='browse')
        for c, h, w in cols:
            t.heading(c, text=h)
            t.column(c, width=w, anchor='w')
        sb = ttk.Scrollbar(fr, command=t.yview)
        t.configure(yscrollcommand=sb.set)
        t.pack(side='left', fill='both', expand=True)
        sb.pack(side='left', fill='y')
        return t

    def loaded(self, res):
        self.all, src = res
        self.unit['values'] = ['All units'] + sorted({r[0] for r in self.all})
        self.unit.set('All units')
        self.m.config(text='Pick a unit, then a tag, then add pictures of it (several at once, with the day they were taken). ' +
                      ('Tags: the Navisworks 3D map.' if src == 'navis' else
                       'No Navisworks 3D map in the database yet: these are the PMS tags. Build the 3D map (Navisworks tab) to list every model tag.'))
        self.draw()

    def draw(self):
        u, q = self.unit.get(), tag_key(self.q.get())
        rows = [r for r in self.all if (u in ('', 'All units') or r[0] == u) and (not q or q in r[2] or q in tag_key(r[1])) and (not self.has.get() or r[3])]
        self.tt.delete(*self.tt.get_children())
        for r in sorted(rows, key=lambda r: (r[0], r[1]))[:1500]:
            self.tt.insert('', 'end', iid=f'{r[0]}|{r[2]}', values=(r[0], r[1], r[3] or '', r[4]))
        if self.sel and self.tt.exists(f'{self.sel[0]}|{self.sel[2]}'):
            self.tt.selection_set(f'{self.sel[0]}|{self.sel[2]}')
        if len(rows) > 1500:
            self.m.config(text=f'First 1500 of {len(rows)} tags: pick a unit or search.')

    def pick(self):
        s = self.tt.selection()
        t = next((r for r in self.all if s and f'{r[0]}|{r[2]}' == s[0]), None)
        if t is None or t is self.sel:
            return
        self.sel = t
        self.head.config(text=t[1] + (f'  ·  Unit {t[0]}' if t[0] else ''))
        self.list_pics()

    def list_pics(self):
        t = self.sel
        rows = db.query("SELECT PhotoID, CONVERT(varchar(10), TakenOn, 23), ISNULL(Note, N''), AddedBy, CONVERT(varchar(16), AddedAt, 120) "
                    f"FROM sitemon.TagPhoto WHERE TagKey = {SA.lit(t[2])} ORDER BY TakenOn DESC, PhotoID DESC")
        self.pics = {r[0]: r for r in rows}
        self.tp.delete(*self.tp.get_children())
        for r in rows:
            self.tp.insert('', 'end', iid=r[0], values=r[1:])
        t[3], t[4] = len(rows), rows[0][1] if rows else ''
        if self.tt.exists(f'{t[0]}|{t[2]}'):
            self.tt.item(f'{t[0]}|{t[2]}', values=(t[0], t[1], t[3] or '', t[4]))

    def add(self):
        t = self.sel
        if not t:
            return self.m.config(text='Pick a tag first.')
        try:
            day = check_day(self.day.get())
        except ValueError as e:
            return self.m.config(text=str(e))
        files = filedialog.askopenfilenames(parent=self, title='Site pictures of ' + t[1], filetypes=[('Pictures', ' '.join('*' + e for e in PICS))])
        if not files:
            return
        note, who = self.note.get().strip()[:400], SA.USER.get('name') or ''

        def work():
            ok, bad = 0, []
            for f, r in shrink([os.path.normpath(f) for f in files], self.work).items():
                if isinstance(r, str):
                    bad.append(f'{os.path.basename(f)}: {r}')
                    continue
                run_big(database=db.DATABASE, sql="INSERT sitemon.TagPhoto (TagKey, Tag, UnitCode, TakenOn, Note, Photo, Thumb, AddedBy) VALUES ("
                        f"{SA.lit(t[2])}, {SA.lit(t[1][:200])}, {SA.lit(t[0][:20] or None)}, {SA.lit(day)}, {SA.lit(note or None)}, "
                        f"0x{r[0].hex()}, 0x{r[1].hex()}, {SA.lit(who)})")
                ok += 1
            return ok, bad
        self.run(f'Saving {len(files)} picture(s) ...', work, self.added)

    def added(self, res):
        ok, bad = res
        self.m.config(text=f'{ok} picture(s) added to {self.sel[1]}.' + (' Not added: ' + '; '.join(bad) if bad else ''))
        self.list_pics()

    def chosen(self):
        s = self.tp.selection()
        return self.pics.get(s[0]) if s else None

    def open(self):
        p = self.chosen()
        if not p:
            return
        r = db.query(f"SELECT {B64.format('Photo')} FROM sitemon.TagPhoto WHERE PhotoID = {int(p[0])}")
        if not r:
            return self.m.config(text='This picture is no longer in the database.')
        path = os.path.join(self.work, f'{tag_key(self.sel[1])[:60]}_{p[1]}_{p[0]}.jpg')
        with open(path, 'wb') as fh:
            fh.write(base64.b64decode(r[0][0]))
        os.startfile(path)

    def delete(self):
        p = self.chosen()
        if not p:
            return
        if p[3] != SA.USER.get('name') and SA.USER.get('role') != 'Admin':
            return self.m.config(text='Only the person who added this picture, or an administrator, can delete it.')
        if messagebox.askyesno('Delete picture', f'Delete the picture of {p[1]} from the database?', parent=self):
            db.query(f"DELETE sitemon.TagPhoto WHERE PhotoID = {int(p[0])}")
            self.list_pics()

    def run(self, text, work, done):
        """slow work off the window thread"""
        self.b_add.state(['disabled'])
        self.m.config(text=text)
        box = []

        def go():
            try:
                box.append((True, work()))
            except Exception as e:
                box.append((False, e))

        def wait():
            if not box:
                self.after(150, wait)
                return
            self.b_add.state(['!disabled'])
            done(box[0][1]) if box[0][0] else self.m.config(text=str(box[0][1])[:400])
        threading.Thread(target=go, daemon=True).start()
        self.after(150, wait)


def open_window(app):
    if not SA.USER.get('name'):
        messagebox.showinfo('Tag pictures', 'Sign in first.', parent=app)
        return
    TagPicsWindow(app)


def _test():
    assert tag_key(' 10-p_101/a.b ') == '10P101AB'
    assert check_day('2026-12-01') == dt.date(2026, 12, 1)
    for bad in ('2099-01-01', '1999-12-31', '01/12/2026', ''):
        try:
            check_day(bad)
            raise AssertionError(bad)
        except ValueError:
            pass
    js = json.dumps({'tags': [{'k': 'P101', 't': 'P-101', 'u': '10'}, {'k': 'P101', 't': 'P-101', 'u': '10'}, {'k': 'P101', 't': 'P-101', 'u': '20'},
                              {'k': '', 't': 'x'}, {'k': 'X' * 121}]})
    assert nav_tags(js) == [['10', 'P-101', 'P101'], ['20', 'P-101', 'P101']]
    print('tag_pics self-check OK')


if __name__ == '__main__':
    import sys
    if '--test' in sys.argv:
        _test()
