"""Accounts for the PMS MANAGER Importer (added 2026-11-24) - the same accounts, roles, access log and feedback as PMS MANAGER Site Monitor
(schema sitemon in PPC_Soleh). Stdlib only.

  login_gate()   before the window: ask for username + password; the first password (the phone number) must be changed.
                 Nothing to sign in to when the accounts table is empty or missing. Exits the program when not signed in.
  attach(app)    after the window exists: logs the tabs and menu commands a person uses, adds right-click
                 "Report a bug here / Suggest something" to every menu (and a small menu where there is none),
                 Help > Report / Suggest / Change password / Sign out, Tools > Store contractor PDFs in the database.
Passwords are never sent or stored: PBKDF2-HMAC-SHA256 (50000 rounds) of the password is computed here and only the
32-byte result is compared by the server (sitemon.usp_Login). Off for testing: environment variable PPC_NO_LOGIN=1.
"""
import hashlib
import os
import queue
import socket
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import ttk, messagebox

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from ppc import db  # noqa: E402
import rclick  # noqa: E402

APP = 'importer'
DB = 'PPC_Soleh'          # the accounts live here for both phases
ROUNDS = 50000
NOWIN = 0x08000000 if os.name == 'nt' else 0
USER = {'name': None, 'display': '', 'role': '', 'must': False}
HOST = socket.gethostname()
WIN = (os.environ.get('USERDOMAIN', '') + '\\' + os.environ.get('USERNAME', '')).strip('\\')


def q(sql):
    return db.query(sql, database=DB)


def hx(b):
    return '0x' + b.hex()


def pbkdf2(pw, salt):
    return hashlib.pbkdf2_hmac('sha256', pw.encode('utf-8'), salt, ROUNDS, 32)


def lit(v):
    return db.lit(v)


def accounts_exist():
    r = q("SELECT CASE WHEN OBJECT_ID('sitemon.vAccountCount') IS NOT NULL AND EXISTS (SELECT 1 FROM sitemon.vAccountCount WHERE N > 0) THEN 1 ELSE 0 END")
    return bool(r) and r[0][0] == '1'


def get_salt(user):
    r = q(f"DECLARE @t TABLE (Salt varbinary(16)); INSERT @t EXEC sitemon.usp_GetSalt {lit(user)}; SELECT CONVERT(varchar(40), Salt, 2) FROM @t")
    return bytes.fromhex(r[0][0])


def try_login(user, pw):
    """(ok, message, row) - row = [Username, DisplayName, Role, MustChange]"""
    h = pbkdf2(pw, get_salt(user))
    r = q("DECLARE @t TABLE (Ok bit, Msg nvarchar(200), AccountID int, Username nvarchar(60), DisplayName nvarchar(300), Role varchar(12), MustChange bit, Apps varchar(400), PmsRole nvarchar(100)); "
          f"INSERT @t EXEC sitemon.usp_Login {lit(user)}, {hx(h)}, '{APP}', {lit(HOST)}, {lit(WIN)}; "
          "SELECT Ok, Msg, Username, DisplayName, Role, MustChange FROM @t")
    c = r[0] + [''] * 6
    return c[0] == '1', c[1], c[2:6]


def change_password(user, old, new):
    h_old = pbkdf2(old, get_salt(user))
    salt = os.urandom(16)
    r = q("DECLARE @t TABLE (Ok bit, Msg nvarchar(200)); "
          f"INSERT @t EXEC sitemon.usp_ChangePassword {lit(user)}, {hx(h_old)}, {hx(salt)}, {hx(pbkdf2(new, salt))}, '{APP}', {lit(HOST)}; SELECT Ok, Msg FROM @t")
    return r[0][0] == '1', (r[0][1] if len(r[0]) > 1 else '')



# ------------------------------------------------------------------ "Remember me" (2026-11-25, same file for every app of this folder)
# The password is kept encrypted with the Windows login of the person (DPAPI): another Windows user - or another PC - cannot
# read it. File: loads\remember_me.json (one entry per Windows user). Untick the box once and it is forgotten.
import base64
import ctypes
import json


class _Blob(ctypes.Structure):
    _fields_ = [('cbData', ctypes.c_uint32), ('pbData', ctypes.POINTER(ctypes.c_char))]


