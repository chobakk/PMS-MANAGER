"""Relations for the "other" tables (imp.*) - 2026-11-18.

The generic loader puts every unknown sheet in its own table imp.<name> (all text columns + _SourceFile, _FileDate,
_Sheet, _RowNo ...). Those tables were not connected to anything. build() looks inside every imp table (on the server,
one round trip) for columns whose values are

    Activity IDs of our PMS      dim.Activity.ActivityID            -> _ActivityKey
    tags (equipment / tag no.)   dim.Activity.Tag (spaces, '-' and case ignored)      -> _TagKey
    contractor activity IDs      dim.ContractorActivity.ActivityID  -> _CActivityID

and writes what it found to meta.ImpLink, then makes one view per table in schema `link` (link.<same name>) =
the table + _Date (file / week date, relates to dim.Date[Date]) + _ActivityKey (relates to dim.Activity) + _TagKey
(relates to link.vTag) + _CActivityID. meta.vImpCatalog lists every imp table: rows, files, weeks, what it links to.

In Power BI / SQL use link.* instead of imp.*: the relations are ready. Runs by itself after every import of
"other" files (generic_import) and from the Database tab; safe to run again any time (views only, no data copied).
"""
from . import db

MIN_MATCH, MIN_RATE = 5, 0.25

DETECT = r"""
SET NOCOUNT ON;
IF SCHEMA_ID('meta') IS NULL EXEC('CREATE SCHEMA meta');
IF SCHEMA_ID('link') IS NULL EXEC('CREATE SCHEMA link');
IF OBJECT_ID('meta.ImpLink') IS NULL
  CREATE TABLE meta.ImpLink (TableName sysname NOT NULL, ColumnName sysname NOT NULL, LinkTo varchar(20) NOT NULL,
    Matched int, Distinct_ int, Rate float, Found datetime2(0));
IF COL_LENGTH('meta.ImpLink', 'Chosen') IS NULL EXEC('ALTER TABLE meta.ImpLink ADD Chosen bit');
DELETE meta.ImpLink;
IF OBJECT_ID('tempdb..#act') IS NOT NULL DROP TABLE #act;
IF OBJECT_ID('tempdb..#tag') IS NOT NULL DROP TABLE #tag;
IF OBJECT_ID('tempdb..#cact') IS NOT NULL DROP TABLE #cact;
SELECT DISTINCT CAST(ActivityID AS nvarchar(200)) COLLATE DATABASE_DEFAULT AS k INTO #act FROM dim.Activity WHERE ActivityID IS NOT NULL;
SELECT DISTINCT CAST(REPLACE(REPLACE(UPPER(LTRIM(RTRIM(Tag))), ' ', ''), '-', '') AS nvarchar(200)) COLLATE DATABASE_DEFAULT AS k
  INTO #tag FROM dim.Activity WHERE Tag IS NOT NULL AND LEN(Tag) >= 3;
SELECT DISTINCT CAST(ActivityID AS nvarchar(200)) COLLATE DATABASE_DEFAULT AS k INTO #cact FROM dim.ContractorActivity WHERE ActivityID IS NOT NULL;
CREATE CLUSTERED INDEX i ON #act (k); CREATE CLUSTERED INDEX i ON #tag (k); CREATE CLUSTERED INDEX i ON #cact (k);
DECLARE @t sysname, @c sysname, @sql nvarchar(max);
DECLARE cur CURSOR LOCAL FAST_FORWARD FOR
  SELECT t.name, c.name FROM sys.tables t JOIN sys.columns c ON c.object_id = t.object_id JOIN sys.types ty ON ty.user_type_id = c.user_type_id
  WHERE SCHEMA_NAME(t.schema_id) = 'imp' AND t.name NOT IN ('ImportLog', 'DocText', 'DocTable', 'DocChart')
    AND ty.name IN ('nvarchar', 'varchar', 'nchar', 'char') AND c.name NOT LIKE '[_]%';
OPEN cur;
FETCH NEXT FROM cur INTO @t, @c;
WHILE @@FETCH_STATUS = 0
BEGIN
  SET @sql = N';WITH v AS (SELECT DISTINCT TOP 3000 CAST(LTRIM(RTRIM(' + QUOTENAME(@c) + N')) AS nvarchar(200)) COLLATE DATABASE_DEFAULT AS x
      FROM imp.' + QUOTENAME(@t) + N' WHERE ' + QUOTENAME(@c) + N' IS NOT NULL AND LEN(' + QUOTENAME(@c) + N') BETWEEN 2 AND 200)
    INSERT meta.ImpLink (TableName, ColumnName, LinkTo, Matched, Distinct_, Rate, Found) SELECT @t, @c, l.k, l.m, (SELECT COUNT(*) FROM v), NULL, SYSDATETIME() FROM (
      SELECT ''Activity'' k, (SELECT COUNT(*) FROM v WHERE x IN (SELECT k FROM #act)) m
      UNION ALL SELECT ''Tag'', (SELECT COUNT(*) FROM v WHERE REPLACE(REPLACE(UPPER(x), '' '', ''''), ''-'', '''') IN (SELECT k FROM #tag))
      UNION ALL SELECT ''ContractorActivity'', (SELECT COUNT(*) FROM v WHERE x IN (SELECT k FROM #cact))) l WHERE l.m > 0';
  BEGIN TRY
    EXEC sp_executesql @sql, N'@t sysname, @c sysname', @t, @c;
  END TRY BEGIN CATCH END CATCH;
  FETCH NEXT FROM cur INTO @t, @c;
END
CLOSE cur; DEALLOCATE cur;
UPDATE meta.ImpLink SET Rate = CASE WHEN Distinct_ > 0 THEN 1.0 * Matched / Distinct_ END;
SELECT TableName, ColumnName, LinkTo, Matched, Distinct_, Rate FROM meta.ImpLink ORDER BY TableName, LinkTo, Matched DESC;
"""


