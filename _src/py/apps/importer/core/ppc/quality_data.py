"""Data behind the plugins\\quality.py pages (2026-11-24): fix problems, data checks, daily vs weekly, notes,
Mobilization / Material tables and "My dashboard".

Everything lives in its own schema q (tables q.Note, q.CheckRun, q.CheckResult; views q.Mobilization, q.Material...).
Like ppc/insights.py: plain Python results, few round trips (each db.query costs ~2 s).
Safe by design: nothing on disk is deleted, nothing is loaded from Z: (missing days only list files for the Import list),
duplicate files are only marked (doc.Files.ContentOf = the copy that is kept), an empty table is dropped only when
nothing in the database or in the app's code uses it and the user said yes.
"""
import datetime as dt
import getpass
import glob
import os
import re

from . import db
from . import insights as I

MAIN, CNT = I.MAIN, I.CNT
f, s, n = I.f, I.s, I.n
APP_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SEP, ROW = '\x1f', '~^~'       # field / row separators inside STRING_AGG results (not \x1e: splitlines() breaks lines on it)

# ------------------------------------------------------------------ schema q
TABLES = """
IF SCHEMA_ID('q') IS NULL EXEC('CREATE SCHEMA q');
IF OBJECT_ID('q.Note') IS NULL CREATE TABLE q.Note (NoteID int IDENTITY PRIMARY KEY, Kind varchar(20) NOT NULL, [Key] nvarchar(300) NOT NULL,
    [Text] nvarchar(max) NOT NULL, ByUser nvarchar(100) NULL, Created datetime2(0) NOT NULL DEFAULT SYSDATETIME());
IF OBJECT_ID('q.CheckRun') IS NULL CREATE TABLE q.CheckRun (RunID int IDENTITY PRIMARY KEY, RunAt datetime2(0) NOT NULL DEFAULT SYSDATETIME(),
    SnapshotID int NULL, PrevSnapshotID int NULL, DataDate date NULL, Problems int NOT NULL DEFAULT 0, [Trigger] varchar(30) NULL, ByUser nvarchar(100) NULL);
IF OBJECT_ID('q.CheckResult') IS NULL CREATE TABLE q.CheckResult (RunID int NOT NULL, CheckName varchar(60) NOT NULL, Severity varchar(10) NOT NULL,
    ItemID nvarchar(200) NULL, ItemName nvarchar(400) NULL, Value float NULL, Prev float NULL, Detail nvarchar(400) NULL);
"""

