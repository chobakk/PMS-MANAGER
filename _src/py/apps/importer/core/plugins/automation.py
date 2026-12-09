"""Automation (2026-11-24): things the app does by itself while it is open.  Data: ppc\\automation_data.py

  1   morning check   08:00 (and at start-up if not done today): refresh the Insights numbers + brief(), red/amber
                      alerts as an in-app toast and a Windows balloon.  Never imports a file.
  2   page "🆕 What changed": activities that moved (last vs previous daily PMS), new files, MOM actions closed, new loads
  3   weekly summary  Thursday (or the first day after it the app is open), once a week: report_html + report_xlsx into
                      reports\\weekly\\ ; More > Make the weekly summary now
  11  weekly backup   every 7 days (insights.backup(), only on the PC that runs the SQL Server); More > turn it on / off
  15  import done     sound + Windows balloon after every import run
  33  history         meta.ActionLog (When, ByUser, Action, Detail); page "📜 History"
  34  update          start-up and every 2 h: a newer release in the database (app_update, read-only 'status')
                      -> toast; More > Check for a newer version (offers to restart; the start hook takes it)
Settings keys (loads\\settings.json): auto_morning_last, auto_weekly_last, auto_backup_last, auto_backup_off, auto_seen_last.
"""
import datetime as dt
import os
import sys
import tkinter as tk
from tkinter import ttk

APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if APP_DIR not in sys.path:
    sys.path.insert(0, APP_DIR)

import app_tools as T  # noqa: E402
import extras as X  # noqa: E402
from docs_ui import Panel, make_tree, fill, tile, open_file, TEAL, ORANGE, RED, GREEN  # noqa: E402
from ppc import db  # noqa: E402
from ppc import insights as I  # noqa: E402
from ppc import automation_data as A  # noqa: E402

AMBER = '#c98a00'
WEEKLY_DIR = os.path.join(APP_DIR, 'reports', 'weekly')
MORNING_HOUR = 8
STATE = {'busy': set(), 'ticking': False}


# ------------------------------------------------------------------ helpers
def setting(app, key, default=None):
    return (getattr(app, 'settings', None) or {}).get(key, default)


def remember(app, key, value):
    """keep a key in loads\\settings.json (store_settings only keeps keys that are already in the file)"""
    try:
        app.settings[key] = value
    except Exception:
        pass
    try:
        s = T.load_settings()
        s[key] = value
        T.save_settings(s)
    except Exception:
        pass


def ui(app, fn, *a):
    """run fn(*a) in the window thread (safe from a background thread)"""
    try:
        app.q.put(('call', fn, a))
    except Exception:
        try:
            app.after(0, lambda: fn(*a))
        except Exception:
            pass


def run_bg(app, key, fn, done):
    """one job of each kind at a time"""
    if key in STATE['busy']:
        return False
    STATE['busy'].add(key)

    def fin(r):
        STATE['busy'].discard(key)
        done(r)
    X.bg(app, fn, fin)
    return True


def local_server():
    srv = (db.SERVER or '').lower()
    host = os.environ.get('COMPUTERNAME', '').lower()
    return srv.startswith(('.', '(local)', 'localhost', '127.0.0.1')) or (host and srv.split('\\')[0] == host)


def importing(app):
    return bool(getattr(app, 'running', False))


# ------------------------------------------------------------------ 1  morning check
def morning(app, manual=False):
    def work():
        I.refresh_cache(log=lambda m: None)
        return I.brief()

    def done(b):
        if isinstance(b, Exception):
            A.log_action('Morning check', f'failed: {type(b).__name__}: {str(b)[:300]}')
            if manual:
                X.toast(app, f'Morning check failed: {str(b)[:200]}', RED)
            return
        remember(app, 'auto_morning_last', dt.date.today().isoformat())
        al = [(lv, t) for lv, t in b.get('alerts', []) if lv in ('red', 'amber')]
        reds = sum(1 for lv, t in al if lv == 'red')
        A.log_action('Morning check', f"data date {b.get('day')}; {reds} red, {len(al) - reds} amber" + ''.join(f'\n{lv}: {t}' for lv, t in al))
        if not al:
            X.toast(app, 'Morning check: nothing needs attention', GREEN)
            return
        text = '\n'.join(('● ' if lv == 'red' else '○ ') + t for lv, t in al[:6]) + (f'\n... and {len(al) - 6} more' if len(al) > 6 else '')
        X.toast(app, f'Morning check - {reds} red, {len(al) - reds} amber\n' + text, RED if reds else AMBER, 15000)
        A.notify(f'PPC morning check: {reds} red, {len(al) - reds} amber', '\n'.join(t for lv, t in al[:4]), 'error' if reds else 'warning')
    if manual:
        X.toast(app, 'Morning check: refreshing the numbers ...', ms=2500)
    run_bg(app, 'morning', work, done)


