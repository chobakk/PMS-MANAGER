"""Data behind the plugins/analysis.py pages (2026-11-24): critical path (P6), 6M week compare, unit map, trends,
invoice vs actual, what-if, 14-day look-ahead, holds by age.

Plain Python results (lists / dicts of str / float); every function asks the server in ONE round trip (each call ~2 s).
Several result sets in one call are split by marker rows ('##name') - see multi().
"""
import datetime as dt

from . import db
from .insights import f, s, n, MAIN

LATEST = ("(SELECT TOP 1 SnapshotID FROM dim.Snapshot WHERE SourceType = 'DailyPMS' ORDER BY DataDate DESC, SnapshotID DESC)")

# contractor of every activity: own ContractorID (PMS col H / linked contractor row) or SubContractorText, else inherited from the parent
CON_PRE = """IF OBJECT_ID('tempdb..#own') IS NOT NULL DROP TABLE #own; IF OBJECT_ID('tempdb..#tr') IS NOT NULL DROP TABLE #tr;
SELECT a.ActivityKey, a.ActivityID, a.ParentActivityID, a.IsLeaf,
   COALESCE(a.ContractorID, mc.cid, CASE WHEN a.SubContractorText LIKE '%SOLE%' THEN 3 WHEN a.SubContractorText LIKE '%SKF%' OR a.SubContractorText LIKE '%FRJ%' THEN 4
     WHEN a.SubContractorText LIKE '%Ehdas%' THEN 5 WHEN a.SubContractorText LIKE '%IGC%' THEN 7 WHEN a.SubContractorText LIKE 'Exir%' THEN 6
     WHEN a.SubContractorText LIKE 'Mob%' THEN 13 END) cid INTO #own
 FROM dim.Activity a LEFT JOIN (SELECT m.ActivityKey, MIN(ca.ContractorID) cid FROM map.ContractorToPMS m
   JOIN dim.ContractorActivity ca ON ca.CActKey = m.CActKey GROUP BY m.ActivityKey) mc ON mc.ActivityKey = a.ActivityKey;
CREATE INDEX ix ON #own (ParentActivityID);
;WITH tr AS (SELECT ActivityKey, ActivityID, IsLeaf, cid FROM #own o WHERE o.ParentActivityID IS NULL OR NOT EXISTS (SELECT 1 FROM #own q WHERE q.ActivityID = o.ParentActivityID)
   UNION ALL SELECT o.ActivityKey, o.ActivityID, o.IsLeaf, COALESCE(o.cid, tr.cid) FROM #own o JOIN tr ON o.ParentActivityID = tr.ActivityID)
SELECT ActivityKey, MAX(CAST(IsLeaf AS int)) IsLeaf, MAX(cid) cid INTO #tr FROM tr GROUP BY ActivityKey OPTION (MAXRECURSION 30);
"""
NOREC = ''


def clean(col):
    """a text column without line breaks / tabs (they would split the rows of the output)"""
    return f"REPLACE(REPLACE(REPLACE(CONVERT(nvarchar(max), {col}), CHAR(13), ' '), CHAR(10), ' '), CHAR(9), ' ')"


def multi(parts, database=MAIN):
    """parts = [(name, sql)] -> {name: rows}; all in one round trip"""
    sql = ''.join(f"SELECT '##{k}';\n{q};\n" for k, q in parts)
    out, cur = {k: [] for k, q in parts}, None
    for r in db.query(sql, database=database):
        if len(r) == 1 and r[0].startswith('##') and r[0][2:] in out:
            cur = out[r[0][2:]]
        elif cur is not None:
            cur.append(r)
    return out


def d(v):
    try:
        return dt.date.fromisoformat(s(v)[:10])
    except ValueError:
        return None


# ------------------------------------------------------------------ 4 critical path (P6)
P6_NEWEST = """;WITH li AS (SELECT P6ImportID, proj_id, proj_short_name, last_recalc_date,
   ROW_NUMBER() OVER (PARTITION BY proj_short_name ORDER BY last_recalc_date DESC, P6ImportID DESC) n FROM p6.Project),
 lp AS (SELECT * FROM li WHERE n = 1),
 t AS (SELECT lp.proj_short_name, lp.last_recalc_date, t.* FROM lp JOIN p6.Task t ON t.P6ImportID = lp.P6ImportID AND t.proj_id = lp.proj_id
   WHERE ISNULL(t.status_code, '') <> 'TK_Complete' AND ISNULL(t.task_type, '') NOT IN ('TT_WBS', 'TT_LOE'))"""