def q(name):
    return '[' + name.replace(']', ']]') + ']'


def detect(database=None):
    """[(table, column, link, matched, distinct, rate)] - every column with at least one hit"""
    rows = db.query(DETECT, database=database or db.DATABASE)
    out = []
    for r in rows:
        if len(r) == 6 and r[0] not in (None, 'NULL'):
            out.append((r[0], r[1], r[2], int(r[3]), int(r[4]), float(r[5] or 0)))
    return out


def best(found):
    """{table: {link: column}} - per table and kind the column with the most matches (enough of them)"""
    import re
    pick = {}
    named = {('Tag', t) for t, c, k, m, n, rate in found if k == 'Tag' and re.search(r'tag|کد', c, re.I)}
    for t, c, k, m, n, rate in found:
        if m < MIN_MATCH and rate < 0.9 or rate < MIN_RATE:
            continue
        if k == 'Tag':
            if (k, t) in named and not re.search(r'tag|کد', c, re.I):
                continue                 # a column called Tag / کد wins over e.g. an activity-name column
            if not re.search(r'tag|کد', c, re.I) and (rate < 0.5 or re.search(r'activit|desc|delay|name', c, re.I)):
                continue
        score = m + (10 ** 6 if re.search(r'tag|کد|activity_?id|^id$', c, re.I) else 0)
        cur = pick.setdefault(t, {}).get(k)
        if cur is None or score > cur[1]:
            pick[t][k] = (c, score)
    return {t: {k: v[0] for k, v in d.items()} for t, d in pick.items()}


def view_sql(table, links):
    a, g, c = links.get('Activity'), links.get('Tag'), links.get('ContractorActivity')
    cols = ['t.*', 't._FileDate AS _Date']
    joins = []
    if a:
        cols.append('a.ActivityKey AS _ActivityKey')
        joins.append(f"LEFT JOIN dim.Activity a ON a.ActivityID = LTRIM(RTRIM(t.{q(a)})) COLLATE DATABASE_DEFAULT")
    else:
        cols.append('CAST(NULL AS int) AS _ActivityKey')
    cols.append(f"REPLACE(REPLACE(UPPER(LTRIM(RTRIM(t.{q(g)}))), ' ', ''), '-', '') AS _TagKey" if g else 'CAST(NULL AS nvarchar(200)) AS _TagKey')
    cols.append(f"LTRIM(RTRIM(t.{q(c)})) AS _CActivityID" if c else 'CAST(NULL AS nvarchar(200)) AS _CActivityID')
    return f"CREATE VIEW link.{q(table)} AS SELECT {', '.join(cols)} FROM imp.{q(table)} t {' '.join(joins)}"


