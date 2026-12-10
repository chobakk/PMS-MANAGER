"""Turn each source workbook into rows for the stg.* tables.

Columns are found by their HEADER TEXT, not by fixed letters, because the
files move columns between versions.  A missing header stops the load.
"""
import datetime as dt, hashlib, os, re
from .xlsx import Workbook, col_letters, col_no
from .dates import from_serial, date_key, jalali_to_gregorian


class ParseError(RuntimeError):
    pass


def num(v):
    if v is None or isinstance(v, bool):
        return None
    if isinstance(v, float):
        return v
    try:
        return float(str(v).replace(',', '').strip())
    except ValueError:
        return None


def txt(v):
    if v is None:
        return None
    if isinstance(v, float):
        return str(int(v)) if v.is_integer() else repr(v)
    s = str(v).strip()
    return s or None


def is_err(v):
    return isinstance(v, str) and v.startswith('#')


def pct(v):
    """percent stored 0..1; errors -> None"""
    return None if is_err(v) else num(v)


# ------------------------------------------------------------------ headers
class Header:
    """Two header rows: a group row (forward-filled) and a sub row."""

    def __init__(self, grid, group_row, sub_row, first_col=1, last_col=None, sheet=''):
        g, s = grid.get(group_row, {}), grid.get(sub_row, {})
        last = last_col or max(list(g) + list(s) + [1])
        self.sheet = sheet
        self.cols = []        # (col, group, sub)
        group = None
        for c in range(first_col, last + 1):
            gv, sv = txt(g.get(c)), txt(s.get(c))
            if gv is not None:
                group = gv
            if gv is None and sv is None:
                continue
            self.cols.append((c, group, sv))

    def find(self, *specs, required=True):
        """spec: 'Group|Sub', 'Sub' (or a group without sub), '@AB' column letter, add '#2' for 2nd match"""
        for spec in specs:
            nth = 1
            if '#' in spec:
                spec, n = spec.rsplit('#', 1)
                nth = int(n)
            if spec.startswith('@'):
                return col_no(spec[1:])
            for exact in (True, False):
                norm = (lambda x: x) if exact else (lambda x: x.lower().replace(' ', '') if x else x)
                if '|' in spec:
                    gs, ss_ = spec.split('|', 1)
                    hits = [c for c, g, s in self.cols if norm(g) == norm(gs) and norm(s) == norm(ss_)]
                else:
                    hits = [c for c, g, s in self.cols if norm(s) == norm(spec)] or \
                           [c for c, g, s in self.cols if s is None and norm(g) == norm(spec)]
                if len(hits) >= nth:
                    return hits[nth - 1]
        if required:
            raise ParseError(f'{self.sheet}: header not found: {specs}')
        return None

    def map(self, fields, optional=()):
        out = {}
        for k, specs in fields.items():
            specs = specs if isinstance(specs, tuple) else (specs,)
            out[k] = self.find(*specs, required=k not in optional)
        return out


def sha1_file(path):
    h = hashlib.sha1()
    with open(path, 'rb') as f:
        for b in iter(lambda: f.read(1 << 20), b''):
            h.update(b)
    return h.hexdigest()


def date_from_name(name):
    """2026-Nov-02 | 2026.10.30 | 1405.08.02 (Jalali) -> date; None if none or impossible (2026.00.12)"""
    try:
        m = re.search(r'(20\d\d)-([A-Za-z]{3,9})-(\d\d)', name)   # Nov / NOV / June / July
        if m:
            return dt.datetime.strptime(f'{m.group(1)}-{m.group(2)[:3].title()}-{m.group(3)}', '%Y-%b-%d').date()
        m = re.search(r'(20\d\d)[.\-_](\d\d)[.\-_](\d\d)', name)
        if m:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        m = re.search(r'(1[34]\d\d)[.\-_/](\d\d)[.\-_/](\d\d)', name)
        if m:
            y, mo, d = (int(x) for x in m.groups())
            if 1 <= mo <= 12 and 1 <= d <= 31:      # the Jalali conversion accepts 00 and gives a wrong day
                return jalali_to_gregorian(y, mo, d)
    except ValueError:
        pass
    return None


def detect(name):
    from . import filerules      # PMS MANAGER: a rule with Generic = 1 sends the file to the table reader
    if filerules.force_generic(name):
        return None
    n = name.lower()
    if n.endswith(('.pdf', '.docx', '.doc', '.pptx', '.ppt', '.jpg', '.jpeg', '.png', '.msg', '.zip', '.rar', '.dwg')):
        return None                     # a PDF copy of a report is a document, not a data file
    if re.match(r'ac\s*-\s*monthly', n) and n.endswith(('.xlsx', '.xlsm')):
        return 'Cost'
    if n.startswith('csm-dr-p2') or (n.startswith('daily report') and n.endswith(('.xlsb', '.xlsx', '.xlsm'))):      # PMS MANAGER: + Soleh's daily report
        return 'DailyPMS'
    if n.startswith('ehd data base'):
        return 'WeeklyEHD'
    if n.startswith('frj data base'):
        return 'WeeklyFRJ'
    if n.startswith('soi ') or n.startswith('soi data base'):
        return 'WeeklySOI'
    if n.startswith('mobilization'):
        return 'Mobilization'
    if n.endswith('.xer'):
        return 'P6'
    return None


# ------------------------------------------------------------------ result container
class Result:
    def __init__(self, source_type, contractor=None):
        self.source_type = source_type
        self.contractor = contractor
        self.data_date = None
        self.date_in_file = None
        self.notes = []
        self.stg = {k: [] for k in ('Activity', 'CAct', 'Manpower', 'Machinery', 'SiteDaily', 'ErrorCell',
                                     'CheckResult', 'WeeklyKPI', 'ChangeLog', 'Mob', 'TagQuantity', 'Curve', 'ActualCurve',
                                     'Narrative', 'CntDaily', 'CurveAct')}
        self.curve_sha1 = None

    def check(self, name, expected, actual, ok, detail=None, warn_only=False):
        self.stg['CheckResult'].append({'CheckName': name, 'Expected': txt(expected), 'Actual': txt(actual),
                                        'Status': 'Ok' if ok else ('Warning' if warn_only else 'Error'),
                                        'Detail': detail})


def compact_curve(curve):
    """[(ActivityID, DateKey, PlanCum)] -> (change points, per-activity hashes, version SHA1); see parse_daily"""
    by_act = {}
    for a, dk, v in curve:
        by_act.setdefault(a, []).append((dk, v))
    hsh = hashlib.sha1()
    compact, act_hash = [], []
    for a in sorted(by_act):
        pts = sorted(by_act[a])
        prev = 0.0
        keep = []
        ah = hashlib.sha1()
        for i, (dk, v) in enumerate(pts):
            changed = abs(v - prev) > 1e-9
            if changed:
                hsh.update(f'{a}|{dk}|{round(v, 7)}\n'.encode())
            if changed or i == 0 or i == len(pts) - 1:
                keep.append((dk, v))
                ah.update(f'{dk}|{round(v, 7)}\n'.encode())
            prev = v
        compact += [(a, dk, v) for dk, v in keep]
        act_hash.append({'ActivityID': a, 'ActHash': ah.hexdigest()})
    return compact, act_hash, hsh.hexdigest()