def p6_projects():
    """[(project, data date, open tasks, TF<=0, min TF days, linked to PMS)] - newest import of every P6 project"""
    r = db.query(P6_NEWEST + """
SELECT t.proj_short_name, CONVERT(varchar(10), MAX(t.last_recalc_date), 23), COUNT(*), SUM(CASE WHEN t.total_float_hr_cnt <= 0 THEN 1 ELSE 0 END),
  CAST(MIN(t.total_float_hr_cnt) / 8.0 AS decimal(12, 1)), SUM(CASE WHEN m.ActivityKey IS NOT NULL THEN 1 ELSE 0 END)
FROM t LEFT JOIN (SELECT DISTINCT P6ProjectID, task_code, ActivityKey FROM map.ActivityToP6) m ON m.P6ProjectID = t.proj_short_name AND m.task_code = t.task_code
GROUP BY t.proj_short_name ORDER BY CASE WHEN SUM(CASE WHEN m.ActivityKey IS NOT NULL THEN 1 ELSE 0 END) > 0 THEN 0 ELSE 1 END, 1""")
    return [[s(x[0]), s(x[1]), n(x[2]), n(x[3]), f(x[4]), n(x[5])] for x in r]


def p6_critical(project=None, mode='tf0', top=300, linked_only=False):
    """critical (TF <= 0) or the `top` smallest-float open tasks of the newest P6 import(s), next to our newest daily PMS.
    project None = every P6 project that is linked to our PMS (map.ActivityToP6). TF in days = hours / 8."""
    where = []
    if project:
        where.append(f"t.proj_short_name = {db.lit(project)}")
    else:
        where.append("t.proj_short_name IN (SELECT P6ProjectID FROM map.ActivityToP6)")
    where.append("t.total_float_hr_cnt <= 0" if mode == 'tf0' else "t.total_float_hr_cnt IS NOT NULL")
    if linked_only:
        where.append("m.ActivityKey IS NOT NULL")
    r = db.query(P6_NEWEST + f"""
SELECT TOP {int(top) if mode != 'tf0' else 2000} t.proj_short_name, t.task_code, {clean('t.task_name')}, CAST(t.total_float_hr_cnt / 8.0 AS decimal(12, 1)),
  CONVERT(varchar(10), COALESCE(t.act_start_date, t.early_start_date, t.target_start_date), 23),
  CONVERT(varchar(10), COALESCE(t.early_end_date, t.target_end_date), 23), t.phys_complete_pct, t.status_code, ISNULL(t.driving_path_flag, ''),
  a.ActivityID, {clean('a.ActivityName')}, a.UnitCode, CAST(p.PlanCum AS varchar(30)), CAST(p.ActualCum AS varchar(30)),
  CONVERT(varchar(10), (SELECT MAX(DataDate) FROM dim.Snapshot WHERE SourceType = 'DailyPMS'), 23)
FROM t LEFT JOIN (SELECT P6ProjectID, task_code, MIN(ActivityKey) ActivityKey FROM map.ActivityToP6 GROUP BY P6ProjectID, task_code) m
  ON m.P6ProjectID = t.proj_short_name AND m.task_code = t.task_code
LEFT JOIN dim.Activity a ON a.ActivityKey = m.ActivityKey
LEFT JOIN fact.ActivityProgress p ON p.SnapshotID = {LATEST} AND p.ActivityKey = m.ActivityKey
WHERE {' AND '.join(where)}
ORDER BY CASE WHEN m.ActivityKey IS NULL THEN 1 ELSE 0 END, t.total_float_hr_cnt, COALESCE(t.early_start_date, t.target_start_date)""")
    out = []
    for x in r:
        plan, act = f(x[12]), f(x[13])
        p6 = (f(x[6]) or 0) / 100
        out.append({'proj': s(x[0]), 'code': s(x[1]), 'name': s(x[2]), 'tf': f(x[3]), 'start': s(x[4]), 'finish': s(x[5]),
                    'p6pct': p6, 'status': s(x[7]).replace('TK_', ''), 'driving': s(x[8]) == 'Y', 'aid': s(x[9]), 'aname': s(x[10]),
                    'unit': s(x[11]), 'plan': plan, 'actual': act, 'pms_day': s(x[14]),
                    'diff': (act - p6) if act is not None else None})
    return out


