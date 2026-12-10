"""
Daily automatic load of the daily PMS files (run by the Windows scheduled task "PPC - Daily PMS load").

    python -I daily_load.py            load new or changed files
    python -I daily_load.py --dry-run  only list what would be loaded

Looks at the PMS files (CSM-DR-P2-*.xlsx/.xlsm, never the CONTRACTORS folders) in the current and the previous
month folder of 1-Daily Reports on Z:, and loads a file when
    - its name is not in the database yet, or
    - it was saved again after the copy that is in the database (a re-saved / corrected day).
Files whose name contains "Old" are skipped.  A file that Excel still has open, or that was saved less than
15 minutes ago, waits for the next run.  Only one load runs at a time (lock file).
Everything is written to loads\\load_log.txt (and loads\\daily_load.log for this script's own lines).
"""
import argparse, datetime as dt, os, re, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from ppc import db  # noqa: E402

from ppc import folders  # noqa: E402
ROOT = folders.get('daily')
LOCK = os.path.join(HERE, 'loads', 'daily_load.lock')
LOG = os.path.join(HERE, 'loads', 'daily_load.log')
MIN_AGE_MIN = 15


def log(msg):
    line = f'{dt.datetime.now():%Y-%m-%d %H:%M:%S}  {msg}'
    print(line, flush=True)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def month_dirs(today):
    """folders like '2026\\11) Nov' for this and last month (names vary: '01)Jan', '12 ) Dec', '06) June')"""
    out = []
    if not ROOT:
        log(folders.missing('daily'))
        return out
    for d in (today, today.replace(day=1) - dt.timedelta(days=1)):
        ydir = os.path.join(ROOT, str(d.year))
        if not os.path.isdir(ydir):
            continue
        for n in os.listdir(ydir):
            m = re.match(r'\s*(\d{1,2})\s*\)', n)
            if m and int(m.group(1)) == d.month:
                out.append(os.path.join(ydir, n))
    return out


def candidates(today):
    files = []
    for md in month_dirs(today):
        for root, dirs, names in os.walk(md):
            dirs[:] = [x for x in dirs if x.lower() != 'contractors']
            for n in names:
                if (n.lower().startswith('csm-dr-p2') and n.lower().endswith(('.xlsx', '.xlsm'))
                        and not n.startswith('~$') and not re.search(r'\bold\b', n, re.I)):
                    files.append(os.path.join(root, n))
    return files


# ------------------------------------------------------------------ weekly (added 2026-11-10)
WEEKLY_ROOT = folders.get('weekly')
DASH_STAMP = os.path.join(HERE, 'loads', 'dash_extract.stamp')
WEEKLY_FOLDERS = 2          # the newest N "Weekly Meeting yyyy.mm.dd ..." folders are checked


def weekly_folders():
    if not WEEKLY_ROOT:
        log(folders.missing('weekly'))
    if not os.path.isdir(WEEKLY_ROOT):
        return []
    ds = [os.path.join(WEEKLY_ROOT, n) for n in os.listdir(WEEKLY_ROOT)
          if re.match(r'Weekly Meeting \d{4}\.\d\d\.\d\d', n) and os.path.isdir(os.path.join(WEEKLY_ROOT, n))]
    return sorted(ds)[-WEEKLY_FOLDERS:]


def weekly_candidates():
    """contractor weekly DBs (EHD / FRJ / SOI) and Mobilization in the newest weekly folders (no P6, no Old copies)"""
    from ppc import parsers
    out = []
    for wd in weekly_folders():
        for root, dirs, names in os.walk(wd):
            for n in names:
                if n.startswith('~$') or re.search(r'\bold\b', n, re.I) or not n.lower().endswith(('.xlsx', '.xlsm')):
                    continue
                if parsers.detect(n) in ('WeeklyEHD', 'WeeklyFRJ', 'WeeklySOI', 'Mobilization'):
                    out.append(os.path.join(root, n))
    return out


