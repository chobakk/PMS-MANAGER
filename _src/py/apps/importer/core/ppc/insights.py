"""Data behind the ✨ Insights tab, the search, the dossiers, reports and letters (2026-11-18).

Every function returns plain Python (lists / dicts); the screens are in extras.py. Each db.query costs ~2 s of start-up,
so the functions ask in as few round trips as possible.
"""
import datetime as dt
import os
import re

from . import db
from . import docindex as DI

MAIN, CNT = DI.MAIN_DB, DI.CNT_DB


def f(v):
    try:
        return None if v in (None, '', 'NULL') else float(v)
    except (TypeError, ValueError):
        return None


def s(v):
    return '' if v in (None, 'NULL') else str(v)


def n(v):
    x = f(v)
    return int(x) if x is not None else 0


def has(obj, database=MAIN):
    return db.query(f"SELECT OBJECT_ID('{obj}')", database=database)[0][0] not in (None, '', 'NULL')


# ------------------------------------------------------------------ cache (the rpt views take minutes; Insights reads these copies)
CACHE = [
    ('cache.Curve', "SELECT d.DataDate AS [Date], CAST(s.ProjectPlanCum AS float) AS BaselinePlan, CAST(s.ProjectActualCum AS float) AS Actual, "
                    "CAST(ISNULL(s.DirectToday, 0) + ISNULL(s.IndirectToday, 0) AS float) AS Manpower FROM fact.SiteDaily s "
                    "JOIN dim.Snapshot d ON d.SnapshotID = s.SnapshotID WHERE d.SourceType = 'DailyPMS' AND s.ProjectActualCum IS NOT NULL"),
    ('cache.Manpower', "SELECT [Date], Contractor, SUM(Headcount) AS Headcount FROM rpt.ManpowerDaily WHERE [Date] > DATEADD(day, -400, GETDATE()) "
                       "GROUP BY [Date], Contractor"),
    ('cache.Delay', "SELECT TOP 500 * FROM rpt.DelayDrivers ORDER BY DelayRank"),
    ('cache.SPI', "SELECT * FROM rpt.ContractorWeeklySPI"),
    ('cache.Status', "SELECT * FROM rpt.ProjectStatus"),
    ('cache.Disc', "SELECT * FROM rpt.DisciplineStatus"),
    ('cache.Missing', "SELECT * FROM rpt.MissingDays"),
]


def refresh_cache(log=print, database=None):
    """copy the slow rpt views into cache.* tables (one round trip; a view that fails keeps its old copy)"""
    sql = "IF SCHEMA_ID('cache') IS NULL EXEC('CREATE SCHEMA cache');\n"
    for t, q in CACHE:
        tmp = t + '_new'
        sql += (f"BEGIN TRY IF OBJECT_ID('{tmp}') IS NOT NULL DROP TABLE {tmp}; SELECT * INTO {tmp} FROM ({q}) x; "
                f"IF OBJECT_ID('{t}') IS NOT NULL DROP TABLE {t}; EXEC sp_rename '{tmp}', '{t.split('.')[1]}'; END TRY "
                f"BEGIN CATCH PRINT ERROR_MESSAGE(); END CATCH;\n")
    sql += "IF OBJECT_ID('cache.Info') IS NOT NULL DROP TABLE cache.Info; SELECT SYSDATETIME() AS Refreshed INTO cache.Info;\n"
    sql += "SELECT t.name, SUM(p.rows) FROM sys.tables t JOIN sys.partitions p ON p.object_id = t.object_id AND p.index_id IN (0, 1) WHERE SCHEMA_NAME(t.schema_id) = 'cache' GROUP BY t.name"
    r = db.query(sql, database=database or MAIN)
    log('numbers for Insights refreshed: ' + ', '.join(f'{a} {b}' for a, b in r if len([a, b]) == 2))
    return r


def cache_ready():
    try:
        return has('cache.Info') and has('cache.Curve')
    except Exception:
        return False


