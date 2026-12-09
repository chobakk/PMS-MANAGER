"""Data for the contractors plugin (plugins/contractors.py, added 2026-11-24)

    scorecard()          per contractor one monthly score 0-100 (weekly SPI, daily-report delivery, MOM actions, their numbers vs ours)
    manpower_plan()      required manpower (histogram plan in imp.*, else planned progress / recent productivity) vs actual headcount
    machinery()          daily machinery per contractor: working / idle / under repair (our daily PMS + their own reports)
    letters()            letters out vs in, linked letters (doc.Link SameNumber / Mentions), waiting for a reply, age
    link_moms()          MOM text -> tags / activity IDs -> meta.DocActivityLink (own table, main DB)
    calendar()           meetings per party (MOM dates + weekly meeting folders), next expected meeting, actions due before it
    reply_draft(fid)     a Persian reply to a letter (template, no AI)

Every function costs 1-3 database round trips (each ~2 s); nothing reads files from Z:.
"""
import datetime as dt, re, statistics

from . import db
from . import docindex as DI
from . import features as F

MAIN, CNT = DI.MAIN_DB, DI.CNT_DB
TODAY = dt.date.today


def n(v):
    if v in (None, '', 'NULL'):
        return None
    try:
        return float(str(v).replace(',', ''))
    except ValueError:
        return None


def d(v):
    try:
        return dt.date.fromisoformat(str(v)[:10])
    except ValueError:
        return None


def s(v):
    return '' if v in (None, 'NULL') else str(v)


FA_PARTY = [(r'سوله', 'Soleh Iran'), (r'احداث', 'Ehdas'), (r'اکسیر', 'Exir Sanaat'), (r'فرجود|سکاف', 'Farjud-Sekaf')]


def party_of(text):
    """the library's party name (Soleh Iran, Ehdas, Farjud-Sekaf, Exir Sanaat ...) of a name / text"""
    t = (text or '').replace('_', ' ')
    p = DI.party_of(t)
    if p:
        return p
    for rx, q in FA_PARTY:
        if re.search(rx, t):
            return q
    return None


def contractors():
    """[(name in our reports, library party)] of the subcontractors with weekly SPI or manpower"""
    out = []
    for (nm,) in db.query("SELECT DISTINCT Contractor FROM cache.SPI UNION SELECT DISTINCT Contractor FROM cache.Manpower WHERE Contractor <> 'ODCC'"):
        out.append((nm, party_of(nm) or nm))
    return sorted(out)


def _months(k=12):
    t = TODAY().replace(day=1)
    out = []
    for _ in range(k):
        out.append(t)
        t = (t - dt.timedelta(days=1)).replace(day=1)
    return out[::-1]


def _month_end(m):
    nx = (m.replace(day=28) + dt.timedelta(days=4)).replace(day=1)
    return min(nx - dt.timedelta(days=1), TODAY())


def _spi_rows(q):
    """weekly SPI rows without the double weeks: (contractor, package, week, end, plan, actual, spi)"""
    seen = {}
    for c, p, w, e, pl, ac, spi in q:
        k = (c, p, w)
        if k not in seen or (e or '') > seen[k][3]:
            seen[k] = (c, p, w, e, n(pl), n(ac), n(spi))
    return sorted(seen.values(), key=lambda r: (r[0], r[3]))


def _action_rows():
    """MOM actions with a party: (party, meeting date, due, status, done date, text, meeting name, path, file id)"""
    rows = db.query(
        "SELECT ISNULL(f.Party, ''), CONVERT(varchar(10), f.DocDate, 23), CONVERT(varchar(10), a.DueDate, 23), "
        "ISNULL(s.Status, CASE WHEN a.Kind = 'info' THEN 'info' ELSE 'open' END), CONVERT(varchar(10), s.Changed, 23), "
        "LEFT(REPLACE(REPLACE(REPLACE(ISNULL(a.Responsible, '') + ' | ' + ISNULL(a.Description, ''), CHAR(9), ' '), CHAR(10), ' '), CHAR(13), ' '), 400), "
        "f.Name, f.Path, a.FileID, ISNULL(a.ItemNo, ''), ISNULL(f.Category, '') + '/' + ISNULL(f.SubCategory, '') "
        "FROM doc.MomAction a JOIN doc.Files f ON f.FileID = a.FileID "
        "LEFT JOIN doc.ActionStatus s ON s.FileID = a.FileID AND s.TableNo = a.TableNo AND s.RowNo = a.RowNo "
        "WHERE f.Missing = 0 AND a.Kind <> 'none'", database=MAIN)
    out, seen = [], {}
    for p, md, due, st, done, txt, name, path, fid, item, cat in sorted(rows, key=lambda r: r[1], reverse=True):
        k = (' '.join(txt.split()), due)
        if k in seen:                       # the same action in a copy of the MOM (docx + pdf, "(002)" ...): once, newest meeting
            continue
        seen[k] = 1
        party = party_of(p) if p else None
        party = party or party_of(txt) or party_of(name)
        out.append({'party': party, 'meeting': d(md), 'due': d(due), 'status': st, 'done': d(done), 'text': txt, 'name': name,
                    'path': path, 'fid': int(fid), 'item': item, 'weekly': cat.startswith('WeeklyReport')})
    return out