def add_errors(res, wb):
    seen = set()
    for sheet, ref, typ, f in wb.errors:
        if (sheet, ref) in seen:
            continue
        seen.add((sheet, ref))
        res.stg['ErrorCell'].append({'SheetName': sheet, 'CellRef': ref, 'ErrorType': typ,
                                     'Formula': ('=' + f)[:1000] if f else None})
    by, sheets = {}, {}
    for (sheet, typ), n in wb.error_counts.items():   # full counts (ErrorCell keeps a sample per sheet)
        by[typ] = by.get(typ, 0) + n
        sheets.setdefault(typ, []).append(f'{sheet}={n}')
    for typ, n in sorted(by.items()):
        res.check(f'Error cells {typ}', 0, n, n == 0, warn_only=True,
                  detail=', '.join(sorted(sheets[typ], key=lambda s: -int(s.rsplit('=', 1)[1])))[:400])


# ================================================================== daily PMS
CONTRACTOR_SHEETS = {   # sheet -> (contractor code, package); older names of the same scope share a package
    'SOL1': ('SOI', 'PMS1'), 'SOL2': ('SOI', 'PMS2'), 'Ehds': ('EHD', 'ED1'),
    'FRJP': ('FRJ', 'PILING'), 'PR-5301 FRJ': ('FRJ', 'PR5301'),
    # settled / older contractor sheets (Dec 2024 onward; hidden in 2026 files)
    'Exir-Civil-66&86': ('EXR', 'CIVIL6686'), 'EXR-86&66': ('EXR', 'CIVIL6686'),
    'Exir-Piling': ('EXR', 'PILING'), 'EXR-Piling': ('EXR', 'PILING'),
    'IGC-PR45': ('IGC', 'PR45'),
    'SubC-Piling': ('FRJ', 'PILING'), 'Piling FRJ': ('FRJ', 'PILING'),
}


