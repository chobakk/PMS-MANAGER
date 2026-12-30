"""Signature import (2026-12-01): pictures of signatures -> transparent PNG -> the chosen person's account
(sitemon.AccountSignature, the picture PMS Desk puts on the signed PDF). One picture or many; many are matched to people by
file name (username or first + last name). Administrators only: the server checks the signed-in administrator's password
hash on every save (sitemon.usp_AdminSetPmsSecure). Stdlib only; the picture work is tools\\sigclean.ps1.
Self-check:  python sig_import.py --test
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

import site_access as SA
from ppc import db

HERE = os.path.dirname(os.path.abspath(__file__))
PICS = ('.png', '.jpg', '.jpeg', '.bmp', '.gif', '.tif', '.tiff', '.pdf')      # .pdf: page 1 is used
TMP = os.path.join(os.environ.get('PPC_DATA') or os.path.join(HERE, 'loads'), 'tmp')


def norm(s):
    """file names and people's names made comparable (Arabic / Persian letters and digits, separators, case)"""
    s = s.translate({ord('ي'): 'ی', ord('ى'): 'ی', ord('ك'): 'ک', 0x200c: ' '})
    s = s.translate({ord(c): str(i % 10) for i, c in enumerate('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩')})
    return ' '.join(re.sub(r'[_\-.,()]+', ' ', s).lower().split())


def match(filename, people):
    """the one person a picture's file name stands for, else None (never guesses between two). people: dicts u, fn, ln"""
    stem = norm(os.path.splitext(os.path.basename(filename))[0])
    words = stem.split()
    padded = f' {stem} '

    def full(p):
        a, b = norm(p['fn']), norm(p['ln'])
        return bool(a and b) and (f' {a} {b} ' in padded or f' {b} {a} ' in padded)

    for test in (lambda p: norm(p['u']) == stem, full, lambda p: len(p['u']) >= 3 and norm(p['u']) in words):
        hit = [p for p in people if test(p)]
        if hit:
            return hit[0] if len(hit) == 1 else None
    return None


def clean(paths, folder):
    """{input path: (png path or None, error text)}"""
    listing = os.path.join(folder, 'list.txt')
    outs = {p: os.path.join(folder, f'{i}_{os.urandom(4).hex()}.png') for i, p in enumerate(paths)}
    with open(listing, 'w', encoding='utf-8') as fh:
        fh.write(''.join(f'{p}\t{o}\n' for p, o in outs.items()))
    r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', os.path.join(HERE, 'tools', 'sigclean.ps1'),
                        '-List', listing], capture_output=True, text=True, encoding='utf-8', errors='replace',
                       env=dict(os.environ, TEMP=folder, TMP=folder), creationflags=SA.NOWIN)
    res = {p: (None, (r.stderr or 'the picture could not be prepared').strip()[:300]) for p in paths}
    for line in r.stdout.splitlines():
        c = line.split('\t')
        if c[0] == 'OK':
            res[c[1]] = (outs[c[1]], '')
        elif c[0] == 'ERR':
            res[c[1]] = (None, c[2])
    return res


def load_people():
    r = SA.q("SELECT AccountID, Username, ISNULL(FirstName, N''), ISNULL(LastName, N''), ISNULL(PmsRole, ''), CAST(HasSig AS int) "
             "FROM sitemon.vAccount WHERE Active = 1 ORDER BY LastName, FirstName, Username")
    out = []
    for c in r:
        c = ['' if v == 'NULL' else v for v in c]
        p = dict(id=int(c[0]), u=c[1], fn=c[2], ln=c[3], role=c[4], has=c[5] == '1')
        p['label'] = f"{(p['fn'] + ' ' + p['ln']).strip() or '(no name)'}  [{p['u']}]" + (f"  {p['role']}" if p['role'] else '')
        out.append(p)
    return out


def save(person_id, png):
    run_big(f"EXEC sitemon.usp_AdminSetPmsSecure {SA.lit(SA.USER['name'])}, {SA.hx(SA.USER['hash'])}, {int(person_id)}, '*', 0x{png.hex()}")


