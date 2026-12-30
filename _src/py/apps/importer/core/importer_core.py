"""
PMS MANAGER Importer - desktop app that puts the Excel files into PPC_Soleh (no internet and no Claude needed).

Start: double-click "PMS MANAGER Importer" on the desktop, or run main.py from the source folder.

Known files (daily PMS, weekly EHD/FRJ/SOI DBs, Mobilization, AC - Monthly cost, P6 .xer) go through load.py,
exactly as the command line does.  Any other Excel file goes through generic_import.py into schema imp.
Only one load runs at a time: the app uses the same lock file as the scheduled daily load.

2026-11-10 additions: "Add this week's new files", "What is missing", Preview, Undo a load, quick check after every
load, clearer error messages, lock owner + clear a left-over lock, Automatic load tab (status, run now, log, problem
notices), drag and drop, remembered settings, database search, export any table to Excel, Persian dates.
Helpers are in app_tools.py.
"""
import datetime as dt, json, os, queue, re, shutil, subprocess, sys, threading, time, traceback
import tkinter as tk
from tkinter import ttk, filedialog, messagebox

# The window runs without a console (pythonw / the exe). Every helper it starts (sqlcmd, bcp, ppcsql, tasklist,
# schtasks, netsh, powershell, the loaders) would then flash its own black window: start them all hidden.
if os.name == 'nt':
    _popen_init = subprocess.Popen.__init__

    def _hidden_popen(self, *a, **k):
        if not k.get('creationflags'):
            k['creationflags'] = 0x08000000          # CREATE_NO_WINDOW
        _popen_init(self, *a, **k)
    subprocess.Popen.__init__ = _hidden_popen

# errors of a window without a console go to loads\app_error.log (else they vanish and the app "just does not open")
_ERRLOG = os.path.join(os.environ.get('PPC_DATA') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'loads'), 'app_error.log')
if sys.stderr is None or 'pythonw' in os.path.basename(sys.executable).lower():
    try:
        os.makedirs(os.path.dirname(_ERRLOG), exist_ok=True)
        sys.stderr = open(_ERRLOG, 'a', encoding='utf-8', buffering=1)
        sys.stderr.write(f'\n--- start {dt.datetime.now():%Y-%m-%d %H:%M:%S} ---\n')
    except OSError:
        pass

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
# self-update (added 2026-11-21): before the rest of the app is loaded, take the newest release from the database and
# store this folder's own changes there (app_update.py, tools\appsource.ps1).
if __name__ == '__main__':
    try:
        import app_update
        app_update.before_start()          # writes a newer release into this folder, then restarts the app
    except Exception as _e:
        print('self-update skipped:', _e)
# Phase 1 / Phase 2 (added 2026-11-12): the phase saved in the settings picks the database BEFORE ppc.db is imported
# (Phase 2-2 = PPC_Soleh, the default; Phase 1 = PPC_Soleh_P1, see ppc\phase.py). Changing it restarts the app.
if 'PPC_PHASE' not in os.environ:
    try:
        _s = json.load(open(os.path.join(HERE, 'loads', 'importer_settings.json'), encoding='utf-8'))
        if str(_s.get('phase', '2')) == '2':
            os.environ['PPC_PHASE'] = str(_s.get('phase', '2'))
    except Exception:
        pass
from ppc import db, parsers, phase, folders, recognize  # noqa: E402
if phase.IS_P1:
    # Phase 1 file types (same rules as load.py.detect): the daily CSM Report + P6; everything else = Other (imp)
    from ppc import parsers_p1  # noqa: E402
    _p2_date = parsers.date_from_name
    parsers.detect = lambda n: 'DailyPMS' if parsers_p1.is_daily(n) else ('P6' if n.lower().endswith('.xer') else None)
    parsers.date_from_name = lambda n: parsers_p1.date_from_name(n) or _p2_date(n)
import generic_import  # noqa: E402
import app_tools as T  # noqa: E402

LOCK = os.path.join(HERE, 'loads', 'daily_load.lock')
ASSETS = os.path.join(HERE, 'assets')          # app logo: app.ico, icon_*.png, logo_header.png, logo_about.png
VERSION = '2026-11-11'
# temp files: tmp in the per-PC data folder (PPC_DATA)
TMPDIR = os.path.join(os.environ.get('PPC_DATA') or os.path.join(HERE, 'loads'), 'tmp')      # universal build: per-PC data folder
PY = sys.executable.replace('pythonw.exe', 'python.exe')
NOWIN = 0x08000000 if os.name == 'nt' else 0
EXCEL = ('.xlsx', '.xlsm')
# everything the app accepts: Excel (old formats via installed Office), CSV, PowerPoint, Word, P6
ALL_EXT = ('.xlsx', '.xlsm', '.xlsb', '.xls', '.csv', '.pptx', '.ppt', '.docx', '.doc', '.xer', '.pdf')
LIB_EXT = ('.pdf',)       # files that only go to the document library (doc.Files), not into a table
DOC_EXT = ('.pptx', '.ppt', '.docx', '.doc')
TYPE_LABEL = {'DailyPMS': 'Daily PMS', 'WeeklyEHD': 'Weekly EHD DB', 'WeeklyFRJ': 'Weekly FRJ DB',
              'WeeklySOI': 'Weekly SOI DB', 'Mobilization': 'Mobilization', 'Cost': 'Cost (AC - Monthly)', 'P6': 'P6 XER'}
TEAL, ORANGE, GREEN, RED, AMBER = '#1f6f8b', '#e8542b', '#22a559', '#e5484d', '#e09f00'
PHASE_CHOICES = {k: f"{v['label']}  ->  {v['database']}" for k, v in phase.PHASES.items()}
PHASE_COLOR = {'2': TEAL, '1': '#6a3d9a'}      # Phase 1 purple, so it is never mistaken for Phase 2-2
STATUS_ICON = {'waiting': '• waiting', 'running ...': '▶ running ...', 'loaded': '✔ loaded',
               'checked': '✔ checked', 'skipped (already loaded)': '↷ already loaded',
               'not run (stopped)': '■ not run (stopped)', 'FAILED - see messages': '✖ FAILED - see messages'}


# Persian interface (View > فارسی): English text -> Persian; anything not listed stays English
FA = {
    'Home': 'خانه', 'Export': 'خروجی', 'Templates in the database': 'قالب‌ها در پایگاه داده', 'Progress': 'پیشرفت', 'Analysis': 'تحلیل', 'Look-ahead': 'پیش‌بینی کار', 'Compare two days': 'مقایسه دو روز',
    'Data quality': 'کیفیت داده', 'History': 'سابقه', 'Import files': 'ورود فایل‌ها', 'Automatic load': 'بارگذاری خودکار',
    'What is in the database': 'محتوای پایگاه داده', 'File': 'فایل', 'Tools': 'ابزارها', 'View': 'نما', 'Help': 'راهنما',
    "Add this week's new files": 'افزودن فایل‌های جدید این هفته', 'Add files ...': 'افزودن فایل ...', 'Add folder ...': 'افزودن پوشه ...',
    'Open load log': 'گزارش بارگذاری', 'Open the PPC-SQL folder': 'باز کردن پوشه برنامه', 'Exit': 'خروج',
    'What is missing ...': 'چه فایل‌هایی جا مانده ...', 'Undo a load ...': 'برگرداندن یک بارگذاری ...', 'Delete data ...': 'حذف داده‌ها ...', 'Quick check': 'بررسی سریع',
    'Export a table to Excel ...': 'خروجی جدول به اکسل ...', 'Refresh Power BI': 'به‌روزرسانی Power BI',
    "Copy today's summary ...": 'کپی خلاصه امروز ...', "Copy today's summary": 'کپی خلاصه امروز',
    'Back up the database ...': 'پشتیبان‌گیری از پایگاه داده ...', 'Light': 'روشن', 'Dark': 'تیره',
    'How it works (README)': 'راهنمای کار (README)', 'About PMS MANAGER Importer ...': 'درباره برنامه ...',
    'Database connection ...': 'اتصال به پایگاه داده ...',
    'Remove selected': 'حذف از فهرست', 'Clear list': 'پاک کردن فهرست', 'Preview ...': 'پیش‌نمایش ...',
    'Settings for "Other" file ...': 'تنظیمات فایل «سایر» ...', 'Import into database': 'ورود به پایگاه داده',
    'Stop after this file': 'توقف بعد از این فایل', 'Refresh': 'تازه‌سازی', "Load this week's new files": 'بارگذاری فایل‌های جدید این هفته',
    'Search / Export': 'جستجو / خروجی', 'Run the automatic load now': 'اجرای بارگذاری خودکار همین حالا',
    'Clear a left-over lock ...': 'پاک کردن قفل جامانده ...', 'Quick check now': 'بررسی سریع همین حالا', 'Save': 'ذخیره',
    'Test Windows notice': 'آزمایش اعلان ویندوز', 'Send test mail': 'ارسال ایمیل آزمایشی', 'Search': 'جستجو',
    'Export a table to Excel ...': 'خروجی جدول به اکسل ...', 'Export by date (your formats, from the database) ...': 'خروجی فایل‌ها برای یک تاریخ ...', 'Export by date ...': 'خروجی برای یک تاریخ ...', 'Copy all': 'کپی همه', 'Clear': 'پاک کردن', 'Save ...': 'ذخیره ...',
    'Whole project': 'کل پروژه', 'Last 12 months': '۱۲ ماه اخیر', 'Last 6 months': '۶ ماه اخیر',
    'Project S-curve': 'منحنی S پروژه', 'Manpower - last 30 days': 'نیروی انسانی - ۳۰ روز اخیر',
    'Contractors - weekly SPI': 'پیمانکاران - SPI هفتگی', 'Options (remembered)': 'گزینه‌ها', 'Messages': 'پیام‌ها',
    'Show:': 'نمایش:', 'All': 'همه', 'Problems + warnings': 'خطا و هشدار', 'Problems only': 'فقط خطا',
    'Database': 'پایگاه داده', 'Daily PMS': 'PMS روزانه', 'Weekly DBs + 6 Month Plan': 'هفتگی پیمانکاران + برنامه ۶ ماهه',
    'Waiting on Z:': 'در انتظار روی Z:', 'Last quick check': 'آخرین بررسی سریع', 'What do you want to do?': 'چه کاری انجام دهیم؟',
    'Check only (read the files, write nothing)': 'فقط بررسی (خواندن فایل، بدون نوشتن)',
    'Skip files already in the database (same name)': 'رد کردن فایل‌های موجود در پایگاه داده (همان نام)',
    'Folders: include sub-folders': 'پوشه‌ها: همراه زیرپوشه‌ها',
    'Folders: also add other files (any Excel, CSV, PowerPoint, Word)': 'پوشه‌ها: افزودن سایر فایل‌ها (اکسل، CSV، پاورپوینت، ورد)',
    'Folders: also open CONTRACTORS folders (normally skipped)': 'پوشه‌ها: باز کردن پوشه‌های CONTRACTORS (معمولاً رد می‌شود)',
    'Quick check after the load (compare with the file before)': 'بررسی سریع پس از بارگذاری (مقایسه با فایل قبلی)',
    'File ': 'فایل', 'Type -> where it goes': 'نوع ← مقصد', 'Status': 'وضعیت', 'Folder': 'پوشه',
    'Connected': 'متصل', 'Not connected': 'قطع', 'OK': 'درست', 'Problem': 'مشکل', 'All OK': 'همه درست', 'Unknown': 'نامشخص',
}


class ToolTip:
    """small yellow help text when the mouse rests on a widget"""
    def __init__(self, w, text):
        self.w, self.text, self.tip, self.job = w, text, None, None
        w.bind('<Enter>', lambda e: self._sched(), add='+')
        w.bind('<Leave>', lambda e: self._hide(), add='+')
        w.bind('<ButtonPress>', lambda e: self._hide(), add='+')

    def _sched(self):
        self._hide()
        self.job = self.w.after(550, self._show)

    def _show(self):
        x, y = self.w.winfo_rootx() + 12, self.w.winfo_rooty() + self.w.winfo_height() + 4
        self.tip = tk.Toplevel(self.w)
        self.tip.wm_overrideredirect(True)
        self.tip.geometry(f'+{x}+{y}')
        tk.Label(self.tip, text=self.text, bg='#ffffe1', relief='solid', bd=1, font=('Segoe UI', 9),
                 justify='left', wraplength=380, padx=6, pady=3).pack()

    def _hide(self):
        if self.job:
            self.w.after_cancel(self.job)
            self.job = None
        if self.tip:
            self.tip.destroy()
            self.tip = None


def tip(w, text):
    ToolTip(w, text)
    return w


def _shade(color, k):
    c = color.lstrip('#')
    r, g, b = (int(c[i:i + 2], 16) for i in (0, 2, 4))
    return '#%02x%02x%02x' % tuple(max(0, min(255, int(v * k))) for v in (r, g, b))


def pill(parent, text, cmd, color=None):
    """a flat coloured button that lights up under the mouse (Home page)"""
    color = color or TEAL
    b = tk.Label(parent, text=text, bg=color, fg='white', font=('Segoe UI', 10, 'bold'), padx=16, pady=8, cursor='hand2')
    b.bind('<Enter>', lambda e: b.configure(bg=_shade(color, 1.18)))
    b.bind('<Leave>', lambda e: b.configure(bg=color))
    b.bind('<ButtonPress-1>', lambda e: b.configure(bg=_shade(color, 0.85)))
    b.bind('<ButtonRelease-1>', lambda e: (b.configure(bg=_shade(color, 1.18)), cmd()))
    return b


def home_library():
    """numbers for the Home tiles: documents, invoices, contractors' newest report"""
    from ppc import docindex as DI
    out = {}
    q = lambda sql, d=DI.MAIN_DB: db.query(sql, database=d)
    try:                                   # one round trip (each query costs ~2 s of start-up)
        r = q(f"""SELECT (SELECT COUNT(*) FROM doc.Files WHERE Missing = 0),
  (SELECT COUNT(*) FROM doc.Files WHERE Missing = 0 AND Category = 'MOM'),
  (SELECT COUNT(*) FROM doc.Files WHERE Missing = 0 AND Category = 'Letter'),
  (SELECT CONVERT(varchar(10), MAX(DocDate), 23) FROM doc.Files WHERE Missing = 0 AND Category IN ('MOM', 'Letter') AND DocDate <= GETDATE()),
  (SELECT COUNT(*) FROM doc.MomAction m LEFT JOIN doc.ActionStatus s ON s.FileID = m.FileID AND s.TableNo = m.TableNo AND s.RowNo = m.RowNo
     WHERE ISNULL(s.Status, CASE WHEN m.Kind = 'info' THEN 'info' ELSE 'open' END) = 'open'),
  (SELECT COUNT(DISTINCT InvoiceNo) FROM inv.Invoice),
  (SELECT TOP 1 FileName FROM inv.Invoice ORDER BY PeriodTo DESC, Modified DESC),
  (SELECT CONVERT(varchar(10), MAX(PeriodTo), 23) FROM inv.Invoice),
  (SELECT SUM(Lines) FROM inv.Invoice),
  (SELECT STRING_AGG(CONVERT(nvarchar(max), Party + '=' + d), '|') WITHIN GROUP (ORDER BY d DESC) FROM (SELECT Party,
     CONVERT(varchar(10), MAX(DocDate), 23) d FROM [{DI.CNT_DB}].doc.Files WHERE Missing = 0 AND Category = 'ContractorDaily'
     AND Party IS NOT NULL AND DocDate <= GETDATE() GROUP BY Party) x)""")[0]
        v = lambda x: None if x in (None, '', 'NULL') else x
        out['docs'] = (int(r[0] or 0), int(r[1] or 0), int(r[2] or 0), v(r[3]) or '', int(r[4] or 0))
        if int(r[5] or 0):
            out['inv'] = (int(r[5]), (v(r[6]) or '')[:60], v(r[7]) or '', int(float(r[8] or 0)))
        out['cnt'] = [tuple(x.split('=', 1)) for x in (v(r[9]) or '').split('|') if '=' in x]
        return out
    except Exception:
        out = {}
    if q("SELECT OBJECT_ID('doc.Files')")[0][0] not in (None, '', 'NULL'):
        r = q("SELECT COUNT(*), SUM(CASE WHEN Category = 'MOM' THEN 1 ELSE 0 END), SUM(CASE WHEN Category = 'Letter' THEN 1 ELSE 0 END), "
              "CONVERT(varchar(10), MAX(CASE WHEN Category IN ('MOM', 'Letter') AND DocDate <= GETDATE() THEN DocDate END), 23) FROM doc.Files WHERE Missing = 0")[0]
        try:
            acts = int(q("SELECT COUNT(*) FROM doc.MomAction m LEFT JOIN doc.ActionStatus s ON s.FileID = m.FileID AND s.TableNo = m.TableNo "
                         "AND s.RowNo = m.RowNo WHERE ISNULL(s.Status, CASE WHEN m.Kind = 'info' THEN 'info' ELSE 'open' END) = 'open'")[0][0])
        except Exception:
            acts = 0
        out['docs'] = (int(r[0] or 0), int(r[1] or 0), int(r[2] or 0), r[3] if r[3] not in (None, 'NULL') else '', acts)
    if q("SELECT OBJECT_ID('inv.Invoice')")[0][0] not in (None, '', 'NULL'):
        r = q("SELECT COUNT(DISTINCT InvoiceNo), (SELECT TOP 1 FileName FROM inv.Invoice ORDER BY PeriodTo DESC, Modified DESC), "
              "CONVERT(varchar(10), MAX(PeriodTo), 23), SUM(Lines) FROM inv.Invoice")[0]
        out['inv'] = (int(r[0] or 0), (r[1] or '')[:60], r[2] if r[2] not in (None, 'NULL') else '', int(float(r[3] or 0)))
    try:
        rows = q("IF OBJECT_ID('doc.Files') IS NOT NULL SELECT Party, CONVERT(varchar(10), MAX(DocDate), 23) FROM doc.Files WHERE Missing = 0 "
                 "AND Category = 'ContractorDaily' AND Party IS NOT NULL AND DocDate <= GETDATE() GROUP BY Party ORDER BY MAX(DocDate) DESC", DI.CNT_DB)
        out['cnt'] = [(a, b) for a, b in rows if b not in (None, 'NULL')]
    except Exception:
        pass
    return out


def fit_columns(tree, base):
    """share the table's width over its columns in the proportions of their first widths (nothing cut off on the right)"""
    tot = sum(base.values()) or 1

    def fit(e=None):
        avail = tree.winfo_width() - 4
        if avail > 100:
            for c, w in base.items():
                tree.column(c, width=max(40, int(w * avail / tot)))
    tree.bind('<Configure>', fit, add='+')


ODD_BG = ['#e9f1f5']      # zebra colour; apply_theme switches it for dark mode


def stripe(tree):
    """zebra rows: every second row gets the 'odd' tag (other tags are kept)"""
    for i, iid in enumerate(tree.get_children()):
        tags = [t for t in tree.item(iid, 'tags') if t != 'odd'] + (['odd'] if i % 2 else [])
        tree.item(iid, tags=tags)


def make_sortable(tree):
    """click a column heading to sort by it (again = reverse); numbers sort as numbers"""
    state = {}

    def key(v):
        s = str(v).replace(',', '').strip()
        try:
            return (0, float(s.split()[0]))
        except (ValueError, IndexError):
            return (1, s.lower())

    def sort(col):
        rev = state.get(col, False)
        rows = [(key(tree.set(i, col)), i) for i in tree.get_children('')]
        rows.sort(reverse=rev)
        for n, (_, i) in enumerate(rows):
            tree.move(i, '', n)
        state[col] = not rev
        stripe(tree)
    for c in tree['columns']:
        tree.heading(c, command=lambda c=c: sort(c))
    tree.tag_configure('odd', background=ODD_BG[0])


# plain-words help for the usual failures (shown under the red line in Messages)
HINTS = [
    ('sheet final replan not found', 'This Mobilization file has neither the "Final Replan" sheet nor the old PMS-Overall layout - is it a Mobilization file?'),
    ('not found', 'A sheet or header the loader needs is missing: an old layout, a renamed sheet, or the wrong kind of file.'),
    ('is not a zip file', 'The file is damaged or not really an Excel file (open it in Excel and save it again).'),
    ('password', 'The file is password-protected - such files are never loaded.'),
    ('permission denied', 'The file is open or locked by someone - close it in Excel and try again.'),
    ('being used by another process', 'The file is open by someone - close it in Excel and try again.'),
    ('sql server', 'The database did not answer - is the service "SQL Server (DATABASE_POWERBI)" running?'),
    ('cannot open database', 'The database did not answer - is the service "SQL Server (DATABASE_POWERBI)" running?'),
    ('bcp ', 'A value did not fit the database column; the line above names the row, column and value.'),
]


class Job:
    def __init__(self, path):
        self.path = path
        self.name = os.path.basename(path)
        self.kind = parsers.detect(self.name) or recognize.loader_kind(path)      # a renamed daily report is known by its content
        rule = {} if self.kind else generic_import.rule_for(self.name)   # saved settings (generic_rules.json)
        if self.kind:
            self.dataset = None
        elif generic_import.in_6m_folder(path):     # Consortium 6 Month Plan folder: same tables as the auto-loader
            self.dataset = generic_import.table_name(generic_import.sixm_dataset(self.name))
        else:
            ds = rule.get('dataset') or generic_import.default_dataset(self.name)
            try:      # heavy lift / remain / holds of a weekly meeting folder: same tables as weekly_6m_load.py
                import weekly_6m_load as W6
                if not rule.get('dataset') and generic_import.meeting_date(path) and W6.topic_of(path):
                    ds = W6.dataset_for(path)
            except Exception:
                pass
            self.dataset = generic_import.table_name(ds)
        # a file inside a 'Weekly Meeting yyyy.mm.dd' folder is a snapshot of that week (as the auto-loader does)
        self.file_date = None if self.kind else generic_import.meeting_date(path)
        self.sheets = None          # None = all visible sheets
        self.header_row = None
        self.status = 'waiting'
        # 2026-11-18: a contractor's own daily file goes to the contractor library (separate database PPC_Soleh_Docs),
        # a PDF to the document library; the rest of the 'Other' files keep their imp table but say what they are
        self.lib = None
        self.what = ''
        if not self.kind:
            if self.name.lower().endswith(LIB_EXT) or not self.name.lower().endswith(ALL_EXT):
                self.lib = 'main'              # never hand a PDF / picture to the table reader, even if the check below fails
            try:
                from ppc import docindex as DI
                self.what = DI.where_to(path)
                if DI.route(path) == 'cnt':
                    self.lib = 'cnt'
                elif DI.classify_main(path)['Category'] == 'Invoice' and path.lower().startswith(DI.OFFICE.lower()):
                    self.lib = 'main'          # invoices: library + inv.Invoice / inv.Line (ppc/invoices.py)
                elif self.name.lower().endswith(LIB_EXT) or not self.name.lower().endswith(ALL_EXT):
                    self.lib = 'main'          # 2026-11-24: any other file type (dwg, zip, jpg, msg ...) -> document library
            except Exception:
                pass
            if rule.get('pdf_table') and self.name.lower().endswith('.pdf'):
                try:      # 2026-12-05: a drawing status PDF with a readable table goes to the database, not the library
                    from ppc import pdftable
                    pdftable.records(path)
                    self.lib, self.what = None, 'Drawing status PDF -> Excel'
                except Exception:
                    pass  # no readable table (scan, other layout): stays a library file
            if rule and not self.name.lower().endswith(LIB_EXT):      # PMS MANAGER: a saved rule (imp.FileRule) means a table, also for files on a share
                self.lib, self.what = None, rule.get('name') or self.what

    def short_kind(self):
        if self.kind:
            return TYPE_LABEL.get(self.kind, self.kind)
        if self.lib == 'cnt':
            return 'Contractor daily'
        if generic_import.in_6m_folder(self.path):
            return '6 Month Plan'
        return (self.what or 'Other').split(' - ')[0].split(' -> ')[0]

    def type_text(self):
        if self.lib:
            return self.what if self.lib == 'cnt' else f'{self.what} -> document library'
        if self.kind:
            d = parsers.date_from_name(self.name)
            return TYPE_LABEL.get(self.kind, self.kind) + (f'  {T.both(d)}' if d else '')
        ext = os.path.splitext(self.name)[1].lower()
        if ext in DOC_EXT:
            what = 'PowerPoint' if ext.startswith('.pp') else 'Word'
            return f'{what} -> imp.DocText / DocTable / DocChart'
        extra = f' ({len(self.sheets)} sheets)' if self.sheets else ''
        conv = ' (via Excel)' if ext in ('.xls', '.xlsb') else ''
        week = f', week {T.both(self.file_date)}' if self.file_date else ''
        return f'{self.what or "Other"} -> imp.{self.dataset}{extra}{conv}{week}'

    def command(self, dry=False, skip=False, asdate=None, preview=0):
        if self.lib:
            cmd = [PY, '-I', '-X', 'utf8', '-u', os.path.join(HERE, 'doc_index.py'), '--file', self.path]
            return cmd + (['--dry-run'] if dry or preview else [])
        if self.kind:
            cmd = [PY, '-I', '-X', 'utf8', '-u', os.path.join(HERE, 'load.py'), self.path]
            if dry or preview:
                cmd.append('--dry-run')
            if skip:
                cmd.append('--skip-loaded')
            if asdate and self.kind == 'DailyPMS':
                cmd += ['--as-date', asdate]
            return cmd
        cmd = [PY, '-I', '-X', 'utf8', '-u', os.path.join(HERE, 'generic_import.py'), self.path, '--dataset', self.dataset]
        if self.sheets:
            cmd += ['--sheets', ';'.join(self.sheets)]
        if self.header_row:
            cmd += ['--header-row', str(self.header_row)]
        if self.file_date:
            cmd += ['--file-date', str(self.file_date)]
        if dry or preview:
            cmd.append('--dry-run')
        if preview:
            cmd += ['--preview', str(preview)]
        return cmd


class LibJob(Job):
    """one row of the Import list = the document library of a whole folder (MOM & letters, invoices, weekly reports,
    the contractors' files ...): only new and changed files are read; contractor files go to PPC_Soleh_Docs"""
    def __init__(self, folder, label):
        self.path = folder
        self.name = label
        self.kind = None
        self.lib = 'folder'
        self.dataset = None
        self.file_date = None
        self.sheets = None
        self.header_row = None
        self.status = 'waiting'
        self.what = label

    def short_kind(self):
        return 'Document library'

    def type_text(self):
        low = self.path.lower()
        if low.startswith('cnt:'):
            return "Contractors' daily Excels already in the library -> real tables (cnt.Progress, Manpower, Machinery, Narrative)"
        if low.startswith('ocr:'):
            return 'Text of scanned PDFs (Windows OCR, offline; first 3 pages each) -> search inside PDFs'
        if any(r and low.startswith(r.lower()) for r in (folders.get('contractor'), folders.get('scans'))):
            return "Contractors' files -> contractor library (separate database PPC_Soleh_Docs)"
        return 'Document library (new / changed files) -> MOM, letters, invoices, weekly ...; contractor files -> PPC_Soleh_Docs'

    def command(self, dry=False, skip=False, asdate=None, preview=0):
        if self.path.startswith('CNT:'):
            return [PY, '-I', '-X', 'utf8', '-u', os.path.join(HERE, 'doc_index.py'), '--cnt-tables'] + (['--again'] if self.path == 'CNT:again' else []) + (['--dry-run'] if dry or preview else [])
        if self.path.startswith('OCR:'):
            return [PY, '-I', '-X', 'utf8', '-u', os.path.join(HERE, 'doc_index.py'), '--ocr', self.path[4:]] + (['--dry-run'] if dry or preview else [])
        return [PY, '-I', '-X', 'utf8', '-u', os.path.join(HERE, 'doc_index.py'), '--folder', self.path] + (['--dry-run'] if dry or preview else [])