# ------------------------------------------------------------------ 19 scorecard
WEIGHTS = {'spi': 40, 'delivery': 25, 'actions': 20, 'gap': 15}


def scorecard(months=12):
    """{'months': [...], 'rows': {contractor: [{month, parts..., score}]}, 'party': {contractor: party}}"""
    ms = _months(months)
    m0 = ms[0].isoformat()
    main = db.query(
        "SELECT 'spi', Contractor, Package, WeekLabel, CONVERT(varchar(10), WeekEndDate, 23), CAST(PlanValue AS varchar(30)), "
        f"CAST(ActualValue AS varchar(30)), CAST(SPI AS varchar(30)) FROM cache.SPI WHERE WeekEndDate >= '{m0}' "
        "UNION ALL SELECT 'mp', Contractor, '', '', CONVERT(varchar(10), [Date], 23), CAST(SUM(Headcount) AS varchar(30)), '', '' "
        f"FROM cache.Manpower WHERE [Date] >= '{m0}' AND Contractor <> 'ODCC' GROUP BY Contractor, [Date]", database=MAIN)
    cnt = db.query(
        "SELECT 'f', Party, CONVERT(varchar(10), DocDate, 23), CAST(SUM(CASE WHEN Ext IN ('.xlsx','.xlsm','.xlsb','.xls') THEN 1 ELSE 0 END) AS varchar(9)), "
        "CAST(SUM(CASE WHEN Ext = '.pdf' THEN 1 ELSE 0 END) AS varchar(9)) FROM doc.Files WHERE Missing = 0 AND Category = 'ContractorDaily' "
        f"AND DateSource IN {F.GOOD_DATE} AND Party IS NOT NULL GROUP BY Party, DocDate "
        + ("UNION ALL SELECT 'own', Party, CONVERT(varchar(10), ReportDate, 23), CAST(ManpowerToday AS varchar(30)), '' FROM cnt.vDaily "
           f"WHERE ReportDate >= '{m0}' AND ManpowerToday IS NOT NULL" if _has('cnt.vDaily', CNT) else ''), database=CNT)
    acts = _action_rows()
    names = sorted({r[1] for r in main})
    party = {c: party_of(c) or c for c in names}
    spi = _spi_rows([r[1:] for r in main if r[0] == 'spi'])
    mp = {(r[1], r[4]): n(r[5]) for r in main if r[0] == 'mp'}
    files, own = {}, {}
    for r in cnt:
        if r[0] == 'f':
            files.setdefault(r[1], {})[d(r[2])] = (int(r[3]), int(r[4]))
        else:
            own[(r[1], r[2])] = n(r[3])
    out = {}
    for c in names:
        p = party[c]
        days = files.get(p, {})
        series = len(days) >= 20
        first = min(days) if days else None
        last = max(days) if days else None
        pa = [a for a in acts if a['party'] == p]
        rows = []
        for m in ms:
            me = _month_end(m)
            ym = m.isoformat()[:7]
            # SPI: weeks that end in the month
            w = [x[6] for x in spi if x[0] == c and x[3][:7] == ym and x[6] is not None]
            spi_avg = sum(w) / len(w) if w else None
            sc_spi = None if spi_avg is None else max(0.0, min(spi_avg, 1.0)) * 100
            # delivery: working days (not Friday) from their first report to the month end
            exp = miss = part = 0
            if series:
                x = max(m, first)
                while x <= min(me, last):
                    if x.weekday() != 4:
                        exp += 1
                        xl, pdf = days.get(x, (0, 0))
                        if not (xl or pdf):
                            miss += 1
                        elif not (xl and pdf):
                            part += 1
                    x += dt.timedelta(days=1)
            sc_del = 100 * (1 - (miss + 0.5 * part) / exp) if exp else None
            # MOM actions open / overdue at the month end
            opn = [a for a in pa if a['meeting'] and a['meeting'] <= me and a['status'] != 'info'
                   and not (a['status'] == 'done' and (a['done'] or me) <= me)]
            ovd = [a for a in opn if a['due'] and a['due'] < me]
            had = any(a['meeting'] and a['meeting'] <= me for a in pa)
            sc_act = (100 * (1 - len(ovd) / len(opn)) if opn else 100.0) if had else None
            # their manpower vs ours on the same days
            diffs = []
            for (op, day), v in own.items():
                if op == p and day[:7] == ym and v is not None and mp.get((c, day)):
                    diffs.append(abs(v - mp[(c, day)]) / mp[(c, day)])
            gap = sum(diffs) / len(diffs) if diffs else None
            sc_gap = None if gap is None else max(0.0, 100 - gap * 200)
            parts = {'spi': sc_spi, 'delivery': sc_del, 'actions': sc_act, 'gap': sc_gap}
            if sc_spi is None and sc_del is None and sc_gap is None:
                parts['actions'] = None          # actions alone (a contractor that stopped reporting) are no score
            wsum = sum(WEIGHTS[k] for k, v in parts.items() if v is not None)
            score = sum(WEIGHTS[k] * v for k, v in parts.items() if v is not None) / wsum if wsum else None
            rows.append({'month': m, 'score': score, **{'sc_' + k: v for k, v in parts.items()}, 'spi': spi_avg, 'weeks': len(w),
                         'expected': exp, 'missing': miss, 'partial': part, 'open': len(opn), 'overdue': len(ovd),
                         'gap': gap, 'gap_days': len(diffs)})
        out[c] = rows
    return {'months': ms, 'rows': out, 'party': party}


