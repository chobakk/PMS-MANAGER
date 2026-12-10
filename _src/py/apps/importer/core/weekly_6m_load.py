"""
Automatic load of the Consortium 6 Month Plan files from the weekly meeting folders (no Claude, no internet needed).

    python -I weekly_6m_load.py              new or re-saved files in the newest 2 weekly meeting folders
    python -I weekly_6m_load.py --all        every weekly meeting folder (history back-fill)
    python -I weekly_6m_load.py --dry-run    only list what would be loaded

Looks in  7-Weekly Report\\Weekly Meeting <yyyy.mm.dd> ...\\Consurtium\\6 Month Plan (...)\\  (any period in the brackets)
and loads every Excel file there and in its sub-folders, except OLD folders, "Copy of ..." files and Excel lock files.
Each file is a snapshot of its WEEK: _FileDate = the weekly meeting date of the folder, so "Remain Analisys.xlsx"
(same name every week) keeps one copy per week.  A file re-saved later replaces only its own week.
Table names come from generic_rules.json (SixM_Plan, SixM_Remain_Analysis, SixM_DWG_Status); other files get
SixM_<file name>.  A file open in Excel or saved less than 15 minutes ago waits for the next run.
Run every 2 hours by daily_load.py (the "PPC - Daily PMS load" task), inside its lock.
2026-11-18: also the heavy lift, remain, holds and remain analysis Excel files anywhere in a week's folder (tables
HeavyLift_<file>, Remain_<file>, Hold_<file>; the ones inside the 6 Month Plan folder keep their SixM_ table), and with
--all the history in 7-Weekly Report\\Old\\Weekly Meeting ... too.
"""
import argparse, datetime as dt, json, os, re, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import generic_import as gi  # noqa: E402

from ppc import folders  # noqa: E402
WEEKLY_ROOT = folders.get('weekly')
STATE = os.path.join(HERE, 'loads', 'weekly_6m_state.json')
LOCK = os.path.join(HERE, 'loads', 'daily_load.lock')
NEWEST = 2
MIN_AGE_MIN = 15
EXT = ('.xlsx', '.xlsm', '.xlsb', '.xls')


def week_folders(all_weeks):
    if not WEEKLY_ROOT:
        print(folders.missing('weekly'), flush=True)
    if not os.path.isdir(WEEKLY_ROOT):
        return []
    out = []
    roots = [WEEKLY_ROOT] + ([os.path.join(WEEKLY_ROOT, 'Old')] if all_weeks and os.path.isdir(os.path.join(WEEKLY_ROOT, 'Old')) else [])
    for root in roots:
        for n in os.listdir(root):
            m = re.match(r'Weekly Meeting (\d{4})\.(\d\d)\.(\d\d)', n)
            if m and os.path.isdir(os.path.join(root, n)):
                out.append((dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))), os.path.join(root, n)))
    out.sort()
    return out if all_weeks else out[-NEWEST:]


TOPIC = [(re.compile(r'heavy\s*lift', re.I), 'HeavyLift'), (re.compile(r'remain\w*\s*anal', re.I), 'SixM_Remain_Analysis'),
         (re.compile(r'(^|[\s&_-])remain', re.I), 'Remain'), (re.compile(r'(^|[\s_-])hold', re.I), 'Hold')]


def topic_of(path):
    """HeavyLift / Remain / Hold ... for a file outside the 6 Month Plan folder (name, or a 'Heavy lift' folder)"""
    n = os.path.basename(path)
    if re.search(r'check\s*list', n, re.I):
        return None                       # Exir check lists 'remain works of SSU' are not the remain files
    for rx, k in TOPIC:
        if rx.search(n):
            return k
    if re.search(r'heavy\s*lift', os.path.basename(os.path.dirname(path)), re.I):
        return 'HeavyLift'
    return None


def topic_files(wd):
    out = []
    for root, dirs, names in os.walk(wd):
        dirs[:] = sorted(d for d in dirs if not gi.skip_dir(d) and not re.match(r'6\s*month\s*plan', d, re.I))
        for n in sorted(names):
            p = os.path.join(root, n)
            if n.lower().endswith(EXT) and not gi.skip_name(n) and topic_of(p):
                out.append(p)
    return out


def files_of_week(wd):
    out = topic_files(wd)
    for cons in os.listdir(wd):
        if not re.match(r'cons[ou]r?tium|consurtium', cons, re.I) or not os.path.isdir(os.path.join(wd, cons)):
            continue
        for plan in os.listdir(os.path.join(wd, cons)):
            base = os.path.join(wd, cons, plan)
            if not (os.path.isdir(base) and re.match(r'6\s*month\s*plan', plan, re.I)):
                continue
            for root, dirs, names in os.walk(base):
                dirs[:] = sorted(d for d in dirs if not gi.skip_dir(d))
                for n in sorted(names):
                    if not n.lower().endswith(EXT) or gi.skip_name(n):
                        continue
                    out.append(os.path.join(root, n))
    return out


def busy(p):
    d, n = os.path.dirname(p), os.path.basename(p)
    for lock in (os.path.join(d, '~$' + n), os.path.join(d, '~$' + n[2:])):
        if os.path.exists(lock) and time.time() - os.path.getmtime(lock) < 12 * 3600:
            return True
    return time.time() - os.path.getmtime(p) < MIN_AGE_MIN * 60


