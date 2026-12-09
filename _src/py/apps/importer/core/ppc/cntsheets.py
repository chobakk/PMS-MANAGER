"""Contractors' daily Excel files -> real tables (2026-11-18).

The contractor library (PPC_Soleh_Docs, doc.Sheet) keeps every sheet as raw rows C1..C40. This module reads the
standard sheets of a contractor daily report and writes them as proper tables in schema `cnt` of the same database:

  cnt.Report     one row per daily file: party, date, report no, manpower / machinery of the day (Cover), weather
  cnt.Progress   every activity row of every PMS sheet (Activity ID, W.V, W.F, quantities, plan / actual dates and %)
  cnt.Manpower   Man Power sheet: direct / indirect, trade, local / non-local day / night / rest (only rows with people)
  cnt.Machinery  Machinery sheet: category, discipline, machine, day / night / idle / repair (only rows with a number)
  cnt.Narrative  Narrative sheet: site activities and areas of concern as text lines

Views: cnt.vDaily (one line per party and day: manpower, machinery, overall %), cnt.vProgressLatest (newest row of each
party + activity), cnt.vManpowerDaily, cnt.vMachineryDaily.

Nothing is read from Z: here - only what the library already holds. build() runs after every contractor import
(docindex) and from the Import tab row 'Contractor tables'.
"""
import os
import re
import shutil
import tempfile
import datetime as dt

from . import db
from . import docindex as DI

VER = 1
SHEET_OK = re.compile(r'pms|progress|man\s*power|manpower|نفرات|نیرو|machin|ماشین|equipment|narrat|cover|^\s*cov', re.I)

SCHEMA = """
IF SCHEMA_ID('cnt') IS NULL EXEC('CREATE SCHEMA cnt');
IF OBJECT_ID('cnt.Report') IS NULL
CREATE TABLE cnt.Report (FileID int NOT NULL PRIMARY KEY, Party nvarchar(100), ReportDate date, ReportNo nvarchar(120),
  Package nvarchar(200), FileName nvarchar(400), DirectToday float, IndirectToday float, ManpowerToday float,
  MachineryToday float, DirectCum float, IndirectCum float, TempMax float, TempMin float, Weather nvarchar(200),
  OverallPlan float, OverallActual float, ProgressRows int, ManpowerRows int, MachineryRows int, NarrativeRows int,
  BuildVer int, Built datetime2(0));
IF OBJECT_ID('cnt.Progress') IS NULL
CREATE TABLE cnt.Progress (FileID int NOT NULL, Sheet nvarchar(120), RowNo int, WBS nvarchar(60), Lvl int, Kind nvarchar(30),
  ActivityID nvarchar(80), TaskName nvarchar(400), UOM nvarchar(30), WV float, WF float, QtyContract float, QtyNew float,
  QtyLast float, QtyToday float, QtyNow float, PlanStart date, PlanFinish date, ActualStart date, ActualFinish date,
  PlanPctLast float, ActPctLast float, PlanPctToday float, ActPctToday float, PlanPctNow float, ActPctNow float);
IF OBJECT_ID('cnt.Manpower') IS NULL
CREATE TABLE cnt.Manpower (FileID int NOT NULL, RowNo int, Kind varchar(10), Grp nvarchar(200), Code nvarchar(40),
  Trade nvarchar(300), LocalDay float, LocalNight float, LocalRest float, NonLocalDay float, NonLocalNight float,
  NonLocalRest float, Total float);
IF OBJECT_ID('cnt.Machinery') IS NULL
CREATE TABLE cnt.Machinery (FileID int NOT NULL, RowNo int, Category nvarchar(100), Discipline nvarchar(100),
  Machine nvarchar(300), DayCnt float, NightCnt float, Idle float, Repair float, Total float);
IF OBJECT_ID('cnt.Narrative') IS NULL
CREATE TABLE cnt.Narrative (FileID int NOT NULL, RowNo int, Section nvarchar(200), Text nvarchar(4000));
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_cntProgress')
CREATE CLUSTERED INDEX IX_cntProgress ON cnt.Progress (FileID, ActivityID);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_cntManpower')
CREATE CLUSTERED INDEX IX_cntManpower ON cnt.Manpower (FileID);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_cntMachinery')
CREATE CLUSTERED INDEX IX_cntMachinery ON cnt.Machinery (FileID);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_cntNarrative')
CREATE CLUSTERED INDEX IX_cntNarrative ON cnt.Narrative (FileID, RowNo);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_cntReport_Day')
CREATE INDEX IX_cntReport_Day ON cnt.Report (Party, ReportDate);
"""

