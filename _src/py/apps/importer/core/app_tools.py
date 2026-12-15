"""
Helpers for the PMS MANAGER Importer app and the scheduled load (added 2026-11-10). Standard library only.

    lock_info / clear_lock          who holds loads\\daily_load.lock, is that program still running
    task_info / run_task_now        the Windows task "PPC - Daily PMS load"
    new_files                       what the automatic load would pick up now (daily, weekly DBs, 6 Month Plan)
    missing_report                  every file on Z: that is not in the database yet (whole history)
    recent_loads / undo_*           take a wrong load out again
    quick_check                     compare the newest load with the one before (big jumps = bad file?)
    search / export_xlsx            find what was loaded; save any table to Excel
    jalali / parse_date             Persian dates (1405.08.15) next to Gregorian
    load_settings / save_settings   the app remembers its options
    record_failure                  a Windows notice (+ optional Outlook mail) when the scheduled load fails

    python -I app_tools.py check     quick check of the newest loads (prints the report)
"""
import csv, datetime as dt, io, json, os, re, subprocess, sys, time, zipfile
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from ppc import db, parsers  # noqa: E402
from ppc.dates import gregorian_to_jalali, jalali_to_gregorian  # noqa: E402
import generic_import as gi  # noqa: E402

LOADS = os.path.join(HERE, 'loads')
LOCK = os.path.join(LOADS, 'daily_load.lock')
DAILY_LOG = os.path.join(LOADS, 'daily_load.log')
LOAD_LOG = os.path.join(LOADS, 'load_log.txt')
SETTINGS = os.path.join(LOADS, 'importer_settings.json')
FAILURE = os.path.join(LOADS, 'last_failure.json')
CHECK_FILE = os.path.join(LOADS, 'quick_check.txt')
TASK = 'PPC - Daily PMS load'
NOWIN = 0x08000000 if os.name == 'nt' else 0
# temp files: tmp in the per-PC data folder (PPC_DATA)
TMPDIR = os.path.join(os.environ.get('PPC_DATA') or os.path.join(HERE, 'loads'), 'tmp')


def _run(cmd, timeout=60):
    r = subprocess.run(cmd, capture_output=True, text=True, errors='replace', timeout=timeout, creationflags=NOWIN)
    return r.returncode, (r.stdout or '') + (r.stderr or '')


# ================================================================== Persian (Jalali) dates
def jalali(d):
    if not d:
        return ''
    if isinstance(d, str):
        try:
            d = dt.date.fromisoformat(d[:10])
        except ValueError:
            return ''
    y, m, dd = gregorian_to_jalali(d)
    return f'{y}.{m:02d}.{dd:02d}'


def both(d):
    """'2026-11-06 (1405.08.15)'"""
    if not d or d in ('NULL', ''):
        return ''
    s = d if isinstance(d, str) else d.isoformat()
    j = jalali(s)
    return f'{s[:10]} ({j})' if j else s


def parse_date(s):
    """2026-11-06, 2026.11.06, 2026/11/06 or Persian 1405.08.15 / 1405-08-15 -> date (ValueError if not a date)"""
    m = re.fullmatch(r'\s*(\d{4})[-./](\d{1,2})[-./](\d{1,2})\s*', s or '')
    if not m:
        raise ValueError(f'not a date: {s!r}')
    y, mo, d = (int(x) for x in m.groups())
    if y < 1700:
        return jalali_to_gregorian(y, mo, d)
    return dt.date(y, mo, d)


# ================================================================== lock file
def pid_alive(pid):
    try:
        rc, out = _run(['tasklist', '/FI', f'PID eq {int(pid)}', '/NH', '/FO', 'CSV'], 20)
    except Exception:
        return None
    return f'"{int(pid)}"' in out


def lock_info():
    """None when there is no lock, else who / pid / since / age_min / alive / stale"""
    if not os.path.exists(LOCK):
        return None
    try:
        txt = open(LOCK, encoding='utf-8', errors='replace').read().strip()
    except OSError:
        txt = ''
    since = dt.datetime.fromtimestamp(os.path.getmtime(LOCK))
    m = re.search(r'(\d+)\s*$', txt)
    pid = int(m.group(1)) if m else None
    if txt.startswith('PMS MANAGER Importer'):
        who = 'the PMS MANAGER Importer app'
    elif txt.startswith('weekly_6m_load'):
        who = 'the 6 Month Plan loader (command window)'
    elif txt.isdigit():
        who = 'the scheduled load (daily_load.py) or load.py from a command window'
    else:
        who = txt or 'unknown'
    alive = pid_alive(pid) if pid else None
    age = (dt.datetime.now() - since).total_seconds() / 60
    return {'who': who, 'pid': pid, 'since': since, 'age_min': age, 'alive': alive,
            'stale': alive is False or age > 6 * 60, 'mine': pid == os.getpid()}


def lock_text(li=None):
    li = li if li is not None else lock_info()
    if not li:
        return 'free - no load is running'
    state = ('still running' if li['alive'] else 'NOT running any more (left over)' if li['alive'] is False
             else 'unknown if running')
    return (f"held by {li['who']}, program {li['pid'] or '?'} {state}, since {li['since']:%Y-%m-%d %H:%M} "
            f"({li['age_min']:.0f} min)")


def clear_lock():
    try:
        os.remove(LOCK)
        return True
    except OSError:
        return False


# ================================================================== shared lock in the database (several PCs, 2026-11-11)
# The lock file only protects this PC. Loads can also run from another PC, so every load also takes a row in
# etl.AppLock: one load at a time over all PCs. A holder that has not reported for DB_LOCK_STALE_MIN minutes is
# treated as gone (crashed / PC switched off).
DB_LOCK_STALE_MIN = 90


def me():
    return f"{os.environ.get('USERNAME', '?')}@{os.environ.get('COMPUTERNAME', '?')}#{os.getpid()}"


def _ensure_lock_table():
    db.query("IF OBJECT_ID('etl.AppLock') IS NULL CREATE TABLE etl.AppLock (Name varchar(40) NOT NULL PRIMARY KEY, "
             "Holder nvarchar(200) NULL, What nvarchar(200) NULL, Since datetime2(0) NULL, Heartbeat datetime2(0) NULL)")


def db_lock_acquire(what='load', holder=None):
    """(True, None) when we hold the shared lock now, else (False, info dict of the holder)"""
    holder = holder or me()
    _ensure_lock_table()
    r = db.query(
        "SET XACT_ABORT ON; BEGIN TRAN; "
        "IF NOT EXISTS (SELECT 1 FROM etl.AppLock WITH (UPDLOCK, HOLDLOCK) WHERE Name = 'load') "
        "INSERT etl.AppLock (Name) VALUES ('load'); "
        f"UPDATE etl.AppLock SET Holder = {db.lit(holder)}, What = {db.lit(what)}, Since = SYSDATETIME(), Heartbeat = SYSDATETIME() "
        f"WHERE Name = 'load' AND (Holder IS NULL OR Holder = {db.lit(holder)} OR Heartbeat < DATEADD(minute, -{DB_LOCK_STALE_MIN}, SYSDATETIME())); "
        "COMMIT; SELECT Holder, What, CONVERT(varchar(19), Since, 120), DATEDIFF(minute, Heartbeat, SYSDATETIME()) FROM etl.AppLock WHERE Name = 'load'")
    h = r[-1] if r else None
    if h and h[0] == holder:
        return True, None
    return False, {'holder': h[0], 'what': h[1], 'since': h[2], 'quiet_min': int(h[3] or 0)} if h else None


def db_lock_heartbeat(holder=None):
    try:
        db.query(f"UPDATE etl.AppLock SET Heartbeat = SYSDATETIME() WHERE Name = 'load' AND Holder = {db.lit(holder or me())}")
    except Exception:
        pass


def db_lock_release(holder=None):
    try:
        db.query(f"UPDATE etl.AppLock SET Holder = NULL, What = NULL WHERE Name = 'load' AND Holder = {db.lit(holder or me())}")
    except Exception:
        pass


def db_lock_info():
    """None when free, else holder / what / since / quiet_min / stale"""
    try:
        r = db.query("IF OBJECT_ID('etl.AppLock') IS NOT NULL SELECT Holder, What, CONVERT(varchar(19), Since, 120), "
                     "DATEDIFF(minute, Heartbeat, SYSDATETIME()) FROM etl.AppLock WHERE Name = 'load' AND Holder IS NOT NULL")
    except Exception:
        return None
    if not r:
        return None
    h = r[-1]
    q = int(h[3] or 0)
    who, _, pid = (h[0] or '').rpartition('#')
    dead = who == me().rpartition('#')[0] and pid.isdigit() and pid_alive(pid) is False
    return {'holder': h[0], 'what': h[1], 'since': h[2], 'quiet_min': q, 'stale': q >= DB_LOCK_STALE_MIN or dead, 'dead': dead}


def db_lock_text(i):
    if not i:
        return 'free'
    who = i['holder'].split('#')[0]
    return f"{who} ({i['what']}) since {i['since'][11:16]}" + (' - looks left over' if i['stale'] else '')


def db_lock_clear():
    db.query("UPDATE etl.AppLock SET Holder = NULL, What = NULL WHERE Name = 'load'")


# ================================================================== scheduled task
def task_info():
    try:
        rc, out = _run(['schtasks', '/query', '/tn', TASK, '/fo', 'csv', '/v'], 30)
    except Exception as e:
        return {'error': str(e)}
    if rc != 0:
        return {'error': out.strip()[:300]}
    rows = list(csv.DictReader(io.StringIO(out)))
    if not rows:
        return {'error': 'task not found'}
    r = rows[0]
    res = r.get('Last Result', '')
    return {'last_run': r.get('Last Run Time', ''), 'last_result': res, 'next_run': r.get('Next Run Time', ''),
            'status': r.get('Status', ''), 'ok': res.strip() in ('0', '0x0')}