# ------------------------------------------------------------------ 1-2 today + alerts
def brief():
    """one dict with everything the Today page shows"""
    r = db.query(f"""SELECT
 (SELECT CONVERT(varchar(10), MAX(DataDate), 23) FROM dim.Snapshot WHERE SourceType = 'DailyPMS'),
 (SELECT TOP 1 CAST(Actual AS varchar(30)) + '|' + CAST(BaselinePlan AS varchar(30)) + '|' + CONVERT(varchar(10), [Date], 23)
    FROM cache.Curve WHERE Actual IS NOT NULL ORDER BY [Date] DESC),
 (SELECT CAST(Actual AS varchar(30)) FROM (SELECT Actual, ROW_NUMBER() OVER (ORDER BY [Date] DESC) n FROM cache.Curve WHERE Actual IS NOT NULL) x WHERE n = 8),
 (SELECT CAST(SUM(Headcount) AS varchar(30)) FROM cache.Manpower WHERE [Date] = (SELECT MAX([Date]) FROM cache.Manpower)),
 (SELECT CAST(AVG(t) AS varchar(30)) FROM (SELECT SUM(Headcount) t FROM cache.Manpower WHERE [Date] > DATEADD(day, -8, (SELECT MAX([Date]) FROM cache.Manpower))
    AND [Date] < (SELECT MAX([Date]) FROM cache.Manpower) GROUP BY [Date]) x),
 (SELECT STRING_AGG(CONVERT(nvarchar(max), x.ActivityID + '~' + ISNULL(x.ActivityName, '') + '~' + ISNULL(x.UnitCode, '') + '~' + CAST(x.WeightedVariance AS varchar(30))), '|')
    FROM (SELECT TOP 6 ActivityID, ActivityName, UnitCode, WeightedVariance FROM cache.Delay ORDER BY DelayRank) x),
 (SELECT STRING_AGG(CONVERT(nvarchar(max), Contractor + '~' + Package + '~' + CAST(SPI AS varchar(30)) + '~' + ISNULL(CAST(p AS varchar(30)), '')), '|')
    FROM (SELECT Contractor, Package, SPI, LEAD(SPI) OVER (PARTITION BY Contractor, Package ORDER BY WeekEndDate DESC) p,
          ROW_NUMBER() OVER (PARTITION BY Contractor, Package ORDER BY WeekEndDate DESC) n FROM cache.SPI) x WHERE n = 1),
 (SELECT COUNT(*) FROM cache.Missing WHERE [Date] > DATEADD(day, -30, GETDATE())),
 (SELECT CASE WHEN OBJECT_ID('doc.MomAction') IS NULL THEN NULL ELSE 1 END),
 (SELECT STRING_AGG(CONVERT(nvarchar(max), Party + '=' + d), '|') FROM (SELECT Party, CONVERT(varchar(10), MAX(DocDate), 23) d
    FROM [{CNT}].doc.Files WHERE Missing = 0 AND Category = 'ContractorDaily' AND Party IS NOT NULL AND DocDate <= GETDATE() GROUP BY Party) x)
""")[0]
    out = {'day': s(r[0]), 'missing_days': n(r[7])}
    if s(r[1]):
        a, p, d = s(r[1]).split('|')
        out.update(actual=f(a), plan=f(p), curve_day=d)
    out['actual_week_ago'] = f(r[2])
    out['mp'], out['mp_avg'] = f(r[3]), f(r[4])
    out['delays'] = [x.split('~') for x in s(r[5]).split('|') if x]
    out['spi'] = [x.split('~') for x in s(r[6]).split('|') if x]
    out['cnt_last'] = [tuple(x.split('=', 1)) for x in s(r[9]).split('|') if '=' in x]
    out['actions'] = mom_counts() if r[8] not in (None, '', 'NULL') else None
    out['alerts'] = alerts(out)
    return out


def mom_counts():
    r = db.query("""SELECT SUM(CASE WHEN st = 'open' THEN 1 ELSE 0 END), SUM(CASE WHEN st = 'open' AND DueDate < CAST(GETDATE() AS date) THEN 1 ELSE 0 END)
FROM (SELECT ISNULL(s.Status, CASE WHEN m.Kind = 'info' THEN 'info' ELSE 'open' END) st, m.DueDate FROM doc.MomAction m
LEFT JOIN doc.ActionStatus s ON s.FileID = m.FileID AND s.TableNo = m.TableNo AND s.RowNo = m.RowNo) x""")[0]
    return n(r[0]), n(r[1])


def alerts(b):
    """[(level, text)] level = red / amber / green"""
    A = []
    today = dt.date.today()
    if b.get('day'):
        age = (today - dt.date.fromisoformat(b['day'])).days
        if age > 2:
            A.append(('red' if age > 5 else 'amber', f'Daily PMS: newest day is {b["day"]} ({age} days ago) - load the new daily files'))
    if b.get('actual') is not None and b.get('actual_week_ago') is not None:
        wk = b['actual'] - b['actual_week_ago']
        if wk <= 0.00001:
            A.append(('red', 'Project actual did not move in the last 7 reports'))
    if b.get('actual') is not None and b.get('plan'):
        gap = b['actual'] - b['plan']
        A.append(('green' if gap >= 0 else 'amber' if gap > -0.02 else 'red',
                  f'Project actual {b["actual"]:.2%} vs plan {b["plan"]:.2%} ({gap:+.2%})'))
    if b.get('mp') and b.get('mp_avg') and b['mp'] < 0.8 * b['mp_avg']:
        A.append(('amber', f'Manpower dropped: {b["mp"]:,.0f} on the last day vs {b["mp_avg"]:,.0f} average of the week before'))
    for c, pkg, spi, prev in b.get('spi', []):
        x, p = f(spi), f(prev)
        if x is not None and x < 0.85:
            A.append(('red' if x < 0.7 else 'amber', f'{c} ({pkg}): weekly SPI {x:.2f}' + (f' (was {p:.2f})' if p is not None else '')))
        elif x is not None and p is not None and x < p - 0.1:
            A.append(('amber', f'{c} ({pkg}): SPI fell from {p:.2f} to {x:.2f}'))
    for party, d in b.get('cnt_last', []):
        age = (today - dt.date.fromisoformat(d)).days
        if 3 < age <= 60:          # older = that contractor stopped sending long ago (finished work)
            A.append(('amber', f"{party}: no daily report in our library for {age} days (last {d})"))
    if b.get('missing_days'):
        A.append(('amber', f'{b["missing_days"]} day(s) of the last 30 have no daily PMS in the database'))
    if b.get('actions'):
        o, late = b['actions']
        if late:
            A.append(('red' if late > 20 else 'amber', f'{late} MOM action item(s) are past their due date ({o} open)'))
    if not A:
        A.append(('green', 'Nothing needs attention'))
    order = {'red': 0, 'amber': 1, 'green': 2}
    return sorted(A, key=lambda a: order[a[0]])