VIEWS = {
    'cnt.vManpowerDaily': """SELECT r.Party, r.ReportDate, r.Package, m.Kind, m.Grp, m.Trade, m.LocalDay, m.LocalNight, m.NonLocalDay,
  m.NonLocalNight, m.LocalRest, m.NonLocalRest, m.Total, r.FileID FROM cnt.Manpower m JOIN cnt.Report r ON r.FileID = m.FileID""",
    'cnt.vMachineryDaily': """SELECT r.Party, r.ReportDate, r.Package, m.Category, m.Discipline, m.Machine, m.DayCnt, m.NightCnt,
  m.Idle, m.Repair, m.Total, r.FileID FROM cnt.Machinery m JOIN cnt.Report r ON r.FileID = m.FileID""",
    'cnt.vDaily': """SELECT r.Party, r.ReportDate, COUNT(*) AS Files, SUM(r.ManpowerToday) AS ManpowerToday,
  SUM(r.DirectToday) AS DirectToday, SUM(r.IndirectToday) AS IndirectToday, SUM(r.MachineryToday) AS MachineryToday,
  MAX(r.OverallActual) AS OverallActual, MAX(r.OverallPlan) AS OverallPlan, SUM(r.ProgressRows) AS ProgressRows
  FROM cnt.Report r WHERE r.ReportDate IS NOT NULL GROUP BY r.Party, r.ReportDate""",
    'cnt.vProgressLatest': """SELECT * FROM (SELECT r.Party, r.ReportDate, r.Package, p.*, ROW_NUMBER() OVER (PARTITION BY r.Party,
  p.ActivityID ORDER BY r.ReportDate DESC, p.FileID DESC) AS rn FROM cnt.Progress p JOIN cnt.Report r ON r.FileID = p.FileID
  WHERE p.ActivityID IS NOT NULL) x WHERE rn = 1""",
}


def ensure(database=DI.CNT_DB):
    db.query(SCHEMA, database=database)
    for name, body in VIEWS.items():
        db.query(f"IF OBJECT_ID('{name}') IS NOT NULL DROP VIEW {name}", database=database)
        db.query("EXEC(N'CREATE VIEW " + name + " AS " + body.replace("'", "''") + "')", database=database)


# ------------------------------------------------------------------ helpers
def num(v):
    if v in (None, '', 'NULL'):
        return None
    s = str(v).strip().replace(',', '').translate(DI.FA_DIGITS)
    pct = s.endswith('%')
    try:
        x = float(s.rstrip('%'))
    except ValueError:
        return None
    return x / 100 if pct else x


def day(v):
    x = num(v)
    if x is not None and 20000 < x < 80000:
        return (dt.date(1899, 12, 30) + dt.timedelta(days=int(x))).isoformat()
    if v and isinstance(v, str):
        d = DI.date_in(v)
        if d:
            return d.isoformat() if hasattr(d, 'isoformat') else str(d)
    return None


def low(v):
    return re.sub(r'\s+', ' ', str(v or '')).strip().lower()


def _ffill(row, upto):
    """merged header cells: carry the label to the right"""
    out, last = {}, ''
    for c in range(1, upto + 1):
        v = low(row.get(c))
        if v:
            last = v
        out[c] = last
    return out