def run_task_now():
    rc, out = _run(['schtasks', '/run', '/tn', TASK], 30)
    return rc == 0, out.strip()


def tail(path, n=40):
    if not os.path.exists(path):
        return []
    with open(path, encoding='utf-8', errors='replace') as f:
        return [l.rstrip('\n') for l in f.readlines()[-n:]]


# ================================================================== what is new / missing
def _loaded_names():
    rows = db.query("SELECT LOWER(FileName), CONVERT(varchar(19), MAX(FileModified), 120) FROM dim.Snapshot GROUP BY LOWER(FileName)")
    out = {}
    for r in rows:
        if len(r) == 2:
            try:
                out[r[0]] = dt.datetime.strptime(r[1], '%Y-%m-%d %H:%M:%S')
            except ValueError:
                out[r[0]] = dt.datetime.min
    return out


P1_DAILY_ROOT = ''      # Phase 1 is not used in PMS MANAGER: nothing is read


def _p1_daily_files(months=None):
    """Phase 1 daily CSM reports on Z: (all, or only the month folders of the given (year, month) list): {date: newest path}"""
    from ppc import parsers_p1
    best = {}
    if not os.path.isdir(P1_DAILY_ROOT):
        return best
    for y in sorted(os.listdir(P1_DAILY_ROOT)):
        if not re.fullmatch(r'\d{4}', y):
            continue
        ydir = os.path.join(P1_DAILY_ROOT, y)
        for mdir in os.listdir(ydir):
            m = re.match(r'\s*(\d{1,2})\s*\)', mdir)
            if months is not None and not (m and (int(y), int(m.group(1))) in months):
                continue
            for r_, dirs, names in os.walk(os.path.join(ydir, mdir)):
                dirs[:] = [d for d in dirs if d.lower() != 'contractors' and not gi.skip_dir(d)]
                for n in names:
                    if gi.skip_name(n) or not parsers_p1.is_daily(n):
                        continue
                    d = parsers_p1.date_from_name(n)
                    p = os.path.join(r_, n)
                    if d and (d not in best or gi.version_rank(p) > gi.version_rank(best[d])):
                        best[d] = p
    return best


def _p1_new_files():
    today = dt.date.today()
    prev = today.replace(day=1) - dt.timedelta(days=1)
    loaded = _loaded_names()
    have = {r[0] for r in db.query("SELECT CONVERT(varchar(10), DataDate, 23) FROM dim.Snapshot WHERE SourceType = 'DailyPMS'") if r}
    files, waiting = [], []
    for d, p in sorted(_p1_daily_files({(today.year, today.month), (prev.year, prev.month)}).items()):
        n = os.path.basename(p).lower()
        mtime = dt.datetime.fromtimestamp(os.path.getmtime(p)).replace(microsecond=0)
        if (n in loaded and mtime <= loaded[n]) or (n not in loaded and d.isoformat() in have):
            continue
        if time.time() - os.path.getmtime(p) < 15 * 60 or os.path.exists(os.path.join(os.path.dirname(p), '~$' + os.path.basename(p))):
            waiting.append(os.path.basename(p))
            continue
        files.append(p)
    return files, waiting, []


def new_files():
    """what the automatic load would pick up now: (files, waiting names, password-protected paths)"""
    from ppc import phase
    if phase.IS_P1:          # Phase 1: its own daily CSM reports (no weekly DBs / 6 Month Plan there)
        return _p1_new_files()
    import daily_load
    import weekly_6m_load as w6
    loaded = _loaded_names()
    files, waiting = [], []
    now = time.time()
    for f in daily_load.candidates(dt.date.today()) + daily_load.weekly_candidates():
        name = os.path.basename(f).lower()
        mtime = dt.datetime.fromtimestamp(os.path.getmtime(f)).replace(microsecond=0)
        if name in loaded and mtime <= loaded[name]:
            continue
        if daily_load.is_open_in_excel(f) or now - os.path.getmtime(f) < daily_load.MIN_AGE_MIN * 60:
            waiting.append(os.path.basename(f))
            continue
        files.append(f)
    todo, wait2, prot = w6.pending(False)
    todo = sixm_not_in_db(todo)
    return files + [p for _, p in todo], waiting + wait2, prot


def sixm_not_in_db(todo):
    """keep only the 6 Month Plan files the database does not have yet (same path, same or newer save time).
    The loader's state file lives on one PC; the database is the same for every PC."""
    if not todo:
        return todo
    try:
        rows = db.query("IF OBJECT_ID('imp.ImportLog') IS NOT NULL SELECT LOWER(SourcePath), CONVERT(varchar(19), MAX(FileModified), 120) "
                        "FROM imp.ImportLog WHERE TableName LIKE 'imp.SixM%' GROUP BY LOWER(SourcePath)")
    except Exception:
        return todo
    have = {}
    for r in rows:
        if len(r) == 2 and r[1] not in ('NULL', ''):
            have[r[0]] = dt.datetime.strptime(r[1], '%Y-%m-%d %H:%M:%S')
    out = []
    for w, p in todo:
        m = dt.datetime.fromtimestamp(os.path.getmtime(p)).replace(microsecond=0)
        if p.lower() in have and m <= have[p.lower()]:
            continue
        out.append((w, p))
    return out


def missing_report(progress=lambda s: None):
    """every daily PMS / weekly DB / 6 Month Plan file on the share that is not in the database:
    list of dicts kind, date, path, why"""
    from ppc import phase
    if phase.IS_P1:
        progress('looking through the Phase 1 daily report folders (CSM) ...')
        have = {r[0] for r in db.query("SELECT CONVERT(varchar(10), DataDate, 23) FROM dim.Snapshot WHERE SourceType = 'DailyPMS'") if r}
        loaded = _loaded_names()
        return [{'kind': 'Daily PMS (Phase 1)', 'date': d, 'path': p, 'why': 'day not in the database'}
                for d, p in sorted(_p1_daily_files().items())
                if d.isoformat() not in have and os.path.basename(p).lower() not in loaded]
    import daily_load
    import weekly_6m_load as w6
    loaded = _loaded_names()
    have = {(r[0], r[1]) for r in db.query("SELECT SourceType, CONVERT(varchar(10), DataDate, 23) FROM dim.Snapshot") if len(r) == 2}
    out = []
    # daily PMS: every month folder of every year
    progress('looking through the daily report folders ...')
    best = {}
    root = daily_load.ROOT
    for y in sorted(os.listdir(root)) if os.path.isdir(root) else []:
        if not re.fullmatch(r'\d{4}', y):
            continue
        for r_, dirs, names in os.walk(os.path.join(root, y)):
            dirs[:] = [d for d in dirs if d.lower() != 'contractors' and not gi.skip_dir(d)]
            for n in names:
                low = n.lower()
                if not (low.startswith('csm-dr-p2') and low.endswith(('.xlsx', '.xlsm'))) or gi.skip_name(n):
                    continue
                p = os.path.join(r_, n)
                d = parsers.date_from_name(n)
                if d is None:
                    continue
                if d not in best or gi.version_rank(p) > gi.version_rank(best[d]):
                    best[d] = p
        progress(f'daily folders {y} done ...')
    names_by_date = {}
    for d, p in best.items():
        names_by_date.setdefault(d, p)
    for d in sorted(best):
        p = best[d]
        if os.path.basename(p).lower() in loaded or ('DailyPMS', d.isoformat()) in have:
            continue
        out.append({'kind': 'Daily PMS', 'date': d, 'path': p, 'why': 'day not in the database'})
    # weekly contractor DBs + Mobilization in every weekly meeting folder
    progress('looking through the weekly meeting folders ...')
    for wdate, wd in w6.week_folders(True):
        for r_, dirs, names in os.walk(wd):
            dirs[:] = [d for d in dirs if not gi.skip_dir(d)]
            for n in names:
                if not n.lower().endswith(('.xlsx', '.xlsm')) or gi.skip_name(n):
                    continue
                k = parsers.detect(n)
                if k not in ('WeeklyEHD', 'WeeklyFRJ', 'WeeklySOI', 'Mobilization'):
                    continue
                d = parsers.date_from_name(n)
                if n.lower() in loaded or (d and (k, d.isoformat()) in have):
                    continue
                out.append({'kind': k, 'date': d or wdate, 'path': os.path.join(r_, n), 'why': 'file not in the database'})
    # 6 Month Plan
    progress('checking the 6 Month Plan folders ...')
    todo, waiting, prot = w6.pending(True)
    for wdate, p in sixm_not_in_db(todo):
        out.append({'kind': '6 Month Plan', 'date': wdate, 'path': p, 'why': 'new or changed since last load'})
    return out