# ------------------------------------------------------------------ 7 all contractors vs our PMS
def compare_all(day):
    from . import features as F
    parties = [r[0] for r in db.query(f"SELECT DISTINCT Party FROM doc.Files WHERE Missing = 0 AND Party IS NOT NULL AND DocDate = '{day.isoformat()}' "
                                      "AND Ext IN ('.xlsx', '.xlsm', '.xlsb') AND Category = 'ContractorDaily'", database=CNT)]
    out = []
    for p in parties:
        try:
            rows, info = F.compare_contractor(p, day, only_problems=False)
        except Exception as e:
            out.append((p, 0, 0, 0, 0, f'{type(e).__name__}: {e}'[:200], []))
            continue
        same = sum(1 for x in rows if x[0] == 'same')
        diff = [x for x in rows if x[0] == 'differs']
        only = sum(1 for x in rows if x[0].startswith('only'))
        out.append((p, len(rows), same, len(diff), only, info, diff))
    return out


# ------------------------------------------------------------------ 8 forecast
def forecast():
    rows = [(dt.date.fromisoformat(r[0]), f(r[1]), f(r[2])) for r in db.query(
        "SELECT CONVERT(varchar(10), [Date], 23), BaselinePlan, Actual FROM cache.Curve ORDER BY [Date]") if len(r) == 3]
    act = [(d, a) for d, p, a in rows if a is not None]
    if len(act) < 10:
        return None
    last_d, last_a = act[-1]
    plan_now = next((p for d, p, a in rows if d == last_d), None)
    plan_end = next((d for d, p, a in rows if p is not None and p >= 0.999), None)
    if plan_end is None:
        x = db.query("SELECT CONVERT(varchar(10), MAX(PlanFinish), 23) FROM dim.Activity")[0][0]
        plan_end = dt.date.fromisoformat(x) if x not in (None, '', 'NULL') else rows[-1][0]
    out = {'day': last_d, 'actual': last_a, 'plan': plan_now, 'plan_finish': plan_end, 'rates': {}}
    for n in (30, 90, 180):
        old = [x for x in act if x[0] <= last_d - dt.timedelta(days=n)]
        if not old:
            continue
        d0, a0 = old[-1]
        rate = (last_a - a0) / max((last_d - d0).days, 1)
        fin = last_d + dt.timedelta(days=int((1 - last_a) / rate)) if rate > 0 else None
        out['rates'][n] = (rate, fin)
    pts = [(d, p) for d, p, a in rows if p is not None]
    need = (1 - last_a) / max((plan_end - last_d).days, 1)
    out['needed_rate'] = need
    out['curve'] = rows
    return out


# ------------------------------------------------------------------ 9 remain / hold week to week
def week_changes(table, key_cols, value_col=None):
    """compare the two newest weeks of an imp table: added / gone / changed rows (by key columns)"""
    if not has(f'imp.{table}'):
        return None
    wk = [r[0] for r in db.query(f"SELECT DISTINCT TOP 2 CONVERT(varchar(10), _FileDate, 23) FROM imp.[{table}] WHERE _FileDate IS NOT NULL ORDER BY 1 DESC")]
    if len(wk) < 2:
        return {'weeks': wk, 'added': [], 'gone': [], 'changed': []}
    key = " + '|' + ".join(f"ISNULL(CAST([{c}] AS nvarchar(200)), '')" for c in key_cols)
    val = f"[{value_col}]" if value_col else 'NULL'
    rows = db.query(f"SELECT CONVERT(varchar(10), _FileDate, 23), {key}, CAST({val} AS varchar(40)) FROM imp.[{table}] "
                    f"WHERE _FileDate IN ('{wk[0]}', '{wk[1]}')")
    new = {r[1]: f(r[2]) for r in rows if r[0] == wk[0]}
    old = {r[1]: f(r[2]) for r in rows if r[0] == wk[1]}
    changed = [(k, old[k], new[k]) for k in new if k in old and value_col and (old[k] or 0) != (new[k] or 0)]
    return {'weeks': wk, 'added': sorted(set(new) - set(old)), 'gone': sorted(set(old) - set(new)), 'changed': changed,
            'n_new': len(new), 'n_old': len(old)}


def remain_hold():
    return {'Remain activities': week_changes('SixM_Remain_Analysis__Remain_Activities', ['Activity_ID', 'Tag', 'Activities'], 'Remain_W_F%'),
            'Holds': week_changes('SixM_Phase_Hold_WBS', ['Unit', 'Tag', 'Activities', 'Sub_Status'])}