# ------------------------------------------------------------------ 5 6M plan: two weeks compared
SIXM = 'imp.SixM_Plan__Plan_Analyze'


def sixm_weeks():
    return [s(x[0]) for x in db.query(f"SELECT DISTINCT CONVERT(varchar(10), _FileDate, 23) FROM {SIXM} WHERE _FileDate IS NOT NULL ORDER BY 1 DESC")]


def sixm_compare(w_old, w_new):
    """activities of the 6M plan in two weeks: key = Activity ID (or Tag | Activities); W_F, plan (Plan_%_*W_F), remain"""
    r = db.query(f"""SELECT CONVERT(varchar(10), _FileDate, 23), ISNULL(NULLIF(Activity_ID, ''), ISNULL(Tag, '') + ' | ' + {clean('ISNULL(Activities, \'\')')}),
  MAX(ISNULL(Unit, '')), MAX(ISNULL(Disc, '')), MAX(ISNULL(Tag, '')), MAX({clean('ISNULL(Activities, \'\')')}), MAX(ISNULL(Sub_Status, '')),
  CAST(MAX(W_F) AS varchar(30)), CAST(MAX([Plan_%_*W_F]) AS varchar(30)), CAST(MAX([Remain_W_F%]) AS varchar(30)), CAST(MAX([Actual_*_W_F]) AS varchar(30))
FROM {SIXM} WHERE _FileDate IN ({db.lit(w_old)}, {db.lit(w_new)})
GROUP BY _FileDate, ISNULL(NULLIF(Activity_ID, ''), ISNULL(Tag, '') + ' | ' + {clean('ISNULL(Activities, \'\')')})""")
    A, B = {}, {}
    for x in r:
        rec = {'key': s(x[1]), 'unit': s(x[2]).replace('.0', ''), 'disc': s(x[3]), 'tag': s(x[4]), 'act': s(x[5]), 'sub': s(x[6]),
               'wf': f(x[7]) or 0, 'plan': f(x[8]) or 0, 'remain': f(x[9]) or 0, 'actual': f(x[10]) or 0}
        (A if s(x[0]) == w_old else B)[rec['key']] = rec
    added = [B[k] for k in sorted(set(B) - set(A))]
    removed = [A[k] for k in sorted(set(A) - set(B))]
    changed = []
    for k in sorted(set(A) & set(B)):
        a, b = A[k], B[k]
        if abs(a['plan'] - b['plan']) > 1e-9 or abs(a['remain'] - b['remain']) > 1e-9 or abs(a['wf'] - b['wf']) > 1e-9:
            changed.append((b, a['plan'], b['plan'], a['remain'], b['remain']))
    changed.sort(key=lambda c: -abs(c[2] - c[1]) - abs(c[4] - c[3]))
    units = {}
    for side, D in ((0, A), (1, B)):
        for rec in D.values():
            u = units.setdefault(rec['unit'] or '?', [0, 0, 0, 0, 0, 0])      # n old, n new, plan old, plan new, remain old, remain new
            u[side] += 1
            u[2 + side] += rec['plan']
            u[4 + side] += rec['remain']
    return {'old': w_old, 'new': w_new, 'n_old': len(A), 'n_new': len(B), 'added': added, 'removed': removed, 'changed': changed,
            'units': sorted(units.items(), key=lambda kv: (len(kv[0]), kv[0])),
            'tot': [sum(r['plan'] for r in A.values()), sum(r['plan'] for r in B.values()),
                    sum(r['remain'] for r in A.values()), sum(r['remain'] for r in B.values())]}


