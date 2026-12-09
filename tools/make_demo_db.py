"""PPC_Soleh_Demo: a test copy of PPC_Soleh (same schema, same accounts) filled with the last N days of project data
from PPC_Progress, for trying out PMS MANAGER. PPC_Soleh itself is never changed.

    python make_demo_db.py [days=60]
Open the app on it:  set PMS_DB_SUFFIX=_Demo  then start PMS MANAGER.exe (run_demo.cmd does this).
Re-running drops and rebuilds PPC_Soleh_Demo."""
import sys, pyodbc

DAYS = int(sys.argv[1]) if len(sys.argv) > 1 else 60
SRC, BASE, DEMO, DIR = 'PPC_Progress', 'PPC_Soleh', 'PPC_Soleh_Demo', r'D:\CLAUDE\SQLData'
SKIP = {'fact.ActivityActualCurve', 'fact.ActivityPlanCurve'}      # 1.4 M / 16 M rows, not read by Site Monitor: PPC_Soleh's own rows are kept
KEEP = {'dim.Date', 'dim.Discipline', 'dim.Machine', 'dim.Phase', 'dim.Trade', 'dim.Unit'}      # reference lists PPC_Soleh already has

cn = pyodbc.connect(r'DRIVER={ODBC Driver 17 for SQL Server};SERVER=.\DATABASE_POWERBI;Trusted_Connection=yes;DATABASE=master', autocommit=True, timeout=30)
c = cn.cursor()
cn.timeout = 0      # long copies: no query timeout
say = lambda *a: print(*a, flush=True)

# 1. fresh copy of PPC_Soleh under the demo name
bak = DIR + r'\PPC_Soleh_for_demo.bak'
say('backing up', BASE)
c.execute(f"BACKUP DATABASE [{BASE}] TO DISK = ? WITH COPY_ONLY, INIT, FORMAT", bak)
while c.nextset(): pass
if c.execute('SELECT DB_ID(?)', DEMO).fetchone()[0]:
    c.execute(f"ALTER DATABASE [{DEMO}] SET SINGLE_USER WITH ROLLBACK IMMEDIATE; DROP DATABASE [{DEMO}]")
files = c.execute(f"RESTORE FILELISTONLY FROM DISK = ?", bak).fetchall()
move = ', '.join(f"MOVE N'{f.LogicalName}' TO N'{DIR}\\{DEMO}{'_log.ldf' if f.Type == 'L' else ('.mdf' if i == 0 else f'_{i}.ndf')}'" for i, f in enumerate(files))
say('restoring as', DEMO)
c.execute(f"RESTORE DATABASE [{DEMO}] FROM DISK = ? WITH {move}, RECOVERY", bak)
while c.nextset(): pass
c.execute(f"ALTER DATABASE [{DEMO}] SET RECOVERY SIMPLE")

# 2. the snapshots (daily files) of the last N days
last = c.execute(f"SELECT MAX(DataDate) FROM [{SRC}].dim.Snapshot").fetchone()[0]
c.execute(f"IF OBJECT_ID('tempdb..##demo_snap') IS NOT NULL DROP TABLE ##demo_snap; SELECT SnapshotID INTO ##demo_snap FROM [{SRC}].dim.Snapshot WHERE DataDate > DATEADD(day, -?, ?)", DAYS, last)
say('snapshots:', c.execute('SELECT COUNT(*) FROM ##demo_snap').fetchone()[0], 'up to', last)

# 3. copy dim / fact / rpt (constraints off while loading)
tabs = [f'{s}.{t}' for s, t in c.execute(f"""SELECT s.name, t.name FROM [{SRC}].sys.tables t JOIN [{SRC}].sys.schemas s ON s.schema_id = t.schema_id
    WHERE s.name IN ('dim', 'fact', 'rpt') ORDER BY CASE s.name WHEN 'dim' THEN 0 WHEN 'fact' THEN 1 ELSE 2 END, t.name""").fetchall()]
tabs = [t for t in tabs if t not in SKIP and t not in KEEP]
for t in tabs: c.execute(f"ALTER TABLE [{DEMO}].{t} NOCHECK CONSTRAINT ALL")
for t in tabs:
    s, n = t.split('.')
    cols = [r[0] for r in c.execute(f"""SELECT c.name FROM [{DEMO}].sys.columns c JOIN [{DEMO}].sys.tables x ON x.object_id = c.object_id
        JOIN [{DEMO}].sys.schemas sc ON sc.schema_id = x.schema_id WHERE sc.name = ? AND x.name = ? AND c.is_computed = 0 AND TYPE_NAME(c.system_type_id) <> 'timestamp' ORDER BY c.column_id""", s, n).fetchall()]
    ident = c.execute(f"SELECT COUNT(*) FROM [{DEMO}].sys.identity_columns WHERE object_id = OBJECT_ID(?)", f'{DEMO}.{t}').fetchone()[0]
    cl = ', '.join(f'[{x}]' for x in cols)
    where = ' WHERE SnapshotID IN (SELECT SnapshotID FROM ##demo_snap)' if 'SnapshotID' in cols else ''
    sql = f"DELETE FROM [{DEMO}].{t}; " + (f"SET IDENTITY_INSERT [{DEMO}].{t} ON; " if ident else '') + \
          f"INSERT INTO [{DEMO}].{t} ({cl}) SELECT {cl} FROM [{SRC}].{t}{where};" + (f" SET IDENTITY_INSERT [{DEMO}].{t} OFF;" if ident else '')
    c.execute(sql)
    while c.nextset(): pass
    say(f'{t:38} {c.execute(f"SELECT COUNT(*) FROM [{DEMO}].{t}").fetchone()[0]:>9} rows')
for t in tabs: c.execute(f"ALTER TABLE [{DEMO}].{t} WITH NOCHECK CHECK CONSTRAINT ALL")
c.execute(f"DROP TABLE ##demo_snap")

# 4. self-check: the demo has the days, the real database is still empty
d = c.execute(f"SELECT COUNT(*), MIN(DataDate), MAX(DataDate) FROM [{DEMO}].dim.Snapshot").fetchone()
assert d[0] > 0, 'no snapshots copied'
assert c.execute(f"SELECT COUNT(*) FROM [{BASE}].dim.Snapshot").fetchone()[0] == 0, 'PPC_Soleh changed!'
say(f'done: {DEMO} has {d[0]} daily files, {d[1]} .. {d[2]}; {BASE} untouched')