# ------------------------------------------------------------------ 10 productivity
def productivity(weeks=16):
    """per week: project progress gained, man-days, progress per 1,000 man-days; per contractor: SPI actual gained / man-days"""
    r = db.query(f"""
;WITH a AS (SELECT DATEADD(day, 6 - (DATEDIFF(day, '2000-01-01', [Date]) % 7), [Date]) wk, MAX(Actual) act FROM cache.Curve
  WHERE Actual IS NOT NULL GROUP BY DATEADD(day, 6 - (DATEDIFF(day, '2000-01-01', [Date]) % 7), [Date])),
 m AS (SELECT DATEADD(day, 6 - (DATEDIFF(day, '2000-01-01', [Date]) % 7), [Date]) wk, SUM(Headcount) md FROM cache.Manpower
  GROUP BY DATEADD(day, 6 - (DATEDIFF(day, '2000-01-01', [Date]) % 7), [Date]))
SELECT TOP {int(weeks)} CONVERT(varchar(10), a.wk, 23), a.act - LAG(a.act) OVER (ORDER BY a.wk), m.md FROM a LEFT JOIN m ON m.wk = a.wk ORDER BY a.wk DESC""")
    proj = []
    for x in r:
        g, md = f(x[1]), f(x[2])
        proj.append((x[0], g, md, (g / md * 1000) if g is not None and md else None))
    c = db.query("""
;WITH s AS (SELECT Contractor, WeekEndDate, ActualValue - LAG(ActualValue) OVER (PARTITION BY Contractor, Package ORDER BY WeekEndDate) g,
  ROW_NUMBER() OVER (PARTITION BY Contractor, Package ORDER BY WeekEndDate DESC) n FROM cache.SPI),
 m AS (SELECT Contractor, SUM(Headcount) md FROM cache.Manpower WHERE [Date] > DATEADD(day, -28, (SELECT MAX([Date]) FROM cache.Manpower)) GROUP BY Contractor)
SELECT s.Contractor, SUM(s.g), MAX(m.md) FROM s LEFT JOIN m ON m.Contractor = s.Contractor WHERE s.n <= 4 GROUP BY s.Contractor ORDER BY 1""")
    con = []
    for x in c:
        g, md = f(x[1]), f(x[2])
        con.append((x[0], g, md, (g / md * 1000) if g is not None and md else None))
    return list(reversed(proj)), con


# ------------------------------------------------------------------ 11 6 month plan tracking
def sixm_tracking(limit=400):
    if not has('link.SixM_Plan__Plan_Analyze'):
        return None, []
    wk = db.query("SELECT CONVERT(varchar(10), MAX(_FileDate), 23) FROM imp.SixM_Plan__Plan_Analyze")[0][0]
    rows = db.query(f"""SELECT DISTINCT TOP {int(limit)} p.Activity_ID, ISNULL(a.ActivityName, p.Activities), a.UnitCode, a.Discipline, p.Tag,
  CAST(s.PlanCum AS varchar(30)), CAST(s.ActualCum AS varchar(30)), CAST(s.SPI AS varchar(30)), CONVERT(varchar(10), a.PlanFinish, 23)
FROM link.SixM_Plan__Plan_Analyze p JOIN rpt.DimActivity a ON a.ActivityKey = p._ActivityKey
LEFT JOIN (SELECT ActivityKey, WF, PlanCum, ActualCum, CASE WHEN PlanCum > 0 THEN ActualCum / PlanCum END AS SPI FROM fact.ActivityProgress WHERE SnapshotID = (SELECT TOP 1 SnapshotID FROM dim.Snapshot WHERE SourceType = 'DailyPMS' ORDER BY DataDate DESC, SnapshotID DESC)) s ON s.ActivityKey = a.ActivityKey
WHERE p._FileDate = '{wk}' ORDER BY 6 DESC, 7""")
    return wk, [[s(v) for v in x] for x in rows]


# ------------------------------------------------------------------ 22-23 health + backup
def health():
    r = db.query(f"""SELECT
 (SELECT CAST(SUM(size) * 8 / 1024 AS int) FROM sys.database_files),
 (SELECT STRING_AGG(CONVERT(nvarchar(max), x), '|') FROM (SELECT SCHEMA_NAME(t.schema_id) + '=' + CAST(SUM(p.rows) AS varchar(20)) + '=' +
    CAST(COUNT(DISTINCT t.object_id) AS varchar(10)) x FROM sys.tables t JOIN sys.partitions p ON p.object_id = t.object_id AND p.index_id IN (0, 1)
    GROUP BY SCHEMA_NAME(t.schema_id)) y),
 (SELECT STRING_AGG(CONVERT(nvarchar(max), n), ', ') FROM (SELECT SCHEMA_NAME(t.schema_id) + '.' + t.name n FROM sys.tables t
    WHERE NOT EXISTS (SELECT 1 FROM sys.partitions p WHERE p.object_id = t.object_id AND p.index_id IN (0, 1) AND p.rows > 0)) e),
 (SELECT STRING_AGG(CONVERT(varchar(10), [Date], 23), ', ') FROM (SELECT TOP 40 [Date] FROM cache.Missing ORDER BY [Date] DESC) m),
 (SELECT COUNT(*) FROM (SELECT Sha1 FROM doc.Files WHERE Sha1 IS NOT NULL AND Missing = 0 GROUP BY Sha1 HAVING COUNT(*) > 1) d),
 (SELECT SUM(c) - COUNT(*) FROM (SELECT COUNT(*) c FROM doc.Files WHERE Sha1 IS NOT NULL AND Missing = 0 GROUP BY Sha1 HAVING COUNT(*) > 1) d),
 (SELECT STRING_AGG(CONVERT(nvarchar(max), x), '|') FROM (SELECT TOP 8 CONVERT(varchar(16), LoadedAt, 120) + '~' + SourceType + '~' + ISNULL(FileName, '') x
    FROM dim.Snapshot ORDER BY LoadedAt DESC) z),
 (SELECT CAST(SUM(size) * 8 / 1024 AS int) FROM [{CNT}].sys.database_files),
 (SELECT TOP 1 CONVERT(varchar(16), b.backup_finish_date, 120) + '~' + m.physical_device_name FROM msdb.dbo.backupset b
    JOIN msdb.dbo.backupmediafamily m ON m.media_set_id = b.media_set_id WHERE b.database_name = DB_NAME() ORDER BY b.backup_finish_date DESC)""")[0]
    return {'size_mb': n(r[0]), 'schemas': [x.split('=') for x in s(r[1]).split('|') if x],
            'empty': [x for x in s(r[2]).split(', ') if x], 'missing_days': [x for x in s(r[3]).split(', ') if x],
            'dup_groups': n(r[4]), 'dup_extra': n(r[5]), 'loads': [x.split('~') for x in s(r[6]).split('|') if x],
            'cnt_mb': n(r[7]), 'last_backup': s(r[8]).split('~') if s(r[8]) else None}


