"""Data behind plugins\\automation.py (2026-11-24): "What changed", the action history (meta.ActionLog),
Windows balloon notifications and the update-folder check.  Standard library only.

Every db.query costs ~2 s, so each function asks in ONE round trip; rows are written into a #temp table and
returned as ONE result set (the co-worker SQL helper only returns the last result set).
"""
import base64
import datetime as dt
import os
import subprocess

from . import db
from . import docindex as DI

MAIN, CNT = DI.MAIN_DB, DI.CNT_DB
NOWIN = 0x08000000 if os.name == 'nt' else 0
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def s(v):
    return '' if v in (None, 'NULL') else str(v)


def f(v):
    try:
        return None if v in (None, '', 'NULL') else float(v)
    except ValueError:
        return None


def clean(col):
    """a text column without tabs / new lines (they would break the row parsing)"""
    return f"REPLACE(REPLACE(REPLACE(CONVERT(nvarchar(4000), ISNULL({col}, '')), CHAR(9), ' '), CHAR(10), ' '), CHAR(13), ' ')"


# ------------------------------------------------------------------ 2  What changed
def what_changed(since, leaves_only=True, top=200, database=None):
    """since = datetime (files / loads / MOM actions changed after it); the activities are always last vs previous
    daily PMS day.  Returns dict(snap=[(id, day, loaded)...], acts=[...], files=[...], file_count={}, actions=[...], loads=[...])"""
    database = database or db.DATABASE
    cut = db.lit(since.replace(microsecond=0))
    leaf = 'AND a.IsLeaf = 1' if leaves_only else ''
    t = clean
    sql = f"""
CREATE TABLE #o (k varchar(4), a nvarchar(4000), b nvarchar(4000), c nvarchar(4000), d nvarchar(4000), e nvarchar(4000), g nvarchar(4000), h nvarchar(4000));
DECLARE @last int, @prev int;
SELECT TOP 1 @last = SnapshotID FROM dim.Snapshot WHERE SourceType = 'DailyPMS' ORDER BY DataDate DESC, SnapshotID DESC;
SELECT TOP 1 @prev = SnapshotID FROM dim.Snapshot WHERE SourceType = 'DailyPMS'
   AND DataDate < (SELECT DataDate FROM dim.Snapshot WHERE SnapshotID = @last) ORDER BY DataDate DESC, SnapshotID DESC;
INSERT #o (k, a, b, c) SELECT 'S', CAST(SnapshotID AS varchar(12)), CONVERT(varchar(10), DataDate, 23), CONVERT(varchar(16), LoadedAt, 120)
   FROM dim.Snapshot WHERE SnapshotID IN (@last, @prev);
INSERT #o (k, a, b, c, d, e, g, h)
SELECT TOP ({int(top)}) 'A', a.ActivityID, {t('a.ActivityName')}, {t('a.UnitCode')}, CAST(ISNULL(p0.ActualCum, 0) AS varchar(30)),
       CAST(p1.ActualCum AS varchar(30)), CAST((p1.ActualCum - ISNULL(p0.ActualCum, 0)) * ISNULL(p1.WF, 0) AS varchar(30)), CAST(a.LVL AS varchar(4))
  FROM fact.ActivityProgress p1
  JOIN dim.Activity a ON a.ActivityKey = p1.ActivityKey
  LEFT JOIN fact.ActivityProgress p0 ON p0.SnapshotID = @prev AND p0.ActivityKey = p1.ActivityKey
 WHERE p1.SnapshotID = @last AND ABS(p1.ActualCum - ISNULL(p0.ActualCum, 0)) > 0.0000001 {leaf}
 ORDER BY ABS((p1.ActualCum - ISNULL(p0.ActualCum, 0)) * ISNULL(p1.WF, 0)) DESC, a.ActivityID;
INSERT #o (k, a, b, c, d, e, g) SELECT TOP 400 'F', CONVERT(varchar(16), Indexed, 120), ISNULL(Category, ''), {t('Party')}, {t('Name')}, {t('Path')}, 'Our library'
  FROM doc.Files WHERE Indexed > {cut} AND Missing = 0 ORDER BY Indexed DESC;
INSERT #o (k, a, b, c) SELECT 'FN', 'Our library', ISNULL(Category, '?'), CAST(COUNT(*) AS varchar(12)) FROM doc.Files WHERE Indexed > {cut} AND Missing = 0 GROUP BY Category;
IF DATABASEPROPERTYEX('{CNT}', 'Status') = 'ONLINE' AND OBJECT_ID('[{CNT}].doc.Files') IS NOT NULL
BEGIN
  EXEC('INSERT #o (k, a, b, c, d, e, g) SELECT TOP 400 ''F'', CONVERT(varchar(16), Indexed, 120), ISNULL(Category, ''''), ' +
       'REPLACE(ISNULL(Party, ''''), CHAR(9), '' ''), REPLACE(ISNULL(Name, ''''), CHAR(9), '' ''), REPLACE(ISNULL(Path, ''''), CHAR(9), '' ''), ''Contractor library'' ' +
       'FROM [{CNT}].doc.Files WHERE Indexed > ''{since:%Y-%m-%d %H:%M:%S}'' AND Missing = 0 ORDER BY Indexed DESC;' +
       'INSERT #o (k, a, b, c) SELECT ''FN'', ''Contractor library'', ISNULL(Category, ''?''), CAST(COUNT(*) AS varchar(12)) ' +
       'FROM [{CNT}].doc.Files WHERE Indexed > ''{since:%Y-%m-%d %H:%M:%S}'' AND Missing = 0 GROUP BY Category');
END
IF OBJECT_ID('doc.ActionStatus') IS NOT NULL AND OBJECT_ID('doc.MomAction') IS NOT NULL
  EXEC('INSERT #o (k, a, b, c, d, e, g, h) SELECT TOP 300 ''M'', CONVERT(varchar(16), s.Changed, 120), ISNULL(s.Status, ''''), ISNULL(s.ByUser, ''''), ' +
       'ISNULL(m.ItemNo, ''''), LEFT(REPLACE(REPLACE(ISNULL(m.Description, ''''), CHAR(9), '' ''), CHAR(10), '' ''), 400), ISNULL(m.Responsible, ''''), ISNULL(fl.Name, '''') ' +
       'FROM doc.ActionStatus s LEFT JOIN doc.MomAction m ON m.FileID = s.FileID AND m.TableNo = s.TableNo AND m.RowNo = s.RowNo ' +
       'LEFT JOIN doc.Files fl ON fl.FileID = s.FileID WHERE s.Changed > ''{since:%Y-%m-%d %H:%M:%S}'' ORDER BY s.Changed DESC');
INSERT #o (k, a, b, c, d, e, g) SELECT TOP 300 'L', CONVERT(varchar(16), LoadedAt, 120), SourceType, CONVERT(varchar(10), DataDate, 23),
       {t('FileName')}, {t('LoadedBy')}, CAST(SnapshotID AS varchar(12))
  FROM dim.Snapshot WHERE LoadedAt > {cut} ORDER BY LoadedAt DESC;
SELECT k, a, b, c, d, e, g, h FROM #o;"""
    rows = db.query(sql, database=database)
    out = {'snap': [], 'acts': [], 'files': [], 'file_count': {}, 'actions': [], 'loads': []}
    for r in rows:
        r = [s(x) for x in r] + [''] * 8
        k = r[0]
        if k == 'S':
            out['snap'].append((r[1], r[2], r[3]))
        elif k == 'A':
            out['acts'].append([r[1], r[2], r[3], f(r[4]), f(r[5]), f(r[6]), r[7]])
        elif k == 'F':
            out['files'].append(r[1:7])
        elif k == 'FN':
            out['file_count'][(r[1], r[2])] = int(f(r[3]) or 0)
        elif k == 'M':
            out['actions'].append(r[1:8])
        elif k == 'L':
            out['loads'].append(r[1:7])
    out['snap'].sort(key=lambda x: x[1])
    out['files'].sort(key=lambda x: x[0], reverse=True)
    out['closed'] = [a for a in out['actions'] if a[1].lower() in ('closed', 'done', 'close', 'finished', 'ok')]
    return out