def presentation_refresh(dry, env):
    """re-run powerbi\\dash_extract.py (issues / 6-month / delay list -> rpt.Dash* tables) when a Weekly Presentation
    xlsx/pptx in the newest weekly folders is newer than the last run"""
    newest, waiting = 0.0, []
    for wd in weekly_folders():
        pd = os.path.join(wd, 'Weekly Presentation')
        if not os.path.isdir(pd):
            continue
        for n in os.listdir(pd):
            p = os.path.join(pd, n)
            if n.startswith('~$') or not n.lower().endswith(('.xlsx', '.pptx')):
                continue
            if is_open_in_excel(p) or time.time() - os.path.getmtime(p) < MIN_AGE_MIN * 60:
                waiting.append(n)
                continue
            newest = max(newest, os.path.getmtime(p))
    last = float(open(DASH_STAMP).read().strip()) if os.path.exists(DASH_STAMP) else 0.0
    if waiting:
        log('weekly presentation waiting (open or just saved): ' + ', '.join(waiting))
    if newest <= last:
        return 0
    log('weekly presentation changed: running powerbi\\dash_extract.py')
    if dry:
        return 0
    r = subprocess.run([sys.executable, '-I', os.path.join(HERE, 'powerbi', 'dash_extract.py')],
                       cwd=os.path.join(HERE, 'powerbi'), env=env, capture_output=True, text=True, errors='replace')
    tail = ' | '.join(l for l in (r.stdout or '').splitlines() if 'rows' in l or 'rc=' in l)
    log(f'dash_extract.py finished with exit code {r.returncode}: {tail[:300]}')
    if r.returncode == 0:
        with open(DASH_STAMP, 'w') as f:
            f.write(str(newest))
    return r.returncode


STALE_LOCK_H = 12


def is_open_in_excel(path):
    """an Excel owner file (~$name) means the file is open; one older than STALE_LOCK_H hours is left over
    from a crash or an Excel that was not closed properly, and is ignored (it is never deleted here)"""
    d, n = os.path.dirname(path), os.path.basename(path)
    for lock in (os.path.join(d, '~$' + n[2:]), os.path.join(d, '~$' + n)):
        if os.path.exists(lock) and time.time() - os.path.getmtime(lock) < STALE_LOCK_H * 3600:
            return True
    return False