# ------------------------------------------------------------------ PMS sheets
_IDH = re.compile(r'^(sei\s*)?(activity\s*id|activityid|id\s*activity|act\.?\s*id|activity\s*code)$')
_CODE = re.compile(r'^[A-Z]{1,5}[-_.]?\d{2,}[A-Z0-9\-_.]*$', re.I)
_TEXTK = ('WBS', 'Kind', 'ActivityID', 'TaskName', 'UOM')
_DATEK = ('PlanStart', 'PlanFinish', 'ActualStart', 'ActualFinish')
# (key, regex on 'top / sub' label) - first column that matches wins, each column used once
_RULES = [('WBS', r'^wbs( / |$)'), ('Lvl', r'^level( / |$)'), ('Kind', r'^(wbs\s*/\s*activity|master/add)'),
          ('TaskName', r'(^| / )(task name|activity name|description|activity title)( / |$)'),
          ('UOM', r'(^| / )(uom|unit of measure)( / |$)'), ('WV', r'(^| / )w\.?\s*v\.?( / |$)'), ('WF', r'(^| / )w\.?\s*f\.?( / |$)'),
          ('QtyContract', r'(estimate|quantity).* / contract|^estimate( / |$)|contractual esti'), ('QtyNew', r'estimate.* / new'),
          ('QtyLast', r'quantity.* / up to last|up to last qty|qty last period'),
          ('QtyToday', r'quantity.* / today|today qty|qty this period'),
          ('QtyNow', r'quantity.* / up to now|up to now qty|cumulative qty'),
          ('PlanStart', r'/ plan start|^plan start'), ('PlanFinish', r'/ plan finish|^plan finish'),
          ('ActualStart', r'/ actual start|^actual start'), ('ActualFinish', r'/ actual finish|^actual finish'),
          ('PlanPctLast', r'^up to last / plan'), ('ActPctLast', r'^up to last / actual'),
          ('PlanPctToday', r'^today / plan'), ('ActPctToday', r'^today / actual'),
          ('PlanPctNow', r'^up to now / plan|cumulative plan'), ('ActPctNow', r'^up to now / actual|cumulative (actual|progress)|actual progress')]


def progress(rows):
    """[(row, {col: text})] of one sheet -> list of dicts (empty if the sheet is not a PMS sheet)"""
    hi = None
    for i, (rn, c) in enumerate(rows[:25]):
        if any(_IDH.match(low(v)) for v in c.values()):
            hi = i
            break
    if hi is None:
        return []
    top = rows[hi][1]
    sub = rows[hi + 1][1] if hi + 1 < len(rows) else {}
    words = ' '.join(low(v) for v in sub.values())
    two = bool(re.search(r'task name|uom|w\.v|contract|plan|actual|today|up to', words))
    if not two:
        sub = {}
    width = max(list(top) + list(sub) + [1])
    ft = _ffill(top, width)
    labs = {}
    for c in range(1, width + 1):
        t, s = low(top.get(c)), low(sub.get(c))
        if not t and s:
            t = ft[c]
        labs[c] = f'{t} / {s}' if t and s else (t or s)
    col, used = {}, set()
    for key, rx in _RULES:
        for c in range(1, width + 1):
            if c not in used and labs[c] and re.search(rx, labs[c]):
                col[key] = c
                used.add(c)
                break
    data = rows[hi + (2 if two else 1):]
    ids = [c for c in range(1, width + 1) if _IDH.match(low(top.get(c))) or _IDH.match(low(sub.get(c)))]
    if not ids:
        return []
    sample = data[:400]
    col['ActivityID'] = max(ids, key=lambda c: (sum(1 for rn, r in sample if re.match(r'^A\d{3,}$', (r.get(c) or '').strip())),
                                                sum(1 for rn, r in sample if _CODE.match((r.get(c) or '').strip())), -c))
    if not ({'ActPctNow', 'QtyNow', 'QtyToday', 'WV', 'WF'} & set(col)):
        return []
    out = []
    for rn, c in data:
        aid = (c.get(col['ActivityID']) or '').strip()
        if not aid or aid == '.' or len(aid) > 80:
            continue
        r = {'RowNo': rn}
        for k, ci in col.items():
            v = c.get(ci)
            if k in _TEXTK:
                r[k] = (v or '').strip()[:400 if k == 'TaskName' else 80 if k == 'ActivityID' else 60 if k == 'WBS' else 30] or None
            elif k in _DATEK:
                r[k] = day(v)
            elif k == 'Lvl':
                x = num(v)
                r[k] = int(x) if x is not None and abs(x) < 100 else None
            else:
                r[k] = num(v)
        if r.get('WBS') in ('True', 'False', 'TRUE', 'FALSE'):
            r['WBS'] = None
        out.append(r)
    return out