def _has(obj, database=MAIN):
    try:
        return db.query(f"SELECT CASE WHEN OBJECT_ID('{obj}') IS NULL THEN 0 ELSE 1 END", database=database)[0][0] == '1'
    except Exception:
        return False


# ------------------------------------------------------------------ 20 manpower plan vs actual
def _histogram_plans():
    """{party: (source, [(month start, planned headcount)])} from imported histogram sheets (newest file per party)"""
    tabs = db.query("SELECT t.name, c.name FROM sys.tables t JOIN sys.columns c ON c.object_id = t.object_id AND c.column_id = 7 "
                    "WHERE t.schema_id = SCHEMA_ID('imp') AND t.name LIKE '%histog%'", database=MAIN)
    names = {t for t, c in tabs}
    parts = []
    for t, col in tabs:
        if t.endswith('__ByDate') and t[:-8] in names:
            base = t[:-8]
            parts.append(f"SELECT '{t}', b._SourceFile, CONVERT(varchar(10), b._FileDate, 23), CONVERT(varchar(10), x.[Date], 23), "
                         f"CAST(x.Value AS varchar(30)) FROM imp.[{t}] x JOIN imp.[{base}] b ON b._ImportID = x._ImportID AND b._RowNo = x._RowNo "
                         f"WHERE LTRIM(RTRIM(CAST(b.[{dict(tabs)[base]}] AS nvarchar(50)))) = 'Plan' AND x.Value IS NOT NULL")
    best = {}
    for t, src, fd, day, v in (db.query(' UNION ALL '.join(parts), database=MAIN) if parts else []):
        p = party_of(t)
        if not p:
            continue
        cur = best.get(p)
        if cur is None or fd > cur[1]:
            best[p] = [src, fd, {}]
        if best[p][1] == fd:
            best[p][2][d(day)] = n(v)
    return {p: (f'{src} ({fd})', sorted(v.items())) for p, (src, fd, v) in best.items()}


def manpower_plan(weeks=26):
    since = (TODAY() - dt.timedelta(days=7 * weeks + 60)).isoformat()
    rows = db.query(
        "SELECT 'spi', Contractor, Package, WeekLabel, CONVERT(varchar(10), WeekEndDate, 23), CAST(PlanValue AS varchar(30)), "
        f"CAST(ActualValue AS varchar(30)), CAST(SPI AS varchar(30)) FROM cache.SPI WHERE WeekEndDate >= '{since}' "
        "UNION ALL SELECT 'mp', Contractor, '', '', CONVERT(varchar(10), [Date], 23), CAST(SUM(Headcount) AS varchar(30)), '', '' "
        f"FROM cache.Manpower WHERE [Date] >= '{since}' AND Contractor <> 'ODCC' GROUP BY Contractor, [Date]", database=MAIN)
    try:
        hist = _histogram_plans()
    except Exception:
        hist = {}
    spi = _spi_rows([r[1:] for r in rows if r[0] == 'spi'])
    mp = {}
    for r in rows:
        if r[0] == 'mp':
            mp.setdefault(r[1], {})[d(r[4])] = n(r[5]) or 0
    out = {}
    today = TODAY()
    for c in sorted(mp):
        days = mp[c]
        # weeks: the SPI week ends, else Fridays
        wk = {}
        for x in spi:
            if x[0] == c:
                e = d(x[3])
                a = wk.setdefault(e, [0.0, 0.0])
                a[0] += x[4] or 0
                a[1] += x[5] or 0
        if not wk:
            e = today - dt.timedelta(days=(today.weekday() - 4) % 7)
            wk = {e - dt.timedelta(days=7 * i): [None, None] for i in range(weeks)}
        ends = sorted(wk)[-weeks:]
        p = party_of(c) or c
        hp = hist.get(p)
        lst = []
        for i, e in enumerate(ends):
            ds = [days[x] for x in days if e - dt.timedelta(days=6) <= x <= e]
            actual = sum(ds) / len(ds) if ds else None
            plan_h = None
            if hp:
                for m, v in hp[1]:
                    if m <= e:
                        plan_h = v
            # productivity of the 4 weeks before: progress gained per man-day
            prev = [x for x in sorted(wk) if x < e][-4:]
            gain = sum(wk[x][1] or 0 for x in prev)
            md = sum(v for x, v in days.items() if prev and prev[0] - dt.timedelta(days=6) <= x <= prev[-1])
            need = None
            if wk[e][0] is not None and gain > 0 and md > 0 and ds:
                need = wk[e][0] / (gain / md) / len(ds)
            lst.append({'end': e, 'actual': actual, 'plan': plan_h, 'need': need, 'plan_gain': wk[e][0], 'actual_gain': wk[e][1],
                        'days': len(ds)})
        out[c] = {'weeks': lst, 'source': hp[0] if hp else 'estimate: planned progress / productivity of the 4 weeks before',
                  'months': hp[1] if hp else []}
    return out