# ================================================================== undo
def recent_loads(n=40):
    """newest loads first: dicts kind ('snapshot' | 'import'), ids, what, file, path, date, at, rows"""
    out = []
    for r in db.query(f"SELECT TOP {int(n)} SnapshotID, SourceType, CONVERT(varchar(10), DataDate, 23), FileName, "
                      "CONVERT(varchar(19), LoadedAt, 120), ISNULL(FilePath, '') FROM dim.Snapshot ORDER BY SnapshotID DESC"):
        if len(r) == 6:
            out.append({'kind': 'snapshot', 'ids': [int(r[0])], 'what': r[1], 'date': r[2], 'file': r[3], 'at': r[4], 'rows': '', 'path': r[5]})
    try:
        rows = db.query("IF OBJECT_ID('imp.ImportLog') IS NOT NULL SELECT TOP 400 ImportID, TableName, SourceFile, "
                        "ISNULL(SourcePath, SourceFile), RowsLoaded, CONVERT(varchar(19), ImportedAt, 120) FROM imp.ImportLog ORDER BY ImportID DESC")
    except Exception:
        rows = []
    groups = []
    for r in rows:
        if len(r) != 6:
            continue
        iid, tbl, f, path, nrows, at = r
        g = groups[-1] if groups else None
        # the sheets of one file import are consecutive ImportIDs with the same path, written within a few minutes
        if g and g['path'] == path and abs((dt.datetime.fromisoformat(g['at']) - dt.datetime.fromisoformat(at)).total_seconds()) < 900:
            g['ids'].append(int(iid))
            g['tables'].add(tbl)
            g['rows'] += int(nrows or 0)
            g['at'] = at
        else:
            groups.append({'kind': 'import', 'ids': [int(iid)], 'what': 'Other (imp)', 'date': '', 'file': f, 'path': path,
                           'at': at, 'rows': int(nrows or 0), 'tables': {tbl}})
    out += groups[:n]
    out.sort(key=lambda x: x['at'], reverse=True)
    return out[:n]


def _snapshot_fks():
    return [(r[0], r[1], r[2] == '1') for r in db.query(
        "SELECT OBJECT_SCHEMA_NAME(fk.parent_object_id)+'.'+OBJECT_NAME(fk.parent_object_id), "
        "COL_NAME(fkc.parent_object_id, fkc.parent_column_id), CONVERT(int, c.is_nullable) FROM sys.foreign_keys fk "
        "JOIN sys.foreign_key_columns fkc ON fkc.constraint_object_id = fk.object_id "
        "JOIN sys.columns c ON c.object_id = fkc.parent_object_id AND c.column_id = fkc.parent_column_id "
        "WHERE fk.referenced_object_id = OBJECT_ID('dim.Snapshot')") if len(r) == 3]


def undo_snapshot(sid):
    """remove one loaded file (daily / weekly / mobilization / cost): every row that hangs on the snapshot.
    The actual S-curve values it wrote stay until the next daily file replaces them."""
    sid = int(sid)
    info = db.query(f"SELECT SourceType, CONVERT(varchar(10), DataDate, 23), FileName FROM dim.Snapshot WHERE SnapshotID = {sid}")
    if not info:
        return f'snapshot {sid} is not in the database (already removed?)'
    kind, date, name = info[0]
    stmts = []
    for tbl, col, nullable in _snapshot_fks():
        t = '.'.join(f'[{x}]' for x in tbl.split('.'))
        stmts.append(f'UPDATE {t} SET [{col}] = NULL WHERE [{col}] = {sid};' if nullable else f'DELETE {t} WHERE [{col}] = {sid};')
    stmts.append(f'UPDATE dim.PlanVersion SET FromSnapshotID = NULL WHERE FromSnapshotID = {sid};')
    stmts.append(f'DELETE dim.Snapshot WHERE SnapshotID = {sid};')
    if kind == 'DailyPMS':      # Soleh's own daily report also fills soleh.* by date (soleh.PlanCurve is the newest file's only: left as is)
        stmts.append(f"IF OBJECT_ID('soleh.Report') IS NOT NULL DELETE soleh.Progress WHERE ReportDate = '{date}'; "
                     f"IF OBJECT_ID('soleh.Report') IS NOT NULL DELETE soleh.Material WHERE ReportDate = '{date}'; "
                     f"IF OBJECT_ID('soleh.Report') IS NOT NULL DELETE soleh.DayFact WHERE ReportDate = '{date}'; "
                     f"IF OBJECT_ID('soleh.Report') IS NOT NULL DELETE soleh.Report WHERE ReportDate = '{date}';")
    db.query('SET XACT_ABORT ON; BEGIN TRAN; ' + ' '.join(stmts) + ' COMMIT;')
    notes = []
    if kind == 'DailyPMS':
        try:
            db.query("IF OBJECT_ID('etl.usp_RefreshPlanCurveLatest') IS NOT NULL EXEC etl.usp_RefreshPlanCurveLatest")
        except Exception as e:
            notes.append(f'plan curve refresh failed: {str(e)[:150]}')
    try:
        db.query("IF OBJECT_ID('risk.usp_RefreshIndicators') IS NOT NULL EXEC risk.usp_RefreshIndicators")
    except Exception:
        pass
    return f'removed {kind} {date} ({name}), snapshot {sid}' + ('; ' + '; '.join(notes) if notes else '')


def undo_import(ids):
    """remove the rows of 'Other' imports (imp schema) by ImportID"""
    done = []
    for iid in ids:
        iid = int(iid)
        r = db.query(f"SELECT TableName, SourceFile FROM imp.ImportLog WHERE ImportID = {iid}")
        if not r:
            continue
        tbl, f = r[0]
        sch, t = tbl.split('.', 1) if '.' in tbl else ('imp', tbl)
        for x in (t, t + '__ByDate'):
            db.query(f"IF OBJECT_ID(N'{sch}.[{x}]') IS NOT NULL AND COL_LENGTH(N'{sch}.[{x}]', '_ImportID') IS NOT NULL "
                     f"DELETE {sch}.[{x}] WHERE _ImportID = {iid}")
        for x in ('DocText', 'DocTable', 'DocChart'):
            db.query(f"IF OBJECT_ID(N'imp.{x}') IS NOT NULL DELETE imp.{x} WHERE _ImportID = {iid}")
        db.query(f"DELETE imp.ImportLog WHERE ImportID = {iid}")
        done.append(f'{tbl}')
    return f'removed {len(done)} sheet import(s): ' + ', '.join(sorted(set(done)))


def datasets():
    """whole datasets for "Delete data": dicts key, title, extra, kind ('snapshot' | 'import'), ids (newest first)"""
    out = []
    for r in db.query("SELECT SourceType, COUNT(*), CONVERT(varchar(10), MIN(DataDate), 23), CONVERT(varchar(10), MAX(DataDate), 23) "
                      "FROM dim.Snapshot WHERE SourceType <> 'P6' GROUP BY SourceType ORDER BY 1"):
        if len(r) == 4:
            ids = [int(x[0]) for x in db.query(f"SELECT SnapshotID FROM dim.Snapshot WHERE SourceType = {db.lit(r[0])} ORDER BY DataDate DESC")]
            out.append({'key': 'snap:' + r[0], 'title': r[0], 'extra': f'{r[1]} load(s), {r[2]} to {r[3]}', 'kind': 'snapshot', 'ids': ids})
    try:
        rows = db.query("IF OBJECT_ID('imp.ImportLog') IS NOT NULL SELECT TableName, ImportID, ISNULL(RowsLoaded, 0) FROM imp.ImportLog ORDER BY ImportID DESC")
    except Exception:
        rows = []
    by = {}
    for r in rows:
        if len(r) == 3:
            g = by.setdefault(r[0], {'key': 'imp:' + r[0], 'title': r[0], 'kind': 'import', 'ids': [], 'rows': 0})
            g['ids'].append(int(r[1]))
            g['rows'] += int(r[2] or 0)
    for t in sorted(by):
        g = by.pop(t)
        g['extra'] = f"{len(g['ids'])} sheet import(s), {g.pop('rows')} rows"
        out.append(g)
    return out