# ------------------------------------------------------------------ 33  action history  meta.ActionLog
ENSURE = """IF SCHEMA_ID('meta') IS NULL EXEC('CREATE SCHEMA meta');
IF OBJECT_ID('meta.ActionLog') IS NULL
  CREATE TABLE meta.ActionLog (ID int IDENTITY(1, 1) PRIMARY KEY, [When] datetime2(0) NOT NULL DEFAULT SYSDATETIME(),
                               ByUser nvarchar(128) NULL, Action nvarchar(100) NOT NULL, Detail nvarchar(max) NULL);
"""


def who():
    return f"{os.environ.get('USERNAME', '?')}@{os.environ.get('COMPUTERNAME', '?')}"


def log_action(action, detail=''):
    """one row in meta.ActionLog (main database); never raises, returns True when written"""
    try:
        db.query(ENSURE + f"INSERT meta.ActionLog (ByUser, Action, Detail) VALUES ({db.lit(who())}, {db.lit(action[:100])}, {db.lit(detail[:4000])});",
                 database=MAIN)
        return True
    except Exception:
        return False


def history(text='', action='', days=90, limit=2000):
    """[(When, ByUser, Action, Detail)] newest first, plus the list of distinct actions"""
    w = [f"[When] > DATEADD(day, -{int(days)}, SYSDATETIME())"] if days else ['1 = 1']
    if text:
        q = db.lit('%' + text.replace('[', '[[]').replace('%', '[%]') + '%')
        w.append(f"(Detail LIKE {q} OR ByUser LIKE {q} OR Action LIKE {q})")
    if action:
        w.append(f"Action = {db.lit(action)}")
    sql = ENSURE + f"""SELECT * FROM (SELECT TOP ({int(limit)}) 'R' k, CONVERT(varchar(19), [When], 120) w, ISNULL(ByUser, '') u, Action a,
  {clean('Detail')} d FROM meta.ActionLog WHERE {' AND '.join(w)} ORDER BY [When] DESC, ID DESC) x
UNION ALL SELECT 'A', '', '', Action, CAST(COUNT(*) AS varchar(12)) FROM meta.ActionLog GROUP BY Action"""
    rows = db.query(sql, database=MAIN)
    recs = sorted(([s(x) for x in r[1:5]] for r in rows if r[0] == 'R'), key=lambda r: r[0], reverse=True)
    acts = sorted(s(r[3]) for r in rows if r[0] == 'A')
    return recs, acts