# ------------------------------------------------------------------ 21 machinery
STATUS = {'D': 'Day', 'N': 'Night', 'I': 'Idle', 'R': 'Repair'}


def machinery(days=60):
    k0 = int((TODAY() - dt.timedelta(days=days)).strftime('%Y%m%d'))
    ours = db.query(
        "SELECT c.Name, CAST(m.DateKey AS varchar(8)), m.Status, CAST(SUM(m.Qty) AS varchar(30)) FROM fact.Machinery m "
        "JOIN (SELECT DateKey, MAX(SnapshotID) s FROM fact.Machinery GROUP BY DateKey) x ON x.DateKey = m.DateKey AND x.s = m.SnapshotID "
        f"JOIN dim.Contractor c ON c.ContractorID = m.ContractorID WHERE m.DateKey >= {k0} GROUP BY c.Name, m.DateKey, m.Status", database=MAIN)
    out = {}
    for c, k, st, q in ours:
        day = dt.date(int(k[:4]), int(k[4:6]), int(k[6:]))
        r = out.setdefault((c, day, 'our daily PMS'), {'Day': 0, 'Night': 0, 'Idle': 0, 'Repair': 0})
        r[STATUS.get(st, st)] = r.get(STATUS.get(st, st), 0) + (n(q) or 0)
    if _has('cnt.vMachineryDaily', CNT):
        k1 = (TODAY() - dt.timedelta(days=days + 120)).isoformat()
        for p, day, tot, idle, rep, dc in db.query(
                "SELECT Party, CONVERT(varchar(10), ReportDate, 23), CAST(SUM(ISNULL(Total, 0)) AS varchar(30)), CAST(SUM(ISNULL(Idle, 0)) AS varchar(30)), "
                "CAST(SUM(ISNULL(Repair, 0)) AS varchar(30)), CAST(SUM(ISNULL(DayCnt, 0)) AS varchar(30)) FROM cnt.vMachineryDaily "
                f"WHERE ReportDate >= '{k1}' GROUP BY Party, ReportDate", database=CNT):
            out[(p, d(day), 'their daily report')] = {'Day': n(dc) or 0, 'Night': 0, 'Idle': n(idle) or 0, 'Repair': n(rep) or 0,
                                                      'Total': n(tot) or 0}
    rows = []
    for (c, day, src), v in out.items():
        tot = v.get('Total') or (v['Day'] + v['Idle'] + v['Repair'])
        bad = v['Idle'] + v['Repair']
        rows.append({'contractor': c, 'day': day, 'source': src, 'machines': tot, 'day_shift': v['Day'], 'night': v['Night'],
                     'idle': v['Idle'], 'repair': v['Repair'], 'share': bad / tot if tot else None})
    rows.sort(key=lambda r: (r['day'], r['contractor']), reverse=True)
    return rows


def machinery_detail(contractor, day):
    k = day.strftime('%Y%m%d')
    return [[s(v) for v in r] for r in db.query(
        "SELECT ISNULL(dm.MachineName, m.MachineCode), ISNULL(dm.Class, ''), "
        + ', '.join(f"CAST(SUM(CASE WHEN m.Status = '{c}' THEN m.Qty ELSE 0 END) AS varchar(30))" for c in 'DNIR') +
        " FROM fact.Machinery m JOIN dim.Contractor c ON c.ContractorID = m.ContractorID "
        f"LEFT JOIN dim.Machine dm ON dm.MachineCode = m.MachineCode WHERE m.DateKey = {k} AND c.Name = {db.lit(contractor)} "
        f"AND m.SnapshotID = (SELECT MAX(SnapshotID) FROM fact.Machinery WHERE DateKey = {k}) "
        "GROUP BY ISNULL(dm.MachineName, m.MachineCode), ISNULL(dm.Class, '') ORDER BY 2, 1", database=MAIN)]