def parse_daily(path, want_curve=True, known_curve=lambda sha: False, name=None, actual_before=None):
    """actual_before: DateKey; actual-curve cells on/after it are skipped (a newer file already holds them)"""
    wb = Workbook(path)
    res = Result('DailyPMS')

    # ---- Cov-P : dates and site data
    cov = wb.grid('Cov-P', max_col=40, max_row=40)
    rep_date = from_serial(cov.get(7, {}).get(col_no('R')))
    if rep_date is None:
        raise ParseError('Cov-P!R7 (report date) is empty or not a date')
    res.data_date = rep_date
    res.date_in_file = rep_date
    name_date = date_from_name(name or os.path.basename(path))
    res.check('Report date = file name date', name_date, rep_date, name_date == rep_date, warn_only=True,
              detail='Cov-P!R7 is used as the data date')
    g = lambda r, c: cov.get(r, {}).get(col_no(c))
    res.stg['SiteDaily'].append({'ReportNo': txt(g(8, 'I')), 'Weather': txt(g(8, 'AA')), 'TempText1': txt(g(11, 'H')),
                                 'TempText2': txt(g(15, 'J')), 'ManHoursCum': num(g(13, 'M')),
                                 'DirectToday': num(g(13, 'R')), 'IndirectToday': num(g(13, 'T'))})
    cov_plan, cov_act = num(g(21, 'S')), num(g(21, 'V'))
    res.stg['SiteDaily'][0].update({'ProjectPlanCum': pct(g(21, 'S')), 'ProjectActualCum': pct(g(21, 'V'))})

    # ---- PMS-Overall (does not exist in the first months, Dec 2024 - spring 2025)
    sheet = wb.find_sheet('PMS-Overall')
    hdr_rows = {}
    curve_cols = {}
    actual_cols = {}
    acts = []
    curve = []
    actual_curve = []
    h = None
    if not sheet:
        res.notes.append('no PMS-Overall sheet (early layout): cover, resources and contractor sheets only')
    for r, cells in (wb.rows(sheet, max_col=None if want_curve else 60) if sheet else ()):
        if r <= 7:
            hdr_rows[r] = cells
            continue
        if h is None:
            h = Header(hdr_rows, 6, 7, 1, 60, sheet)
            F = h.map({
                'LVL': 'LVL', 'Disc': 'Disc.', 'Unit': 'Unit', 'Tag': 'Tag', 'SubCon': 'Sub Contractors',
                'SubConAct': 'Sub Contractors Activity id', 'Parent': 'Sub Activity id', 'ActID': 'Activity ID',
                'Row': 'ROW', 'Name': 'Activity', 'WV': 'W.V%', 'WF': 'W.F%',
                'PlanLast': 'Up to Last|Plan%', 'ActLast': 'Up to Last|Actual%',
                'PlanToday': 'Today|Plan%', 'ActToday': 'Today|Actual%',
                'PlanCum': 'Up to Now|Plan%', 'ActCum': 'Up to Now|Actual%',
                'PStart': ('Start Plan', 'Start'), 'PFinish': ('Finish Plan', 'Finish'), 'Dur': 'Duration',
                'AStart': 'Actual Start', 'AFinish': 'Actual Finish'},
                # older layouts (2025) have no contractor columns and no actual dates
                optional=('SubCon', 'SubConAct', 'AStart', 'AFinish', 'Tag', 'Disc', 'Unit', 'Row', 'Dur', 'PStart', 'PFinish'))
            last_hdr = max(v for v in F.values() if v)
            # row 5 labels the curve blocks: 'Plan' (baseline, cumulative) and 'Actual' (cumulative)
            kinds = sorted((c, txt(v)) for c, v in hdr_rows.get(5, {}).items() if txt(v) in ('Plan', 'Actual'))
            for c, v in hdr_rows.get(7, {}).items():
                d = from_serial(v)
                if d and c > last_hdr:
                    kind = next((k for kc, k in reversed(kinds) if kc <= c), 'Plan')
                    if kind == 'Plan':
                        curve_cols[c] = date_key(d)
                    elif d <= res.data_date and (actual_before is None or date_key(d) < actual_before):
                        actual_cols[c] = date_key(d)
            G = lambda cells, k: cells.get(F[k]) if F.get(k) else None
        aid = txt(cells.get(F['ActID']))
        if not aid:
            continue
        lvl = num(cells.get(F['LVL']))
        dur = num(G(cells, 'Dur'))
        acts.append({
            'ActivityID': aid, 'ParentActivityID': txt(cells.get(F['Parent'])),
            'LVL': int(lvl) if lvl is not None else None, 'RowNo': r,
            'ActivityName': txt(cells.get(F['Name'])), 'UnitCode': txt(G(cells, 'Unit')),
            'Discipline': txt(G(cells, 'Disc')), 'TagOwn': txt(G(cells, 'Tag')),
            'SubContractorText': txt(G(cells, 'SubCon')), 'SubContractorActivityID': txt(G(cells, 'SubConAct')),
            'PlanStart': from_serial(G(cells, 'PStart')), 'PlanFinish': from_serial(G(cells, 'PFinish')),
            'PlanDuration': int(dur) if dur is not None else None,
            'WV': num(cells.get(F['WV'])), 'WF': num(cells.get(F['WF'])),
            'PlanLast': pct(cells.get(F['PlanLast'])), 'ActualLast': pct(cells.get(F['ActLast'])),
            'PlanToday': pct(cells.get(F['PlanToday'])), 'ActualToday': pct(cells.get(F['ActToday'])),
            'PlanCum': pct(cells.get(F['PlanCum'])), 'ActualCum': pct(cells.get(F['ActCum'])),
            'ActualStart': from_serial(G(cells, 'AStart')), 'ActualFinish': from_serial(G(cells, 'AFinish'))})
        if want_curve:
            for c, dk in curve_cols.items():
                v = cells.get(c)
                if isinstance(v, float):
                    curve.append((aid, dk, v))
            for c, dk in actual_cols.items():
                v = cells.get(c)
                if isinstance(v, float):
                    actual_curve.append({'ActivityID': aid, 'DateKey': dk, 'ActualCum': v})
    if sheet and not acts:
        raise ParseError('PMS-Overall: no activity rows found')
    # an Activity ID used on two rows (seen in 2025-2026 files): keep the first row, report the others
    seen, dups, keep = {}, [], []
    for a in acts:
        if a['ActivityID'].lower() in seen:
            dups.append(f"{a['ActivityID']} (row {a['RowNo']}, first row {seen[a['ActivityID'].lower()]})")
        else:
            seen[a['ActivityID'].lower()] = a['RowNo']
            keep.append(a)
    if dups:
        res.check('Activity ID used once', 0, len(dups), False, warn_only=True, detail='; '.join(dups)[:400])
        acts = keep
        # curve cells were collected row by row, so the first (aid, day) pair belongs to the kept row
        cs, curve2 = set(), []
        for a, dk, v in curve:
            if (a.lower(), dk) not in cs:
                cs.add((a.lower(), dk)); curve2.append((a, dk, v))
        curve = curve2
        cs, ac2 = set(), []
        for x in actual_curve:
            if (x['ActivityID'].lower(), x['DateKey']) not in cs:
                cs.add((x['ActivityID'].lower(), x['DateKey'])); ac2.append(x)
        actual_curve = ac2
    res.stg['Activity'] = acts
    if want_curve and curve:
        # Compact storage (2026-11-05): a cumulative curve is flat most of the time, so per activity only
        # the first day, every day the value changes, and the last day are kept (rpt.FactPlanCurve fills
        # the days in between).  The hash uses the change points only, so the same plan with some cells
        # blank instead of repeated gives the same version (it used to make a new version nearly every day).
        compact, act_hash, res.curve_sha1 = compact_curve(curve)
        if not known_curve(res.curve_sha1):
            res.stg['Curve'] = [{'ActivityID': a, 'DateKey': dk, 'PlanCum': v} for a, dk, v in compact]
            res.stg['CurveAct'] = act_hash
        res.notes.append(f'plan curve {len(curve)} cells, {len(curve_cols)} days, {len(compact)} change points')
    if actual_curve:
        res.stg['ActualCurve'] = actual_curve
        res.notes.append(f'actual curve {len(actual_curve)} cells, {len(actual_cols)} days')

    if acts:
        _daily_checks(res, acts, cov_plan, cov_act)

    # ---- contractor sheets (one bad sheet must not stop the day)
    for sh, (code, pkg) in CONTRACTOR_SHEETS.items():
        if sh in wb.sheets:
            try:
                _daily_contractor_sheet(wb, sh, code, pkg, res)
            except Exception as e:
                res.check(f'Contractor sheet {sh} read', 'ok', 'failed', False, warn_only=True, detail=str(e)[:300])
    if 'FRJE' in wb.sheets:
        try:
            _frje(wb, res)
        except Exception as e:
            res.check('Contractor sheet FRJE read', 'ok', 'failed', False, warn_only=True, detail=str(e)[:300])

    # ---- tag quantity sheets, narrative, contractor daily table (added 2026-11-05)
    for fn in (_tag_sheets, _narrative, _cnt_t):
        try:
            fn(wb, res)
        except Exception as e:   # an old layout must not stop the whole day from loading
            res.check(f'{fn.__name__[1:]} read', 'ok', 'failed', False, warn_only=True, detail=str(e)[:300])

    # ---- manpower / machinery
    if 'Manpower' in wb.sheets:
        _manpower(wb, res)
    if 'Machinary' in wb.sheets or 'Machinery' in wb.sheets:
        _machinery(wb, wb.find_sheet('Machinary', 'Machinery'), res)

    wb.scan_errors_rest()
    add_errors(res, wb)
    return res


def _daily_checks(res, acts, cov_plan, cov_act):
    by_id = {a['ActivityID']: a for a in acts}
    root = next((a for a in acts if a['LVL'] == 1), None)
    if root:
        res.check('Project Plan% = Cov-P!S21', cov_plan, root['PlanCum'],
                  cov_plan is not None and root['PlanCum'] is not None and abs(cov_plan - root['PlanCum']) < 1e-6)
        res.check('Project Actual% = Cov-P!V21', cov_act, root['ActualCum'],
                  cov_act is not None and root['ActualCum'] is not None and abs(cov_act - root['ActualCum']) < 1e-6)
    kids = {}
    for a in acts:
        if a['ParentActivityID'] in by_id:
            kids.setdefault(a['ParentActivityID'], []).append(a)
    bad_w, bad_roll, worst = [], [], 0
    for pid, ch in kids.items():
        sw = sum(c['WV'] or 0 for c in ch)
        if abs(sw - 1) > 1e-3:
            bad_w.append(pid)
        p = by_id[pid]
        if p['ActualCum'] is not None and sw > 0:
            roll = sum((c['WV'] or 0) * (c['ActualCum'] or 0) for c in ch) / sw
            d = abs(roll - p['ActualCum'])
            if d > 1e-4:
                bad_roll.append(pid)
                worst = max(worst, d)
    res.check('Children weights (W.V%) add up to 1', 0, len(bad_w), not bad_w, warn_only=True,
              detail=('first: ' + ', '.join(bad_w[:8])) if bad_w else None)
    res.check('Parent Actual% = weighted children', 0, len(bad_roll), not bad_roll, warn_only=True,
              detail=(f'max diff {worst:.4%}; first: ' + ', '.join(bad_roll[:8])) if bad_roll else None)
    out = [a['ActivityID'] for a in acts if a['ActualCum'] is not None and not (-1e-9 <= a['ActualCum'] <= 1 + 1e-9)]
    res.check('Actual% between 0 and 100%', 0, len(out), not out, detail=', '.join(out[:8]) or None)
    neg = [a['ActivityID'] for a in acts if (a['ActualToday'] or 0) < -1e-9]
    res.check('Actual Today not negative', 0, len(neg), not neg, warn_only=True, detail=', '.join(neg[:8]) or None)
    leaves = [a for a in acts if a['ActivityID'] not in kids]
    sw = sum(a['WF'] or 0 for a in leaves)
    res.check('Lowest-level weights (W.F%) add up to 1', 1, round(sw, 6), abs(sw - 1) < 1e-3, warn_only=True)