# ------------------------------------------------------------------ Man Power
_DIR = re.compile(r'^(direct|مستقیم)', re.I)
_IND = re.compile(r'^(indirect|in-direct|غیر\s*مستقیم)', re.I)


def manpower(rows):
    hi = None
    for i, (rn, c) in enumerate(rows[:15]):
        if sum(1 for v in c.values() if low(v) in ('day', 'روز')) >= 2:
            hi = i
            break
    if hi is None:
        return []
    hdr = rows[hi][1]
    up = [r[1] for r in rows[max(0, hi - 3):hi]]
    width = max([max(r) for r in up if r] + [max(hdr)])
    starts = []
    for r in up:
        for c, v in r.items():
            t = low(v)
            if _IND.match(t):
                starts.append((c, 'Indirect'))
            elif _DIR.match(t):
                starts.append((c, 'Direct'))
    if not starts:
        starts = [(1, 'Direct')]
    starts = sorted(set(starts))
    loc = {}
    for r in up:
        f = _ffill(r, width)
        for c in range(1, width + 1):
            if 'non' in f[c] or 'غیر بومی' in f[c]:
                loc[c] = 'NonLocal'
            elif 'local' in f[c] or 'بومی' in f[c]:
                loc.setdefault(c, 'Local')
    blocks = []
    for j, (b, kind) in enumerate(starts):
        end = starts[j + 1][0] - 1 if j + 1 < len(starts) else width
        cols = {}
        for c in range(b, end + 1):
            h = low(hdr.get(c))
            sh = {'day': 'Day', 'روز': 'Day', 'night': 'Night', 'شب': 'Night', 'rest': 'Rest', 'off': 'Rest', 'مرخصی': 'Rest'}.get(h)
            if sh:
                k = loc.get(c, 'Local') + sh
                if k not in cols:
                    cols[k] = c
        if cols:
            blocks.append((b, kind, cols))
    out = []
    for b, kind, cols in blocks:
        grp = None
        for rn, c in rows[hi + 1:]:
            code, title = (c.get(b) or '').strip(), (c.get(b + 1) or '').strip()
            vals = {k: num(c.get(ci)) for k, ci in cols.items()}
            if code and not title and not any(v for v in vals.values()):
                if not re.search(r'total|جمع', code, re.I):
                    grp = code[:200]
                continue
            if not (code or title) or re.search(r'total|جمع', code + title, re.I):
                continue
            if not any(v for v in vals.values() if v):
                continue
            r = {'RowNo': rn, 'Kind': kind, 'Grp': grp, 'Code': code[:40] or None, 'Trade': (title or code)[:300]}
            r.update(vals)
            r['Total'] = sum(v for k, v in vals.items() if v and not k.endswith('Rest'))
            out.append(r)
    return out