# ------------------------------------------------------------------ 1 / 15  Windows notification (balloon)
def notify(title, text, level='info', seconds=8):
    """a Windows balloon from the tray (System.Windows.Forms.NotifyIcon through a hidden PowerShell); never waits"""
    icon = {'error': 'Error', 'warning': 'Warning'}.get(level, 'Info')
    sysicon = {'error': 'Error', 'warning': 'Warning'}.get(level, 'Information')
    q = lambda x: x.replace("'", "''")
    ico = os.path.join(APP_DIR, 'assets', 'app.ico')
    load_icon = (f"try {{ $n.Icon = New-Object System.Drawing.Icon('{q(ico)}') }} catch {{ $n.Icon = [System.Drawing.SystemIcons]::{sysicon} }};"
                 if os.path.exists(ico) else f"$n.Icon = [System.Drawing.SystemIcons]::{sysicon};")
    ps = ("Add-Type -AssemblyName System.Windows.Forms; Add-Type -AssemblyName System.Drawing;"
          "$n = New-Object System.Windows.Forms.NotifyIcon;" + load_icon +
          f"$n.Text = 'PMS MANAGER Importer'; $n.BalloonTipTitle = '{q(title[:60])}'; $n.BalloonTipText = '{q(text[:250] or ' ')}';"
          f"$n.BalloonTipIcon = '{icon}'; $n.Visible = $true; $n.ShowBalloonTip({int(seconds) * 1000});"
          f"Start-Sleep -Seconds {int(seconds) + 2}; $n.Dispose()")
    enc = base64.b64encode(ps.encode('utf-16-le')).decode()
    try:
        subprocess.Popen(['powershell', '-NoProfile', '-NonInteractive', '-WindowStyle', 'Hidden', '-ExecutionPolicy', 'Bypass',
                          '-EncodedCommand', enc], creationflags=NOWIN, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, close_fds=True)
        return True
    except Exception:
        return False


# ------------------------------------------------------------------ 34  newer release (source in the database)
def release_status():
    """read-only check through app_update (tools\\appsource.ps1 status, ~1 s): dict(enabled, line, base, newest, by, newer).
    The one-file exe is gone (release 7): a newer release is taken by the app's own start hook, so "newer" means
    someone stored a release after this app was started - restart the app to get it."""
    import re
    import sys
    if APP_DIR not in sys.path:
        sys.path.insert(0, APP_DIR)
    try:
        import app_update as U
    except Exception:
        return {'enabled': False, 'line': 'app_update.py not in this copy', 'newer': False}
    if not U.enabled():
        return {'enabled': False, 'line': 'release check not available in this copy', 'newer': False}
    code, text = U.run('status', timeout=60)
    line = (text.strip().splitlines() or [''])[-1]
    m = re.search(r'based on release (\d+)', text)
    n = re.search(r'the newest release is (\d+)(?: \(([^)]*)\))?', text)
    base = int(m.group(1)) if m else None
    newest = int(n.group(1)) if n else base
    return {'enabled': True, 'code': code, 'line': line, 'base': base, 'newest': newest, 'by': (n.group(2) if n and n.group(2) else ''),
            'newer': bool(base and newest and newest > base)}