# ------------------------------------------------------------------ 6 unit map
def unit_map():
    """units (LVL 3 of the PMS, grouped by unit code) with weight, plan, actual, SPI + their disciplines (LVL 4), from cache.Status"""
    P = multi([('u', """SELECT COALESCE(c.UnitCode, c.ActivityName), MAX(ISNULL(c.UnitName, c.ActivityName)), SUM(c.WF),
   SUM(c.WF * ISNULL(c.PlanCum, 0)) / NULLIF(SUM(c.WF), 0), SUM(c.WF * ISNULL(c.ActualCum, 0)) / NULLIF(SUM(c.WF), 0),
   SUM(c.WF * ISNULL(c.ActualLast7Days, 0)) / NULLIF(SUM(c.WF), 0), CONVERT(varchar(10), MAX(c.DataDate), 23)
 FROM cache.Status c WHERE c.LVL = 3 AND c.WF > 0 GROUP BY COALESCE(c.UnitCode, c.ActivityName)"""),
               ('d', """SELECT COALESCE(c.UnitCode, '?'), ISNULL(c.Discipline, c.ActivityName), SUM(c.WF),
   SUM(c.WF * ISNULL(c.PlanCum, 0)) / NULLIF(SUM(c.WF), 0), SUM(c.WF * ISNULL(c.ActualCum, 0)) / NULLIF(SUM(c.WF), 0),
   SUM(c.WF * ISNULL(c.ActualLast7Days, 0)) / NULLIF(SUM(c.WF), 0), MIN(CONVERT(varchar(10), c.PlanStart, 23)), MAX(CONVERT(varchar(10), c.PlanFinish, 23))
 FROM cache.Status c WHERE c.LVL = 4 GROUP BY COALESCE(c.UnitCode, '?'), ISNULL(c.Discipline, c.ActivityName)""")])
    units, day = [], ''
    for x in P['u']:
        w, pl, ac = f(x[2]) or 0, f(x[3]), f(x[4])
        day = s(x[6]) or day
        units.append({'unit': s(x[0]), 'name': s(x[1]), 'w': w, 'plan': pl, 'actual': ac, 'wk': f(x[5]),
                      'spi': (ac / pl) if pl and ac is not None else None})
    units.sort(key=lambda u: -u['w'])
    disc = {}
    for x in P['d']:
        pl, ac = f(x[3]), f(x[4])
        disc.setdefault(s(x[0]), []).append([s(x[1]), f(x[2]) or 0, pl, ac, (ac / pl) if pl and ac is not None else None, f(x[5]), s(x[6]), s(x[7])])
    for v in disc.values():
        v.sort(key=lambda r: -r[1])
    return {'day': day, 'units': units, 'disc': disc}


# ------------------------------------------------------------------ 7 trends (8 weeks)
def trends(weeks=8):
    """weighted ActualCum per unit (LVL 3) and per discipline (LVL 4 summed over units) at the daily PMS snapshot of every week end,
    newest first: {'days': [d0 (newest), d1, ...], 'unit': [(code, name, weight, [v0, v1 ...])], 'disc': [...]}"""
    ks = ', '.join(f'({k})' for k in range(int(weeks) + 1))
    base = f""";WITH mx AS (SELECT MAX(DataDate) d FROM dim.Snapshot WHERE SourceType = 'DailyPMS'),
 wk AS (SELECT v.k, (SELECT TOP 1 SnapshotID FROM dim.Snapshot s WHERE s.SourceType = 'DailyPMS' AND s.DataDate <= DATEADD(day, -7 * v.k, mx.d)
   ORDER BY s.DataDate DESC, s.SnapshotID DESC) sid FROM mx CROSS JOIN (VALUES {ks}) v(k))"""
    P = multi([('days', base + " SELECT wk.k, CONVERT(varchar(10), s.DataDate, 23) FROM wk JOIN dim.Snapshot s ON s.SnapshotID = wk.sid"),
               ('u', base + """ SELECT COALESCE(a.UnitCode, a.ActivityName), MAX(COALESCE(u.UnitName, a.ActivityName)), wk.k, SUM(p.WF),
   SUM(p.WF * ISNULL(p.ActualCum, 0)) / NULLIF(SUM(p.WF), 0), SUM(p.WF * ISNULL(p.PlanCum, 0)) / NULLIF(SUM(p.WF), 0)
 FROM wk JOIN fact.ActivityProgress p ON p.SnapshotID = wk.sid JOIN dim.Activity a ON a.ActivityKey = p.ActivityKey
 LEFT JOIN dim.Unit u ON u.UnitCode = a.UnitCode WHERE a.LVL = 3 AND p.WF > 0 GROUP BY COALESCE(a.UnitCode, a.ActivityName), wk.k"""),
               ('d', base + """ SELECT ISNULL(dd.NameStd, a.ActivityName), '', wk.k, SUM(p.WF),
   SUM(p.WF * ISNULL(p.ActualCum, 0)) / NULLIF(SUM(p.WF), 0), SUM(p.WF * ISNULL(p.PlanCum, 0)) / NULLIF(SUM(p.WF), 0)
 FROM wk JOIN fact.ActivityProgress p ON p.SnapshotID = wk.sid JOIN dim.Activity a ON a.ActivityKey = p.ActivityKey
 LEFT JOIN dim.Discipline dd ON dd.DisciplineID = a.DisciplineID WHERE a.LVL = 4 AND p.WF > 0 GROUP BY ISNULL(dd.NameStd, a.ActivityName), wk.k""")])
    days = [''] * (int(weeks) + 1)
    for k, dd in P['days']:
        days[int(k)] = dd

    def build(rows):
        g = {}
        for x in rows:
            k = int(x[2])
            e = g.setdefault(s(x[0]), {'name': s(x[1]), 'w': 0, 'a': [None] * len(days), 'p': [None] * len(days)})
            if k == 0:
                e['w'] = f(x[3]) or 0
            e['a'][k], e['p'][k] = f(x[4]), f(x[5])
        out = [(code, e['name'], e['w'], e['a'], e['p']) for code, e in g.items() if e['w'] > 0]
        out.sort(key=lambda r: -r[2])
        return out
    return {'days': days, 'unit': build(P['u']), 'disc': build(P['d'])}