def _dpapi(data, protect):
    inb = _Blob(len(data), ctypes.cast(ctypes.create_string_buffer(data, len(data)), ctypes.POINTER(ctypes.c_char)))
    out = _Blob()
    f = ctypes.windll.crypt32.CryptProtectData if protect else ctypes.windll.crypt32.CryptUnprotectData
    ok = f(ctypes.byref(inb), None, None, None, None, 0, ctypes.byref(out)) if protect else \
        f(ctypes.byref(inb), None, None, None, None, 0, ctypes.byref(out))
    if not ok:
        raise OSError('DPAPI failed')
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        ctypes.windll.kernel32.LocalFree(out.pbData)


REMEMBER_FILE = os.path.join(HERE, 'loads', 'remember_me.json')


def _remember_all():
    try:
        with open(REMEMBER_FILE, encoding='utf-8') as fh:
            return json.load(fh)
    except Exception:
        return {}


def remember_load():
    """(username, password) saved for this Windows user, or ('', '')"""
    try:
        e = _remember_all().get(WIN)
        if not e:
            return '', ''
        return e['user'], _dpapi(base64.b64decode(e['pw']), False).decode('utf-8')
    except Exception:
        return '', ''


def remember_save(user, pw):
    try:
        d = _remember_all()
        d[WIN] = {'user': user, 'pw': base64.b64encode(_dpapi(pw.encode('utf-8'), True)).decode('ascii')}
        os.makedirs(os.path.dirname(REMEMBER_FILE), exist_ok=True)
        with open(REMEMBER_FILE, 'w', encoding='utf-8') as fh:
            json.dump(d, fh)
    except Exception:
        pass


def remember_clear():
    try:
        d = _remember_all()
        if WIN in d:
            del d[WIN]
            with open(REMEMBER_FILE, 'w', encoding='utf-8') as fh:
                json.dump(d, fh)
    except Exception:
        pass


def add_remember(win, parent, bg='#ffffff'):
    """tick box under the password; fills the saved username + password; returns the BooleanVar"""
    u, p = remember_load()
    win.v_rem = tk.BooleanVar(value=bool(u))
    if u:
        win.u.set(u)
        win.p.set(p)
    k = ui_scale(win)
    n = int(round(13 * k))
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{n + int(9 * k)}" height="{n}" viewBox="0 0 22 13">'
           '<rect x="0.5" y="0.5" width="12" height="12" rx="2.5" fill="%s" stroke="%s"/>%s</svg>')
    win._boxes = (tk.PhotoImage(data=svg % ('#ffffff', '#767676', ''), format='svg'),
                  tk.PhotoImage(data=svg % ('#12968a', '#12968a', '<path d="M3 6.8l2.4 2.4 4.8-5.2" fill="none" stroke="#fff" stroke-width="1.8"/>'), format='svg'))
    return tk.Checkbutton(parent, text='Remember me on this PC', variable=win.v_rem, indicatoron=False, image=win._boxes[0],
                          selectimage=win._boxes[1], compound='left', relief='flat', offrelief='flat', overrelief='flat', bd=0,
                          bg=bg, fg=MU, activebackground=bg, activeforeground=FG, selectcolor=bg, highlightthickness=1,
                          highlightbackground=bg, highlightcolor=ACC, cursor='hand2')


def remember_after(win, user, pw, ok):
    """call after a sign-in try: keep it when ticked and right, forget it when unticked or no longer right"""
    if ok and win.v_rem.get():
        remember_save(user, pw)
    elif not ok and win.v_rem.get():
        remember_clear()           # the saved password is wrong (changed somewhere else) - do not keep trying it
    elif ok:
        remember_clear()


def ui_scale(w):
    """screen scaling of this PC (1.0 = 96 dpi, 1.5 = 150 %), so pixel sizes of the sign-in window follow the text size"""
    try:
        return max(1.0, w.winfo_fpixels('1i') / 96.0)
    except Exception:
        return 1.0


# ------------------------------------------------------------------ the sign-in screen: the same look as PMS Desk
BG, CARD, FIELD, LINE = '#eef2f8', '#ffffff', '#f3f6fb', '#d5dded'
FG, MU, ACC, RED, GRN = '#14233b', '#5b6f8d', '#12968a', '#d24a4a', '#1f9d63'