# ------------------------------------------------------------------ 3  weekly summary
def week_key(d=None):
    y, w, _ = (d or dt.date.today()).isocalendar()
    return f'{y}-W{w:02d}'


def weekly(app, manual=False):
    day = dt.date.today()

    def work():
        os.makedirs(WEEKLY_DIR, exist_ok=True)
        base = os.path.join(WEEKLY_DIR, f'PPC weekly {day.isoformat()}')
        h = I.report_html(base + '.html')
        x = None
        try:
            x = I.report_xlsx(base + '.xlsx')
        except Exception as e:
            x = e
        return h, x

    def done(r):
        if isinstance(r, Exception):
            A.log_action('Weekly summary', f'failed: {type(r).__name__}: {str(r)[:300]}')
            X.toast(app, f'Weekly summary failed: {str(r)[:200]}', RED)
            return
        h, x = r
        remember(app, 'auto_weekly_last', week_key(day))
        note = '' if not isinstance(x, Exception) else f' (Excel failed: {str(x)[:120]})'
        A.log_action('Weekly summary', f'{h}' + ('' if isinstance(x, Exception) else f'\n{x}') + note)
        X.toast(app, f'Weekly summary ready in reports\\weekly\\{note}\n{os.path.basename(h)}  (click the menu More > Open the weekly folder)', GREEN, 9000)
        A.notify('PPC weekly summary ready', os.path.basename(h) + note)
        if manual:
            try:
                os.startfile(h)
            except OSError:
                pass
    X.toast(app, 'Making the weekly summary ...', ms=2500)
    run_bg(app, 'weekly', work, done)


def open_weekly(app):
    os.makedirs(WEEKLY_DIR, exist_ok=True)
    os.startfile(WEEKLY_DIR)


# ------------------------------------------------------------------ 11  weekly backup
def backup(app, manual=False):
    def done(r):
        if isinstance(r, Exception):
            A.log_action('Backup', f'failed: {type(r).__name__}: {str(r)[:300]}')
            X.toast(app, f'Weekly backup failed: {str(r)[:200]}', RED, 8000)
            return
        remember(app, 'auto_backup_last', dt.date.today().isoformat())
        A.log_action('Backup', f'{db.DATABASE} -> {r}')
        X.toast(app, f'Weekly backup done:\n{r}', GREEN, 7000)
    X.toast(app, f'Weekly backup of {db.DATABASE} started ...', ms=3000)
    run_bg(app, 'backup', I.backup, done)


def toggle_backup(app):
    off = not setting(app, 'auto_backup_off', False)
    remember(app, 'auto_backup_off', off)
    A.log_action('Setting', f'weekly automatic backup {"off" if off else "on"}')
    X.toast(app, f'Weekly automatic backup is now {"OFF" if off else "ON"}', ORANGE if off else GREEN)


def backup_due(app):
    if setting(app, 'auto_backup_off', False) or not local_server():
        return False
    last = setting(app, 'auto_backup_last')
    try:
        return (dt.date.today() - dt.date.fromisoformat(last)).days >= 7
    except (TypeError, ValueError):
        return True


# ------------------------------------------------------------------ the clock (once a minute while the app is open)
def tick(app):
    try:
        now = dt.datetime.now()
        today = now.date().isoformat()
        if not importing(app):
            if setting(app, 'auto_morning_last') != today and (now.hour >= MORNING_HOUR or STATE.get('first')):
                morning(app)
            elif now.weekday() >= 3 and setting(app, 'auto_weekly_last') != week_key() and 'morning' not in STATE['busy']:
                weekly(app)
            elif backup_due(app) and not STATE['busy']:
                backup(app)
        if now - STATE.get('release_at', now) >= RELEASE_EVERY:
            release_check(app)
        STATE['first'] = False
    finally:
        try:
            app.after(60000, lambda: tick(app))
        except Exception:
            pass