def _hidden_ref_cols(wb, sheet):
    return {c for s, c in wb.ref_cols if s == sheet}


def _daily_contractor_sheet(wb, sheet, code, pkg, res):
    grid = {}
    data = []
    for r, cells in wb.rows(sheet, max_col=48):
        if r <= 7:
            grid[r] = cells
        else:
            data.append((r, cells))
    h = Header(grid, 6, 7, 1, 48, sheet)
    F = h.map({
        'LVL': ('LEVEL', 'LVL'), 'WP': 'Work Package', 'Disc': ('Disc.', 'Dis.'), 'Unit': 'Unit', 'Tag': 'Tag',
        'Parent': 'Sub Activity ID', 'ActID': 'Activity ID', 'Name': 'Task Name', 'UOM': 'UOM',
        'WV': ('W.V%', 'W.V'), 'WF': ('W.F%', 'W.F'), 'EstC': 'Estimate|Contract', 'EstN': 'Estimate|New',
        'QLast': 'Work Quantity#1', 'QToday': 'Today', 'QCum': 'Up to Now#2',
        'PlanLast': 'Up to Last|Plan%', 'ActLast': 'Up to Last|Actual%', 'ActToday': 'Today|Actual%',
        'PlanCum': 'Up to Now|Plan%', 'ActCum': 'Up to Now|Actual%', 'ConPct': 'Subcantractor Pro%',
        'AStart': 'Actual Start', 'AFinish': 'Actual Finish', 'RowID': 'Row'},
        optional=('WP', 'Tag', 'EstN', 'QLast', 'QToday', 'QCum', 'PlanLast', 'ConPct', 'Unit', 'Disc', 'UOM',
                  'AStart', 'AFinish', 'EstC', 'WF', 'RowID', 'Parent'))
    # the 3 'Work Quantity' columns are: up to last, today, up to now (by position)
    wq = [c for c, g, s in h.cols if g == 'Work Quantity']
    if len(wq) >= 3:
        F['QLast'], F['QToday'], F['QCum'] = wq[0], wq[1], wq[2]
    broken = _hidden_ref_cols(wb, sheet)
    g = lambda cells, k: cells.get(F[k]) if F.get(k) else None
    name_end = F.get('UOM') or (F['Name'] + 10)
    synthetic = 0
    lvl_stack = {}
    for r, cells in data:
        aid = txt(g(cells, 'ActID'))
        name = txt(g(cells, 'Name'))
        if not name:   # early sheets (Dec 2024 - 2025): the task name sits further right (merged J..S)
            name = next((txt(cells[c]) for c in range(F['Name'], name_end) if isinstance(cells.get(c), str) and cells[c].strip()), None)
        if not aid:
            # early sheets have no Activity ID: key = package + the sheet's own Row number
            rid = num(g(cells, 'RowID'))
            if rid is None or not name:
                continue
            aid = f'{pkg}.R{int(rid)}'
            synthetic += 1
        cells = dict(cells); cells[F['Name']] = name
        lvl = num(g(cells, 'LVL'))
        parent = txt(g(cells, 'Parent'))
        if parent is None and lvl is not None:      # no Sub Activity ID: parent = last row one level up
            up = [k for k in lvl_stack if k < int(lvl)]
            parent = lvl_stack[max(up)] if up else None
        if lvl is not None:
            lvl_stack[int(lvl)] = aid
            for k in [k for k in lvl_stack if k > int(lvl)]:
                del lvl_stack[k]
        plan_cum = None if F.get('PlanCum') and col_letters(F['PlanCum']) in broken else pct(g(cells, 'PlanCum'))
        res.stg['CAct'].append({
            'ContractorCode': code, 'Package': pkg, 'SourceSheet': sheet, 'ActivityID': aid,
            'ParentActivityID': parent, 'LVL': int(lvl) if lvl is not None else None,
            'ActivityName': txt(g(cells, 'Name')), 'UnitCode': txt(g(cells, 'Unit')), 'Discipline': txt(g(cells, 'Disc')),
            'WorkPackage': txt(g(cells, 'WP')), 'Tag': txt(g(cells, 'Tag')), 'UOM': txt(g(cells, 'UOM')),
            'WV': num(g(cells, 'WV')), 'WF': num(g(cells, 'WF')), 'EstContract': num(g(cells, 'EstC')),
            'EstNew': num(g(cells, 'EstN')), 'QtyLast': num(g(cells, 'QLast')), 'QtyPeriod': num(g(cells, 'QToday')),
            'QtyCum': num(g(cells, 'QCum')), 'ActualLast': pct(g(cells, 'ActLast')),
            'ActualPeriod': pct(g(cells, 'ActToday')), 'PlanCum': plan_cum, 'ActualCum': pct(g(cells, 'ActCum')),
            'ContractorPct': pct(g(cells, 'ConPct')),
            'ActualStart': from_serial(g(cells, 'AStart')), 'ActualFinish': from_serial(g(cells, 'AFinish'))})


def _frje(wb, res):
    grid = wb.grid('FRJE', max_col=12)
    h = Header(grid, 3, 3, 1, 12, 'FRJE')
    F = h.map({'Unit': 'Unit', 'Tag': 'TAG', 'Est': 'Estimate', 'Last': ('Up to Last', 'Up to Now#1'), 'Today': 'Today',
               'Cum': ('Up to Now#2', 'Up to Now'), 'Remark': 'Description'}, optional=('Remark', 'Unit'))
    if F['Last'] == F['Cum']:   # layout with one 'Up to Now' and no 'Up to Last'
        raise ParseError('FRJE: cannot tell Up to Last from Up to Now')
    for r in sorted(grid):
        if r <= 3:
            continue
        c = grid[r]
        tag = txt(c.get(F['Tag']))
        if not tag or tag.lower() in ('total', 'sum'):
            continue
        est, cum = num(c.get(F['Est'])), num(c.get(F['Cum']))
        res.stg['CAct'].append({
            'ContractorCode': 'FRJ', 'Package': 'EXTRA', 'SourceSheet': 'FRJE', 'ActivityID': 'FRJE.' + tag,
            'LVL': 1, 'ActivityName': 'Extra work piling ' + tag, 'UnitCode': txt(c.get(F['Unit'])), 'Tag': tag,
            'Discipline': 'Piling', 'UOM': 'No', 'EstContract': est, 'QtyLast': num(c.get(F['Last'])),
            'QtyPeriod': num(c.get(F['Today'])), 'QtyCum': cum,
            'ActualCum': (cum / est) if est and cum is not None else None, 'Remark': txt(c.get(F['Remark']))})