# ================================================================== quick check after a load
def quick_check(since=None):
    """compare the newest load of every type with the one before it. since = only types loaded at/after this time.
    Returns [(level 'ok'|'warn'|'err', text)] and writes loads\\quick_check.txt"""
    out = []
    flt = f" AND LoadedAt >= '{since:%Y-%m-%d %H:%M:%S}'" if since else ''
    types = [r[0] for r in db.query(f"SELECT DISTINCT SourceType FROM dim.Snapshot WHERE 1=1{flt}") if r]
    fks = [(t, c) for t, c, nullable in _snapshot_fks() if not nullable and not t.startswith('qc.')]
    for st in sorted(types):
        snaps = db.query(f"SELECT TOP 2 SnapshotID, CONVERT(varchar(10), DataDate, 23) FROM dim.Snapshot "
                         f"WHERE SourceType = '{st}' ORDER BY DataDate DESC")
        if len(snaps) < 2:
            out.append(('ok', f'{st}: first file of this type, nothing to compare'))
            continue
        (s1, d1), (s0, d0) = snaps
        flagged = False
        sel = ' UNION ALL '.join(f"SELECT '{t}', SUM(CASE WHEN [{c}] = {s1} THEN 1 ELSE 0 END), "
                                 f"SUM(CASE WHEN [{c}] = {s0} THEN 1 ELSE 0 END) FROM {t} WHERE [{c}] IN ({s0}, {s1})"
                                 for t, c in fks)
        for t, n1, n0 in db.query(sel):
            n1, n0 = int(n1 or 0) if n1 not in ('NULL', '') else 0, int(n0 or 0) if n0 not in ('NULL', '') else 0
            if n0 >= 20 and n1 < n0 * 0.5:
                out.append(('warn', f'{st} {d1}: {t} has {n1} rows, the file before ({d0}) had {n0} - less than half'))
                flagged = True
            elif n0 >= 20 and n1 > n0 * 2:
                out.append(('warn', f'{st} {d1}: {t} has {n1} rows, the file before ({d0}) had {n0} - more than double'))
                flagged = True
        if st == 'DailyPMS':
            r = db.query(f"SELECT SnapshotID, ProjectPlanCum, ProjectActualCum FROM fact.SiteDaily WHERE SnapshotID IN ({s0}, {s1})")
            v = {int(x[0]): (_f(x[1]), _f(x[2])) for x in r if len(x) == 3}
            if s0 in v and s1 in v:
                (p0, a0), (p1, a1) = v[s0], v[s1]
                if a0 is not None and a1 is not None:
                    days = max(1, (dt.date.fromisoformat(d1) - dt.date.fromisoformat(d0)).days)
                    if a1 < a0 - 0.0005:
                        out.append(('err', f'DailyPMS {d1}: overall actual progress went DOWN {a0:.2%} -> {a1:.2%}'))
                        flagged = True
                    elif a1 - a0 > 0.03 * days:
                        out.append(('warn', f'DailyPMS {d1}: overall actual progress jumped {a0:.2%} -> {a1:.2%} in {days} day(s)'))
                        flagged = True
                    else:
                        out.append(('ok', f'DailyPMS {d1}: overall actual {a1:.2%} (was {a0:.2%} on {d0}), plan {p1:.2%}'
                                    if p1 is not None else f'DailyPMS {d1}: overall actual {a1:.2%} (was {a0:.2%})'))
                if p0 is not None and p1 is not None and p1 < p0 - 0.0005:
                    out.append(('warn', f'DailyPMS {d1}: overall plan went down {p0:.2%} -> {p1:.2%} (new baseline?)'))
                    flagged = True
            r = db.query(f"SELECT SnapshotID, SUM(Headcount) FROM fact.Manpower WHERE SnapshotID IN ({s0}, {s1}) GROUP BY SnapshotID")
            mp = {int(x[0]): _f(x[1]) for x in r if len(x) == 2}
            if mp.get(s0) and mp.get(s1) is not None and mp[s0] >= 50 and abs(mp[s1] - mp[s0]) > 0.5 * mp[s0]:
                out.append(('warn', f'DailyPMS {d1}: manpower {mp[s1]:.0f}, was {mp[s0]:.0f} on {d0}'))
                flagged = True
        errs = db.query(f"SELECT CheckName FROM qc.CheckResult WHERE SnapshotID = {s1} AND Status = 'Error'")
        if errs:
            out.append(('warn', f'{st} {d1}: file checks with errors: ' + ', '.join(e[0] for e in errs[:6])))
            flagged = True
        if not flagged and st != 'DailyPMS':
            out.append(('ok', f'{st} {d1}: row counts in line with {d0}'))
    # Other files (imp): the newest import of every table against its previous one
    try:
        flt2 = f" WHERE ImportedAt >= '{since:%Y-%m-%d %H:%M:%S}'" if since else ''
        tabs = [r[0] for r in db.query(f"IF OBJECT_ID('imp.ImportLog') IS NOT NULL SELECT DISTINCT TableName FROM imp.ImportLog{flt2}") if r]
        for t in tabs:
            r = db.query(f"SELECT TOP 2 RowsLoaded, SourceFile FROM imp.ImportLog WHERE TableName = {db.lit(t)} ORDER BY ImportID DESC")
            if len(r) == 2:
                n1, n0 = int(r[0][0] or 0), int(r[1][0] or 0)
                if n0 >= 20 and (n1 < n0 * 0.5 or n1 > n0 * 2):
                    out.append(('warn', f'{t}: {n1} rows now, {n0} last time ({r[0][1]})'))
    except Exception:
        pass
    if not out:
        out.append(('ok', 'nothing new to check'))
    with open(CHECK_FILE, 'w', encoding='utf-8') as f:
        f.write(f'Quick check {dt.datetime.now():%Y-%m-%d %H:%M}\n' + '\n'.join(f'{l.upper():5} {t}' for l, t in out) + '\n')
    return out


def _f(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


# ================================================================== search
def search(text):
    """rows (where, name, date, loaded at, detail) for a file name, table, sheet or date (Gregorian or Persian)"""
    text = (text or '').strip()
    out = []
    if not text:
        return out
    try:
        d = parse_date(text)
    except ValueError:
        d = None
    if d:
        for r in db.query(f"SELECT SourceType, FileName, CONVERT(varchar(10), DataDate, 23), CONVERT(varchar(16), LoadedAt, 120), SnapshotID "
                          f"FROM dim.Snapshot WHERE DataDate = '{d.isoformat()}' ORDER BY SourceType"):
            out.append((f'{r[0]} (snapshot {r[4]})', r[1], both(r[2]), r[3], ''))
        pats = {d.strftime('%Y.%m.%d'), d.isoformat(), jalali(d)}
        like = ' OR '.join(f"SourceFile LIKE {db.lit('%' + p + '%')}" for p in pats)
    else:
        like = (f"SourceFile LIKE {db.lit('%' + text + '%')} OR TableName LIKE {db.lit('%' + text + '%')} "
                f"OR SheetName LIKE {db.lit('%' + text + '%')}")
        for r in db.query(f"SELECT TOP 200 SourceType, FileName, CONVERT(varchar(10), DataDate, 23), CONVERT(varchar(16), LoadedAt, 120), SnapshotID "
                          f"FROM dim.Snapshot WHERE FileName LIKE {db.lit('%' + text + '%')} OR SourceType LIKE {db.lit('%' + text + '%')} "
                          "ORDER BY DataDate DESC"):
            out.append((f'{r[0]} (snapshot {r[4]})', r[1], both(r[2]), r[3], ''))
        for r in db.query(f"SELECT TOP 100 TABLE_SCHEMA + '.' + TABLE_NAME, TABLE_TYPE FROM INFORMATION_SCHEMA.TABLES "
                          f"WHERE TABLE_NAME LIKE {db.lit('%' + text + '%')} ORDER BY 1"):
            out.append(('table' if 'BASE' in r[1] else 'view', r[0], '', '', ''))
    try:
        for r in db.query(f"IF OBJECT_ID('imp.ImportLog') IS NOT NULL SELECT TOP 200 TableName, SourceFile, SheetName, "
                          f"CONVERT(varchar(16), ImportedAt, 120), RowsLoaded FROM imp.ImportLog WHERE {like} ORDER BY ImportID DESC"):
            out.append((r[0], r[1], r[2], r[3], f'{r[4]} rows'))
    except Exception:
        pass
    return out


# ================================================================== export to Excel
def list_tables():
    return [r[0] for r in db.query(
        "SELECT TABLE_SCHEMA + '.' + TABLE_NAME FROM INFORMATION_SCHEMA.TABLES "
        "WHERE TABLE_SCHEMA IN ('imp', 'fact', 'dim', 'rpt', 'cost', 'p6', 'qc', 'risk', 'map') ORDER BY 1") if r]


def table_columns(table):
    sch, t = table.split('.', 1)
    return [(r[0], r[1]) for r in db.query(
        f"SELECT COLUMN_NAME, DATA_TYPE FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = {db.lit(sch)} "
        f"AND TABLE_NAME = {db.lit(t)} ORDER BY ORDINAL_POSITION") if len(r) == 2]


def table_weeks(table):
    """the _FileDate values of an imp table (one per week / file date), newest first"""
    if '_FileDate' not in [c for c, _ in table_columns(table)]:
        return []
    sch, t = table.split('.', 1)
    return [r[0] for r in db.query(f"SELECT DISTINCT CONVERT(varchar(10), _FileDate, 23) FROM {sch}.[{t}] "
                                   "WHERE _FileDate IS NOT NULL ORDER BY 1 DESC") if r]


_BAD_XML = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f]')
NUM_TYPES = ('int', 'bigint', 'smallint', 'tinyint', 'float', 'real', 'decimal', 'numeric', 'money', 'bit')
DATE_TYPES = ('date', 'datetime', 'datetime2', 'smalldatetime')