# ------------------------------------------------------------------ 8 invoice vs actual
def invoice_vs_actual(tol=0.0005):
    """newest invoice of every package: lines whose claimed (CumCSM) or approved (CumApproved) % is above our PMS ActualCum on PeriodTo"""
    r = db.query(f""";WITH nw AS (SELECT Package, MAX(InvoiceNo) InvoiceNo FROM inv.Invoice WHERE InvoiceNo IS NOT NULL GROUP BY Package)
SELECT v.Package, v.InvoiceNo, CONVERT(varchar(10), v.PeriodTo, 23), CONVERT(varchar(10), v.PMSDate, 23), v.ActivityID, {clean('v.Activity')},
  CAST(MAX(v.WF) AS varchar(30)), CAST(MAX(v.CumCSM) AS varchar(30)), CAST(MAX(v.CumApproved) AS varchar(30)), CAST(MAX(v.PMSActualCum) AS varchar(30)),
  CAST(MAX(v.PMSPlanCum) AS varchar(30)), MIN(v.Sheet), COUNT(*) OVER (PARTITION BY v.Package)
FROM inv.vInvoiceVsPMS v JOIN nw ON nw.Package = v.Package AND nw.InvoiceNo = v.InvoiceNo
WHERE v.ActivityID IS NOT NULL AND v.ActivityID <> ''
GROUP BY v.Package, v.InvoiceNo, v.PeriodTo, v.PMSDate, v.ActivityID, v.Activity""")
    pk, rows = {}, []
    for x in r:
        csm, apr, act = f(x[7]), f(x[8]), f(x[9])
        p = pk.setdefault(s(x[0]), {'inv': s(x[1]), 'to': s(x[2]), 'pms': s(x[3]), 'lines': 0, 'matched': 0, 'above': 0, 'wgap': 0.0})
        p['lines'] += 1
        if act is None:
            continue
        p['matched'] += 1
        claim = max(csm or 0, apr or 0)
        gap = claim - act
        if gap > tol:
            wf = f(x[6]) or 0
            p['above'] += 1
            p['wgap'] += gap * wf
            rows.append({'pkg': s(x[0]), 'inv': s(x[1]), 'to': s(x[2]), 'pms': s(x[3]), 'aid': s(x[4]), 'name': s(x[5]), 'wf': wf,
                         'csm': csm, 'apr': apr, 'actual': act, 'plan': f(x[10]), 'gap': gap, 'wgap': gap * wf, 'sheet': s(x[11])})
    rows.sort(key=lambda z: -z['gap'])
    return {'packages': pk, 'rows': rows}


