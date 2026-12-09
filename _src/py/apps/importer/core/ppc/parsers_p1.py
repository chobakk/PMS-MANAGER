"""Phase 1 daily PMS ("CSM Report YYYY.MM.DD.xlsm/.xlsb", older "CSM Daily Report YYYY-MM-DD.xlsb") -> stg.* rows
(added 2026-11-12). Same layout from 2021 to 2026, checked on the 2023-04-25, 2025-12-31 and 2026-10-30 files:

  CSM_Overall  row 7 'Cut of Date' (= data date); rows 8/9 headers; row with T10 = 'CSM.1' = project Plan/Actual
  CSM_ODCC     ODCC portion activity tree   } header rows 7 (group: Work Quantity / UP to Last / This Period|Today /
  CSM_SEI      SEI portion activity tree    }   Up To Now / Date) and 8 (Level, Parent, Activity ID, Task, Effective W.F ...)
  W Prg-In     man-hours: 'Job Description' block Direct / Indirect / Total x Up to Last / Today / Up to Now

There is no Cov-P / PMS-Overall in Phase 1, so parsers.parse_daily (Phase 2-2) is not used for these files.
Columns are found by header text (whitespace and line breaks ignored), never by letter.
"""
import os, re
from .xlsx import Workbook
from .dates import from_serial
from .parsers import Header, ParseError, Result, add_errors, num, pct, txt

NAME_RE = re.compile(r'^csm (daily )?report\b', re.I)
SHEETS = (('CSM_ODCC', 'ODCC'), ('CSM_SEI', 'SEI'))


def date_from_name(name):
    """2026.10.30 | 2025.12..30 | 2026.1.5 | 2023-04-25 -> date"""
    import datetime as dt
    m = re.search(r'(20\d\d)[.\-_ ]{1,2}(\d{1,2})[.\-_ ]{1,2}(\d{1,2})(?!\d)', name)
    if not m:
        return None
    try:
        return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    except ValueError:
        return None


def is_daily(name):
    n = os.path.basename(name)
    return bool(NAME_RE.match(n)) and n.lower().endswith(('.xlsx', '.xlsm', '.xlsb')) and date_from_name(n) is not None


def _norm(v):
    s = txt(v)
    return ' '.join(s.split()) if isinstance(s, str) else s


def _hdr(wb, sheet, group_row, sub_row, max_col=60):
    g = wb.grid(sheet, max_col=max_col, min_row=group_row, max_row=sub_row)
    g = {r: {c: _norm(v) for c, v in cells.items()} for r, cells in g.items()}
    return Header(g, group_row, sub_row, 1, max_col, sheet)


def _find_label(grid, label):
    for r in sorted(grid):
        for c, v in sorted(grid[r].items()):
            if _norm(v) and _norm(v).lower() == label.lower():
                return r, c
    return None