def _box(w, h, r, fill, line, lw=1):
    """a smooth rounded rectangle as an image (Tk 9 draws SVG itself; a plain canvas has jagged corners)"""
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}"><rect x="{lw / 2}" y="{lw / 2}" width="{w - lw}" '
           f'height="{h - lw}" rx="{r}" fill="{fill}" stroke="{line}" stroke-width="{lw}"/></svg>')
    return tk.PhotoImage(data=svg, format='svg')


class _Button(tk.Canvas):
    """rounded button, usable with the keyboard; config(state=..., text=...) like a tk.Button"""
    def __init__(self, parent, text, command, w, h, r, primary, px):
        super().__init__(parent, width=w, height=h, bg=CARD, highlightthickness=0, takefocus=1, cursor='hand2')
        fill, line = (ACC, ACC) if primary else (FIELD, LINE)
        self.imgs = (_box(w, h, r, fill, line), _box(w, h, r, fill, '#0f6f66' if primary else ACC, 2))
        self.bgi = self.create_image(0, 0, image=self.imgs[0], anchor='nw')
        self.txt = self.create_text(w // 2, h // 2, text=text, fill='#ffffff' if primary else FG,
                                    font=('Segoe UI', -px, 'bold' if primary else 'normal'))
        self.command, self.on = command, True
        for ev in ('<Button-1>', '<Return>', '<space>'):
            self.bind(ev, self._press)
        for ev, i in (('<Enter>', 1), ('<FocusIn>', 1), ('<Leave>', 0), ('<FocusOut>', 0)):
            self.bind(ev, lambda e, i=i: self.itemconfig(self.bgi, image=self.imgs[i]))

    def _press(self, _e):
        if self.on:
            self.command()
        return 'break'        # Enter on this button must not also reach the window's "sign in"

    def config(self, **kw):
        if 'state' in kw:
            self.on = kw.pop('state') != 'disabled'
        if 'text' in kw:
            self.itemconfig(self.txt, text=kw.pop('text'))
        if kw:
            super().config(**kw)