# curated views over the imp.* copies of Excel sheets: (view, imp table, [(source, expression with {c}, clean name)], extra WHERE)
# source = the imp column name (ASCII) or its ordinal position (Persian headers; 1-6 are the _meta columns)
XL_DATE = "CASE WHEN TRY_CAST({c} AS float) BETWEEN 20000 AND 80000 THEN DATEADD(day, CAST(TRY_CAST({c} AS float) AS int) - 2, CAST('19000101' AS date)) END"
NUM = 'TRY_CAST({c} AS float)'
TXT = 'CAST({c} AS nvarchar(400))'
VIEWS = [
    ('q.MobilizationWBS', 'Phase_Mobilization_WBS', [('Activity_ID', TXT, 'ActivityID'), ('Sub_Activity_id', TXT, 'ParentID'), ('LVL', NUM, 'Level'),
                                                     ('Disc', TXT, 'Discipline'), ('Col16', TXT, 'Activity'), ('W_V%', NUM, 'WV'),
                                                     ('W_F%', NUM, 'WF'), ('Actual%', NUM, 'ActualPct'), ('Row', NUM, 'RowNo')], ''),
    ('q.MobilizationProposedWBS', 'Phase_Proposed_Mobilization_wbs', [('Col7', TXT, 'ActivityID'), ('Col6', TXT, 'ParentID'), ('Col2', NUM, 'Level'),
                                                                     ('Col3', TXT, 'Discipline'), ('Col18', TXT, 'Activity'), ('W_V%', NUM, 'WV'),
                                                                     ('W_F%', NUM, 'WF'), ('Actual%', NUM, 'ActualPct'), ('Row', NUM, 'RowNo')], ''),
    ('q.MobilizationSubcontractors', 'Sub_Contrartors_MOB_WBS', [('Col2', NUM, 'ItemNo'), ('Col3', TXT, 'Description'), ('Col4', TXT, 'Unit'),
                                                                ('Col5', NUM, 'WeightFixed'), ('Col6', NUM, 'WeightContinuous'), ('Col7', NUM, 'WeightTotal'),
                                                                ('Col8', NUM, 'ProgressFixed'), ('Col9', NUM, 'ProgressContinuous'), ('Col10', NUM, 'ProgressTotal'),
                                                                ('Area_10', NUM, 'ProgressArea10'), ('PPC16', NUM, 'ProgressPPC16'), ('Col21', TXT, 'Remark')],
     "TRY_CAST(Col2 AS float) IS NOT NULL"),
    ('q.MobilizationOutsource', 'Out_Source_Mobilization_up_to', [(7, NUM, 'ItemNo'), (8, TXT, 'Activity'), (9, TXT, 'Structure'), (10, NUM, 'DurationDays'),
                                                                  (11, XL_DATE, 'PlanStart'), (12, XL_DATE, 'PlanFinish'), (13, TXT, 'Responsible'),
                                                                  (14, TXT, 'Critical')], ''),
    ('q.MobilizationMaterialShortage', 'Shortage_Material_of_Mobilization__Final_Replan',
     [(7, TXT, 'ActivityCode'), (8, TXT, 'Activity'), (9, TXT, 'Structure'), (10, NUM, 'DurationDays'), (11, XL_DATE, 'PlanStart'),
      (12, XL_DATE, 'PlanFinish'), (13, NUM, 'Priority'), (14, TXT, 'MaterialStatus'), (15, TXT, 'RequestNo'), (16, NUM, 'WV'), (17, NUM, 'WF'),
      (18, NUM, 'PlanPct'), (19, NUM, 'Variance'), (20, TXT, 'Responsible'), (21, TXT, 'Critical')], "TRY_CAST(Col2 AS float) IS NOT NULL"),
    ('q.MaterialArup', 'ARUP_Dashboard__Material', [('id', NUM, 'ID'), ('ItemCode', TXT, 'ItemCode'), ('Type', TXT, 'Type'), ('MainType', TXT, 'MainType'),
                                                    ('Description', TXT, 'Description'), ('THK', TXT, 'Thickness'), ('Sch1', TXT, 'Schedule1'),
                                                    ('Sch2', TXT, 'Schedule2'), ('Size1', TXT, 'Size1'), ('Size2', TXT, 'Size2'),
                                                    ('OnSiteDate', XL_DATE, 'OnSiteDate'), ('PLQTY', NUM, 'PackingListQty'), ('OPIQTY', NUM, 'ReceivedQty'),
                                                    ('Overage', NUM, 'Overage'), ('Shortage', NUM, 'Shortage'), ('Damage', NUM, 'Damage'),
                                                    ('contradictory', NUM, 'Contradictory')], ''),
    ('q.MaterialNaphtha', 'MSA_NAPHTHA__Material', [('ROW', TXT, 'RowNo'), ('Name', TXT, 'Name'), ('Col4', TXT, 'Mark'), ('Profile', TXT, 'Profile'),
                                                    ('WF%', NUM, 'WF'), ('QTY_/_MTO', NUM, 'QtyMTO'), ('Unit_Weight', NUM, 'UnitWeight'),
                                                    ('Weight', NUM, 'Weight'), ('Received_on_the_site_MTO', NUM, 'Received'), ('%', NUM, 'ReceivedPct'),
                                                    ('Material_shortage', NUM, 'Shortage')], ''),
]
MOB_VIEW = """CREATE OR ALTER VIEW q.Mobilization AS
SELECT s.DataDate, s.SnapshotID, a.Building, a.ActivityName AS Activity, a.IsBuildingRow, p.RowNo, p.WF, p.PlanPct, p.ActualPct,
       p.ActualPct - p.PlanPct AS Variance, p.PlanStart, p.PlanFinish, p.Duration AS DurationDays, p.Priority, p.MaterialStatus, p.RequestNo,
       p.Responsible, p.IsCritical
FROM fact.MobProgress p JOIN dim.MobActivity a ON a.MobActivityKey = p.MobActivityKey JOIN dim.Snapshot s ON s.SnapshotID = p.SnapshotID
WHERE p.SnapshotID = (SELECT TOP 1 SnapshotID FROM dim.Snapshot WHERE SourceType = 'Mobilization' ORDER BY DataDate DESC, SnapshotID DESC)"""
SHOW = [('q.Mobilization', 'Mobilization (newest weekly Mobilization DB)'), ('q.MobilizationWBS', 'Mobilization WBS (Phase 2-2 MOB Rev 2.0)'),
        ('q.MobilizationProposedWBS', 'Proposed Mobilization WBS'), ('q.MobilizationSubcontractors', 'Sub-contractors MOB WBS'),
        ('q.MobilizationOutsource', 'Out-source mobilization'), ('q.MobilizationMaterialShortage', 'Mobilization material shortage (Final Replan)'),
        ('q.MaterialArup', 'Material - ARUP dashboard'), ('q.MaterialNaphtha', 'Material - MSA Naphtha tank')]


def _sq(t):
    return t.replace("'", "''")


def _view_sql(view, table, cols, where, k=0):
    """T-SQL that builds the view; Persian column names are looked up by position inside SQL Server (no Unicode on the command line)"""
    parts = []
    for i, (src, expr, alias) in enumerate(cols):
        if isinstance(src, int):
            c = (f"(SELECT QUOTENAME(COLUMN_NAME) FROM INFORMATION_SCHEMA.COLUMNS WHERE TABLE_SCHEMA = 'imp' AND TABLE_NAME = '{table}' "
                 f"AND ORDINAL_POSITION = {src})")
        else:
            c = "N'" + _sq('[' + src.replace(']', ']]') + ']') + "'"
        a, b = expr.split('{c}', 1) if '{c}' in expr else (expr, '')
        piece = "N'" + _sq(a) + "' + " + c
        while '{c}' in b:
            x, b = b.split('{c}', 1)
            piece += " + N'" + _sq(x) + "' + " + c
        piece += " + N'" + _sq(b) + f" AS [{alias}]'"
        parts.append(piece)
    sel = " + N', ' + ".join(parts)
    w = f" AND {where}" if where else ''
    tail = (f" FROM imp.[{table}] WHERE _ImportID = (SELECT MAX(_ImportID) FROM imp.[{table}]){w}")
    return (f"BEGIN TRY IF OBJECT_ID('imp.[{table}]') IS NOT NULL BEGIN DECLARE @v{k} nvarchar(max) = "
            f"N'CREATE OR ALTER VIEW {view} AS SELECT _SourceFile AS SourceFile, _RowNo AS SheetRow, ' + {sel} + N'{_sq(tail)}'; "
            f"EXEC(@v{k}); END END TRY BEGIN CATCH PRINT ERROR_MESSAGE(); END CATCH;\n")