# ------------------------------------------------------------------ 22 what-if (manpower)
def whatif_base(days=28):
    """per contractor, from our daily PMS (leaf activities, contractor resolved as CON_PRE): scope weight, weighted ActualCum now and
    `days` ago, man-days in between (cache.Manpower), headcount on the newest manpower day, newest weekly SPI (cache.SPI)"""
    P = multi([('c', CON_PRE + f""";WITH s1 AS (SELECT TOP 1 SnapshotID, DataDate FROM dim.Snapshot WHERE SourceType = 'DailyPMS' ORDER BY DataDate DESC, SnapshotID DESC),
 s0 AS (SELECT TOP 1 x.SnapshotID, x.DataDate FROM dim.Snapshot x, s1 WHERE x.SourceType = 'DailyPMS' AND x.DataDate <= DATEADD(day, -{int(days)}, s1.DataDate)
   ORDER BY x.DataDate DESC, x.SnapshotID DESC)
SELECT c.Name, CONVERT(varchar(10), MAX(s1.DataDate), 23), CONVERT(varchar(10), MAX(s0.DataDate), 23), SUM(p1.WF), COUNT(*),
  SUM(p1.WF * ISNULL(p1.ActualCum, 0)) / NULLIF(SUM(p1.WF), 0), SUM(p1.WF * ISNULL(p0.ActualCum, 0)) / NULLIF(SUM(p1.WF), 0),
  SUM(p1.WF * ISNULL(p1.PlanCum, 0)) / NULLIF(SUM(p1.WF), 0),
  (SELECT SUM(m.Headcount) FROM cache.Manpower m WHERE m.Contractor = c.Name AND m.[Date] > MAX(s0.DataDate) AND m.[Date] <= MAX(s1.DataDate)),
  (SELECT COUNT(DISTINCT m.[Date]) FROM cache.Manpower m WHERE m.Contractor = c.Name AND m.[Date] > MAX(s0.DataDate) AND m.[Date] <= MAX(s1.DataDate)),
  (SELECT SUM(m.Headcount) FROM cache.Manpower m WHERE m.Contractor = c.Name AND m.[Date] = (SELECT MAX(x.[Date]) FROM cache.Manpower x WHERE x.Contractor = c.Name)),
  (SELECT TOP 1 CAST(k.SPI AS varchar(30)) FROM cache.SPI k WHERE k.Contractor = c.Name ORDER BY k.WeekEndDate DESC)
FROM #tr tr JOIN dim.Contractor c ON c.ContractorID = tr.cid CROSS JOIN s1 CROSS JOIN s0
JOIN fact.ActivityProgress p1 ON p1.SnapshotID = s1.SnapshotID AND p1.ActivityKey = tr.ActivityKey
LEFT JOIN fact.ActivityProgress p0 ON p0.SnapshotID = s0.SnapshotID AND p0.ActivityKey = tr.ActivityKey
WHERE tr.IsLeaf = 1 AND p1.WF > 0 GROUP BY c.Name ORDER BY SUM(p1.WF) DESC""" + NOREC)])
    out = []
    for x in P['c']:
        a1, a0, md, nd = f(x[5]), f(x[6]), f(x[8]), f(x[9])
        d1, d0 = d(x[1]), d(x[2])
        out.append({'con': s(x[0]), 'day': d1, 'day0': d0, 'scope': f(x[3]) or 0, 'n': n(x[4]), 'actual': a1, 'actual0': a0, 'plan': f(x[7]),
                    'mandays': md, 'workdays': nd, 'head': f(x[10]), 'spi': f(x[11]),
                    'gain': (a1 - a0) if a1 is not None and a0 is not None else None,
                    'cal_days': (d1 - d0).days if d1 and d0 else None})
    return out


def whatif(b, change_pct, target=None):
    """simple model: same progress per man-day as the recent weeks; headcount changed by change_pct %.
    rate/day = (gain / man-days) * headcount * (1 + change) * (work days / calendar days)"""
    res = {'ok': False}
    if not b.get('mandays'):
        res['why'] = 'no manpower in the daily reports for this contractor in the window'
        return res
    if b.get('gain') is None or not b.get('cal_days') or b['actual'] is None:
        res['why'] = 'not enough history (progress gained missing)'
        return res
    per_md = b['gain'] / b['mandays']
    head = b['head'] or (b['mandays'] / max(b['workdays'] or 1, 1))
    work_ratio = (b['workdays'] or b['cal_days']) / b['cal_days']
    remain = max(1 - b['actual'], 0)
    rate_now = per_md * head * work_ratio
    rate_new = rate_now * (1 + change_pct / 100)
    res.update(ok=True, per_md=per_md, head=head, head_new=head * (1 + change_pct / 100), remain=remain, rate_now=rate_now, rate_new=rate_new,
               work_ratio=work_ratio)
    if per_md <= 0:
        res.update(ok=False, why='no progress gained in the recent weeks - the pace gives no finish date')
        return res
    res['finish_now'] = b['day'] + dt.timedelta(days=remain / rate_now) if rate_now > 0 else None
    res['finish_new'] = b['day'] + dt.timedelta(days=remain / rate_new) if rate_new > 0 else None
    if target and target > b['day']:
        need_rate = remain / (target - b['day']).days
        res['head_needed'] = need_rate / (per_md * work_ratio)
    return res


