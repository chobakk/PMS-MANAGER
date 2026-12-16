"""
Load PPC Excel files into SQL Server (PPC_Soleh).

    python load.py <file or folder> [more files/folders ...]
    python load.py --dates                         (re)build dim.Date once
    python load.py "<folder>\\11) Nov" --recurse     every matching file under a folder (history back-fill)
    python load.py file.xlsm --dry-run             parse only, show what would load

File type is recognised from the name:
    CSM-DR-P2-*.xlsm / .xlsx      daily PMS
    EHD Data Base *.xlsx          Ehdas weekly DB
    FRJ Data Base *.xlsx          Sekaf & Farjoud weekly DB
    SOI *.xlsx                    Soleh Iran weekly DB
    Mobilization *.xlsx           mobilization (site establishment)
    *.xer                         Primavera P6 export
Loading a file whose type + date is already in the database REPLACES that day/week only.

Phase 1 (added 2026-11-12): with PPC_PHASE=1 everything goes to PPC_Soleh_P1 (never PPC_Soleh) and the
recognised files are
    CSM Report YYYY.MM.DD.xlsm/.xlsb, CSM Daily Report YYYY-MM-DD.xlsb   Phase 1 daily PMS (ppc/parsers_p1.py)
    *.xer                                                                Primavera P6 export
(other Phase 1 files - weekly, mobilization, contractor - go through generic_import.py into schema imp).
A file from the other phase's share folder is refused.
The source file is copied to a temp folder first and never changed.
"""
import argparse, datetime as dt, gc, os, shutil, sys, tempfile, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from ppc import db, parsers, phase
from ppc import parsers_p1
from ppc.dates import date_rows
from ppc import xer

STG_TABLES = ['Activity', 'CAct', 'Manpower', 'Machinery', 'SiteDaily', 'ErrorCell', 'CheckResult',
              'WeeklyKPI', 'ChangeLog', 'Mob', 'TagQuantity', 'Curve', 'ActualCurve', 'Narrative', 'CntDaily', 'CurveAct']
HERE = os.path.dirname(os.path.abspath(__file__))
TMP_ROOT = os.path.join(HERE, 'loads', 'tmp')
os.makedirs(TMP_ROOT, exist_ok=True)
LOG = os.path.join(HERE, 'loads', 'load_log_p1.txt' if phase.IS_P1 else 'load_log.txt')


def log(msg):
    line = f'{dt.datetime.now():%Y-%m-%d %H:%M:%S}  {msg}'
    print(line, flush=True)
    os.makedirs(os.path.dirname(LOG), exist_ok=True)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def load_dates():
    tmp = tempfile.mkdtemp(prefix='ppc_')
    p = os.path.join(tmp, 'date.tsv')
    db.query('DELETE dim.[Date]')
    n = db.write_tsv(p, 'dim.Date', list(date_rows(start=dt.date(2017, 1, 1)) if phase.IS_P1 else date_rows()))
    db.bcp_in('dim.Date', p)
    shutil.rmtree(tmp, ignore_errors=True)
    log(f'dim.Date loaded: {n} days')


def known_curve(sha):
    return bool(db.query(f"SELECT 1 FROM dim.PlanVersion WHERE CurveSHA1 = '{sha}'"))


def actual_curve_cutoff(name):
    """Back-fill speed-up: for a file older than the newest loaded daily PMS, actual-curve days that a newer
    file already holds would be replaced by the newer value anyway ('newest file wins'), so only days
    before the earliest day held by newer files are read.  Returns a DateKey or None (= read all)."""
    d = parsers.date_from_name(name)
    if d is None:
        return None
    out = db.query("SELECT MIN(c.DateKey) FROM fact.ActivityActualCurve c JOIN dim.Snapshot s ON s.SnapshotID = c.FromSnapshotID "
                   f"WHERE s.SourceType = 'DailyPMS' AND s.DataDate > '{d.isoformat()}'")
    v = out[0][0] if out and out[0] and out[0][0] not in ('', 'NULL') else None
    return int(v) if v else None


def detect(name, path=None):
    """file type for the current phase (Phase 2-2: parsers.detect; PMS MANAGER: else what the content says, so a renamed daily report still loads)"""
    if phase.IS_P1:
        if parsers_p1.is_daily(name):
            return 'DailyPMS'
        return 'P6' if name.lower().endswith('.xer') else None
    from ppc import recognize, filerules
    return parsers.detect(name) or (recognize.loader_kind(path) if path and not filerules.force_generic(name) else None)