def backup(database=None):
    """COPY_ONLY full backup into SQL Server's own backup folder; returns the file path"""
    database = database or db.DATABASE
    name = f"{database}_{dt.datetime.now():%Y%m%d_%H%M}.bak"
    db.query(f"BACKUP DATABASE [{database}] TO DISK = N'{name}' WITH COPY_ONLY, COMPRESSION, INIT, NAME = N'PMS MANAGER Importer backup'", database='master')
    r = db.query(f"SELECT TOP 1 m.physical_device_name FROM msdb.dbo.backupset b JOIN msdb.dbo.backupmediafamily m ON m.media_set_id = b.media_set_id "
                 f"WHERE b.database_name = '{database}' ORDER BY b.backup_finish_date DESC", database='master')
    return s(r[0][0]) if r else name


# ------------------------------------------------------------------ 4 global search
def search(text, limit=40):
    t = (text or '').strip()
    if len(t) < 2:
        return []
    like = db.lit('%' + t.replace('[', '[[]').replace('%', '[%]').replace('_', '[_]') + '%')
    lim = int(limit)
    C = lambda e: f"CAST({e} AS nvarchar(400)) COLLATE DATABASE_DEFAULT"
    parts = [
        ("'Activity'", 'ActivityID', 'ActivityName', "ISNULL(UnitCode, '') + ' ' + ISNULL(Tag, '')", 'ActivityID',
         f"FROM rpt.DimActivity WHERE ActivityID LIKE {like} OR ActivityName LIKE {like} OR Tag LIKE {like}"),
        ("'Tag'", 'Tag', 'MIN(UnitName)', "CAST(COUNT(*) AS varchar(10)) + ' activities'", 'Tag',
         f"FROM rpt.DimActivity WHERE Tag LIKE {like} GROUP BY Tag"),
        ("'Document'", 'ISNULL(DocNo, Name)', 'ISNULL(Title, Name)', "ISNULL(Category, '') + ' ' + ISNULL(CONVERT(varchar(10), DocDate, 23), '')",
         'CAST(FileID AS varchar(20))', f"FROM doc.Files WHERE Missing = 0 AND (Name LIKE {like} OR DocNo LIKE {like} OR Title LIKE {like})"),
        ("'Inside a document'", 'f.Name', "LEFT(REPLACE(x.Text, CHAR(10), ' '), 160)", "ISNULL(CONVERT(varchar(10), f.DocDate, 23), '')",
         'CAST(f.FileID AS varchar(20))', f"FROM (SELECT DISTINCT TOP {lim} FileID, LEFT(Text, 400) AS Text FROM doc.Text WHERE Text LIKE {like}) x JOIN doc.Files f ON f.FileID = x.FileID"),
        ("'MOM action'", 'f.Name', 'LEFT(m.Description, 160)', "ISNULL(m.Responsible, '')", 'CAST(f.FileID AS varchar(20))',
         f"FROM doc.MomAction m JOIN doc.Files f ON f.FileID = m.FileID WHERE m.Description LIKE {like} OR m.Responsible LIKE {like}"),
        ("'Contractor file'", 'Name', "ISNULL(Party, '')", "ISNULL(CONVERT(varchar(10), DocDate, 23), '')", "'c' + CAST(FileID AS varchar(20))",
         f"FROM [{CNT}].doc.Files WHERE Missing = 0 AND Name LIKE {like}"),
        ("'Invoice line'", 'l.ActivityID', 'l.Activity', 'i.FileName', 'l.ActivityID',
         f"FROM inv.Line l JOIN inv.Invoice i ON i.InvoiceKey = l.InvoiceKey WHERE l.ActivityID LIKE {like} OR l.Activity LIKE {like}")]
    sql = ' UNION ALL '.join(f"SELECT * FROM (SELECT TOP {lim} {C(a)} k, {C(b)} c, {C(c)} t, {C(d)} m, {C(e)} id {frm}) q{i}"
                             for i, (a, b, c, d, e, frm) in enumerate(parts))
    rows = db.query(sql)
    return [[s(v) for v in r] for r in rows if len(r) == 5]