def after_run(started, rc):
    """quick check of what this run loaded; a Windows notice (+ mail if set in the app) when something failed or
    looks wrong (added 2026-11-10)"""
    try:
        import app_tools
        fails = [l.strip() for l in app_tools.tail(os.path.join(HERE, 'loads', 'load_log.txt'), 400)
                 if l[:19] >= f'{started:%Y-%m-%d %H:%M:%S}' and ('FAILED' in l or 'Error:' in l)]
        checks = app_tools.quick_check(since=started)
        bad = [t for lvl, t in checks if lvl in ('warn', 'err')]
        for t in bad:
            log('quick check: ' + t)
        if rc or fails or any(lvl == 'err' for lvl, _ in checks):
            what = (f'{len(fails)} file(s) failed' if fails else f'exit code {rc}' if rc else 'a check failed')
            app_tools.record_failure(f'{started:%H:%M} run: {what}. ' + ('; '.join(bad[:2]) if bad else ''), fails + bad)
            log(f'failure notice sent ({what})')
    except Exception as e:
        log(f'note: quick check / notice failed: {str(e)[:200]}')
    try:      # after 10:00: remind once a day when yesterday's daily PMS file is not on Z: yet
        import app_tools
        late = app_tools.late_daily_check()
        if late:
            app_tools.notify('PPC: daily file late', late)
            log('reminder: ' + late)
    except Exception as e:
        log(f'note: late-file check failed: {str(e)[:150]}')


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--dry-run', action='store_true')
    a = ap.parse_args()

    if os.path.exists(LOCK) and time.time() - os.path.getmtime(LOCK) < 6 * 3600:
        log('another load is running (lock file), nothing done')
        return 0
    open(LOCK, 'w').write(str(os.getpid()))
    started = dt.datetime.now().replace(microsecond=0)
    holder = None
    try:
        # shared lock in the database: PMS MANAGER Importer may be loading from another PC (2026-11-11)
        try:
            import app_tools
            holder = f"scheduled@{os.environ.get('COMPUTERNAME', '?')}#{os.getpid()}"
            got, other = app_tools.db_lock_acquire('scheduled load', holder)
            if not got:
                log(f"another PC is loading ({app_tools.db_lock_text(other)}), nothing done")
                holder = None
                return 0
        except Exception as e:
            holder = None
            log(f'note: shared lock not checked ({str(e)[:150]})')
        try:
            rows = db.query("SELECT LOWER(FileName), CONVERT(varchar(19), MAX(FileModified), 120) FROM dim.Snapshot "
                            "WHERE SourceType IN ('DailyPMS', 'WeeklyEHD', 'WeeklyFRJ', 'WeeklySOI', 'Mobilization') "
                            "GROUP BY LOWER(FileName)")
        except Exception as e:
            log(f'SQL Server not reachable, will try next run: {str(e)[:200]}')
            try:
                import app_tools
                app_tools.record_failure('SQL Server not reachable - is the service "SQL Server (DATABASE_POWERBI)" running?')
            except Exception:
                pass
            return 1
        loaded = {r[0]: dt.datetime.strptime(r[1], '%Y-%m-%d %H:%M:%S') for r in rows if len(r) == 2 and r[1] not in ('', 'NULL')}

        todo, waiting = [], []
        now = time.time()
        for f in candidates(dt.date.today()) + weekly_candidates():
            name = os.path.basename(f).lower()
            mtime = dt.datetime.fromtimestamp(os.path.getmtime(f)).replace(microsecond=0)
            if name in loaded and mtime <= loaded[name]:
                continue
            if is_open_in_excel(f) or (now - os.path.getmtime(f)) < MIN_AGE_MIN * 60:
                waiting.append(os.path.basename(f))
                continue
            todo.append(f)
        if waiting:
            log('waiting (open in Excel or just saved): ' + ', '.join(waiting))
        env = dict(os.environ)
        rc = 0
        if not todo:
            log('nothing new')
        else:
            log(f'{len(todo)} file(s) to load: ' + ', '.join(os.path.basename(f) for f in todo))
            if not a.dry_run:
                r = subprocess.run([sys.executable, '-I', os.path.join(HERE, 'load.py')] + todo, cwd=HERE, env=env)
                log(f'load.py finished with exit code {r.returncode}')
                rc = r.returncode
                # keep the weekly / mobilization files just loaded in the database too (only these files - 2026-11-12;
                # the 6M files are kept by weekly_6m_load.py)
                try:
                    from ppc import parsers as _p
                    import template_export
                    for f in todo:
                        k = _p.detect(os.path.basename(f))
                        if k in ('WeeklyEHD', 'WeeklyFRJ', 'WeeklySOI', 'Mobilization', 'Cost'):
                            r2 = db.query(f"SELECT TOP 1 CONVERT(varchar(10), DataDate, 23), SnapshotID FROM dim.Snapshot WHERE FileName = {db.lit(os.path.basename(f))} ORDER BY SnapshotID DESC")
                            if r2:
                                template_export.archive_file(f, k, r2[0][0], int(r2[0][1]), log=lambda m: log(m.strip()))
                except Exception as e:
                    log(f'note: keeping files in the database failed: {str(e)[:150]}')
        rc = presentation_refresh(a.dry_run, env) or rc
        # Consortium 6 Month Plan files of the newest weekly meeting folders (weekly_6m_load.py, still inside our lock)
        r = subprocess.run([sys.executable, '-I', os.path.join(HERE, 'weekly_6m_load.py'), '--in-lock']
                           + (['--dry-run'] if a.dry_run else []), cwd=HERE, env=env)
        log(f'weekly_6m_load.py finished with exit code {r.returncode}')
        rc = r.returncode or rc
        if not a.dry_run:
            after_run(started, rc)
        return rc
    finally:
        if holder:
            try:
                import app_tools
                app_tools.db_lock_release(holder)
            except Exception:
                pass
        try:
            os.remove(LOCK)
        except OSError:
            pass


if __name__ == '__main__':
    sys.exit(main())