def name_date(name):
    return (parsers_p1.date_from_name(name) if phase.IS_P1 else None) or parsers.date_from_name(name)


def load_file(path, dry=False, as_date=None):
    """as_date: load a daily PMS file as this day instead of its Cov-P!R7 date (a file whose cover date was not moved on)"""
    name = os.path.basename(path)
    other = phase.other_phase_file(path)
    if other:
        log(f'SKIP (file of {phase.PHASES[other]["label"]}, this run is {phase.INFO["label"]} -> {db.DATABASE}): {path}')
        return False
    kind = detect(name, path)
    if not kind:
        log(f'SKIP (unknown file type): {path}')
        return False
    # ARUP 2.4.23 (user 2026-12-15): cost and password-protected files are passed over (counted as done), so a folder run never stops on them
    if kind == 'Cost':
        log(f'SKIP (cost file, not loaded): {path}')
        return True
    from generic_import import is_protected
    if is_protected(path):
        log(f'SKIP (password-protected file, not loaded): {path}')
        return True
    t0 = time.time()
    # temp copies go to D: (C: is nearly full); removed in finally once the workbook is closed
    tmp = tempfile.mkdtemp(prefix='ppc_', dir=TMP_ROOT)
    try:
        local = os.path.join(tmp, 'src' + os.path.splitext(name)[1])
        shutil.copy2(path, local)
        st = os.stat(path)
        if not dry and local.lower().endswith(('.xlsx', '.xlsm', '.xlsb')):      # every cell kept, whatever the loader below reads
            from ppc import cells
            cells.safe_store(local, name, path, log=log)
        if kind == 'P6':
            if dry:
                log(f'DRY P6 {name}')
                return True
            xer.load_xer(local, name, log)
            return True
        if kind == 'DailyPMS' and phase.IS_P1:
            if local.lower().endswith('.xlsb'):
                from ppc import docs
                log('   converting .xlsb with the installed Excel (macros off) ...')
                local = docs.office_convert(local)
            res = parsers_p1.parse_daily_p1(local, name=name)
            if as_date:
                res.notes.append(f'loaded as {as_date} by hand (Cut of Date says {res.data_date})')
                res.data_date = as_date
        elif kind == 'DailyPMS' and not name.lower().startswith('csm-dr-p2'):      # PMS MANAGER: Soleh Iran's own daily report
            from ppc import soleh_daily
            res = soleh_daily.parse(local, name=name)
            if as_date:
                res.data_date = as_date
        elif kind == 'DailyPMS':
            cut = None if dry else actual_curve_cutoff(name)
            res = parsers.parse_daily(local, want_curve=True, known_curve=(lambda s: False) if dry else known_curve,
                                      name=name, actual_before=cut)
            if cut:
                res.notes.append(f'actual curve read only before {cut} (newer files hold the rest)')
            if as_date:
                res.notes.append(f'loaded as {as_date} by hand (Cov-P!R7 says {res.data_date})')
                res.check('Data date set by hand', str(res.date_in_file), str(as_date), False, warn_only=True,
                          detail='--as-date used: the cover date was not moved on in this file')
                res.data_date = as_date
        elif kind == 'Mobilization':
            res = parsers.parse_mob(local, name=name)
        else:
            res = parsers.parse_weekly(local, kind, name=name)
        counts = {k: len(v) for k, v in res.stg.items() if v}
        bad = [c for c in res.stg['CheckResult'] if c['Status'] == 'Error']
        log(f'{kind} {res.data_date} {name}: parsed in {time.time() - t0:.0f}s ' + ', '.join(f'{k}={v}' for k, v in counts.items()))
        for n_ in res.notes:
            log('   note: ' + n_)
        for c in res.stg['CheckResult']:
            if c['Status'] != 'Ok':
                log(f"   {c['Status']}: {c['CheckName']} expected {c['Expected']} got {c['Actual']} {c['Detail'] or ''}")
        if dry:
            return True
        db.query('; '.join(f'TRUNCATE TABLE stg.{t}' for t in STG_TABLES))
        for t, rows in res.stg.items():
            if rows:
                p = os.path.join(tmp, t + '.tsv')
                db.write_tsv(p, 'stg.' + t, rows)
                db.bcp_in('stg.' + t, p)
        args = {
            'SourceType': kind, 'ContractorCode': res.contractor if kind != 'DailyPMS' else None,
            'DataDate': res.data_date, 'DateInFile': res.date_in_file, 'FileName': name, 'FilePath': path,
            'FileModified': dt.datetime.fromtimestamp(st.st_mtime).replace(microsecond=0),
            'FileSizeKB': st.st_size // 1024, 'FileSHA1': parsers.sha1_file(local),
            'Notes': '; '.join(res.notes)[:400] or None,
            'CurveSHA1': res.curve_sha1,
        }
        assert not phase.IS_P1 or db.DATABASE == phase.INFO['database'], 'Phase 1 must load into its own database'

        sql = 'EXEC etl.usp_LoadSnapshot ' + ', '.join(f'@{k}={db.lit(v)}' for k, v in args.items())
        out = db.query(sql)
        db.query('; '.join(f'TRUNCATE TABLE stg.{t}' for t in STG_TABLES))
        log(f'   loaded as SnapshotID {out[-1][0] if out else "?"} in {time.time() - t0:.0f}s')
        if getattr(res, 'soleh', None):      # PMS MANAGER: Soleh's report also in its own tables, column for column
            from ppc import soleh_tables
            soleh_tables.save(res.data_date, res.soleh, res.report_no, name, path, res.pms_sheet, log)
        return True
    except Exception as e:
        log(f'FAILED {name}: {e}')
        return False
    finally:
        res = None
        gc.collect()            # closes the zip handle of the parsed workbook, so Windows lets the copy go
        for _ in range(3):
            shutil.rmtree(tmp, ignore_errors=True)
            if not os.path.exists(tmp):
                break
            time.sleep(1); gc.collect()
        if os.path.exists(tmp):
            log(f'   note: temp folder not removed: {tmp}')