# ------------------------------------------------------------------ 15 + 33  after an import run (background thread)
def after_import(app, jobs, ok, bad, log):
    names = []
    for j in jobs or []:
        names.append(str(getattr(j, 'name', None) or j))
    detail = f'{len(jobs or [])} job(s): {ok} ok, {bad} failed\n' + '\n'.join(names[:60])
    A.log_action('Import', detail)
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_ICONHAND if bad else winsound.MB_OK)
    except Exception:
        pass
    A.notify('PPC import finished', f'{ok} ok, {bad} failed' + (f' - {names[0]}' if len(names) == 1 else f' ({len(names)} files)'),
             'warning' if bad else 'info')
    ui(app, X.toast, app, f'Import finished: {ok} ok, {bad} failed', RED if bad else GREEN)


# ------------------------------------------------------------------ 34  newer release (app_update / source in the database)
RELEASE_EVERY = dt.timedelta(hours=2)


def release_check(app, manual=False):
    """the app's start hook already takes a newer release; this tells when one was stored while the app is open"""
    STATE['release_at'] = dt.datetime.now()

    def done(r):
        if isinstance(r, Exception):
            if manual:
                X.toast(app, f'Release check failed: {str(r)[:200]}', RED)
            return
        if not r.get('enabled'):
            if manual:
                X.toast(app, r.get('line', 'release check not available'), ORANGE)
            return
        if r['newer']:
            if STATE.get('release_told') != r['newest'] or manual:
                STATE['release_told'] = r['newest']
                by = f" by {r['by']}" if r.get('by') else ''
                X.toast(app, f"A newer version is available: release {r['newest']}{by}\n(this app is release {r['base']}) - "
                             'restart the app to get it (More > Check for a newer version)', ORANGE, 12000)
                A.log_action('Update', f"newer release {r['newest']} available (running {r['base']})")
            if manual:
                from tkinter import messagebox
                if not importing(app) and messagebox.askyesno('Newer version', f"Release {r['newest']} is in the database (this app is "
                                                              f"release {r['base']}).\nRestart the app now to get it?", parent=app):
                    restart(app)
        elif manual:
            X.toast(app, f"This app is the newest release ({r.get('base')})", GREEN)
    X.bg(app, A.release_status, done)


def restart(app):
    """start the app again: its start hook (app_update.before_start) takes the newer release"""
    import subprocess
    exe = sys.executable
    if exe.lower().endswith('python.exe') and os.path.exists(exe[:-10] + 'pythonw.exe'):
        exe = exe[:-10] + 'pythonw.exe'
    env = {k: v for k, v in os.environ.items() if k not in ('PPC_SYNCED', 'PPC_SYNC_RESULT')}
    A.log_action('Update', 'app restarted to take the newer release')
    subprocess.Popen([exe, os.path.join(APP_DIR, 'importer_app.pyw')], cwd=APP_DIR, env=env, creationflags=A.NOWIN)
    app.destroy()


def startup(app):
    STATE['first'] = True
    release_check(app)
    tick(app)


# ------------------------------------------------------------------ 2  page "What changed"
SINCE = ['last 24 hours', 'since I last looked', 'last 3 days', 'last 7 days']


