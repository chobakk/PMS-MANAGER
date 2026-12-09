"""Primavera P6 XER import (PROJECT, PROJWBS, TASK, TASKPRED) into the p6 schema.

XER is a tab-separated text export: %T table, %F field names, %R rows.
Each XER file becomes one p6.Import; nothing in the PMS tables changes.
"""
import datetime as dt, os, tempfile, shutil
from . import db

TABLES = {
    'PROJECT': ('p6.Project', ['proj_id', 'proj_short_name', 'last_recalc_date', 'plan_start_date', 'scd_end_date']),
    'PROJWBS': ('p6.WBS', ['wbs_id', 'proj_id', 'parent_wbs_id', 'wbs_short_name', 'wbs_name', 'seq_num']),
    'TASK': ('p6.Task', ['task_id', 'proj_id', 'wbs_id', 'task_code', 'task_name', 'task_type', 'status_code',
                         'complete_pct_type', 'phys_complete_pct', 'target_drtn_hr_cnt', 'remain_drtn_hr_cnt',
                         'total_float_hr_cnt', 'target_start_date', 'target_end_date', 'early_start_date',
                         'early_end_date', 'late_start_date', 'late_end_date', 'act_start_date', 'act_end_date',
                         'restart_date', 'reend_date', 'driving_path_flag']),
    'TASKPRED': ('p6.TaskPred', ['task_pred_id', 'task_id', 'pred_task_id', 'pred_type', 'lag_hr_cnt']),
}


def read_xer(path):
    data, table, fields = {}, None, []
    with open(path, encoding='cp1252', errors='replace') as f:
        for line in f:
            line = line.rstrip('\r\n')
            if line.startswith('%T'):
                table = line.split('\t')[1].strip()
                data[table] = []
            elif line.startswith('%F'):
                fields = line.split('\t')[1:]
            elif line.startswith('%R') and table:
                vals = line.split('\t')[1:]
                data[table].append(dict(zip(fields, vals)))
    return data


def load_xer(path, name, log):
    data = read_xer(path)
    export_date = None
    imp = db.query(f"INSERT p6.Import (FileName, ExportDate) OUTPUT inserted.P6ImportID VALUES ({db.lit(name)}, NULL)")
    iid = int(imp[0][0])
    tmp = tempfile.mkdtemp(prefix='ppc_xer_')
    try:
        for xt, (table, cols) in TABLES.items():
            rows = []
            for r in data.get(xt, []):
                row = {'P6ImportID': iid}
                for c in cols:
                    v = r.get(c)
                    if v in ('', None):
                        v = None
                    elif c.endswith('_date') and len(v) == 16:
                        v += ':00'           # XER dates are 'yyyy-mm-dd hh:mm'
                    row[c] = v
                rows.append(row)
            if rows:
                p = os.path.join(tmp, xt + '.tsv')
                db.write_tsv(p, table, rows)
                db.bcp_in(table, p)
            log(f'   P6 {xt}: {len(rows)} rows')
        db.query(f"EXEC etl.usp_MatchP6 @P6ImportID = {iid}")
        log(f'P6 {name} loaded as P6ImportID {iid}')
    except Exception:
        for t in ('p6.TaskPred', 'p6.Task', 'p6.WBS', 'p6.Project', 'p6.Import'):
            db.query(f'DELETE {t} WHERE P6ImportID = {iid}')
        raise
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