# ------------------------------------------------------------------ Machinery
def machinery(rows):
    hi = None
    for i, (rn, c) in enumerate(rows[:20]):
        if any('description' in low(v) or 'machinery' == low(v) or 'نام ماشین' in low(v) for v in c.values()) and \
                any(low(v) in ('day', 'روز') for v in c.values()):
            hi = i
            break
    if hi is None:
        return []
    hdr = rows[hi][1]
    descs = sorted(c for c, v in hdr.items() if 'description' in low(v) or low(v) == 'machinery' or 'نام ماشین' in low(v))
    out = []
    for j, d in enumerate(descs):
        nxt = descs[j + 1] if j + 1 < len(descs) else 999
        prev = descs[j - 1] if j else 0
        cat = next((c for c in range(d - 1, prev, -1) if low(hdr.get(c)).startswith(('catg', 'categ', 'type'))), None)
        dis = next((c for c in range(d - 1, prev, -1) if low(hdr.get(c)).startswith(('disc', 'discipline'))), None)
        nums = {}
        for c in range(d + 1, min(nxt, d + 8)):
            h = low(hdr.get(c))
            k = {'day': 'DayCnt', 'روز': 'DayCnt', 'night': 'NightCnt', 'شب': 'NightCnt', 'idle': 'Idle', 'repair': 'Repair'}.get(h)
            if k:
                nums.setdefault(k, c)
        if not nums:
            continue
        cv = dv = None
        for rn, c in rows[hi + 1:]:
            cv = (c.get(cat) or '').strip() or cv if cat else None
            dv = (c.get(dis) or '').strip() or dv if dis else None
            name = (c.get(d) or '').strip()
            if not name or re.search(r'total|جمع', name, re.I):
                continue
            vals = {k: num(c.get(ci)) for k, ci in nums.items()}
            if not any(v for v in vals.values()):
                continue
            r = {'RowNo': rn, 'Category': (cv or '')[:100] or None, 'Discipline': (dv or '')[:100] or None, 'Machine': name[:300]}
            r.update(vals)
            r['Total'] = (vals.get('DayCnt') or 0) + (vals.get('NightCnt') or 0) + (vals.get('Idle') or 0) + (vals.get('Repair') or 0)
            out.append(r)
    return out


# ------------------------------------------------------------------ Narrative + Cover
_SEC = re.compile(r'activit|concern|problem|remark|hse|safety|plan for|tomorrow|issue|weather|فعالیت|مشکلات|برنامه', re.I)


def narrative(rows):
    out, sec = [], None
    for rn, c in rows:
        texts = [str(v).strip() for v in c.values() if v and not re.fullmatch(r'[\d.\-:/ %]+', str(v).strip())]
        if not texts:
            continue
        t = max(texts, key=len)
        if re.search(r'abadan refinery|report no|consortium', t, re.I):
            continue
        if len(t) < 70 and _SEC.search(t) and len(texts) == 1:
            sec = t[:200]
            continue
        if sec and len(t) >= 8:
            out.append({'RowNo': rn, 'Section': sec, 'Text': t[:4000]})
    return out


def cover(rows, info):
    """report no, date, temperatures and the manpower / machinery lines of the Cover sheet into info"""
    today_col = cum_col = None
    for rn, c in rows:
        items = sorted(c.items())
        for i, (k, v) in enumerate(items):
            t = low(v)
            nxt = next((x for kk, x in items[i + 1:] if x not in (None, '')), None)
            if t.startswith('report no') and nxt and not info.get('ReportNo'):
                info['ReportNo'] = str(nxt)[:120]
            elif t.startswith('date') and nxt and not info.get('ReportDate'):
                info['ReportDate'] = day(nxt)
            elif t.startswith('max') and info.get('TempMax') is None:
                info['TempMax'] = num(nxt)
            elif t.startswith('min') and info.get('TempMin') is None:
                info['TempMin'] = num(nxt)
            elif 'weather' in t and not info.get('Weather'):
                info['Weather'] = (v.split(':', 1)[1] if ':' in v else (nxt or ''))[:200].strip() or None
        hits = [k for k, v in c.items() if low(v) == 'today']
        if hits and today_col is None:
            today_col = hits[-1]
            cum_col = next((k for k, v in sorted(c.items()) if k > today_col and ('plural' in low(v) or 'cum' in low(v) or 'to now' in low(v))), None)
        lab = ' '.join(low(v) for k, v in c.items() if k < 5)
        if today_col:
            key = ('Indirect' if 'indirect' in lab else 'Direct' if 'direct manpower' in lab or lab.strip() == 'direct' else
                   'Machinery' if 'machin' in lab else 'Manpower' if lab.strip().startswith('total') else None)
            if key:
                tv = num(c.get(today_col))
                info.setdefault(f'{key}Today', tv)
                if cum_col and key in ('Direct', 'Indirect'):
                    info.setdefault(f'{key}Cum', num(c.get(cum_col)))