# ------------------------------------------------------------------ 25 letters
OUT_NO = re.compile(r'^(1071-|EX-\d|ODCC|CSM)', re.I)
IN_NO = re.compile(r'^(L-|\d{3,5}$)', re.I)
CLIENT_NO = re.compile(r'^0\d{5}$')


def subject(name):
    t = base = re.sub(r'\.(pdf|docx?|msg|xlsx?|pptx?)$', '', name or '', flags=re.I)
    t = re.sub(r'^(RE\s+)?(PDF_)?', '', t, flags=re.I)
    t = re.sub(r'^[\w./-]*\d[\w./-]*\s*(cc)?\s*-\s*', '', t)
    t = re.sub(r'\s*(به شماره|پیوست نامه شماره)\s*-?\s*[\w./-]+\s*$', '', t)
    return t.strip(' -_') or base


def direction(no, name):
    nm = name or ''
    if re.match(r'^\s*RE\s', nm, re.I) or 'پاسخ' in nm:
        return 'reply'
    if no and CLIENT_NO.match(no):
        return 'in (client)'
    if (no and OUT_NO.match(no)) or ' cc ' in f' {nm} ' or re.search(r'اخطار|ابلاغ', nm):
        return 'out'
    if (no and IN_NO.match(no)) or re.search(r'ارسال|اعلام', nm):
        return 'in'
    return '?'


def letters():
    rows = db.query(
        "SELECT 'L', CAST(f.FileID AS varchar(12)), ISNULL(f.Party, ''), ISNULL(f.DocNo, ''), CONVERT(varchar(10), f.DocDate, 23), f.Name, f.Path, '', '' "
        "FROM doc.Files f WHERE f.Missing = 0 AND f.Category = 'Letter' "
        "UNION ALL SELECT 'K', CAST(l.FileID AS varchar(12)), ISNULL(b.Party, ''), ISNULL(b.DocNo, ''), CONVERT(varchar(10), b.DocDate, 23), b.Name, b.Path, "
        "l.Kind, ISNULL(b.Category, '') FROM doc.Link l JOIN doc.Files a ON a.FileID = l.FileID JOIN doc.Files b ON b.FileID = l.ToFileID "
        "WHERE a.Category = 'Letter' AND a.Missing = 0 AND b.Missing = 0 AND l.Kind IN ('SameNumber', 'Mentions')", database=MAIN)
    files = {}
    links = {}
    for k, fid, party, no, day, name, path, kind, cat in rows:
        if k == 'L':
            files[int(fid)] = {'fid': int(fid), 'party': party, 'no': no, 'day': d(day), 'name': name, 'path': path}
        else:
            links.setdefault(int(fid), []).append({'party': party, 'no': no, 'day': d(day), 'name': name, 'path': path, 'kind': kind, 'cat': cat})
    groups = {}
    for f in files.values():
        key = (f['party'], f['no']) if f['no'] else ('#', f['fid'])
        groups.setdefault(key, []).append(f)
    out = []
    today = TODAY()
    for key, fs in groups.items():
        fs.sort(key=lambda x: (x['day'] or dt.date.min, 'پیوست' in x['name'], x['fid']))
        main = next((x for x in fs if 'پیوست' not in x['name'] and x['name'].lower().endswith('.pdf')), fs[0])
        dirs = [direction(x['no'], x['name']) for x in fs]
        dr = 'reply' if 'reply' in dirs and len(set(dirs)) > 1 else next((x for x in dirs if x != '?'), '?')
        rel = []
        for x in fs:
            for l in links.get(x['fid'], []):
                if l['path'] not in {y['path'] for y in fs} and l['path'] not in {r['path'] for r in rel}:
                    rel.append(l)
        later = [r for r in rel if r['day'] and main['day'] and r['day'] >= main['day']]
        replied = any(direction(r['no'], r['name']) in ('reply', 'out' if dr.startswith('in') else 'in') or r['cat'] == 'MOM' for r in later) \
            or 'reply' in dirs and len(fs) > 1
        out.append({'fid': main['fid'], 'party': main['party'] or '(no party)', 'no': main['no'], 'day': main['day'], 'subject': subject(main['name']),
                    'name': main['name'], 'path': main['path'], 'dir': dr, 'files': len(fs), 'related': rel, 'replied': replied,
                    'age': (today - main['day']).days if main['day'] else None})
    out.sort(key=lambda r: r['day'] or dt.date.min, reverse=True)
    return out