CATALOG = """CREATE VIEW meta.vImpCatalog AS
SELECT t.name AS TableName, 'link.' + t.name AS ViewName,
  (SELECT SUM(p.rows) FROM sys.partitions p WHERE p.object_id = t.object_id AND p.index_id IN (0, 1)) AS RowsNow,
  (SELECT COUNT(DISTINCT l.SourceFile) FROM imp.ImportLog l WHERE l.TableName = 'imp.' + t.name) AS Files,
  (SELECT MIN(l.ImportedAt) FROM imp.ImportLog l WHERE l.TableName = 'imp.' + t.name) AS FirstImport,
  (SELECT MAX(l.ImportedAt) FROM imp.ImportLog l WHERE l.TableName = 'imp.' + t.name) AS LastImport,
  (SELECT TOP 1 ColumnName FROM meta.ImpLink k WHERE k.TableName = t.name AND k.LinkTo = 'Activity' AND k.Chosen = 1) AS ActivityColumn,
  (SELECT TOP 1 ColumnName FROM meta.ImpLink k WHERE k.TableName = t.name AND k.LinkTo = 'Tag' AND k.Chosen = 1) AS TagColumn,
  (SELECT TOP 1 ColumnName FROM meta.ImpLink k WHERE k.TableName = t.name AND k.LinkTo = 'ContractorActivity' AND k.Chosen = 1) AS ContractorActivityColumn
FROM sys.tables t WHERE SCHEMA_NAME(t.schema_id) = 'imp' AND t.name NOT IN ('ImportLog', 'DocText', 'DocTable', 'DocChart')"""

TAGDIM = """CREATE VIEW link.vTag AS
SELECT REPLACE(REPLACE(UPPER(LTRIM(RTRIM(Tag))), ' ', ''), '-', '') AS TagKey, MIN(Tag) AS Tag, MIN(UnitCode) AS UnitCode, COUNT(*) AS Activities
FROM dim.Activity WHERE Tag IS NOT NULL AND LEN(Tag) >= 3 GROUP BY REPLACE(REPLACE(UPPER(LTRIM(RTRIM(Tag))), ' ', ''), '-', '')"""


def _exec(sql):
    return "EXEC(N'" + sql.replace("'", "''") + "');\n"


def build(database=None, log=print, dry=False):
    """find the link columns of every imp table and (re)make the link.* views; returns {table: links}"""
    database = database or db.DATABASE
    if db.query("SELECT OBJECT_ID('imp.ImportLog')", database=database)[0][0] in (None, '', 'NULL'):
        log('relations: no "other" tables yet')
        return {}
    found = detect(database)
    links = best(found)
    tables = [r[0] for r in db.query("SELECT name FROM sys.tables WHERE SCHEMA_NAME(schema_id) = 'imp' AND name NOT IN "
                                     "('ImportLog', 'DocText', 'DocTable', 'DocChart') AND COL_LENGTH('imp.' + name, '_FileDate') IS NOT NULL",
                                     database=database)]
    n_a = sum(1 for t in tables if links.get(t, {}).get('Activity'))
    n_g = sum(1 for t in tables if links.get(t, {}).get('Tag'))
    n_c = sum(1 for t in tables if links.get(t, {}).get('ContractorActivity'))
    log(f'relations: {len(tables)} "other" tables - {n_a} linked to activities, {n_g} to tags, {n_c} to contractor activities')
    if dry:
        return {t: links.get(t, {}) for t in tables}
    script = "SET NOCOUNT ON;\n"
    script += "DECLARE @d nvarchar(max) = N''; SELECT @d += N'DROP VIEW link.' + QUOTENAME(name) + N'; ' FROM sys.views WHERE SCHEMA_NAME(schema_id) = 'link'; EXEC(@d);\n"
    script += "IF OBJECT_ID('meta.vImpCatalog') IS NOT NULL DROP VIEW meta.vImpCatalog;\n"
    script += "UPDATE meta.ImpLink SET Chosen = 0;\n"
    for t, d in links.items():
        for k, c in d.items():
            script += f"UPDATE meta.ImpLink SET Chosen = 1 WHERE TableName = {db.lit(t)} AND LinkTo = '{k}' AND ColumnName = {db.lit(c)};\n"
    script += _exec(TAGDIM) + _exec(CATALOG)
    for t in tables:
        script += "BEGIN TRY " + _exec(view_sql(t, links.get(t, {}))).rstrip(';\n') + "; END TRY BEGIN CATCH END CATCH;\n"
    script += "SELECT COUNT(*) FROM sys.views WHERE SCHEMA_NAME(schema_id) = 'link';"
    r = db.query(script, database=database)
    log(f'relations: {r[-1][0] if r else "?"} views in schema link (+ link.vTag, meta.vImpCatalog)')
    try:
        build_nice(database, log)
    except Exception as e:
        log(f'curated tables: {str(e)[:200]}')
    return {t: links.get(t, {}) for t in tables}