# ------------------------------------------------------------------ 5 dossier of an activity / tag
def dossier(key):
    """everything about one Activity ID or Tag"""
    k = db.lit(key.strip())
    tagkey = db.lit(re.sub(r'[\s\-]', '', key.strip().upper()))
    acts = db.query(f"""SELECT a.ActivityID, a.ActivityName, a.UnitCode, a.UnitName, a.Discipline, a.Tag, CONVERT(varchar(10), a.PlanStart, 23),
  CONVERT(varchar(10), a.PlanFinish, 23), CAST(s.WF AS varchar(30)), CAST(s.PlanCum AS varchar(30)), CAST(s.ActualCum AS varchar(30)),
  CAST(s.SPI AS varchar(30)), a.ActivityKey, CAST(a.IsLeaf AS varchar(5))
FROM rpt.DimActivity a LEFT JOIN (SELECT ActivityKey, WF, PlanCum, ActualCum, CASE WHEN PlanCum > 0 THEN ActualCum / PlanCum END AS SPI FROM fact.ActivityProgress WHERE SnapshotID = (SELECT TOP 1 SnapshotID FROM dim.Snapshot WHERE SourceType = 'DailyPMS' ORDER BY DataDate DESC, SnapshotID DESC)) s ON s.ActivityKey = a.ActivityKey
WHERE a.ActivityID = {k} OR REPLACE(REPLACE(UPPER(a.Tag), ' ', ''), '-', '') = {tagkey} ORDER BY a.RowNo""")
    acts = [[s(v) for v in r] for r in acts]
    out = {'key': key, 'activities': acts}
    if not acts:
        return out
    keys = ','.join(r[12] for r in acts)
    ids = ','.join(db.lit(r[0]) for r in acts)
    out['daily'] = [[s(v) for v in r] for r in db.query(f"""SELECT TOP 400 CONVERT(varchar(10), d.[Date], 23), a.ActivityID, CAST(x.ActualToday AS varchar(30)),
  CAST(x.ActualCum AS varchar(30)), CAST(x.PlanCum AS varchar(30)) FROM rpt.FactActivityDaily x JOIN rpt.DimActivity a ON a.ActivityKey = x.ActivityKey
  JOIN dim.Date d ON d.DateKey = x.DateKey WHERE x.ActivityKey IN ({keys}) AND x.ActualToday > 0 ORDER BY d.[Date] DESC""")]
    out['invoices'] = [[s(v) for v in r] for r in db.query(f"""SELECT i.FileName, i.Sheet, CONVERT(varchar(10), i.PeriodTo, 23), l.ActivityID,
  CAST(l.ThisCSM AS varchar(30)), CAST(l.ThisApproved AS varchar(30)), CAST(l.CumApproved AS varchar(30))
  FROM inv.Line l JOIN inv.Invoice i ON i.InvoiceKey = l.InvoiceKey WHERE l.ActivityID IN ({ids}) ORDER BY i.PeriodTo DESC""")] if has('inv.Line') else []
    other = []
    if has('meta.ImpLink'):
        for t, kind in db.query("SELECT TableName, LinkTo FROM meta.ImpLink WHERE Chosen = 1 AND LinkTo IN ('Activity', 'Tag')"):
            cond = f"_ActivityKey IN ({keys})" if kind == 'Activity' else f"_TagKey = {tagkey}"
            other.append(f"SELECT '{t}', CONVERT(varchar(10), MAX(_Date), 23), COUNT(*) FROM link.[{t}] WHERE {cond} HAVING COUNT(*) > 0")
    out['tables'] = [[s(v) for v in r] for r in db.query(' UNION ALL '.join(other))] if other else []
    tags = {r[5] for r in acts if r[5]}
    words = [key.strip()] + sorted(tags)
    cond = ' OR '.join(f"f.Name LIKE {db.lit('%' + w + '%')} OR f.Title LIKE {db.lit('%' + w + '%')}" for w in words[:4])
    mcond = ' OR '.join(f"m.Description LIKE {db.lit('%' + w + '%')}" for w in words[:4])
    out['docs'] = [[s(v) for v in r] for r in db.query(f"""SELECT TOP 60 f.Category, f.Name, CONVERT(varchar(10), f.DocDate, 23), f.Path FROM doc.Files f
  WHERE f.Missing = 0 AND ({cond}) UNION ALL SELECT TOP 60 'MOM action', LEFT(m.Description, 200), CONVERT(varchar(10), f.DocDate, 23), f.Path
  FROM doc.MomAction m JOIN doc.Files f ON f.FileID = m.FileID WHERE {mcond}""")] if has('doc.Files') else []
    return out


# ------------------------------------------------------------------ 6 dossier of a contractor
def contractor_dossier(party):
    from . import features as F
    P = db.lit(party)
    out = {'party': party}
    cid, cname = F.contractor_id(party)
    out['cid'], out['cname'] = cid, cname
    out['spi'] = [[s(v) for v in r] for r in db.query(
        f"SELECT TOP 12 Package, WeekLabel, CONVERT(varchar(10), WeekEndDate, 23), CAST(PlanValue AS varchar(30)), CAST(ActualValue AS varchar(30)), "
        f"CAST(SPI AS varchar(30)) FROM cache.SPI WHERE Contractor = {db.lit(cname or party)} ORDER BY WeekEndDate DESC")]
    out['mp'] = [[s(v) for v in r] for r in db.query(
        f"SELECT TOP 30 CONVERT(varchar(10), [Date], 23), CAST(SUM(Headcount) AS varchar(30)) FROM cache.Manpower WHERE Contractor = {db.lit(cname or party)} "
        "GROUP BY [Date] ORDER BY [Date] DESC")]
    try:
        g = F.gaps(party, dt.date.today() - dt.timedelta(days=30), dt.date.today())
        out['gaps'] = g
    except Exception as e:
        out['gaps'] = []
    try:
        out['actions'] = F.actions('open', party=party)
    except Exception:
        out['actions'] = []
    out['letters'] = [[s(v) for v in r] for r in db.query(
        f"SELECT TOP 40 Category, ISNULL(DocNo, ''), Name, CONVERT(varchar(10), DocDate, 23), Path FROM doc.Files WHERE Missing = 0 AND Party = {P} "
        "AND Category IN ('MOM', 'Letter') ORDER BY DocDate DESC")] if has('doc.Files') else []
    out['own'] = [[s(v) for v in r] for r in db.query(
        f"SELECT TOP 30 CONVERT(varchar(10), ReportDate, 23), CAST(ManpowerToday AS varchar(30)), CAST(MachineryToday AS varchar(30)), "
        f"CAST(OverallActual AS varchar(30)) FROM cnt.vDaily WHERE Party = {P} ORDER BY ReportDate DESC", database=CNT)] if has('cnt.vDaily', CNT) else []
    return out