# ------------------------------------------------------------------ 26 MOM -> activities / tags
TAG_RX = re.compile(r'(?<![A-Z0-9])([A-Z]{1,4})\s?-\s?(\d{3,6})((?:\s?[A-Z](?![A-Za-z]))(?:\s?/\s?[A-Z](?![A-Za-z]))*)?')
ACT_RX = re.compile(r'\bO\.\d\.[A-Z]{2}\.[A-Za-z0-9.]*[A-Za-z0-9]')
MOM_FILTER = ("f.Missing = 0 AND (f.Category = 'MOM' OR f.SubCategory = 'MOM' OR f.FileID IN (SELECT FileID FROM doc.MomAction) "
              "OR f.Name LIKE N'%صورت%جلسه%' OR f.Name LIKE N'%صورتجلسه%')")


def norm_tag(t):
    return re.sub(r'[\s\-_/.]', '', (t or '').upper())


def ensure_link_table():
    db.query("IF SCHEMA_ID('meta') IS NULL EXEC('CREATE SCHEMA meta'); "
             "IF OBJECT_ID('meta.DocActivityLink') IS NULL CREATE TABLE meta.DocActivityLink (FileID int NOT NULL, ActivityKey int NULL, "
             "TagKey nvarchar(100) NULL, How nvarchar(40) NOT NULL, Detail nvarchar(300) NULL, Found datetime2 NOT NULL DEFAULT SYSDATETIME()); "
             "IF OBJECT_ID('meta.DocActivityScan') IS NULL CREATE TABLE meta.DocActivityScan (FileID int NOT NULL PRIMARY KEY, Links int NOT NULL, "
             "Scanned datetime2 NOT NULL DEFAULT SYSDATETIME());", database=MAIN)


def link_moms(full=False, log=lambda m: None):
    """scan MOM files (name, text, action items) for tags and activity IDs -> meta.DocActivityLink; returns (files, links)"""
    ensure_link_table()
    new = '' if full else ' AND f.FileID NOT IN (SELECT FileID FROM meta.DocActivityScan)'
    clean = lambda c: f"REPLACE(REPLACE(REPLACE({c}, CHAR(9), ' '), CHAR(10), ' '), CHAR(13), ' ')"
    rows = db.query(
        f"SELECT 'N', CAST(f.FileID AS varchar(12)), {clean('f.Name')} FROM doc.Files f WHERE {MOM_FILTER}{new} "
        f"UNION ALL SELECT 'T', CAST(t.FileID AS varchar(12)), {clean('t.Text')} FROM doc.Text t JOIN doc.Files f ON f.FileID = t.FileID WHERE {MOM_FILTER}{new} "
        f"UNION ALL SELECT 'A', CAST(a.FileID AS varchar(12)), {clean("ISNULL(a.Description, '')")} "
        f"FROM doc.MomAction a JOIN doc.Files f ON f.FileID = a.FileID WHERE {MOM_FILTER}{new} "
        "UNION ALL SELECT 'D', CAST(ActivityKey AS varchar(12)), ISNULL(ActivityID, '') + CHAR(31) + ISNULL(Tag, '') FROM dim.Activity", database=MAIN)
    acts, tags, base = {}, {}, {}
    texts = {}
    for k, key, txt in rows:
        if k == 'D':
            aid, tag = (txt.split('\x1f') + [''])[:2]
            if aid:
                acts[aid.upper()] = int(key)
            if tag and re.search(r'\d{3}', tag):
                tags.setdefault(norm_tag(tag), tag)
                m = TAG_RX.search(tag.upper())
                if m:
                    base.setdefault(m.group(1) + m.group(2), set()).add(tag)
        else:
            texts.setdefault(int(key), []).append((k, txt))
    found = []
    for fid, parts in texts.items():
        seen = set()
        for k, txt in parts:
            src = {'N': 'file name', 'T': 'text', 'A': 'action item'}[k]
            up = txt.upper()
            for m in ACT_RX.finditer(up):
                a = m.group(0).rstrip('.')
                if a in acts and ('A', a) not in seen:
                    seen.add(('A', a))
                    found.append((fid, acts[a], None, f'activity ID in {src}', txt[max(0, m.start() - 60):m.end() + 60]))
            for m in TAG_RX.finditer(up):
                full_ = norm_tag(m.group(0))
                hits = [tags[full_]] if full_ in tags else sorted(base.get(m.group(1) + m.group(2), ()))
                how = f'tag in {src}' if full_ in tags else f'tag family in {src}'
                for t in hits[:8]:
                    if ('T', t) not in seen:
                        seen.add(('T', t))
                        found.append((fid, None, t, how, txt[max(0, m.start() - 60):m.end() + 60]))
    ids = sorted(texts) if texts else []
    sql = []
    if full:
        sql.append('DELETE meta.DocActivityLink; DELETE meta.DocActivityScan;')
    elif ids:
        sql.append(f"DELETE meta.DocActivityLink WHERE FileID IN ({','.join(map(str, ids))});")
    for i in range(0, len(found), 500):
        vals = ','.join(f"({fid}, {ak if ak else 'NULL'}, {db.lit(t)}, {db.lit(h)}, {db.lit(dt_[:300])})" for fid, ak, t, h, dt_ in found[i:i + 500])
        sql.append(f'INSERT meta.DocActivityLink (FileID, ActivityKey, TagKey, How, Detail) VALUES {vals};')
    cnt = {}
    for x in found:
        cnt[x[0]] = cnt.get(x[0], 0) + 1
    for i in range(0, len(ids), 500):
        vals = ','.join(f'({f}, {cnt.get(f, 0)})' for f in ids[i:i + 500])
        sql.append(f"MERGE meta.DocActivityScan t USING (VALUES {vals}) s (FileID, Links) ON t.FileID = s.FileID "
                   "WHEN MATCHED THEN UPDATE SET Links = s.Links, Scanned = SYSDATETIME() WHEN NOT MATCHED THEN INSERT (FileID, Links) VALUES (s.FileID, s.Links);")
    if sql:
        db.query('\n'.join(sql), database=MAIN)
    log(f'MOM ↔ activities: {len(ids)} MOM file(s) scanned, {len(found)} link(s) to tags / activities')
    return len(ids), len(found)