def expand(paths, recurse):
    files = []
    for p in paths:
        if os.path.isdir(p):
            walker = os.walk(p) if recurse else [(p, [], os.listdir(p))]
            for root, _, names in walker:
                for n in sorted(names):
                    if not n.startswith('~$') and detect(n, os.path.join(root, n)) and n.lower().endswith(('.xlsx', '.xlsm', '.xer') + (('.xlsb',) if phase.IS_P1 else ())):
                        files.append(os.path.join(root, n))
        else:
            files.append(p)
    # oldest data first so history builds in order
    return sorted(set(files), key=lambda f: (name_date(os.path.basename(f)) or dt.date.min, f))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('paths', nargs='*')
    ap.add_argument('--dates', action='store_true', help='build dim.Date')
    ap.add_argument('--recurse', action='store_true', help='search folders recursively')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--list', help='text file with one file path per line (history back-fill)')
    ap.add_argument('--skip-loaded', action='store_true', help='skip files whose name is already loaded (resume a back-fill)')
    ap.add_argument('--as-date', help='YYYY-MM-DD: load the given daily file(s) as this day instead of the Cov-P!R7 date')
    a = ap.parse_args()
    as_date = dt.date.fromisoformat(a.as_date) if a.as_date else None
    if a.dates:
        load_dates()
    paths = list(a.paths)
    if a.list:
        with open(a.list, encoding='utf-8-sig') as fh:
            paths += [p.strip() for p in fh if p.strip()]
    files = expand(paths, a.recurse)
    if a.skip_loaded:
        done = {r[0].lower() for r in db.query("SELECT FileName FROM dim.Snapshot") if r}
        if phase.IS_P1:     # P6 files are kept in p6.Import, not dim.Snapshot (Phase 1 resume must not import them twice)
            done |= {r[0].lower() for r in db.query("SELECT FileName FROM p6.Import") if r}
        before = len(files)
        files = [f for f in files if os.path.basename(f).lower() not in done]
        log(f'skip-loaded: {before - len(files)} already in the database, {len(files)} to load')
    ok = 0
    for i, f in enumerate(files, 1):
        log(f'[{i}/{len(files)}] {f}')
        ok += load_file(f, a.dry_run, as_date)
    if files:
        log(f'done: {ok} of {len(files)} files loaded')
    return 0 if ok == len(files) else 1


if __name__ == '__main__':
    sys.exit(main())
