"""Users, passwords, access log and reports for the PMS MANAGER Importer (administrators only; added 2026-11-24).
Same accounts and tables as PMS MANAGER Site Monitor (schema sitemon in PPC_Soleh). Opened from  Account > Users & access ... .
Stdlib only. Passwords are never stored: only PBKDF2-HMAC-SHA256 hashes (computed here with a new random salt)."""
import os
import zipfile
import xml.etree.ElementTree as ET
import tkinter as tk
from tkinter import ttk, messagebox, filedialog

import site_access as SA

PIE = ['#2bb3a3', '#f08a5d', '#4f9fe8', '#a17be0', '#e0b13c', '#e0607e', '#5fbf6f', '#36c5d6', '#c98b5a', '#7f8fa6']
HEADS = [('first', 'first name', 'firstname', 'name', 'نام'), ('last', 'last name', 'lastname', 'surname', 'family', 'نام خانوادگی'),
         ('phone', 'mobile', 'tel', 'phone number', 'تلفن', 'موبایل', 'شماره', 'شماره تماس', 'شماره موبایل', 'همراه'),
         ('job', 'job title', 'title', 'position', 'شغل', 'سمت', 'عنوان شغلی'), ('job group', 'group', 'jobgroup', 'department', 'گروه شغلی', 'گروه'),
         ('username', 'user', 'user name', 'نام کاربری'), ('role', 'نقش')]


def nz(v):
    return '' if v in (None, 'NULL') else v


def rows(sql):
    return SA.q(sql)


def digits(s):
    return (s or '').translate({ord(c): ord('0') + i for i, c in enumerate('۰۱۲۳۴۵۶۷۸۹')}).translate({ord(c): ord('0') + i for i, c in enumerate('٠١٢٣٤٥٦٧٨٩')})


def read_xlsx(path):
    """first sheet of an .xlsx as a list of rows (stdlib zip + xml)"""
    ns = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main'}
    with zipfile.ZipFile(path) as z:
        ss = []
        if 'xl/sharedStrings.xml' in z.namelist():
            for si in ET.fromstring(z.read('xl/sharedStrings.xml')).findall('m:si', ns):
                ss.append(''.join(t.text or '' for t in si.iter('{%s}t' % ns['m'])))
        name = 'xl/worksheets/sheet1.xml' if 'xl/worksheets/sheet1.xml' in z.namelist() else next(n for n in z.namelist() if n.startswith('xl/worksheets/sheet'))
        out = []
        for r in ET.fromstring(z.read(name)).iter('{%s}row' % ns['m']):
            cells = {}
            for c in r.findall('m:c', ns):
                ref = c.get('r', '')
                col = 0
                for ch in ref:
                    if ch.isalpha():
                        col = col * 26 + (ord(ch.upper()) - 64)
                    else:
                        break
                v = c.find('m:v', ns)
                t = c.get('t')
                if t == 's' and v is not None:
                    val = ss[int(v.text)]
                elif t == 'inlineStr':
                    val = ''.join(x.text or '' for x in c.iter('{%s}t' % ns['m']))
                else:
                    val = v.text if v is not None else ''
                cells[col - 1] = val or ''
            out.append([cells.get(i, '') for i in range(max(cells) + 1)] if cells else [])
        return out