def _colname(i):
    s = ''
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def export_xlsx(table, path, file_date=None, max_rows=1_000_000, progress=lambda s: None):
    """write a table (optionally one _FileDate) to an .xlsx file; returns the number of rows"""
    cols = table_columns(table)
    if not cols:
        raise ValueError(f'{table} not found')
    sch, t = table.split('.', 1)
    sel = ', '.join(f"CONVERT(varchar(23), [{c}], 121)" if ty in DATE_TYPES else
                    (f"CONVERT(varchar(40), [{c}], 3)" if ty in ('float', 'real') else f"[{c}]") for c, ty in cols)
    where = f" WHERE _FileDate = '{file_date}'" if file_date else ''
    sql = f"SELECT TOP {int(max_rows)} {sel} FROM {db.DATABASE}.{sch}.[{t}]{where}"
    os.makedirs(TMPDIR, exist_ok=True)
    raw = os.path.join(TMPDIR, f'export_{os.getpid()}.txt')
    progress(f'reading {table} ...')
    db.query_to_file(sql, raw)
    data = open(raw, encoding='utf-8', errors='replace').read()
    os.remove(raw)
    recs = data.split('|~~|\n')
    if recs and recs[-1] == '':
        recs.pop()
    progress(f'writing {len(recs)} rows to Excel ...')
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml',
                   '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>')
        z.writestr('_rels/.rels', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr('xl/_rels/workbook.xml.rels', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
                   '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
        sheet = escape(t[:31].replace('/', '_'))
        z.writestr('xl/workbook.xml', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                   f'<sheet name="{sheet}" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr('xl/styles.xml', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   '<numFmts count="2"><numFmt numFmtId="164" formatCode="yyyy-mm-dd"/><numFmt numFmtId="165" formatCode="yyyy-mm-dd hh:mm"/></numFmts>'
                   '<fonts count="2"><font><sz val="10"/><name val="Calibri"/></font><font><b/><sz val="10"/><name val="Calibri"/></font></fonts>'
                   '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
                   '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
                   '<cellXfs count="4"><xf/><xf numFmtId="164" applyNumberFormat="1"/><xf numFmtId="165" applyNumberFormat="1"/><xf fontId="1" applyFont="1"/></cellXfs>'
                   '</styleSheet>')
        types = [ty for _, ty in cols]
        epoch = dt.datetime(1899, 12, 30)
        with z.open('xl/worksheets/sheet1.xml', 'w') as w:
            w.write(b'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                    b'<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews><sheetData>')
            hdr = ''.join(f'<c r="{_colname(i)}1" t="inlineStr" s="3"><is><t>{escape(_BAD_XML.sub("", c))}</t></is></c>' for i, (c, _) in enumerate(cols))
            w.write(f'<row r="1">{hdr}</row>'.encode('utf-8'))
            for rn, rec in enumerate(recs, 2):
                vals = rec.split('|~|')
                cells = []
                for i, v in enumerate(vals[:len(cols)]):
                    if v == '':
                        continue
                    ref = f'{_colname(i)}{rn}'
                    ty = types[i]
                    if ty in NUM_TYPES:
                        try:
                            float(v)
                            cells.append(f'<c r="{ref}"><v>{v}</v></c>')
                            continue
                        except ValueError:
                            pass
                    if ty in DATE_TYPES:
                        try:
                            x = dt.datetime.fromisoformat(v[:19])
                            serial = (x - epoch).total_seconds() / 86400
                            cells.append(f'<c r="{ref}" s="{1 if ty == "date" else 2}"><v>{serial:.6f}</v></c>')
                            continue
                        except ValueError:
                            pass
                    cells.append(f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(_BAD_XML.sub("", v)[:32000])}</t></is></c>')
                w.write(f'<row r="{rn}">{"".join(cells)}</row>'.encode('utf-8'))
            w.write(b'</sheetData></worksheet>')
    return len(recs)


# ================================================================== progress charts / contractors / summary (2026-11-10)
def _cached(t):
    try:
        return db.query(f"SELECT OBJECT_ID('{t}')")[0][0] not in (None, '', 'NULL')
    except Exception:
        return False


def scurve():
    """[(date, baseline plan, actual)] of the whole project, one row per day"""
    out = []
    src = 'cache.Curve' if _cached('cache.Curve') else 'rpt.SCurveProject'      # the rpt view takes minutes
    for r in db.query(f"SELECT CONVERT(varchar(10), [Date], 23), BaselinePlan, Actual FROM {src} ORDER BY [Date]"):
        if len(r) == 3:
            out.append((dt.date.fromisoformat(r[0]), _f(r[1]), _f(r[2])))
    return out


def manpower_days(days=30):
    """{date: {contractor: headcount}} for the last N days in the database"""
    out = {}
    src = 'cache.Manpower' if _cached('cache.Manpower') else 'rpt.ManpowerDaily'
    for r in db.query(f"SELECT CONVERT(varchar(10), [Date], 23), Contractor, SUM(Headcount) FROM {src} "
                      f"WHERE [Date] > DATEADD(day, -{int(days)}, (SELECT MAX([Date]) FROM {src})) "
                      "GROUP BY [Date], Contractor ORDER BY 1"):
        if len(r) == 3:
            out.setdefault(dt.date.fromisoformat(r[0]), {})[r[1]] = _f(r[2]) or 0
    return out


def contractor_status():
    """per contractor: newest weekly SPI (+ the week before) and the newest daily manpower"""
    rows = db.query("SELECT Contractor, Package, WeekLabel, CONVERT(varchar(10), WeekEndDate, 23), PlanValue, ActualValue, SPI, Basis, "
                    "ROW_NUMBER() OVER (PARTITION BY Contractor, Package ORDER BY WeekEndDate DESC) FROM rpt.ContractorWeeklySPI")
    by = {}
    for r in rows:
        if len(r) != 9 or int(r[8]) > 2:
            continue
        k = (r[0], r[1])
        by.setdefault(k, []).append({'week': r[2], 'date': r[3], 'plan': _f(r[4]), 'actual': _f(r[5]), 'spi': _f(r[6]), 'basis': r[7]})
    mp = {r[0]: _f(r[1]) for r in db.query(
        "SELECT Contractor, SUM(Headcount) FROM rpt.ManpowerDaily WHERE [Date] = (SELECT MAX([Date]) FROM rpt.ManpowerDaily) "
        "GROUP BY Contractor") if len(r) == 2}
    out = []
    for (c, pkg), weeks in sorted(by.items()):
        weeks.sort(key=lambda w: w['date'], reverse=True)
        out.append({'contractor': c, 'package': pkg, 'now': weeks[0], 'before': weeks[1] if len(weeks) > 1 else None,
                    'manpower': mp.get(c)})
    return out


FA_DIGITS = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')


def daily_summary(lang='en'):
    """short text of the newest daily file: progress, manpower, machinery, weekly SPI, top delays (for a mail or chat)"""
    s = db.query("SELECT TOP 2 s.SnapshotID, CONVERT(varchar(10), s.DataDate, 23), d.ProjectPlanCum, d.ProjectActualCum "
                 "FROM dim.Snapshot s LEFT JOIN fact.SiteDaily d ON d.SnapshotID = s.SnapshotID "
                 "WHERE s.SourceType = 'DailyPMS' ORDER BY s.DataDate DESC")
    if not s:
        return 'no daily file in the database'
    sid, day, plan, act = int(s[0][0]), s[0][1], _f(s[0][2]), _f(s[0][3])
    prev_act = _f(s[1][3]) if len(s) > 1 else None
    mp = db.query(f"SELECT c.Name, SUM(m.Headcount) FROM fact.Manpower m JOIN dim.Contractor c ON c.ContractorID = m.ContractorID "
                  f"WHERE m.SnapshotID = {sid} GROUP BY c.Name ORDER BY 2 DESC")
    mpt = sum(_f(r[1]) or 0 for r in mp)
    mc = db.query(f"SELECT SUM(Qty) FROM fact.Machinery WHERE SnapshotID = {sid} AND Status IN ('D', 'N')")
    mct = _f(mc[0][0]) if mc else None
    delays = db.query("SELECT TOP 5 ActivityName, UnitCode, WeightedVariance, DaysPastPlanFinish FROM rpt.DelayDrivers ORDER BY DelayRank")
    spi = contractor_status()
    j = jalali(day)
    if lang == 'fa':
        L = [f'گزارش خلاصه روزانه PPC - {j}', '']
        if act is not None and plan is not None:
            L.append(f'پیشرفت کل: واقعی {act:.2%} / برنامه {plan:.2%} (انحراف {act - plan:+.2%})'
                     + (f'، رشد نسبت به روز قبل {act - prev_act:+.2%}' if prev_act is not None else ''))
        L.append(f'نیروی انسانی: {mpt:,.0f} نفر (' + '، '.join(f'{r[0]} {(_f(r[1]) or 0):,.0f}' for r in mp) + ')')
        if mct:
            L.append(f'ماشین‌آلات فعال: {mct:,.0f}')
        if spi:
            L.append('SPI هفتگی پیمانکاران: ' + '، '.join(f"{c['contractor']} ({c['package']}) {c['now']['spi']:.2f}" for c in spi if c['now']['spi'] is not None))
        if delays:
            L.append('')
            L.append('بیشترین تأخیرها:')
            for i, d in enumerate(delays, 1):
                L.append(f'{i}. {d[0]} ({d[1]}) وزن انحراف {_f(d[2]):+.3%}' + (f'، {d[3]} روز از پایان برنامه گذشته' if d[3] not in ('', 'NULL') else ''))
        # Persian digits, but not inside Latin codes such as ED1 or SS-40-02
        return re.sub(r'(?<![A-Za-z\d-])[-+]?\d[\d.,%]*', lambda m: m.group(0).translate(FA_DIGITS), '\n'.join(L))
    L = [f'PPC daily summary - {j} ({day})', '']
    if act is not None and plan is not None:
        L.append(f'Overall progress: actual {act:.2%} / plan {plan:.2%} (variance {act - plan:+.2%})'
                 + (f', {act - prev_act:+.2%} since the day before' if prev_act is not None else ''))
    L.append(f'Manpower: {mpt:,.0f} (' + ', '.join(f'{r[0]} {(_f(r[1]) or 0):,.0f}' for r in mp) + ')')
    if mct:
        L.append(f'Machinery working: {mct:,.0f}')
    if spi:
        L.append('Weekly SPI: ' + ', '.join(f"{c['contractor']} ({c['package']}) {c['now']['spi']:.2f}" for c in spi if c['now']['spi'] is not None)
                 + f"  (week ending {jalali(spi[0]['now']['date'])})")
    if delays:
        L.append('')
        L.append('Biggest delays:')
        for i, d in enumerate(delays, 1):
            L.append(f'{i}. {d[0]} ({d[1]}) weighted variance {_f(d[2]):+.3%}' + (f', {d[3]} days past plan finish' if d[3] not in ('', 'NULL') else ''))
    return '\n'.join(L)


# ================================================================== backup
BACKUP_DIR = os.path.join(os.environ.get('PPC_DATA') or os.path.join(HERE, 'loads'), 'backups')


def backup_db():
    """full COPY_ONLY compressed backup of the database to BACKUP_DIR (does not disturb other backups)"""
    os.makedirs(BACKUP_DIR, exist_ok=True)
    path = os.path.join(BACKUP_DIR, f'{db.DATABASE}_{dt.datetime.now():%Y-%m-%d_%H%M}.bak')
    t0 = time.time()
    try:
        db.query(f"BACKUP DATABASE [{db.DATABASE}] TO DISK = N'{path}' WITH COPY_ONLY, INIT, COMPRESSION, CHECKSUM")
    except Exception as e:
        if 'COMPRESSION' not in str(e).upper():
            raise
        db.query(f"BACKUP DATABASE [{db.DATABASE}] TO DISK = N'{path}' WITH COPY_ONLY, INIT, CHECKSUM")
    return path, os.path.getsize(path), time.time() - t0


def list_backups():
    if not os.path.isdir(BACKUP_DIR):
        return []
    fs = [os.path.join(BACKUP_DIR, n) for n in os.listdir(BACKUP_DIR) if n.lower().endswith('.bak')]
    return sorted(((p, os.path.getsize(p), dt.datetime.fromtimestamp(os.path.getmtime(p))) for p in fs), key=lambda x: x[2], reverse=True)


# ================================================================== late daily file reminder
REMIND_STATE = os.path.join(LOADS, 'reminder_state.json')


def late_daily_check(now=None, hour=10):
    """after 10:00: the daily PMS of yesterday should be on Z:. Returns a text when it is missing (once per day), else None"""
    import daily_load
    now = now or dt.datetime.now()
    if now.hour < hour:
        return None
    want = now.date() - dt.timedelta(days=1)
    try:
        st = json.load(open(REMIND_STATE, encoding='utf-8'))
    except Exception:
        st = {}
    if st.get('reminded') == now.date().isoformat():
        return None
    for f in daily_load.candidates(now.date()):
        if parsers.date_from_name(os.path.basename(f)) == want:
            return None
    st['reminded'] = now.date().isoformat()
    with open(REMIND_STATE, 'w', encoding='utf-8') as fh:
        json.dump(st, fh)
    return f'The daily PMS file of {jalali(want)} ({want}) is not in the daily-report folder yet (checked {now:%H:%M}).'


def rows_to_xlsx(path, sheet, cols, rows):
    """small .xlsx from a list of rows (numbers stay numbers, '12.5%' becomes 0.125 with a % format)"""
    def cell(ref, v):
        s = str(v)
        m = re.fullmatch(r'([+-]?\d+(?:\.\d+)?)%', s)
        if m:
            return f'<c r="{ref}" s="1"><v>{float(m.group(1)) / 100}</v></c>'
        if re.fullmatch(r'[+-]?\d+(?:\.\d+)?', s) and not (len(s) > 1 and s.startswith('0') and '.' not in s):
            return f'<c r="{ref}"><v>{s}</v></c>'
        return f'<c r="{ref}" t="inlineStr"><is><t xml:space="preserve">{escape(_BAD_XML.sub("", s))}</t></is></c>'
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/worksheets/sheet1.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/></Types>')
        z.writestr('_rels/.rels', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr('xl/_rels/workbook.xml.rels', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                   '<Relationship Id="rId1" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/>'
                   '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
        z.writestr('xl/workbook.xml', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                   f'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets><sheet name="{escape(sheet[:31])}" sheetId="1" r:id="rId1"/></sheets></workbook>')
        z.writestr('xl/styles.xml', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   '<fonts count="2"><font><sz val="10"/><name val="Calibri"/></font><font><b/><sz val="10"/><name val="Calibri"/></font></fonts>'
                   '<fills count="2"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill></fills>'
                   '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
                   '<cellXfs count="3"><xf/><xf numFmtId="10" applyNumberFormat="1"/><xf fontId="1" applyFont="1"/></cellXfs></styleSheet>')
        body = ['<row r="1">' + ''.join(f'<c r="{_colname(i)}1" t="inlineStr" s="2"><is><t>{escape(str(c))}</t></is></c>' for i, c in enumerate(cols)) + '</row>']
        for n, r in enumerate(rows, 2):
            body.append(f'<row r="{n}">' + ''.join(cell(f'{_colname(i)}{n}', v) for i, v in enumerate(r) if str(v) != '') + '</row>')
        z.writestr('xl/worksheets/sheet1.xml', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
                   '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/></sheetView></sheetViews>'
                   '<sheetData>' + ''.join(body) + '</sheetData></worksheet>')
    return len(rows)


# ================================================================== export by date, in the project's own file kinds (2026-11-11)
EXPORT_KINDS = [('DailyPMS', 'Daily PMS'), ('WeeklyEHD', 'Weekly EHD DB'), ('WeeklyFRJ', 'Weekly FRJ DB'), ('WeeklySOI', 'Weekly SOI DB'),
                ('Mobilization', 'Mobilization'), ('Cost', 'Cost (AC - Monthly)'), ('SixM', '6 Month Plan')]
from ppc import phase as _phase  # noqa: E402
if _phase.IS_P1:          # Phase 1 has the daily CSM report only (no weekly DBs, mobilization, cost or 6 Month Plan files)
    EXPORT_KINDS = [('DailyPMS', 'Daily PMS (CSM Report)')]


def rows_to_xlsx_multi(path, sheets):
    """several sheets: [(sheet name, columns, rows)] - same small writer as rows_to_xlsx"""
    import tempfile
    tmp = tempfile.mkdtemp(dir=TMPDIR)
    try:
        parts = []
        for i, (name, cols, rows) in enumerate(sheets, 1):
            p = os.path.join(tmp, f'{i}.xlsx')
            rows_to_xlsx(p, name, cols, rows)
            with zipfile.ZipFile(p) as z:
                parts.append((name, z.read('xl/worksheets/sheet1.xml')))
        with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z, zipfile.ZipFile(os.path.join(tmp, '1.xlsx')) as first:
            for n in ('xl/styles.xml', '_rels/.rels'):
                z.writestr(n, first.read(n))
            z.writestr('[Content_Types].xml', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
                       '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
                       '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                       '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                       + ''.join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
                                 for i in range(1, len(parts) + 1)) + '</Types>')
            z.writestr('xl/_rels/workbook.xml.rels', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
                       + ''.join(f'<Relationship Id="rId{i}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>'
                                 for i in range(1, len(parts) + 1))
                       + f'<Relationship Id="rId{len(parts) + 1}" Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
            names, seen = [], set()
            for name, _ in parts:
                n = re.sub(r'[\[\]:*?/\\]', '_', name)[:31] or 'Sheet'
                while n.lower() in seen:
                    n = n[:28] + f'_{len(seen)}'
                seen.add(n.lower())
                names.append(n)
            z.writestr('xl/workbook.xml', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?><workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
                       'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships"><sheets>'
                       + ''.join(f'<sheet name="{escape(n)}" sheetId="{i}" r:id="rId{i}"/>' for i, n in enumerate(names, 1)) + '</sheets></workbook>')
            for i, (_, xml) in enumerate(parts, 1):
                z.writestr(f'xl/worksheets/sheet{i}.xml', xml)
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    return path


def _sheet(name, sql, headers):
    rows = db.query(sql)
    return (name, headers, [[('' if v == 'NULL' else v) for v in r] for r in rows])


def snapshot_on(kind, d):
    """the newest load of this kind on or before date d: (SnapshotID, date, FilePath, FileName) or None"""
    r = db.query(f"SELECT TOP 1 SnapshotID, CONVERT(varchar(10), DataDate, 23), ISNULL(FilePath, ''), FileName FROM dim.Snapshot "
                 f"WHERE SourceType = {db.lit(kind)} AND DataDate <= '{d.isoformat()}' ORDER BY DataDate DESC")
    return (int(r[0][0]), r[0][1], r[0][2], r[0][3]) if r else None


def rebuild_sheets(kind, sid):
    """the data of one loaded file, laid out like the project's own file of that kind"""
    S = []
    if kind == 'DailyPMS':
        S.append(_sheet('PMS-Overall', f"""SELECT a.RowNo, a.ActivityID, a.LVL, ISNULL(a.ActivityName, ''), ISNULL(a.UnitCode, ''), ISNULL(a.Discipline, ''),
            ISNULL(a.Tag, ''), f.WV, f.WF, f.PlanLast, f.ActualLast, f.PlanToday, f.ActualToday, f.PlanCum, f.ActualCum,
            CONVERT(varchar(10), a.PlanStart, 23), CONVERT(varchar(10), a.PlanFinish, 23), CONVERT(varchar(10), f.ActualStart, 23), CONVERT(varchar(10), f.ActualFinish, 23)
            FROM fact.ActivityProgress f JOIN rpt.DimActivity a ON a.ActivityKey = f.ActivityKey WHERE f.SnapshotID = {sid} ORDER BY a.RowNo, a.ActivityID""",
            ['Row', 'Activity ID', 'Level', 'Activity', 'Unit', 'Discipline', 'Tag', 'W.V', 'W.F', 'Up to Last Plan', 'Up to Last Actual',
             'Today Plan', 'Today Actual', 'Up to Now Plan', 'Up to Now Actual', 'Plan Start', 'Plan Finish', 'Actual Start', 'Actual Finish']))
        S.append(_sheet('Cover', f"""SELECT ReportNo, Weather, TempText1, TempText2, ManHoursCum, DirectToday, IndirectToday, ProjectPlanCum, ProjectActualCum
            FROM fact.SiteDaily WHERE SnapshotID = {sid}""", ['Report No', 'Weather', 'Temp 1', 'Temp 2', 'Man-hours cum', 'Direct today',
                                                             'Indirect today', 'Project plan cum', 'Project actual cum']))
        S.append(_sheet('Manpower', f"""SELECT c.Name, m.GroupName, m.TradeCode, t.TradeName, m.DirectIndirect, m.Origin, m.Shift, m.Headcount
            FROM rpt.FactManpower m JOIN dim.Contractor c ON c.ContractorID = m.ContractorID JOIN dim.Trade t ON t.TradeCode = m.TradeCode
            WHERE m.SnapshotID = {sid} ORDER BY c.Name, m.GroupName, t.TradeName""",
            ['Contractor', 'Group', 'Trade code', 'Trade', 'Direct / indirect', 'Local / non-local', 'Shift', 'Headcount']))
        S.append(_sheet('Machinery', f"""SELECT c.Name, m.Class, m.MachineCode, m.MachineName, m.Status, m.Qty FROM rpt.FactMachinery m
            JOIN dim.Contractor c ON c.ContractorID = m.ContractorID WHERE m.SnapshotID = {sid} ORDER BY c.Name, m.Class, m.MachineName""",
            ['Contractor', 'Class', 'Machine code', 'Machine', 'Status', 'Qty']))
        S.append(_sheet('Narrative', f"SELECT Section, LineNum, ISNULL(UnitCode, ''), ISNULL(Tag, ''), Text FROM fact.Narrative WHERE SnapshotID = {sid} ORDER BY Section, LineNum",
                        ['Section', 'Line', 'Unit', 'Tag', 'Text']))
    elif kind.startswith('Weekly'):
        ca = [c for c, _ in table_columns('rpt.DimContractorActivity') if c not in ('CActKey',)]
        sel = ', '.join(f'ISNULL(CONVERT(nvarchar(400), ca.[{c}]), \'\')' for c in ca)
        S.append(_sheet('Progress', f"""SELECT {sel}, f.SourceSheet, f.WV, f.WF, f.EstContract, f.EstNew, f.QtyLast, f.QtyPeriod, f.QtyCum, f.PlanQtyCum,
            f.ActualLast, f.PlanPeriod, f.ActualPeriod, f.PlanCum, f.ActualCum, f.ContractorPct, CONVERT(varchar(10), f.ActualStart, 23),
            CONVERT(varchar(10), f.ActualFinish, 23), ISNULL(f.Remark, '') FROM fact.ContractorProgress f
            JOIN rpt.DimContractorActivity ca ON ca.CActKey = f.CActKey WHERE f.SnapshotID = {sid} ORDER BY f.SourceSheet, 1""",
            ca + ['Sheet', 'W.V', 'W.F', 'Est. contract', 'Est. new', 'Qty last', 'Qty period', 'Qty cum', 'Plan qty cum', 'Actual last',
                  'Plan period', 'Actual period', 'Plan cum', 'Actual cum', 'Contractor %', 'Actual start', 'Actual finish', 'Remark']))
        S.append(_sheet('Weekly KPI', f"""SELECT Package, WeekLabel, CONVERT(varchar(10), WeekEndDate, 23), PlanValue, ActualValue, SPI, Basis
            FROM rpt.FactWeeklyKPI WHERE SnapshotID = {sid} ORDER BY WeekEndDate""", ['Package', 'Week', 'Week end', 'Plan', 'Actual', 'SPI', 'Basis']))
    elif kind == 'Mobilization':
        S.append(_sheet('Final Replan', f"""SELECT RowNo, Building, ActivityName, CASE WHEN IsBuildingRow = 1 THEN 'building' ELSE '' END, WF, PlanPct, ActualPct,
            CONVERT(varchar(10), PlanStart, 23), CONVERT(varchar(10), PlanFinish, 23), Duration, ISNULL(Priority, ''), ISNULL(MaterialStatus, ''),
            ISNULL(RequestNo, ''), ISNULL(Responsible, ''), CASE WHEN IsCritical = 1 THEN 'yes' ELSE '' END
            FROM rpt.FactMobilization WHERE SnapshotID = {sid} ORDER BY RowNo""",
            ['Row', 'Building', 'Activity', 'Row type', 'W.F', 'Plan %', 'Actual %', 'Plan start', 'Plan finish', 'Duration', 'Priority',
             'Material status', 'Request no', 'Responsible', 'Critical']))
    elif kind == 'Cost':
        for t in ('cost.CBS', 'cost.ActualMonthly', 'cost.FinanceMonthly', 'cost.ContractorInvoice', 'cost.EVCurve', 'cost.IncomeMonthly',
                  'cost.Statement', 'cost.ProjectFigure', 'cost.ContractUnit'):
            cols = [c for c, _ in table_columns(t) if c != 'SnapshotID']
            if cols:
                S.append(_sheet(t.split('.')[1], f"SELECT {', '.join(f'[{c}]' for c in cols)} FROM {t} WHERE SnapshotID = {sid}", cols))
    for t in ('qc.CheckResult',):
        S.append(_sheet('Checks', f"SELECT CheckName, Status, ISNULL(Expected, ''), ISNULL(Actual, ''), ISNULL(Detail, '') FROM qc.CheckResult WHERE SnapshotID = {sid}",
                        ['Check', 'Status', 'Expected', 'Found', 'Detail']))
    return [s for s in S if s[2] or s[0] in ('PMS-Overall', 'Progress', 'Final Replan')]


def sixm_on(d):
    """6 Month Plan of the newest week on or before d: (week date, [(table, source path)])"""
    r = db.query("SELECT TOP 1 CONVERT(varchar(10), MAX(_FileDate), 23) FROM imp.SixM_Plan__PMS_Overall "
                 f"WHERE _FileDate <= '{d.isoformat()}'")
    wk = r[0][0] if r and r[0] and r[0][0] not in ('', 'NULL') else None
    if not wk:
        return None, []
    tabs = [x[0] for x in db.query("SELECT TABLE_SCHEMA + '.' + TABLE_NAME FROM INFORMATION_SCHEMA.TABLES WHERE TABLE_SCHEMA = 'imp' "
                                   "AND TABLE_NAME LIKE 'SixM%' AND TABLE_NAME NOT LIKE '%__ByDate' ORDER BY 1")]
    return wk, tabs


def export_by_date(d, kinds, out_dir, original=True, log=lambda s: None):
    """for date d: every chosen kind as the project's own file - the ORIGINAL file (exact format) when it is still on the
    share and `original`, else rebuilt from the database. Returns the list of files written."""
    import shutil
    os.makedirs(out_dir, exist_ok=True)
    tag = f'{d.isoformat()} ({jalali(d)})'
    done = []
    for kind in kinds:
        label = dict(EXPORT_KINDS).get(kind, kind)
        try:
            if kind == 'SixM':
                wk, tabs = sixm_on(d)
                if not wk:
                    log(f'{label}: nothing on or before {d}')
                    continue
                srcs = db.query(f"SELECT DISTINCT SourcePath, SourceFile FROM imp.ImportLog WHERE TableName LIKE 'imp.SixM%' AND SourcePath LIKE {db.lit('%Weekly Meeting ' + wk.replace('-', '.') + '%')}")
                copied = 0
                if original:
                    for p, n in srcs:
                        if p and os.path.exists(p):
                            dst = os.path.join(out_dir, f'{label} {wk} - {n}')
                            shutil.copy2(p, dst)
                            done.append(dst)
                            copied += 1
                if copied:
                    log(f'{label}: week {T_both(wk)} - {copied} original file(s) copied')
                    continue
                sheets = []
                for t in tabs:
                    cols = [c for c, _ in table_columns(t) if not c.startswith('_') or c == '_Sheet']
                    sheets.append(_sheet(t.split('__', 1)[-1][:31] or t[4:35], f"SELECT {', '.join(f'[{c}]' for c in cols)} FROM {t} WHERE _FileDate = '{wk}' ORDER BY _RowNo", cols))
                sheets = [s for s in sheets if s[2]]
                dst = os.path.join(out_dir, f'{label} week {wk} (from database).xlsx')
                rows_to_xlsx_multi(dst, sheets)
                done.append(dst)
                log(f'{label}: week {T_both(wk)} rebuilt from the database ({len(sheets)} sheets)')
                continue
            sn = snapshot_on(kind, d)
            if not sn:
                log(f'{label}: nothing loaded on or before {d}')
                continue
            sid, day, path, name = sn
            when = '' if day == d.isoformat() else f' (newest before {d}: {day})'
            if original and path and os.path.exists(path):
                dst = os.path.join(out_dir, name)
                shutil.copy2(path, dst)
                done.append(dst)
                log(f'{label} {T_both(day)}{when}: original file copied - {name}')
                continue
            sheets = rebuild_sheets(kind, sid)
            dst = os.path.join(out_dir, f'{label} {day} (from database).xlsx')
            rows_to_xlsx_multi(dst, sheets)
            done.append(dst)
            why = 'original not found in your folders' if original else 'rebuilt as asked'
            log(f'{label} {T_both(day)}{when}: {why} - rebuilt from the database ({", ".join(s[0] for s in sheets)})')
        except Exception as e:
            log(f'{label}: FAILED {str(e)[:300]}')
    return done


def T_both(d):
    return both(d)


# ================================================================== Analysis tab (2026-11-11)
def daily_snapshots(n=120):
    """[(SnapshotID, date)] of the newest daily files"""
    return [(int(r[0]), r[1]) for r in db.query(f"SELECT TOP {int(n)} SnapshotID, CONVERT(varchar(10), DataDate, 23) FROM dim.Snapshot "
                                                "WHERE SourceType = 'DailyPMS' ORDER BY DataDate DESC") if len(r) == 2]


def lookahead(days=14):
    """lowest-level activities planned to start or finish in the next N days (from the newest daily file),
    with their actual %: [dict]"""
    r = db.query(
        "DECLARE @s int = (SELECT TOP 1 SnapshotID FROM dim.Snapshot WHERE SourceType = 'DailyPMS' ORDER BY DataDate DESC); "
        "DECLARE @d date = (SELECT DataDate FROM dim.Snapshot WHERE SnapshotID = @s); "
        "SELECT a.ActivityID, COALESCE(a.ActivityName, a.Tag, a.L6Name, a.L5Name, a.L4Name, ''), ISNULL(a.UnitCode, ''), ISNULL(a.Discipline, ''), ISNULL(c.Name, ''), "
        "CONVERT(varchar(10), a.PlanStart, 23), CONVERT(varchar(10), a.PlanFinish, 23), ISNULL(f.ActualCum, 0), f.PlanCum, f.WF, "
        "CONVERT(varchar(10), @d, 23) FROM rpt.DimActivity a "
        "LEFT JOIN fact.ActivityProgress f ON f.ActivityKey = a.ActivityKey AND f.SnapshotID = @s "
        "LEFT JOIN dim.Contractor c ON c.ContractorID = a.ContractorID "
        f"WHERE a.IsLeaf = 1 AND ((a.PlanStart BETWEEN @d AND DATEADD(day, {int(days)}, @d)) "
        f"OR (a.PlanFinish BETWEEN @d AND DATEADD(day, {int(days)}, @d)) "
        "OR (a.PlanStart < @d AND ISNULL(f.ActualCum, 0) = 0 AND a.PlanFinish >= @d)) "
        "ORDER BY a.PlanStart, a.ActivityID")
    out = []
    for x in r:
        if len(x) != 11:
            continue
        act, ps, pf, d = _f(x[7]) or 0.0, x[5], x[6], x[10]
        if ps < d and act == 0:
            flag = 'late start'
        elif pf <= x[10] and act < 1:
            flag = 'finish due'
        elif act == 0:
            flag = 'starts soon'
        elif act >= 1:
            flag = 'done'
        else:
            flag = 'in progress'
        out.append({'id': x[0], 'name': x[1], 'unit': x[2], 'disc': x[3], 'contractor': x[4], 'start': ps, 'finish': pf,
                    'actual': act, 'plan': _f(x[8]), 'wf': _f(x[9]), 'flag': flag, 'asof': d})
    return out


def compare_days(sid_a, sid_b, leaf_only=True):
    """activities whose actual % changed between two daily files (b = the later one): [dict], biggest weighted change first"""
    lf = 'AND a.IsLeaf = 1 ' if leaf_only else ''
    r = db.query(
        "SELECT a.ActivityID, COALESCE(a.ActivityName, a.Tag, a.L6Name, a.L5Name, ''), ISNULL(a.UnitCode, ''), a.LVL, ISNULL(fa.ActualCum, 0), ISNULL(fb.ActualCum, 0), "
        "fb.PlanCum, fa.PlanCum, ISNULL(fb.WF, fa.WF) FROM rpt.DimActivity a "
        f"LEFT JOIN fact.ActivityProgress fa ON fa.ActivityKey = a.ActivityKey AND fa.SnapshotID = {int(sid_a)} "
        f"LEFT JOIN fact.ActivityProgress fb ON fb.ActivityKey = a.ActivityKey AND fb.SnapshotID = {int(sid_b)} "
        f"WHERE (fa.ActivityKey IS NOT NULL OR fb.ActivityKey IS NOT NULL) {lf}"
        "AND (ABS(ISNULL(fb.ActualCum, 0) - ISNULL(fa.ActualCum, 0)) > 0.000001 "
        "OR (ISNULL(fb.ActualCum, 0) - fb.PlanCum < -0.000001 AND ISNULL(fa.ActualCum, 0) - ISNULL(fa.PlanCum, 0) >= -0.000001))")
    out = []
    for x in r:
        if len(x) != 9:
            continue
        a0, a1, p1, p0, wf = _f(x[4]) or 0, _f(x[5]) or 0, _f(x[6]), _f(x[7]), _f(x[8]) or 0
        new_delay = p1 is not None and a1 - p1 < -1e-6 and (p0 is None or a0 - p0 >= -1e-6)
        out.append({'id': x[0], 'name': x[1], 'unit': x[2], 'lvl': x[3], 'a0': a0, 'a1': a1, 'delta': a1 - a0,
                    'plan': p1, 'var': (a1 - p1) if p1 is not None else None, 'wf': wf, 'wdelta': (a1 - a0) * wf, 'new_delay': new_delay})
    out.sort(key=lambda d: (-abs(d['wdelta']), d['id']))
    return out


def quality(sid):
    """checks and error cells of one loaded file"""
    checks = db.query(f"SELECT CheckName, Status, ISNULL(Expected, ''), ISNULL(Actual, ''), ISNULL(Detail, '') FROM qc.CheckResult "
                      f"WHERE SnapshotID = {int(sid)} ORDER BY CASE Status WHEN 'Error' THEN 0 WHEN 'Warning' THEN 1 ELSE 2 END, CheckName")
    cells = db.query(f"SELECT SheetName, CellRef, ErrorType, ISNULL(Formula, '') FROM qc.ErrorCell WHERE SnapshotID = {int(sid)} "
                     "ORDER BY SheetName, LEN(CellRef), CellRef")
    trend = db.query("SELECT TOP 15 CONVERT(varchar(10), s.DataDate, 23), s.SourceType, (SELECT COUNT(*) FROM qc.ErrorCell e WHERE e.SnapshotID = s.SnapshotID) "
                     f"FROM dim.Snapshot s WHERE s.SourceType = (SELECT SourceType FROM dim.Snapshot WHERE SnapshotID = {int(sid)}) ORDER BY s.DataDate DESC")
    return checks, cells, trend


def quality_files(n=150):
    return [(int(r[0]), r[1], r[2], r[3]) for r in db.query(
        f"SELECT TOP {int(n)} SnapshotID, SourceType, CONVERT(varchar(10), DataDate, 23), FileName FROM dim.Snapshot ORDER BY SnapshotID DESC") if len(r) == 4]


def history(n=600):
    """who loaded what, when: [(when, who, kind, date / table, file, detail)] newest first"""
    rows = [(r[0], r[1], r[2], r[3], r[4], '') for r in db.query(
        f"SELECT TOP {int(n)} CONVERT(varchar(16), LoadedAt, 120), LoadedBy, SourceType, CONVERT(varchar(10), DataDate, 23), FileName "
        "FROM dim.Snapshot ORDER BY LoadedAt DESC") if len(r) == 5]
    try:
        rows += [(r[0], r[1], 'Other', r[2], r[3], f'{r[4]} rows') for r in db.query(
            f"IF OBJECT_ID('imp.ImportLog') IS NOT NULL SELECT TOP {int(n)} CONVERT(varchar(16), ImportedAt, 120), ISNULL(ImportedBy, ''), "
            "TableName, SourceFile, RowsLoaded FROM imp.ImportLog ORDER BY ImportID DESC") if len(r) == 5]
    except Exception:
        pass
    rows.sort(key=lambda x: x[0], reverse=True)
    return rows[:n]


# ================================================================== settings
def load_settings():
    try:
        return json.load(open(SETTINGS, encoding='utf-8'))
    except Exception:
        return {}


def save_settings(d):
    os.makedirs(LOADS, exist_ok=True)
    with open(SETTINGS, 'w', encoding='utf-8') as f:
        json.dump(d, f, indent=1, ensure_ascii=False)


# ================================================================== failure notice
def notify(title, text):
    """Windows notification (works when the user is logged on; otherwise the app shows it at its next start)"""
    t = escape(title.replace("'", "''"))
    b = escape(text[:240].replace("'", "''"))
    ps = ("[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
          "[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] > $null;"
          "$x = New-Object Windows.Data.Xml.Dom.XmlDocument;"
          f"$x.LoadXml('<toast><visual><binding template=\"ToastGeneric\"><text>{t}</text><text>{b}</text></binding></visual></toast>');"
          "$n = [Windows.UI.Notifications.ToastNotification]::new($x);"
          "[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier("
          "'{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\\WindowsPowerShell\\v1.0\\powershell.exe').Show($n)")
    try:
        rc, out = _run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', ps], 60)
        return rc == 0
    except Exception:
        return False


def send_mail(to, subject, body):
    """through the Outlook installed on this PC (only when an address is set in the app's settings)"""
    q = lambda s: s.replace("'", "''")
    ps = (f"$o = New-Object -ComObject Outlook.Application; $m = $o.CreateItem(0); $m.To = '{q(to)}'; "
          f"$m.Subject = '{q(subject)}'; $m.Body = '{q(body)}'; $m.Send()")
    try:
        rc, out = _run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', ps], 120)
        return rc == 0, out.strip()[:300]
    except Exception as e:
        return False, str(e)


def record_failure(summary, lines=()):
    """called by daily_load.py when the scheduled load had a failure: remembered for the app, Windows notice,
    and a mail when the user set an address in the app (Settings)"""
    rec = {'at': f'{dt.datetime.now():%Y-%m-%d %H:%M}', 'summary': summary, 'lines': list(lines)[-20:]}
    with open(FAILURE, 'w', encoding='utf-8') as f:
        json.dump(rec, f, indent=1, ensure_ascii=False)
    notify('PPC scheduled load: problem', summary)
    s = load_settings()
    to = (s.get('notify_email') or '').strip()
    if to:
        send_mail(to, f'PPC scheduled load problem {rec["at"]}', summary + '\n\n' + '\n'.join(rec['lines']))
    return rec


def last_failure():
    try:
        return json.load(open(FAILURE, encoding='utf-8'))
    except Exception:
        return None


def clear_failure():
    try:
        os.remove(FAILURE)
    except OSError:
        pass


if __name__ == '__main__':
    if len(sys.argv) > 1 and sys.argv[1] == 'check':
        for lvl, t in quick_check():
            print(f'{lvl.upper():5} {t}')