# ------------------------------------------------------------------ one file
def parse_file(sheets):
    """{sheet: [(row, {col: text})]} -> (info, progress, manpower, machinery, narrative)"""
    info, P, M, Q, N = {}, [], [], [], []
    for name, rows in sheets.items():
        n = low(name)
        try:
            if re.search(r'man\s*power|manpower|نفرات|نیرو', n):
                if not M or re.search(r'man\s*power|manpower', n):
                    got = manpower(rows)
                    if got and re.search(r'man\s*power|manpower', n):
                        M = got
                    elif not M:
                        M = got
            elif re.search(r'machin|ماشین|equipment', n):
                Q += machinery(rows)
            elif 'narrat' in n:
                N += narrative(rows)
                for rn, c in rows[:10]:
                    for v in c.values():
                        if 'weather' in low(v) and ':' in str(v):
                            info.setdefault('Weather', str(v).split(':', 1)[1].strip()[:200])
            elif 'cover' in n or n.startswith('cov'):
                cover(rows, info)
            else:
                rows_p = progress(rows)
                for r in rows_p:
                    r['Sheet'] = name[:120]
                P += rows_p
        except Exception as e:                         # one odd sheet must not stop the file
            info.setdefault('err', f'{name}: {type(e).__name__}: {e}'[:200])
    if P:
        top = min((r for r in P if r.get('Lvl') is not None), key=lambda r: r['Lvl'], default=P[0])
        info['OverallPlan'] = top.get('PlanPctNow')
        info['OverallActual'] = top.get('ActPctNow')
    if info.get('ManpowerToday') is None and (info.get('DirectToday') is not None or info.get('IndirectToday') is not None):
        info['ManpowerToday'] = (info.get('DirectToday') or 0) + (info.get('IndirectToday') or 0)
    if info.get('ManpowerToday') is None and M:
        info['ManpowerToday'] = sum(r['Total'] or 0 for r in M)
    if info.get('MachineryToday') is None and Q:
        info['MachineryToday'] = sum((r.get('DayCnt') or 0) + (r.get('NightCnt') or 0) for r in Q)
    return info, P, M, Q, N


def _sheets(fids, database):
    """{FileID: {sheet: rows}} for the useful sheets of these files (content of identical copies is shared)"""
    ids = ','.join(str(int(x)) for x in fids)
    own = {int(a): int(b) for a, b in db.query(f"SELECT FileID, ISNULL(ContentOf, FileID) FROM doc.Files WHERE FileID IN ({ids})", database=database)}
    src = ','.join(str(x) for x in set(own.values()))
    names = db.query(f"SELECT DISTINCT FileID, Sheet FROM doc.Sheet WHERE FileID IN ({src})", database=database)
    want = [(int(f), s) for f, s in names if SHEET_OK.search(s or '')]
    if not want:
        return {f: {} for f in fids}
    cols = ', '.join(f'C{i}' for i in range(1, DI.NCOL + 1))
    by = {}
    for i in range(0, len(want), 200):
        part = want[i:i + 200]
        cond = ' OR '.join(f"(FileID = {f} AND Sheet = {db.lit(s)})" for f, s in part)
        for x in db.query(f"SELECT FileID, Sheet, RowNo, {cols} FROM doc.Sheet WHERE {cond} ORDER BY FileID, Sheet, RowNo", database=database):
            by.setdefault(int(x[0]), {}).setdefault(x[1], []).append(
                (int(x[2]), {k: x[k + 2] for k in range(1, DI.NCOL + 1) if x[k + 2] not in (None, '', 'NULL')}))
    return {f: by.get(own.get(f, f), {}) for f in fids}


