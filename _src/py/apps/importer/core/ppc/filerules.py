"""PMS MANAGER: how each kind of Soleh Iran file is imported, kept IN THE DATABASE (imp.FileRule), so the rules travel with the
database and survive app updates.  The first use creates the table and adds the rules below that are not there yet (by Name);
rows already in the table are never changed, so edits made in the database win.

Columns:  Match    regular expression on the file name (case ignored), the first active match (lowest SortNo) wins
          Dataset  table name under imp. (several sheets -> imp.<Dataset>__<sheet>)
          Header   header row(s), as in generic_rules.json ('9', '9+10', 'Sheet=9+10; *=4'); empty = found automatically
          Sheets   sheet names separated by ';'; empty = all visible sheets
          Generic  1 = always the table reader, even when the main loader knows the name (layouts the loader cannot read)
Survey of the Solehiran contractor share, 2026-12-09: daily reports (.xlsx/.xlsb), SOI weekly and the P6 .xer files keep the
main loader; PDFs, drawings and PowerPoint go to the document library / document text as before."""
import re, time
from . import db

SEED = [      # (Name, Match, Dataset, Generic)
    ('Daily report, site 2 (old layout)', r'^(new )?daily report.*site ?2', 'Soleh_Daily_Site2', 1),
    ('Daily report, PMS 2 copy', r'^daily report.*-pms ?2', 'Soleh_Daily_PMS2', 1),
    ('Daily report, PMS EXTRA copy', r'^(copy of )?daily report-extra', 'Soleh_Daily_Extra', 0),
    ('SOI new action plan and tags', r'^soi data base \(new action plan', 'Soleh_ActionPlan_Tags', 1),
    ('SOI PMS (old weekly layout)', r'^soi pms ', 'Soleh_SOI_PMS', 1),
    ('SOI-IR P6 export', r'^(sol ?\d|sol iran|\d{1,2}-[a-z]{3}-\d{4})', 'Soleh_SOI_IR', 0),
    ('Weekly report', r'^weekly report-sol', 'Soleh_Weekly_Report', 0),
    ('Weekly S-curve', r'^weekly- ?s-curve', 'Soleh_Weekly_SCurve', 0),
    ('Manpower list', r'منابع انسانی', 'Soleh_Manpower', 0),
    ('Manpower report (system export)', r'^rptmanpower', 'Soleh_Manpower_Report', 0),
    ('Machinery status', r'^machinary status|^machinery status', 'Soleh_Machinery_Status', 0),
    ('Monthly work record', r'کارکرد', 'Soleh_Worklog', 0),
    ('CBS', r'^(copy of )?cbs', 'Soleh_CBS', 0),
    ('CB per unit', r'^cb-unit', 'Soleh_CB_Unit', 0),
    ('Invoice (ES)', r'^es \d+', 'Soleh_Invoice', 0),
    ('Estimate per tag', r'^est-', 'Soleh_Estimate_Tag', 0),
    ('Estimate (STIMAIT)', r'^(copy of )?stimait', 'Soleh_Estimate_Stimait', 0),
    ('Civil estimate Phase 2-2', r'(برآورد|براورد) ?فاز', 'Civil_Estimate_P22', 0),
    ('ODCC overall PMS', r'^(copy of )?overall pms', 'ODCC_Overall_PMS', 0),
    ('ODCC monthly distribution', r'^monthly distribution', 'ODCC_Monthly_Distribution', 0),
    ('ODCC work packages and job phases', r'^construction work package', 'ODCC_Work_Packages', 0),
    ('ODCC mechanical equipment list', r'^mechanical control sheet', 'ODCC_Mechanical_List', 0),
    ('Piping joint history', r'^joint history', 'Soleh_Piping_Joints', 0),
    ('Rolling plan, S-curve and histogram', r'^plan & s-curve', 'Soleh_Rolling_Plan', 0),
    ('Tag wise plan', r'^tag wise plan', 'Soleh_Tag_Wise_Plan', 0),
    ('PMS check', r'^(copy of )?check pls', 'Soleh_Check_PLS', 0),
    ('Old PMS files', r'^(pms finall|pms site|site ?2 ?new|[\d.]*new pms)', 'Soleh_PMS_Old', 0),
    ('Manpower list (day-month name, e.g. 08-09.xlsx)', r'^\d{1,2}-\d{1,2}\.xls', 'Soleh_Manpower', 0),
    ('SOI-IR P6 export (day name, e.g. 27.xlsx)', r'^\d{1,2}\.xls', 'Soleh_SOI_IR', 0),
]

_cache = None
_failed_at = 0.0


def ensure():
    db.query("""
IF SCHEMA_ID('imp') IS NULL EXEC('CREATE SCHEMA imp');
IF OBJECT_ID('imp.FileRule') IS NULL
CREATE TABLE imp.FileRule (RuleID int IDENTITY PRIMARY KEY, SortNo int NOT NULL, Name nvarchar(200) NOT NULL UNIQUE,
  Match nvarchar(400) NOT NULL, Dataset nvarchar(128) NOT NULL, Header nvarchar(200) NULL, Sheets nvarchar(400) NULL,
  Generic bit NOT NULL DEFAULT 0, Active bit NOT NULL DEFAULT 1, AddedAt datetime2(0) DEFAULT SYSDATETIME(), AddedBy nvarchar(128) DEFAULT SUSER_SNAME());
""" + '\n'.join(f"IF NOT EXISTS (SELECT 1 FROM imp.FileRule WHERE Name = {db.lit(n)}) INSERT imp.FileRule (SortNo, Name, Match, Dataset, Generic) "
                f"VALUES ({(i + 1) * 10}, {db.lit(n)}, {db.lit(m)}, {db.lit(d)}, {g});" for i, (n, m, d, g) in enumerate(SEED)))


def rules():
    """active rules, first match first; the built-in rules (SEED) when the database cannot be reached"""
    global _cache, _failed_at
    if _cache is None and time.time() - _failed_at > 30:      # a failed read is retried at most every 30 s (no timeout per file)
        try:
            ensure()
            rows = db.query("SELECT Name, Match, Dataset, ISNULL(Header, ''), ISNULL(Sheets, ''), CAST(Generic AS int) FROM imp.FileRule "
                            "WHERE Active = 1 ORDER BY SortNo, RuleID")
            _cache = [{'name': r[0], 'match': r[1], 'dataset': r[2], 'header': r[3] or None,
                       'sheets': [s.strip() for s in r[4].split(';') if s.strip()] or None, 'generic': r[5] == '1'} for r in rows if len(r) >= 6]
        except Exception as e:      # not cached: a later call tries the database again (it may not be connected yet)
            print(f'WARNING: imp.FileRule cannot be read, built-in rules only: {e}', flush=True)
            _failed_at = time.time()
    if _cache is None:
        return [{'name': n, 'match': m, 'dataset': d, 'header': None, 'sheets': None, 'generic': bool(g)} for n, m, d, g in SEED]
    return _cache


def rule_for(filename):
    for r in rules():
        try:
            if re.search(r['match'], filename, re.I):
                return r
        except re.error:
            continue
    return None


def force_generic(filename):
    r = rule_for(filename)
    return bool(r and r['generic'])