def doc_folders():   # (label, folder) for "Add documents"; the folders come from Importer > Folders ...
    f = folders.load()
    return [('MOM & Letters', f['mom']), ('Invoices (WPA)', f['invoices']),
            ('Weekly reports (heavy lift, remain, 6M, holds ...)', f['weekly']),
            ("Contractors' own files", f['contractor']), ("Contractors' scanned daily reports", f['scans']),
            ('Everything in the office folder (all the office documents)', f['office'])]


def p1_one_daily_per_day(paths):
    """Phase 1 only: the same day's CSM daily report is also copied into Employer / Zarei / Backup and monthly-report
    folders. Keep one file per day: our own daily folder first, then the bigger file. Other files are kept as they are."""
    def rank(f):
        low = f.lower().replace('/', '\\')
        copy = any(k in low for k in ('\\employer\\', '\\zarei\\', '\\backup\\', 'monthly report', '\\client\\'))
        try:
            size = os.path.getsize(f)
        except OSError:
            size = 0
        return (copy, -size)
    best, rest = {}, []
    for f in paths:
        d = parsers.detect(os.path.basename(f)) == 'DailyPMS' and parsers.date_from_name(os.path.basename(f))
        if not d:
            rest.append(f)
        elif d not in best or rank(f) < rank(best[d]):
            best[d] = f
    n_daily = sum(1 for f in paths if f not in rest)
    return rest + list(best.values()), n_daily - len(best)


def run_lines(cmd, on_line):
    """run a loader as a child process (no window) and hand every output line to on_line; returns the exit code"""
    env = dict(os.environ, TEMP=TMPDIR, TMP=TMPDIR)
    p = subprocess.Popen(cmd, cwd=HERE, env=env, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                         text=True, encoding='utf-8', errors='replace', creationflags=NOWIN)
    for line in p.stdout:
        on_line(line.rstrip())
    return p.wait(), p


def enable_drop(win, callback):
    """Windows drag and drop of files / folders onto the window (no extra packages: shell32 WM_DROPFILES)"""
    if os.name != 'nt':
        return False
    import ctypes
    from ctypes import wintypes
    user32, shell32 = ctypes.windll.user32, ctypes.windll.shell32
    LRESULT = ctypes.c_ssize_t
    WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)
    user32.SetWindowLongPtrW.restype = ctypes.c_void_p
    user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
    user32.CallWindowProcW.restype = LRESULT
    user32.CallWindowProcW.argtypes = [ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    shell32.DragQueryFileW.restype = wintypes.UINT
    shell32.DragQueryFileW.argtypes = [ctypes.c_void_p, wintypes.UINT, wintypes.LPWSTR, wintypes.UINT]
    shell32.DragFinish.argtypes = [ctypes.c_void_p]
    shell32.DragAcceptFiles.argtypes = [wintypes.HWND, wintypes.BOOL]
    top = win if hasattr(win, 'wm_frame') else win.winfo_toplevel()      # inside PMS MANAGER the app is a frame of the shell window
    hwnd = int(top.wm_frame(), 16)
    state = {}

    def proc(h, msg, wp, lp):
        if msg == 0x0233:      # WM_DROPFILES
            try:
                n = shell32.DragQueryFileW(wp, 0xFFFFFFFF, None, 0)
                files = []
                for i in range(n):
                    ln = shell32.DragQueryFileW(wp, i, None, 0) + 1
                    buf = ctypes.create_unicode_buffer(ln)
                    shell32.DragQueryFileW(wp, i, buf, ln)
                    files.append(buf.value)
                shell32.DragFinish(wp)
                win.after(20, lambda: callback(files))
            except Exception:
                pass
            return 0
        return user32.CallWindowProcW(state['old'], h, msg, wp, lp)

    cb = WNDPROC(proc)
    state['old'] = user32.SetWindowLongPtrW(hwnd, -4, ctypes.cast(cb, ctypes.c_void_p))
    shell32.DragAcceptFiles(hwnd, True)
    win._drop_keep = (cb, state, hwnd)      # keep the callback alive
    return True


def open_picker(parent, start, end, on_apply, range_mode=True, title='Pick dates'):
    """the date-range picker (datepicker.py, user's design); Min / Max Date and the dots = daily files in this database"""
    import datepicker
    from datepicker import DateRangePicker
    try:
        datepicker.use_theme(parent._root().settings.get('theme', 'light'))      # same colours as the app
    except Exception:
        datepicker.use_theme('light')

    def mm():
        r = db.query("SELECT CONVERT(varchar(10), MIN(DataDate), 23), CONVERT(varchar(10), MAX(DataDate), 23) FROM dim.Snapshot WHERE SourceType = 'DailyPMS'")
        return (dt.date.fromisoformat(r[0][0]), dt.date.fromisoformat(r[0][1])) if r and r[0][0] not in ('', 'NULL') else (None, None)

    def days():
        return {dt.date.fromisoformat(x[0]) for x in db.query("SELECT DISTINCT CONVERT(varchar(10), DataDate, 23) FROM dim.Snapshot WHERE SourceType = 'DailyPMS'") if x}
    return DateRangePicker(parent, start, end, on_apply, range_mode=range_mode, min_max=mm, data_days=days, title=title)


def center_ui(w):
    """centre the columns of every table (cells + headers); menus, tabs, labels and buttons keep their normal place"""
    for ch in w.winfo_children():
        try:
            if ch.winfo_class() == 'Treeview':
                for c in ch['columns']:
                    ch.column(c, anchor='center')
                    ch.heading(c, anchor='center')
        except tk.TclError:
            pass
        center_ui(ch)


def win_icon(win):
    """give a window the app icon through Windows itself (title bar + taskbar); Tk alone shows Python's icon"""
    if os.name != 'nt':
        return
    try:
        import ctypes
        u = ctypes.windll.user32
        u.LoadImageW.restype = ctypes.c_void_p
        u.LoadImageW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.c_uint, ctypes.c_int, ctypes.c_int, ctypes.c_uint]
        u.SendMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_void_p]
        ico = os.path.join(ASSETS, 'app.ico')
        hwnd = int(win.wm_frame(), 16)
        u.SetClassLongPtrW.restype = ctypes.c_void_p
        u.SetClassLongPtrW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
        for which, size, cls in ((0, 16, -34), (1, 32, -14)):   # ICON_SMALL (title bar) / ICON_BIG (taskbar, Alt+Tab)
            h = u.LoadImageW(None, ico, 1, size, size, 0x10)   # IMAGE_ICON, LR_LOADFROMFILE
            if h:
                u.SendMessageW(hwnd, 0x80, which, h)            # WM_SETICON
                u.SetClassLongPtrW(hwnd, cls, h)                # GCLP_HICONSM / GCLP_HICON
    except Exception:
        pass


if os.name == 'nt':
    # own taskbar identity: the app is grouped as "PMS MANAGER Importer" with its own icon, not with Python
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID('SolehIran.PMSManager')
    except Exception:
        pass
    # every dialog window gets the icon too
    _top_init = tk.Toplevel.__init__

    def _top_with_icon(self, *a, **k):
        _top_init(self, *a, **k)
        for ms in (50, 600):
            self.after(ms, lambda: win_icon(self))
        self.after(150, lambda: center_ui(self) if self.winfo_exists() else None)
    tk.Toplevel.__init__ = _top_with_icon


from embed import EmbedRoot


