"""Soleh Iran's daily report in its own tables, column for column as in their file (schema soleh):

    soleh.Report     one row per report day: date, report no, file, the PMS sheet used
    soleh.Progress   every row of their PMS ('PMS (n)', Source = PMS) and PMS EXTRA (Source = EXTRA): their IDs, tag, unit, UOM, W.F / W.V,
                     plan dates, contract / new quantity, quantity up to last / today / up to now, plan / actual % up to last / today / up to now
    soleh.PlanCurve  the daily plan columns of the newest report (their dates right of 'Var': % on summary rows, quantity on items), replaced by each newer report
    soleh.Material   Material sheet blocks (Rebar, Anchorbolt ...): item, unit, up to last / today / up to now
    soleh.DayFact    General Information & HSE: temperature, shift, site status, man-hours and machine-hours lines
A report day loaded again replaces that day's rows.  Whatever is not read here is still in imp.Cell (ppc/cells.py)."""
import datetime as dt, os, re, tempfile
from . import db
from .parsers import num, txt, pct, from_serial

DDL = """
IF SCHEMA_ID('soleh') IS NULL EXEC('CREATE SCHEMA soleh');
IF OBJECT_ID('soleh.Report') IS NULL
CREATE TABLE soleh.Report (ReportDate date PRIMARY KEY, ReportNo nvarchar(40) NULL, FileName nvarchar(400) NULL, FilePath nvarchar(1000) NULL,
  PMSSheet nvarchar(100) NULL, Activities int NULL, ImportedAt datetime2(0) DEFAULT SYSDATETIME());
IF OBJECT_ID('soleh.Progress') IS NULL
CREATE TABLE soleh.Progress (ReportDate date NOT NULL, Source varchar(10) NOT NULL, RowNo int NOT NULL, ActivityID nvarchar(60) NOT NULL,
  ParentID nvarchar(60) NULL, ActivityName nvarchar(300) NULL, Tag nvarchar(80) NULL, IDCode nvarchar(40) NULL, UnitCode nvarchar(20) NULL,
  Discipline nvarchar(40) NULL, WorkPackage nvarchar(120) NULL, P6ID nvarchar(60) NULL, LVL int NULL, UOM nvarchar(20) NULL,
  WF float NULL, WV float NULL, PlanStart date NULL, PlanFinish date NULL, ActualStart date NULL, ActualFinish date NULL,
  QtyContract float NULL, QtyNew float NULL, QtyLast float NULL, QtyToday float NULL, QtyNow float NULL,
  PlanLast float NULL, ActualLast float NULL, PlanToday float NULL, ActualToday float NULL, PlanCum float NULL, ActualCum float NULL, Var float NULL,
  PRIMARY KEY (ReportDate, Source, RowNo));
IF OBJECT_ID('soleh.PlanCurve') IS NULL
CREATE TABLE soleh.PlanCurve (ReportDate date NOT NULL, Source varchar(10) NOT NULL, ActivityID nvarchar(60) NOT NULL, CurveDate date NOT NULL,
  Value float NOT NULL, PRIMARY KEY (Source, ActivityID, CurveDate)) WITH (DATA_COMPRESSION = PAGE);
IF OBJECT_ID('soleh.Material') IS NULL
CREATE TABLE soleh.Material (ReportDate date NOT NULL, Section nvarchar(100) NOT NULL, RowNo int NOT NULL, Item nvarchar(200) NULL, UOM nvarchar(20) NULL,
  QtyLast float NULL, QtyToday float NULL, QtyNow float NULL, PRIMARY KEY (ReportDate, Section, RowNo));
IF OBJECT_ID('soleh.DayFact') IS NULL
CREATE TABLE soleh.DayFact (ReportDate date NOT NULL, Item nvarchar(200) NOT NULL, NumValue float NULL, TextValue nvarchar(200) NULL,
  PRIMARY KEY (ReportDate, Item));
"""
LABELS = {'tag': 'Tag', 'id code': 'IDCode', 'activities': 'Name', 'uom': 'UOM', 'w.f': 'WF', 'w.v': 'WV', 'unit': 'Unit', 'disc.': 'Disc',
          'work package': 'WorkPackage', 'p6 id': 'P6ID', 'lvl': 'LVL', 'plan start': 'PStart', 'plan finish': 'PFinish',
          'start actual': 'AStart', 'actual start': 'AStart', 'actual finish': 'AFinish', 'contract': 'Contract', 'new': 'New', 'var': 'Var'}