def dataset_for(path):
    name = os.path.basename(path)
    if gi.in_6m_folder(path) or os.sep not in path:
        return gi.sixm_dataset(name)
    t = topic_of(path)
    if t == 'SixM_Remain_Analysis':
        return gi.sixm_dataset(name)
    return f'{t}_{gi.default_dataset(name)}' if t else gi.sixm_dataset(name)


def load_state():
    return json.load(open(STATE, encoding='utf-8')) if os.path.exists(STATE) else {}


def mark_loaded(path):
    """remember a file as loaded (also called by the app after it loads a 6M file, so the next automatic run skips it)"""
    state = load_state()
    st = os.stat(path)
    state[path.lower()] = [int(st.st_mtime), st.st_size]
    with open(STATE, 'w', encoding='utf-8') as f:
        json.dump(state, f, indent=0, ensure_ascii=False)


def pending(all_weeks=False):
    """(todo [(week date, path)], waiting [names], protected [paths]) without loading or writing anything"""
    state = load_state()
    todo, waiting, prot = [], [], []
    for wdate, wd in week_folders(all_weeks):
        best = {}
        for p in files_of_week(wd):
            k = dataset_for(p).lower()
            rank = gi.version_rank(p)
            if k not in best or rank > best[k][0]:
                best[k] = (rank, p)
        for p in sorted(v[1] for v in best.values()):
            st = os.stat(p)
            if state.get(p.lower()) == [int(st.st_mtime), st.st_size]:
                continue
            if gi.is_protected(p):
                prot.append(p)
            elif busy(p):
                waiting.append(os.path.basename(p))
            else:
                todo.append((wdate, p))
    return todo, waiting, prot


def run(all_weeks=False, dry=False):
    state = load_state()
    todo, waiting = [], []
    for wdate, wd in week_folders(all_weeks):
        # several versions of one table in the same week (DWG 06.09 / 06.21 / undated, '-NEW' copies): newest only,
        # by the date in the name, then by last saved
        best = {}
        for p in files_of_week(wd):
            k = dataset_for(p).lower()
            rank = gi.version_rank(p)
            if k not in best or rank > best[k][0]:
                best[k] = (rank, p)
        for p in sorted(v[1] for v in best.values()):
            st = os.stat(p)
            key = p.lower()
            if state.get(key) == [int(st.st_mtime), st.st_size]:
                continue
            if gi.is_protected(p):
                # password-protected (e.g. Cash Flow.xlsx): never loaded; remembered so it is not checked again
                # until the file changes
                gi.log(f'6M plan: skipped (password-protected): {p}')
                state[key] = [int(st.st_mtime), st.st_size]
                continue
            if busy(p):
                waiting.append(os.path.basename(p))
                continue
            todo.append((wdate, p, [int(st.st_mtime), st.st_size]))
    if not dry:   # keeps the skipped password-protected files
        with open(STATE, 'w', encoding='utf-8') as f:
            json.dump(state, f, indent=0, ensure_ascii=False)
    if waiting:
        gi.log('6M plan waiting (open in Excel or just saved): ' + ', '.join(waiting))
    if not todo:
        gi.log('6M plan: nothing new')
        return 0
    gi.log(f'6M plan: {len(todo)} file(s) to load')
    bad = 0
    for i, (wdate, p, sig) in enumerate(todo, 1):
        name = os.path.basename(p)
        gi.log(f'[{i}/{len(todo)}] 6M week {wdate}: {p}')
        if dry:
            gi.log(f'   would load into imp.{dataset_for(p)}*')
            continue
        if gi.import_file(p, dataset_for(p), dry=False, file_date=wdate):
            state[p.lower()] = sig
            try:      # keep the file itself in the database too (export rebuilds it exactly)
                if not dataset_for(p).startswith('SixM_'):
                    raise RuntimeError('kept in the document library (doc.Sheet) instead')
                import template_export
                template_export.archive_file(p, 'SixM', wdate, log=gi.log)
            except Exception as e:
                gi.log(f'   note: file not kept in the database: {str(e)[:150]}')
            with open(STATE, 'w', encoding='utf-8') as f:
                json.dump(state, f, indent=0, ensure_ascii=False)
        else:
            bad += 1
    gi.log('6M plan: checked only, nothing written' if dry else f'6M plan: done, {len(todo) - bad} loaded, {bad} failed')
    return 1 if bad else 0


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--all', action='store_true', help='every weekly meeting folder (back-fill)')
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--in-lock', action='store_true', help='called by daily_load.py, which already holds the lock')
    a = ap.parse_args()
    if a.in_lock or a.dry_run:
        return run(a.all, a.dry_run)
    if os.path.exists(LOCK) and time.time() - os.path.getmtime(LOCK) < 6 * 3600:
        gi.log('6M plan: another load is running (lock file), nothing done')
        return 0
    open(LOCK, 'w').write(f'weekly_6m_load {os.getpid()}')
    try:
        return run(a.all, a.dry_run)
    finally:
        try:
            os.remove(LOCK)
        except OSError:
            pass


if __name__ == '__main__':
    sys.exit(main())