class ChangedPanel(Panel):
    def __init__(self, parent):
        super().__init__(parent, 'What changed')
        self.header('🆕 What changed', 'since the previous daily PMS - double-click a file to open it')
        bar = tk.Frame(self, bg=self.BG)
        bar.pack(fill='x', padx=12)
        tk.Label(bar, text='Files, loads, MOM actions:', bg=self.BG, fg=self.FG).pack(side='left')
        self.v_since = tk.StringVar(value=SINCE[0])
        cb = ttk.Combobox(bar, textvariable=self.v_since, values=SINCE, state='readonly', width=20)
        cb.pack(side='left', padx=6)
        cb.bind('<<ComboboxSelected>>', lambda e: self.load())
        self.v_leaf = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text='only lowest-level activities', variable=self.v_leaf, command=self.load).pack(side='left', padx=10)
        ttk.Button(bar, text='↻', width=3, command=self.load).pack(side='right')
        self.prev_seen = setting(self.app, 'auto_seen_last')
        self.tiles = tk.Frame(self, bg=self.BG)
        self.tiles.pack(fill='x', padx=8, pady=6)
        self.k = {n: tile(self.tiles, t, c, self.dark) for n, t, c in (('day', 'Daily PMS', TEAL), ('act', 'Activities moved', ORANGE),
                                                                        ('files', 'New files', '#2f8f5b'), ('mom', 'MOM actions closed', '#7a5cc4'),
                                                                        ('loads', 'New loads', RED))}
        nb = ttk.Notebook(self)
        nb.pack(fill='both', expand=True, padx=12, pady=(0, 8))
        self.nb = nb
        self.t = {}
        for key, lab, cols, w in (
                ('acts', 'Activities', ['Activity ID', 'Activity', 'Unit', 'LVL', 'Before', 'Now', 'Change', 'Weighted change'],
                 {'Activity ID': 170, 'Activity': 300, 'Unit': 50, 'LVL': 40, '_stretch': ('Activity',)}),
                ('files', 'New files', ['Indexed', 'Library', 'Category', 'Party', 'File'], {'Indexed': 120, 'Library': 120, 'Category': 120, 'File': 380, '_stretch': ('File',)}),
                ('mom', 'MOM actions', ['Changed', 'Status', 'By', 'Item', 'Description', 'Responsible', 'Minutes'],
                 {'Changed': 120, 'Status': 70, 'Item': 40, 'Description': 420, '_stretch': ('Description',)}),
                ('loads', 'Loads', ['Loaded', 'Type', 'Data date', 'File', 'By', 'Snapshot'], {'Loaded': 120, 'File': 320, '_stretch': ('File',)})):
            fr = ttk.Frame(nb)
            nb.add(fr, text=lab)
            f, t = make_tree(fr, cols, w, 14)
            f.pack(fill='both', expand=True)
            self.t[key] = t
        self.paths = {}
        self.t['files'].bind('<Double-1>', lambda e: [open_file(self.paths[i]) for i in self.t['files'].selection() if self.paths.get(i)])
        self.after(100, self.load)

    def since(self):
        v, now = self.v_since.get(), dt.datetime.now()
        if v == 'since I last looked':
            try:
                return dt.datetime.fromisoformat(self.prev_seen)
            except (TypeError, ValueError):
                return now - dt.timedelta(days=1)
        return now - dt.timedelta(days={'last 3 days': 3, 'last 7 days': 7}.get(v, 1))

    def load(self):
        since = self.since()
        self.v_sub.set(f'files / loads / MOM actions since {since:%Y-%m-%d %H:%M} ... loading')
        X.bg(self, lambda: A.what_changed(since, leaves_only=self.v_leaf.get()), lambda r: self.done(r, since))

    def done(self, w, since):
        if isinstance(w, Exception):
            self.v_sub.set(f'{type(w).__name__}: {str(w)[:200]}')
            return
        remember(self.app, 'auto_seen_last', dt.datetime.now().replace(microsecond=0).isoformat())
        sn = w['snap']
        self.v_sub.set(f"activities: {sn[0][1]} → {sn[-1][1]}  ·  files / loads / MOM actions since {since:%Y-%m-%d %H:%M}" if len(sn) == 2
                       else f'files / loads / MOM actions since {since:%Y-%m-%d %H:%M}')
        self.k['day'](X.jal(sn[-1][1]) if sn else '-', f'previous {sn[0][1]}' if len(sn) == 2 else '')
        tot = sum(a[5] or 0 for a in w['acts'])
        self.k['act'](str(len(w['acts'])) + ('+' if len(w['acts']) >= 200 else ''), f'weighted {tot:+.4%} (top {len(w["acts"])})')
        nf = sum(w['file_count'].values())
        self.k['files'](f'{nf:,}', ', '.join(f'{c} {n:,}' for (lib, c), n in sorted(w['file_count'].items(), key=lambda x: -x[1])[:3]))
        self.k['mom'](str(len(w['closed'])), f"{len(w['actions'])} status change(s)")
        self.k['loads'](str(len(w['loads'])), ', '.join(sorted({l[1] for l in w['loads']}))[:60])
        pc = lambda v: '' if v is None else f'{v:.2%}'
        fill(self.t['acts'], [[a[0], a[1], a[2], a[6], pc(a[3]), pc(a[4]), pc((a[4] or 0) - (a[3] or 0)), f'{a[5]:+.6%}' if a[5] is not None else '']
                              for a in w['acts']])
        t = self.t['files']
        t.delete(*t.get_children())
        self.paths = {}
        for r in w['files']:
            iid = t.insert('', 'end', values=(r[0], r[5], r[1], r[2], r[3]))
            self.paths[iid] = r[4]
        fill(self.t['mom'], [[a[0], a[1], a[2], a[3], a[4], a[5], a[6]] for a in w['actions']])
        fill(self.t['loads'], w['loads'])
        for i, (key, lab) in enumerate((('acts', 'Activities'), ('files', 'New files'), ('mom', 'MOM actions'), ('loads', 'Loads'))):
            n = {'acts': len(w['acts']), 'files': nf, 'mom': len(w['actions']), 'loads': len(w['loads'])}[key]
            self.nb.tab(i, text=f'{lab} ({n:,})' + (' - newest 800 shown' if key == 'files' and nf > len(w['files']) else ''))