def _cols(g, s):
    """their header: a label row (g) and a sub row (s); quantities = 'up to last / today / up to now' left of the first Plan%"""
    out, pairs, qty = {}, [], []
    for c in sorted(set(g) | set(s)):
        for v in (g.get(c), s.get(c)):
            k = LABELS.get((txt(v) or '').lower())
            if k and k not in out:
                out[k] = c
        sub = (txt(s.get(c)) or '').lower()
        if sub in ('plan%', 'actual%'):
            pairs.append((sub, c))
        elif sub in ('up to last', 'today', 'up to now') and not pairs:
            qty.append(c)
    for i, k in enumerate(('QtyLast', 'QtyToday', 'QtyNow')[:len(qty)]):
        out[k] = qty[i]
    plans = [c for k, c in pairs if k == 'plan%']
    acts = [c for k, c in pairs if k == 'actual%']
    for i, k in enumerate(('Last', 'Today', 'Cum')):
        if i < len(plans): out['Plan' + k] = plans[i]
        if i < len(acts): out['Act' + k] = acts[i]
    last = max([c for _, c in pairs] + [out.get('Var', 0)])
    curve = {}
    for c in sorted(k for k in s if k > last + 1):      # the first run of date columns right of Var (another date block may follow)
        v = s[c]
        d = from_serial(v) if isinstance(v, (int, float)) else _dmy(v)
        if not d:
            if curve: break
            continue
        if curve and c != max(curve) + 1:
            break
        curve[c] = d
    return out, curve


def _dmy(v):
    m = re.fullmatch(r'(\d{1,2})/(\d{1,2})/(\d{2,4})', txt(v) or '')
    if not m:
        return None
    d, mo, y = (int(x) for x in m.groups())
    try:
        return dt.date(y + 2000 if y < 100 else y, mo, d)
    except ValueError:
        return None


CODE = re.compile(r'^[A-Z]{1,5}\d*(\.[A-Z0-9]+)*$')