def mom_links():
    ensure_link_table()
    return [[s(v) for v in r] for r in db.query(
        "SELECT CONVERT(varchar(10), f.DocDate, 23), ISNULL(f.Party, ''), f.Name, l.How, ISNULL(l.TagKey, ''), ISNULL(a.ActivityID, ''), "
        "ISNULL(a.ActivityName, ''), ISNULL(l.Detail, ''), f.Path, CAST(l.FileID AS varchar(12)), "
        "CAST(ISNULL((SELECT COUNT(*) FROM dim.Activity x WHERE x.Tag = l.TagKey), 0) AS varchar(9)) "
        "FROM meta.DocActivityLink l JOIN doc.Files f ON f.FileID = l.FileID LEFT JOIN dim.Activity a ON a.ActivityKey = l.ActivityKey "
        "ORDER BY f.DocDate DESC, f.Name, l.TagKey", database=MAIN)]


def mom_scan_info():
    ensure_link_table()
    r = db.query(f"SELECT (SELECT COUNT(*) FROM doc.Files f WHERE {MOM_FILTER}), (SELECT COUNT(*) FROM meta.DocActivityScan), "
                 "(SELECT COUNT(*) FROM meta.DocActivityLink), CONVERT(varchar(16), (SELECT MAX(Scanned) FROM meta.DocActivityScan), 120)", database=MAIN)
    return r[0]


# ------------------------------------------------------------------ 27 meeting calendar
WEEKLY = 'Weekly meeting (all)'


def calendar():
    rows = db.query(
        "SELECT DISTINCT 'M', ISNULL(Party, ''), CONVERT(varchar(10), DocDate, 23) FROM doc.Files WHERE Missing = 0 AND Category = 'MOM' AND DocDate IS NOT NULL "
        "UNION SELECT DISTINCT 'X', '', CONVERT(varchar(10), DocDate, 23) FROM doc.Files WHERE Missing = 0 AND Category = 'WeeklyReport' "
        "AND SubCategory = 'MOM' AND Name LIKE N'%هفتگی%' AND DocDate IS NOT NULL AND DateSource IN ('name', 'by number') "
        "UNION SELECT DISTINCT 'W', SUBSTRING(Folder, CHARINDEX('Weekly Meeting', Folder), 25), '' FROM doc.Files "
        "WHERE Missing = 0 AND Folder LIKE '%7-Weekly Report\\Weekly Meeting%'", database=MAIN)
    meet = {}
    for k, p, day in rows:
        if k == 'X':
            meet.setdefault(WEEKLY, set()).add(d(day))
        elif k == 'M':
            meet.setdefault(party_of(p) or p or '(no party)', set()).add(d(day))
        else:
            m = re.search(r'(\d{4})\.(\d{1,2})\.(\d{1,2})', p)
            if m:
                try:
                    meet.setdefault(WEEKLY, set()).add(dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))))
                except ValueError:
                    pass
    acts = [a for a in _action_rows() if a['status'] == 'open']
    today = TODAY()
    out = []
    for p, ds in meet.items():
        ds = sorted(x for x in ds if x)
        if not ds:
            continue
        tail = ds[-9:]
        gaps = [(b - a).days for a, b in zip(tail, tail[1:]) if (b - a).days > 0]
        step = int(statistics.median(gaps)) if gaps else (7 if p == WEEKLY else None)
        last = ds[-1]
        nxt = None
        if step and (today - last).days <= max(60, 3 * step):
            nxt = last + dt.timedelta(days=step)
            while nxt < today:
                nxt += dt.timedelta(days=step)
        mine = [a for a in acts if (a['weekly'] if p == WEEKLY else a['party'] == p)]
        due = [a for a in mine if a['due'] and nxt and a['due'] <= nxt]
        out.append({'party': p, 'meetings': len(ds), 'first': ds[0], 'last': last, 'step': step, 'next': nxt,
                    'recent': [x for x in ds if (today - x).days <= 45], 'open': mine, 'due': due,
                    'overdue': [a for a in mine if a['due'] and a['due'] < today]})
    out.sort(key=lambda r: (r['next'] is None, r['next'] or dt.date.max, r['party']))
    return out