# ---------------------------------------------------------------- tag sheets
TAG_SHEETS = ('Piling', 'Concrete Pouring', 'Steel Structure')
_TAG_ATTR = {   # normalised header -> field
    'tagno': 'Tag', 'tag': 'Tag', 'unit': 'UnitCode', 'unitlocation': 'UnitCode', 'phase': 'Phase', 'category1': 'Phase',
    'subcontractor': 'SubContractor', 'category2': 'Category', 'priority': 'Priority', 'remark': 'Remark', 'side': 'Side',
    'شرکتسازنده': 'Maker'}
_TAG_MEASURE = {'estimate': 'Estimate', 'total': 'Estimate', 'dwgreceive': 'DWG Received', 'dwgreceived': 'DWG Received',
                'materialreceived': 'Material Received', 'done': 'Done', 'remain': 'Remain', 'front': 'Front'}


def _norm(h):
    return re.sub(r'[\s.\-_]', '', str(h)).lower()


def _tag_sheets(wb, res):
    for name in TAG_SHEETS:
        sh = wb.find_sheet(name)
        if not sh:
            continue
        hdr_row, cols, n = None, {}, 0
        for r, cells in wb.rows(sh, max_col=25):
            if hdr_row is None:
                if r > 8:
                    raise ParseError(f'{sh}: header row (Tag + Estimate) not found in rows 1-8')
                found = {c: _norm(v) for c, v in cells.items() if isinstance(v, str)}
                if any(v in ('tagno', 'tag') for v in found.values()) and \
                        any(v in ('estimate', 'total') for v in found.values()):
                    hdr_row = r
                    for c, v in sorted(found.items()):
                        f = _TAG_ATTR.get(v) or _TAG_MEASURE.get(v)
                        if f is None and c > 6 and v not in ('row', 'contolseetcode', 'controlsheetcode', '*'):
                            f = 'M:' + str(cells[c]).strip()[:56]    # other numeric column, e.g. Footing Concrete
                        if f and f not in cols.values():
                            cols[c] = f
                continue
            rec = {f: cells.get(c) for c, f in cols.items()}
            tag = txt(rec.get('Tag'))
            if not tag or tag.lower() in ('total', 'sum'):
                continue
            base = {'SourceSheet': name, 'RowNo': r, 'Tag': tag[:80], 'Phase': txt(rec.get('Phase')),
                    'UnitCode': txt(rec.get('UnitCode')), 'Category': txt(rec.get('Category')),
                    'SubContractor': txt(rec.get('SubContractor')), 'Priority': txt(rec.get('Priority')),
                    'Side': txt(rec.get('Side')), 'Maker': txt(rec.get('Maker')), 'Remark': (txt(rec.get('Remark')) or '')[:300] or None}
            for f in [f for f in cols.values() if f in _TAG_MEASURE.values() or f.startswith('M:')]:
                v = num(rec.get(f))
                if v is not None:
                    res.stg['TagQuantity'].append({**base, 'Measure': f[2:] if f.startswith('M:') else f, 'Value': v})
            n += 1
        res.notes.append(f'{name}: {n} tags')


# ---------------------------------------------------------------- narrative (Cov-P)
_NAR_HEADS = ('major activities', 'client remark', 'problems', 'issues', 'remarks', 'hse', 'constraints',
              'next day plan', 'planned activities', 'critical issues')


def _narrative(wb, res):
    sh = wb.find_sheet('Cov-P')
    if not sh:
        return
    started, section, line = False, None, 0
    for r, cells in wb.rows(sh, max_col=30):
        texts = [(c, v.strip()) for c, v in sorted(cells.items()) if isinstance(v, str) and v.strip()]
        if not texts:
            continue
        if not started:
            started = any(t.lower().startswith('narrative report') for _, t in texts)
            continue
        first = texts[0][1]
        if first.lower().startswith(('approved by', 'confirmed by', 'prepared by', 'checked by')):
            continue
        if first.lower().startswith(('name', 'sign')):
            if section and section.lower() == 'client remark':
                break
            continue
        if first.lower().rstrip(':') in _NAR_HEADS:
            section, line = first.rstrip(':').strip(), 0
            continue
        for _, t in texts:
            line += 1
            u = re.search(r'\bUNIT\s*#?\s*(\d{2})', t, re.I)
            tg = re.findall(r'\(([^()]+)\)', t)
            res.stg['Narrative'].append({'Section': section or 'Narrative', 'LineNum': line, 'RowNo': r, 'Text': t[:1000],
                                         'UnitCode': u.group(1) if u else None, 'Tag': tg[-1].strip()[:80] if tg else None})
    res.notes.append(f"narrative {len(res.stg['Narrative'])} lines")


# ---------------------------------------------------------------- Cnt-t (contractor daily table)
def _cnt_t(wb, res):
    sh = wb.find_sheet('Cnt-t')
    if not sh:
        return
    cols = None
    for r, cells in wb.rows(sh, max_col=12):
        if cols is None:
            if r > 20:
                raise ParseError('Cnt-t: header row with "Contractor" not found')
            found = {_norm(v): c for c, v in cells.items() if isinstance(v, str)}
            if 'contractor' in found and 'type' in found:
                cols = {'Today': found.get('today'), 'Contractor': found['contractor'], 'JobPhase': found.get('jobphase'),
                        'UOM': found.get('unit'), 'TotalDone': found.get('totaldone'), 'Type': found['type'],
                        'MonthlyQty': found.get('monthlyqty')}
            continue
        g = lambda k: cells.get(cols[k]) if cols.get(k) else None
        con = txt(g('Contractor'))
        if not con or con.lower() in ('x', 'contractor'):
            continue
        res.stg['CntDaily'].append({'RowNo': r, 'Contractor': con[:80], 'JobPhase': (txt(g('JobPhase')) or '')[:200] or None,
                                    'UOM': (txt(g('UOM')) or '')[:20] or None, 'Type': (txt(g('Type')) or '')[:40] or None,
                                    'Today': num(g('Today')), 'TotalDone': num(g('TotalDone')), 'MonthlyQty': num(g('MonthlyQty'))})
    res.notes.append(f"Cnt-t {len(res.stg['CntDaily'])} rows")


def _block_owner(grid, c):
    """contractor of a block starting at column c: row 6 at c, else row 1 at c, else row 6 to the left"""
    v = txt(grid.get(6, {}).get(c)) or txt(grid.get(1, {}).get(c))
    if v:
        return v
    for k in range(c - 1, 0, -1):
        v = txt(grid.get(6, {}).get(k))
        if v:
            return v
    return None


