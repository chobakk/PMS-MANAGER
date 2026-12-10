"""Create the Phase 1 database PPC_Soleh_P1 with the SAME schema scripts as PPC_Soleh (added 2026-11-12).

    python -I tools\\create_phase1_db.py            create if missing + (re)build schema - only when the DB is empty
    python -I tools\\create_phase1_db.py --rebuild  re-run 02_schema.sql too (DROPS ALL PHASE 1 DATA)

Never touches PPC_Soleh: PPC_PHASE=1 is set before ppc.db is imported, so every query goes to PPC_Soleh_P1,
and 01_create_database.sql is run with the database name replaced.
Scripts used: 01 (renamed), 02 schema, 05 history additions + 06 cost tables (empty; 04 views need them), 03 etl, 04 views, 12 templates.
Not used (Phase 2-2 only): 07 fx, 07/08 risk, 09 dashboard, 10 purge.
"""
import os, re, sys, tempfile
os.environ['PPC_PHASE'] = '1'
HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HERE)
from ppc import db, phase  # noqa: E402

P1 = phase.PHASES['1']['database']
SQL = os.path.join(HERE, 'sql')
TMP = os.path.join(HERE, 'loads', 'tmp')

# Phase 1 reference rows, run after 02 (02 seeds the Phase 2-2 lists)
P1_SEED = r"""
SET NOCOUNT ON;
DELETE dim.Phase;
INSERT dim.Phase (PhaseCode, PhaseName, ActivityID, SortOrder) VALUES
 ('Mob', N'Mobilization & Demobilization', 'O.1.CM', 1),
 ('Construction', N'Construction & Installation - Overall', 'C.CI', 2),
 ('Pre-Com', N'Pre-Commissioning', 'O.1.Pre', 3),
 ('AsC', N'Assistance in Commissioning', 'O.1.AsC', 4);
IF NOT EXISTS (SELECT 1 FROM dim.Contractor WHERE Code = 'SEI')
    INSERT dim.Contractor (ContractorID, Code, Name, Role, Status, SortOrder) VALUES (20, 'SEI', N'SEI', N'Consortium partner', 'Settled', 20);
IF NOT EXISTS (SELECT 1 FROM dim.Contractor WHERE Code = 'SKF')
    INSERT dim.Contractor (ContractorID, Code, Name, Role, Status, SortOrder) VALUES (21, 'SKF', N'SEKAF', N'Subcontractor', 'Active', 21);
UPDATE dim.Contractor SET Name = N'Phase 1 (unassigned)' WHERE Code = 'PH22';
MERGE dim.ContractorAlias AS t
USING (VALUES (N'SEI',20),(N'SEI Portion',20),(N'SKF',21),(N'SEKAF',21),(N'SEK',21),(N'SEKAF-(C-075)',21),(N'SEK-075',21),
              (N'ODCC Portion',1),(N'Exir Sanat',6),(N'SGT700-Exir',6),(N'ICI',11),(N'YAS',11),(N'PTN',11))
      AS s (Alias, ContractorID) ON t.Alias = s.Alias
WHEN NOT MATCHED THEN INSERT (Alias, ContractorID) VALUES (s.Alias, s.ContractorID);
"""


def main():
    rebuild = '--rebuild' in sys.argv
    assert db.DATABASE == P1, db.DATABASE
    os.makedirs(TMP, exist_ok=True)
    src = open(os.path.join(SQL, '01_create_database.sql'), encoding='utf-8-sig').read()
    one = re.sub(r'\bPPC_Soleh\b', P1, src).replace('ARUP Phase 2-2 progress database', 'ARUP Phase 1 progress database')
    assert 'PPC_Soleh ' not in one and "'PPC_Soleh'" not in one
    # files in PPC_SQLDATA - the server default would be the system drive
    data = os.environ.get('PPC_SQLDATA') or sys.exit('set PPC_SQLDATA to the folder for the database files')
    os.makedirs(data, exist_ok=True)
    one = one.replace(f'CREATE DATABASE {P1} COLLATE',
                      f"CREATE DATABASE {P1} ON (NAME = N'{P1}', FILENAME = N'{data}\\{P1}.mdf') "
                      f"LOG ON (NAME = N'{P1}_log', FILENAME = N'{data}\\{P1}_log.ldf') COLLATE")
    assert data in one
    p = os.path.join(TMP, '01_create_database_P1.sql')
    with open(p, 'w', encoding='utf-8') as f:
        f.write(one)
    print('01 create database', P1)
    print(db.run_file(p, database='master')[-300:])
    empty = db.query("SELECT COUNT(*) FROM sys.tables WHERE SCHEMA_NAME(schema_id) = 'dim'")[0][0] == '0'
    steps = (['02_schema.sql'] if (empty or rebuild) else []) + ['05_history_additions.sql', '06_cost.sql', '03_etl.sql', '04_views.sql', '12_templates.sql']
    for s in steps:
        print('run', s, 'on', P1)
        out = db.run_file(os.path.join(SQL, s))
        if out.strip():
            print('  ', out.strip()[-400:])
    if empty or rebuild:
        print('Phase 1 reference rows (phases, SEI, SEKAF ...)')
        db.query(P1_SEED)
        import load  # noqa: E402  (phase 1 env already set: writes dim.Date of PPC_Soleh_P1)
        load.load_dates()
    # PAGE compression on the big Phase 1 tables (2,300 dailies x 11,751 activities, mostly 100 % - D: has little room)
    for t in ('fact.ActivityProgress', 'qc.ErrorCell', 'qc.CheckResult', 'dim.Activity'):
        db.query(f"ALTER INDEX ALL ON {t} REBUILD WITH (DATA_COMPRESSION = PAGE)")
    n = db.query("SELECT COUNT(*) FROM sys.objects WHERE type IN ('U','V','P')")[0][0]
    print(f'done: {P1} has {n} tables / views / procedures')


if __name__ == '__main__':
    main()