def parse_daily_p1(path, name=None):
    name = name or os.path.basename(path)
    wb = Workbook(path)
    res = Result('DailyPMS')
    for s, _ in SHEETS + (('CSM_Overall', ''),):
        if not wb.find_sheet(s):
            raise ParseError(f'not a Phase 1 daily PMS: sheet {s} is missing (sheets: {", ".join(wb.sheet_names()[:15])})')

    # ---- data date: CSM_Overall 'Cut of Date'
    ov = wb.grid('CSM_Overall', max_col=40, max_row=12)
    hit = _find_label(ov, 'Cut of Date')
    cut = None
    if hit:
        r, c = hit
        cut = next((from_serial(v) for cc, v in sorted(ov[r].items()) if cc > c and from_serial(v)), None)
    name_date = date_from_name(name)
    if cut is None and name_date is None:
        raise ParseError("CSM_Overall 'Cut of Date' is empty and the file name has no date")
    res.data_date = cut or name_date
    res.date_in_file = cut
    res.check('Report date = file name date', name_date, cut, name_date == cut, warn_only=True,
              detail="CSM_Overall 'Cut of Date' is used as the data date")
    if cut is None:
        res.notes.append("no 'Cut of Date' in CSM_Overall: file name date used")

    # ---- project Plan / Actual (CSM_Overall, row whose T10 code is CSM.1)
    site = {'ReportNo': None, 'Weather': None, 'TempText1': None, 'TempText2': None, 'ManHoursCum': None,
            'DirectToday': None, 'IndirectToday': None, 'ProjectPlanCum': None, 'ProjectActualCum': None}
    try:
        h = _hdr(wb, 'CSM_Overall', 8, 9, 40)
        F = h.map({'Code': 'T10', 'Plan': 'Update Up to Now|Plan', 'Act': 'Update Up to Now|Actual'})
        for r, cells in wb.rows('CSM_Overall', max_col=40, min_row=10, max_row=40):
            if txt(cells.get(F['Code'])) == 'CSM.1':
                site['ProjectPlanCum'], site['ProjectActualCum'] = pct(cells.get(F['Plan'])), pct(cells.get(F['Act']))
                break
    except ParseError as e:
        res.notes.append(f'project progress not read: {e}')
    if site['ProjectActualCum'] is None:
        res.check('Project progress (CSM.1) found', 'value', None, False, warn_only=True, detail='CSM_Overall row CSM.1')

    # ---- man-hours (W Prg-In 'Job Description' block)
    if wb.find_sheet('W Prg-In'):
        wg = wb.grid('W Prg-In', max_col=40, max_row=30)
        hit = _find_label(wg, 'Job Description')
        if hit:
            r0, c0 = hit
            for r in range(r0 + 1, r0 + 8):
                lab = (_norm(wg.get(r, {}).get(c0)) or '').lower()
                today, cum = num(wg.get(r, {}).get(c0 + 2)), num(wg.get(r, {}).get(c0 + 3))
                if lab == 'direct':
                    site['DirectToday'] = today
                elif lab == 'indirect':
                    site['IndirectToday'] = today
                elif lab == 'total':
                    site['ManHoursCum'] = cum
    res.stg['SiteDaily'].append(site)

    # ---- activity trees
    seen = {}
    for sheet, portion in SHEETS:
        h = _hdr(wb, sheet, 7, 8, 45)
        F = h.map({
            'LVL': 'Level', 'Parent': ('Parent Activity', 'Parent ID'), 'ActID': 'Activity ID', 'Name': 'Task',
            'Unit': 'Unit', 'Disc': 'Dis', 'Tag': 'Tag', 'SubCon': 'SubCon',
            'WV': 'Effective W.F', 'WF': 'Weight Factor',
            'PlanLast': 'UP to Last|Plan', 'ActLast': 'UP to Last|Actual',
            'PlanToday': ('This Period|Plan', 'Today|Plan'), 'ActToday': ('This Period|Actual', 'Today|Actual'),
            'PlanCum': 'Up To Now|Plan', 'ActCum': 'Up To Now|Actual',
            'PStart': 'Plan Start Date', 'PFinish': 'Plan Finish Date',
            'AStart': 'Actual Start Date', 'AFinish': 'Actual Finish Date'},
            optional=('SubCon', 'Tag', 'Disc', 'Unit', 'PStart', 'PFinish', 'AStart', 'AFinish'))
        G = lambda cells, k: cells.get(F[k]) if F.get(k) else None
        n = 0
        for r, cells in wb.rows(sheet, max_col=45, min_row=9):
            aid = txt(cells.get(F['ActID']))
            if not aid or aid.startswith('#'):
                continue
            if aid in seen:
                res.check('Activity ID unique', 1, 2, False, warn_only=True, detail=f'{aid}: {seen[aid]} and {sheet}!{r}')
                continue
            seen[aid] = f'{sheet}!{r}'
            lvl = num(cells.get(F['LVL']))
            ps, pf = from_serial(G(cells, 'PStart')), from_serial(G(cells, 'PFinish'))
            res.stg['Activity'].append({
                'ActivityID': aid[:60], 'ParentActivityID': (txt(cells.get(F['Parent'])) or None),
                'LVL': int(lvl) if lvl is not None and 0 <= lvl < 256 else None, 'RowNo': r,
                'ActivityName': (txt(cells.get(F['Name'])) or '')[:300] or None, 'UnitCode': txt(G(cells, 'Unit')),
                'Discipline': txt(G(cells, 'Disc')), 'TagOwn': txt(G(cells, 'Tag')),
                'SubContractorText': txt(G(cells, 'SubCon')) or portion, 'SubContractorActivityID': None,
                'PlanStart': ps, 'PlanFinish': pf, 'PlanDuration': (pf - ps).days + 1 if ps and pf and pf >= ps else None,
                'WV': num(cells.get(F['WV'])), 'WF': num(cells.get(F['WF'])),
                'PlanLast': pct(cells.get(F['PlanLast'])), 'ActualLast': pct(cells.get(F['ActLast'])),
                'PlanToday': pct(cells.get(F['PlanToday'])), 'ActualToday': pct(cells.get(F['ActToday'])),
                'PlanCum': pct(cells.get(F['PlanCum'])), 'ActualCum': pct(cells.get(F['ActCum'])),
                'ActualStart': from_serial(G(cells, 'AStart')), 'ActualFinish': from_serial(G(cells, 'AFinish'))})
            n += 1
        res.check(f'{sheet} activities read', '>0', n, n > 0)
    ids = set(seen)
    # a portion root points at a parent that is not in the file (e.g. S.1 -> C.CI): keep it a root
    for a in res.stg['Activity']:
        if a['ParentActivityID'] and a['ParentActivityID'] not in ids:
            a['ParentActivityID'] = None
    add_errors(res, wb)
    res.notes.append('Phase 1 layout (CSM_Overall / CSM_ODCC / CSM_SEI)')
    return res