def _manpower(wb, res):
    grid = {}
    data = []
    for r, cells in wb.rows('Manpower', max_col=120):
        if r <= 8:
            grid[r] = cells
        else:
            data.append((r, cells))
    shift_row = grid.get(8, {})
    # blocks of 3 columns (D, N, R) from column E up to the 'Total' block; Local / Non Local alternate
    blocks = []
    c = 5
    while c < 200:
        owner = _block_owner(grid, c)
        if not owner or owner.lower() == 'total':
            break                # columns right of Total are old areas, not part of the daily total
        blocks.append((c, owner))
        c += 3
    # Local / Non Local of each block is by row 7 labels
    loc_row = grid.get(7, {})
    group, group_code, direct = None, None, 'Direct'
    order = 0
    for r, cells in data:
        code, name, sec = txt(cells.get(2)), txt(cells.get(4)), txt(cells.get(3))
        if sec and not code:
            if sec.lower().startswith('indirect'):
                direct = 'Indirect'
            elif sec.lower().startswith('direct'):
                direct = 'Direct'
            else:
                group = sec
            continue
        if not code or not re.match(r'^[A-Z]{2,6}\.\d+', code):
            continue
        order += 1
        gcode = txt(cells.get(1))
        for bi, (start, owner) in enumerate(blocks):
            loc = txt(loc_row.get(start)) or ('Local' if bi % 2 == 0 else 'Non Local')
            for k in range(start, start + 3):
                v = num(cells.get(k))
                if not v:
                    continue
                sh = 'DNR'[k - start]
                res.stg['Manpower'].append({
                    'ContractorAlias': owner, 'TradeCode': code, 'GroupCode': gcode, 'GroupName': group,
                    'TradeName': name, 'DirectIndirect': direct, 'SortOrder': order,
                    'IsLocal': 0 if (loc or '').lower().startswith('non') else 1, 'Shift': sh, 'Headcount': v})
    res.notes.append('manpower blocks: ' + ', '.join(f'{col_letters(c)}={o}' for c, o in blocks))
    # compare with the sheet's own Total block (the 6 columns after the last contractor block)
    if blocks:
        tstart = blocks[-1][0] + 3
        if (_block_owner(grid, tstart) or '').lower() == 'total':
            sheet_total = sum(num(cells.get(k)) or 0 for r, cells in data
                              if re.match(r'^[A-Z]{2,6}\.\d+', txt(cells.get(2)) or '') for k in range(tstart, tstart + 6))
            ours = sum(m['Headcount'] for m in res.stg['Manpower'])
            res.check('Manpower: contractors add up to the Total columns', sheet_total, ours,
                      abs(sheet_total - ours) < 0.5, warn_only=True)


def _machinery(wb, sheet, res):
    grid = {}
    data = []
    for r, cells in wb.rows(sheet, max_col=120):
        if r <= 7:
            grid[r] = cells
        else:
            data.append((r, cells))
    st_row = grid.get(7, {})
    blocks = []
    c = 5
    while c < 200:           # blocks of 4 columns (D, N, I, R) from column E up to 'Total'
        owner = _block_owner(grid, c)
        if not owner or owner.lower() == 'total':
            break
        blocks.append((c, owner))
        c += 4
    order = 0
    for r, cells in data:
        code = txt(cells.get(1))
        if not code or not re.match(r'^MC[A-Z]*\d+', code):
            continue
        order += 1
        for start, owner in blocks:
            for k in range(start, start + 4):
                v = num(cells.get(k))
                sh = 'DNIR'[k - start]
                if v:
                    res.stg['Machinery'].append({
                        'ContractorAlias': owner, 'MachineCode': code, 'Class': txt(cells.get(2)),
                        'Discipline': txt(cells.get(3)), 'MachineName': txt(cells.get(4)), 'SortOrder': order,
                        'Status': sh, 'Qty': v})
    res.notes.append('machinery blocks: ' + ', '.join(f'{col_letters(c)}={o}' for c, o in blocks))


# ================================================================== weekly contractor DBs
WEEKLY_COMMON = {
    'Parent': ('Sub-Activity ID', 'Sub Activity ID'), 'ActID': 'Activity ID', 'LVL': ('LVL', 'LEVEL'),
    'Unit': 'Unit', 'Disc': 'Disc.', 'WP': 'Work Package', 'Tag': ('TAG', 'Tag'), 'P6': 'P6 ID',
    'Name': ('Activities|Activity Name', 'Task Name'), 'Price': 'Price', 'UOM': 'UOM',
    'WV': ('W.V%', 'W.V'), 'WF': ('W.F %', 'W.F%', 'W.F'),
    'AStart': 'Date|Actual Start', 'AFinish': 'Date|Actual finish',
    'EstC': 'Estimate|Contract', 'EstN': ('Estimate|New', 'New'),
    'ActLast': ('Last Week|Actual', 'Last Week|actual', 'Last Week Act.|%'), 'QLast': 'Last Week Act.|QTY',
    'PlanWk': 'This Week|Plan %', 'ActWk': 'This Week|Actual %', 'QWk': 'This Week|Actual QTY',
    'PStart': 'Start', 'PFinish': 'Finish', 'OD': 'OD',
}
WEEKLY_OPTIONAL = ('Unit', 'Disc', 'WP', 'Tag', 'P6', 'Price', 'UOM', 'AStart', 'AFinish', 'EstN', 'QLast', 'QWk',
                   'ActLast', 'Parent', 'OD', 'PlanQ', 'ActQ', 'PlanAlt', 'ActAlt', 'EstC')

WEEKLY_SHEETS = {
    # source -> list of (sheet, package, group row, sub row, extra field specs)
    'WeeklyEHD': [('WBS -REV01', 'ED1', 5, 6, {
        'PlanQ': 'Up to Now (QTY)|Plan', 'ActQ': 'Up to Now (QTY)|Actual',
        'PlanCum': 'Up to Now (%)|Plan', 'ActCum': 'Up to Now (%)|Actual'})],
    'WeeklySOI': [(s, p, 4, 5, {
        'PlanQ': 'Cumulative|Plan QTY', 'ActQ': 'Cumulative|Actual QTY',
        'PlanCum': 'Cumulative|Plan %', 'ActCum': 'Cumulative|Actual %',
        'PlanAlt': 'Up to Now (%)|Plan', 'ActAlt': 'Up to Now (%)|Actual'}) for s, p in (('PMS 1', 'PMS1'), ('PMS 2', 'PMS2'))],
    'WeeklyFRJ': [
        ('Piling PMS', 'PILING', 4, 5, {
            'PlanQ': 'Up to Now (QTY)|Plan', 'ActQ': 'Up to Now (QTY)|Actual',
            'PlanCum': 'Up to Now (%)|Plan', 'ActCum': 'Up to Now (%)|Actual',
            'PlanAlt': 'Up To Now %|Plan', 'ActAlt': 'Up To Now %|Actual'}),
        # PR-5301: the official figure is 'Up to Now (%)' (done qty / estimate, weighted up the tree; matches the
        # daily PMS sheet 'PR-5301 FRJ'). The 'Cumulative' block is broken in the 2026-10-30 DB: Plan QTY / Plan %
        # are #REF! and the leaf 'Actual %' cells are typed constants (e.g. 100% with 0 done), rolling up to 62.5%.
        # It is kept as the Alt figure only. Checked 2026-11-05.
        ('PR-5301 PMS', 'PR5301', 3, 4, {
            'ActID': '@L', 'Parent': 'Sub Activity ID',
            'PlanQ': 'Up to Now (QTY)|Plan', 'ActQ': 'Up to Now (QTY)|Actual',
            'PlanCum': 'Up to Now (%)|Plan', 'ActCum': 'Up to Now (%)|Actual',
            'PlanAlt': 'Cumulative|Plan %', 'ActAlt': 'Cumulative|Actual %'})],
}
CONTRACTOR_OF = {'WeeklyEHD': 'EHD', 'WeeklySOI': 'SOI', 'WeeklyFRJ': 'FRJ'}