# ------------------------------------------------------------------ curated tables (newest week, clean column names)
NICE = {
    'nice.DWGStatus': ("link.SixM_DWG_Status", "_Date AS Week, Unit, Disc AS Discipline, TAG AS Tag, Activities AS Activity, Plan_QTY AS PlanQty, "
                       "FE_Commnet AS Comment, Work_Package AS WorkPackage, _TagKey"),
    'nice.AnchorBolt': ("link.SixM_Anchor_Bolt_Status_Sa5a734", "_Date AS Week, ID AS ActivityID, Unit, Disc AS Discipline, TAG AS Tag, "
                        "[Sub-Contractor] AS SubContractor, Activities AS Activity, Estimate, Plan_QTY AS PlanQty, Plan_Up_To_Now AS PlanToNow, "
                        "Actual, Variance, Remark, _ActivityKey, _TagKey"),
    'nice.Material': ("link.MSA_NAPHTHA__Material", "_Date AS Week, Name, Profile, [QTY_/_MTO] AS QtyMTO, Received_on_the_site_MTO AS Received, "
                      "Material_shortage AS Shortage, [WF%] AS WF"),
    'nice.RemainActivities': ("link.SixM_Remain_Analysis__Remain_Activities", "_Date AS Week, Activity_ID AS ActivityID, Unit, Disc AS Discipline, "
                              "Tag, Activities AS Activity, Sub_Status AS SubStatus, W_F AS WF, [Remain_W_F%] AS RemainWF, Hold, _ActivityKey, _TagKey"),
    'nice.Holds': ("link.SixM_Phase_Hold_WBS", "_Date AS Week, Unit, Disc AS Discipline, Tag, Activities AS Activity, Sub_Status AS SubStatus, "
                   "Remarks, _TagKey"),
}


def build_nice(database=None, log=print):
    """nice.<name> = the newest week of a known 'other' table with clean column names (for Power BI and the app)"""
    sql = "IF SCHEMA_ID('nice') IS NULL EXEC('CREATE SCHEMA nice');\n"
    for name, (src, cols) in NICE.items():
        body = f"SELECT {cols} FROM {src} WHERE ISNULL(_Date, '19000101') = ISNULL((SELECT MAX(_Date) FROM {src}), '19000101')"
        sql += (f"BEGIN TRY IF OBJECT_ID('{src}') IS NOT NULL EXEC(N'CREATE OR ALTER VIEW {name} AS " + body.replace("'", "''") +
                "'); END TRY BEGIN CATCH PRINT ERROR_MESSAGE(); END CATCH;\n")
    sql += "SELECT COUNT(*) FROM sys.views WHERE SCHEMA_NAME(schema_id) = 'nice'"
    r = db.query(sql, database=database or db.DATABASE)
    log(f'curated tables: {r[-1][0] if r else "?"} views in schema nice (DWG status, anchor bolt, material, remain, holds)')


if __name__ == '__main__':
    import sys
    res = build(dry='--dry-run' in sys.argv)
    for t, l in sorted(res.items()):
        if l:
            print(f'  {t}: {l}')