class AdminWindow(tk.Toplevel):
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title('Users, passwords and access log')
        self.geometry('1100x640')
        nb = ttk.Notebook(self)
        nb.pack(fill='both', expand=True)
        self.t_users, self.t_log, self.t_fb = ttk.Frame(nb), ttk.Frame(nb), ttk.Frame(nb)
        nb.add(self.t_users, text=' ✏ Users & passwords ')
        nb.add(self.t_log, text=' 📊 Access log ')
        nb.add(self.t_fb, text=' 🐞 Reports & ideas ')
        self.build_users()
        self.build_log()
        self.build_fb()
        self.load_users()

    # ------------------------------------------------------------------ users
    def build_users(self):
        f = self.t_users
        bar = ttk.Frame(f, padding=6)
        bar.pack(fill='x')
        for lab, cmd in (('+ New user', lambda: self.edit(None)), ('Edit / reset password', self.edit_sel), ('📥 Import people from Excel ...', self.import_xlsx), ('Refresh', self.load_users)):
            ttk.Button(bar, text=lab, command=cmd).pack(side='left', padx=3)
        self.cnt = ttk.Label(bar, text='')
        self.cnt.pack(side='right')
        cols = ('user', 'name', 'phone', 'job', 'group', 'role', 'apps', 'active', 'password', 'last')
        self.tu = ttk.Treeview(f, columns=cols, show='headings')
        for c, w in zip(cols, (110, 160, 100, 140, 120, 70, 140, 50, 170, 140)):
            self.tu.heading(c, text=c.capitalize())
            self.tu.column(c, width=w)
        self.tu.pack(fill='both', expand=True, padx=6, pady=4)
        self.tu.bind('<Double-1>', lambda e: self.edit_sel())
        ttk.Label(f, text='Excel columns (first row = headers): First name · Last name · Phone · Job · Job group (optional: Username, Role). The first password is the phone number; the person must change it at the first sign-in.',
                  foreground='#666', wraplength=1000).pack(anchor='w', padx=8, pady=(0, 6))

    def load_users(self):
        try:
            data = rows("SELECT AccountID, Username, ISNULL(FirstName,''), ISNULL(LastName,''), ISNULL(Phone,''), ISNULL(JobTitle,''), ISNULL(JobGroup,''), Role, Apps, Active, MustChange, "
                        "ISNULL(CONVERT(varchar(16),PwChangedAt,120),''), ISNULL(CONVERT(varchar(16),LastLogin,120),'never') FROM sitemon.vAccount ORDER BY Role, Username")
        except Exception as e:
            messagebox.showerror('Users', str(e)[:300], parent=self)
            return
        self.tu.delete(*self.tu.get_children())
        self.users = {}
        for r in data:
            r = (r + [''] * 13)[:13]
            self.users[r[0]] = r
            self.tu.insert('', 'end', iid=r[0], values=(r[1], (r[2] + ' ' + r[3]).strip(), r[4], r[5], r[6], r[7], r[8],
                                                        'yes' if r[9] == '1' else 'OFF', 'first password' if r[10] == '1' else 'changed ' + r[11], r[12]))
        self.cnt.config(text=f'{len(data)} people')

    def edit_sel(self):
        s = self.tu.selection()
        if s:
            self.edit(self.users.get(s[0]))

    def edit(self, r):
        d = tk.Toplevel(self)
        d.title('New user' if not r else 'Edit ' + r[1])
        d.transient(self)
        v = {k: tk.StringVar(value=(nz(r[i]) if r else '')) for k, i in (('fn', 2), ('ln', 3), ('ph', 4), ('u', 1), ('jt', 5), ('jg', 6))}
        role = tk.StringVar(value=r[7] if r else 'Viewer')
        pw = tk.StringVar()
        apps = r[8] if r else ''
        reg = rows("SELECT AppKey, Title, Active FROM sitemon.vApp WHERE AdminOnly = 0 ORDER BY SortOrder, AppKey")
        avars = {k: tk.BooleanVar(value=(k in apps.split(',')) if r else (on == '1')) for k, _, on in reg}
        ac = tk.BooleanVar(value=(r[9] == '1') if r else True)
        f = ttk.Frame(d, padding=14)
        f.pack()
        for i, (lab, k) in enumerate((('First name', 'fn'), ('Last name', 'ln'), ('Phone', 'ph'), ('Username (empty = phone)', 'u'), ('Job', 'jt'), ('Job group', 'jg'))):
            ttk.Label(f, text=lab).grid(row=i, column=0, sticky='w', pady=2)
            ttk.Entry(f, textvariable=v[k], width=34).grid(row=i, column=1, pady=2, padx=8)
        ttk.Label(f, text='Role').grid(row=6, column=0, sticky='w')
        ttk.Combobox(f, textvariable=role, values=('Admin', 'Manager', 'Viewer'), state='readonly', width=12).grid(row=6, column=1, sticky='w', padx=8, pady=2)
        ttk.Label(f, text='Password' + (' (empty = phone number)' if not r else ' (empty = keep; type one to reset)')).grid(row=7, column=0, sticky='w')
        ttk.Entry(f, textvariable=pw, width=34).grid(row=7, column=1, pady=2, padx=8)
        for i, (k, title, on) in enumerate(reg):
            ttk.Checkbutton(f, text='may open ' + title + ('' if on == '1' else ' (off)'), variable=avars[k]).grid(row=8 + i, column=1, sticky='w')
        n0 = 8 + len(reg)
        ttk.Checkbutton(f, text='account is active', variable=ac).grid(row=n0, column=1, sticky='w')
        msg = ttk.Label(f, text='', foreground='#c00000', wraplength=380)
        msg.grid(row=n0 + 1, column=0, columnspan=2)

        def save():
            ph = digits(v['ph'].get().strip())
            u = v['u'].get().strip() or ph
            if not u:
                msg.config(text='A username or a phone number is needed.')
                return
            ap = ','.join(k for k, v_ in avars.items() if v_.get())
            if not ap and role.get() != 'Admin':
                msg.config(text='Tick at least one app.')
                return
            p = pw.get() or ('' if r else ph)
            if not r and not p:
                msg.config(text='A new user needs a phone number or a password.')
                return
            try:
                self.save_user(r[0] if r else 0, u, v['fn'].get(), v['ln'].get(), ph, v['jt'].get(), v['jg'].get(), role.get(), ap, ac.get(), p)
            except Exception as e:
                msg.config(text=str(e).split('\n')[-1][:200])
                return
            d.destroy()
            self.load_users()
        ttk.Button(f, text='Save', command=save).grid(row=n0 + 2, column=1, sticky='e', pady=8)
        d.grab_set()

    def save_user(self, uid, u, fn, ln, ph, jt, jg, role, apps, active, pw):
        salt = hsh = 'NULL'
        if pw:
            if len(pw) < 6:
                raise ValueError('The password needs at least 6 characters.')
            s = os.urandom(16)
            salt, hsh = SA.hx(s), SA.hx(SA.pbkdf2(pw, s))
        L = SA.lit
        rows(f"EXEC sitemon.usp_AdminSave {L(SA.USER['name'])}, {int(uid)}, {L(u)}, {L(fn)}, {L(ln)}, {L(ph)}, {L(jt)}, {L(jg)}, '{role}', '{apps}', {1 if active else 0}, {salt}, {hsh}")
        SA.log('account', 'Users', f'saved {u} ({role})')

    def import_xlsx(self):
        path = filedialog.askopenfilename(parent=self, title='People list (Excel)', filetypes=[('Excel', '*.xlsx')])
        if not path:
            return
        try:
            data = read_xlsx(path)
            hd = [(h or '').strip().lower() for h in (data[0] if data else [])]
            col = {}
            for k, names in enumerate(HEADS):
                for i, h in enumerate(hd):
                    if h in names and k not in col:
                        col[k] = i
            if 2 not in col and 5 not in col:
                raise ValueError('The first row needs headers: first name, last name, phone, job, job group.')
            made, skipped, notes = 0, 0, []
            default_apps = ','.join(r_[0] for r_ in rows("SELECT AppKey FROM sitemon.App WHERE Active = 1 AND AdminOnly = 0"))
            for n, r in enumerate(data[1:], 2):
                g = lambda k: (r[col[k]].strip() if k in col and col[k] < len(r) else '')
                ph = digits(g(2)).replace(' ', '').replace('-', '').split('.')[0]
                if 9 <= len(ph) <= 10 and not ph.startswith('0'):
                    ph = '0' + ph
                u = g(5) or ph
                if not u and not g(0) and not g(1):
                    continue
                if not u or len(ph) < 6:
                    skipped += 1
                    notes.append(f'row {n}: no phone number')
                    continue
                role = g(6) if g(6) in ('Admin', 'Manager') else 'Viewer'
                try:
                    self.save_user(0, u, g(0), g(1), ph, g(3), g(4), role, default_apps, True, ph)
                    made += 1
                except Exception as e:
                    skipped += 1
                    notes.append(f'row {n} ({u}): ' + str(e).split('\n')[-1][:120])
            messagebox.showinfo('Import', f'{made} people added, {skipped} skipped.\n' + '\n'.join(notes[:15]), parent=self)
            self.load_users()
        except Exception as e:
            messagebox.showerror('Import', str(e)[:400], parent=self)

    # ------------------------------------------------------------------ access log
    def build_log(self):
        f = self.t_log
        bar = ttk.Frame(f, padding=6)
        bar.pack(fill='x')
        self.lu, self.lapp, self.lev = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.lwarn = ttk.Label(bar, text='', font=('Segoe UI', 10, 'bold'))
        self.lwarn.pack(side='right')
        for lab, var, vals in (('User', self.lu, ['']), ('App', self.lapp, ['', 'monitor', 'importer']), ('Kind', self.lev, ['', 'login', 'login_failed', 'logout', 'page', 'action', 'password', 'account', 'feedback'])):
            ttk.Label(bar, text=lab).pack(side='left', padx=(8, 2))
            cb = ttk.Combobox(bar, textvariable=var, values=vals, width=16)
            cb.pack(side='left')
            if lab == 'User':
                self.cb_user = cb
        ttk.Button(bar, text='Show', command=self.load_log).pack(side='left', padx=8)
        pw = ttk.PanedWindow(f, orient='horizontal')
        pw.pack(fill='both', expand=True, padx=6, pady=4)
        left = ttk.Frame(pw)
        pw.add(left, weight=3)
        cols = ('at', 'user', 'app', 'kind', 'window', 'detail', 'pc')
        self.tl = ttk.Treeview(left, columns=cols, show='headings')
        for c, w in zip(cols, (125, 90, 70, 90, 150, 220, 90)):
            self.tl.heading(c, text=c.capitalize())
            self.tl.column(c, width=w)
        self.tl.tag_configure('bad', foreground='#c00000')
        self.tl.pack(fill='both', expand=True)
        right = ttk.Frame(pw)
        pw.add(right, weight=1)
        ttk.Label(right, text='Most used windows (visits)', font=('Segoe UI', 10, 'bold')).pack()
        self.pie = tk.Canvas(right, width=320, height=260, highlightthickness=0)
        self.pie.pack()
        self.legend = tk.Text(right, width=44, height=12, state='disabled', relief='flat')
        self.legend.pack(fill='both', expand=True)
        self.after(300, self.load_log)

    def load_log(self):
        try:
            users = [r[0] for r in rows("SELECT Username FROM sitemon.vAccount ORDER BY Username")]
            self.cb_user['values'] = [''] + users
            w = ['1=1']
            if self.lu.get():
                w.append(f"Username = {SA.lit(self.lu.get())}")
            if self.lapp.get():
                w.append(f"App = {SA.lit(self.lapp.get())}")
            if self.lev.get():
                w.append(f"Event = {SA.lit(self.lev.get())}")
            wh = ' AND '.join(w)
            data = rows(f"SELECT TOP 1500 CONVERT(varchar(19),At,120), ISNULL(Username,''), ISNULL(App,''), Event, ISNULL(Page,''), ISNULL(Detail,''), ISNULL(Host,''), Ok FROM sitemon.AuditLog WHERE {wh} ORDER BY LogID DESC")
            pages = rows(f"SELECT TOP 12 ISNULL(Page,'?'), COUNT(*) FROM sitemon.AuditLog WHERE Event = 'page' AND {wh} GROUP BY Page ORDER BY 2 DESC")
            fail = rows("SELECT COUNT(*) FROM sitemon.AuditLog WHERE Event = 'login_failed' AND At >= DATEADD(hour, -24, SYSDATETIME())")
        except Exception as e:
            messagebox.showerror('Access log', str(e)[:300], parent=self)
            return
        self.tl.delete(*self.tl.get_children())
        for r in data:
            r = (r + [''] * 8)[:8]
            self.tl.insert('', 'end', values=tuple(nz(x) for x in r[:7]), tags=(() if r[7] == '1' else ('bad',)))
        nf = int(fail[0][0]) if fail else 0
        self.lwarn.config(text=f'⚠ {nf} wrong sign-ins in the last 24 h' if nf else '✔ no wrong sign-ins in the last 24 h', foreground='#c00000' if nf else '#0a7a0a')
        self.draw_pie([(p, int(n)) for p, n in pages])

    def draw_pie(self, items):
        c = self.pie
        c.delete('all')
        tot = sum(n for _, n in items)
        self.legend.config(state='normal')
        self.legend.delete('1.0', 'end')
        if not tot:
            c.create_text(160, 130, text='nothing recorded yet')
        else:
            a = 90.0
            for i, (p, n) in enumerate(items):
                ext = n / tot * 360
                col = PIE[i % len(PIE)]
                if len(items) == 1:
                    c.create_oval(30, 20, 290, 240, fill=col, outline='white')
                else:
                    c.create_arc(30, 20, 290, 240, start=a, extent=-ext, fill=col, outline='white')
                a -= ext
                self.legend.insert('end', f'■ {p}   {n}  ({n / tot * 100:.0f}%)\n')
                self.legend.tag_add(f't{i}', f'{i + 1}.0', f'{i + 1}.1')
                self.legend.tag_config(f't{i}', foreground=col)
        self.legend.config(state='disabled')

    # ------------------------------------------------------------------ reports & ideas
    def build_fb(self):
        f = self.t_fb
        bar = ttk.Frame(f, padding=6)
        bar.pack(fill='x')
        ttk.Button(bar, text='Refresh', command=self.load_fb).pack(side='left')
        ttk.Button(bar, text='Mark done', command=lambda: self.set_fb('done')).pack(side='left', padx=4)
        ttk.Button(bar, text='Not doing', command=lambda: self.set_fb('no')).pack(side='left')
        ttk.Button(bar, text='Seen', command=lambda: self.set_fb('seen')).pack(side='left', padx=4)
        cols = ('when', 'who', 'app', 'kind', 'window', 'where', 'text', 'status')
        self.tf = ttk.Treeview(f, columns=cols, show='headings')
        for c, w in zip(cols, (125, 90, 70, 50, 130, 220, 330, 60)):
            self.tf.heading(c, text=c.capitalize())
            self.tf.column(c, width=w)
        self.tf.pack(fill='both', expand=True, padx=6, pady=4)
        self.after(500, self.load_fb)

    def load_fb(self):
        try:
            data = rows("SELECT FeedbackID, CONVERT(varchar(16),At,120), ISNULL(Username,''), ISNULL(App,''), Kind, ISNULL(Page,''), ISNULL(Target,''), REPLACE(REPLACE(Text,CHAR(13),' '),CHAR(10),' '), Status FROM sitemon.Feedback ORDER BY FeedbackID DESC")
        except Exception as e:
            messagebox.showerror('Reports', str(e)[:300], parent=self)
            return
        self.tf.delete(*self.tf.get_children())
        for r in data:
            r = (r + [''] * 9)[:9]
            self.tf.insert('', 'end', iid=r[0], values=tuple(nz(x) for x in r[1:]))

    def set_fb(self, st):
        for i in self.tf.selection():
            rows(f"EXEC sitemon.usp_FeedbackSet {int(i)}, '{st}', NULL, {SA.lit(SA.USER['name'])}")
        self.load_fb()


def open_admin(app):
    if SA.USER.get('role') != 'Admin':
        messagebox.showinfo('Administrators only', 'Only an administrator can open this.', parent=app)
        return
    SA.log('action', 'Account', 'opened Users & access log')
    AdminWindow(app)