# ------------------------------------------------------------------ 13 letter draft
def letter_draft(party, lang='fa'):
    d = contractor_dossier(party)
    miss = [g for g in d.get('gaps') or [] if 'no report' in str(g).lower() or 'nothing' in str(g).lower()]
    acts = d.get('actions') or []
    today = dt.date.today()
    from app_tools import jalali
    if lang == 'fa':
        L = [f'به: شرکت {party}', f'تاریخ: {jalali(today)}', 'موضوع: گزارش‌های روزانه و اقدامات باز', '', 'با سلام و احترام،', '']
        if miss:
            L.append('گزارش روزانه روزهای زیر تاکنون دریافت نشده است:')
            L += [f'  - {g[0] if isinstance(g, (list, tuple)) else g}' for g in miss[:20]]
            L.append('')
        if acts:
            L.append('اقدامات باز صورت‌جلسات به شرح زیر است:')
            for a in acts[:15]:
                L.append(f'  - {a[5] if len(a) > 5 else a}'[:220])
            L.append('')
        if d.get('spi'):
            x = d['spi'][0]
            L.append(f'شاخص عملکرد زمانی (SPI) هفته {x[1]}: {f(x[5]) or 0:.2f}.')
            L.append('')
        L += ['خواهشمند است نسبت به ارسال گزارش‌های معوق و انجام اقدامات فوق اقدام فرمایید.', '', 'با تشکر', 'واحد برنامه‌ریزی و کنترل پروژه']
    else:
        L = [f'To: {party}', f'Date: {today}', 'Subject: daily reports and open actions', '', 'Dear Sir,', '']
        if miss:
            L.append('We have not received your daily report for:')
            L += [f'  - {g[0] if isinstance(g, (list, tuple)) else g}' for g in miss[:20]]
            L.append('')
        if acts:
            L.append('Open MOM actions:')
            L += [f'  - {a[5] if len(a) > 5 else a}'[:220] for a in acts[:15]]
            L.append('')
        L += ['Please send the missing reports and close the actions above.', '', 'Best regards,', 'Soleh Iran']
    return '\n'.join(L)


# ------------------------------------------------------------------ 12 one-click report
def report_data():
    b = brief()
    units = db.query("SELECT UnitCode, UnitName, CAST(SUM(PlanCum * WF) / NULLIF(SUM(WF), 0) AS varchar(30)), CAST(SUM(ActualCum * WF) / NULLIF(SUM(WF), 0) AS varchar(30)) "
                     "FROM cache.Status WHERE LVL = 3 GROUP BY UnitCode, UnitName ORDER BY UnitCode")
    disc = db.query("SELECT Discipline, CAST(SUM(PlanCum * WF) / NULLIF(SUM(WF), 0) AS varchar(30)), CAST(SUM(ActualCum * WF) / NULLIF(SUM(WF), 0) AS varchar(30)), "
                    "CAST(SUM(ActualLast7Days * WF) AS varchar(30)) FROM cache.Disc GROUP BY Discipline ORDER BY 2 DESC")
    delays = db.query("SELECT TOP 20 ActivityID, ActivityName, UnitCode, Contractor, CONVERT(varchar(10), PlanFinish, 23), CAST(ActualCum AS varchar(30)), "
                      "CAST(DaysPastPlanFinish AS varchar(10)) FROM cache.Delay ORDER BY DelayRank")
    mp = db.query("SELECT TOP 30 CONVERT(varchar(10), [Date], 23), Contractor, CAST(SUM(Headcount) AS varchar(30)) FROM cache.Manpower "
                  "WHERE [Date] > DATEADD(day, -14, (SELECT MAX([Date]) FROM cache.Manpower)) GROUP BY [Date], Contractor ORDER BY 1 DESC, 2")
    return b, [[s(v) for v in r] for r in units], [[s(v) for v in r] for r in disc], [[s(v) for v in r] for r in delays], [[s(v) for v in r] for r in mp]