def run_big(sql, database=SA.DB):
    """SQL with a picture in it (also used by tag_pics.py)"""
    if db.USE_HELPER:          # the helper reads the SQL from its input: nothing on a command line or on disk
        db.query(sql, database=database)
        return
    fd, path = tempfile.mkstemp(suffix='.sql', dir=TMP)      # too long for the sqlcmd command line
    try:
        with os.fdopen(fd, 'w', encoding='utf-8-sig') as fh:
            fh.write(sql)
        db.run_file(path, database=database)
    finally:
        os.remove(path)


class SignatureWindow(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.title('Import signatures')
        self.geometry('1040x600')
        os.makedirs(TMP, exist_ok=True)
        self.work = tempfile.mkdtemp(prefix='sig_', dir=TMP)
        self.people = load_people()
        self.items = {}          # row id -> dict path, png, err, person, done
        self.busy = False
        self.bind('<Destroy>', lambda e: e.widget is self and shutil.rmtree(self.work, ignore_errors=True))

        bar = ttk.Frame(self, padding=8)
        bar.pack(fill='x')
        ttk.Button(bar, text='Add picture(s) ...', command=self.add_files).pack(side='left')
        ttk.Button(bar, text='Add a folder (batch) ...', command=self.add_folder).pack(side='left', padx=6)
        ttk.Button(bar, text='Remove', command=self.remove).pack(side='left')
        self.b_all = ttk.Button(bar, text='Import all ready', command=lambda: self.do_import(list(self.items)))
        self.b_all.pack(side='right')
        self.b_one = ttk.Button(bar, text='Import selected', command=lambda: self.do_import(self.tree.selection()))
        self.b_one.pack(side='right', padx=6)

        mid = ttk.Frame(self, padding=(8, 0))
        mid.pack(fill='both', expand=True)
        self.tree = ttk.Treeview(mid, columns=('file', 'person', 'state'), show='headings', selectmode='extended')
        for c, t, w in (('file', 'Picture', 190), ('person', 'Person', 270), ('state', 'Status', 190)):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor='center')
        sb = ttk.Scrollbar(mid, command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side='left', fill='both', expand=True)
        sb.pack(side='left', fill='y')
        side = ttk.Frame(mid, padding=(10, 0))
        side.pack(side='left', fill='y')
        ttk.Label(side, text='Person (type to search)').pack(anchor='w')
        self.who = ttk.Combobox(side, width=44, values=[p['label'] for p in self.people])
        self.who.pack(fill='x', pady=(2, 8))
        self.who.bind('<KeyRelease>', self.search)
        self.who.bind('<<ComboboxSelected>>', self.pick)
        ttk.Label(side, text='Transparent result (the squares are see-through)').pack(anchor='w')
        self.cv = tk.Canvas(side, width=340, height=180, highlightthickness=1, highlightbackground='#999999', bg='white')
        self.cv.pack(pady=2)
        self.m = ttk.Label(self, padding=8, wraplength=1000,
                           text='Add one picture or many. File names with a username or "first last" name are matched to the person automatically.')
        self.m.pack(fill='x')
        self.tree.bind('<<TreeviewSelect>>', lambda e: self.show())

    # ---- list
    def add_files(self):
        self.add(filedialog.askopenfilenames(parent=self, title='Signature pictures',
                                             filetypes=[('Pictures and PDF', ' '.join('*' + e for e in PICS))]))

    def add_folder(self):
        d = filedialog.askdirectory(parent=self, title='Folder with signature pictures')
        if d:
            found = [os.path.join(d, n) for n in sorted(os.listdir(d)) if n.lower().endswith(PICS)]
            if not found:
                self.m.config(text='No picture in that folder.')
            self.add(found)

    def add(self, paths):
        paths = [os.path.normpath(p) for p in paths]
        have = {i['path'] for i in self.items.values()}
        paths = [p for p in paths if p not in have]
        if not paths or self.busy:
            return
        self.run(f'Preparing {len(paths)} picture(s) ...', lambda: clean(paths, self.work), self.added)

    def added(self, res):
        first = None
        for path, (png, err) in res.items():
            iid = self.tree.insert('', 'end')
            self.items[iid] = dict(path=path, png=png, err=err, person=match(path, self.people), done=False)
            self.row(iid)
            first = first or iid
        if first:
            self.tree.selection_set(first)
        n = sum(1 for i in self.items.values() if i['png'] and i['person'] and not i['done'])
        self.m.config(text=f'{n} ready. Select a row to see it and to choose or correct the person.')

    def row(self, iid):
        i = self.items[iid]
        p = i['person']
        state = ('imported' if i['done'] else i['err'] if i['err'] else 'choose the person' if not p else
                 'ready - replaces the old one' if p['has'] else 'ready')
        self.tree.item(iid, values=(os.path.basename(i['path']), p['label'] if p else '', state))

    def remove(self):
        for iid in self.tree.selection():
            self.items.pop(iid, None)
            self.tree.delete(iid)
        self.show()

    def show(self):
        self.cv.delete('all')
        sel = self.tree.selection()
        i = self.items.get(sel[0]) if sel else None
        self.who.set(i['person']['label'] if i and i['person'] else '')
        self.who['values'] = [p['label'] for p in self.people]
        if not i:
            return
        if not i['png']:
            self.cv.create_text(170, 90, text=i['err'], width=320)
            return
        for y in range(0, 182, 12):
            for x in range(0, 342, 12):
                if (x + y) // 12 % 2:
                    self.cv.create_rectangle(x, y, x + 12, y + 12, fill='#e4e4e4', width=0)
        img = tk.PhotoImage(master=self, file=i['png'])
        k = max(1, -(-img.width() // 320), -(-img.height() // 160))
        self.img = img.subsample(k)
        self.cv.create_image(171, 91, image=self.img)

    def search(self, e):
        if e.keysym in ('Return', 'Down', 'Up', 'Escape', 'Tab'):
            return
        t = norm(self.who.get())
        self.who['values'] = [p['label'] for p in self.people if t in norm(p['label'])]

    def pick(self, _e=None):
        p = next((p for p in self.people if p['label'] == self.who.get()), None)
        for iid in self.tree.selection()[:1]:
            if p:
                self.items[iid].update(person=p, done=False)
                self.row(iid)

    # ---- save
    def do_import(self, ids):
        todo = [(iid, self.items[iid]) for iid in ids if self.items[iid]['png'] and self.items[iid]['person'] and not self.items[iid]['done']]
        if self.busy or not todo:
            self.m.config(text='Nothing is ready: a row needs a good picture and a person.')
            return
        who = [i['person']['id'] for _, i in todo]
        if len(who) != len(set(who)):
            messagebox.showwarning('Same person twice', 'Two pictures are set to the same person. Keep one of them.', parent=self)
            return
        text = '\n'.join(f"{os.path.basename(i['path'])}  →  {i['person']['label']}" + ('   (replaces)' if i['person']['has'] else '')
                         for _, i in todo[:20])
        if len(todo) > 20:
            text += f'\n... and {len(todo) - 20} more'
        if not messagebox.askyesno('Import signatures', f'Save {len(todo)} signature(s)?\n\n{text}', parent=self):
            return

        def work():
            out = []
            for iid, i in todo:
                try:
                    with open(i['png'], 'rb') as fh:
                        save(i['person']['id'], fh.read())
                    out.append((iid, ''))
                except Exception as e:
                    out.append((iid, str(e).strip().split('\n')[-1][:200]))
            return out
        self.run('Saving ...', work, self.saved)

    def saved(self, out):
        bad = [e for _, e in out if e]
        for iid, err in out:
            if iid not in self.items:
                continue
            i = self.items[iid]
            if err:
                self.tree.set(iid, 'state', 'NOT saved: ' + err)
            else:
                i['done'] = True
                i['person']['has'] = True
                self.row(iid)
                SA.log('account', 'Signatures', f"signature set for {i['person']['u']}")
        self.m.config(text=f'{len(out) - len(bad)} saved' + (f', {len(bad)} NOT saved: {bad[0]}' if bad else '.'))

    def run(self, text, work, done):
        """slow work off the window thread"""
        self.busy = True
        for b in (self.b_all, self.b_one):
            b.state(['disabled'])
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
            self.busy = False
            for b in (self.b_all, self.b_one):
                b.state(['!disabled'])
            if box[0][0]:
                done(box[0][1])
            else:
                self.m.config(text=str(box[0][1])[:400])
        threading.Thread(target=go, daemon=True).start()
        self.after(150, wait)


def open_window(app):
    if SA.USER.get('role') != 'Admin' or not SA.USER.get('hash'):
        messagebox.showinfo('Administrators only', 'Only a signed-in administrator can import signatures.', parent=app)
        return
    try:
        SignatureWindow(app)
    except Exception as e:
        messagebox.showerror('Import signatures', str(e)[-600:], parent=app)


def _test():
    people = [dict(u='2189', fn='Nazanin', ln='Taheri'), dict(u='1047', fn='علی', ln='دهواریان'), dict(u='1', fn='', ln=''),
              dict(u='7001', fn='Ali', ln='Rezaei'), dict(u='7002', fn='Ali', ln='Rezaei')]
    assert match('2189.jpg', people)['u'] == '2189'
    assert match('sign_2189.png', people)['u'] == '2189'
    assert match('Taheri Nazanin.png', people)['u'] == '2189'
    assert match('علي-دهواريان.jpg', people)['u'] == '1047'          # Arabic yeh
    assert match('1.png', people)['u'] == '1' and match('page 1.png', people) is None
    assert match('ali rezaei.png', people) is None and match('7002 ali rezaei.png', people) is None
    assert match('unknown.png', people) is None
    os.makedirs(TMP, exist_ok=True)
    d = tempfile.mkdtemp(prefix='sigtest_', dir=TMP)
    try:
        src, empty = os.path.join(d, 'امضا.png'), os.path.join(d, 'empty.png')
        ps = ("Add-Type -A System.Drawing; function New-Pic($p, $line) { $b = New-Object Drawing.Bitmap 600,300; $g = [Drawing.Graphics]::FromImage($b); "
              "$g.Clear([Drawing.Color]::FromArgb(205,200,190)); if ($line) { $g.DrawLine((New-Object Drawing.Pen ([Drawing.Color]::FromArgb(30,40,120)),7), 100,100,400,200) }; $b.Save($p) }; "
              f"New-Pic '{src}' $true; New-Pic '{empty}' $false")
        subprocess.run(['powershell', '-NoProfile', '-Command', ps], check=True, env=dict(os.environ, TEMP=d, TMP=d))
        pdf = os.path.join(d, 'sign.pdf')          # hand-made one-page PDF with one thick blue stroke
        body = b'0.12 0.16 0.47 RG 6 w 150 600 m 400 500 l S'
        objs = [b'<</Type/Catalog/Pages 2 0 R>>', b'<</Type/Pages/Kids[3 0 R]/Count 1>>',
                b'<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R>>',
                b'<</Length %d>>stream\n%s\nendstream' % (len(body), body)]
        out, offs = b'%PDF-1.4\n', []
        for n, o in enumerate(objs, 1):
            offs.append(len(out))
            out += b'%d 0 obj\n%s\nendobj\n' % (n, o)
        xref = len(out)
        out += b'xref\n0 5\n0000000000 65535 f \n' + b''.join(b'%010d 00000 n \n' % o for o in offs)
        out += b'trailer\n<</Size 5/Root 1 0 R>>\nstartxref\n%d\n%%%%EOF\n' % xref
        with open(pdf, 'wb') as fh:
            fh.write(out)
        res = clean([src, empty, pdf], d)
        assert res[pdf][0], res[pdf][1]
        png, err = res[src]
        assert png, err
        r = tk.Tk()
        r.withdraw()
        img = tk.PhotoImage(master=r, file=png)
        assert 290 < img.width() < 330 and 95 < img.height() < 130, (img.width(), img.height())      # cut to the ink
        assert img.transparency_get(img.width() - 2, 1)          # grey paper gone
        assert not img.transparency_get(img.width() // 2, img.height() // 2)          # ink stays
        img = tk.PhotoImage(master=r, file=res[pdf][0])
        assert img.width() > 3 * img.height() // 2 and not img.transparency_get(img.width() // 2, img.height() // 2), (img.width(), img.height())
        assert img.transparency_get(1, img.height() - 2)          # white page gone, cut to the stroke
        r.destroy()
        assert res[empty][0] is None and 'No signature' in res[empty][1], res[empty]
    finally:
        shutil.rmtree(d, ignore_errors=True)
    print('sig_import self-check OK')


if __name__ == '__main__':
    if '--test' in sys.argv:
        _test()