def todo(database=DI.CNT_DB, file_ids=None, again=False, dry=False):
    if not dry:
        ensure(database)
    elif not db.query("SELECT OBJECT_ID('cnt.Report')", database=database)[0][0] not in (None, '', 'NULL'):
        again = True                     # a check-only run before the tables exist: nothing is built yet
    cond = f" AND f.FileID IN ({','.join(str(int(x)) for x in file_ids)})" if file_ids else ''
    old = '' if again else " AND NOT EXISTS (SELECT 1 FROM cnt.Report r WHERE r.FileID = f.FileID AND r.BuildVer >= {v} AND r.Built >= f.Indexed)".format(v=VER)
    return db.query("SELECT f.FileID, f.Party, CONVERT(varchar(10), f.DocDate, 23), f.Name, f.Unit FROM doc.Files f "
                    "WHERE f.Missing = 0 AND f.Ext IN ('.xlsx', '.xlsm', '.xlsb') AND f.ContentRows > 0 "
                    "AND f.Category LIKE 'Contractor%'" + cond + old + " ORDER BY f.DocDate", database=database)


def build(database=DI.CNT_DB, file_ids=None, again=False, log=DI._log, stop=lambda: False, dry=False, limit=None):
    """contractor daily Excels already in the library -> cnt.* tables. Returns counts."""
    files = todo(database, file_ids, again, dry)
    if limit:
        files = files[:limit]
    log(f'Contractor tables: {len(files)} daily Excel file(s) to read from the library ({database})')
    tot = {'files': 0, 'progress': 0, 'manpower': 0, 'machinery': 0, 'narrative': 0, 'empty': 0}
    if not files:
        return tot
    tmp = tempfile.mkdtemp(prefix='cnt_', dir=DI.TMP_ROOT if os.path.isdir(DI.TMP_ROOT) else None)
    try:
        for i in range(0, len(files), 40):
            if stop():
                log('  stopped - the rest goes next time')
                break
            part = files[i:i + 40]
            sheets = _sheets([int(f[0]) for f in part], database)
            buf = {'cnt.Report': [], 'cnt.Progress': [], 'cnt.Manpower': [], 'cnt.Machinery': [], 'cnt.Narrative': []}
            now = dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
            for fid, party, ddate, name, unit in part:
                fid = int(fid)
                info, P, M, Q, N = parse_file(sheets.get(fid, {}))
                for t, rows in (('cnt.Progress', P), ('cnt.Manpower', M), ('cnt.Machinery', Q), ('cnt.Narrative', N)):
                    for r in rows:
                        r['FileID'] = fid
                    buf[t] += rows
                rd = info.get('ReportDate')
                if not rd or (ddate and abs((dt.date.fromisoformat(rd) - dt.date.fromisoformat(ddate)).days) > 40):
                    rd = ddate                                 # a stale date inside the file: the file's own date wins
                buf['cnt.Report'].append(dict(info, FileID=fid, Party=party, ReportDate=rd, Package=unit, FileName=name[:400],
                                              ProgressRows=len(P), ManpowerRows=len(M), MachineryRows=len(Q), NarrativeRows=len(N),
                                              BuildVer=VER, Built=now))
                tot['files'] += 1
                tot['progress'] += len(P)
                tot['manpower'] += len(M)
                tot['machinery'] += len(Q)
                tot['narrative'] += len(N)
                tot['empty'] += not (P or M or Q or N)
            if dry:
                continue
            ids = ','.join(str(int(f[0])) for f in part)
            db.query(f"DELETE cnt.Progress WHERE FileID IN ({ids}); DELETE cnt.Manpower WHERE FileID IN ({ids}); "
                     f"DELETE cnt.Machinery WHERE FileID IN ({ids}); DELETE cnt.Narrative WHERE FileID IN ({ids}); "
                     f"DELETE cnt.Report WHERE FileID IN ({ids})", database=database)
            for t, rows in buf.items():
                if rows:
                    p = os.path.join(tmp, t.replace('.', '_') + '.tsv')
                    db.write_tsv(p, t, rows, database=database)
                    db.bcp_in(t, p, database=database)
            log(f"  {min(i + 40, len(files))}/{len(files)} files  ->  {tot['progress']:,} activity rows, {tot['manpower']:,} manpower, "
                f"{tot['machinery']:,} machinery, {tot['narrative']:,} narrative lines")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    log(f"  done: {tot}")
    return tot