_ready = {}


def ensure(database=None, views=False):
    """schema q + its tables (and, with views=True, the Mobilization / Material views); once per run"""
    database = database or MAIN
    key = (database, views)
    if _ready.get(key):
        return
    sql = TABLES
    if views:
        sql += "BEGIN TRY EXEC(N'" + _sq(MOB_VIEW) + "'); END TRY BEGIN CATCH PRINT ERROR_MESSAGE(); END CATCH;\n"
        for k, v in enumerate(VIEWS):
            sql += _view_sql(*v, k=k)
    db.query(sql + "SELECT 1", database=database)
    _ready[key] = True
    if views:
        _ready[(database, False)] = True


def me():
    try:
        return getpass.getuser()
    except Exception:
        return os.environ.get('USERNAME', '')


# ------------------------------------------------------------------ 9 fix problems
def problems():
    """everything the 🛠 Fix page shows, in one round trip per database"""
    r = db.query(f"""SELECT
 (SELECT COUNT(*) FROM (SELECT Sha1 FROM doc.Files WHERE Sha1 IS NOT NULL AND Missing = 0 GROUP BY Sha1
    HAVING SUM(CASE WHEN ContentOf IS NULL THEN 1 ELSE 0 END) > 1) d),
 (SELECT COUNT(*) FROM doc.Files WHERE ContentOf IS NOT NULL AND Missing = 0),
 (SELECT STRING_AGG(CONVERT(nvarchar(max), x), '{ROW}') FROM (SELECT TOP 300 f.Sha1 + '{SEP}' + CAST(f.FileID AS varchar(20)) + '{SEP}' + f.Name + '{SEP}' +
    ISNULL(CONVERT(varchar(16), f.Modified, 120), '') + '{SEP}' + f.Folder x
    FROM doc.Files f JOIN (SELECT Sha1 FROM doc.Files WHERE Sha1 IS NOT NULL AND Missing = 0 GROUP BY Sha1
    HAVING SUM(CASE WHEN ContentOf IS NULL THEN 1 ELSE 0 END) > 1) d ON d.Sha1 = f.Sha1 WHERE f.Missing = 0 AND f.ContentOf IS NULL
    ORDER BY f.Sha1, f.Modified DESC) y),
 (SELECT COUNT(*) FROM (SELECT Sha1 FROM [{CNT}].doc.Files WHERE Sha1 IS NOT NULL AND Missing = 0 GROUP BY Sha1
    HAVING SUM(CASE WHEN ContentOf IS NULL THEN 1 ELSE 0 END) > 1) d),
 (SELECT COUNT(*) FROM [{CNT}].doc.Files WHERE ContentOf IS NOT NULL AND Missing = 0),
 (SELECT STRING_AGG(CONVERT(nvarchar(max), x), '{ROW}') FROM (SELECT SCHEMA_NAME(t.schema_id) + '.' + t.name + '{SEP}' +
    CASE WHEN EXISTS (SELECT 1 FROM sys.sql_expression_dependencies x WHERE x.referenced_id = t.object_id
                      OR (x.referenced_entity_name = t.name AND ISNULL(x.referenced_schema_name, SCHEMA_NAME(t.schema_id)) = SCHEMA_NAME(t.schema_id)))
         THEN 'sql' ELSE '' END + '{SEP}' +
    CONVERT(varchar(16), t.create_date, 120) x
    FROM sys.tables t WHERE NOT EXISTS (SELECT 1 FROM sys.partitions p WHERE p.object_id = t.object_id AND p.index_id IN (0, 1) AND p.rows > 0)) e),
 (SELECT STRING_AGG(CONVERT(varchar(10), [Date], 23), ',') FROM rpt.MissingDays),
 (SELECT CONVERT(varchar(10), MAX(DataDate), 23) FROM dim.Snapshot WHERE SourceType = 'DailyPMS')""")[0]
    dups = []
    for x in s(r[2]).split(ROW):
        p = x.split(SEP)
        if len(p) == 5:
            dups.append(p)
    code = _code_text()
    empty = []
    for x in s(r[5]).split(ROW):
        p = x.split(SEP)
        if len(p) != 3:
            continue
        name, in_sql, made = p
        in_code = name.lower() in code or name.split('.', 1)[1].lower() in code
        if in_sql:
            why, can = 'used by the database procedures / views - keep', False
        elif in_code:
            why, can = 'used by the app code - keep', False
        elif name.split('.')[0].lower() in ('stg', 'cache'):
            why, can = 'leftover: empty and not used anywhere - can be dropped', True
        else:
            why, can = 'import target (filled when its Excel is imported) - keep', False
        empty.append([name, why, made, can])
    last = s(r[7])
    missing = [x for x in s(r[6]).split(',') if x]
    if last:                       # days after the newest loaded day (up to yesterday) are missing too
        d = dt.date.fromisoformat(last) + dt.timedelta(days=1)
        while d < dt.date.today():
            missing.append(d.isoformat())
            d += dt.timedelta(days=1)
    return {'dup_groups': n(r[0]), 'dup_hidden': n(r[1]), 'dups': dups, 'cnt_dup_groups': n(r[3]), 'cnt_dup_hidden': n(r[4]),
            'empty': sorted(empty, key=lambda e: (not e[3], e[0])), 'missing_days': sorted(set(missing)), 'last_day': last}