class App(EmbedRoot):
    def __init__(self):
        super().__init__()
        self.settings = T.load_settings()
        if not self.settings.get('light_default_20261124'):     # 2026-11-24: every app starts in the light theme (the choice can still be changed in View)
            self.settings['theme'] = 'light'
            self.settings['light_default_20261124'] = True
        self.withdraw()
        try:                                       # start-up window while everything is built
            import extras
            self._close_splash = lambda: None      # PMS MANAGER: no separate start-up window
        except Exception:
            self._close_splash = lambda: None
        self.title(f'PMS MANAGER Importer - Excel to {db.DATABASE} database')
        self.geometry(self.safe_geometry(self.settings.get('geometry')))
        if self.settings.get('zoomed'):
            self.after(10, lambda: self.state('zoomed'))
        self.minsize(950, 600)
        self.jobs = []
        self.q = queue.Queue()
        self.proc = None
        self.stop_flag = False
        self.running = False
        self.pbi_running = False
        os.makedirs(TMPDIR, exist_ok=True)

        style = ttk.Style(self)
        try:
            style.theme_use('vista')
        except tk.TclError:
            pass
        style.configure('Big.TButton', font=('Segoe UI', 11, 'bold'), padding=8)
        style.configure('Red.TLabel', foreground='#ffffff', background='#c00000', font=('Segoe UI', 10, 'bold'))
        # tables: taller rows, bold headers, teal selection, zebra rows (tag 'odd')
        style.configure('Treeview', rowheight=24, font=('Segoe UI', 9))
        style.configure('Treeview.Heading', font=('Segoe UI', 9, 'bold'))
        style.map('Treeview', background=[('selected', TEAL)], foreground=[('selected', 'white')])
        style.configure('TNotebook.Tab', font=('Segoe UI', 10), padding=(9, 5))
        style.configure('Card.TLabelframe.Label', font=('Segoe UI', 10, 'bold'), foreground=TEAL)
        self.option_add('*Menu.font', ('Segoe UI', 9))
        self.set_icon(self)
        self.build_menu()

        # header strip with the app logo
        head = tk.Frame(self, bg='white')
        head.pack(fill='x', side='top')
        self.img_head = self.load_img('logo_header.png')
        if not self.settings.get('sidebar', True):      # with the Site-Monitor side panel the logo + name live there (2026-11-25)
            if self.img_head:
                tk.Label(head, image=self.img_head, bg='white').pack(side='left', padx=(10, 6), pady=4)
            tx = tk.Frame(head, bg='white')
            tx.pack(side='left', pady=4)
            tk.Label(tx, text='PMS MANAGER Importer', bg='white', fg='#1f6f8b', font=('Segoe UI', 16, 'bold')).pack(anchor='w')
            tk.Label(tx, text=f'Excel, PowerPoint, Word, P6 and cost files  ->  {db.DATABASE} database   |   '
                              'Soleh Iran', bg='white', fg='#555', font=('Segoe UI', 9)).pack(anchor='w')
        # Phase selector (2026-11-12): every import goes only to the database of the phase chosen here
        if not self.settings.get('sidebar', True):
            tk.Frame(self, height=2, bg='#e8542b').pack(fill='x', side='top')

        self.banner = tk.Frame(self, bg='#c00000')
        self.banner_text = tk.StringVar()
        tk.Label(self.banner, textvariable=self.banner_text, bg='#c00000', fg='white', font=('Segoe UI', 10, 'bold'),
                 anchor='w', justify='left', wraplength=900).pack(side='left', fill='x', expand=True, padx=8, pady=4)
        ttk.Button(self.banner, text='Details', command=self.failure_details).pack(side='right', padx=4, pady=3)
        ttk.Button(self.banner, text='Dismiss', command=self.dismiss_failure).pack(side='right', padx=4, pady=3)

        bottom = ttk.Frame(self)
        bottom.pack(fill='x', side='bottom')
        self.status = tk.StringVar(value='Checking the database connection ...')
        self.lockvar = tk.StringVar(value='Load lock: ...')
        self.dot = tk.Label(bottom, text='●', fg='#999', font=('Segoe UI', 10))
        self.dot.pack(side='left', padx=(4, 0))
        ttk.Label(bottom, textvariable=self.lockvar, anchor='e', relief='sunken', width=60).pack(side='right')
        ttk.Label(bottom, textvariable=self.status, anchor='w', relief='sunken').pack(side='left', fill='x', expand=True)

        side = self.settings.get('sidebar', True)
        if side:          # tabs as a sidebar on the left (View > Tabs on the left)
            style.configure('Side.TNotebook', tabposition='wn')
            style.configure('Side.TNotebook.Tab', padding=(12, 7), width=22, anchor='w', font=('Segoe UI', 10))
        self.nb = ttk.Notebook(self, style='Side.TNotebook' if side else 'TNotebook')
        self.nb.pack(fill='both', expand=True, padx=6, pady=6)
        self.tab_home = ttk.Frame(self.nb)
        self.tab_prog = ttk.Frame(self.nb)
        self.tab_ana = ttk.Frame(self.nb)
        self.tab_imp = ttk.Frame(self.nb)
        self.tab_exp = ttk.Frame(self.nb)
        self.tab_auto = ttk.Frame(self.nb)
        self.tab_db = ttk.Frame(self.nb)
        self.nb.add(self.tab_home, text='  ⌂ Home  ')
        self.nb.add(self.tab_prog, text='  \U0001f4c8 Progress  ')
        self.nb.add(self.tab_ana, text='  🔎 Analysis  ')
        self.nb.add(self.tab_imp, text='  ⇩ Import files  ')
        self.nb.add(self.tab_exp, text='  ⇧ Export  ')
        self.nb.add(self.tab_auto, text='  ⏱ Automatic load  ')
        self.nb.add(self.tab_db, text='  \U0001f5c4 Database  ')
        # no automatic import any more (user 2026-11-12): the Automatic load tab is not shown
        self.nb.hide(self.tab_auto)
        self.build_home_tab()
        self.build_progress_tab()
        self.build_analysis_tab()
        self.build_import_tab()
        self.build_export_tab()
        self.build_auto_tab()
        self.build_db_tab()
        try:      # 2026-11-18: MOM & Letters, Invoices, Contractors, Weekly & plans, Documents as tabs (after Analysis)
            import docs_ui
            docs_ui.add_tabs(self, self.nb, self.nb.index(self.tab_ana) + 1)
        except Exception as e:
            print('Document tabs not available:', e)
        try:      # 2026-11-25: Weekly report (Neo) exporter + Navisworks models: tabs (were menus), built when first opened
            self.add_lazy_tabs()
        except Exception as e:
            print('Weekly / Navisworks tabs not available:', e)
        try:      # Ctrl+K search, dossiers, reports, help, toasts (extras.py)
            import extras
            extras.install(self)
        except Exception as e:
            print('Insights not available:', e)
        for t in self.nb.tabs():      # 12 tabs: tight labels so Tk does not have to squeeze (and cut) them
            self.nb.tab(t, text=' ' + self.nb.tab(t, 'text').strip() + ' ')
        self.nb.hide(self.tab_auto)       # stays hidden (no automatic import)
        if self.settings.get('sidebar', True):      # 2026-11-25: the look of PMS MANAGER Site Monitor (ui_monitor.py)
            try:
                import ui_monitor
                import site_access as _sa
                _grp = lambda t: ('Overview' if any(w in t for w in ('Home', 'Progress', 'Analysis')) else
                                  'Data' if any(w in t for w in ('Import', 'Export', 'Database')) else 'Library & reports')
                ui_monitor.install(self, self.nb, 'Importer', 'Soleh Iran', _grp,
                                   dark=self.settings.get('theme') == 'dark',
                                   user_line=('Signed in as ' + _sa.USER['display']) if _sa.USER.get('name') else 'Not signed in')
            except Exception as e:
                print('Site Monitor look not available:', e)
        self.bind_keys()

        self.restore_settings()
        self.apply_theme()
        try:      # 2026-11-25: one look for every window - the colours and shapes of PMS MANAGER Site Monitor (ui_monitor.apply_style)
            import ui_monitor
            ui_monitor.apply_style(self, self.settings.get('theme') == 'dark')
        except Exception as e:
            print('style:', e)
        self.apply_lang()
        center_ui(self)
        self._close_splash()
        self.deiconify()
        self.protocol('WM_DELETE_WINDOW', self.on_close)
        self.after(100, self.pump)
        self.after(500, self._enable_drop)
        self.after(800, self.show_failure)
        self.after(1500, self.watch_lock)
        threading.Thread(target=self.check_connection, daemon=True).start()
        if not db.CONN:        # no saved connection (this PC's own server): fill Home now; else check_connection does
            self.after(300, self.refresh_home)
        self.after(120000, self.home_timer)

    def add_lazy_tabs(self):
        specs = [(' Navisworks ', lambda p: __import__('navis_ui').NavisWindow(p))]
        state = []
        for text, make in specs:
            fr = ttk.Frame(self.nb)
            self.nb.add(fr, text=text)
            state.append({'frame': fr, 'make': make, 'panel': None})

        def changed(e=None):
            sel = self.nb.select()
            for t in state:
                if sel == str(t['frame']) and t['panel'] is None:
                    try:
                        t['panel'] = t['make'](t['frame'])
                        t['panel'].pack(fill='both', expand=True)
                    except Exception:
                        traceback.print_exc()
        self.nb.bind('<<NotebookTabChanged>>', changed, add='+')

    def safe_geometry(self, g):
        """the remembered size / place, but only if the window lands on the screen (else centred, default size)"""
        sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
        m = re.fullmatch(r'(\d+)x(\d+)([+-]-?\d+)([+-]-?\d+)', g or '')
        if m:
            off = lambda s: int(s.replace('+-', '-').replace('--', '+'))     # Tk writes '+-7' for a window snapped at the edge
            w, h, x, y = int(m.group(1)), int(m.group(2)), off(m.group(3)), off(m.group(4))
            vx = self.winfo_vrootx() if hasattr(self, 'winfo_vrootx') else 0
            if 0 <= x - vx and x - vx + w <= sw + 20 and 0 <= y and y + h <= sh + 20 and 600 <= w and 400 <= h:
                return g
            w, h = min(max(w, 950), sw - 40), min(max(h, 600), sh - 80)
        else:
            w, h = min(1180, sw - 40), min(800, sh - 80)
        return f'{w}x{h}+{max(0, (sw - w) // 2)}+{max(0, (sh - h) // 3)}'

    # ------------------------------------------------------------------ logo / menu / about
    def load_img(self, name):
        try:
            return tk.PhotoImage(file=os.path.join(ASSETS, name))
        except Exception:
            return None

    def set_icon(self, win):
        try:
            win.iconbitmap(default=os.path.join(ASSETS, 'app.ico'))     # every window of the app
        except Exception:
            pass
        try:
            self._icons = [self.load_img(f'icon_{n}.png') for n in (48, 32, 16)]
            self._icons = [i for i in self._icons if i]
            if self._icons:
                win.iconphoto(True, *self._icons)
        except Exception:
            pass
        # Tk puts its own icon back when the window is shown: set ours after that, and again a little later
        win.bind('<Map>', lambda e: win_icon(win) if e.widget is win else None, add='+')
        for ms in (50, 600, 2000):
            win.after(ms, lambda: win_icon(win))


    def build_menu(self):
        m = tk.Menu(self)
        f = tk.Menu(m, tearoff=0)
        f.add_command(label='Add files ...', command=self.add_files)
        f.add_command(label='Add folder ...', command=self.add_folder)
        f.add_separator()
        f.add_separator()
        f.add_command(label='Database connection ...', command=lambda: ConnDialog(self))
        f.add_command(label='Folders ...', command=lambda: FoldersDialog(self))
        f.add_separator()
        f.add_command(label='Exit', command=self.on_close)
        m.add_cascade(label='File', menu=f)
        t = tk.Menu(m, tearoff=0)
        t.add_command(label='Export by date (your formats, from the database) ...', command=self.show_export)
        t.add_command(label='Import signatures (one or many) ...', command=lambda: __import__('sig_import').open_window(self))
        t.add_command(label='Tag pictures (site photos of a tag) ...', command=lambda: __import__('tag_pics').open_window(self))
        t.add_separator()
        t.add_command(label='Undo a load ...', command=lambda: UndoDialog(self))
        t.add_command(label='Delete data ...', command=lambda: DeleteDataDialog(self))
        t.add_command(label='Back up the database ...', command=lambda: BackupDialog(self))
        m.add_cascade(label='Tools', menu=t)
        try:      # 2026-11-18: MOM & letters, invoices, contractors' daily files, the document library
            import docs_ui
            docs_ui.add_menu(self, m)
        except Exception as e:
            print('Documents menu not available:', e)
        try:      # 2026-11-25: Navisworks models (.nwd) uploaded to the database
            import navis_ui
            pass      # Navisworks is a tab now (see build below)
        except Exception as e:
            print('Navisworks menu not available:', e)
        try:      # 2026-11-21: the weekly report (Neo) Excel + PowerPoint, filled from the database
            import weekly_exporter_ui
            pass      # the weekly exporter is a tab now
        except Exception as e:
            print('Weekly exporter menu not available:', e)
        v = tk.Menu(m, tearoff=0)
        self.v_lang = tk.StringVar(value=self.settings.get('lang', 'en'))
        self.v_theme = tk.StringVar(value=self.settings.get('theme', 'light'))
        v.add_radiobutton(label='English', value='en', variable=self.v_lang, command=self.switch_look)
        v.add_radiobutton(label='فارسی (Persian)', value='fa', variable=self.v_lang, command=self.switch_look)
        v.add_separator()
        v.add_radiobutton(label='Light', value='light', variable=self.v_theme, command=self.switch_look)
        v.add_radiobutton(label='Dark', value='dark', variable=self.v_theme, command=self.switch_look)
        v.add_separator()
        self.v_side = tk.BooleanVar(value=self.settings.get('sidebar', True))
        v.add_checkbutton(label='Tabs on the left (sidebar)', variable=self.v_side, command=self.switch_sidebar)
        m.add_cascade(label='View', menu=v)
        h = tk.Menu(m, tearoff=0)
        h.add_command(label='🔍 Search everything   Ctrl+K', command=lambda: __import__('extras').SearchWindow(self))
        h.add_command(label='⌨ Keyboard shortcuts   F1', command=lambda: __import__('extras').help_window(self))
        h.add_command(label='How it works (README)', command=lambda: os.startfile(os.path.join(HERE, 'README.md')))
        h.add_separator()
        h.add_command(label='About PMS MANAGER Importer ...', command=lambda: AboutDialog(self))
        m.add_cascade(label='Help', menu=h)
        self.config(menu=m)

    # ------------------------------------------------------------------ UI
    def build_import_tab(self):
        f = self.tab_imp
        bar = ttk.Frame(f)
        bar.pack(fill='x', pady=(6, 2))
        B = lambda text, cmd, help_, **k: tip(ttk.Button(bar, text=text, command=cmd, **k), help_)
        B("★ Add this week's new files", self.add_new, 'New or re-saved daily PMS, weekly DBs and 6 Month Plan files - '
          'exactly what the automatic load would take now.  (Ctrl+N)', style='Big.TButton').pack(side='left', padx=3)
        B('What is missing ...', self.show_missing, 'Look through your folders (File > Folders) for files that are not in the database yet.').pack(side='left', padx=3)
        ttk.Separator(bar, orient='vertical').pack(side='left', fill='y', padx=6)
        B('Add files ...', self.add_files, 'Pick files by hand.  (Ctrl+O)').pack(side='left', padx=3)
        B('Add folder ...', self.add_folder, 'A whole folder: PMS / weekly / 6M / cost files as tables, and every other '
          'document (MOM, letters, invoices, PDFs, contractors\' files) into the document library - found by itself.  (Ctrl+Shift+O)').pack(side='left', padx=3)
        B('Remove selected', self.remove_sel, 'Take the selected rows off the list (nothing is deleted).  (Delete)').pack(side='left', padx=3)
        B('Clear list', self.clear, 'Empty the list.').pack(side='left', padx=3)
        B('\U0001f50d Preview ...', self.preview_sel, 'See what the selected file would load - first 20 rows of every '
          'sheet - without writing anything.  (Ctrl+P)').pack(side='left', padx=10)
        B('Settings for "Other" file ...', self.edit_sel, 'Table name, sheets and header row of a file the loader does not know.').pack(side='left', padx=3)
        self.v_summary = tk.StringVar(value='The list is empty. Add files, or drag files / folders from Explorer onto this window.')
        ttk.Label(f, textvariable=self.v_summary, foreground='#555').pack(anchor='w', padx=6)

        cols = ('file', 'type', 'status', 'folder')
        frame = ttk.Frame(f)
        frame.pack(fill='both', expand=True, padx=3)
        self.tree = ttk.Treeview(frame, columns=cols, show='headings', height=10, selectmode='extended')
        for c, w, t in (('file', 320, 'File'), ('type', 330, 'Type -> where it goes'), ('status', 160, 'Status'), ('folder', 300, 'Folder')):
            self.tree.heading(c, text=t)
            self.tree.column(c, width=w, anchor='w')
        sb = ttk.Scrollbar(frame, orient='vertical', command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        self.tree.bind('<Double-1>', lambda e: self.edit_sel())
        self.tree.bind('<Delete>', lambda e: self.remove_sel())
        self.tree.bind('<Button-3>', self.row_menu)
        make_sortable(self.tree)
        self.tree.tag_configure('ok', foreground=GREEN)
        self.tree.tag_configure('bad', foreground=RED)
        self.tree.tag_configure('run', foreground='#0050c0', font=('Segoe UI', 9, 'bold'))

        opt = ttk.LabelFrame(f, text='Options (remembered)')
        opt.pack(fill='x', padx=3, pady=4)
        self.v_dry = tk.BooleanVar(value=False)
        self.v_skip = tk.BooleanVar(value=False)
        self.v_recurse = tk.BooleanVar(value=True)
        self.v_other = tk.BooleanVar(value=False)
        self.v_contr = tk.BooleanVar(value=False)
        self.v_check = tk.BooleanVar(value=False)      # no automatic check after a load (user 2026-11-12)
        self.v_asdate = tk.StringVar()
        ttk.Checkbutton(opt, text='Check only (read the files, write nothing)', variable=self.v_dry).grid(row=0, column=0, sticky='w', padx=6)
        ttk.Checkbutton(opt, text='Skip files already in the database (same name)', variable=self.v_skip).grid(row=0, column=1, sticky='w', padx=6)
        ttk.Checkbutton(opt, text='Folders: include sub-folders', variable=self.v_recurse).grid(row=1, column=0, sticky='w', padx=6)
        ttk.Checkbutton(opt, text='Folders: also add other files (any Excel, CSV, PowerPoint, Word)', variable=self.v_other).grid(row=1, column=1, sticky='w', padx=6)
        ttk.Checkbutton(opt, text='Folders: also open CONTRACTORS folders (normally skipped)', variable=self.v_contr).grid(row=2, column=0, sticky='w', padx=6)
        ttk.Label(opt, text='Daily PMS: load as date (2026-11-04 or 1405.08.13, normally empty):').grid(row=3, column=0, sticky='w', padx=6, pady=3)
        af = ttk.Frame(opt)
        af.grid(row=3, column=1, sticky='w', padx=6)
        ttk.Entry(af, textvariable=self.v_asdate, width=14).pack(side='left')
        ttk.Button(af, text='📅', width=3, command=lambda: open_picker(self, None, None, lambda a, b: self.v_asdate.set(T.jalali(a)),
                                                                         range_mode=False, title='Load as date')).pack(side='left', padx=4)

        run = ttk.Frame(f)
        run.pack(fill='x', pady=2)
        self.btn_run = tip(ttk.Button(run, text='⇩ Import into database', style='Big.TButton', command=self.start),
                           'Load every file in the list that is not done yet.  (Ctrl+Enter)')
        self.btn_run.pack(side='left', padx=3)
        self.btn_stop = tip(ttk.Button(run, text='Stop after this file', command=self.stop, state='disabled'),
                            'The file being loaded now is finished; the rest is not started.')
        self.btn_stop.pack(side='left', padx=3)
        self.btn_pbi = tip(ttk.Button(run, text='↻ Refresh Power BI', style='Big.TButton', command=self.refresh_powerbi),
                           'Make the online dashboard re-read the database (PC must be on the office network).')
        pf = ttk.Frame(run)
        pf.pack(side='right', padx=8)
        self.pbar = ttk.Progressbar(pf, mode='determinate', length=240)
        self.pbar.pack()
        self.v_prog = tk.StringVar(value='')
        ttk.Label(pf, textvariable=self.v_prog, foreground='#555', font=('Segoe UI', 8)).pack()

        lf = ttk.LabelFrame(f, text='Messages')
        lf.pack(fill='both', expand=True, padx=3, pady=3)
        mb = ttk.Frame(lf)
        mb.pack(fill='x')
        ttk.Label(mb, text='Show:').pack(side='left', padx=(4, 2))
        self.v_filter = tk.StringVar(value='All')
        for v in ('All', 'Problems + warnings', 'Problems only'):
            ttk.Radiobutton(mb, text=v, value=v, variable=self.v_filter, command=self.refilter).pack(side='left', padx=4)
        self.v_counts = tk.StringVar(value='')
        ttk.Label(mb, textvariable=self.v_counts, foreground='#555').pack(side='left', padx=12)
        ttk.Button(mb, text='Clear', command=self.clear_msgs).pack(side='right', padx=3)
        ttk.Button(mb, text='Copy all', command=self.copy_msgs).pack(side='right', padx=3)
        ttk.Button(mb, text='Save ...', command=self.save_msgs).pack(side='right', padx=3)
        tb = ttk.Frame(lf)
        tb.pack(fill='both', expand=True)
        self.txt = tk.Text(tb, height=11, wrap='none', font=('Consolas', 9), bg='#fbfcfd', relief='flat', padx=4)
        ys = ttk.Scrollbar(tb, orient='vertical', command=self.txt.yview)
        self.txt.configure(yscrollcommand=ys.set)
        self.txt.pack(side='left', fill='both', expand=True)
        ys.pack(side='right', fill='y')
        self.txt.tag_configure('err', foreground=RED)
        self.txt.tag_configure('ok', foreground=GREEN)
        self.txt.tag_configure('warn', foreground=AMBER)
        self.txt.tag_configure('hint', foreground='#7a00a0')
        self.lines = []          # (text, tag) of every message, for the filter

    # ------------------------------------------------------------------ Home tab
    def build_home_tab(self):
        # 2026-11-18 redesign: coloured tiles (status stripe, icon, big number), click a tile to jump to its page
        f = self.tab_home
        dark = self.settings.get('theme') == 'dark'
        CARD, LINE = ('#15253f', '#28426a') if dark else ('white', '#dfe5ea')
        top = tk.Frame(f, bg='#0f1c30' if dark else '#f4f7f9')
        top.pack(fill='x')
        self.v_hello = tk.StringVar(value='')
        tk.Label(top, textvariable=self.v_hello, font=('Segoe UI', 16, 'bold'), fg=TEAL, bg=top.cget('bg')).pack(side='left', padx=14, pady=(10, 6))
        self.v_hello2 = tk.StringVar(value='')
        tk.Label(top, textvariable=self.v_hello2, font=('Segoe UI', 9), fg='#777', bg=top.cget('bg')).pack(side='left', pady=(16, 6))
        ttk.Button(top, text='↻ Refresh', command=self.refresh_home).pack(side='right', padx=12)
        grid = tk.Frame(f, bg=top.cget('bg'))
        grid.pack(fill='x', anchor='n', padx=8, pady=4)
        tk.Frame(f, bg=top.cget('bg')).pack(fill='both', expand=True)      # the free space goes below the cards
        self.home_bg = top.cget('bg')
        self.cards = {}
        spec = [('db', '🗄', 'Database', 0, 0, lambda: self.nb.select(self.tab_db)),
                ('daily', '📅', 'Daily PMS', 0, 1, lambda: self.nb.select(self.tab_prog)),
                ('auto', '⚙', 'Loading', 0, 2, lambda: self.nb.select(self.tab_imp)),
                ('check', '✔', 'Last quick check', 0, 3, lambda: self.nb.select(self.tab_db))]
        for key, icon, title, r, c, cmd in spec:
            border = tk.Frame(grid, bg=LINE)
            border.grid(row=r, column=c, sticky='nsew', padx=6, pady=6)
            card = tk.Frame(border, bg=CARD, cursor='hand2')
            card.pack(fill='both', expand=True, padx=1, pady=1)
            stripe = tk.Frame(card, bg='#c9d3da', width=6)
            stripe.pack(side='left', fill='y')
            body = tk.Frame(card, bg=CARD)
            body.pack(side='left', fill='both', expand=True, padx=12, pady=8)
            head = tk.Frame(body, bg=CARD)
            head.pack(fill='x')
            tk.Label(head, text=icon, font=('Segoe UI Emoji', 15), bg=CARD, fg='#333').pack(side='left')
            tk.Label(head, text=title, font=('Segoe UI', 10, 'bold'), bg=CARD, fg='#777').pack(side='left', padx=6)
            tk.Label(head, text='›', font=('Segoe UI', 15, 'bold'), bg=CARD, fg='#c9d3da').pack(side='right')
            big = tk.Label(body, text='…', font=('Segoe UI', 19, 'bold'), fg='#333', bg=CARD, anchor='w')
            big.pack(anchor='w', pady=(2, 0))
            small = tk.Label(body, text='', font=('Segoe UI', 9), fg='#555', bg=CARD, anchor='w', justify='left', wraplength=330)
            small.pack(anchor='w', fill='x')
            self.cards[key] = (big, small, stripe)
            parts = [card, body, head, big, small] + list(head.winfo_children())
            hov = '#323a42' if dark else '#f0f7fa'

            def enter(e, parts=parts, border=border):
                for w in parts:
                    try:
                        w.configure(bg=hov)
                    except tk.TclError:
                        pass
                border.configure(bg=TEAL)

            def leave(e, parts=parts, border=border):
                for w in parts:
                    try:
                        w.configure(bg=CARD)
                    except tk.TclError:
                        pass
                border.configure(bg=LINE)
            for w in parts:
                w.bind('<Enter>', enter)
                w.bind('<Leave>', leave)
                w.bind('<Button-1>', lambda e, cmd=cmd: cmd())
            tip(card, f'Click to open: {title}')
        for c in range(4):
            grid.columnconfigure(c, weight=1, uniform='c')
        act = tk.Frame(f, bg=self.home_bg)
        act.pack(fill='x', padx=12, pady=(4, 6))
        tk.Label(act, text='What do you want to do?', font=('Segoe UI', 9, 'bold'), fg='#777', bg=self.home_bg).pack(anchor='w', padx=2, pady=(0, 4))
        row = tk.Frame(act, bg=self.home_bg)
        row.pack(fill='x')
        A = lambda text, cmd, help_, color=TEAL: tip(pill(row, text, cmd, color), help_)
        A('📁 Add folder', lambda: (self.nb.select(self.tab_imp), self.add_folder()),
          'Any folder: tables and documents are found by themselves.').pack(side='left', padx=6)
        A('🔍 Search / Export', lambda: self.nb.select(self.tab_db), 'Find a file, table or date; save a table to Excel.', '#5b6770').pack(side='left', padx=6)
        tk.Label(f, text='Shortcuts:  Ctrl+O add files   Ctrl+Shift+O add folder   Ctrl+P preview   '
                         'Ctrl+Enter import   F5 refresh   Delete remove from list',
                 fg='#777', bg=self.home_bg, font=('Segoe UI', 8)).pack(anchor='w', padx=14, pady=(0, 6))
        f.configure(style='Home.TFrame')
        ttk.Style(self).configure('Home.TFrame', background=self.home_bg)


    # ------------------------------------------------------------------ Progress tab (charts + contractors)
    def build_progress_tab(self):
        f = self.tab_prog
        top = ttk.Frame(f)
        top.pack(fill='x', padx=8, pady=(8, 2))
        tk.Label(top, text='Project S-curve', font=('Segoe UI', 12, 'bold'), fg=TEAL).pack(side='left')
        self.v_span = tk.StringVar(value='6m')
        for t, v in (('Whole project', 'all'), ('Last 12 months', '12m'), ('Last 6 months', '6m')):
            ttk.Radiobutton(top, text=t, value=v, variable=self.v_span, command=self.draw_scurve).pack(side='left', padx=6)
        self.sc_range = None
        self.v_sc_range = tk.StringVar(value='')
        ttk.Button(top, text='📅 Pick dates', command=self.pick_scurve).pack(side='left', padx=(10, 4))
        ttk.Label(top, textvariable=self.v_sc_range).pack(side='left')
        ttk.Button(top, text='↻ Refresh', command=self.refresh_progress).pack(side='right')
        self.c_s = tk.Canvas(f, height=250, highlightthickness=0, bg='white')
        self.c_s.pack(fill='both', expand=True, padx=8, pady=4)
        bot = ttk.Frame(f)
        bot.pack(fill='both', expand=True, padx=8, pady=(2, 8))
        left = ttk.Frame(bot)
        left.pack(side='left', fill='both', expand=True)
        tk.Label(left, text='Manpower - last 30 days', font=('Segoe UI', 12, 'bold'), fg=TEAL).pack(anchor='w')
        self.c_m = tk.Canvas(left, height=200, highlightthickness=0, bg='white')
        self.c_m.pack(fill='both', expand=True)
        right = ttk.Frame(bot)
        right.pack(side='left', fill='both', padx=(10, 0))
        tk.Label(right, text='Contractors - weekly SPI', font=('Segoe UI', 12, 'bold'), fg=TEAL).pack(anchor='w')
        self.ctr_box = ttk.Frame(right)
        self.ctr_box.pack(fill='both', expand=True)
        self.prog = {'s': [], 'm': {}, 'c': []}
        self.c_s.bind('<Configure>', lambda e: self.draw_scurve())
        self.c_m.bind('<Configure>', lambda e: self.draw_manpower())
        self.c_s.bind('<Motion>', self.hover_scurve)
        self.c_s.bind('<Leave>', lambda e: self.c_s.delete('hover'))
        self.c_m.bind('<Motion>', self.hover_manpower)
        self.c_m.bind('<Leave>', lambda e: self.c_m.delete('hover'))
        try:      # 2026-11-24: mouse wheel = zoom the dates, drag = move, double-click = all (chartfx.py)
            import chartfx
            self.sc_zoom = chartfx.Zoom(self.c_s, self._sc_full, self.draw_scurve, lambda: (56, 20))
        except Exception as e:
            print('chartfx:', e)
            self.sc_zoom = None
        self.prog_loaded = False
        self.nb.bind('<<NotebookTabChanged>>', lambda e: self.refresh_progress() if self.nb.select() == str(self.tab_prog)
                     and not self.prog_loaded else None, add='+')

    def refresh_progress(self):
        self.prog_loaded = True

        def work():
            out = {}
            for k, fn in (('s', T.scurve), ('m', T.manpower_days), ('c', T.contractor_status)):
                try:
                    out[k] = fn()
                except Exception as e:
                    out[k + 'err'] = str(e)[:200]
            self.q.put(('call', self._fill_progress, (out,)))
        threading.Thread(target=work, daemon=True).start()

    def _fill_progress(self, o):
        self.prog.update({k: v for k, v in o.items() if k in ('s', 'm', 'c')})
        self.draw_scurve()
        self.draw_manpower()
        self.fill_contractors()

    def pal(self):
        if self.settings.get('theme') == 'dark':
            return {'bg': '#0f1c30', 'fg': '#e6e6e6', 'grid': '#28426a', 'axis': '#9aa4ad', 'plan': '#4aa3ff', 'act': '#ff8a5c', 'today': '#c9a227'}
        return {'bg': 'white', 'fg': '#333', 'grid': '#e3e8ec', 'axis': '#777', 'plan': TEAL, 'act': ORANGE, 'today': '#b58900'}

    def _sc_rows(self):
        rows = self.prog.get('s') or []
        span = self.v_span.get()
        if rows and span == 'custom' and self.sc_range:
            lo, hi = self.sc_range
            return [r for r in rows if lo <= r[0] <= hi]
        if rows and span not in ('all', 'custom'):
            last = max((r[0] for r in rows if r[2] is not None), default=rows[-1][0])
            days = 365 if span == '12m' else 182
            lo, hi = last - dt.timedelta(days=days), last + dt.timedelta(days=days // 4)
            rows = [r for r in rows if lo <= r[0] <= hi]
        return rows

    def pick_scurve(self):
        a, b = self.sc_range or (None, None)

        def done(x, y):
            if not x:
                return
            self.sc_range = (x, y or x)
            self.v_sc_range.set(f'{T.jalali(x)} → {T.jalali(y or x)}')
            self.v_span.set('custom')
            self.draw_scurve()
        open_picker(self, a, b, done, range_mode=True, title='S-curve: show from ... to ...')

    def _sc_full(self):
        rows = self._sc_rows()
        return (rows[0][0].toordinal(), rows[-1][0].toordinal()) if len(rows) > 1 else None

    def draw_scurve(self, frac=None):
        c, P = self.c_s, self.pal()
        rows = self._sc_rows()
        sig = (len(rows), rows[0][0] if rows else None, rows[-1][0] if rows else None)
        if frac is None and rows and c.winfo_width() >= 100 and sig != getattr(self, '_sc_sig', None):
            self._sc_sig = sig          # new data / new span: grow the lines in (~400 ms), zoom back to everything
            try:
                import chartfx
                if self.sc_zoom:
                    self.sc_zoom.view = None
                return chartfx.grow(c, self.draw_scurve)
            except ImportError:
                pass
        frac = 1.0 if frac is None else frac
        c.delete('all')
        c.configure(bg=P['bg'])
        zv = self.sc_zoom.view if getattr(self, 'sc_zoom', None) else None
        if zv and rows:
            rows = [r for r in rows if zv[0] - 1 <= r[0].toordinal() <= zv[1] + 1] or rows
        W, H = c.winfo_width(), c.winfo_height()
        if not rows or W < 100:
            c.create_text(W // 2, H // 2, text='loading ...' if not self.prog.get('s') else 'no data', fill=P['axis'])
            return
        L, R, Tp, B = 56, 20, 14, 34
        d0, d1 = rows[0][0], rows[-1][0]
        if zv:
            d0, d1 = dt.date.fromordinal(int(zv[0])), dt.date.fromordinal(int(zv[1]))
        vals = [v for r in rows for v in r[1:] if v is not None]
        lo = 0.0 if self.v_span.get() == 'all' else max(0.0, min(vals) - 0.01)
        hi = max(vals) + (0.02 if self.v_span.get() != 'all' else 0.0) if vals else 1
        hi = min(1.0, hi) if self.v_span.get() == 'all' else hi
        span = max((d1 - d0).days, 1)
        X = lambda d: L + (W - L - R) * (d - d0).days / span
        Y = lambda v: H - B - (H - Tp - B) * (v - lo) / max(hi - lo, 1e-9)
        self._sc_geo = (rows, X, Y, L, R, W, H, Tp, B, d0, span)
        step = 0.1 if hi - lo > 0.3 else 0.02 if hi - lo > 0.06 else 0.01
        v = (int(lo / step) + 1) * step if lo > 0 else 0.0
        while v <= hi + 1e-9:
            c.create_line(L, Y(v), W - R, Y(v), fill=P['grid'])
            c.create_text(L - 6, Y(v), text=f'{v:.0%}' if step >= 0.1 else f'{v:.1%}' if step < 0.02 else f'{v:.0%}', anchor='e', fill=P['axis'], font=('Segoe UI', 8))
            v += step
        # month / year ticks
        m = dt.date(d0.year, d0.month, 1)
        every = 6 if span > 900 else 3 if span > 400 else 1
        while m <= d1:
            if m >= d0 and (m.month - 1) % every == 0:
                x = X(m)
                c.create_line(x, H - B, x, H - B + 4, fill=P['axis'])
                c.create_text(x, H - B + 6, text=(m.strftime('%b %Y') if every < 6 or m.month == 1 else m.strftime('%b')) + '\n' + T.jalali(m)[:7],
                              anchor='n', fill=P['axis'], font=('Segoe UI', 7), justify='center')
            m = dt.date(m.year + (m.month == 12), m.month % 12 + 1, 1)
        xmax = L + (W - L - R) * frac
        for idx, col, w in ((1, P['plan'], 2), (2, P['act'], 3)):
            pts = [(X(r[0]), Y(r[idx])) for r in rows if r[idx] is not None and X(r[0]) <= xmax]
            if len(pts) > 1:
                c.create_line(*[v for p in pts for v in p], fill=col, width=w, smooth=False)
        c.create_rectangle(0, 0, L - 1, H - B, fill=P['bg'], outline='')
        c.create_rectangle(W - R + 1, 0, W, H - B, fill=P['bg'], outline='')
        v = (int(lo / step) + 1) * step if lo > 0 else 0.0
        while v <= hi + 1e-9:
            c.create_text(L - 6, Y(v), text=f'{v:.0%}' if step >= 0.1 else f'{v:.1%}' if step < 0.02 else f'{v:.0%}', anchor='e', fill=P['axis'], font=('Segoe UI', 8))
            v += step
        if getattr(self, 'sc_zoom', None):
            c.create_text(W - R, Tp - 12, text=self.sc_zoom.hint(), anchor='ne', fill=P['axis'], font=('Segoe UI', 7))
        today = dt.date.today()
        if d0 <= today <= d1:
            c.create_line(X(today), Tp, X(today), H - B, fill=P['today'], dash=(4, 3))
            c.create_text(X(today) + 4, Tp + 2, text='today', anchor='nw', fill=P['today'], font=('Segoe UI', 8))
        last = [r for r in rows if r[2] is not None]
        if last and frac >= 1:
            r = last[-1]
            c.create_oval(X(r[0]) - 4, Y(r[2]) - 4, X(r[0]) + 4, Y(r[2]) + 4, fill=P['act'], outline='')
            c.create_text(X(r[0]) - 8, Y(r[2]) - 8, text=f'actual {r[2]:.2%}' + (f'   plan {r[1]:.2%}' if r[1] is not None else ''),
                          anchor='se', fill=P['fg'], font=('Segoe UI', 9, 'bold'))
        c.create_line(L + 8, Tp + 6, L + 30, Tp + 6, fill=P['plan'], width=2)
        c.create_text(L + 34, Tp + 6, text='baseline plan', anchor='w', fill=P['fg'], font=('Segoe UI', 8))
        c.create_line(L + 120, Tp + 6, L + 142, Tp + 6, fill=P['act'], width=3)
        c.create_text(L + 146, Tp + 6, text='actual', anchor='w', fill=P['fg'], font=('Segoe UI', 8))

    def hover_scurve(self, e):
        c = self.c_s
        c.delete('hover')
        g = getattr(self, '_sc_geo', None)
        if not g:
            return
        rows, X, Y, L, R, W, H, Tp, B, d0, span = g
        if not (L <= e.x <= W - R):
            return
        d = d0 + dt.timedelta(days=round((e.x - L) / (W - L - R) * span))
        r = min(rows, key=lambda r: abs((r[0] - d).days))
        P = self.pal()
        c.create_line(X(r[0]), Tp, X(r[0]), H - B, fill=P['axis'], dash=(2, 2), tags='hover')
        txt = f'{T.both(r[0])}\nplan {r[1]:.2%}' if r[1] is not None else T.both(r[0])
        if r[2] is not None:
            txt += f'\nactual {r[2]:.2%}'
        x = X(r[0]) + (10 if X(r[0]) < W - 170 else -10)
        t = c.create_text(x, Tp + 24, text=txt, anchor='nw' if X(r[0]) < W - 170 else 'ne', fill=P['fg'], font=('Segoe UI', 9), tags='hover')
        bb = c.bbox(t)
        rect = c.create_rectangle(bb[0] - 5, bb[1] - 3, bb[2] + 5, bb[3] + 3, fill=P['bg'], outline=P['axis'], tags='hover')
        c.tag_lower(rect, t)

    CTR_COLORS = ['#1f6f8b', '#e8542b', '#5aa469', '#8e6bbf', '#c9a227', '#3b9dd8']

    def draw_manpower(self, frac=None):
        c, P = self.c_m, self.pal()
        data = self.prog.get('m') or {}
        sig = (len(data), max(data) if data else None)
        if frac is None and data and c.winfo_width() >= 100 and sig != getattr(self, '_mp_sig', None):
            self._mp_sig = sig          # new data: the bars grow up (~400 ms)
            try:
                import chartfx
                return chartfx.grow(c, self.draw_manpower)
            except ImportError:
                pass
        frac = 1.0 if frac is None else frac
        c.delete('all')
        c.configure(bg=P['bg'])
        W, H = c.winfo_width(), c.winfo_height()
        if not data or W < 100:
            c.create_text(W // 2, H // 2, text='loading ...', fill=P['axis'])
            return
        days = sorted(data)
        names = sorted({n for d in data.values() for n in d}, key=lambda n: -sum(data[d].get(n, 0) for d in days))
        tot = [sum(data[d].values()) for d in days]
        L, R, Tp, B = 48, 10, 26, 30
        hi = max(tot) * 1.08 or 1
        bw = (W - L - R) / len(days)
        Y = lambda v: H - B - (H - Tp - B) * v * frac / hi
        self._mp_geo = (days, names, L, bw, H, B, Tp)
        stepv = 500 if hi > 1500 else 250 if hi > 600 else 100
        v = 0
        Yg = lambda v: H - B - (H - Tp - B) * v / hi
        while v <= hi:
            c.create_line(L, Yg(v), W - R, Yg(v), fill=P['grid'])
            c.create_text(L - 5, Yg(v), text=f'{v:,}', anchor='e', fill=P['axis'], font=('Segoe UI', 8))
            v += stepv
        for i, d in enumerate(days):
            x0, base = L + i * bw + 1, 0
            for k, n in enumerate(names):
                h = data[d].get(n, 0)
                if h:
                    c.create_rectangle(x0, Y(base + h), x0 + bw - 2, Y(base), fill=self.CTR_COLORS[k % 6], outline='')
                    base += h
            if i % max(1, len(days) // 8) == 0 or i == len(days) - 1:
                c.create_text(x0 + bw / 2, H - B + 4, text=T.jalali(d)[5:], anchor='n', fill=P['axis'], font=('Segoe UI', 7))
        if frac >= 1:
            c.create_text(L + (len(days) - 1) * bw + bw / 2, Y(tot[-1]) - 3, text=f'{tot[-1]:,.0f}', anchor='s', fill=P['fg'], font=('Segoe UI', 9, 'bold'))
        x = L
        for k, n in enumerate(names):
            c.create_rectangle(x, 6, x + 10, 16, fill=self.CTR_COLORS[k % 6], outline='')
            t = c.create_text(x + 14, 11, text=n, anchor='w', fill=P['fg'], font=('Segoe UI', 8))
            x = c.bbox(t)[2] + 14

    def hover_manpower(self, e):
        c = self.c_m
        c.delete('hover')
        g = getattr(self, '_mp_geo', None)
        if not g:
            return
        days, names, L, bw, H, B, Tp = g
        i = int((e.x - L) // bw)
        if not 0 <= i < len(days):
            return
        d = days[i]
        vals = self.prog['m'][d]
        P = self.pal()
        txt = T.both(d) + f'\ntotal {sum(vals.values()):,.0f}\n' + '\n'.join(f'{n}: {vals.get(n, 0):,.0f}' for n in names)
        x = L + i * bw + bw / 2
        right = x < c.winfo_width() - 170
        t = c.create_text(x + (8 if right else -8), Tp, text=txt, anchor='nw' if right else 'ne', fill=P['fg'], font=('Segoe UI', 9), tags='hover')
        bb = c.bbox(t)
        rect = c.create_rectangle(bb[0] - 5, bb[1] - 3, bb[2] + 5, bb[3] + 3, fill=P['bg'], outline=P['axis'], tags='hover')
        c.tag_lower(rect, t)

    def fill_contractors(self):
        for w in self.ctr_box.winfo_children():
            w.destroy()
        P = self.pal()
        rows = self.prog.get('c') or []
        if not rows:
            tk.Label(self.ctr_box, text='no weekly data', fg=P['axis'], bg=P['bg']).pack()
            return
        for c in rows:
            n, b = c['now'], c['before']
            spi = n['spi']
            col = GREEN if spi is not None and spi >= 0.95 else AMBER if spi is not None and spi >= 0.8 else RED
            card = tk.Frame(self.ctr_box, bg=P['bg'], highlightbackground=P['grid'], highlightthickness=1)
            card.pack(fill='x', pady=4, ipadx=6, ipady=3)
            tk.Label(card, text=f"{c['contractor']}  ·  {c['package']}", bg=P['bg'], fg=P['fg'], font=('Segoe UI', 10, 'bold')).grid(row=0, column=0, sticky='w', padx=6)
            arrow = ''
            if b and b['spi'] is not None and spi is not None:
                arrow = ' ▲' if spi > b['spi'] + 0.005 else ' ▼' if spi < b['spi'] - 0.005 else ' ▶'
            tk.Label(card, text=(f'SPI {spi:.2f}' if spi is not None else 'SPI -') + arrow, bg=P['bg'], fg=col,
                     font=('Segoe UI', 16, 'bold')).grid(row=0, column=1, rowspan=2, sticky='e', padx=8)
            fmt = (lambda v: f'{v:.2%}') if n['basis'] == 'Pct' else (lambda v: f'{v:,.0f}')
            sub = f"{n['week']}  ({T.jalali(n['date'])})   plan {fmt(n['plan']) if n['plan'] is not None else '-'} / actual {fmt(n['actual']) if n['actual'] is not None else '-'}"
            if b and b['spi'] is not None:
                sub += f"\nweek before: SPI {b['spi']:.2f}"
            if c['manpower']:
                sub += f"     manpower today {c['manpower']:,.0f}"
            tk.Label(card, text=sub, bg=P['bg'], fg=P['axis'], font=('Segoe UI', 8), justify='left').grid(row=1, column=0, sticky='w', padx=6)
            card.columnconfigure(0, weight=1)

    # ------------------------------------------------------------------ Export tab
    def show_export(self):
        self.nb.select(self.tab_exp)

    def build_export_tab(self):
        pw = ttk.PanedWindow(self.tab_exp, orient='horizontal')
        pw.pack(fill='both', expand=True, padx=6, pady=6)
        left = ttk.LabelFrame(pw, text=' Your files for a date or a date range ', padding=6)
        right = ttk.Frame(pw)
        pw.add(left, weight=3)
        pw.add(right, weight=2)
        self.exp_panel = ExportPanel(left, self)
        self.exp_panel.pack(fill='both', expand=True)

        tf = ttk.LabelFrame(right, text=' Templates in the database ', padding=6)
        tf.pack(fill='both', expand=True)
        ttk.Label(tf, text='Your file layouts kept inside the database: every sheet, formula, format, column width and macro. '
                           'Exports rebuild the file from here - no template file needed. The current one of each kind (✔) is used.',
                  wraplength=430, justify='left', foreground='#555').pack(anchor='w')
        self.t_tpl = self.make_table(tf, (('ID', 40), ('Kind', 90), ('Name', 170), ('Sheets', 55), ('Formulas', 75), ('Saved', 120), ('Current', 60)), 7)
        b1 = ttk.Frame(tf)
        b1.pack(fill='x', pady=4)
        ttk.Button(b1, text='Save a file as template ...', command=self.tpl_save).pack(side='left', padx=2)
        ttk.Button(b1, text='Use this one', command=self.tpl_current).pack(side='left', padx=2)
        ttk.Button(b1, text='Rebuild as a file ...', command=self.tpl_rebuild).pack(side='left', padx=2)
        b2 = ttk.Frame(tf)
        b2.pack(fill='x')
        ttk.Button(b2, text='Show its formulas ...', command=self.tpl_formulas).pack(side='left', padx=2)
        ttk.Button(b2, text='Delete', command=self.tpl_delete).pack(side='left', padx=2)
        ttk.Button(b2, text='↻', width=3, command=self.tpl_refresh).pack(side='right', padx=2)

        of = ttk.LabelFrame(right, text=' Other exports ', padding=6)
        of.pack(fill='x', pady=(6, 0))
        for text, cmd, help_ in (('Look-ahead / compare / quality / history', lambda: self.nb.select(self.tab_ana), 'Analysis tab - every table there has Export to Excel.'),):
            r = ttk.Frame(of)
            r.pack(fill='x', pady=2)
            ttk.Button(r, text=text, command=cmd, width=34).pack(side='left')
            ttk.Label(r, text=help_, foreground='#555').pack(side='left', padx=6)
        r = ttk.Frame(of)
        r.pack(fill='x', pady=2)
        ttk.Button(r, text='Back up the whole database ...', command=lambda: BackupDialog(self), width=34).pack(side='left')
        ttk.Label(r, text='One .bak file with everything (to restore on SQL Server).', foreground='#555').pack(side='left', padx=6)
        self.nb.bind('<<NotebookTabChanged>>', lambda e: self.tpl_refresh() if self.nb.select() == str(self.tab_exp) else None, add='+')

    def tpl_refresh(self):
        import template_export as TE
        self.bg(TE.list_templates, self._tpl_fill)

    def _tpl_fill(self, r):
        if isinstance(r, Exception):
            return
        self.fill_tree(self.t_tpl, [(x[0], x[1], x[2], x[4], f'{int(x[5] or 0):,}', x[6], '✔' if x[8] == '1' else '') for x in r])

    def _tpl_sel(self):
        sel = self.t_tpl.selection()
        if not sel:
            messagebox.showinfo('Templates', 'Select a template in the list first.')
            return None
        return int(self.t_tpl.item(sel[0], 'values')[0])

    def tpl_save(self):
        p = filedialog.askopenfilename(title='Excel file to keep as a template', filetypes=[('Excel', '*.xlsx *.xlsm')],
                                       initialdir=self.settings.get('last_folder') or None)
        if not p:
            return
        kinds = [k for k, _ in T.EXPORT_KINDS if k != 'SixM'] + ['Other']
        guess = parsers.detect(os.path.basename(p)) or 'Other'
        d = tk.Toplevel(self)
        d.title('Save as template')
        d.transient(self)
        ttk.Label(d, text=os.path.basename(p), font=('Segoe UI', 10, 'bold')).grid(row=0, column=0, columnspan=2, sticky='w', padx=10, pady=8)
        ttk.Label(d, text='Kind:').grid(row=1, column=0, sticky='w', padx=10)
        vk = tk.StringVar(value=guess if guess in kinds else 'Other')
        ttk.Combobox(d, textvariable=vk, values=kinds, state='readonly', width=20).grid(row=1, column=1, sticky='w', padx=6)
        ttk.Label(d, text='Name:').grid(row=2, column=0, sticky='w', padx=10, pady=4)
        vn = tk.StringVar(value=os.path.splitext(os.path.basename(p))[0])
        ttk.Entry(d, textvariable=vn, width=40).grid(row=2, column=1, sticky='w', padx=6)
        vc = tk.BooleanVar(value=True)
        ttk.Checkbutton(d, text='use it for exports of this kind from now on', variable=vc).grid(row=3, column=1, sticky='w', padx=6)

        def go():
            k, n, c = vk.get(), vn.get().strip() or os.path.basename(p), vc.get()
            d.destroy()
            self.exp_panel.log(f'saving {os.path.basename(p)} into the database as a {k} template ...')
            import template_export as TE
            self.bg(lambda: TE.store_template(p, k, n, log=lambda m: self.q.put(('call', self.exp_panel.log, (m,))), make_current=c),
                    lambda r: (self.exp_panel.log(f'FAILED: {r}') if isinstance(r, Exception) else None, self.tpl_refresh()))
        ttk.Button(d, text='Save into the database', command=go).grid(row=4, column=1, sticky='w', padx=6, pady=10)

    def tpl_current(self):
        tid = self._tpl_sel()
        if tid:
            import template_export as TE
            self.bg(TE.set_current, lambda r: self.tpl_refresh(), tid)

    def tpl_rebuild(self):
        tid = self._tpl_sel()
        if not tid:
            return
        vals = self.t_tpl.item(self.t_tpl.selection()[0], 'values')
        import template_export as TE
        ext = (TE.current_template(vals[1]) or (0, '.xlsx'))[1] if vals[6] else '.xlsm' if 'PMS' in vals[2] else '.xlsx'
        r = db.query(f"SELECT FileExt FROM tpl.Template WHERE TemplateID = {tid}")
        ext = r[0][0] if r else ext
        p = filedialog.asksaveasfilename(defaultextension=ext, initialfile=f'{vals[2]}{ext}', filetypes=[('Excel', '*' + ext)])
        if p:
            self.bg(TE.rebuild_template, lambda r: (self.exp_panel.log(f'template #{tid} rebuilt from the database: {p}'), os.startfile(os.path.dirname(p)))
                    if not isinstance(r, Exception) else self.exp_panel.log(f'FAILED: {r}'), tid, p)

    def tpl_delete(self):
        tid = self._tpl_sel()
        if tid and messagebox.askyesno('Delete template', f'Delete template #{tid} from the database?\n(the files exported with it stay)'):
            import template_export as TE
            self.bg(TE.delete_template, lambda r: self.tpl_refresh(), tid)

    def tpl_formulas(self):
        tid = self._tpl_sel()
        if tid:
            FormulaDialog(self, tid)

    # ------------------------------------------------------------------ Analysis tab: look-ahead, compare, quality, history
    def build_analysis_tab(self):
        nb = ttk.Notebook(self.tab_ana)
        nb.pack(fill='both', expand=True, padx=6, pady=6)
        self.ana_nb = nb
        pages = {}
        for key, title in (('la', 'Look-ahead'), ('cmp', 'Compare two days'), ('q', 'Data quality'), ('h', 'History')):
            pages[key] = ttk.Frame(nb)
            nb.add(pages[key], text=f' {title} ')
        self.ana_loaded = set()

        # look-ahead
        f = pages['la']
        bar = ttk.Frame(f)
        bar.pack(fill='x', pady=4)
        ttk.Label(bar, text='Activities planned to start or finish in the next').pack(side='left', padx=4)
        self.v_la_days = tk.StringVar(value='14')
        cb = ttk.Combobox(bar, textvariable=self.v_la_days, values=['7', '14', '30', '60'], width=4, state='readonly')
        cb.pack(side='left')
        cb.bind('<<ComboboxSelected>>', lambda e: self.load_la())
        ttk.Label(bar, text='days, plus those that should have started and have not.').pack(side='left', padx=4)
        self.v_la_flag = tk.StringVar(value='All')
        ttk.Label(bar, text='   Show:').pack(side='left')
        cb2 = ttk.Combobox(bar, textvariable=self.v_la_flag, values=['All', 'late start', 'finish due', 'starts soon', 'in progress', 'done'], width=12, state='readonly')
        cb2.pack(side='left', padx=4)
        cb2.bind('<<ComboboxSelected>>', lambda e: self.fill_la())
        ttk.Button(bar, text='Export to Excel ...', command=lambda: self.tree_to_excel(self.t_la, 'Look-ahead')).pack(side='right', padx=4)
        self.v_la_info = tk.StringVar()
        ttk.Label(f, textvariable=self.v_la_info, foreground='#555').pack(anchor='w', padx=6)
        self.t_la = self.make_table(f, (('Status', 95), ('Activity ID', 150), ('Activity', 300), ('Unit', 50), ('Discipline', 110),
                                        ('Contractor', 110), ('Plan start', 140), ('Plan finish', 140), ('Actual %', 70), ('Plan %', 70)), 20)
        for tag, col in (('late start', RED), ('finish due', AMBER), ('done', GREEN)):
            self.t_la.tag_configure(tag, foreground=col)

        # compare two days
        f = pages['cmp']
        bar = ttk.Frame(f)
        bar.pack(fill='x', pady=4)
        ttk.Label(bar, text='From').pack(side='left', padx=4)
        self.v_cmp_a, self.v_cmp_b = tk.StringVar(), tk.StringVar()
        self.cb_a = ttk.Combobox(bar, textvariable=self.v_cmp_a, width=26, state='readonly')
        self.cb_a.pack(side='left')
        ttk.Label(bar, text='to').pack(side='left', padx=4)
        self.cb_b = ttk.Combobox(bar, textvariable=self.v_cmp_b, width=26, state='readonly')
        self.cb_b.pack(side='left')
        ttk.Button(bar, text='📅', width=3, command=self.pick_cmp).pack(side='left', padx=(4, 0))
        self.v_cmp_leaf = tk.BooleanVar(value=True)
        ttk.Checkbutton(bar, text='lowest level only', variable=self.v_cmp_leaf).pack(side='left', padx=8)
        ttk.Button(bar, text='Compare', command=self.load_cmp).pack(side='left', padx=4)
        ttk.Button(bar, text='Export to Excel ...', command=lambda: self.tree_to_excel(self.t_cmp, 'Compare')).pack(side='right', padx=4)
        self.v_cmp_info = tk.StringVar(value='Pick two days and press Compare.')
        ttk.Label(f, textvariable=self.v_cmp_info, foreground='#555').pack(anchor='w', padx=6)
        self.t_cmp = self.make_table(f, (('Activity ID', 150), ('Activity', 290), ('Unit', 50), ('Level', 45), ('Actual from', 80), ('Actual to', 80),
                                         ('Change', 75), ('Plan %', 70), ('Variance', 75), ('Weighted change', 105), ('Note', 90)), 20)
        self.t_cmp.tag_configure('newdelay', foreground=RED)
        self.t_cmp.tag_configure('down', foreground=AMBER)

        # data quality
        f = pages['q']
        bar = ttk.Frame(f)
        bar.pack(fill='x', pady=4)
        ttk.Label(bar, text='File:').pack(side='left', padx=4)
        self.v_q = tk.StringVar()
        self.cb_q = ttk.Combobox(bar, textvariable=self.v_q, width=70, state='readonly')
        self.cb_q.pack(side='left')
        self.cb_q.bind('<<ComboboxSelected>>', lambda e: self.load_q())
        ttk.Button(bar, text='Export error cells to Excel ...', command=lambda: self.tree_to_excel(self.t_qc, 'Error cells')).pack(side='right', padx=4)
        self.v_q_info = tk.StringVar()
        ttk.Label(f, textvariable=self.v_q_info, foreground='#555', wraplength=1100, justify='left').pack(anchor='w', padx=6)
        ttk.Label(f, text='Checks', font=('Segoe UI', 9, 'bold')).pack(anchor='w', padx=6)
        self.t_qk = self.make_table(f, (('Check', 260), ('Status', 70), ('Expected', 140), ('Found', 140), ('Detail', 420)), 7)
        self.t_qk.tag_configure('Error', foreground=RED)
        self.t_qk.tag_configure('Warning', foreground=AMBER)
        ttk.Label(f, text='Error cells (#REF!, #N/A, #DIV/0! ...) - send these to whoever keeps the file', font=('Segoe UI', 9, 'bold')).pack(anchor='w', padx=6)
        self.t_qc = self.make_table(f, (('Sheet', 160), ('Cell', 80), ('Error', 80), ('Formula', 700)), 10)

        # history
        f = pages['h']
        bar = ttk.Frame(f)
        bar.pack(fill='x', pady=4)
        self.v_h_who, self.v_h_kind, self.v_h_text = tk.StringVar(value='Everyone'), tk.StringVar(value='All'), tk.StringVar()
        ttk.Label(bar, text='Who:').pack(side='left', padx=4)
        self.cb_hw = ttk.Combobox(bar, textvariable=self.v_h_who, width=24, state='readonly')
        self.cb_hw.pack(side='left')
        ttk.Label(bar, text='Kind:').pack(side='left', padx=4)
        self.cb_hk = ttk.Combobox(bar, textvariable=self.v_h_kind, width=16, state='readonly')
        self.cb_hk.pack(side='left')
        ttk.Label(bar, text='Text:').pack(side='left', padx=4)
        e = ttk.Entry(bar, textvariable=self.v_h_text, width=24)
        e.pack(side='left')
        for w in (self.cb_hw, self.cb_hk):
            w.bind('<<ComboboxSelected>>', lambda ev: self.fill_h())
        e.bind('<KeyRelease>', lambda ev: self.fill_h())
        self.h_range = None
        self.v_h_when = tk.StringVar(value='all dates')
        ttk.Label(bar, text='When:').pack(side='left', padx=(10, 4))
        ttk.Button(bar, text='📅', width=3, command=self.pick_h).pack(side='left')
        ttk.Label(bar, textvariable=self.v_h_when).pack(side='left', padx=4)
        ttk.Button(bar, text='✕', width=2, command=lambda: self._h_range(None, None)).pack(side='left')
        ttk.Button(bar, text='↻ Refresh', command=self.load_h).pack(side='right', padx=4)
        self.v_h_info = tk.StringVar()
        ttk.Label(f, textvariable=self.v_h_info, foreground='#555').pack(anchor='w', padx=6)
        self.t_h = self.make_table(f, (('When', 130), ('Who', 160), ('Kind', 130), ('Date / table', 260), ('File', 380), ('Detail', 90)), 22)

        loaders = {0: self.load_la, 1: self.load_cmp_dates, 2: self.load_q_files, 3: self.load_h}

        def on_sub(e=None):
            i = nb.index(nb.select())
            if i not in self.ana_loaded:
                self.ana_loaded.add(i)
                loaders[i]()
        nb.bind('<<NotebookTabChanged>>', on_sub)
        self.nb.bind('<<NotebookTabChanged>>', lambda e: on_sub() if self.nb.select() == str(self.tab_ana) else None, add='+')

    def bg(self, fn, done, *args):
        """run fn(*args) in the background and done(result) in the window"""
        def work():
            try:
                r = fn(*args)
            except Exception as e:
                r = e
            self.q.put(('call', done, (r,)))
        threading.Thread(target=work, daemon=True).start()

    @staticmethod
    def fill_tree(t, rows, tags=None):
        t.delete(*t.get_children())
        for i, r in enumerate(rows):
            t.insert('', 'end', values=r, tags=(tags[i],) if tags and tags[i] else ())
        stripe(t)

    def tree_to_excel(self, t, name):
        cols = [t.heading(c, 'text') for c in t['columns']]
        rows = [t.item(i, 'values') for i in t.get_children()]
        if not rows:
            messagebox.showinfo('Export', 'Nothing to export yet.')
            return
        p = filedialog.asksaveasfilename(defaultextension='.xlsx', initialfile=f'{name} {dt.date.today()}.xlsx',
                                         initialdir=self.settings.get('export_folder') or None, filetypes=[('Excel', '*.xlsx')])
        if not p:
            return
        T.rows_to_xlsx(p, name, cols, rows)
        self.msg(f'saved {len(rows)} rows to {p}', 'ok')
        os.startfile(p)

    # look-ahead
    def load_la(self):
        self.v_la_info.set('reading ...')
        self.bg(T.lookahead, self._la, int(self.v_la_days.get()))

    def _la(self, r):
        if isinstance(r, Exception):
            self.v_la_info.set(f'could not read: {r}')
            return
        self.la_rows = r
        self.fill_la()

    def fill_la(self):
        rows = [x for x in getattr(self, 'la_rows', []) if self.v_la_flag.get() in ('All', x['flag'])]
        n = {}
        for x in getattr(self, 'la_rows', []):
            n[x['flag']] = n.get(x['flag'], 0) + 1
        asof = self.la_rows[0]['asof'] if getattr(self, 'la_rows', None) else ''
        self.v_la_info.set(f'As of the newest daily file ({T.both(asof)}): ' + ', '.join(f'{v} {k}' for k, v in n.items()) +
                           '.   Red = should have started, amber = finish is due and not 100 %.')
        pct = lambda v: '' if v is None else f'{v:.0%}'
        self.fill_tree(self.t_la, [(x['flag'], x['id'], x['name'], x['unit'], x['disc'], x['contractor'], T.both(x['start']),
                                    T.both(x['finish']), pct(x['actual']), pct(x['plan'])) for x in rows], [x['flag'] for x in rows])

    # compare two days
    def load_cmp_dates(self):
        self.bg(lambda: T.daily_snapshots(5000), self._cmp_dates)

    def _cmp_dates(self, r):
        if isinstance(r, Exception):
            self.v_cmp_info.set(f'could not read: {r}')
            return
        self.cmp_snaps = {f'{T.both(d)}  (#{sid})': sid for sid, d in r}
        self.cmp_days = [(dt.date.fromisoformat(d), lab) for (sid, d), lab in zip(r, self.cmp_snaps)]     # newest first
        vals = list(self.cmp_snaps)
        self.cb_a.configure(values=vals)
        self.cb_b.configure(values=vals)
        if vals:
            self.v_cmp_b.set(vals[0])
            self.v_cmp_a.set(vals[min(7, len(vals) - 1)])
            self.load_cmp()

    def pick_cmp(self):
        """Compare two days: pick From / To on the calendar; each goes to the daily file of that day (or the one before)"""
        days = getattr(self, 'cmp_days', [])
        if not days:
            return
        when = {lab: d for d, lab in days}
        a, b = when.get(self.v_cmp_a.get()), when.get(self.v_cmp_b.get())

        def snap(d):
            return next((lab for x, lab in days if x <= d), days[-1][1])

        def done(x, y):
            self.v_cmp_a.set(snap(x))
            self.v_cmp_b.set(snap(y))
            self.load_cmp()
        open_picker(self, a, b, done, range_mode=True, title='Compare: pick the two days (From and To)')

    def pick_h(self):
        a, b = self.h_range or (None, None)
        open_picker(self, a, b, self._h_range, range_mode=True, title='History: loads made between')

    def _h_range(self, a, b):
        self.h_range = (a, b) if a else None
        self.v_h_when.set('all dates' if not a else (T.jalali(a) if a == b else f'{T.jalali(a)} → {T.jalali(b)}'))
        self.fill_h()

    def load_cmp(self):
        a, b = self.cmp_snaps.get(self.v_cmp_a.get()), self.cmp_snaps.get(self.v_cmp_b.get())
        if not a or not b:
            return
        if a == b:
            self.v_cmp_info.set('pick two different days')
            return
        if a > b:
            a, b = b, a
        self.v_cmp_info.set('comparing ...')
        self.bg(T.compare_days, self._cmp, a, b, self.v_cmp_leaf.get())

    def _cmp(self, r):
        if isinstance(r, Exception):
            self.v_cmp_info.set(f'could not compare: {r}')
            return
        up = sum(1 for x in r if x['delta'] > 0)
        down = sum(1 for x in r if x['delta'] < 0)
        nd = sum(1 for x in r if x['new_delay'])
        tot = sum(x['wdelta'] for x in r)
        self.v_cmp_info.set(f'{len(r)} activities changed: {up} moved forward, {down} went back, {nd} new delays (red).   '
                            f'Weighted progress of these: {tot:+.3%} of the project.')
        pct = lambda v: '' if v is None else f'{v:.1%}'
        rows, tags = [], []
        for x in r:
            note = 'new delay' if x['new_delay'] else 'went back' if x['delta'] < 0 else ''
            rows.append((x['id'], x['name'], x['unit'], x['lvl'], pct(x['a0']), pct(x['a1']), f"{x['delta']:+.1%}", pct(x['plan']),
                         '' if x['var'] is None else f"{x['var']:+.1%}", f"{x['wdelta']:+.4%}", note))
            tags.append('newdelay' if x['new_delay'] else 'down' if x['delta'] < 0 else None)
        self.fill_tree(self.t_cmp, rows, tags)

    # data quality
    def load_q_files(self):
        self.bg(T.quality_files, self._q_files)

    def _q_files(self, r):
        if isinstance(r, Exception):
            self.v_q_info.set(f'could not read: {r}')
            return
        self.q_files = {f'{k}  {T.both(d)}  -  {fn}  (#{sid})': sid for sid, k, d, fn in r}
        vals = list(self.q_files)
        self.cb_q.configure(values=vals)
        if vals:
            daily = next((v for v in vals if v.startswith('DailyPMS')), vals[0])
            self.v_q.set(daily)
            self.load_q()

    def load_q(self):
        sid = self.q_files.get(self.v_q.get())
        if sid:
            self.v_q_info.set('reading ...')
            self.bg(T.quality, self._q, sid)

    def _q(self, r):
        if isinstance(r, Exception):
            self.v_q_info.set(f'could not read: {r}')
            return
        checks, cells, trend = r
        ne = sum(1 for c in checks if c[1] == 'Error')
        nw = sum(1 for c in checks if c[1] == 'Warning')
        kinds = {}
        for c in cells:
            kinds[c[2]] = kinds.get(c[2], 0) + 1
        self.v_q_info.set(f'{ne} check error(s), {nw} warning(s), {len(cells)} error cells (' + ', '.join(f'{v} {k}' for k, v in kinds.items()) +
                          ').   Error cells in the newest files of this kind: ' + '  '.join(f'{T.jalali(d)[5:]}: {n}' for d, _, n in trend[:10]))
        self.fill_tree(self.t_qk, [tuple(c) for c in checks], [c[1] for c in checks])
        self.fill_tree(self.t_qc, [tuple(c) for c in cells[:5000]])

    # history
    def load_h(self):
        self.v_h_info.set('reading ...')
        self.bg(lambda: T.history(5000), self._h)

    def _h(self, r):
        if isinstance(r, Exception):
            self.v_h_info.set(f'could not read: {r}')
            return
        self.h_rows = r
        self.cb_hw.configure(values=['Everyone'] + sorted({x[1] for x in r}))
        self.cb_hk.configure(values=['All'] + sorted({x[2] for x in r}))
        self.fill_h()

    def fill_h(self):
        who, kind, txt = self.v_h_who.get(), self.v_h_kind.get(), self.v_h_text.get().strip().lower()
        lo, hi = (str(self.h_range[0]), str(self.h_range[1])) if getattr(self, 'h_range', None) else ('', '9999')
        rows = [x for x in getattr(self, 'h_rows', []) if (who == 'Everyone' or x[1] == who) and (kind == 'All' or x[2] == kind)
                and (not txt or txt in ' '.join(map(str, x)).lower()) and lo <= str(x[0])[:10] <= hi]
        people = {}
        for x in rows:
            people[x[1]] = people.get(x[1], 0) + 1
        self.v_h_info.set(f'{len(rows)} loads shown (newest 5000 of each kind).   ' + ', '.join(f'{k.split(chr(92))[-1]}: {v}' for k, v in people.items()))
        self.fill_tree(self.t_h, rows)

    # ------------------------------------------------------------------ look: language + theme
    def switch_phase(self, new):
        """Phase 1 <-> Phase 2: saved in the settings, then the app restarts on the other database (nothing is mixed)"""
        if new == phase.PHASE or new not in phase.PHASES:
            return
        back = lambda: (self.v_phase.set(phase.PHASE), self.v_phase_box.set(PHASE_CHOICES[phase.PHASE]))
        if self.running:
            messagebox.showinfo('Busy', 'An import is running - change the phase after it finishes.')
            return back()
        if self.jobs and not messagebox.askyesno('Change phase', f'{len(self.jobs)} file(s) in the list are cleared. '
                                                 f'Switch to {phase.PHASES[new]["label"]}?'):
            return back()
        self.store_settings()
        s = T.load_settings()
        s['phase'] = new
        T.save_settings(s)
        env = dict(os.environ, PPC_PHASE=new)
        self.relaunch(env)

    def switch_look(self):
        if (self.v_lang.get(), self.v_theme.get()) == (self.settings.get('lang', 'en'), self.settings.get('theme', 'light')):
            return
        if self.running:
            messagebox.showinfo('Busy', 'An import is running - change the look after it finishes.')
            self.v_lang.set(self.settings.get('lang', 'en'))
            self.v_theme.set(self.settings.get('theme', 'light'))
            return
        self.settings['lang'], self.settings['theme'] = self.v_lang.get(), self.v_theme.get()
        self.store_settings()
        # restart the window so every part is drawn in the new language / colours
        self.relaunch()

    def apply_theme(self):
        if self.settings.get('theme') != 'dark':
            return
        BG, BG2, FG, MUT, ACC = '#0f1c30', '#15253f', '#e6e6e6', '#9aa4ad', '#4aa3ff'
        s = ttk.Style(self)
        s.theme_use('clam')
        s.configure('.', background=BG, foreground=FG, fieldbackground=BG2, bordercolor='#28426a', lightcolor=BG2, darkcolor=BG,
                    troughcolor=BG2, selectbackground=TEAL, selectforeground='white', insertcolor=FG)
        s.configure('TButton', background=BG2, foreground=FG, padding=5)
        s.map('TButton', background=[('active', '#1f3a60'), ('disabled', BG)], foreground=[('disabled', '#666')])
        s.configure('Big.TButton', font=('Segoe UI', 11, 'bold'), padding=8)
        s.configure('TNotebook', background=BG)
        s.configure('TNotebook.Tab', background=BG2, foreground=MUT, font=('Segoe UI', 10), padding=(9, 5))
        s.map('TNotebook.Tab', background=[('selected', BG)], foreground=[('selected', ACC)])
        s.configure('Treeview', background=BG2, fieldbackground=BG2, foreground=FG, rowheight=24, font=('Segoe UI', 9))
        s.configure('Treeview.Heading', background=BG, foreground=ACC, font=('Segoe UI', 9, 'bold'))
        s.map('Treeview', background=[('selected', TEAL)], foreground=[('selected', 'white')])
        s.configure('TLabelframe', background=BG)
        s.configure('TLabelframe.Label', background=BG, foreground=ACC)
        s.configure('Card.TLabelframe.Label', background=BG, foreground=ACC, font=('Segoe UI', 10, 'bold'))
        s.configure('TCheckbutton', background=BG, foreground=FG)
        s.configure('TRadiobutton', background=BG, foreground=FG)
        s.configure('TEntry', fieldbackground=BG2, foreground=FG)
        s.configure('TCombobox', fieldbackground=BG2, foreground=FG)
        s.configure('TProgressbar', background=TEAL)
        self.configure(bg=BG)

        def walk(w):
            for ch in w.winfo_children():
                cls = ch.winfo_class()
                try:
                    if cls in ('Frame', 'Label', 'Canvas'):
                        bg = str(ch.cget('bg')).lower()
                        if bg in ('white', '#ffffff', 'systembuttonface', '#f0f0f0', '#d9d9d9'):
                            ch.configure(bg=BG)
                        if cls == 'Label':
                            fg = str(ch.cget('fg')).lower()
                            if fg in ('#333', '#333333', 'black', 'systembuttontext', '#555', '#666', '#777'):
                                ch.configure(fg=MUT if fg in ('#555', '#666', '#777') else FG)
                            elif fg == TEAL.lower():
                                ch.configure(fg=ACC)
                    elif cls == 'Text':
                        ch.configure(bg=BG2, fg=FG, insertbackground=FG)
                except tk.TclError:
                    pass
                walk(ch)
        walk(self)
        ODD_BG[0] = '#262c32'
        s.map('TCombobox', fieldbackground=[('readonly', BG2)], foreground=[('readonly', FG)], selectbackground=[('readonly', BG2)], selectforeground=[('readonly', FG)])
        self.option_add('*TCombobox*Listbox.background', BG2)
        self.option_add('*TCombobox*Listbox.foreground', FG)

        def zebra(w):
            for ch in w.winfo_children():
                if ch.winfo_class() == 'Treeview':
                    ch.tag_configure('odd', background=ODD_BG[0])
                zebra(ch)
        zebra(self)

    def tr(self, s):
        return FA.get(s, s) if self.settings.get('lang') == 'fa' else s

    def apply_lang(self):
        """Persian interface: the labels, buttons, tabs, menus and table titles that have a translation in FA"""
        if self.settings.get('lang') != 'fa':
            return
        try:      # 2026-11-24: Persian of ✨ Insights / documents / reports (ui_look.FA_UI) + Vazirmatn font
            import ui_look
            ui_look.merge(FA)
            ui_look.fa_styles(self)
        except Exception as e:
            print('ui_look:', e)

        def fa(text):
            t = str(text)
            core = t.strip()
            if core in FA:
                return t.replace(core, FA[core])
            # icon + text ('★ Add ...'): translate the text part
            if len(core) > 2 and core[1] == ' ' and core[2:] in FA:
                return t.replace(core[2:], FA[core[2:]])
            return None

        def walk(w):
            for ch in w.winfo_children():
                try:
                    if 'text' in ch.keys():
                        n = fa(ch.cget('text'))
                        if n:
                            ch.configure(text=n)
                    if isinstance(ch, ttk.Treeview):
                        for col in ch['columns']:
                            n = fa(ch.heading(col, 'text'))
                            if n:
                                ch.heading(col, text=n)
                    if isinstance(ch, ttk.Notebook):
                        for tab in ch.tabs():
                            n = fa(ch.tab(tab, 'text'))
                            if n:
                                ch.tab(tab, text=n)
                except tk.TclError:
                    pass
                walk(ch)
        walk(self)
        m = self.nametowidget(self.cget('menu'))
        self._fa_menu(m)
        try:
            import ui_look
            ui_look.translate(self)
        except Exception as e:
            print('ui_look:', e)

    def _fa_menu(self, m):
        try:
            last = m.index('end')
        except tk.TclError:
            return
        for i in range(0, (last or 0) + 1):
            try:
                if m.type(i) in ('command', 'cascade', 'radiobutton', 'checkbutton'):
                    lab = m.entrycget(i, 'label')
                    if lab in FA:
                        m.entryconfigure(i, label=FA[lab])
                    if m.type(i) == 'cascade':
                        self._fa_menu(self.nametowidget(m.entrycget(i, 'menu')))
            except tk.TclError:
                pass

    def switch_sidebar(self):
        self.settings['sidebar'] = bool(self.v_side.get())
        self.store_settings()
        if messagebox.askyesno('Tabs', 'The tabs move after a restart of the app. Restart now?'):
            self.relaunch()

    def home_load_new(self):
        self.nb.select(self.tab_imp)
        self.add_new()

    def set_card(self, key, big, small='', color='#333'):
        if key not in self.cards:
            return
        b, s, stripe = self.cards[key]
        dark = self.settings.get('theme') == 'dark'
        b.configure(text=self.tr(big), fg=('#e6e6e6' if dark else '#333') if color == '#333' else color)
        s.configure(text=small)
        stripe.configure(bg={GREEN: '#2e9e4f', AMBER: '#e0a800', RED: RED}.get(color, TEAL if color == '#333' else color))

    def refresh_home(self):
        self.v_hello.set('Today')
        self.v_hello2.set(T.both(dt.date.today()))

        def work():
            out = {}
            try:
                r = db.query("SELECT SourceType, CONVERT(varchar(10), MAX(DataDate), 23), COUNT(*), "
                             "CONVERT(varchar(16), MAX(LoadedAt), 120) FROM dim.Snapshot GROUP BY SourceType")
                out['types'] = {x[0]: x[1:] for x in r if len(x) == 4}
                out['size'] = db.query("SELECT CAST(SUM(size) * 8 / 1024.0 AS decimal(10,0)) FROM sys.database_files")[0][0]
                out['imp'] = db.query("IF OBJECT_ID('imp.ImportLog') IS NOT NULL SELECT COUNT(DISTINCT TableName), "
                                      "CONVERT(varchar(10), MAX(ImportedAt), 23) FROM imp.ImportLog")
                try:
                    out['sixm'] = db.query("SELECT CONVERT(varchar(10), MAX(_FileDate), 23) FROM imp.SixM_Plan__PMS_Overall")[0][0]
                except Exception:
                    out['sixm'] = ''
                r = db.query("SELECT TOP 1 ProjectActualCum, ProjectPlanCum FROM fact.SiteDaily s JOIN dim.Snapshot d "
                             "ON d.SnapshotID = s.SnapshotID WHERE ProjectActualCum IS NOT NULL ORDER BY d.DataDate DESC")
                out['prog'] = r[0] if r else None
            except Exception as e:
                out['dberr'] = str(e)[:200]
            try:
                if True:        # no scheduled task any more: show who is loading and the newest load into the database
                    r = db.query("SELECT TOP 1 CONVERT(varchar(16), LoadedAt, 120), LoadedBy, SourceType, FileName FROM dim.Snapshot ORDER BY LoadedAt DESC")
                    out['lastload'] = r[0] if r else None
                    out['lock'] = T.db_lock_info()
                else:
                    out['task'] = T.task_info()
            except Exception as e:
                out['task'] = {'error': str(e)}
            out['check'] = T.tail(T.CHECK_FILE, 40)
            try:
                out['lib'] = home_library()
            except Exception as e:
                out['liberr'] = str(e)[:150]
            self.q.put(('call', self._fill_home, (dict(out),)))          # the tiles at once; the Z: scan can take a while
            try:
                pass      # PMS MANAGER: no Z: share to scan
            except Exception as e:
                out['newerr'] = str(e)[:150]
            self.q.put(('call', self._fill_home, (out,)))
        threading.Thread(target=work, daemon=True).start()

    def _fill_home(self, o):
        if o.get('dberr'):
            self.set_card('db', 'Not connected', o['dberr'] + '\nStart the service "SQL Server (DATABASE_POWERBI)".', RED)
            self.dot.configure(fg=RED)
        else:
            t = o.get('types', {})
            n = sum(int(v[1]) for v in t.values())
            self.set_card('db', 'Connected', f'{db.SERVER} / {db.DATABASE}\n{n} files loaded, {o.get("size")} MB'
                          + (f'\n{o["imp"][0][0]} "Other" tables' if o.get('imp') else ''), GREEN)
            self.dot.configure(fg=GREEN)
            d = t.get('DailyPMS')
            if d:
                age = (dt.date.today() - dt.date.fromisoformat(d[0])).days
                prog = ''
                if o.get('prog'):
                    try:
                        a, p = float(o['prog'][0]), float(o['prog'][1])
                        prog = f'\nOverall actual {a:.2%}  /  plan {p:.2%}'
                    except (TypeError, ValueError):
                        pass
                self.set_card('daily', T.jalali(d[0]), f'newest day {d[0]}  ({age} day{"s" if age != 1 else ""} ago)\n'
                              f'{d[1]} days in the database{prog}', GREEN if age <= 2 else AMBER if age <= 5 else RED)
            w = [f'{k[6:] if k.startswith("Weekly") else k}: {T.jalali(v[0])}' for k, v in sorted(t.items())
                 if k in ('WeeklyEHD', 'WeeklyFRJ', 'WeeklySOI', 'Mobilization')]
            newest = max((v[0] for k, v in t.items() if k.startswith('Weekly')), default='')
            self.set_card('weekly', T.jalali(newest) if newest else '-', '   '.join(w) +
                          (f'\n6 Month Plan week: {T.both(o["sixm"])}' if o.get('sixm') else ''), '#333')
        ti = o.get('task') or {}
        if True:
            ll, lk = o.get('lastload'), o.get('lock')
            self.set_card('auto', 'Loading now' if lk else 'Free',
                          (f'{T.db_lock_text(lk)}\n' if lk else 'nobody is loading - you can import\n') +
                          (f'last load {ll[0]} by {ll[1]}\n{ll[2]}: {ll[3][:40]}' if ll else ''), AMBER if lk else GREEN)
        elif ti.get('error'):
            self.set_card('auto', 'Unknown', ti['error'], AMBER)
        else:
            self.set_card('auto', 'OK' if ti.get('ok') else 'Problem', f"last run {ti.get('last_run')}\nnext run {ti.get('next_run')}",
                          GREEN if ti.get('ok') else RED)
        if o.get('newerr'):
            self.set_card('new', '?', o['newerr'], AMBER)
        elif 'new' in o:
            files, waiting, prot = o['new']
            self.set_card('new', f'{len(files)} new file{"s" if len(files) != 1 else ""}',
                          ('\n'.join(os.path.basename(x) for x in files[:3]) + ('\n...' if len(files) > 3 else '') if files
                           else 'everything is loaded') + (f'\n{len(waiting)} open / just saved (wait)' if waiting else ''),
                          AMBER if files else GREEN)
        chk = o.get('check') or []
        warns = [l[6:] for l in chk[1:] if l.startswith(('WARN', 'ERR'))]
        if chk:
            self.set_card('check', f'{len(warns)} warning{"s" if len(warns) != 1 else ""}' if warns else 'All OK',
                          (chk[0].replace('Quick check ', '') + '\n' + '\n'.join(warns[:3])) if warns else chk[0].replace('Quick check ', ''),
                          AMBER if warns else GREEN)
        else:
            self.set_card('check', '-', 'no check run yet')
        L = o.get('lib') or {}
        if o.get('liberr'):
            for k in ('docs', 'inv', 'cnt'):
                self.set_card(k, '?', o['liberr'], AMBER)
        else:
            d = L.get('docs')
            if d:
                self.set_card('docs', f'{d[0]:,} documents', f'{d[1]:,} MOM  ·  {d[2]:,} letters\nnewest {T.both(d[3]) if d[3] else "-"}'
                              + (f'\n{d[4]:,} open action items' if d[4] else ''), AMBER if d[4] else '#333')
            else:
                self.set_card('docs', 'Not loaded', 'Import files > Add folder > 3-MOM & Letter', AMBER)
            v = L.get('inv')
            if v:
                self.set_card('inv', f'{v[0]} invoices', f'newest: {v[1]}\nperiod to {T.both(v[2]) if v[2] else "-"}\n{v[3]:,} lines', '#333')
            else:
                self.set_card('inv', 'Not loaded', 'Import files > Add folder > 2-WPA', AMBER)
            c = L.get('cnt')
            if c:
                late = [p for p, d in c if 3 < (dt.date.today() - dt.date.fromisoformat(d)).days <= 60]
                self.set_card('cnt', f'{len(c)} contractors', '\n'.join(f'{p}: {T.jalali(d)}' for p, d in c[:4])
                              + (f'\n{len(late)} with no report for 3+ days' if late else ''), AMBER if late else GREEN)
            else:
                self.set_card('cnt', 'Not loaded', 'Import files > Add folder > the contractor folder (File > Folders)', AMBER)

    def bind_keys(self):
        k = self.bind_all
        k('<Control-o>', lambda e: self.add_files())
        k('<Control-O>', lambda e: self.add_folder())
        k('<Control-Shift-O>', lambda e: self.add_folder())
        k('<Control-p>', lambda e: self.preview_sel())
        k('<Control-Return>', lambda e: self.start())
        k('<F5>', lambda e: self.refresh_current())

    def refresh_current(self):
        cur = self.nb.select()
        if cur == str(self.tab_home):
            self.refresh_home()
        elif cur == str(self.tab_prog):
            self.refresh_progress()
        elif cur == str(self.tab_auto):
            self.refresh_auto()
        elif cur == str(self.tab_db):
            self.refresh_db()

    def row_menu(self, e):
        iid = self.tree.identify_row(e.y)
        if not iid:
            return
        if iid not in self.tree.selection():
            self.tree.selection_set(iid)
        paths = [j.path for j in map(self.job_of, self.tree.selection()) if j]
        n = f' ({len(paths)})' if len(paths) > 1 else ''
        m = tk.Menu(self, tearoff=0)
        m.add_command(label='Preview ...', command=self.preview_sel)
        m.add_command(label='Settings ...', command=self.edit_sel)
        m.add_separator()
        m.add_command(label='Open the file' + ('s' + n if n else ''), command=lambda: [os.startfile(p) for p in paths])
        # one Explorer window per folder
        m.add_command(label='Open the folder' + ('s' if n else ''), command=lambda: [subprocess.Popen(['explorer', '/select,', p])
                                                                                   for p in {os.path.dirname(p): p for p in paths}.values()])
        m.add_command(label='Copy the path' + ('s' + n if n else ''), command=lambda: (self.clipboard_clear(), self.clipboard_append('\r\n'.join(paths))))
        m.add_separator()
        m.add_command(label='Remove from the list' + n, command=self.remove_sel)
        m.add_command(label='Select all', command=lambda: self.tree.selection_set(self.tree.get_children()))
        m.add_command(label='Clear the list', command=self.clear)
        m.tk_popup(e.x_root, e.y_root)

    def update_summary(self):
        if not self.jobs:
            self.v_summary.set('The list is empty. Add files, or drag files / folders from Explorer onto this window.')
            return
        kinds = {}
        for j in self.jobs:
            k = j.short_kind()
            kinds[k] = kinds.get(k, 0) + 1
        done = sum(j.status in ('loaded', 'checked', 'skipped (already loaded)') for j in self.jobs)
        bad = sum(j.status.startswith('FAILED') for j in self.jobs)
        self.v_summary.set(f'{len(self.jobs)} file(s): ' + ', '.join(f'{v} {k}' for k, v in kinds.items()) +
                           (f'   |   {done} done' if done else '') + (f', {bad} failed' if bad else '') +
                           '      (right-click a row for more; click a column title to sort)')

    # ------------------------------------------------------------------ messages box
    def keep(self, tag):
        f = self.v_filter.get()
        return f == 'All' or (f == 'Problems only' and tag == 'err') or (f == 'Problems + warnings' and tag in ('err', 'warn', 'hint'))

    def refilter(self):
        self.txt.delete('1.0', 'end')
        for line, tag in self.lines:
            if self.keep(tag):
                self.txt.insert('end', line + '\n', (tag,) if tag else ())
        self.txt.see('end')

    def clear_msgs(self):
        self.lines = []
        self.txt.delete('1.0', 'end')
        self.v_counts.set('')

    def copy_msgs(self):
        self.clipboard_clear()
        self.clipboard_append('\n'.join(l for l, t in self.lines if self.keep(t)))
        self.status.set('messages copied - paste them in a mail or chat')

    def save_msgs(self):
        p = filedialog.asksaveasfilename(defaultextension='.txt', initialfile=f'PMS MANAGER Importer messages {dt.datetime.now():%Y-%m-%d %H%M}.txt',
                                         filetypes=[('Text', '*.txt')])
        if p:
            with open(p, 'w', encoding='utf-8') as fh:
                fh.write('\n'.join(l for l, _ in self.lines))

    def build_auto_tab(self):
        f = self.tab_auto
        top = ttk.LabelFrame(f, text='Scheduled task "PPC - Daily PMS load" (every 2 hours, 08:00 - 22:00)')
        top.pack(fill='x', padx=4, pady=6)
        self.v_task = tk.StringVar(value='...')
        self.v_lock2 = tk.StringVar(value='...')
        ttk.Label(top, textvariable=self.v_task, font=('Segoe UI', 10)).grid(row=0, column=0, columnspan=4, sticky='w', padx=6, pady=3)
        ttk.Label(top, text='Load lock:').grid(row=1, column=0, sticky='w', padx=6)
        ttk.Label(top, textvariable=self.v_lock2).grid(row=1, column=1, columnspan=3, sticky='w', padx=6)
        b = ttk.Frame(top)
        b.grid(row=2, column=0, columnspan=4, sticky='w', pady=6)
        ttk.Button(b, text='Refresh', command=self.refresh_auto).pack(side='left', padx=4)
        ttk.Button(b, text='Run the automatic load now', style='Big.TButton', command=self.run_task_now).pack(side='left', padx=4)
        self.btn_clearlock = ttk.Button(b, text='Clear a left-over lock ...', command=self.clear_lock, state='disabled')
        self.btn_clearlock.pack(side='left', padx=4)

        nf = ttk.LabelFrame(f, text='When the scheduled load fails')
        nf.pack(fill='x', padx=4, pady=4)
        ttk.Label(nf, text='A Windows notice pops up, and this window shows a red bar at its next start.  '
                           'Also send a mail through Outlook to (empty = no mail):').grid(row=0, column=0, columnspan=4, sticky='w', padx=6, pady=3)
        self.v_mail = tk.StringVar()
        ttk.Entry(nf, textvariable=self.v_mail, width=45).grid(row=1, column=0, sticky='w', padx=6, pady=3)
        ttk.Button(nf, text='Save', command=self.save_mail).grid(row=1, column=1, padx=4)
        ttk.Button(nf, text='Test Windows notice', command=lambda: threading.Thread(
            target=lambda: T.notify('PMS MANAGER Importer', 'Test notice - problem notices will look like this.'), daemon=True).start()).grid(row=1, column=2, padx=4)
        ttk.Button(nf, text='Send test mail', command=self.test_mail).grid(row=1, column=3, padx=4)

        lf = ttk.LabelFrame(f, text='Last lines of the automatic load log (loads\\daily_load.log)  and the last quick check')
        lf.pack(fill='both', expand=True, padx=4, pady=4)
        self.autotxt = tk.Text(lf, height=20, wrap='none', font=('Consolas', 9))
        ys = ttk.Scrollbar(lf, orient='vertical', command=self.autotxt.yview)
        self.autotxt.configure(yscrollcommand=ys.set)
        self.autotxt.pack(side='left', fill='both', expand=True)
        ys.pack(side='right', fill='y')
        self.autotxt.tag_configure('err', foreground='#c00000')
        self.autotxt.tag_configure('warn', foreground='#a05a00')
        self.autotxt.tag_configure('head', font=('Consolas', 9, 'bold'))
        self.nb.bind('<<NotebookTabChanged>>', lambda e: self.refresh_auto() if self.nb.select() == str(self.tab_auto) else None, add='+')

    def build_db_tab(self):
        f = self.tab_db
        bar = ttk.Frame(f)
        bar.pack(fill='x', pady=6)
        ttk.Button(bar, text='Refresh', command=self.refresh_db).pack(side='left', padx=3)
        ttk.Button(bar, text='Export by date ...', command=self.show_export).pack(side='left', padx=3)
        ttk.Label(bar, text='   Search (file, table, sheet or date - 2026-11-06 or 1405.08.15):').pack(side='left')
        self.v_search = tk.StringVar()
        e = ttk.Entry(bar, textvariable=self.v_search, width=28)
        e.pack(side='left', padx=3)
        e.bind('<Return>', lambda ev: self.do_search())
        ttk.Button(bar, text='Search', command=self.do_search).pack(side='left', padx=3)
        self.db_info = tk.StringVar()
        ttk.Label(f, textvariable=self.db_info, font=('Segoe UI', 9, 'bold'), wraplength=1100).pack(anchor='w', padx=6)

        self.dbnb = ttk.Notebook(f)
        self.dbnb.pack(fill='both', expand=True, padx=4, pady=4)
        p1, p2, p3 = ttk.Frame(self.dbnb), ttk.Frame(self.dbnb), ttk.Frame(self.dbnb)
        self.dbnb.add(p1, text=' Last loaded ')
        self.dbnb.add(p2, text=' Search results ')
        self.dbnb.add(p3, text=' Missing daily days ')
        ttk.Label(p1, text='Last loaded files (daily, weekly, mobilization, cost, P6)').pack(anchor='w', padx=4)
        self.t_snap = self.make_table(p1, (('Type', 110), ('Date (Persian)', 170), ('Contractor', 80), ('File', 400), ('Loaded at', 130), ('ID', 60)), 12)
        ttk.Label(p1, text='Other Excel files (schema imp)').pack(anchor='w', padx=4, pady=(8, 0))
        self.t_imp = self.make_table(p1, (('Table', 300), ('File', 330), ('Sheet', 140), ('Rows', 70), ('Imported at', 130)), 7)
        self.t_search = self.make_table(p2, (('Where', 260), ('Name / file', 420), ('Date / sheet', 170), ('Loaded at', 130), ('Detail', 90)), 20)
        ttk.Label(p3, text='Daily PMS days missing between the first and last loaded day').pack(anchor='w', padx=4, pady=(8, 0))
        self.v_missing = tk.StringVar()
        ttk.Label(p3, textvariable=self.v_missing, wraplength=1100, foreground='#a05a00').pack(anchor='w', padx=8)

    def make_table(self, parent, cols, h):
        fr = ttk.Frame(parent)
        fr.pack(fill='both', expand=True, padx=4)
        t = ttk.Treeview(fr, columns=[c for c, _ in cols], show='headings', height=h)
        for c, w in cols:
            t.heading(c, text=c)
            t.column(c, width=w, anchor='w', minwidth=40)
        fit_columns(t, dict(cols))
        sb = ttk.Scrollbar(fr, orient='vertical', command=t.yview)
        t.configure(yscrollcommand=sb.set)
        t.pack(side='left', fill='both', expand=True)
        sb.pack(side='right', fill='y')
        make_sortable(t)
        return t

    # ------------------------------------------------------------------ settings
    OPT_VARS = ('v_skip', 'v_recurse', 'v_other', 'v_contr')

    def restore_settings(self):
        s = self.settings
        for k in self.OPT_VARS:
            if k in s:
                getattr(self, k).set(bool(s[k]))
        self.v_mail.set(s.get('notify_email', ''))

    def store_settings(self):
        s = T.load_settings()       # keep keys written elsewhere
        s.update({k: bool(getattr(self, k).get()) for k in self.OPT_VARS})
        s['zoomed'] = self.state() == 'zoomed'
        if not s['zoomed']:
            s['geometry'] = self.geometry()
        s['last_folder'] = self.settings.get('last_folder', '')
        s['notify_email'] = self.v_mail.get().strip()
        for k in ('lang', 'theme', 'export_folder', 'share_folder'):      # View menu and folders the app remembered
            if k in self.settings:
                s[k] = self.settings[k]
        T.save_settings(s)
        self.settings = s

    def on_close(self):
        if self.running and not messagebox.askyesno('Import running', 'An import is still running. Close anyway?\n'
                                                    '(the file being loaded now is finished by its own program)'):
            return
        try:
            self.store_settings()
        except Exception:
            pass
        self.destroy()

    def save_mail(self):
        m = self.v_mail.get().strip()
        if m and not re.fullmatch(r'[^@\s;]+@[^@\s;]+\.[^@\s;]+(\s*;\s*[^@\s;]+@[^@\s;]+\.[^@\s;]+)*', m):
            messagebox.showerror('Mail', 'That does not look like a mail address (several: separate with ;).')
            return
        self.store_settings()
        self.msg(f'problem notices: {"mail to " + m if m else "Windows notice only (no mail)"}', 'ok')

    def test_mail(self):
        m = self.v_mail.get().strip()
        if not m:
            messagebox.showinfo('Mail', 'Type an address first.')
            return
        if not messagebox.askyesno('Send test mail', f'Send a test mail through Outlook to {m}?'):
            return

        def work():
            ok, out = T.send_mail(m, 'PMS MANAGER Importer test mail', 'Test: problem notices of the scheduled PPC load will come like this.')
            self.q.put(('log', f'test mail to {m}: ' + ('sent' if ok else f'FAILED {out}')))
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------------ failure banner / lock
    def show_failure(self):
        f = T.last_failure()
        if f:
            self.banner_text.set(f"The scheduled load had a problem at {f.get('at')}: {f.get('summary')}")
            self.banner.pack(fill='x', side='top', before=self.nb)

    def failure_details(self):
        f = T.last_failure() or {}
        messagebox.showinfo('Scheduled load problem', f"{f.get('at')}\n{f.get('summary')}\n\n" + '\n'.join(f.get('lines', [])[-15:]))

    def dismiss_failure(self):
        T.clear_failure()
        self.banner.pack_forget()

    def watch_lock(self):
        def work():
            try:
                self.q.put(('lock', T.lock_info()))
                self.q.put(('dblock', T.db_lock_info()))
            except Exception:
                pass
        threading.Thread(target=work, daemon=True).start()
        self.after(20000, self.watch_lock)

    def show_lock(self, li):
        self._li = li
        self._show_locks()

    def _show_locks(self):
        li, dbi = getattr(self, '_li', None), getattr(self, '_dbi', None)
        txt = 'free' if not li else f"{'running' if li['alive'] else 'LEFT OVER'} - {li['who'].split(' (')[0]} since {li['since']:%H:%M}"
        if dbi and not dbi['holder'].endswith('#' + str(os.getpid())):
            txt += '   │   other PC: ' + T.db_lock_text(dbi)
        self.lockvar.set('Load lock: ' + txt)

    def show_dblock(self, dbi):
        self._dbi = dbi
        self._show_locks()
        li = getattr(self, '_li', None)
        self.v_lock2.set(T.lock_text(li) +'      shared lock (all PCs): ' + T.db_lock_text(getattr(self, '_dbi', None)))
        self.btn_clearlock.configure(state='normal' if li and li['stale'] else 'disabled')

    def lock_ok(self, what='load'):
        """True when we may start writing (and then hold the shared lock in the database - release it with
        T.db_lock_release()); offers to clear a left-over lock"""
        if not self.file_lock_ok(what):
            return False
        try:
            got, other = T.db_lock_acquire(f'PMS MANAGER Importer: {what}')
        except Exception as e:
            messagebox.showerror('Database', f'Cannot reach the database to take the shared lock:\n{str(e)[:300]}')
            return False
        if got:
            return True
        i = T.db_lock_info() or other or {}
        if i.get('stale') and (i.get('dead') or messagebox.askyesno('Left-over shared lock', f"{T.db_lock_text(i)} has not reported for {i.get('quiet_min')} minutes.\n\n"
                                                  'It looks left over (PC switched off or crashed). Clear it and continue?')):
            T.db_lock_clear()
            return T.db_lock_acquire(f'PMS MANAGER Importer: {what}')[0]
        if messagebox.askyesno('Another PC is loading', f'{T.db_lock_text(i)} is loading into the database.\n\n'
                               'Two loads at the same time break each other. Only if that PC is not really loading now: '
                               'force the lock open and continue?', default='no'):
            T.db_lock_clear()
            return self.lock_ok(what)
        return False

    def file_lock_ok(self, what='load'):
        li = T.lock_info()
        if not li:
            return True
        if li['alive'] and not li['stale']:
            messagebox.showwarning('A load is running', f'Cannot {what} now: the lock is {T.lock_text(li)}.\n\n'
                                   'Two loads at the same time break each other. Wait until it finishes '
                                   '(the bottom right corner shows when the lock is free).')
            return False
        if li['alive'] is False or messagebox.askyesno('Left-over lock', f'The lock is {T.lock_text(li)}.\n\nThat program is not running any more, '
                               'so the lock is left over (a crash or a stopped load). Clear it and continue?'):
            T.clear_lock()
            return True
        return False

    def clear_lock(self):
        li = T.lock_info()
        if not li:
            self.show_lock(None)
            return
        if not li['stale']:
            messagebox.showinfo('Lock', f'The lock is {T.lock_text(li)} - it is in use, leave it.')
            return
        if messagebox.askyesno('Clear the lock', f'The lock is {T.lock_text(li)}.\nClear it?'):
            T.clear_lock()
            self.msg('left-over lock cleared', 'ok')
            self.show_lock(None)

    # ------------------------------------------------------------------ list handling
    def add_paths(self, paths, quiet=False):
        have = {j.path.lower() for j in self.jobs}
        added = 0
        for p in paths:
            p = os.path.normpath(p)
            n = os.path.basename(p)
            if p.lower() in have or n.startswith('~$'):
                continue
            if not n.lower().endswith(ALL_EXT) and (os.path.splitext(n)[1].lower() in ('.db', '.tmp', '.lnk', '.ini', '') or not os.path.isfile(p)):
                continue          # any other type is welcome (document library); only system / temp files are skipped
            j = Job(p)
            self.jobs.append(j)
            have.add(p.lower())
            self.tree.insert('', 'end', iid=str(id(j)), values=(j.name, j.type_text(), STATUS_ICON.get(j.status, j.status), os.path.dirname(p)))
            added += 1
        if not quiet or added:
            self.msg(f'{added} file(s) added, {len(self.jobs)} in the list')
        stripe(self.tree)
        self.update_summary()
        return added

    def add_files(self):
        ps = filedialog.askopenfilenames(title='Choose files', initialdir=self.settings.get('last_folder') or None,
                                         filetypes=[('All supported', ' '.join('*' + e for e in ALL_EXT)), ('Excel', '*.xlsx *.xlsm *.xlsb *.xls *.csv'),
                                                    ('PowerPoint / Word', '*.pptx *.ppt *.docx *.doc'), ('PDF', '*.pdf'), ('P6', '*.xer'), ('All files', '*.*')])
        if ps:
            self.settings['last_folder'] = os.path.dirname(ps[0])
            self.add_paths(ps)

    def add_lib_folder(self):
        d = filedialog.askdirectory(title='Folder of documents (MOM, letters, invoices, reports, contractor files ...)',
                                    initialdir=self.settings.get('last_folder') or None)
        if d:
            self.add_lib(os.path.normpath(d), os.path.basename(d) or d)

    def add_lib(self, folder, label, special=False):
        if any(j.path.lower() == folder.lower() and isinstance(j, LibJob) for j in self.jobs):
            return
        if not special and not os.path.isdir(folder):
            messagebox.showwarning('Documents', f'The folder is not reachable (is its drive connected?):\n{folder}')
            return
        j = LibJob(folder, 'Documents: ' + label)
        self.jobs.append(j)
        self.tree.insert('', 'end', iid=str(id(j)), values=(j.name, j.type_text(), STATUS_ICON.get(j.status, j.status), folder))
        stripe(self.tree)
        self.update_summary()
        self.msg(f'{label}: added as one row - press Import to read its new and changed files')

    def add_folder(self):
        d = filedialog.askdirectory(title='Choose a folder', initialdir=self.settings.get('last_folder') or None)
        if d:
            self.settings['last_folder'] = d
            d = os.path.normpath(d)
            low = d.lower()
            only_docs = any(f and low.startswith(f.lower()) for i, (lab, f) in enumerate(doc_folders()[:5]) if i != 2)   # MOM, WPA, contractors
            if not only_docs:          # PMS / weekly / 6M / cost ... files as tables
                self.add_paths(self.scan_folder(d))
            if only_docs or self.has_docs(d):      # documents of the folder -> the library (one row, new / changed files only)
                lab = next((lab for lab, f in doc_folders()[:5] if f and low.startswith(f.lower())), '')
                self.add_lib(d, os.path.basename(d) + (f' ({lab})' if lab else ''))

    def has_docs(self, d):
        """True when the folder holds files for the document library (PDF, Word, PowerPoint, pictures, Excel the
        table loader does not know, contractors' files)"""
        doc_ext = ('.pdf', '.docx', '.doc', '.pptx', '.ppt', '.jpg', '.jpeg', '.png', '.tif', '.xlsx', '.xlsm', '.xlsb', '.xls')
        n = 0
        for root, dirs, names in os.walk(d):
            for x in names:
                n += 1
                if x.lower().endswith(doc_ext) and not x.startswith('~$') and not parsers.detect(x):
                    return True
            if n > 20000:
                break
        return False

    def scan_folder(self, d):
        """Same rules as the automatic loads:
        - OLD / Archive folders, 'Copy of ...', '... -Old' and ~$ files are skipped; CONTRACTORS folders unless ticked
        - password-protected files are never loaded
        - known files (daily PMS, weekly DBs, mobilization, cost, P6) are always added; files of the Consortium
          '6 Month Plan' folder and files with a saved rule (generic_rules.json) too; any other file only when ticked
        - of several versions of one table in the same week (or folder), only the newest is added"""
        self.status.set('Looking through the folder ...')
        self.update_idletasks()
        known, other = [], {}
        n_old = n_pw = n_dup = 0
        walker = os.walk(d) if self.v_recurse.get() else [(d, [], os.listdir(d))]
        for root, dirs, names in walker:
            keep = [x for x in dirs if not generic_import.skip_dir(x)]
            n_old += len(dirs) - len(keep)
            if not self.v_contr.get():
                keep = [x for x in keep if x.lower() != 'contractors']   # contractor own files: off unless ticked
            dirs[:] = sorted(keep)
            for n in sorted(names):
                if not n.lower().endswith(ALL_EXT) or n.startswith('~$'):
                    continue
                if generic_import.skip_name(n):
                    n_old += 1
                    continue
                p = os.path.join(root, n)
                if parsers.detect(n) or (not generic_import.rule_for(n) and recognize.loader_kind(p)):
                    known.append(p)
                    continue
                sixm = generic_import.in_6m_folder(p) and n.lower().endswith(('.xlsx', '.xlsm', '.xlsb', '.xls'))
                try:      # heavy lift / remain / holds of a weekly meeting folder: tables like the 6M plan
                    import weekly_6m_load as W6
                    sixm = sixm or bool(n.lower().endswith(('.xlsx', '.xlsm', '.xlsb', '.xls')) and generic_import.meeting_date(p) and W6.topic_of(p))
                except Exception:
                    pass
                if not (self.v_other.get() or sixm or generic_import.rule_for(n)):
                    continue
                if generic_import.is_protected(p):
                    n_pw += 1
                    self.msg(f'skipped (password-protected): {n}', 'warn')
                    continue
                j = Job(p)
                key = (j.file_date or os.path.dirname(p).lower(), j.dataset.lower())
                if key in other:
                    n_dup += 1
                    if generic_import.version_rank(p) <= generic_import.version_rank(other[key]):
                        continue
                other[key] = p
        if phase.IS_P1:
            known, n_copy = p1_one_daily_per_day(known)
            if n_copy:
                self.msg(f'skipped: {n_copy} extra copies of a Phase 1 daily PMS (Employer / Zarei / monthly-report folders)', 'warn')
        out = sorted(known, key=lambda f: (parsers.date_from_name(os.path.basename(f)) or dt.date.min, f))
        out += sorted(other.values(), key=lambda f: (generic_import.meeting_date(f) or dt.date.min, f))
        notes = [f'{n_old} old copies / OLD folders' if n_old else '', f'{n_pw} password-protected' if n_pw else '',
                 f'{n_dup} older versions of the same table and week' if n_dup else '']
        notes = ', '.join(x for x in notes if x)
        if notes:
            self.msg(f'skipped: {notes}', 'warn')
        self.status.set('')
        return out

    def on_drop(self, paths):
        files = []
        for p in paths:
            if os.path.isdir(p):
                files += self.scan_folder(p)
            else:
                files.append(p)
        self.msg(f'dropped {len(paths)} item(s)')
        self.add_paths(files)
        self.nb.select(self.tab_imp)

    def _enable_drop(self):
        try:
            enable_drop(self, self.on_drop)
        except Exception as e:
            self.msg(f'note: drag and drop not available ({e})', 'warn')

    def add_new(self):
        """what the automatic load would pick up now (same rules): new / re-saved daily PMS, weekly DBs, 6M plan"""
        self.status.set("Looking for this week's new files in your folders ...")

        def work():
            try:
                files, waiting, prot = T.new_files()
                self.q.put(('call', self._added_new, (files, waiting, prot)))
            except Exception as e:
                self.q.put(('log', f'FAILED looking for new files: {e}'))
                self.q.put(('status', ''))
        threading.Thread(target=work, daemon=True).start()

    def _added_new(self, files, waiting, prot):
        self.status.set('')
        if waiting:
            self.msg('waiting (open in Excel or saved less than 15 minutes ago): ' + ', '.join(waiting), 'warn')
        if prot:
            self.msg(f'{len(prot)} password-protected file(s) skipped', 'warn')
        if not files:
            self.msg("nothing new - everything of this week is already in the database", 'ok')
            return
        self.add_paths(files)

    def show_missing(self):
        MissingDialog(self)

    def remove_sel(self):
        if self.running:
            return
        sel = set(self.tree.selection())
        self.jobs = [j for j in self.jobs if str(id(j)) not in sel]
        for s in sel:
            self.tree.delete(s)
        stripe(self.tree)
        self.update_summary()

    def clear(self):
        if self.running:
            return
        self.jobs = []
        self.tree.delete(*self.tree.get_children())
        self.update_summary()

    def job_of(self, iid):
        return next((j for j in self.jobs if str(id(j)) == iid), None)

    def set_row(self, j, status=None, tag=None):
        if status:
            j.status = status
        iid = str(id(j))
        odd = ['odd'] if 'odd' in self.tree.item(iid, 'tags') else []
        self.tree.item(iid, values=(j.name, j.type_text(), STATUS_ICON.get(j.status, j.status), os.path.dirname(j.path)),
                       tags=([tag] if tag else []) + odd)
        if status and status != 'running ...':
            self.update_summary()
        if status == 'running ...':
            self.tree.see(iid)

    def selected_job(self):
        sel = self.tree.selection()
        return self.job_of(sel[0]) if sel else None

    def edit_sel(self):
        j = self.selected_job()
        if not j:
            return
        if j.lib:
            messagebox.showinfo('Library file', f'{j.name}\n\n{j.type_text()}.\nIt is listed with its date, number and '
                                'party; Excel contents are kept too. Nothing to set.')
            return
        if os.path.splitext(j.name)[1].lower() in DOC_EXT:
            messagebox.showinfo('PowerPoint / Word', f'{j.name}\n\nAll slide text, tables and chart data go to imp.DocText, '
                                'imp.DocTable and imp.DocChart (one row per text line / cell / chart point). Nothing to set.')
            return
        if j.kind:
            messagebox.showinfo('Known file', f'{j.name}\n\nThis is a {j.type_text()} file. It is read by the main loader; '
                                'there is nothing to set. Use Preview to see what it would load.')
            return
        OtherDialog(self, j)

    def preview_sel(self):
        j = self.selected_job()
        if not j:
            messagebox.showinfo('Preview', 'Select a file in the list first.')
            return
        PreviewDialog(self, j)

    # ------------------------------------------------------------------ running
    def start(self):
        if self.running:
            return
        todo = [j for j in self.jobs if j.status not in ('loaded', 'checked', 'skipped (already loaded)')]
        if not todo:
            messagebox.showinfo('Nothing to do', 'Add files first (or all files in the list are done).')
            return
        asd = self.v_asdate.get().strip()
        if asd:
            try:
                d = T.parse_date(asd)
            except ValueError:
                messagebox.showerror('Date', 'The "load as date" must look like 2026-11-04 or 1405.08.13, or be empty.')
                return
            if not messagebox.askyesno('Load as date', f'Every daily PMS file in this run will be loaded as {T.both(d)}.\nContinue?'):
                return
            asd = d.isoformat()
        if not self.v_dry.get():
            if not self.lock_ok('import'):
                return
            with open(LOCK, 'w') as fh:
                fh.write(f'PMS MANAGER Importer {os.getpid()}')
        self.store_settings()
        self.running = True
        self.stop_flag = False
        self.btn_run.configure(state='disabled')
        self.btn_stop.configure(state='normal')
        self.pbar.configure(maximum=len(todo), value=0)
        opts = dict(dry=self.v_dry.get(), skip=self.v_skip.get(), asdate=asd or None, check=self.v_check.get(),
                    started=dt.datetime.now().replace(microsecond=0))
        threading.Thread(target=self.worker, args=(todo, opts), daemon=True).start()

    def stop(self):
        self.stop_flag = True
        self.msg('Stopping after the current file ...', 'warn')
        try:      # a document-library row stops after its current batch
            from ppc import docindex as _DI
            open(_DI.STOP_FILE, 'w').write('stop')
        except Exception:
            pass

    def worker(self, todo, o):
        ok = bad = 0
        try:
            t0 = time.time()
            for i, j in enumerate(todo, 1):
                el = time.time() - t0
                left = el / (i - 1) * (len(todo) - i + 1) if i > 1 else None
                self.q.put(('progtext', f'{i} / {len(todo)}  -  {j.name[:34]}  -  {int(el // 60)}:{int(el % 60):02d} gone'
                            + (f', about {int(left // 60)}:{int(left % 60):02d} left' if left else '')))
                if self.stop_flag:
                    self.q.put(('row', j, 'not run (stopped)', None))
                    continue
                self.q.put(('row', j, 'running ...', 'run'))
                skipped = [False]

                def on_line(line):
                    if 'already in the database, 0 to load' in line:
                        skipped[0] = True
                    self.q.put(('log', line))
                try:
                    rc, self.proc = run_lines(j.command(o['dry'], o['skip'], o['asdate']), on_line)
                except Exception as e:
                    self.q.put(('log', f'FAILED to start: {e}'))
                    rc = 1
                if rc == 0:
                    ok += 1
                    st = 'skipped (already loaded)' if skipped[0] else ('checked' if o['dry'] else 'loaded')
                    self.q.put(('row', j, st, 'ok'))
                    if not o['dry'] and (j.kind in ('WeeklyEHD', 'WeeklyFRJ', 'WeeklySOI', 'Mobilization', 'Cost')
                                         or (not j.kind and generic_import.in_6m_folder(j.path) and j.file_date)):
                        try:      # keep the file itself in the database (Export rebuilds it exactly)
                            import template_export as TE
                            if j.kind:
                                r = db.query(f"SELECT TOP 1 CONVERT(varchar(10), DataDate, 23), SnapshotID FROM dim.Snapshot WHERE FileName = {db.lit(j.name)} ORDER BY SnapshotID DESC")
                                if r:
                                    TE.archive_file(j.path, j.kind, r[0][0], int(r[0][1]), log=lambda m: self.q.put(('log', m)))
                            else:
                                TE.archive_file(j.path, 'SixM', j.file_date, log=lambda m: self.q.put(('log', m)))
                        except Exception as e:
                            self.q.put(('log', f'note: file not kept in the database: {str(e)[:150]}'))
                    if not o['dry'] and not j.kind and generic_import.in_6m_folder(j.path) and j.file_date:
                        try:      # the automatic 6M loader then knows this file is in
                            import weekly_6m_load
                            weekly_6m_load.mark_loaded(j.path)
                        except Exception:
                            pass
                else:
                    bad += 1
                    self.q.put(('row', j, 'FAILED - see messages', 'bad'))
                self.q.put(('prog', i))
                if not o['dry']:
                    T.db_lock_heartbeat()
        finally:
            if not o['dry']:
                try:
                    if os.path.exists(LOCK) and open(LOCK).read().startswith('PMS MANAGER Importer'):
                        os.remove(LOCK)
                except OSError:
                    pass
                T.db_lock_release()
            if not o['dry'] and ok:
                self.q.put(('log', 'Refreshing risk indicators ...'))
                try:
                    db.query("IF OBJECT_ID('risk.usp_RefreshIndicators') IS NOT NULL EXEC risk.usp_RefreshIndicators")
                    self.q.put(('log', 'risk indicators refreshed'))
                except Exception as e:
                    self.q.put(('log', f'note: risk refresh failed: {str(e)[:200]}'))
                if any(not isinstance(j, LibJob) and not getattr(j, 'lib', None) for j in todo):
                    try:      # "other" tables got new rows / new tables: find their relations again (link.* views)
                        from ppc import implinks
                        implinks.build(log=lambda m: self.q.put(('log', m)))
                    except Exception as e:
                        self.q.put(('log', f'note: relations not refreshed: {str(e)[:200]}'))
                try:      # fast copies of the report views for ✨ Insights and Progress
                    from ppc import insights
                    insights.refresh_cache(log=lambda m: self.q.put(('log', m)))
                    import extras
                    extras.run_after_import(self, todo, ok, bad, lambda m: self.q.put(('log', m)))
                except Exception as e:
                    self.q.put(('log', f'note: insights numbers not refreshed: {str(e)[:200]}'))
                if o['check']:
                    self.run_check(o['started'])
            self.q.put(('done', ok, bad))

    def run_check(self, since=None):
        self.q.put(('log', '--- quick check (newest load against the one before) ---'))
        try:
            res = T.quick_check(since)
        except Exception as e:
            self.q.put(('log', f'note: quick check failed: {str(e)[:200]}'))
            return
        for lvl, t in res:
            self.q.put(('logtag', ('CHECK ' if lvl == 'ok' else 'CHECK WARNING: ' if lvl == 'warn' else 'CHECK PROBLEM: ') + t,
                        'ok' if lvl == 'ok' else 'warn' if lvl == 'warn' else 'err'))
        if any(l != 'ok' for l, _ in res):
            self.q.put(('call', lambda r: messagebox.showwarning(
                'Quick check', 'Some numbers look unusual - a wrong or broken file?\n\n' +
                '\n'.join(t for l, t in r if l != 'ok')[:1500] + '\n\nIf the file is wrong: "Undo a load ...".'), (res,)))

    def quick_check(self):
        threading.Thread(target=self.run_check, daemon=True).start()
        self.nb.select(self.tab_imp)

    # ------------------------------------------------------------------ Power BI refresh (server reads the database)
    def refresh_powerbi(self):
        if self.pbi_running:
            return
        if phase.IS_P1:
            messagebox.showinfo('Power BI', 'The Power BI dashboard is for Phase 2-2 (PPC_Soleh). '
                                f'Phase 1 data is in {db.DATABASE}; switch the phase to Phase 2-2 to refresh the dashboard.')
            return
        self.pbi_running = True
        self.btn_pbi.configure(state='disabled')
        self.msg('--- Refreshing the Power BI dashboard on the server (it re-reads the database) ...', 'warn')
        self.status.set('Refreshing Power BI ...')
        threading.Thread(target=self._pbi_worker, daemon=True).start()

    def _pbi_worker(self):
        ok = False
        ps1 = os.path.join(HERE, 'powerbi', 'refresh_dashboard.ps1')
        try:
            if not os.path.exists(ps1):
                self.q.put(('log', f'Power BI refresh script not found: {ps1}'))
            else:
                cmd = ['powershell', '-ExecutionPolicy', 'Bypass', '-NoProfile', '-File', ps1]
                env = dict(os.environ, TEMP=TMPDIR, TMP=TMPDIR)
                p = subprocess.Popen(cmd, cwd=os.path.join(HERE, 'powerbi'), env=env, stdout=subprocess.PIPE,
                                     stderr=subprocess.STDOUT, text=True, encoding='utf-8', errors='replace', creationflags=NOWIN)
                for line in p.stdout:
                    line = line.rstrip()
                    if line:
                        self.q.put(('log', line))
                        if 'Completed Data Refresh' in line or line.strip().startswith('DONE'):
                            ok = True
                p.wait()
        except Exception as e:
            self.q.put(('log', f'Power BI refresh failed to start: {e}'))
        self.q.put(('pbidone', ok))

    # ------------------------------------------------------------------ automatic load tab
    def refresh_auto(self):
        def work():
            try:
                ti = T.task_info()
            except Exception as e:
                ti = {'error': str(e)}
            li = T.lock_info()
            lines = T.tail(T.DAILY_LOG, 45)
            chk = T.tail(T.CHECK_FILE, 30)
            self.q.put(('call', self._fill_auto, (ti, li, lines, chk)))
        threading.Thread(target=work, daemon=True).start()

    def _fill_auto(self, ti, li, lines, chk):
        if ti.get('error'):
            self.v_task.set(f"Could not read the task: {ti['error']}")
        else:
            res = 'OK' if ti['ok'] else f"result code {ti['last_result']} (not OK)"
            self.v_task.set(f"Last run: {ti['last_run']}  ->  {res}.     Next run: {ti['next_run']}.     State: {ti['status']}")
        self.show_lock(li)
        t = self.autotxt
        t.delete('1.0', 'end')
        t.insert('end', '--- automatic load log ---\n', ('head',))
        for l in lines:
            low = l.lower()
            t.insert('end', l + '\n', ('err',) if ('fail' in low or 'not reachable' in low or 'exit code 1' in low) else
                     ('warn',) if ('waiting' in low or 'quick check' in low) else ())
        if chk:
            t.insert('end', '\n--- ' + chk[0] + ' ---\n', ('head',))
            for l in chk[1:]:
                t.insert('end', l + '\n', ('err',) if l.startswith('ERR') else ('warn',) if l.startswith('WARN') else ())
        t.see('end')

    def run_task_now(self):
        li = T.lock_info()
        if li and li['alive'] and not li['stale']:
            messagebox.showwarning('A load is running', f'The lock is {T.lock_text(li)}. Wait until it is free.')
            return
        if li and li['stale']:
            if not messagebox.askyesno('Left-over lock', f'The lock is {T.lock_text(li)} - left over, so the automatic '
                                       'load would do nothing. Clear it first?'):
                return
            T.clear_lock()
        ok, out = T.run_task_now()
        self.msg(('automatic load started: ' if ok else 'FAILED to start the automatic load: ') + out, 'ok' if ok else 'err')
        self.after(4000, self.refresh_auto)
        self.after(30000, self.refresh_auto)

    # ------------------------------------------------------------------ queue / messages
    def pump(self):
        try:
            while True:
                m = self.q.get_nowait()
                if m[0] == 'log':
                    self.msg(m[1])
                elif m[0] == 'logtag':
                    self.msg(m[1], m[2])
                elif m[0] == 'row':
                    self.set_row(m[1], m[2], m[3])
                elif m[0] == 'prog':
                    self.pbar.configure(value=m[1])
                elif m[0] == 'progtext':
                    self.v_prog.set(m[1])
                elif m[0] == 'done':
                    self.running = False
                    self.btn_run.configure(state='normal')
                    self.btn_stop.configure(state='disabled')
                    self.msg(f'=== finished: {m[1]} ok, {m[2]} failed ===', 'ok' if not m[2] else 'err')
                    try:
                        import extras
                        extras.toast(self, f'Import finished: {m[1]} ok' + (f', {m[2]} failed' if m[2] else ''), RED if m[2] else GREEN, 6000)
                    except Exception:
                        pass
                    self.status.set(f'Last run {dt.datetime.now():%H:%M}: {m[1]} ok, {m[2]} failed')
                    self.v_prog.set(f'finished {dt.datetime.now():%H:%M}: {m[1]} ok, {m[2]} failed')
                    if self.focus_displayof() is None:      # window in the background: a Windows notice
                        threading.Thread(target=T.notify, args=('PMS MANAGER Importer', f'Import finished: {m[1]} OK, {m[2]} failed'), daemon=True).start()
                    self.after(1500, self.refresh_home)
                    if m[2]:
                        messagebox.showwarning('Import finished', f'{m[1]} file(s) OK, {m[2]} FAILED.\n'
                                               'Read the red lines and the purple hints in Messages.')
                    threading.Thread(target=self.load_db_info, daemon=True).start()
                    self.watch_lock_once()
                elif m[0] == 'pbidone':
                    self.pbi_running = False
                    self.btn_pbi.configure(state='normal')
                    if m[1]:
                        self.msg('=== Power BI dashboard refreshed - the online report is up to date ===', 'ok')
                        self.status.set(f'Power BI refreshed {dt.datetime.now():%H:%M}')
                    else:
                        self.msg('=== Power BI refresh did not confirm success - read the messages above ===', 'err')
                        self.status.set('Power BI refresh: check messages (PC on the network? server reachable?)')
                elif m[0] == 'status':
                    self.status.set(m[1])
                elif m[0] == 'dbinfo':
                    self.fill_db(*m[1:])
                elif m[0] == 'lock':
                    self.show_lock(m[1])
                elif m[0] == 'dblock':
                    self.show_dblock(m[1])
                elif m[0] == 'call':
                    m[1](*m[2])
        except queue.Empty:
            pass
        except Exception as e:
            self.msg(f'note: window update error: {e}', 'warn')
        self.after(150, self.pump)

    def home_timer(self):
        if self.nb.select() == str(self.tab_home) and not self.running:
            self.refresh_home()
        self.after(120000, self.home_timer)

    def watch_lock_once(self):
        threading.Thread(target=lambda: self.q.put(('lock', T.lock_info())), daemon=True).start()

    def msg(self, line, tag=None):
        if tag is None:
            low = line.lower()
            tag = 'err' if ('failed' in low or 'error:' in low or 'traceback' in low) else \
                  'warn' if ('warning' in low or 'skip' in low or 'note:' in low) else \
                  'ok' if ('loaded as snapshotid' in low or 'loaded' in low and 'rows into' in low) else None
        new = [(line, tag)]
        if tag == 'err' and 'failed' in line.lower():
            low = line.lower()
            hint = next((h for k, h in HINTS if k in low), None)
            if hint:
                new.append(('      hint: ' + hint, 'hint'))
        for l, t in new:
            self.lines.append((l, t))
            if self.keep(t):
                self.txt.insert('end', l + '\n', (t,) if t else ())
        if len(self.lines) > 20000:
            self.lines = self.lines[-15000:]
        ne = sum(t == 'err' for _, t in self.lines)
        nw = sum(t == 'warn' for _, t in self.lines)
        self.v_counts.set(f'{ne} problem(s), {nw} warning(s)' if ne or nw else '')
        self.txt.see('end')

    # ------------------------------------------------------------------ database view
    def check_connection(self, attempt=1):
        """with a saved connection (a PC other than the PPC PC): find the PPC PC by itself (saved name, port, IP,
        network search) and keep trying every 20 seconds until it answers - nobody has to log in or set anything"""
        if db.CONN:
            ok, txt = db.connect_best(progress=lambda s: self.q.put(('status', f'Looking for the PPC database: {s}')),
                                      discover=attempt % 3 == 1)
            if not ok:
                self.q.put(('status', f'Looking for the PPC PC ... not found yet (try {attempt}), next try in 20 s.  '
                                      f'Is {db.CONN.get("server", "").split(chr(92))[0]} switched on and on the network?'))
                self.q.put(('call', self._not_found, (attempt,)))
                return
        try:
            r = db.query("SELECT MAX(DataDate), COUNT(*) FROM dim.Snapshot WHERE SourceType='DailyPMS'")
            self.q.put(('status', f'Connected to {db.describe()}.  Newest daily PMS in the database: {T.both(r[0][0])}  '
                                  f'({r[0][1]} daily files).'))
            self.q.put(('call', self._found, (attempt,)))
            self.load_db_info()
        except Exception as e:
            self.q.put(('status', f'NOT connected to {db.describe()}: {str(e)[:200]}  '
                                  '(start SQL Server service "SQL Server (DATABASE_POWERBI)")'))
            if db.CONN:
                self.q.put(('call', self._not_found, (attempt,)))

    def _not_found(self, attempt):
        self.dot.configure(fg=RED)
        self.set_card('db', 'Looking ...', f'The PPC PC does not answer yet (try {attempt}).\nTrying again every 20 seconds - '
                      'you do not need to do anything.', AMBER)
        self.after(20000, lambda: threading.Thread(target=self.check_connection, args=(attempt + 1,), daemon=True).start())

    def _found(self, attempt):
        self.dot.configure(fg=GREEN)
        if attempt > 1:
            self.msg(f'connected to the PPC database ({db.SERVER})', 'ok')
        if db.CONN:
            self.refresh_home()

    def refresh_db(self):
        threading.Thread(target=self.load_db_info, daemon=True).start()

    def load_db_info(self):
        try:
            snap = db.query("SELECT TOP 80 SourceType, CONVERT(varchar(10), DataDate, 23), ISNULL(c.Code, ''), FileName, "
                            "CONVERT(varchar(16), s.LoadedAt, 120), SnapshotID FROM dim.Snapshot s "
                            "LEFT JOIN dim.Contractor c ON c.ContractorID = s.ContractorID ORDER BY s.SnapshotID DESC")
            snap = [[r[0], T.both(r[1])] + r[2:] for r in snap]
        except Exception:
            try:
                snap = db.query("SELECT TOP 80 SourceType, CONVERT(varchar(10), DataDate, 23), '', FileName, '', SnapshotID "
                                "FROM dim.Snapshot ORDER BY SnapshotID DESC")
            except Exception as e:
                snap = [['ERROR', '', '', str(e)[:200], '', '']]
        try:
            imp = db.query("IF OBJECT_ID('imp.ImportLog') IS NOT NULL SELECT TOP 60 TableName, SourceFile, SheetName, RowsLoaded, "
                           "CONVERT(varchar(16), ImportedAt, 120) FROM imp.ImportLog ORDER BY ImportID DESC")
        except Exception:
            imp = []
        try:
            miss = db.query("SELECT CONVERT(varchar(10), d.[Date], 23) FROM dim.[Date] d WHERE d.[Date] BETWEEN "
                            "(SELECT MIN(DataDate) FROM dim.Snapshot WHERE SourceType='DailyPMS') AND "
                            "(SELECT MAX(DataDate) FROM dim.Snapshot WHERE SourceType='DailyPMS') AND NOT EXISTS "
                            "(SELECT 1 FROM dim.Snapshot s WHERE s.SourceType='DailyPMS' AND s.DataDate = d.[Date]) ORDER BY 1")
            miss = [T.both(r[0]) for r in miss]
        except Exception:
            miss = None
        try:
            kinds = db.query("SELECT SourceType, CONVERT(varchar(10), MAX(DataDate), 23) FROM dim.Snapshot GROUP BY SourceType ORDER BY 1")
            info = '   '.join(f'{k}: {T.both(d)}' for k, d in kinds)
        except Exception:
            info = ''
        self.q.put(('dbinfo', snap, imp, miss, info))

    def fill_db(self, snap, imp, miss, info):
        for t, rows in ((self.t_snap, snap), (self.t_imp, imp)):
            t.delete(*t.get_children())
            for r in rows:
                t.insert('', 'end', values=r)
            stripe(t)
        self.db_info.set('Newest per type -  ' + info if info else '')
        if miss is None:
            self.v_missing.set('(could not check)')
        else:
            self.v_missing.set(', '.join(miss[-60:]) + (f'   ... {len(miss)} days in total' if len(miss) > 60 else '') if miss else 'none - no gaps')

    def do_search(self):
        s = self.v_search.get().strip()
        if not s:
            return

        def work():
            try:
                rows = T.search(s)
            except Exception as e:
                rows = [('ERROR', str(e)[:200], '', '', '')]
            self.q.put(('call', self._fill_search, (s, rows)))
        threading.Thread(target=work, daemon=True).start()

    def _fill_search(self, s, rows):
        t = self.t_search
        t.delete(*t.get_children())
        for r in rows:
            t.insert('', 'end', values=r)
        if not rows:
            t.insert('', 'end', values=('nothing found', s, '', '', ''))
        stripe(t)
        self.dbnb.select(1)


class PreviewDialog(tk.Toplevel):
    """what a file would load, without writing: first 20 rows of every sheet (Other files) or the loader's check (known files)"""
    def __init__(self, app, job):
        super().__init__(app)
        self.app, self.job = app, job
        self.title(f'Preview - {job.name}')
        self.geometry('1100x650')
        ttk.Label(self, text=f'{job.name}   ->   {job.type_text()}', font=('Segoe UI', 10, 'bold')).pack(anchor='w', padx=8, pady=6)
        ttk.Label(self, text='Nothing is written. Check the column names and the first rows: a wrong header row shows up here.'
                  if not job.kind else 'Nothing is written. This is what the loader reads and checks in the file.',
                  foreground='#555').pack(anchor='w', padx=8)
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill='both', expand=True, padx=6, pady=6)
        lf = ttk.Frame(self.nb)
        self.nb.add(lf, text=' Messages ')
        self.txt = tk.Text(lf, wrap='none', font=('Consolas', 9))
        self.txt.pack(fill='both', expand=True)
        b = ttk.Frame(self)
        b.pack(fill='x', pady=4)
        if not job.kind and not job.name.lower().endswith(DOC_EXT):
            ttk.Button(b, text='Change header row / sheets ...', command=self.settings).pack(side='left', padx=6)
        ttk.Button(b, text='Close', command=self.destroy).pack(side='right', padx=6)
        self.after(50, self.run)

    def settings(self):
        self.destroy()
        OtherDialog(self.app, self.job)

    def run(self):
        self.txt.insert('end', 'reading the file ...\n')
        q = queue.Queue()

        def work():
            def on_line(line):
                q.put(line)
            try:
                rc, _ = run_lines(self.job.command(preview=20), on_line)
                q.put(f'--- done (exit code {rc}) ---')
            except Exception as e:
                q.put(f'FAILED: {e}')
            q.put(None)
        threading.Thread(target=work, daemon=True).start()

        def poll():
            try:
                while True:
                    line = q.get_nowait()
                    if line is None:
                        return
                    if line.startswith('PREVIEW\t'):
                        self.add_sheet(json.loads(line[8:]))
                    else:
                        self.txt.insert('end', line + '\n')
                        self.txt.see('end')
            except queue.Empty:
                pass
            except tk.TclError:
                return
            self.after(150, poll)
        poll()

    def add_sheet(self, d):
        fr = ttk.Frame(self.nb)
        self.nb.add(fr, text=f" {d['sheet']} ")
        ttk.Label(fr, text=f"-> {d['table']}: {d['rows_total']} rows, {len(d['cols']) - 1} columns (first {len(d['rows'])} shown). "
                           f"Number columns: {sum(t == 'float' for t in d['types'])}").pack(anchor='w', padx=4, pady=3)
        box = ttk.Frame(fr)
        box.pack(fill='both', expand=True)
        cols = [f'c{i}' for i in range(len(d['cols']))]
        t = ttk.Treeview(box, columns=cols, show='headings')
        for i, c in enumerate(d['cols']):
            t.heading(cols[i], text=c)
            t.column(cols[i], width=70 if i == 0 else 120, anchor='w', stretch=False)
        for r in d['rows']:
            t.insert('', 'end', values=['' if v is None else v for v in r])
        xs = ttk.Scrollbar(box, orient='horizontal', command=t.xview)
        ys = ttk.Scrollbar(box, orient='vertical', command=t.yview)
        t.configure(xscrollcommand=xs.set, yscrollcommand=ys.set)
        t.grid(row=0, column=0, sticky='nsew')
        ys.grid(row=0, column=1, sticky='ns')
        xs.grid(row=1, column=0, sticky='ew')
        box.rowconfigure(0, weight=1)
        box.columnconfigure(0, weight=1)
        if self.nb.index('end') == 2:
            self.nb.select(1)


class MissingDialog(tk.Toplevel):
    """every daily PMS / weekly DB / 6 Month Plan file on Z: that is not in the database"""
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title('What is missing in the database')
        self.geometry('1150x600')
        self.v = tk.StringVar(value='Looking through your folders (this takes a minute) ...')
        ttk.Label(self, textvariable=self.v, font=('Segoe UI', 10, 'bold')).pack(anchor='w', padx=8, pady=6)
        fr = ttk.Frame(self)
        fr.pack(fill='both', expand=True, padx=6)
        self.t = ttk.Treeview(fr, columns=('kind', 'date', 'file', 'why', 'folder'), show='headings', selectmode='extended')
        for c, w, h in (('kind', 110, 'Kind'), ('date', 170, 'Date (Persian)'), ('file', 330, 'File'), ('why', 200, 'Why'), ('folder', 330, 'Folder')):
            self.t.heading(c, text=h)
            self.t.column(c, width=w, anchor='w')
        ys = ttk.Scrollbar(fr, orient='vertical', command=self.t.yview)
        self.t.configure(yscrollcommand=ys.set)
        self.t.pack(side='left', fill='both', expand=True)
        ys.pack(side='right', fill='y')
        b = ttk.Frame(self)
        b.pack(fill='x', pady=6)
        ttk.Button(b, text='Add selected to the import list', command=lambda: self.add(False)).pack(side='left', padx=6)
        ttk.Button(b, text='Add all to the import list', command=lambda: self.add(True)).pack(side='left', padx=6)
        ttk.Button(b, text='Close', command=self.destroy).pack(side='right', padx=6)
        self.items = {}
        q = queue.Queue()

        def work():
            try:
                rows = T.missing_report(progress=lambda s: q.put(('p', s)))
                q.put(('r', rows))
            except Exception as e:
                q.put(('e', str(e)))
        threading.Thread(target=work, daemon=True).start()

        def poll():
            try:
                while True:
                    k, v = q.get_nowait()
                    if k == 'p':
                        self.v.set(v)
                    elif k == 'e':
                        self.v.set(f'Could not check: {v[:200]}')
                        return
                    else:
                        self.fill(v)
                        return
            except queue.Empty:
                pass
            except tk.TclError:
                return
            self.after(200, poll)
        poll()

    def fill(self, rows):
        for r in rows:
            iid = self.t.insert('', 'end', values=(r['kind'], T.both(r['date']), os.path.basename(r['path']), r['why'], os.path.dirname(r['path'])))
            self.items[iid] = r['path']
        n = {}
        for r in rows:
            n[r['kind']] = n.get(r['kind'], 0) + 1
        self.v.set(f'{len(rows)} file(s) not in the database: ' + ', '.join(f'{k} {v}' for k, v in n.items())
                   if rows else 'Nothing missing - every file in your folders is in the database.')

    def add(self, everything):
        iids = self.t.get_children() if everything else self.t.selection()
        paths = [self.items[i] for i in iids if i in self.items]
        if paths:
            self.app.add_paths(paths)
            self.app.nb.select(self.app.tab_imp)


class UndoDialog(tk.Toplevel):
    """take a wrong load out of the database again"""
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title('Undo a load')
        self.geometry('1100x560')
        ttk.Label(self, text='Newest loads first. Select the wrong one and press "Remove". The rows that file brought in are deleted.',
                  font=('Segoe UI', 10, 'bold')).pack(anchor='w', padx=8, pady=6)
        ttk.Label(self, text='Note: if that load had REPLACED an older copy of the same day / file, the older copy is not brought back - '
                  'load it again afterwards. P6 imports cannot be undone here.', foreground='#a05a00').pack(anchor='w', padx=8)
        fr = ttk.Frame(self)
        fr.pack(fill='both', expand=True, padx=6, pady=4)
        self.t = ttk.Treeview(fr, columns=('at', 'what', 'date', 'file', 'folder', 'rows'), show='headings', selectmode='browse')
        for c, w, h in (('at', 130, 'Loaded at'), ('what', 120, 'Type'), ('date', 160, 'Date (Persian)'), ('file', 300, 'File'),
                        ('folder', 260, 'Source folder'), ('rows', 130, 'Rows / tables')):
            self.t.heading(c, text=h)
            self.t.column(c, width=w, anchor='w')
        ys = ttk.Scrollbar(fr, orient='vertical', command=self.t.yview)
        self.t.configure(yscrollcommand=ys.set)
        self.t.pack(side='left', fill='both', expand=True)
        ys.pack(side='right', fill='y')
        b = ttk.Frame(self)
        b.pack(fill='x', pady=6)
        self.btn = ttk.Button(b, text='Remove the selected load ...', command=self.remove)
        self.btn.pack(side='left', padx=6)
        ttk.Button(b, text='Close', command=self.destroy).pack(side='right', padx=6)
        self.items = {}
        self.load()

    def load(self):
        self.t.delete(*self.t.get_children())
        q = queue.Queue()
        threading.Thread(target=lambda: q.put(T.recent_loads(80)), daemon=True).start()

        def poll():
            try:
                rows = q.get_nowait()
            except queue.Empty:
                self.after(200, poll)
                return
            except tk.TclError:
                return
            for r in rows:
                extra = f"{r['rows']} rows, {len(r.get('tables', []))} table(s)" if r['kind'] == 'import' else f"snapshot {r['ids'][0]}"
                iid = self.t.insert('', 'end', values=(r['at'][:16], r['what'], T.both(r['date']) if r['date'] else '', r['file'],
                                                       os.path.dirname(r.get('path') or ''), extra))
                self.items[iid] = r
        poll()

    def remove(self):
        sel = self.t.selection()
        if not sel:
            return
        r = self.items[sel[0]]
        if r['kind'] == 'import':
            what = f"{r['file']}\n{len(r['ids'])} sheet import(s), {r['rows']} rows in:\n" + '\n'.join(sorted(r['tables']))[:600]
        else:
            what = f"{r['what']} {r['date']}  ({r['file']})\nevery row of this file in the progress, manpower, machinery, checks ... tables"
        if not messagebox.askyesno('Remove this load?', f'Remove from the database:\n\n{what}\n\nThis cannot be undone '
                                   '(load the file again to bring it back). Continue?', parent=self):
            return
        if not self.app.lock_ok('undo a load'):
            return
        with open(LOCK, 'w') as fh:
            fh.write(f'PMS MANAGER Importer {os.getpid()}')
        self.btn.configure(state='disabled')

        def work():
            try:
                res = T.undo_import(r['ids']) if r['kind'] == 'import' else T.undo_snapshot(r['ids'][0])
                self.app.q.put(('logtag', 'UNDO: ' + res, 'ok'))
            except Exception as e:
                self.app.q.put(('logtag', f'UNDO FAILED: {str(e)[:300]}', 'err'))
            finally:
                T.db_lock_release()
                try:
                    os.remove(LOCK)
                except OSError:
                    pass
            self.app.q.put(('call', self._done, ()))
        threading.Thread(target=work, daemon=True).start()

    def _done(self):
        try:
            self.btn.configure(state='normal')
            self.load()
        except tk.TclError:
            pass
        self.app.refresh_db()


class DeleteDataDialog(tk.Toplevel):
    """remove whole datasets (every load of one kind) at once: the Undo of every load in it, one by one, under the shared lock"""
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title('Delete data')
        self.geometry('900x480')
        ttk.Label(self, text='Select one or more datasets (Ctrl / Shift + click) and press "Delete". Every load of them leaves the database.',
                  font=('Segoe UI', 10, 'bold')).pack(anchor='w', padx=8, pady=6)
        ttk.Label(self, text='Your files are not touched: load them again to bring the data back. P6 imports are not listed.',
                  foreground='#a05a00').pack(anchor='w', padx=8)
        fr = ttk.Frame(self)
        fr.pack(fill='both', expand=True, padx=6, pady=4)
        self.t = ttk.Treeview(fr, columns=('what', 'extra'), show='headings', selectmode='extended')
        for c, w, h in (('what', 360, 'Dataset'), ('extra', 480, 'In the database')):
            self.t.heading(c, text=h)
            self.t.column(c, width=w, anchor='w')
        ys = ttk.Scrollbar(fr, orient='vertical', command=self.t.yview)
        self.t.configure(yscrollcommand=ys.set)
        self.t.pack(side='left', fill='both', expand=True)
        ys.pack(side='right', fill='y')
        b = ttk.Frame(self)
        b.pack(fill='x', pady=6)
        self.btn = ttk.Button(b, text='Delete the selected data ...', command=self.delete)
        self.btn.pack(side='left', padx=6)
        self.v = tk.StringVar(value='Reading ...')
        ttk.Label(b, textvariable=self.v).pack(side='left', padx=8)
        ttk.Button(b, text='Close', command=self.destroy).pack(side='right', padx=6)
        self.items = {}
        self.load()

    def load(self):
        self.t.delete(*self.t.get_children())
        self.items = {}
        q = queue.Queue()

        def read():
            try:
                q.put(T.datasets())
            except Exception as e:
                q.put(str(e))
        threading.Thread(target=read, daemon=True).start()

        def poll():
            try:
                rows = q.get_nowait()
            except queue.Empty:
                self.after(200, poll)
                return
            except tk.TclError:
                return
            if isinstance(rows, str):
                self.v.set(f'Could not read the database: {rows[:200]}')
                return
            for r in rows:
                self.items[self.t.insert('', 'end', values=(r['title'], r['extra']))] = r
            self.v.set(f'{len(rows)} dataset(s)' if rows else 'The database holds no loads.')
        poll()

    def delete(self):
        sets = [self.items[i] for i in self.t.selection() if i in self.items]
        if not sets:
            return
        from tkinter import simpledialog
        txt = '\n'.join(f"{r['title']}: {r['extra']}" for r in sets)[:800]
        if (simpledialog.askstring('Delete data', f'This removes from the database:\n\n{txt}\n\nIt cannot be undone. Type DELETE to confirm.',
                                   parent=self) or '').strip() != 'DELETE':
            return
        if not self.app.lock_ok('delete data'):
            return
        with open(LOCK, 'w') as fh:
            fh.write(f'PMS MANAGER Importer {os.getpid()}')
        self.btn.configure(state='disabled')

        def work():
            try:
                for r in sets:
                    if r['kind'] == 'import':
                        res = T.undo_import(r['ids'])
                    else:
                        for n, sid in enumerate(r['ids'], 1):
                            T.undo_snapshot(sid)
                            T.db_lock_heartbeat()
                            self.app.q.put(('call', self.v.set, (f"{r['title']}: {n}/{len(r['ids'])} removed",)))
                        res = f"{len(r['ids'])} load(s) removed"
                    self.app.q.put(('logtag', f"DELETE DATA {r['title']}: {res}", 'ok'))
            except Exception as e:
                self.app.q.put(('logtag', f'DELETE DATA FAILED: {str(e)[:300]}', 'err'))
            finally:
                T.db_lock_release()
                try:
                    os.remove(LOCK)
                except OSError:
                    pass
            self.app.q.put(('call', self._done, ()))
        threading.Thread(target=work, daemon=True).start()

    def _done(self):
        try:
            self.btn.configure(state='normal')
            self.load()
        except tk.TclError:
            pass
        self.app.refresh_db()


class ExportDialog(tk.Toplevel):
    """save any table (or one week of an imp table) as an Excel file"""
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title('Export a table to Excel')
        self.transient(app)
        ttk.Label(self, text='Table:').grid(row=0, column=0, sticky='w', padx=8, pady=6)
        self.v_t = tk.StringVar()
        self.cb = ttk.Combobox(self, textvariable=self.v_t, width=60, values=[])
        self.cb.grid(row=0, column=1, sticky='w', padx=8)
        self.cb.bind('<<ComboboxSelected>>', lambda e: self.weeks())
        ttk.Label(self, text='Only the week / file date (empty = all rows):').grid(row=1, column=0, sticky='w', padx=8, pady=6)
        self.v_w = tk.StringVar()
        self.cw = ttk.Combobox(self, textvariable=self.v_w, width=20, values=[''])
        self.cw.grid(row=1, column=1, sticky='w', padx=8)
        ttk.Button(self, text='📅', width=3, command=self.pick_week).grid(row=1, column=1, sticky='w', padx=(170, 0))
        ttk.Label(self, text='Type part of a name in the Table box and press Enter to filter the list (e.g. SixM, Manpower, rpt.).',
                  foreground='#555').grid(row=2, column=0, columnspan=2, sticky='w', padx=8)
        self.cb.bind('<Return>', lambda e: self.filter())
        self.v_s = tk.StringVar(value='loading the table list ...')
        ttk.Label(self, textvariable=self.v_s).grid(row=3, column=0, columnspan=2, sticky='w', padx=8, pady=4)
        b = ttk.Frame(self)
        b.grid(row=4, column=0, columnspan=2, pady=8)
        self.btn = ttk.Button(b, text='Save as Excel ...', command=self.export)
        self.btn.pack(side='left', padx=4)
        ttk.Button(b, text='Close', command=self.destroy).pack(side='left', padx=4)
        self.all = []
        threading.Thread(target=lambda: self.app.q.put(('call', self._tables, (T.list_tables(),))), daemon=True).start()

    def _tables(self, tabs):
        self.all = tabs
        try:
            self.cb.configure(values=tabs)
            self.v_s.set(f'{len(tabs)} tables and views')
        except tk.TclError:
            pass

    def filter(self):
        s = self.v_t.get().strip().lower()
        vals = [t for t in self.all if s in t.lower()] or self.all
        self.cb.configure(values=vals)
        if len(vals) == 1:
            self.v_t.set(vals[0])
            self.weeks()
        else:
            self.cb.event_generate('<Down>')

    def weeks(self):
        t = self.v_t.get().strip()
        if t not in self.all:
            return
        threading.Thread(target=lambda: self.app.q.put(('call', self._weeks, (T.table_weeks(t),))), daemon=True).start()

    def pick_week(self):
        """calendar: the week / file date of this table on that day (or the one before it)"""
        ws = [w for w in self.cw.cget('values') if w]
        cur = self.v_w.get().strip()
        start = dt.date.fromisoformat(cur) if cur else None

        def done(x, y):
            if not x:
                self.v_w.set('')
                return
            if not ws:
                self.v_s.set('pick a table with weeks / file dates first')
                return
            hit = next((w for w in ws if w <= x.isoformat()), ws[-1])         # ws = newest first
            self.v_w.set(hit)
            self.v_s.set(f'week / file date {T.both(hit)}' + ('' if hit == x.isoformat() else f'  (the one on or before {T.jalali(x)})'))
        open_picker(self, start, start, done, range_mode=False, title='Export: week / file date')

    def _weeks(self, ws):
        try:
            self.cw.configure(values=[''] + ws)
            self.v_s.set(f'{len(ws)} weeks / file dates in this table' if ws else 'no week column: the whole table is exported')
        except tk.TclError:
            pass

    def export(self):
        t = self.v_t.get().strip()
        if t not in self.all:
            messagebox.showerror('Export', 'Choose a table from the list.', parent=self)
            return
        w = self.v_w.get().strip() or None
        name = t.replace('.', '_') + (f'_{w}' if w else '') + '.xlsx'
        path = filedialog.asksaveasfilename(parent=self, defaultextension='.xlsx', initialfile=name,
                                            initialdir=self.app.settings.get('export_folder') or None, filetypes=[('Excel', '*.xlsx')])
        if not path:
            return
        self.app.settings['export_folder'] = os.path.dirname(path)
        self.btn.configure(state='disabled')

        def work():
            try:
                n = T.export_xlsx(t, path, w, progress=lambda s: self.app.q.put(('call', self.v_s.set, (s,))))
                self.app.q.put(('call', self._done, (path, n, None)))
            except Exception as e:
                self.app.q.put(('call', self._done, (path, 0, str(e))))
        threading.Thread(target=work, daemon=True).start()

    def _done(self, path, n, err):
        try:
            self.btn.configure(state='normal')
        except tk.TclError:
            pass
        if err:
            self.app.msg(f'export FAILED: {err[:300]}', 'err')
            messagebox.showerror('Export', err[:500])
            return
        self.app.msg(f'exported {n} rows to {path}', 'ok')
        try:
            self.v_s.set(f'{n} rows saved to {path}')
        except tk.TclError:
            pass
        if n >= 1_000_000:
            messagebox.showwarning('Export', 'Excel holds about one million rows; the export was cut there. Choose one week.')
        if messagebox.askyesno('Export', f'{n} rows saved.\nOpen the file now?'):
            os.startfile(path)


class ConnFields(ttk.Frame):
    """server / database / Windows or SQL login / user / password, with a Test button (used by both dialogs below)"""
    def __init__(self, parent, c):
        super().__init__(parent)
        c = c or {}
        self.v_srv = tk.StringVar(value=c.get('server') or r'.\DATABASE_POWERBI')
        self.v_db = tk.StringVar(value=c.get('database') or 'PPC_Soleh')
        self.v_auth = tk.StringVar(value=c.get('auth') or 'windows')
        self.v_user = tk.StringVar(value=c.get('user') or '')
        self.v_pw = tk.StringVar(value=db.unscramble(c['pw']) if c.get('pw') else '')
        g = lambda r, text: ttk.Label(self, text=text).grid(row=r, column=0, sticky='w', padx=6, pady=4)
        g(0, 'Server (PC name\\instance, or PC name,port):')
        ttk.Entry(self, textvariable=self.v_srv, width=42).grid(row=0, column=1, sticky='w', padx=6)
        g(1, 'Database:')
        ttk.Entry(self, textvariable=self.v_db, width=24).grid(row=1, column=1, sticky='w', padx=6)
        g(2, 'Sign in with:')
        rb = ttk.Frame(self)
        rb.grid(row=2, column=1, sticky='w', padx=6)
        ttk.Radiobutton(rb, text='SQL login (password encrypted, this Windows user only)', value='sql', variable=self.v_auth, command=self._auth).pack(side='left')
        ttk.Radiobutton(rb, text='Windows account of whoever uses it (recommended)', value='windows', variable=self.v_auth, command=self._auth).pack(side='left', padx=10)
        g(3, 'Login name:')
        self.e_user = ttk.Entry(self, textvariable=self.v_user, width=24)
        self.e_user.grid(row=3, column=1, sticky='w', padx=6)
        g(4, 'Password:')
        pf = ttk.Frame(self)
        pf.grid(row=4, column=1, sticky='w', padx=6)
        self.e_pw = ttk.Entry(pf, textvariable=self.v_pw, width=24, show='\u2022')
        self.e_pw.pack(side='left')
        self.v_show = tk.BooleanVar(value=False)
        ttk.Checkbutton(pf, text='show', variable=self.v_show, command=lambda: self.e_pw.configure(show='' if self.v_show.get() else '\u2022')).pack(side='left', padx=6)
        tb = ttk.Frame(self)
        tb.grid(row=5, column=0, columnspan=2, sticky='w', padx=6, pady=6)
        ttk.Button(tb, text='Test the connection', command=self.test).pack(side='left')
        self.v_res = tk.StringVar(value='')
        self.l_res = tk.Label(tb, textvariable=self.v_res, wraplength=520, justify='left', anchor='w')
        self.l_res.pack(side='left', padx=8)
        self._auth()

    def _auth(self):
        st = 'normal' if self.v_auth.get() == 'sql' else 'disabled'
        self.e_user.configure(state=st)
        self.e_pw.configure(state=st)

    def get(self):
        c = {'server': self.v_srv.get().strip(), 'database': self.v_db.get().strip() or 'PPC_Soleh', 'auth': self.v_auth.get()}
        if c['auth'] == 'sql':
            c['user'] = self.v_user.get().strip()
            c['pw'] = db.scramble(self.v_pw.get())
        return c

    def test(self, then=None):
        c = self.get()
        if not c['server'] or (c['auth'] == 'sql' and not c.get('user')):
            self.v_res.set('give the server and, for a SQL login, the login name')
            return
        self.v_res.set('connecting ...')
        self.l_res.configure(fg='#555')

        def work():
            try:
                ok, txt = db.test_conn(c)
            except Exception as e:
                ok, txt = False, str(e)
            self.after(0, lambda: self._tested(ok, txt, then))
        threading.Thread(target=work, daemon=True).start()

    def _tested(self, ok, txt, then):
        try:
            self.v_res.set(('\u2714 ' if ok else '\u2716 ') + txt.splitlines()[-1][:300] if txt else '')
            self.l_res.configure(fg=GREEN if ok else RED)
        except tk.TclError:
            return
        if then:
            then(ok)


class ConnDialog(tk.Toplevel):
    """File > Database connection: where this app finds the database"""
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title('Database connection')
        self.transient(app)
        self.resizable(False, False)
        ttk.Label(self, text=f'Now: {db.describe()}', font=('Segoe UI', 10, 'bold')).pack(anchor='w', padx=10, pady=(10, 2))
        if db.CONN:
            ttk.Label(self, text=f"saved in {db.CONN.get('_file')}", foreground='#666').pack(anchor='w', padx=10)
        self.f = ConnFields(self, db.CONN or {'server': r'.\DATABASE_POWERBI', 'auth': 'windows'})
        self.f.pack(fill='x', padx=6, pady=6)
        ttk.Label(self, text='Best: Windows account (nothing saved). A SQL password is encrypted for this Windows user only.',
                  foreground=AMBER).pack(anchor='w', padx=10)
        b = ttk.Frame(self)
        b.pack(fill='x', padx=10, pady=10)
        ttk.Button(b, text='Save and restart', command=self.save).pack(side='left')
        ttk.Button(b, text="Use this PC's own SQL Server (Windows login, no saved connection)", command=self.reset).pack(side='left', padx=8)
        ttk.Button(b, text='Cancel', command=self.destroy).pack(side='right')

    def save(self):
        def done(ok):
            if not ok and not messagebox.askyesno('Not connected', 'The test did not connect. Save it anyway?', parent=self):
                return
            p = db.save_conn(self.f.get())
            self.app.msg(f'database connection saved in {p}', 'ok')
            self.restart()
        self.f.test(then=done)

    def reset(self):
        p = os.path.join(db.DATA_DIR, 'conn.json')
        if os.path.exists(p) and messagebox.askyesno('Connection', "Forget the saved connection and use this PC's own SQL Server "
                                                     'with your Windows login (as before)?', parent=self):
            os.remove(p)
            self.restart()

    def restart(self):
        if self.app.running:
            messagebox.showinfo('Restart', 'An import is running - the new connection is used after you close and open the app.', parent=self)
            return
        self.app.store_settings()
        self.app.relaunch()


class FoldersDialog(tk.Toplevel):
    """File > Folders: the drive and folder for each kind of file on this PC (ppc/folders.py); every part of the app uses these"""
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title('Folders')
        self.transient(app)
        ttk.Label(self, text='Where this PC finds each kind of file. Any drive or folder works; '
                             'a box left empty means that kind of file is not read.', wraplength=640).pack(anchor='w', padx=12, pady=(12, 8))
        g = ttk.Frame(self)
        g.pack(fill='x', padx=12)
        g.columnconfigure(1, weight=1)
        cur = folders.load()
        self.v = {}
        for i, (k, label) in enumerate(folders.ROLES):
            ttk.Label(g, text=label, wraplength=260).grid(row=i, column=0, sticky='w', pady=3)
            self.v[k] = tk.StringVar(value=cur[k])
            ttk.Entry(g, textvariable=self.v[k], width=60).grid(row=i, column=1, sticky='we', padx=6, pady=3)
            ttk.Button(g, text='Browse ...', command=lambda k=k: self.pick(k)).grid(row=i, column=2, pady=3)
        b = ttk.Frame(self)
        b.pack(fill='x', padx=12, pady=12)
        ttk.Button(b, text='Save and restart', command=self.save).pack(side='left')
        ttk.Button(b, text='Cancel', command=self.destroy).pack(side='right')

    def pick(self, k):
        p = filedialog.askdirectory(parent=self, initialdir=self.v[k].get() if os.path.isdir(self.v[k].get()) else None)
        if p:
            self.v[k].set(os.path.normpath(p))

    def save(self):
        d = {k: v.get().strip() for k, v in self.v.items()}
        bad = [p for p in d.values() if p and not os.path.isdir(p)]
        if bad and not messagebox.askyesno('Folders', 'Not reachable from this PC now:\n\n' + '\n'.join(bad) + '\n\nSave anyway?', parent=self):
            return
        folders.save(d)
        self.app.msg(f'folders saved in {folders.FILE}', 'ok')
        ConnDialog.restart(self)


class ExportPanel(ttk.Frame):
    """Export tab, part 1: your files from the DATABASE in your own formats (templates), one date or From - To"""
    def __init__(self, parent, app):
        super().__init__(parent)
        self.app = app
        self.stop_flag = False
        tk.Label(self, text='Export from the database in your own formats', font=('Segoe UI', 13, 'bold'), fg=TEAL).pack(anchor='w', padx=12, pady=(12, 2))
        ttk.Label(self, text='Everything comes from the database (nothing is copied from your folders). Daily PMS and Mobilization are written into '
                             'YOUR template: cells with values get the database values, cells with formulas stay formulas and are '
                             'recalculated, all formats and sheets stay. Weekly DBs, Cost and the 6 Month Plan come as a database '
                             'workbook with the same sheets and columns. One file per date.', wraplength=560, justify='left').pack(anchor='w', padx=12)
        f = ttk.Frame(self)
        f.pack(fill='x', padx=12, pady=10)
        y = T.jalali(dt.date.today() - dt.timedelta(days=1))
        ttk.Label(f, text='From:').grid(row=0, column=0, sticky='w')
        self.v_d0 = tk.StringVar(value=y)
        ttk.Entry(f, textvariable=self.v_d0, width=14).grid(row=0, column=1, sticky='w', padx=6)
        ttk.Label(f, text='To (empty = only that date):').grid(row=0, column=2, sticky='w', padx=(16, 0))
        self.v_d1 = tk.StringVar(value='')
        ttk.Entry(f, textvariable=self.v_d1, width=14).grid(row=0, column=3, sticky='w', padx=6)
        ttk.Button(f, text='📅 Pick dates', command=self.pick_dates).grid(row=0, column=4, sticky='w', padx=6)
        self.v_dshow = tk.StringVar()
        ttk.Label(f, textvariable=self.v_dshow, foreground=TEAL).grid(row=1, column=0, columnspan=4, sticky='w', pady=(4, 0))
        for v in (self.v_d0, self.v_d1):
            v.trace_add('write', lambda *a: self.show_date())
        self.show_date()
        kf = ttk.LabelFrame(self, text=' Which files ', padding=8)
        kf.pack(fill='x', padx=12)
        self.v_k = {}
        for i, (k, label) in enumerate(T.EXPORT_KINDS):
            self.v_k[k] = tk.BooleanVar(value=k == 'DailyPMS')
            ttk.Checkbutton(kf, text=label + ('  (your template)' if k in ('DailyPMS', 'Mobilization') else ''),
                            variable=self.v_k[k]).grid(row=i // 3, column=i % 3, sticky='w', padx=8, pady=2)
        import template_export as TE
        self.TE = TE
        tf = ttk.Frame(self)
        tf.pack(fill='x', padx=12, pady=6)
        ttk.Label(tf, text='Templates live in the database (right). Extra template files (optional):').pack(side='left')
        ttk.Button(tf, text='Open templates folder', command=lambda: (os.makedirs(TE.TEMPLATES, exist_ok=True), os.startfile(TE.TEMPLATES))).pack(side='left', padx=8)
        pf = ttk.Frame(self)
        pf.pack(fill='x', padx=12)
        ttk.Label(pf, text='Save in:').pack(side='left')
        self.v_out = tk.StringVar(value=app.settings.get('export_date_folder') or TE.EXPORTS)
        ttk.Entry(pf, textvariable=self.v_out, width=60).pack(side='left', padx=6)
        ttk.Button(pf, text='Choose ...', command=self.pick).pack(side='left')
        b = ttk.Frame(self)
        b.pack(fill='x', padx=12, pady=8)
        self.btn = ttk.Button(b, text='⇩ Export', style='Big.TButton', command=self.run)
        self.btn.pack(side='left')
        self.btn_stop = ttk.Button(b, text='Stop after this file', command=self.stop, state='disabled')
        self.btn_stop.pack(side='left', padx=8)
        ttk.Button(b, text='Open the folder', command=self.open_out).pack(side='left')
        self.txt = tk.Text(self, height=8, font=('Consolas', 9))
        self.txt.pack(fill='both', expand=True, padx=12, pady=(0, 12))

    def pick_dates(self):
        try:
            a, b = self.dates()
        except ValueError:
            a = b = None
        def done(x, y):
            self.v_d0.set(T.jalali(x))
            self.v_d1.set('' if x == y else T.jalali(y))
        open_picker(self.app, a, b, done, range_mode=True, title='Export: pick a date or a date range')

    def dates(self):
        d0 = T.parse_date(self.v_d0.get())
        d1 = T.parse_date(self.v_d1.get()) if self.v_d1.get().strip() else d0
        return min(d0, d1), max(d0, d1)

    def show_date(self):
        try:
            d0, d1 = self.dates()
            self.v_dshow.set(f'{T.both(d0)}' + ('' if d0 == d1 else f'  to  {T.both(d1)}  ({(d1 - d0).days + 1} days: one file per loaded date)'))
        except ValueError:
            self.v_dshow.set('type dates like 1405.08.15 or 2026-11-06')

    def pick(self):
        d = filedialog.askdirectory(parent=self.winfo_toplevel(), initialdir=self.v_out.get() or None)
        if d:
            self.v_out.set(os.path.normpath(d))

    def open_out(self):
        os.makedirs(self.v_out.get(), exist_ok=True)
        os.startfile(self.v_out.get())

    def log(self, s):
        try:
            self.txt.insert('end', s + '\n')
            self.txt.see('end')
        except tk.TclError:
            pass

    def stop(self):
        self.stop_flag = True
        self.log('stopping after the current file ...')

    def run(self):
        try:
            d0, d1 = self.dates()
        except ValueError:
            messagebox.showerror('Date', 'Type dates like 1405.08.15 or 2026-11-06', parent=self.winfo_toplevel())
            return
        kinds = [k for k, v in self.v_k.items() if v.get()]
        if not kinds:
            messagebox.showinfo('Export', 'Tick at least one kind of file.', parent=self.winfo_toplevel())
            return
        n = (d1 - d0).days + 1
        if n > 31 and self.v_k['DailyPMS'].get() and not messagebox.askyesno(
                'Export', f'{n} days of Daily PMS = up to {n} big files (about a minute each). Continue?', parent=self.winfo_toplevel()):
            return
        out = os.path.join(self.v_out.get().strip(), f'{d0.isoformat()} ({T.jalali(d0)})' + ('' if d0 == d1 else f' to {d1.isoformat()} ({T.jalali(d1)})'))
        self.app.settings['export_date_folder'] = self.v_out.get().strip()
        self.btn.configure(state='disabled')
        self.btn_stop.configure(state='normal')
        self.stop_flag = False
        self.log(f'--- {T.both(d0)}' + ('' if d0 == d1 else f' to {T.both(d1)}') + f' -> {out}')
        q = lambda m: self.app.q.put(('call', self.log, (m,)))

        def work():
            try:
                files = self.TE.export(d0, d1, kinds, out, log=q, stop=lambda: self.stop_flag)
                q(f'done: {len(files)} file(s)')
                self.app.q.put(('call', self._done, (out, files)))
            except Exception as e:
                q(f'FAILED: {e}')
                self.app.q.put(('call', self._done, (out, [])))
        threading.Thread(target=work, daemon=True).start()

    def _done(self, out, files):
        try:
            self.btn.configure(state='normal')
            self.btn_stop.configure(state='disabled')
        except tk.TclError:
            return
        if files and messagebox.askyesno('Export', f'{len(files)} file(s) saved in\n{out}\n\nOpen the folder?', parent=self.winfo_toplevel()):
            os.startfile(out)


class FormulaDialog(tk.Toplevel):
    """the formulas the database knows for one template: per sheet, searchable"""
    def __init__(self, app, tid):
        super().__init__(app)
        self.app, self.tid = app, tid
        self.title(f'Formulas of template #{tid}')
        self.geometry('980x600')
        bar = ttk.Frame(self)
        bar.pack(fill='x', padx=8, pady=6)
        ttk.Label(bar, text='Sheet:').pack(side='left')
        self.v_s = tk.StringVar(value='')
        self.cb = ttk.Combobox(bar, textvariable=self.v_s, width=30, state='readonly')
        self.cb.pack(side='left', padx=4)
        ttk.Label(bar, text='Cell or text in the formula:').pack(side='left', padx=(12, 2))
        self.v_t = tk.StringVar()
        e = ttk.Entry(bar, textvariable=self.v_t, width=24)
        e.pack(side='left')
        e.bind('<Return>', lambda ev: self.load())
        ttk.Button(bar, text='Show', command=self.load).pack(side='left', padx=4)
        self.v_i = tk.StringVar()
        ttk.Label(self, textvariable=self.v_i, foreground='#555').pack(anchor='w', padx=8)
        self.t = app.make_table(self, (('Sheet', 140), ('Cell', 70), ('Formula', 640), ('Shared', 90)), 22)
        self.cb.bind('<<ComboboxSelected>>', lambda ev: self.load())
        sheets = db.query(f"SELECT SheetName, Formulas FROM tpl.Sheet WHERE TemplateID = {int(tid)} AND Formulas > 0 ORDER BY SheetNo")
        self.cb.configure(values=[x[0] for x in sheets])
        if sheets:
            self.v_s.set(sheets[0][0])
            self.load()

    def load(self):
        sh, t = self.v_s.get(), self.v_t.get().strip()
        cond = f"AND (CellRef LIKE {db.lit(t + '%')} OR Formula LIKE {db.lit('%' + t + '%')})" if t else ''
        rows = db.query(f"SELECT TOP 3000 SheetName, CellRef, ISNULL(Formula, ''), ISNULL(CONVERT(varchar(10), SharedID), '') FROM tpl.Formula "
                        f"WHERE TemplateID = {int(self.tid)} AND SheetName = {db.lit(sh)} {cond} ORDER BY LEN(CellRef), CellRef")
        n = db.query(f"SELECT COUNT(*) FROM tpl.Formula WHERE TemplateID = {int(self.tid)} AND SheetName = {db.lit(sh)} {cond}")[0][0]
        if int(n) == 0:          # no formula index for this one: read them from the stored file itself
            import template_export as TE
            rows, n = TE.formulas_from_file(self.tid, sh, t)
        self.app.fill_tree(self.t, [tuple(r[:3]) + ((f'group {r[3]}' if r[3] else ''),) for r in rows])
        self.v_i.set(f'{n} formula cell(s) on {sh}' + (f' matching "{t}"' if t else '') + (' - first 3000 shown' if int(n) > 3000 else '') +
                     '.  Empty formula = the cell repeats the shared formula of its group.')


class SummaryDialog(tk.Toplevel):
    """today's summary as text (English or Persian), editable, one click to copy"""
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title("Today's summary")
        self.geometry('760x480')
        self.transient(app)
        bar = ttk.Frame(self)
        bar.pack(fill='x', padx=8, pady=6)
        self.v_l = tk.StringVar(value=app.settings.get('lang', 'en'))
        ttk.Radiobutton(bar, text='English', value='en', variable=self.v_l, command=self.load).pack(side='left', padx=4)
        ttk.Radiobutton(bar, text='فارسی', value='fa', variable=self.v_l, command=self.load).pack(side='left', padx=4)
        ttk.Button(bar, text='\U0001f4cb Copy', style='Big.TButton', command=self.copy).pack(side='right', padx=4)
        ttk.Label(self, text='You can edit the text before copying. Paste it into a mail, Teams or WhatsApp.', foreground='#666').pack(anchor='w', padx=10)
        self.txt = tk.Text(self, wrap='word', font=('Segoe UI', 10), padx=8, pady=6)
        self.txt.pack(fill='both', expand=True, padx=8, pady=6)
        self.txt.tag_configure('rtl', justify='right')
        self.load()

    def load(self):
        self.txt.delete('1.0', 'end')
        self.txt.insert('end', 'reading the newest daily file ...')
        lang = self.v_l.get()

        def work():
            try:
                t = T.daily_summary(lang)
            except Exception as e:
                t = f'could not make the summary: {e}'
            self.app.q.put(('call', self._show, (t, lang)))
        threading.Thread(target=work, daemon=True).start()

    def _show(self, t, lang):
        try:
            self.txt.delete('1.0', 'end')
            self.txt.insert('end', t, ('rtl',) if lang == 'fa' else ())
        except tk.TclError:
            pass

    def copy(self):
        self.clipboard_clear()
        self.clipboard_append(self.txt.get('1.0', 'end').strip())
        self.app.status.set("today's summary copied - paste it in a mail or chat")
        self.destroy()


class BackupDialog(tk.Toplevel):
    """one-click full backup of the database (app_tools.BACKUP_DIR)"""
    def __init__(self, app):
        super().__init__(app)
        self.app = app
        self.title('Back up the database')
        self.geometry('680x380')
        self.transient(app)
        ttk.Label(self, text=f'A full copy of {db.DATABASE} (compressed) goes to  {T.BACKUP_DIR}', font=('Segoe UI', 10, 'bold')).pack(anchor='w', padx=10, pady=8)
        ttk.Label(self, text='It does not stop anything and does not change the database. Takes a few minutes.', foreground='#666').pack(anchor='w', padx=10)
        b = ttk.Frame(self)
        b.pack(fill='x', padx=10, pady=8)
        self.btn = ttk.Button(b, text='\U0001f4be Back up now', style='Big.TButton', command=self.run)
        self.btn.pack(side='left')
        ttk.Button(b, text='Open the folder', command=lambda: (os.makedirs(T.BACKUP_DIR, exist_ok=True), os.startfile(T.BACKUP_DIR))).pack(side='left', padx=8)
        self.v = tk.StringVar(value='')
        ttk.Label(self, textvariable=self.v, foreground=TEAL, font=('Segoe UI', 10)).pack(anchor='w', padx=10)
        ttk.Label(self, text='Backups so far:').pack(anchor='w', padx=10, pady=(10, 0))
        self.t = ttk.Treeview(self, columns=('file', 'size', 'at'), show='headings', height=7)
        for c, w, h in (('file', 380, 'File'), ('size', 90, 'Size'), ('at', 140, 'Made at')):
            self.t.heading(c, text=h)
            self.t.column(c, width=w, anchor='w')
        self.t.pack(fill='both', expand=True, padx=10, pady=6)
        self.fill()

    def fill(self):
        self.t.delete(*self.t.get_children())
        for p, size, at in T.list_backups():
            self.t.insert('', 'end', values=(os.path.basename(p), f'{size / 2**20:,.0f} MB', f'{at:%Y-%m-%d %H:%M}'))

    def run(self):
        if self.app.running:
            messagebox.showinfo('Backup', 'An import is running - back up after it finishes.', parent=self)
            return
        self.btn.configure(state='disabled')
        self.v.set('backing up ... (a few minutes)')

        def work():
            try:
                p, size, secs = T.backup_db()
                msg = f'done: {os.path.basename(p)}, {size / 2**20:,.0f} MB in {secs:.0f} s'
            except Exception as e:
                msg = f'backup FAILED: {str(e)[:300]}'
            self.app.q.put(('call', self._done, (msg,)))
        threading.Thread(target=work, daemon=True).start()

    def _done(self, msg):
        self.app.msg('backup: ' + msg, 'err' if 'FAILED' in msg else 'ok')
        try:
            self.v.set(msg)
            self.btn.configure(state='normal')
            self.fill()
        except tk.TclError:
            pass


class AboutDialog(tk.Toplevel):
    def __init__(self, app):
        import app_update
        super().__init__(app)
        self.title('About PMS MANAGER Importer')
        self.transient(app)
        self.resizable(False, False)
        self.configure(bg='white')
        head = tk.Frame(self, bg='white')
        head.pack(fill='x', padx=18, pady=(14, 8))
        self.img = app.load_img('logo_about.png')
        if self.img:
            tk.Label(head, image=self.img, bg='white').pack(side='left', padx=(0, 14))
        L = lambda parent, text, **k: tk.Label(parent, text=text, bg='white', anchor='w', justify='left', **k).pack(anchor='w')
        box = tk.Frame(head, bg='white')
        box.pack(side='left')
        L(box, 'PMS MANAGER Importer', fg='#1f6f8b', font=('Segoe UI', 18, 'bold'))
        ver = os.environ.get('PMS_VERSION') or VERSION      # inside PMS MANAGER: its one version (GitHub release)
        L(box, f'Version {ver}', fg='#555', font=('Segoe UI', 9))
        L(box, 'Loads Soleh Iran\'s daily reports and every other project file\n'
               'into the PPC_Soleh database - no internet needed.', font=('Segoe UI', 9))
        rows = []
        try:      # the last 10 changes of PMS MANAGER (its updates cover this app): file written by PMS MANAGER, "date<TAB>text" a line
            with open(os.environ['PMS_CHANGES'], encoding='utf-8-sig') as f:
                rows = [('', '', *ln.rstrip('\r\n').split('\t', 1)) for ln in f if '\t' in ln][:10]
        except Exception:
            try:      # run on its own: the release list in the database
                rows = [r for r in db.query('EXEC PPC_Soleh.sitemon.usp_AppNotes @app = \'importer\'') if len(r) == 4]
            except Exception as e:
                print('About: release list not available:', e)
        nb = ttk.Notebook(self)
        nb.pack(fill='both', expand=True, padx=14)
        a = tk.Frame(nb, bg='white', padx=14, pady=10)
        nb.add(a, text='About')
        L(a, 'Developer: Mostafa Davoodi', fg='#1f6f8b', font=('Segoe UI', 11, 'bold'))
        L(a, 'ODCC - Oil Design and Construction Co. | Planning & Project Control', fg='#777', font=('Segoe UI', 8))
        L(a, 'Email: chobakk72@gmail.com\nPhone: +989035585175', font=('Segoe UI', 9))
        L(a, f'\nApp version: {ver}' + (f'  (release {rows[0][0]})' if rows and rows[0][0] else '') +
             f'\nUpdate checker version: {os.environ.get("PMS_CHECKER") or app_update.CHECKER_VERSION}\n{os.environ.get("PPC_SYNC_RESULT", "")}',
          font=('Segoe UI', 9), wraplength=520)
        c = tk.Frame(nb, bg='white')
        nb.add(c, text='Changes & latest updates')
        t = tk.Text(c, width=76, height=16, wrap='word', font=('Segoe UI', 9), relief='flat', padx=10, pady=8)
        sb = ttk.Scrollbar(c, command=t.yview)
        t.configure(yscrollcommand=sb.set)
        sb.pack(side='right', fill='y')
        t.pack(side='left', fill='both', expand=True)
        for r in rows:
            t.insert('end', (f'Release {r[0]}   ' if r[0] else '') + f'{r[2]}\n{r[3]}\n\n')
        if not rows:
            t.insert('end', 'The list of changes cannot be read from the server right now.')
        t.configure(state='disabled')
        bar = tk.Frame(self, bg='white')
        bar.pack(pady=12)
        ttk.Button(bar, text='Check for updates', command=self.check_updates).pack(side='left', padx=6)
        ttk.Button(bar, text='OK', command=self.destroy).pack(side='left', padx=6)
        self.bind('<Return>', lambda e: self.destroy())
        self.bind('<Escape>', lambda e: self.destroy())
        self.update_idletasks()
        x = app.winfo_rootx() + (app.winfo_width() - self.winfo_width()) // 2
        y = app.winfo_rooty() + (app.winfo_height() - self.winfo_height()) // 3
        self.geometry(f'+{max(x, 0)}+{max(y, 0)}')
        self.grab_set()

    def check_updates(self):
        """the whole PMS MANAGER updates as one (GitHub): its main program checks and says the result"""
        host = os.environ.get('PMS_HOST_EXE')
        if not host or not os.path.exists(host):
            messagebox.showinfo('Check for updates', 'Updates come with PMS MANAGER: open the Importer from PMS MANAGER and check again.', parent=self)
            return
        subprocess.Popen([host, '--check-updates'])


class OtherDialog(tk.Toplevel):
    """settings of a file the main loader does not know: target table, sheets, header row"""
    def __init__(self, app, job):
        super().__init__(app)
        self.app, self.job = app, job
        self.title('Generic import settings')
        self.transient(app)
        self.grab_set()
        ttk.Label(self, text=job.name, font=('Segoe UI', 10, 'bold')).grid(row=0, column=0, columnspan=2, sticky='w', padx=8, pady=6)
        ttk.Label(self, text='Table name (in schema imp):').grid(row=1, column=0, sticky='w', padx=8)
        self.v_ds = tk.StringVar(value=job.dataset)
        ttk.Entry(self, textvariable=self.v_ds, width=40).grid(row=1, column=1, sticky='w', padx=8, pady=3)
        ttk.Label(self, text='Header row (empty = saved rule or find it; 9, 9+10, 5/3, Sheet=9+10):').grid(row=2, column=0, sticky='w', padx=8)
        self.v_hr = tk.StringVar(value=str(job.header_row or ''))
        ttk.Entry(self, textvariable=self.v_hr, width=8).grid(row=2, column=1, sticky='w', padx=8, pady=3)
        ttk.Label(self, text='Sheets to import (none ticked = all visible sheets):').grid(row=3, column=0, columnspan=2, sticky='w', padx=8, pady=(8, 2))
        box = ttk.Frame(self)
        box.grid(row=4, column=0, columnspan=2, sticky='nsew', padx=8)
        self.lb = tk.Listbox(box, selectmode='multiple', height=12, width=60, exportselection=False)
        self.lb.pack(side='left', fill='both', expand=True)
        try:
            from ppc.xlsx import Workbook
            if not job.name.lower().endswith(EXCEL):
                raise ValueError('the sheet list is shown for .xlsx/.xlsm only; all visible sheets will be imported')
            wb = Workbook(job.path)
            names = [s + ('' if wb.states.get(s) == 'visible' else '   (hidden)') for s in wb.sheet_names()]
            wb.z.close()
        except Exception as e:
            names = []
            ttk.Label(self, text=f'Could not read the sheet list: {e}', foreground='red').grid(row=5, column=0, columnspan=2)
        self.names = [n.replace('   (hidden)', '') for n in names]
        for i, n in enumerate(names):
            self.lb.insert('end', n)
            if job.sheets and self.names[i] in job.sheets:
                self.lb.selection_set(i)
        ttk.Label(self, text='Same file name imported again = its rows are replaced. Different file names add up in one table.',
                  foreground='#555').grid(row=6, column=0, columnspan=2, sticky='w', padx=8, pady=4)
        b = ttk.Frame(self)
        b.grid(row=7, column=0, columnspan=2, pady=8)
        ttk.Button(b, text='OK', command=self.ok).pack(side='left', padx=4)
        ttk.Button(b, text='OK + Preview', command=lambda: self.ok(preview=True)).pack(side='left', padx=4)
        ttk.Button(b, text='Cancel', command=self.destroy).pack(side='left', padx=4)

    def ok(self, preview=False):
        ds = generic_import.table_name(self.v_ds.get().strip()) if self.v_ds.get().strip() else None
        if not ds:
            messagebox.showerror('Table name', 'Give a table name.', parent=self)
            return
        hr = self.v_hr.get().strip()
        if hr and not re.fullmatch(r'[^=;]+=[\d+/ ]+(;\s*[^=;]+=[\d+/ ]+)*;?|[\d+/ ]+', hr):
            messagebox.showerror('Header row', 'Use a row number (9), rows joined (9+10), a fallback (5/3), '
                                 'or per sheet: PMS-Overall=9+10; QTY Base=5/3', parent=self)
            return
        self.job.dataset = ds
        self.job.header_row = hr or None
        sel = [self.names[i] for i in self.lb.curselection()]
        self.job.sheets = sel or None
        self.app.set_row(self.job)
        self.destroy()
        if preview:
            PreviewDialog(self.app, self.job)


if __name__ == '__main__':
    try:
        import site_access          # 2026-11-24: accounts - sign in first (same accounts as PMS MANAGER Site Monitor)
        site_access.login_gate()
        app = App()
        try:
            site_access.attach(app)  # access log, report a bug / suggest on right-click, contractor PDFs into the database
        except Exception as _e:
            print('site_access.attach:', _e)
        app.report_callback_exception = lambda *a: traceback.print_exception(*a)
        # command line (2026-11-12): importer_app.pyw --add-folder DIR [--add-folder DIR2 ...] [--start]
        #   adds the folders like File > Add folder (sub-folders included) and, with --start, presses Import
        _args = sys.argv[1:]
        _dirs = [_args[i + 1] for i, a in enumerate(_args) if a == '--add-folder' and i + 1 < len(_args)]
        if _dirs:
            def _cli():
                app.v_recurse.set(True)
                for _d in _dirs:
                    app.msg(f'command line: adding folder {_d}')
                    app.add_paths(app.scan_folder(_d))
                app.nb.select(app.tab_imp)
                if '--start' in _args:
                    keep = app.v_skip.get()
                    if '--skip-loaded' in _args:      # resume a long load: files already in the database are skipped
                        app.v_skip.set(True)
                    app.start()
                    app.v_skip.set(keep)              # this run only - the saved option stays as it was
                    app.store_settings()
            app.after(2500, _cli)
        app.mainloop()
    except Exception:
        traceback.print_exc()
        try:
            r = tk.Tk()
            r.withdraw()
            messagebox.showerror('PMS MANAGER Importer', 'PMS MANAGER Importer could not start:\n\n' + traceback.format_exc()[-1500:] +
                                 f'\n\n(details in {_ERRLOG})')
        except Exception:
            pass