def parse_weekly(path, source_type, name=None):
    wb = Workbook(path)
    code = CONTRACTOR_OF[source_type]
    res = Result(source_type, code)
    res.data_date = date_from_name(name or os.path.basename(path))
    if res.data_date is None:
        raise ParseError('cannot read the date from the file name (expected yyyy.mm.dd)')
    for sheet, pkg, gr, sr, extra in WEEKLY_SHEETS[source_type]:
        if sheet not in wb.sheets:
            res.notes.append(f'sheet {sheet} not found, skipped')
            continue
        grid, data = {}, []
        for r, cells in wb.rows(sheet, max_col=60):
            if r <= sr:
                grid[r] = cells
            else:
                data.append((r, cells))
        # data date inside the file: the cell right of 'Data Date:' / 'تاریخ'
        for r in sorted(grid):
            for c, v in grid[r].items():
                if txt(v) in ('Data Date:', 'تاریخ') and from_serial(grid[r].get(c + 1)):
                    res.date_in_file = res.date_in_file or from_serial(grid[r].get(c + 1))
        h = Header(grid, gr, sr, 1, 60, sheet)
        fields = dict(WEEKLY_COMMON)
        fields.update(extra)
        F = h.map(fields, optional=WEEKLY_OPTIONAL)
        g = lambda cells, k: cells.get(F[k]) if F.get(k) else None
        n = 0
        for r, cells in data:
            aid = txt(g(cells, 'ActID'))
            if not aid or aid.lower() in ('activity id',):
                continue
            lvl = num(g(cells, 'LVL'))
            od = num(g(cells, 'OD'))
            n += 1
            res.stg['CAct'].append({
                'ContractorCode': code, 'Package': pkg, 'SourceSheet': sheet, 'ActivityID': aid,
                'ParentActivityID': txt(g(cells, 'Parent')), 'LVL': int(lvl) if lvl is not None else None,
                'ActivityName': txt(g(cells, 'Name')), 'UnitCode': txt(g(cells, 'Unit')), 'Discipline': txt(g(cells, 'Disc')),
                'WorkPackage': txt(g(cells, 'WP')), 'Tag': txt(g(cells, 'Tag')), 'P6ID': txt(g(cells, 'P6')),
                'UOM': txt(g(cells, 'UOM')), 'Price': num(g(cells, 'Price')),
                'PlanStart': from_serial(g(cells, 'PStart')), 'PlanFinish': from_serial(g(cells, 'PFinish')),
                'PlanDuration': int(od) if od is not None else None,
                'WV': num(g(cells, 'WV')), 'WF': num(g(cells, 'WF')), 'EstContract': num(g(cells, 'EstC')),
                'EstNew': num(g(cells, 'EstN')), 'QtyLast': num(g(cells, 'QLast')), 'ActualLast': pct(g(cells, 'ActLast')),
                'QtyPeriod': num(g(cells, 'QWk')), 'QtyCum': num(g(cells, 'ActQ')), 'PlanQtyCum': num(g(cells, 'PlanQ')),
                'PlanPeriod': pct(g(cells, 'PlanWk')), 'ActualPeriod': pct(g(cells, 'ActWk')),
                'PlanCum': pct(g(cells, 'PlanCum')), 'ActualCum': pct(g(cells, 'ActCum')),
                'PlanCumAlt': pct(g(cells, 'PlanAlt')), 'ActualCumAlt': pct(g(cells, 'ActAlt')),
                'ActualStart': from_serial(g(cells, 'AStart')), 'ActualFinish': from_serial(g(cells, 'AFinish'))})
        res.notes.append(f'{sheet}: {n} rows')
    _weekly_kpi(wb, res, code)
    _change_log(wb, res, code)
    if res.date_in_file and res.date_in_file != res.data_date:
        res.check('Data date in file = file name date', res.data_date, res.date_in_file, False, warn_only=True)
    wb.scan_errors_rest()
    add_errors(res, wb)
    return res


def _weekly_kpi(wb, res, code):
    specs = {'EHD': [('Monthly SPI', 'ED1', 'Pct'), ('Weekly SPI', 'ED1', 'Pct')],
             'SOI': [('General Weekly SPI', 'ALL', 'Pct')],
             'FRJ': [('Weekly SPI  1', 'PILING', 'Count')]}[code]
    seen = set()
    for sheet, pkg, basis in specs:
        s = wb.find_sheet(sheet)
        if not s:
            continue
        grid = wb.grid(s, max_col=80, max_row=16)
        spi_row = next((r for r in sorted(grid) if txt(grid[r].get(1)) == 'SPI' or txt(grid[r].get(2)) == 'SPI'), None)
        if not spi_row:
            continue
        date_row = next((r for r in range(spi_row - 1, 0, -1)
                         if sum(1 for v in grid.get(r, {}).values() if from_serial(v)) >= 3), None)
        label_row = next((r for r in range(date_row - 1, 0, -1)
                          if any(isinstance(v, str) for v in grid.get(r, {}).values())), None) if date_row else None
        if not date_row:
            continue
        for c, v in grid[date_row].items():
            d = from_serial(v)
            if not d or (pkg, d) in seen:
                continue
            p, a, spi = num(grid.get(spi_row - 2, {}).get(c)), num(grid.get(spi_row - 1, {}).get(c)), num(grid[spi_row].get(c))
            if p is None:
                continue          # future weeks have no plan yet
            seen.add((pkg, d))
            res.stg['WeeklyKPI'].append({'ContractorCode': code, 'Package': pkg,
                                         'WeekLabel': txt(grid.get(label_row, {}).get(c)) if label_row else None,
                                         'WeekEndDate': d, 'PlanValue': p, 'ActualValue': a, 'SPI': spi, 'Basis': basis})