_code = None


def _code_text():
    """all of the app's own Python / SQL text, lower case (to see whether an empty table is still used)"""
    global _code
    if _code is None:
        parts = []
        for pat in ('*.py', '*.pyw', os.path.join('ppc', '*.py'), os.path.join('plugins', '*.py'), os.path.join('sql', '*.sql'), '*.json'):
            for p in glob.glob(os.path.join(APP_DIR, pat)):
                if os.path.basename(p) == 'quality_data.py':
                    continue
                try:
                    parts.append(open(p, encoding='utf-8', errors='replace').read().lower())
                except OSError:
                    pass
        _code = '\n'.join(parts)
    return _code


DUP_FIX = """UPDATE f SET ContentOf = k.Keep
FROM doc.Files f JOIN (SELECT Sha1, FileID, FIRST_VALUE(FileID) OVER (PARTITION BY Sha1 ORDER BY Modified DESC, FileID DESC) Keep
                       FROM doc.Files WHERE Sha1 IS NOT NULL AND Missing = 0 AND ContentOf IS NULL) k ON k.FileID = f.FileID
WHERE k.FileID <> k.Keep;
SELECT @@ROWCOUNT"""


def fix_duplicates():
    """mark every extra copy (same SHA1) as a copy of the newest one: ContentOf = kept FileID. Files on disk are not touched.
    returns (main rows marked, contractor rows marked)"""
    a = db.query(DUP_FIX, database=MAIN)
    b = db.query(DUP_FIX, database=CNT)
    return n(a[-1][0]) if a else 0, n(b[-1][0]) if b else 0


def drop_empty(names):
    """drop the given empty leftover tables (stg / cache only, only while still empty); returns the names dropped"""
    ok = [x for x in names if re.fullmatch(r'(stg|cache)\.[A-Za-z0-9_]+', x)]
    if not ok:
        return []
    sql = ''
    for t in ok:
        sql += (f"IF OBJECT_ID('{t}', 'U') IS NOT NULL AND NOT EXISTS (SELECT 1 FROM {t}) AND NOT EXISTS (SELECT 1 FROM sys.sql_modules "
                f"WHERE definition LIKE '%{t}%') BEGIN DROP TABLE {t}; INSERT INTO @d VALUES ('{t}'); END;\n")
    r = db.query("DECLARE @d TABLE (n varchar(200));\n" + sql + "SELECT n FROM @d")
    return [x[0] for x in r if x]


def missing_files(days, progress=lambda m: None):
    """files on Z: that would fill the missing daily PMS days - read only (nothing is loaded)"""
    # own scan of only the folders of those days: app_tools.missing_report walks every year and stops on a file name with a bad date
    try:
        import daily_load
        root = daily_load.ROOT
    except Exception:
        from . import folders
        root = folders.get('daily')
    if not root:
        raise OSError(folders.missing('daily'))
    if not os.path.isdir(root):
        raise OSError(f'not reachable: {root}')
    out = []
    for d in sorted(set(days)):
        day = dt.date.fromisoformat(d)
        mon = day.strftime('%b')
        progress(f'looking for {d} ...')
        ydir = os.path.join(root, str(day.year))
        mdirs = [os.path.join(ydir, m) for m in (os.listdir(ydir) if os.path.isdir(ydir) else [])
                 if re.match(rf'0?{day.month}\)', m) or mon.lower() in m.lower()]
        found = []
        for m in mdirs:
            for p in glob.glob(os.path.join(m, '**', f'CSM-DR-P2*{day.year}-{mon}-{day.day:02d}*.xls*'), recursive=True):
                n_ = os.path.basename(p)
                if n_.startswith('~$') or 'contractor' in p.lower():
                    continue
                found.append(p)
        if found:
            p = max(found, key=os.path.getmtime)        # newest saved copy of that day
            out.append([d, p, 'day not in the database' + (f' ({len(found)} copies, newest taken)' if len(found) > 1 else '')])
    return out