# ------------------------------------------------------------------ 23 look-ahead (14 days)
def lookahead(days=14, start=None):
    """leaf activities planned to start or finish between start (default: today) and start + days, with contractor and actual"""
    d0 = start or dt.date.today()
    d1 = d0 + dt.timedelta(days=int(days))
    r = db.query(CON_PRE + f"""
SELECT COALESCE(c.Name, NULLIF(a.SubContractorText, ''), '(not set)'), a.ActivityID, {clean('a.ActivityName')}, a.UnitCode, dd.NameStd, a.Tag,
  CONVERT(varchar(10), a.PlanStart, 23), CONVERT(varchar(10), a.PlanFinish, 23),
  CASE WHEN a.PlanStart BETWEEN '{d0}' AND '{d1}' AND a.PlanFinish BETWEEN '{d0}' AND '{d1}' THEN 'start + finish'
       WHEN a.PlanStart BETWEEN '{d0}' AND '{d1}' THEN 'start' ELSE 'finish' END,
  CAST(p.WF AS varchar(30)), CAST(p.PlanCum AS varchar(30)), CAST(p.ActualCum AS varchar(30)), CONVERT(varchar(10), p.ActualStart, 23)
FROM dim.Activity a LEFT JOIN dim.Discipline dd ON dd.DisciplineID = a.DisciplineID JOIN #tr tr ON tr.ActivityKey = a.ActivityKey LEFT JOIN dim.Contractor c ON c.ContractorID = tr.cid
LEFT JOIN fact.ActivityProgress p ON p.SnapshotID = {LATEST} AND p.ActivityKey = a.ActivityKey
WHERE a.IsLeaf = 1 AND (a.PlanStart BETWEEN '{d0}' AND '{d1}' OR a.PlanFinish BETWEEN '{d0}' AND '{d1}')
ORDER BY 1, COALESCE(CASE WHEN a.PlanStart >= '{d0}' THEN a.PlanStart END, a.PlanFinish), 2""" + NOREC)
    usual = unit_disc_contractors()
    out = []
    for x in r:
        if s(x[0]) == '(not set)':
            g = usual.get((s(x[3]), s(x[4]).lower())) or {}
            if g:
                x[0] = '≈ ' + max(g.items(), key=lambda kv: kv[1])[0]
        act = f(x[11])
        st = 'done' if act is not None and act >= 0.9999 else ('started' if (act or 0) > 0 or s(x[12]) else 'not started')
        out.append([s(x[0]), s(x[1]), s(x[2]), s(x[3]), s(x[4]), s(x[5]), s(x[6]), s(x[7]), s(x[8]), f(x[9]), f(x[10]), act, st])
    return {'from': d0, 'to': d1, 'rows': out}


def unit_disc_contractors():
    """{(unit, discipline lower): {contractor: leaf count}} - the usual contractor of a unit + discipline (not 'unassigned')"""
    g = {}
    for u, disc, con, k in db.query(CON_PRE + """ SELECT a.UnitCode, ISNULL(dd.NameStd, ''), c.Name, COUNT(*) FROM dim.Activity a LEFT JOIN dim.Discipline dd ON dd.DisciplineID = a.DisciplineID
 JOIN #tr tr ON tr.ActivityKey = a.ActivityKey JOIN dim.Contractor c ON c.ContractorID = tr.cid
 WHERE a.IsLeaf = 1 AND a.UnitCode IS NOT NULL AND c.Code NOT IN ('PH22', 'OTHER') GROUP BY a.UnitCode, ISNULL(dd.NameStd, ''), c.Name""" + NOREC):
        g.setdefault((u, disc.lower()), {})[con] = n(k)
    return g