# ------------------------------------------------------------------ 17 reply draft
def reply_draft(fid):
    from app_tools import jalali
    L = next((x for x in letters() if x['fid'] == int(fid)), None)
    if L is None:
        r = db.query(f"SELECT ISNULL(Party, ''), ISNULL(DocNo, ''), CONVERT(varchar(10), DocDate, 23), Name FROM doc.Files WHERE FileID = {int(fid)}", database=MAIN)
        if not r:
            return 'نامه پیدا نشد.'
        p, no, day, name = r[0]
        L = {'party': p, 'no': no, 'day': d(day), 'subject': subject(name), 'related': [], 'name': name}
    party = L['party'] if L['party'] not in ('', '(no party)') else ''
    q = db.query(
        f"SELECT TOP 5 ISNULL(DocNo, ''), CONVERT(varchar(10), DocDate, 23), Name FROM doc.Files WHERE Missing = 0 AND Category = 'Letter' "
        f"AND Party = {db.lit(party)} AND DocDate < {db.lit(L['day'] or TODAY())} ORDER BY DocDate DESC", database=MAIN) if party else []
    acts = [a for a in _action_rows() if a['status'] == 'open' and party and a['party'] == party]
    try:
        gaps = [g for g in F.gaps(party, TODAY() - dt.timedelta(days=30), TODAY()) if g[3] == 'no report'] if party else []
    except Exception:
        gaps = []
    jd = jalali(L['day']) if L.get('day') else ''
    no = L['no'] or '-'
    out = [f"به: شرکت {party or '...'}", f'تاریخ: {jalali(TODAY())}', f"موضوع: پاسخ به نامه شماره {no} مورخ {jd} - {L['subject']}", '',
           'با سلام و احترام،', '',
           f"عطف به نامه شماره {no} مورخ {jd} با موضوع «{L['subject']}»، به استحضار می‌رساند:", '',
           '۱- موضوع نامه در واحد برنامه‌ریزی و کنترل پروژه بررسی گردید و نظر این واحد به شرح زیر اعلام می‌گردد:',
           '   ........................................................................', '']
    i = 2
    rel = [(r['no'], r['day'], r['name']) for r in L.get('related', [])] + [(x[0], d(x[1]), x[2]) for x in q]
    rel = [x for x in rel if not (L['no'] and x[0] == L['no'])]
    if rel:
        out.append(f'{_fa(i)}- سوابق مرتبط با این موضوع:')
        seen = set()
        for rno, rday, rname in rel[:8]:
            k = (rno, rname)
            if k in seen:
                continue
            seen.add(k)
            out.append(f"   - {('نامه / صورتجلسه شماره ' + rno) if rno else subject(rname)} مورخ {jalali(rday) if rday else '-'}"
                       + (f' ({subject(rname)})' if rno else ''))
        out.append('')
        i += 1
    if acts:
        today = TODAY()
        out.append(f'{_fa(i)}- اقدامات باز صورت‌جلسات که مسئولیت آن با آن شرکت است:')
        for a in sorted(acts, key=lambda a: a['due'] or dt.date.max)[:12]:
            late = ' (سررسید گذشته)' if a['due'] and a['due'] < today else ''
            txt = a['text'].split(' | ', 1)[-1][:180]
            out.append(f"   - {txt} - سررسید: {jalali(a['due']) if a['due'] else 'نامشخص'}{late}")
        out.append('')
        i += 1
    if gaps:
        out.append(f'{_fa(i)}- گزارش روزانه روزهای زیر تاکنون دریافت نشده است:')
        out.append('   ' + '، '.join(jalali(g[0]) for g in sorted(gaps)[:20]))
        out.append('')
        i += 1
    out += ['خواهشمند است دستور فرمایید ضمن بررسی موارد فوق، نتیجه و مستندات مربوطه به این واحد ارسال گردد.', '', 'با تشکر',
            'واحد برنامه‌ریزی و کنترل پروژه']
    return '\n'.join(out)


def _fa(k):
    return str(k).translate(str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹'))