# ------------------------------------------------------------------ 35 data checks
CHECKS = """
DECLARE @s int = (SELECT TOP 1 SnapshotID FROM dim.Snapshot WHERE SourceType = 'DailyPMS' ORDER BY DataDate DESC, SnapshotID DESC);
DECLARE @d date = (SELECT DataDate FROM dim.Snapshot WHERE SnapshotID = @s);
DECLARE @p int = (SELECT TOP 1 SnapshotID FROM dim.Snapshot WHERE SourceType = 'DailyPMS' AND DataDate < @d ORDER BY DataDate DESC, SnapshotID DESC);
DECLARE @r TABLE (CheckName varchar(60), Severity varchar(10), ItemID nvarchar(200), ItemName nvarchar(400), Value float, Prev float, Detail nvarchar(400));
INSERT INTO @r SELECT 'Actual cum above 100%', 'red', a.ActivityID, a.ActivityName, p.ActualCum, NULL, NULL
  FROM fact.ActivityProgress p JOIN dim.Activity a ON a.ActivityKey = p.ActivityKey WHERE p.SnapshotID = @s AND p.ActualCum > 1.0001;
INSERT INTO @r SELECT 'Actual cum below 0', 'red', a.ActivityID, a.ActivityName, p.ActualCum, NULL, NULL
  FROM fact.ActivityProgress p JOIN dim.Activity a ON a.ActivityKey = p.ActivityKey WHERE p.SnapshotID = @s AND p.ActualCum < 0;
INSERT INTO @r SELECT 'Plan cum above 100%', 'amber', a.ActivityID, a.ActivityName, p.PlanCum, NULL, NULL
  FROM fact.ActivityProgress p JOIN dim.Activity a ON a.ActivityKey = p.ActivityKey WHERE p.SnapshotID = @s AND p.PlanCum > 1.0001;
INSERT INTO @r SELECT 'Actual today negative', 'red', a.ActivityID, a.ActivityName, p.ActualToday, NULL, NULL
  FROM fact.ActivityProgress p JOIN dim.Activity a ON a.ActivityKey = p.ActivityKey WHERE p.SnapshotID = @s AND p.ActualToday < -0.000001;
INSERT INTO @r SELECT 'Actual cum dropped vs day before', 'red', a.ActivityID, a.ActivityName, p.ActualCum, b.ActualCum,
       'down ' + CAST(CAST((b.ActualCum - p.ActualCum) * 100 AS decimal(9, 3)) AS varchar(20)) + ' points'
  FROM fact.ActivityProgress p JOIN fact.ActivityProgress b ON b.SnapshotID = @p AND b.ActivityKey = p.ActivityKey
  JOIN dim.Activity a ON a.ActivityKey = p.ActivityKey WHERE p.SnapshotID = @s AND p.ActualCum < b.ActualCum - 0.0001;
INSERT INTO @r SELECT 'Manpower jump > 50%', 'amber', ISNULL(c.Code, CAST(x.ContractorID AS varchar(10))), ISNULL(c.Name, ''), ISNULL(x.Cur, 0), x.Prv,
       CAST(CAST((ISNULL(x.Cur, 0) - x.Prv) * 100.0 / x.Prv AS int) AS varchar(10)) + '% day to day'
  FROM (SELECT ISNULL(a.ContractorID, b.ContractorID) ContractorID, a.h Cur, b.h Prv
        FROM (SELECT ContractorID, SUM(Headcount) h FROM fact.Manpower WHERE SnapshotID = @s GROUP BY ContractorID) a
        FULL JOIN (SELECT ContractorID, SUM(Headcount) h FROM fact.Manpower WHERE SnapshotID = @p GROUP BY ContractorID) b ON b.ContractorID = a.ContractorID) x
  LEFT JOIN dim.Contractor c ON c.ContractorID = x.ContractorID
  WHERE x.Prv >= 10 AND ABS(ISNULL(x.Cur, 0) - x.Prv) > 0.5 * x.Prv;
INSERT INTO @r SELECT 'Manpower jump > 50%', 'amber', 'ALL', 'whole site', a.h, b.h,
       CAST(CAST((a.h - b.h) * 100.0 / b.h AS int) AS varchar(10)) + '% day to day'
  FROM (SELECT SUM(Headcount) h FROM fact.Manpower WHERE SnapshotID = @s) a, (SELECT SUM(Headcount) h FROM fact.Manpower WHERE SnapshotID = @p) b
  WHERE b.h >= 10 AND ABS(ISNULL(a.h, 0) - b.h) > 0.5 * b.h;
INSERT INTO q.CheckRun (SnapshotID, PrevSnapshotID, DataDate, Problems, [Trigger], ByUser) VALUES (@s, @p, @d, (SELECT COUNT(*) FROM @r), {trig}, {user});
DECLARE @id int = SCOPE_IDENTITY();
INSERT INTO q.CheckResult SELECT @id, * FROM @r;
SELECT CAST(@id AS varchar(10)), CONVERT(varchar(10), @d, 23), CAST((SELECT COUNT(*) FROM @r) AS varchar(10)), CAST(@s AS varchar(10)), CAST(@p AS varchar(10))
"""


def run_checks(trigger='manual'):
    """check the newest DailyPMS snapshot; results stored in q.CheckRun / q.CheckResult; returns dict run, day, problems"""
    ensure()
    r = db.query(CHECKS.replace('{trig}', db.lit(trigger)).replace('{user}', db.lit(me())))[-1]
    return {'run': n(r[0]), 'day': s(r[1]), 'problems': n(r[2]), 'snapshot': n(r[3]), 'prev': n(r[4])}