# ------------------------------------------------------------------ 33  page "History"
class HistoryPanel(Panel):
    def __init__(self, parent):
        super().__init__(parent, 'History')
        self.header('📜 History', 'what the app did: imports, morning checks, weekly summaries, backups (meta.ActionLog)')
        bar = tk.Frame(self, bg=self.BG)
        bar.pack(fill='x', padx=12)
        tk.Label(bar, text='Find:', bg=self.BG, fg=self.FG).pack(side='left')
        self.v_text = tk.StringVar()
        e = ttk.Entry(bar, textvariable=self.v_text, width=30)
        e.pack(side='left', padx=6)
        e.bind('<Return>', lambda ev: self.load())
        tk.Label(bar, text='Action:', bg=self.BG, fg=self.FG).pack(side='left', padx=(10, 0))
        self.v_act = tk.StringVar(value='(all)')
        self.cb = ttk.Combobox(bar, textvariable=self.v_act, values=['(all)'], state='readonly', width=18)
        self.cb.pack(side='left', padx=6)
        self.cb.bind('<<ComboboxSelected>>', lambda ev: self.load())
        tk.Label(bar, text='Days:', bg=self.BG, fg=self.FG).pack(side='left', padx=(10, 0))
        self.v_days = tk.StringVar(value='90')
        d = ttk.Combobox(bar, textvariable=self.v_days, values=['7', '30', '90', '365', 'all'], state='readonly', width=6)
        d.pack(side='left', padx=6)
        d.bind('<<ComboboxSelected>>', lambda ev: self.load())
        ttk.Button(bar, text='Filter', command=self.load).pack(side='left', padx=4)
        ttk.Button(bar, text='↻', width=3, command=self.load).pack(side='right')
        pw = tk.Frame(self, bg=self.BG)
        pw.pack(fill='both', expand=True, padx=12, pady=6)
        f, self.tr = make_tree(pw, ['When', 'By', 'Action', 'Detail'], {'When': 140, 'By': 170, 'Action': 120, 'Detail': 520, '_stretch': ('Detail',)}, 16)
        f.pack(fill='both', expand=True)
        self.txt = self.textbox(pw, height=6)
        self.txt.pack(fill='x', pady=(6, 0))
        self.tr.bind('<<TreeviewSelect>>', lambda e: self.show())
        self.full = {}
        self.after(100, self.load)

    def load(self):
        a = self.v_act.get()
        days = 0 if self.v_days.get() == 'all' else int(self.v_days.get())
        self.v_sub.set('loading ...')
        X.bg(self, lambda: A.history(self.v_text.get().strip(), '' if a == '(all)' else a, days), self.done)

    def done(self, r):
        if isinstance(r, Exception):
            self.v_sub.set(f'{type(r).__name__}: {str(r)[:200]}')
            return
        recs, acts = r
        self.cb.configure(values=['(all)'] + acts)
        self.tr.delete(*self.tr.get_children())
        self.full = {}
        for x in recs:
            iid = self.tr.insert('', 'end', values=(x[0], x[1], x[2], x[3][:300]))
            self.full[iid] = x
        self.v_sub.set(f'{len(recs):,} entr{"y" if len(recs) == 1 else "ies"}  ·  meta.ActionLog in {A.MAIN}')

    def show(self):
        self.txt.delete('1.0', 'end')
        for i in self.tr.selection()[:1]:
            x = self.full.get(i)
            if x:
                self.txt.insert('end', f'{x[0]}  ·  {x[1]}  ·  {x[2]}\n', 'meta')
                self.txt.insert('end', x[3])


# ------------------------------------------------------------------ install
def install(api):
    api.add_page(' 🆕 What changed ', ChangedPanel)
    api.add_page(' 📜 History ', HistoryPanel)
    api.add_menu('Morning check now', lambda app: morning(app, manual=True))
    api.add_menu('Make the weekly summary now', lambda app: weekly(app, manual=True))
    api.add_menu('Open the weekly summary folder', open_weekly)
    api.add_menu('Weekly automatic backup: turn on / off', toggle_backup)
    api.add_menu('Check for a newer version', lambda app: release_check(app, manual=True))
    api.on_startup(startup)
    api.after_import(after_import)