# ------------------------------------------------------------------ 24 holds by age
def holds_age():
    """every hold row of the 6M Phase Hold sheet over all loaded weeks: first / last week seen, age, open or closed,
    responsible = most common contractor of that unit (+ discipline) in our PMS"""
    P = multi([('h', f"""SELECT CAST(CAST(Unit AS int) AS varchar(10)), ISNULL(Disc, ''), {clean("ISNULL(Work_Package, '')")}, {clean("ISNULL(Tag, '')")},
   {clean("ISNULL(Activities, '')")}, CONVERT(varchar(10), MIN(_FileDate), 23), CONVERT(varchar(10), MAX(_FileDate), 23), COUNT(DISTINCT _FileDate),
   MAX(ISNULL(Sub_Status, '')), MAX({clean("ISNULL(Remarks, '')")})
 FROM imp.SixM_Phase_Hold_WBS WHERE _FileDate IS NOT NULL
 GROUP BY Unit, ISNULL(Disc, ''), {clean("ISNULL(Work_Package, '')")}, {clean("ISNULL(Tag, '')")}, {clean("ISNULL(Activities, '')")}"""),
               ('w', "SELECT CONVERT(varchar(10), MIN(_FileDate), 23), CONVERT(varchar(10), MAX(_FileDate), 23), COUNT(DISTINCT _FileDate) FROM imp.SixM_Phase_Hold_WBS"),
               ('c', CON_PRE + """ SELECT a.UnitCode, ISNULL(dd.NameStd, ''), c.Name, COUNT(*) FROM dim.Activity a LEFT JOIN dim.Discipline dd ON dd.DisciplineID = a.DisciplineID JOIN #tr tr ON tr.ActivityKey = a.ActivityKey
 JOIN dim.Contractor c ON c.ContractorID = tr.cid WHERE a.IsLeaf = 1 AND a.UnitCode IS NOT NULL AND c.Code NOT IN ('PH22', 'OTHER')
 GROUP BY a.UnitCode, ISNULL(dd.NameStd, ''), c.Name""" + NOREC),
               ('t', """ SELECT a.Tag, c.Name, COUNT(*) FROM dim.Activity a LEFT JOIN dim.Discipline dd ON dd.DisciplineID = a.DisciplineID JOIN #tr tr ON tr.ActivityKey = a.ActivityKey
 JOIN dim.Contractor c ON c.ContractorID = tr.cid WHERE a.IsLeaf = 1 AND a.Tag IS NOT NULL AND a.Tag <> '' AND c.Code NOT IN ('PH22', 'OTHER')
 GROUP BY a.Tag, c.Name""" + NOREC)])
    w = P['w'][0] if P['w'] else ['', '', '0']
    first, newest, nweeks = d(w[0]), d(w[1]), n(w[2])
    by_ud, by_u, by_t = {}, {}, {}
    for u, disc, con, k in P['c']:
        by_ud.setdefault((u, disc.lower()), {}).setdefault(con, 0)
        by_ud[(u, disc.lower())][con] += n(k)
        by_u.setdefault(u, {}).setdefault(con, 0)
        by_u[u][con] += n(k)
    for tag, con, k in P['t']:
        by_t.setdefault(tag.strip().lower(), {})[con] = n(k)
    best = lambda m: max(m.items(), key=lambda kv: kv[1])[0] if m else ''
    out = []
    for x in P['h']:
        unit, disc, wp, tag, act = s(x[0]), s(x[1]), s(x[2]), s(x[3]), s(x[4])
        d_first, d_last = d(x[5]), d(x[6])
        open_ = d_last == newest
        age = ((newest if open_ else d_last) - d_first).days if d_first and d_last else None
        resp = best(by_t.get(tag.strip().lower(), {}))
        how = 'tag'
        if not resp:
            m = {k: v for (u, dd), mm in by_ud.items() if u == unit and disc and (disc.lower() in dd or dd in disc.lower()) for k, v in mm.items()}
            resp, how = best(m), 'unit + discipline'
        if not resp:
            resp, how = best(by_u.get(unit, {})), 'unit'
        out.append({'unit': unit, 'disc': disc, 'wp': wp, 'tag': tag, 'act': act, 'first': s(x[5]), 'last': s(x[6]), 'weeks': n(x[7]),
                    'age': age, 'open': open_, 'sub': s(x[8]), 'remarks': s(x[9]), 'resp': resp or '(unknown)', 'how': how if resp else '',
                    'since_start': d_first == first})
    out.sort(key=lambda z: (not z['open'], -(z['age'] or 0), z['unit']))
    return {'first': s(w[0]), 'newest': s(w[1]), 'weeks': nweeks, 'rows': out}