def check_results(run=None):
    """the runs (newest first) and the rows of one run (default the newest)"""
    ensure()
    where = f'RunID = {int(run)}' if run else 'RunID = (SELECT MAX(RunID) FROM q.CheckRun)'
    r = db.query(f"""SELECT
 (SELECT STRING_AGG(CONVERT(nvarchar(max), x), '{ROW}') FROM (SELECT TOP 40 CAST(RunID AS varchar(10)) + '{SEP}' + CONVERT(varchar(16), RunAt, 120) + '{SEP}' +
    ISNULL(CONVERT(varchar(10), DataDate, 23), '') + '{SEP}' + CAST(Problems AS varchar(10)) + '{SEP}' + ISNULL([Trigger], '') + '{SEP}' + ISNULL(ByUser, '') x
    FROM q.CheckRun ORDER BY RunID DESC) a),
 (SELECT STRING_AGG(CONVERT(nvarchar(max), x), '{ROW}') FROM (SELECT TOP 2000 CheckName + '{SEP}' + Severity + '{SEP}' + ISNULL(ItemID, '') + '{SEP}' +
    ISNULL(ItemName, '') + '{SEP}' + ISNULL(CAST(Value AS varchar(30)), '') + '{SEP}' + ISNULL(CAST(Prev AS varchar(30)), '') + '{SEP}' + ISNULL(Detail, '') x
    FROM q.CheckResult WHERE {where} ORDER BY CASE Severity WHEN 'red' THEN 0 ELSE 1 END, CheckName, ItemID) b)""")[0]
    runs = [x.split(SEP) for x in s(r[0]).split(ROW) if x]
    rows = [x.split(SEP) for x in s(r[1]).split(ROW) if x]
    return runs, rows


# ------------------------------------------------------------------ 36 daily vs weekly
def daily_vs_weekly(weeks=8):
    """per weekly contractor DB snapshot (newest `weeks` per contractor): the package's level-1 weighted actual / plan
    in the weekly DB vs our daily PMS on the newest day not after the weekly data date"""
    r = db.query(f"""WITH w AS (SELECT SnapshotID, SourceType, DataDate, ContractorID,
        ROW_NUMBER() OVER (PARTITION BY SourceType ORDER BY DataDate DESC, SnapshotID DESC) k
        FROM dim.Snapshot WHERE SourceType IN ('WeeklyEHD', 'WeeklyFRJ', 'WeeklySOI')),
 w2 AS (SELECT w.*, (SELECT TOP 1 d.SnapshotID FROM dim.Snapshot d WHERE d.SourceType = 'DailyPMS' AND d.DataDate <= w.DataDate
        ORDER BY d.DataDate DESC, d.SnapshotID DESC) DailyID FROM w WHERE k <= {int(weeks)}),
 lv AS (SELECT p.SnapshotID, a.ContractorID, a.Package, SUM(p.WF * p.ActualCum) / NULLIF(SUM(p.WF), 0) Act, SUM(p.WF * p.PlanCum) / NULLIF(SUM(p.WF), 0) Pl,
        COUNT(*) Rows_ FROM fact.ContractorProgress p JOIN dim.ContractorActivity a ON a.CActKey = p.CActKey
        WHERE a.LVL = 1 AND p.SnapshotID IN (SELECT SnapshotID FROM w2 UNION SELECT DailyID FROM w2) GROUP BY p.SnapshotID, a.ContractorID, a.Package)
SELECT CONVERT(varchar(10), w2.DataDate, 23), w2.SourceType, ISNULL(c.Name, ''), x.Package, CAST(x.Act AS varchar(30)), ISNULL(CAST(x.Pl AS varchar(30)), ''),
       ISNULL(CONVERT(varchar(10), ds.DataDate, 23), ''), ISNULL(CAST(y.Act AS varchar(30)), ''),
       ISNULL((SELECT TOP 1 CAST(k.SPI AS varchar(30)) FROM fact.ContractorWeeklyKPI k WHERE k.SnapshotID = w2.SnapshotID AND k.Package IN (x.Package, 'ALL')
               AND k.WeekEndDate <= w2.DataDate ORDER BY CASE WHEN k.Package = x.Package THEN 0 ELSE 1 END, k.WeekEndDate DESC), ''),
       CAST(w2.SnapshotID AS varchar(10)), ISNULL(CAST(w2.DailyID AS varchar(10)), ''), CAST(x.ContractorID AS varchar(10))
FROM w2 JOIN lv x ON x.SnapshotID = w2.SnapshotID LEFT JOIN lv y ON y.SnapshotID = w2.DailyID AND y.ContractorID = x.ContractorID AND y.Package = x.Package
LEFT JOIN dim.Snapshot ds ON ds.SnapshotID = w2.DailyID LEFT JOIN dim.Contractor c ON c.ContractorID = x.ContractorID
ORDER BY w2.DataDate DESC, c.Name, x.Package""")
    out = []
    for x in r:
        if len(x) != 12:
            continue
        wa, da = f(x[4]), f(x[7])
        out.append({'week': x[0], 'source': x[1], 'contractor': x[2], 'package': x[3], 'weekly_actual': wa, 'weekly_plan': f(x[5]),
                    'daily_day': x[6], 'daily_actual': da, 'diff': (da - wa) if wa is not None and da is not None else None,
                    'spi': f(x[8]), 'wsnap': n(x[9]), 'dsnap': n(x[10]), 'cid': n(x[11])})
    return out