def build_login_card(win, title, subtitle, foot):
    """the sign-in card of PMS Desk (one look for every app).  Sets win.u/p/m/b/v_rem; foot = hint shown on the password box"""
    k = ui_scale(win)
    s = lambda v: int(round(v * k))
    f = lambda px, *style: ('Segoe UI', -s(px)) + style
    win.configure(bg=BG)
    W, H, cw, ch = s(440), s(560), s(340), s(466)
    c = tk.Canvas(win, width=W, height=H, bg=BG, highlightthickness=0)
    c.pack(fill='both', expand=True)
    x, y = (W - cw) // 2, (H - ch) // 2
    mid, inner, left = x + cw // 2, s(282), x + s(29)
    win._imgs = [_box(cw, ch, s(14), CARD, LINE)]
    c.create_image(x, y, image=win._imgs[0], anchor='nw')
    for name in ('logo_full.png', 'icon_256.png'):
        try:
            img = tk.PhotoImage(file=os.path.join(HERE, 'assets', name))
        except Exception:
            continue
        n = max(1, round(img.height() / (54 * k)))
        win._imgs.append(img.subsample(n))
        c.create_image(mid, y + s(55), image=win._imgs[-1])
        break
    c.create_text(mid, y + s(113), text=title, fill=FG, font=f(22, 'bold'))
    c.create_text(mid, y + s(148), text=subtitle, fill=MU, font=f(13))
    win.u, win.p = tk.StringVar(), tk.StringVar()
    rem = add_remember(win, c)
    win.m = tk.Label(c, text='', bg=CARD, fg=RED, wraplength=inner, justify='center', font=f(11, 'bold'))
    entries = []
    for ph, var, show, top, h in (('Username', win.u, '', 175, 39), ('Password', win.p, '•', 223, 37)):
        idle, focus = _box(inner, s(h), s(8), FIELD, LINE), _box(inner, s(h), s(8), FIELD, ACC, 2)
        win._imgs += [idle, focus]
        item = c.create_image(left, y + s(top), image=idle, anchor='nw')
        e = tk.Entry(c, textvariable=var, show=show, relief='flat', bd=0, bg=FIELD, fg=FG, insertbackground=FG, font=f(13), highlightthickness=0)
        c.create_window(left + s(10), y + s(top) + s(h) // 2, window=e, anchor='w', width=inner - s(20))
        hint = tk.Label(e, text=ph, bg=FIELD, fg=MU, bd=0, padx=0, pady=0, font=f(13), cursor='xterm')
        hint.bind('<Button-1>', lambda ev, e=e: e.focus_set())

        def paint(*_a, var=var, hint=hint):
            if var.get():
                hint.place_forget()
            else:
                hint.place(x=2, rely=.5, anchor='w')
        var.trace_add('write', paint)
        paint()
        e.bind('<FocusIn>', lambda ev, i=item, im=focus: c.itemconfig(i, image=im))
        e.bind('<FocusOut>', lambda ev, i=item, im=idle: c.itemconfig(i, image=im))
        entries.append(e)
    if foot:
        entries[1].bind('<Enter>', lambda e: win.m.cget('text') or win.m.config(text=foot, fg=MU))
        entries[1].bind('<Leave>', lambda e: win.m.cget('text') != foot or win.m.config(text='', fg=RED))
    rem.config(font=f(13))
    c.create_window(left, y + s(281), window=rem, anchor='w')
    status = c.create_text(mid, y + s(300), text='Database: checking…', fill=MU, font=f(11), width=inner, justify='center', anchor='n')
    c.create_window(mid, y + s(339), window=win.m)
    win.b = _Button(c, 'Sign in', lambda: win.go(), inner, s(35), s(8), True, s(13))
    c.create_window(left, y + s(357), window=win.b, anchor='nw')
    main = sys.modules.get('__main__')
    conn = _Button(c, 'Connection…', lambda: _connection(win), inner, s(35), s(8), False, s(13))
    if hasattr(main, 'ConnFields'):        # the connection form lives in the Importer; other callers have none
        c.create_window(left, y + s(402), window=conn, anchor='nw')
    win.bind('<Return>', lambda e: win.go())
    entries[0].focus_set()
    _db_status(win, c, status, getattr(main, 'VERSION', ''))
    if win.v_rem.get() and win.u.get() and win.p.get():     # remembered: sign in by itself, like the Site Monitor
        win.m.config(text='Signing in ...', fg=MU)
        win.after(250, win.go)


def _db_status(win, canvas, item, version):
    """'Database connected · version' under the boxes; asked in a thread, read back by the window itself"""
    res = []

    def work():
        try:
            q('SELECT 1')
            res.append((GRN, '● Database connected' + (' · v' + version if version else '')))
        except Exception as e:
            res.append((RED, '● Database not reachable\n' + str(e).strip()[-90:]))

    def poll():
        if res:
            canvas.itemconfig(item, fill=res[0][0], text=res[0][1])
        else:
            win.after(200, poll)
    threading.Thread(target=work, daemon=True).start()
    poll()


def _connection(win):
    """Connection… on the sign-in screen: the same form as File > Database connection"""
    main = sys.modules['__main__']
    d = tk.Toplevel(win)
    d.title('Database connection')
    d.resizable(False, False)
    d.transient(win)
    form = main.ConnFields(d, db.CONN or {'server': r'.\DATABASE_POWERBI', 'auth': 'windows'})
    form.pack(fill='x', padx=8, pady=8)

    def save():
        def done(ok):
            if not ok and not messagebox.askyesno('Not connected', 'The test did not connect. Save it anyway?', parent=d):
                return
            db.save_conn(form.get())
            subprocess.Popen([sys.executable.replace('python.exe', 'pythonw.exe'), '-I', os.path.abspath(main.__file__)], cwd=HERE, creationflags=NOWIN)
            win.destroy()
        form.test(then=done)
    b = ttk.Frame(d)
    b.pack(fill='x', padx=10, pady=10)
    ttk.Button(b, text='Save and restart', command=save).pack(side='left')
    ttk.Button(b, text='Cancel', command=d.destroy).pack(side='right')
    d.grab_set()
    _center(d)


# ------------------------------------------------------------------ the dialogs
def _center(w):
    w.update_idletasks()
    x = (w.winfo_screenwidth() - w.winfo_width()) // 2
    y = (w.winfo_screenheight() - w.winfo_height()) // 3
    w.geometry(f'+{x}+{y}')


class _Login(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title('PMS MANAGER Importer - sign in')
        self.resizable(False, False)
        ico = os.path.join(HERE, 'assets', 'app.ico')
        if os.path.exists(ico):
            try:
                self.iconbitmap(ico)
            except Exception:
                pass
        self.ok = False
        build_login_card(self, 'PMS MANAGER Importer', 'Abadan Refinery Upgrading Project · Phase 2-2',
                         'First password = your phone number (you will be asked to change it).\nEvery sign-in and every wrong attempt is recorded.')
        self.protocol('WM_DELETE_WINDOW', self.destroy)
        _center(self)

    def go(self):
        u, p = self.u.get().strip(), self.p.get()
        self.m.config(fg=RED)
        if not u or not p:
            self.m.config(text='Type your username and password.')
            return
        self.b.config(state='disabled', text='...')
        self.update()
        try:
            ok, msg, row = try_login(u, p)
        except Exception as e:
            self.m.config(text='Cannot reach the database server: ' + str(e)[:150])
            self.b.config(state='normal', text='Sign in')
            return
        remember_after(self, u, p, ok)
        if not ok:
            self.m.config(text='⚠ ' + (msg or 'Wrong username or password.'))
            self.p.set('')
            self.b.config(state='normal', text='Sign in')
            return
        USER.update(name=row[0], display=row[1] or row[0], role=row[2], must=row[3] == '1')
        # kept in memory only: admin procedures check it on every call (signature import)
        USER['hash'] = pbkdf2(p, get_salt(u)) if USER['role'] == 'Admin' else None
        if USER['must']:
            if not self.force_change(p):
                self.b.config(state='normal', text='Sign in')
                USER['name'] = None
                return
            if self.v_rem.get() and getattr(self, '_chg_pw', None):
                remember_save(u, self._chg_pw)
        self.ok = True
        self.destroy()

    def force_change(self, old):
        d = _Change(self, old, forced=True)
        self.wait_window(d)
        self._chg_pw = getattr(d, 'new_password', None)
        return d.done


class _Change(tk.Toplevel):
    def __init__(self, parent, old='', forced=False):
        super().__init__(parent)
        self.title('Change password')
        self.resizable(False, False)
        self.done = False
        self.old = tk.StringVar(value=old)
        self.n1, self.n2 = tk.StringVar(), tk.StringVar()
        f = ttk.Frame(self, padding=18)
        f.pack()
        if forced:
            ttk.Label(f, text='Welcome. For your safety choose a new password now\n(at least 6 characters).', font=('Segoe UI', 10)).grid(row=0, column=0, columnspan=2, pady=(0, 10))
        for i, (lab, var) in enumerate((('Old password', self.old), ('New password', self.n1), ('Repeat the new password', self.n2)), 1):
            ttk.Label(f, text=lab).grid(row=i, column=0, sticky='w', pady=3)
            ttk.Entry(f, textvariable=var, show='•', width=28).grid(row=i, column=1, pady=3, padx=(10, 0))
        self.m = ttk.Label(f, text='', foreground='#c00000', wraplength=320)
        self.m.grid(row=4, column=0, columnspan=2, pady=4)
        ttk.Button(f, text='Save', command=self.save).grid(row=5, column=1, sticky='e', pady=(6, 0))
        self.bind('<Return>', lambda e: self.save())
        self.transient(parent)
        self.grab_set()
        _center(self)

    def save(self):
        if len(self.n1.get()) < 6:
            self.m.config(text='The new password needs at least 6 characters.')
        elif self.n1.get() != self.n2.get():
            self.m.config(text='The two new passwords are not the same.')
        elif self.n1.get() == self.old.get():
            self.m.config(text='Choose a password that is different from the old one.')
        else:
            try:
                ok, msg = change_password(USER['name'], self.old.get(), self.n1.get())
            except Exception as e:
                self.m.config(text=str(e)[:200])
                return
            if ok:
                if USER.get('role') == 'Admin':
                    USER['hash'] = pbkdf2(self.n1.get(), get_salt(USER['name']))
                self.done = True
                self.new_password = self.n1.get()
                self.destroy()
            else:
                self.m.config(text=msg)


def login_gate():
    # test switch only with a marker file that is never shipped (an environment variable alone must not open the door)
    if os.environ.get('PPC_NO_LOGIN') == '1' and os.path.exists(os.path.join(HERE, 'loads', '.dev_nologin')):
        return
    try:
        needed = accounts_exist()
    except Exception:
        needed = True       # server not reachable: the door stays shut; the screen shows why and has Connection...
    if not needed:
        return
    w = _Login()
    w.mainloop()
    if not w.ok:
        sys.exit(0)
    log('page', 'start', 'PMS MANAGER Importer opened')


# ------------------------------------------------------------------ access log (one background thread)
_Q = queue.Queue()


def _worker():
    while True:
        ev, page, detail, ok = _Q.get()
        try:
            q(f"EXEC sitemon.usp_Log {lit(USER['name'])}, '{APP}', {lit(ev)}, {lit(page)}, {lit((detail or '')[:900])}, {1 if ok else 0}, {lit(HOST)}, {lit(WIN)}")
        except Exception:
            pass


def log(ev, page, detail='', ok=True):
    if USER['name']:
        _Q.put((ev, page, detail, ok))


threading.Thread(target=_worker, daemon=True).start()


# ------------------------------------------------------------------ feedback
def describe(w, x, y):
    """what is under the pointer: for a table the column heading + the first cells of the row"""
    try:
        t = w.winfo_containing(x, y) or w
        out = [f'widget {t.winfo_class()}']
        if isinstance(t, ttk.Treeview):
            col = t.identify_column(x - t.winfo_rootx())
            row = t.identify_row(y - t.winfo_rooty())
            try:
                ci = int(col.replace('#', '')) - 1
                cols = t['columns']
                head = t.heading(cols[ci], 'text') if 0 <= ci < len(cols) else t.heading('#0', 'text')
                out.append(f'Column: {head}')
            except Exception:
                pass
            if row:
                vals = t.item(row, 'values')
                out.append('Row: ' + ' | '.join(str(v) for v in vals[:3]))
        else:
            try:
                txt = t.cget('text')
                if txt:
                    out.append('Text: ' + str(txt)[:80])
            except Exception:
                pass
        return ' · '.join(out)
    except Exception:
        return ''


class _Feedback(tk.Toplevel):
    def __init__(self, app, kind, target):
        super().__init__(app)
        self.title('Report a bug' if kind == 'bug' else 'Suggest something')
        self.kind, self.target, self.app = kind, target, app
        f = ttk.Frame(self, padding=14)
        f.pack(fill='both', expand=True)
        ttk.Label(f, text=('🐞 Report a bug' if kind == 'bug' else '💡 Suggest something'), font=('Segoe UI', 12, 'bold')).pack(anchor='w')
        ttk.Label(f, text=f'Tab: {_tab_name(app)}\n{target}', foreground='#666', wraplength=420, justify='left').pack(anchor='w', pady=6)
        ttk.Label(f, text='What is wrong / what would you like?').pack(anchor='w')
        self.t = tk.Text(f, width=56, height=7, wrap='word')
        self.t.pack(pady=4)
        self.t.focus_set()
        self.m = ttk.Label(f, text='', foreground='#c00000')
        self.m.pack(anchor='w')
        b = ttk.Frame(f)
        b.pack(anchor='e')
        ttk.Button(b, text='Cancel', command=self.destroy).pack(side='left', padx=6)
        ttk.Button(b, text='Send', command=self.send).pack(side='left')
        self.transient(app)
        _center(self)

    def send(self):
        txt = self.t.get('1.0', 'end').strip()
        if len(txt) < 3:
            self.m.config(text='Please write a few words.')
            return
        try:
            q(f"EXEC sitemon.usp_AddFeedback {lit(USER['name'])}, '{APP}', '{self.kind}', {lit(_tab_name(self.app))}, {lit(self.target[:400])}, {lit(txt)}, {lit('PMS MANAGER Importer')}")
        except Exception as e:
            self.m.config(text=str(e)[:200])
            return
        messagebox.showinfo('Thank you', 'Sent to the administrator.', parent=self)
        self.destroy()


def _tab_name(app):
    try:
        return app.nb.tab(app.nb.select(), 'text').strip()
    except Exception:
        return ''


_POP = {'t': 0.0}


def attach(app):
    import time
    if not USER['name']:
        return
    # 1) tabs
    last = {'t': None}

    def on_tab(_e=None):
        t = _tab_name(app)
        if t and t != last['t']:
            last['t'] = t
            log('page', t, 'opened the tab')
    try:
        app.nb.bind('<<NotebookTabChanged>>', on_tab, add='+')
        on_tab()
    except Exception:
        pass

    # 2) every menu command is logged
    def wrap(menu, path=''):
        try:
            n = menu.index('end')
        except Exception:
            return
        if n is None:
            return
        for i in range(n + 1):
            try:
                typ = menu.type(i)
                label = menu.entrycget(i, 'label') if typ not in ('separator', 'tearoff') else ''
                if typ == 'cascade':
                    sub = app.nametowidget(menu.entrycget(i, 'menu'))
                    wrap(sub, path + label + ' > ')
                elif typ == 'command':
                    cmd = menu.entrycget(i, 'command')
                    if not cmd:
                        continue

                    def run(c=cmd, p=path + label):
                        log('action', _tab_name(app), 'menu: ' + p)
                        return app.tk.call(c)
                    menu.entryconfigure(i, command=run)
            except Exception:
                continue
    try:
        wrap(app.nametowidget(app.cget('menu')))
    except Exception:
        pass

    # 3) right-click: what fits the thing under the pointer (rclick.py), then report a bug / suggest.
    #    A window's own pop-up menu keeps its entries and gets the general ones below them.
    orig = tk.Menu.tk_popup
    where = {'x': 0, 'y': 0}
    shown = {'m': None}

    def extend(m, w, x, y, own):
        try:
            rclick.fill(app, m, w, x, y, own)
        except Exception as e:           # the menu must still open
            print('right-click menu:', e)
        if m.index('end') is not None:
            m.add_separator()
        m.add_command(label='🐞 Report a bug here ...', command=lambda: _Feedback(app, 'bug', describe(app, x, y)))
        m.add_command(label='💡 Suggest something ...', command=lambda: _Feedback(app, 'idea', describe(app, x, y)))
        m._sa = True

    def popup(self, x, y, entry=''):
        _POP['t'] = time.time()
        if not getattr(self, '_sa', False):
            w = app.winfo_containing(where['x'], where['y'])
            if w is not None:
                extend(self, w, where['x'], where['y'], True)
        try:
            return orig(self, x, y, entry)
        finally:
            _POP['t'] = time.time()      # the menu may have stayed open for long
    tk.Menu.tk_popup = popup

    def right_click(x, y):
        if time.time() - _POP['t'] < 0.4:
            return
        w = app.winfo_containing(x, y)
        if w is None or isinstance(w, tk.Menu):
            return
        if shown['m'] is not None:
            shown['m'].destroy()
        shown['m'] = m = tk.Menu(app, tearoff=0)
        extend(m, w, x, y, False)
        orig(m, x, y)

    def released(e):
        x, y = e.x_root, e.y_root
        app.after(120, lambda: right_click(x, y))
    app.bind_all('<ButtonRelease-3>', released, add='+')
    app.bind_all('<Button-3>', lambda e: where.update(x=e.x_root, y=e.y_root), add='+')

    # 4) menus: Help > report / suggest / password / sign out ; Tools > PDFs into the database
    try:
        menubar = app.nametowidget(app.cget('menu'))
        acc = tk.Menu(menubar, tearoff=0)
        acc.add_command(label=f"Signed in as {USER['display']} ({USER['role']})", state='disabled')
        acc.add_separator()
        acc.add_command(label='🐞 Report a bug ...', command=lambda: _Feedback(app, 'bug', ''))
        acc.add_command(label='💡 Suggest something ...', command=lambda: _Feedback(app, 'idea', ''))
        acc.add_separator()
        acc.add_command(label='Change my password ...', command=lambda: _change_dialog(app))
        # users, passwords and the access log are managed only in the Access Manager app
        acc.add_command(label='Sign out (closes the app)', command=lambda: (log('logout', '', ''), remember_clear(), time.sleep(0.8), app.on_close()))
        menubar.add_cascade(label='Account', menu=acc)
        for i in range(menubar.index('end') + 1):
            if menubar.type(i) == 'cascade' and menubar.entrycget(i, 'label') == 'Tools':
                tm = app.nametowidget(menubar.entrycget(i, 'menu'))
                tm.add_separator()
                tm.add_command(label="Store contractors' PDFs in the database (for the Site Monitor) ...", command=lambda: PdfStoreDialog(app))
                break
    except Exception as e:
        print('site_access menus:', e)


def _change_dialog(app):
    d = _Change(app)
    app.wait_window(d)
    if d.done:
        messagebox.showinfo('Password', 'Your password was changed.', parent=app)


# ------------------------------------------------------------------ contractors' PDFs -> database
DEFAULT_FOLDERS = [r'Z:\Contractors', r'Z:\Subcontractor\PPC']


class PdfStoreDialog(tk.Toplevel):
    """index the contractors' folder (new Excel / PDF files), then copy each PDF into PPC_Soleh_Docs.doc.FileBlob so the
    PMS MANAGER Site Monitor shows the hard copy of every day for every contractor"""

    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("Contractors' PDFs -> database")
        self.running = False
        first = next((p for p in DEFAULT_FOLDERS if os.path.isdir(p)), DEFAULT_FOLDERS[-1])
        self.folder = tk.StringVar(value=first)
        self.days = tk.StringVar(value='90')
        f = ttk.Frame(self, padding=14)
        f.pack(fill='both', expand=True)
        ttk.Label(f, text="Each contractor's Excel and signed PDF of a day sit in one folder of the share.\nThis reads the PDFs and stores them in the database (PPC_Soleh_Docs), so the PMS MANAGER Site Monitor\nshows the hard copy of any day without the share.", justify='left').pack(anchor='w')
        r = ttk.Frame(f)
        r.pack(fill='x', pady=8)
        ttk.Label(r, text='Folder').grid(row=0, column=0, sticky='w')
        ttk.Entry(r, textvariable=self.folder, width=60).grid(row=0, column=1, padx=6)
        ttk.Label(r, text='Only the last (days)').grid(row=1, column=0, sticky='w', pady=4)
        e = ttk.Entry(r, textvariable=self.days, width=8)
        e.grid(row=1, column=1, sticky='w', padx=6)
        ttk.Label(r, text='0 = every PDF ever (about 3 MB each: the full history is several GB)', foreground='#666').grid(row=2, column=1, sticky='w', padx=6)
        self.out = tk.Text(f, width=90, height=14, wrap='word', state='disabled')
        self.out.pack(fill='both', expand=True, pady=6)
        b = ttk.Frame(f)
        b.pack(anchor='e')
        self.btn = ttk.Button(b, text='Start', command=self.start)
        self.btn.pack(side='left', padx=6)
        ttk.Button(b, text='Close', command=self.destroy).pack(side='left')
        _center(self)

    def say(self, s):
        def w():
            self.out.config(state='normal')
            self.out.insert('end', s + '\n')
            self.out.see('end')
            self.out.config(state='disabled')
        try:
            self.after(0, w)
        except Exception:
            pass
        try:
            self.app.msg('PDFs: ' + s)
        except Exception:
            pass

    def start(self):
        if self.running:
            return
        folder = self.folder.get().strip()
        if not os.path.isdir(folder):
            messagebox.showerror('Folder', f'{folder} cannot be reached.', parent=self)
            return
        try:
            n = int(self.days.get().strip() or '0')
        except ValueError:
            n = 90
        import datetime as dt
        since = 'all' if n <= 0 else (dt.date.today() - dt.timedelta(days=n)).isoformat()
        self.running = True
        self.btn.config(state='disabled')
        log('action', 'Documents', f'store contractor PDFs: {folder} since {since}')
        threading.Thread(target=self.work, args=(folder, since), daemon=True).start()

    def work(self, folder, since):
        try:
            from ppc import docindex
            self.say('1) reading the folder for new files ...')
            docindex.index_folders([folder], content=False, log=self.say)
            self.say('2) copying the PDFs into the database ...')
            ps = os.path.join(HERE, 'tools', 'store_pdfs.ps1')
            args = ['powershell', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', ps, '-Since', since, '-Folder', folder]
            if db.SERVER:
                args += ['-Server', db.SERVER]
            p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace', creationflags=NOWIN)
            for line in p.stdout:
                self.say(line.rstrip())
            p.wait()
            self.say('done.' if p.returncode == 0 else f'finished with code {p.returncode}')
        except Exception as e:
            self.say(f'failed: {type(e).__name__}: {e}')
        finally:
            self.running = False
            try:
                self.after(0, lambda: self.btn.config(state='normal'))
            except Exception:
                pass