def id_cols(data, first=8):
    """(parent column or None, ID column) among the first columns. ID column = the one holding the most activity codes; parent
    column = the one whose (different) value is most often another row's ID. None = no parent column (old layout): see parent_of"""
    counts = {c: sum(1 for _, cells in data if '.' in (txt(cells.get(c)) or '') and CODE.match(txt(cells.get(c)))) for c in range(1, first + 1)}
    i = max(counts, key=counts.get)
    ids = {txt(cells.get(i)) for _, cells in data} - {None}
    score = {p: sum(1 for _, c in data if txt(c.get(p)) in ids and txt(c.get(p)) != txt(c.get(i))) for p in range(1, first + 1) if p != i}
    p = max(score, key=score.get) if score else None
    return (p if p and score[p] >= max(3, len(data) // 4) else None), i


def parent_of(aid, ids):
    """old layout without a parent column: the longest code prefix that is itself an activity
    shortcut: their codes are not always prefixes (.0121 sits under .0120), so old files hang leaves one level higher; fine for history"""
    parts = aid.split('.')
    for k in range(len(parts) - 1, 0, -1):
        if '.'.join(parts[:k]) in ids:
            return '.'.join(parts[:k])
    return None


def pms_rows(b, sheet, source, max_col=700):
    rows, curve, hr, cols, cv, data = [], [], None, None, {}, []
    g = None
    for r, cells in b.rows(sheet, max_col=max_col):
        if cols is None:
            if any((txt(v) or '').lower() == 'activities' for v in cells.values()):
                hr, g = r, cells
            elif hr and any((txt(v) or '').lower() == 'plan%' for v in cells.values()):
                cols, cv = _cols(g, cells)
            continue
        data.append((r, cells))
    if cols is None:
        return [], []
    pc, ic = id_cols(data)
    ids = {txt(c.get(ic)) for _, c in data}
    for r, cells in data:
        aid = txt(cells.get(ic))
        if not aid or aid.lower() == 'x':
            continue
        parent = txt(cells.get(pc)) if pc else parent_of(aid, ids)
        f = lambda k: cells.get(cols[k]) if k in cols else None
        d = lambda k: from_serial(f(k)) if isinstance(f(k), (int, float)) else None
        rows.append({'Source': source, 'RowNo': r, 'ActivityID': aid[:60], 'ParentID': (parent or '')[:60] or None,
                     'ActivityName': (txt(f('Name')) or '')[:300] or None, 'Tag': (txt(f('Tag')) or '')[:80] or None,
                     'IDCode': (txt(f('IDCode')) or '')[:40] or None, 'UnitCode': (txt(f('Unit')) or '')[:20] or None,
                     'Discipline': (txt(f('Disc')) or '')[:40] or None, 'WorkPackage': (txt(f('WorkPackage')) or '')[:120] or None,
                     'P6ID': (txt(f('P6ID')) or '')[:60] or None, 'LVL': num(f('LVL')), 'UOM': (txt(f('UOM')) or '')[:20] or None,
                     'WF': pct(f('WF')), 'WV': pct(f('WV')), 'PlanStart': d('PStart'), 'PlanFinish': d('PFinish'),
                     'ActualStart': d('AStart'), 'ActualFinish': d('AFinish'),
                     'QtyContract': num(f('Contract')), 'QtyNew': num(f('New')), 'QtyLast': num(f('QtyLast')), 'QtyToday': num(f('QtyToday')),
                     'QtyNow': num(f('QtyNow')), 'PlanLast': pct(f('PlanLast')), 'ActualLast': pct(f('ActLast')), 'PlanToday': pct(f('PlanToday')),
                     'ActualToday': pct(f('ActToday')), 'PlanCum': pct(f('PlanCum')), 'ActualCum': pct(f('ActCum')), 'Var': pct(f('Var'))})
        for c, day in cv.items():
            p = pct(cells.get(c))
            if p is not None:
                curve.append({'Source': source, 'ActivityID': aid[:60], 'CurveDate': day, 'Value': p})
    seen = set()      # an ID on two rows: the first is the one the tree uses
    curve = [x for x in curve if not ((x['ActivityID'], x['CurveDate']) in seen or seen.add((x['ActivityID'], x['CurveDate'])))]
    return rows, curve


def material(b, sheet):
    """blocks whose header row has 'Up to Last' + 'Today': item 2 columns left of 'Up to Last', unit 1 left, section = label above the block"""
    out, blocks, above = [], None, {}
    for r, cells in b.rows(sheet, max_col=80, max_row=400):
        low = {c: (txt(v) or '').lower() for c, v in cells.items()}
        starts = [c for c, v in low.items() if v.startswith('up to last')]
        if blocks is None and starts and any(v == 'today' for v in low.values()):
            blocks = []
            for c in starts:
                sec = next((txt(above.get(k)) for k in range(c - 3, c - 7, -1) if txt(above.get(k)) and not num(above.get(k))), None) or f'Block {c}'
                blocks.append((sec[:100], c))
            continue
        if blocks is None:
            above = cells if cells else above
            continue
        for sec, c in blocks:
            item = txt(cells.get(c - 2))
            if not item or num(cells.get(c - 2)) is not None or item.lower() == 'total':
                continue
            out.append({'Section': sec, 'RowNo': r, 'Item': item[:200], 'UOM': (txt(cells.get(c - 1)) or '')[:20] or None,
                        'QtyLast': num(cells.get(c)), 'QtyToday': num(cells.get(c + 1)), 'QtyNow': num(cells.get(c + 2))})
    return out


def day_facts(b, sheet):
    """'Min: 6  Max: 15', 'Work Shift: Day Shift', 'Site Status: Active', and the man-hour lines (Direct Manpower ... Machinery)"""
    out, head, sub = {}, None, None
    for r, cells in b.rows(sheet, max_col=20, max_row=60):
        cs = sorted(cells)
        for i, c in enumerate(cs):
            lab = (txt(cells[c]) or '').rstrip(': ').strip()
            nxt = cells[cs[i + 1]] if i + 1 < len(cs) else None
            if lab.lower() in ('min', 'max') and num(nxt) is not None:
                out['Temperature ' + lab.lower()] = (num(nxt), None)
            elif lab.lower() in ('work shift', 'site status') and isinstance(nxt, str):
                out[lab.title()] = (None, nxt[:200])
        low = {c: (txt(v) or '').lower() for c, v in cells.items()}
        if 'description' in low.values() and 'unit' in low.values():
            head = cells; continue
        if head and sub is None and 'local' in low.values():
            sub = cells; continue
        name = txt(cells.get(2))
        if head and sub and name and (txt(cells.get(4)) or '').lower().startswith(('man', 'machin')):
            grp = None
            for c in range(5, 12):
                grp = txt(head.get(c)) or grp
                v = num(cells.get(c))
                if v is not None:
                    out[f'{name} / {grp}' + (f' / {txt(sub.get(c))}' if txt(sub.get(c)) else '')] = (v, None)
    return [{'Item': k[:200], 'NumValue': v, 'TextValue': t} for k, (v, t) in out.items()]


def read(b, pms_sheet):
    """all soleh.* rows of one daily report (b = soleh_daily._Book)"""
    out = {'Progress': [], 'PlanCurve': [], 'Material': [], 'DayFact': []}
    for src, sh in (('PMS', pms_sheet), ('EXTRA', b.sheet(lambda s: s.lower() in ('pms extra', 'extra work pms')))):
        if sh:
            rows, curve = pms_rows(b, sh, src)
            out['Progress'] += rows
            out['PlanCurve'] += curve
    for key, fn, test in (('Material', material, lambda s: s.lower() == 'material'),
                          ('DayFact', day_facts, lambda s: s.lower().startswith('general information'))):
        sh = b.sheet(test)
        if sh:
            out[key] = fn(b, sh)
    return out


def save(day, rows, report_no=None, name=None, path=None, pms_sheet=None, log=print):
    db.query(DDL)
    d = db.lit(day)
    newest = db.query(f"SELECT CASE WHEN EXISTS (SELECT 1 FROM soleh.Report WHERE ReportDate > {d}) THEN 0 ELSE 1 END")[-1][0] == '1'
    db.query(f"DELETE soleh.Progress WHERE ReportDate = {d}; DELETE soleh.Material WHERE ReportDate = {d}; DELETE soleh.DayFact WHERE ReportDate = {d};"
             + (" TRUNCATE TABLE soleh.PlanCurve;" if newest and rows['PlanCurve'] else '')
             + f" DELETE soleh.Report WHERE ReportDate = {d};"
             f" INSERT soleh.Report (ReportDate, ReportNo, FileName, FilePath, PMSSheet, Activities) VALUES ({d}, {db.lit(report_no)}, {db.lit(name)}, "
             f"{db.lit(path)}, {db.lit((pms_sheet or '').strip() or None)}, {sum(r['Source'] == 'PMS' for r in rows['Progress'])})")
    tmp = tempfile.mkdtemp(prefix='soleh_', dir=os.environ.get('TMP') or None)
    try:
        for t, rr in rows.items():
            if t == 'PlanCurve' and not newest:
                continue
            if rr:
                p = os.path.join(tmp, t + '.tsv')
                db.write_tsv(p, 'soleh.' + t, [dict(r, ReportDate=day) for r in rr])
                db.bcp_in('soleh.' + t, p)
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)
    log('   soleh tables: ' + ', '.join(f'{k} {len(v)}' for k, v in rows.items() if v and (k != 'PlanCurve' or newest)))