def dvw_detail(wsnap, dsnap, cid, package, limit=400):
    """activity by activity: weekly DB actual vs daily PMS actual (leaf rows, biggest weighted difference first)"""
    r = db.query(f"""SELECT TOP {int(limit)} a.ActivityID, ISNULL(a.ActivityName, ''), CAST(w.WF AS varchar(30)), CAST(w.ActualCum AS varchar(30)),
       ISNULL(CAST(d.ActualCum AS varchar(30)), ''), ISNULL(CAST(d.ActualCum - w.ActualCum AS varchar(30)), '')
FROM fact.ContractorProgress w JOIN dim.ContractorActivity a ON a.CActKey = w.CActKey
LEFT JOIN (SELECT a2.ActivityID, p.ActualCum FROM fact.ContractorProgress p JOIN dim.ContractorActivity a2 ON a2.CActKey = p.CActKey
           WHERE p.SnapshotID = {int(dsnap or 0)} AND a2.ContractorID = {int(cid)} AND a2.Package = {db.lit(package)} AND a2.IsLeaf = 1) d ON d.ActivityID = a.ActivityID
WHERE w.SnapshotID = {int(wsnap)} AND a.ContractorID = {int(cid)} AND a.Package = {db.lit(package)} AND a.IsLeaf = 1
  AND (d.ActualCum IS NULL OR ABS(ISNULL(d.ActualCum, 0) - ISNULL(w.ActualCum, 0)) > 0.0005)
ORDER BY CASE WHEN d.ActualCum IS NULL THEN 1 ELSE 0 END, ABS(ISNULL(d.ActualCum - w.ActualCum, 0)) * ISNULL(w.WF, 0) DESC""")
    return [[f(v) if i in (2, 3, 4, 5) else s(v) for i, v in enumerate(x)] for x in r if len(x) == 6]


# ------------------------------------------------------------------ 32 notes
KINDS = ['Activity', 'Tag', 'File', 'Contractor', 'Other']


def add_note(kind, key, text):
    ensure()
    db.query(f"INSERT INTO q.Note (Kind, [Key], [Text], ByUser) VALUES ({db.lit(kind)}, {db.lit(key.strip())}, {db.lit(text.strip())}, {db.lit(me())}); "
             "SELECT CAST(SCOPE_IDENTITY() AS varchar(10))")


def delete_note(note_id):
    ensure()
    db.query(f"DELETE FROM q.Note WHERE NoteID = {int(note_id)}; SELECT 1")


def notes(text='', kind='', limit=500):
    """[[NoteID, Kind, Key, Text, ByUser, Created]] newest first"""
    ensure()
    w = []
    if text.strip():
        like = db.lit('%' + text.strip().replace('[', '[[]').replace('%', '[%]').replace('_', '[_]') + '%')
        w.append(f"([Key] LIKE {like} OR [Text] LIKE {like} OR ByUser LIKE {like})")
    if kind and kind != 'All':
        w.append(f"Kind = {db.lit(kind)}")
    where = ('WHERE ' + ' AND '.join(w)) if w else ''
    r = db.query(f"SELECT STRING_AGG(CONVERT(nvarchar(max), x), '{ROW}') FROM (SELECT TOP {int(limit)} CAST(NoteID AS varchar(10)) + '{SEP}' + Kind + '{SEP}' + [Key] + '{SEP}' + "
                 f"REPLACE(REPLACE([Text], CHAR(13), ' '), CHAR(10), ' / ') + '{SEP}' + ISNULL(ByUser, '') + '{SEP}' + CONVERT(varchar(16), Created, 120) x "
                 f"FROM q.Note {where} ORDER BY NoteID DESC) y")
    return [x.split(SEP) for x in s(r[0][0] if r else '').split(ROW) if x]


def find_keys(kind, text, limit=40):
    """choices for a note: activity IDs, tags, file names, contractors matching text"""
    t = (text or '').strip()
    like = db.lit('%' + t.replace('[', '[[]').replace('%', '[%]').replace('_', '[_]') + '%')
    if kind == 'Activity':
        sql = f"SELECT TOP {limit} ActivityID, ISNULL(ActivityName, '') FROM dim.Activity WHERE ActivityID LIKE {like} OR ActivityName LIKE {like} ORDER BY ActivityID"
    elif kind == 'Tag':
        sql = f"SELECT TOP {limit} Tag, CAST(COUNT(*) AS varchar(10)) + ' activities' FROM dim.Activity WHERE Tag LIKE {like} GROUP BY Tag ORDER BY Tag"
    elif kind == 'File':
        sql = f"SELECT TOP {limit} Name, ISNULL(Folder, '') FROM doc.Files WHERE Missing = 0 AND Name LIKE {like} ORDER BY Modified DESC"
    elif kind == 'Contractor':
        sql = f"SELECT TOP {limit} Name, Code FROM dim.Contractor WHERE Name LIKE {like} OR Code LIKE {like}"
    else:
        return []
    return [[s(v) for v in x] for x in db.query(sql) if len(x) == 2]