def _change_log(wb, res, code):
    s = wb.find_sheet('Data base History', 'Data Base History')
    if not s:
        return
    grid = wb.grid(s, max_col=8)
    for r in sorted(grid):
        if r == 1:
            continue
        c = grid[r]
        vals = [txt(c.get(k)) for k in range(1, 8)]
        if not any(vals):
            continue
        if code == 'EHD':      # no, date, description, item, old, new
            d = from_serial(c.get(2))
            res.stg['ChangeLog'].append({'ContractorCode': code, 'ChangeDate': d.isoformat() if d else vals[1],
                                         'Description': vals[2], 'Item': vals[3], 'OldValue': vals[4], 'NewValue': vals[5]})
        else:                  # description, unit/tag, date, coordination
            res.stg['ChangeLog'].append({'ContractorCode': code, 'Description': vals[0], 'Item': vals[1],
                                         'ChangeDate': vals[2], 'CoordinatedBy': vals[3]})


# ================================================================== mobilization
def parse_mob(path, name=None):
    wb = Workbook(path)
    res = Result('Mobilization', 'MOB')
    sheet = wb.find_sheet('Final Replan')
    if not sheet:
        if wb.find_sheet('PMS-Overall'):
            return _parse_mob_old(wb, res, name or os.path.basename(path))
        raise ParseError('sheet Final Replan not found (and no old-layout PMS-Overall sheet either)')
    grid = wb.grid(sheet, max_col=17)
    res.data_date = from_serial(grid.get(2, {}).get(col_no('M')))
    res.date_in_file = res.data_date
    nd = date_from_name(name or os.path.basename(path))
    if res.data_date is None:
        res.data_date = nd
    h = Header(grid, 3, 3, 1, 17, sheet)
    F = h.map({'Row': 'ردیف', 'Act': 'فعالیت', 'Bld': 'سازه', 'Dur': 'مدت زمان (روز)', 'PS': 'شروع برنامه ای',
               'PF': 'پایان برنامه ای', 'Pri': 'اولویت', 'Mat': 'وضعیت متریال/ مشکلات', 'Req': 'شماره درخواست',
               'WF': 'ضریب وزنی', 'Plan': 'پیشرفت برنامه ای', 'Act%': 'پیشرفت واقعی', 'Resp': 'مسئول پیگیری',
               'Crit': 'مسیر بحرانی'}, optional=('Req', 'Resp', 'Crit', 'Mat', 'Pri', 'Dur'))
    for r in sorted(grid):
        if r <= 3:
            continue
        c = grid[r]
        act, bld = txt(c.get(F['Act'])), txt(c.get(F['Bld']))
        if not act or not bld:
            continue
        mat, crit = txt(c.get(F['Mat'])) if F['Mat'] else None, txt(c.get(F['Crit'])) if F['Crit'] else None
        res.stg['Mob'].append({
            'Building': bld, 'ActivityName': act, 'IsBuildingRow': 1 if act == bld else 0, 'RowNo': int(num(c.get(F['Row'])) or 0),
            'WF': num(c.get(F['WF'])), 'PlanPct': pct(c.get(F['Plan'])), 'ActualPct': pct(c.get(F['Act%'])),
            'PlanStart': from_serial(c.get(F['PS'])), 'PlanFinish': from_serial(c.get(F['PF'])),
            'Duration': int(num(c.get(F['Dur']))) if F['Dur'] and num(c.get(F['Dur'])) is not None else None,
            'Priority': txt(c.get(F['Pri'])) if F['Pri'] else None,
            'MaterialStatus': None if mat in (None, '0') else mat, 'RequestNo': txt(c.get(F['Req'])) if F['Req'] else None,
            'Responsible': (lambda v: None if v in (None, '0') else v)(txt(c.get(F['Resp'])) if F['Resp'] else None),
            'IsCritical': 1 if crit and crit not in ('0',) else 0})
    if nd and res.data_date and nd != res.data_date:
        res.notes.append(f'file name date {nd} differs from plan date {res.data_date} (plan date used)')
    wb.scan_errors_rest()
    add_errors(res, wb)
    return res


def _parse_mob_old(wb, res, name):
    """old monthly layout (e.g. 3-Monthly report\\Update PMS\\Mobilization & Demobilization 2026.05.10.xlsx, added
    2026-11-10): one sheet PMS-Overall, English activity tree O.2.CM.xxyy. Rows whose code ends in '00' (and the top
    rows) are buildings; the rows under them are their activities. Plan% is given on building rows only."""
    sheet = wb.find_sheet('PMS-Overall')
    grid = wb.grid(sheet, max_col=20)
    hdr = next((r for r in sorted(grid) if r < 30 and txt(grid[r].get(1)) == 'Activity ID'), None)
    if hdr is None:
        raise ParseError('old Mobilization layout: header "Activity ID" not found in PMS-Overall')
    H = {txt(v): k for k, v in grid[hdr].items() if txt(v)}
    H2 = {txt(v): k for k, v in grid.get(hdr + 1, {}).items() if txt(v)}
    c_wf = H.get('W.F%')
    c_plan = H2.get('Plan%') or H.get('Up to Now')
    c_act = H2.get('Actual%') or ((c_plan + 1) if c_plan else None)
    if not (c_wf and c_plan and c_act):
        raise ParseError('old Mobilization layout: W.F% / Plan% / Actual% columns not found')
    res.data_date = None
    for r in sorted(grid)[:6]:
        for v in grid[r].values():
            d = from_serial(v)
            if d:
                res.data_date = d
                break
        if res.data_date:
            break
    res.date_in_file = res.data_date
    nd = date_from_name(name)
    res.data_date = res.data_date or nd
    building = None
    for r in sorted(grid):
        if r <= hdr + 1:
            continue
        c = grid[r]
        code = txt(c.get(1))
        names = [txt(c.get(k)) for k in range(3, 12) if txt(c.get(k))]
        if not code or not names:
            continue
        act = names[-1]
        is_bld = code.endswith('00') or code.count('.') <= 3
        if is_bld:
            building = act
        res.stg['Mob'].append({
            'Building': building or act, 'ActivityName': act, 'IsBuildingRow': 1 if is_bld else 0,
            'RowNo': int(num(c.get(2)) or r), 'WF': num(c.get(c_wf)), 'PlanPct': pct(c.get(c_plan)),
            'ActualPct': pct(c.get(c_act)), 'PlanStart': None, 'PlanFinish': None, 'Duration': None, 'Priority': None,
            'MaterialStatus': None, 'RequestNo': None, 'Responsible': None, 'IsCritical': 0})
    res.notes.append('old monthly layout (PMS-Overall, English names): activities are kept apart from the Final Replan ones')
    if nd and res.data_date and nd != res.data_date:
        res.notes.append(f'file name date {nd} differs from the date in the file {res.data_date} (file date used)')
    wb.scan_errors_rest()
    add_errors(res, wb)
    return res