def report_html(path):
    from app_tools import jalali
    b, units, disc, delays, mp = report_data()
    fc = forecast()
    pct = lambda v: '' if f(v) is None else f'{f(v):.2%}'
    curve = fc['curve'] if fc else []
    W, H = 900, 260
    svg = ''
    if curve:
        d0, d1 = curve[0][0], curve[-1][0]
        span = max((d1 - d0).days, 1)
        X = lambda d: 40 + (W - 60) * (d - d0).days / span
        Y = lambda v: H - 25 - (H - 45) * (v or 0)
        pl = ' '.join(f'{X(d):.1f},{Y(p):.1f}' for d, p, a in curve if p is not None)
        ac = ' '.join(f'{X(d):.1f},{Y(a):.1f}' for d, p, a in curve if a is not None)
        grid = ''.join(f'<line x1="40" x2="{W - 20}" y1="{Y(g / 4):.0f}" y2="{Y(g / 4):.0f}" stroke="#e3e8ec"/><text x="34" y="{Y(g / 4) + 4:.0f}" '
                       f'font-size="10" text-anchor="end" fill="#777">{g * 25}%</text>' for g in range(5))
        svg = (f'<svg width="{W}" height="{H}" xmlns="http://www.w3.org/2000/svg">{grid}<polyline fill="none" stroke="#1f6f8b" stroke-width="2" '
               f'points="{pl}"/><polyline fill="none" stroke="#e8542b" stroke-width="3" points="{ac}"/>'
               f'<text x="50" y="14" font-size="11" fill="#1f6f8b">plan</text><text x="90" y="14" font-size="11" fill="#e8542b">actual</text></svg>')
    tbl = lambda cols, rows: ('<table><tr>' + ''.join(f'<th>{c}</th>' for c in cols) + '</tr>' +
                              ''.join('<tr>' + ''.join(f'<td>{v}</td>' for v in r) + '</tr>' for r in rows) + '</table>')
    al = ''.join(f'<li class="{lv}">{t}</li>' for lv, t in b['alerts'])
    fin = ''
    if fc:
        fin = '<p>' + ' &nbsp; '.join(f'at the last {n} days\' pace: finish {x[1] or "never"}' for n, x in sorted(fc['rates'].items())) + \
              f' &nbsp; | &nbsp; plan finish {fc["plan_finish"]}</p>'
    html = f"""<!DOCTYPE html><html><head><meta charset="utf-8"><title>PPC report {b.get('day')}</title><style>
body{{font-family:Segoe UI,Tahoma,sans-serif;margin:28px;color:#222}} h1{{color:#1f6f8b;margin-bottom:0}} h2{{color:#e8542b;border-bottom:2px solid #e8542b;padding-bottom:3px}}
.k{{display:inline-block;border-left:5px solid #1f6f8b;background:#f4f7f9;padding:8px 16px;margin:4px 8px 4px 0}} .k b{{font-size:22px;display:block}}
table{{border-collapse:collapse;font-size:12px;margin:6px 0}} th{{background:#1f6f8b;color:#fff;padding:4px 8px}} td{{border-bottom:1px solid #e3e8ec;padding:3px 8px}}
li.red{{color:#c00000}} li.amber{{color:#a05a00}} li.green{{color:#0a7a0a}} @media print{{h2{{page-break-after:avoid}}}}
</style></head><body><h1>Abadan Refinery Phase 2-2 - progress report</h1><p>data date {b.get('day')} ({jalali(b.get('day'))}) - made {dt.datetime.now():%Y-%m-%d %H:%M}</p>
<div class="k">Actual<b>{pct(b.get('actual'))}</b></div><div class="k">Plan<b>{pct(b.get('plan'))}</b></div>
<div class="k">Manpower<b>{(b.get('mp') or 0):,.0f}</b></div><div class="k">Last 7 reports<b>{pct((b.get('actual') or 0) - (b.get('actual_week_ago') or 0))}</b></div>
<h2>Attention</h2><ul>{al}</ul><h2>S-curve</h2>{svg}{fin}
<h2>Units</h2>{tbl(['Unit', 'Name', 'Plan', 'Actual'], [[u[0], u[1], pct(u[2]), pct(u[3])] for u in units])}
<h2>Disciplines</h2>{tbl(['Discipline', 'Plan', 'Actual', 'Last 7 days (weighted)'], [[d[0], pct(d[1]), pct(d[2]), d[3]] for d in disc])}
<h2>Top delays</h2>{tbl(['Activity', 'Name', 'Unit', 'Contractor', 'Plan finish', 'Actual', 'Days late'], [[x[0], x[1], x[2], x[3], x[4], pct(x[5]), x[6]] for x in delays])}
<h2>Contractors - weekly SPI</h2>{tbl(['Contractor', 'Package', 'SPI', 'Week before'], b['spi'])}
<h2>Manpower - last 14 days</h2>{tbl(['Day', 'Contractor', 'Headcount'], mp)}
<p style="color:#777;font-size:11px">PMS MANAGER Importer - print this page to PDF with Ctrl+P</p></body></html>"""
    with open(path, 'w', encoding='utf-8') as fh:
        fh.write(html)
    return path


def report_xlsx(path):
    import app_tools as T
    b, units, disc, delays, mp = report_data()
    T.rows_to_xlsx_multi(path, [
        ('Summary', ['Item', 'Value'], [['Data date', b.get('day')], ['Actual', f'{(b.get("actual") or 0) * 100:.2f}%'],
                                        ['Plan', f'{(b.get("plan") or 0) * 100:.2f}%'], ['Manpower', b.get('mp')]] + [[lv, t] for lv, t in b['alerts']]),
        ('Units', ['Unit', 'Name', 'Plan', 'Actual'], [[u[0], u[1], f(u[2]), f(u[3])] for u in units]),
        ('Disciplines', ['Discipline', 'Plan', 'Actual', 'Last 7 days'], [[d[0], f(d[1]), f(d[2]), f(d[3])] for d in disc]),
        ('Delays', ['Activity', 'Name', 'Unit', 'Contractor', 'Plan finish', 'Actual', 'Days late'], delays),
        ('Contractor SPI', ['Contractor', 'Package', 'SPI', 'Week before'], b['spi']),
        ('Manpower', ['Day', 'Contractor', 'Headcount'], mp)])
    return path