# ------------------------------------------------------------------ 10 Mobilization / Material tables
def table_list():
    """[(view, label, rows)] - builds the q views first"""
    ensure(views=True)
    sql = ' UNION ALL '.join(f"SELECT '{v}', CASE WHEN OBJECT_ID('{v}') IS NULL THEN -1 ELSE (SELECT COUNT(*) FROM {v}) END" for v, _ in SHOW)
    have = {x[0]: n(x[1]) for x in db.query(sql) if len(x) == 2}
    return [(v, lab, have.get(v, -1)) for v, lab in SHOW]


def table_rows(view, limit=3000):
    """(columns, rows) of one q view"""
    if view not in dict(SHOW):
        raise ValueError(view)
    cols = [x[0] for x in db.query(f"SELECT c.name FROM sys.columns c WHERE c.object_id = OBJECT_ID('{view}') ORDER BY c.column_id")]
    expr = " + '{SEP}' + ".join(f"ISNULL(CONVERT(nvarchar(400), [{c}], 121), '')" for c in cols)
    expr = expr.replace('{SEP}', SEP)
    r = db.query(f"SELECT STRING_AGG(CONVERT(nvarchar(max), x), '{ROW}') FROM (SELECT TOP {int(limit)} {expr} x FROM {view}) y")
    rows = [x.split(SEP) for x in s(r[0][0] if r else '').split(ROW) if x]
    return cols, rows


# ------------------------------------------------------------------ 31 My dashboard
CARDS = [('day', 'Data date'), ('actual', 'Actual %'), ('plan', 'Plan %'), ('gap', 'Actual - plan'), ('week', 'Last 7 reports'),
         ('spi', 'SPI per contractor (one card each)'), ('mp', 'Manpower'), ('actions', 'Open MOM actions'), ('late', 'Past-due MOM actions'),
         ('reports', 'Missing contractor reports'), ('pmsdays', 'Missing daily PMS days'), ('invoice', 'Newest invoice'),
         ('forecast', 'Forecast finish (90-day pace)'), ('checks', 'Data checks (newest run)'), ('notes', 'Notes'),
         ('mob', 'Mobilization actual'), ('dups', 'Duplicate files to hide')]
DEFAULT_CARDS = ['day', 'actual', 'plan', 'spi', 'mp', 'actions', 'reports', 'invoice', 'forecast', 'checks']


def dashboard(cards):
    """the numbers for the chosen cards: dict"""
    ensure()
    try:
        b = I.brief()
    except db.SqlError as e:        # the cache.* copies are being rebuilt (refresh_cache drops and renames): wait and try once more
        if 'cache.' not in str(e):
            raise
        import time
        time.sleep(8)
        b = I.brief()
    r = db.query(f"""SELECT
 (SELECT TOP 1 ISNULL(Package, '') + '{SEP}' + CAST(InvoiceNo AS varchar(10)) + '{SEP}' + ISNULL(CONVERT(varchar(10), PeriodTo, 23), '') + '{SEP}' + FileName
    FROM inv.Invoice ORDER BY PeriodTo DESC, InvoiceNo DESC),
 (SELECT TOP 1 CAST(Problems AS varchar(10)) + '{SEP}' + ISNULL(CONVERT(varchar(10), DataDate, 23), '') + '{SEP}' + CONVERT(varchar(16), RunAt, 120) FROM q.CheckRun ORDER BY RunID DESC),
 (SELECT CAST(COUNT(*) AS varchar(10)) + '{SEP}' + ISNULL(CONVERT(varchar(16), MAX(Created), 120), '') FROM q.Note),
 (SELECT CAST(SUM(p.WF * p.ActualPct) / NULLIF(SUM(p.WF), 0) AS varchar(30)) + '{SEP}' + CAST(SUM(p.WF * p.PlanPct) / NULLIF(SUM(p.WF), 0) AS varchar(30)) + '{SEP}' +
    CONVERT(varchar(10), MAX(s.DataDate), 23)
    FROM fact.MobProgress p JOIN dim.MobActivity a ON a.MobActivityKey = p.MobActivityKey JOIN dim.Snapshot s ON s.SnapshotID = p.SnapshotID
    WHERE a.IsBuildingRow = 0 AND p.SnapshotID = (SELECT TOP 1 SnapshotID FROM dim.Snapshot WHERE SourceType = 'Mobilization' ORDER BY DataDate DESC, SnapshotID DESC)),
 (SELECT COUNT(*) FROM (SELECT Sha1 FROM doc.Files WHERE Sha1 IS NOT NULL AND Missing = 0 GROUP BY Sha1 HAVING SUM(CASE WHEN ContentOf IS NULL THEN 1 ELSE 0 END) > 1) d)""")[0]
    b['invoice'] = s(r[0]).split(SEP) if s(r[0]) else None
    b['checks'] = s(r[1]).split(SEP) if s(r[1]) else None
    b['notes'] = s(r[2]).split(SEP) if s(r[2]) else ['0', '']
    b['mob'] = s(r[3]).split(SEP) if s(r[3]) else None
    b['dups'] = n(r[4])
    if 'forecast' in cards:
        try:
            b['forecast'] = I.forecast()
        except Exception as e:
            b['forecast'] = None
            b['forecast_error'] = str(e)[:100]
    return b
