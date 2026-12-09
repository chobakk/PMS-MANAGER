"""
Export from the DATABASE into the project's own file formats (templates) - for one date or every date of a range.
(added 2026-11-11 at the user's request: "don't give it from Z:, I want my database to do it, an Excel with the template
formats, from a time to time or a specific date")

Templates: D:\\CLAUDE\\PMS MANAGER Importer\\Templates  - one file per kind, your own layout (sheets, formats, formulas, macros).
  If a kind has no template yet, the newest file of that kind that was loaded is copied there ONCE as the template.
  You can replace it with your own blank copy: the name only has to start with the kind (e.g. "Daily PMS template.xlsm").
Values: always from the database (never from Z:). Written by the Excel installed on this PC (macros off), so the file
  keeps every format and formula. Only cells that hold a VALUE in the template get the database value; every cell
  with a FORMULA stays a formula and Excel recalculates it. The database figures are also in the 'DB ...' sheets.
  - Daily PMS: Cov-P!R7 (report date) + PMS-Overall per Activity ID: W.V, W.F, Up to Last / Today / Up to Now Plan% and
    Actual%, Actual Start / Finish (columns found by their header text, like the loader). Database sheets for manpower,
    machinery, narrative and checks of that day are added at the end ("DB ...").
  - Mobilization: Final Replan per building + activity: W.F, plan %, actual %.
  - Weekly EHD / FRJ / SOI, Cost, 6 Month Plan: their layouts differ per contractor / sheet, so they come as a database
    workbook with the same sheets and columns (app_tools.rebuild_sheets / 6M sheets).

    python -I template_export.py 1405.08.15 [--to 1405.08.18] [--kinds DailyPMS,Mobilization] [--out folder]
"""
import argparse, datetime as dt, json, os, re, shutil, subprocess, sys, tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from ppc import db  # noqa: E402
from ppc.xlsx import Workbook  # noqa: E402
from ppc.parsers import Header, txt  # noqa: E402
from ppc.dates import from_serial  # noqa: E402
import app_tools as T  # noqa: E402

BASE = r'D:\CLAUDE\PMS MANAGER Importer' if os.path.isdir(r'D:\CLAUDE') else os.path.join(HERE, 'loads')
from ppc import phase as _phase  # noqa: E402
TEMPLATES = os.path.join(BASE, 'Templates') if not _phase.IS_P1 else os.path.join(BASE, 'Templates', 'Phase 1')
EXPORTS = os.path.join(BASE, 'Exports')
LABEL = dict(T.EXPORT_KINDS)
EPOCH = dt.datetime(1899, 12, 30)
NOWIN = 0x08000000


def readable(path, tmp):
    """an .xlsx/.xlsm the reader can open: an .xlsb is converted (Excel, macros off) into tmp first"""
    if not path.lower().endswith('.xlsb'):
        return path
    from ppc import docs
    loc = os.path.join(tmp, 'src.xlsb')
    shutil.copy2(path, loc)
    return docs.office_convert(loc)


def serial(d):
    if not d or d in ('NULL', ''):
        return None
    x = dt.datetime.fromisoformat(d[:19]) if isinstance(d, str) else dt.datetime.combine(d, dt.time())
    return (x - EPOCH).total_seconds() / 86400


# ------------------------------------------------------------------ templates IN the database (tpl schema, 2026-11-11)
def _sheets_of(z):
    """[(no, name, part name, state)] from workbook.xml + its rels"""
    wbx = z.read('xl/workbook.xml').decode('utf-8', 'replace')
    rels = z.read('xl/_rels/workbook.xml.rels').decode('utf-8', 'replace')
    rmap = {}
    for m in re.finditer(r'<Relationship\b[^>]*>', rels):
        t = m.group(0)
        i, g = re.search(r'Id="([^"]+)"', t), re.search(r'Target="([^"]+)"', t)
        if i and g:
            tgt = g.group(1)
            rmap[i.group(1)] = tgt.lstrip('/') if tgt.startswith('/') else 'xl/' + tgt
    out = []
    for n, m in enumerate(re.finditer(r'<sheet\b[^>]*/?>', wbx), 1):
        t = m.group(0)
        name = re.search(r'name="([^"]*)"', t).group(1)
        rid = re.search(r'r:id="([^"]+)"', t) or re.search(r'id="([^"]+)"', t)
        st = re.search(r'state="([^"]+)"', t)
        out.append((n, name.replace('&amp;', '&'), rmap.get(rid.group(1), ''), st.group(1) if st else 'visible'))
    return out


_CELL = re.compile(rb'<c r="([A-Z]+[0-9]+)"[^>]*?(?:/>|>(.*?)</c>)', re.S)
_F = re.compile(rb'<f\b([^>]*?)(?:/>|>(.*?)</f>)', re.S)


def store_template(path, kind, name=None, log=print, make_current=True, index_formulas=True):
    """put a whole Excel template into the database: every part (exact rebuild) + every formula (searchable)"""
    import base64, hashlib, html, zlib, zipfile
    raw = open(path, 'rb').read()
    sha = hashlib.sha1(raw).hexdigest()
    ext = os.path.splitext(path)[1].lower()
    tmp = tempfile.mkdtemp(dir=T.TMPDIR)
    try:
        with zipfile.ZipFile(path) as z:
            sheets = _sheets_of(z) if 'xl/workbook.xml' in z.namelist() else []      # .xlsb: binary parts, kept as they are
            parts, forms, sheet_rows = [], [], []
            for info in z.infolist():
                data = z.read(info.filename)
                parts.append((info.filename, len(data), base64.b64encode(zlib.compress(data, 6)).decode('ascii')))
            for no, sname, part, state in sheets:
                if part not in z.namelist():
                    sheet_rows.append((no, sname, part, state, 0, 0))
                    continue
                x = z.read(part)
                nc = nf = 0
                for m in _CELL.finditer(x):
                    nc += 1
                    body = m.group(2)
                    if not body or b'<f' not in body:
                        continue
                    f = _F.search(body)
                    if not f:
                        continue
                    attrs = f.group(1).decode('utf-8', 'replace')
                    text = html.unescape((f.group(2) or b'').decode('utf-8', 'replace'))
                    si = re.search(r'si="(\d+)"', attrs)
                    rg = re.search(r'ref="([^"]+)"', attrs)
                    forms.append((sname, m.group(1).decode(), text.replace('\t', ' ').replace('\r', ' ').replace('\n', ' '),
                                  si.group(1) if si else '', rg.group(1) if rg else ''))
                    nf += 1
                sheet_rows.append((no, sname, part, state, nc, nf))
        name = name or os.path.basename(path)
        tid = int(db.query(
            "INSERT tpl.Template (Kind, Name, SourceFile, FileExt, FileSHA1, FileBytes, Sheets, Formulas, Parts, IsCurrent) OUTPUT inserted.TemplateID "
            f"VALUES ({db.lit(kind)}, {db.lit(name)}, {db.lit(path)}, {db.lit(ext)}, '{sha}', {len(raw)}, {len(sheets)}, {len(forms)}, {len(parts)}, 0)")[-1][0])
        try:
            def tsv(fname, rows):
                p = os.path.join(tmp, fname)
                with open(p, 'w', encoding='utf-8', newline='') as f:
                    for r in rows:
                        f.write('\t'.join(str(v) for v in r) + '\n')
                return p
            db.bcp_in('tpl.Sheet', tsv('s.tsv', [(tid,) + r for r in sheet_rows]))
            if index_formulas:      # the searchable formula list (stored copies skip it: their formulas are inside the file)
                db.bcp_in('tpl.Formula', tsv('f.tsv', [(tid,) + r for r in forms if r[2]]))
            db.bcp_in('tpl.Part', tsv('p.tsv', [(tid,) + r for r in parts]))
        except Exception:
            db.query(f"DELETE tpl.Template WHERE TemplateID = {tid}")
            raise
        if make_current:
            set_current(tid)
        log(f'template saved in the database: #{tid} {kind} "{name}" - {len(sheets)} sheets, {len(forms):,} formulas, {len(parts)} parts')
        return tid
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def fingerprint(path, kind):
    if path.lower().endswith('.xlsb'):
        tmp = tempfile.mkdtemp(dir=T.TMPDIR)
        try:
            return fingerprint(readable(path, tmp), kind)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
    """the LAYOUT of a file (not its numbers): sheet names + state, the text of each sheet's first 10 rows (headers),
    and for Daily PMS / Mobilization the size of the sheets (rows added = a new layout, so the template fill finds them)"""
    import hashlib, html, zipfile
    with zipfile.ZipFile(path) as z:
        sheets = _sheets_of(z)
        ss = []
        if 'xl/sharedStrings.xml' in z.namelist():
            x = z.read('xl/sharedStrings.xml')
            for si in re.finditer(rb'<si>(.*?)</si>', x, re.S):
                ss.append(html.unescape(b''.join(re.findall(rb'<t[^>]*>(.*?)</t>', si.group(1), re.S)).decode('utf-8', 'replace')))
        parts = [kind]
        for no, name, part, state in sheets:
            if part not in z.namelist():
                parts.append(f'{name}|{state}|-')
                continue
            with z.open(part) as f:
                head = f.read(600_000)
            dim = re.search(rb'<dimension ref="([^"]+)"', head)
            texts = []
            for row in re.finditer(rb'<row r="(\d+)"[^>]*>(.*?)</row>', head, re.S):
                if int(row.group(1)) > 10:
                    break
                for c in re.finditer(rb'<c r="([A-Z]+)\d+"([^>]*?)(?:/>|>(.*?)</c>)', row.group(2), re.S):
                    body, attrs = c.group(3) or b'', c.group(2)
                    v = re.search(rb'<v>(.*?)</v>', body)
                    if b't="s"' in attrs and v:
                        i = int(v.group(1))
                        t_ = ss[i] if i < len(ss) else ''
                        if not re.search(r'\d', t_):          # dates, counters, report numbers are not layout
                            texts.append(c.group(1).decode() + '=' + t_)
                    elif b'<is>' in body:
                        t_ = html.unescape(b''.join(re.findall(rb'<t[^>]*>(.*?)</t>', body)).decode('utf-8', 'replace'))
                        if not re.search(r'\d', t_):
                            texts.append(c.group(1).decode() + '=' + t_)
            size = ''
            parts.append(f'{name}|{state}|{size}|' + ';'.join(texts))
    return hashlib.sha1('\n'.join(parts).encode('utf-8')).hexdigest()


ARCHIVE_KINDS = ('WeeklyEHD', 'WeeklyFRJ', 'WeeklySOI', 'Mobilization', 'Cost', 'SixM')


def archive_file(path, kind, data_date, snapshot_id=None, log=print):
    """keep a loaded file itself in the database (with its date) so it can be rebuilt exactly; same file twice = skipped"""
    import hashlib
    if not os.path.exists(path):
        return None
    d = data_date.isoformat() if hasattr(data_date, 'isoformat') else str(data_date)[:10]
    quick = db.query(f"SELECT TemplateID FROM tpl.Template WHERE IsArchive = 1 AND Kind = {db.lit(kind)} AND DataDate = '{d}' "
                     f"AND Name = {db.lit(os.path.basename(path))} AND FileBytes = {os.path.getsize(path)}")
    if quick:           # same name, date and size: already kept (no need to read the file again)
        return int(quick[0][0])
    if T.gi.is_protected(path):
        return None
    sha = hashlib.sha1(open(path, 'rb').read()).hexdigest()
    have = db.query(f"SELECT TemplateID FROM tpl.Template WHERE IsArchive = 1 AND Kind = {db.lit(kind)} AND FileSHA1 = '{sha}' AND DataDate = '{d}'")
    if have:
        return int(have[0][0])
    tid = store_template(path, kind, os.path.basename(path), log=lambda m: None, make_current=False, index_formulas=False)
    db.query(f"UPDATE tpl.Template SET IsArchive = 1, IsCurrent = 0, DataDate = '{d}', SnapshotID = {db.lit(snapshot_id)} WHERE TemplateID = {tid}")
    # an older copy of the same file name for the same date (re-saved file) is replaced
    db.query(f"DELETE tpl.Template WHERE IsArchive = 1 AND Kind = {db.lit(kind)} AND DataDate = '{d}' AND Name = {db.lit(os.path.basename(path))} AND TemplateID <> {tid}")
    log(f'   kept in the database: {kind} {d} {os.path.basename(path)} (#{tid})')
    return tid


def archive_all(log=print, stop=lambda: False):
    """every loaded weekly / mobilization / cost / 6 Month Plan file that is still on the share goes into the database"""
    n = 0
    for sid, kind, d, path in [(int(r[0]), r[1], r[2], r[3]) for r in db.query(
            "SELECT SnapshotID, SourceType, CONVERT(varchar(10), DataDate, 23), FilePath FROM dim.Snapshot "
            "WHERE SourceType IN ('WeeklyEHD', 'WeeklyFRJ', 'WeeklySOI', 'Mobilization', 'Cost') AND FilePath IS NOT NULL ORDER BY DataDate")]:
        if stop():
            return n
        try:
            if archive_file(path, kind, d, sid, log):
                n += 1
        except Exception as e:
            log(f'   {kind} {d}: FAILED {str(e)[:200]}')
    for (path,) in db.query("SELECT DISTINCT SourcePath FROM imp.ImportLog WHERE TableName LIKE 'imp.SixM%' AND SourcePath IS NOT NULL"):
        if stop():
            return n
        wk = T.gi.meeting_date(path)
        if not wk:
            continue
        try:
            if archive_file(path, 'SixM', wk, None, log):
                n += 1
        except Exception as e:
            log(f'   6M {wk}: FAILED {str(e)[:200]}')
    log(f'files kept in the database: {n}')
    return n


def archived_on(kind, d0, d1):
    """[(TemplateID, date, name, ext)] kept files of a kind between two dates; one date with none = the newest before it"""
    r = db.query(f"SELECT TemplateID, CONVERT(varchar(10), DataDate, 23), Name, FileExt FROM tpl.Template WHERE IsArchive = 1 AND Kind = {db.lit(kind)} "
                 f"AND DataDate BETWEEN '{d0.isoformat()}' AND '{d1.isoformat()}' ORDER BY DataDate, Name")
    if not r and d0 == d1:
        last = db.query(f"SELECT MAX(DataDate) FROM tpl.Template WHERE IsArchive = 1 AND Kind = {db.lit(kind)} AND DataDate <= '{d0.isoformat()}'")
        if last and last[0][0] not in ('', 'NULL'):
            r = db.query(f"SELECT TemplateID, CONVERT(varchar(10), DataDate, 23), Name, FileExt FROM tpl.Template WHERE IsArchive = 1 "
                         f"AND Kind = {db.lit(kind)} AND DataDate = '{last[0][0]}' ORDER BY Name")
    return [(int(x[0]), x[1], x[2], x[3]) for x in r if len(x) == 4]


def set_current(tid):
    db.query(f"UPDATE tpl.Template SET IsCurrent = CASE WHEN TemplateID = {int(tid)} THEN 1 ELSE 0 END "
             f"WHERE IsArchive = 0 AND Kind = (SELECT Kind FROM tpl.Template WHERE TemplateID = {int(tid)})")


def list_templates():
    return db.query("IF OBJECT_ID('tpl.Template') IS NOT NULL SELECT TemplateID, Kind, Name, FileExt, Sheets, Formulas, "
                    "CONVERT(varchar(16), SavedAt, 120), SavedBy, IsCurrent FROM tpl.Template WHERE IsArchive = 0 ORDER BY Kind, SavedAt DESC")


def delete_template(tid):
    db.query(f"DELETE tpl.Template WHERE TemplateID = {int(tid)}")


def rebuild_template(tid, out_path):
    """write the Excel file again from the database alone (exact copy of the saved template)"""
    import base64, zlib, zipfile
    raw = os.path.join(T.TMPDIR, f'tpl_{tid}_{os.getpid()}.txt')
    db.query_to_file(f"SELECT PartName, Data FROM tpl.Part WHERE TemplateID = {int(tid)} ORDER BY CASE WHEN PartName = '[Content_Types].xml' THEN 0 ELSE 1 END, PartName", raw)
    try:
        data = open(raw, encoding='utf-8').read()
    finally:
        os.remove(raw)
    recs = [r for r in data.split('|~~|\n') if r]
    if not recs:
        raise RuntimeError(f'template #{tid} has no parts in the database')
    with zipfile.ZipFile(out_path, 'w', zipfile.ZIP_DEFLATED) as z:
        for r in recs:
            name, b64 = r.split('|~|', 1)
            z.writestr(name, zlib.decompress(base64.b64decode(b64)))
    return out_path


def current_template(kind):
    r = db.query(f"IF OBJECT_ID('tpl.Template') IS NOT NULL SELECT TOP 1 TemplateID, FileExt FROM tpl.Template "
                 f"WHERE Kind = {db.lit(kind)} AND IsCurrent = 1 AND IsArchive = 0 ORDER BY SavedAt DESC")
    return (int(r[0][0]), r[0][1]) if r else None


def template_for(kind, log=print):
    """the template of a kind, rebuilt from the DATABASE (tpl schema). The first time a kind has none there, the
    newest loaded file of that kind (or a file in the Templates folder) is saved into the database once."""
    cur = current_template(kind)
    if not cur:
        src = _template_file(kind, log)
        if not src:
            return None
        store_template(src, kind, f'{LABEL.get(kind, kind)} template', log=log)
        cur = current_template(kind)
    tid, ext = cur
    cache = os.path.join(T.TMPDIR, f'tpl_cache_{db.DATABASE}_{tid}{ext}')
    if not os.path.exists(cache):
        rebuild_template(tid, cache)
        log(f'   template #{tid} rebuilt from the database')
    return cache


def _template_file(kind, log=print):
    """the template of a kind; made once from the newest loaded file of that kind when there is none"""
    os.makedirs(TEMPLATES, exist_ok=True)
    label = LABEL.get(kind, kind)
    for n in sorted(os.listdir(TEMPLATES)):
        if n.lower().startswith(label.lower()) and n.lower().endswith(('.xlsx', '.xlsm')) and not n.startswith('~$'):
            return os.path.join(TEMPLATES, n)
    r = db.query(f"SELECT TOP 1 FilePath FROM dim.Snapshot WHERE SourceType = {db.lit(kind)} AND FilePath IS NOT NULL ORDER BY DataDate DESC")
    if not r or not os.path.exists(r[0][0]):
        return None
    src = r[0][0]
    dst = os.path.join(TEMPLATES, f'{label} template{os.path.splitext(src)[1]}')
    shutil.copy2(src, dst)
    log(f'   template made once from {os.path.basename(src)} -> {dst} (replace it with your own blank copy any time)')
    return dst


# ------------------------------------------------------------------ what goes where
def daily_plan(template, sid):
    wb = Workbook(template)
    try:
        sheet = wb.find_sheet('PMS-Overall')
        if not sheet:
            raise RuntimeError('the template has no PMS-Overall sheet')
        hdr, keys = {}, {}
        h = F = None
        for r, cells in wb.rows(sheet, max_col=60):
            if r <= 7:
                hdr[r] = cells
                continue
            if h is None:
                h = Header(hdr, 6, 7, 1, 60, sheet)
                F = h.map({'ActID': 'Activity ID', 'WV': 'W.V%', 'WF': 'W.F%', 'PlanLast': 'Up to Last|Plan%', 'ActLast': 'Up to Last|Actual%',
                           'PlanToday': 'Today|Plan%', 'ActToday': 'Today|Actual%', 'PlanCum': 'Up to Now|Plan%', 'ActCum': 'Up to Now|Actual%',
                           'AStart': 'Actual Start', 'AFinish': 'Actual Finish'}, optional=('AStart', 'AFinish', 'WV'))
            aid = txt(cells.get(F['ActID']))
            if aid:
                keys.setdefault(aid.lower(), r)
        cover = wb.find_sheet('Cov-P')
    finally:
        wb.z.close()
    vals = db.query(f"""SELECT a.ActivityID, f.WV, f.WF, f.PlanLast, f.ActualLast, f.PlanToday, f.ActualToday, f.PlanCum, f.ActualCum,
        CONVERT(varchar(10), f.ActualStart, 23), CONVERT(varchar(10), f.ActualFinish, 23)
        FROM fact.ActivityProgress f JOIN rpt.DimActivity a ON a.ActivityKey = f.ActivityKey WHERE f.SnapshotID = {int(sid)}""")
    names = ['WV', 'WF', 'PlanLast', 'ActLast', 'PlanToday', 'ActToday', 'PlanCum', 'ActCum', 'AStart', 'AFinish']
    cols = {F[n]: {} for n in names if F.get(n)}
    hit = 0
    for v in vals:
        row = keys.get((v[0] or '').lower())
        if not row:
            continue
        hit += 1
        for i, n in enumerate(names, 1):
            c = F.get(n)
            if not c:
                continue
            x = v[i]
            x = None if x in ('NULL', '') else (serial(x) if n in ('AStart', 'AFinish') else float(x))
            cols[c][row] = x
    day = db.query(f"SELECT CONVERT(varchar(10), DataDate, 23) FROM dim.Snapshot WHERE SnapshotID = {int(sid)}")[0][0]
    cells = [[cover, 7, 18, serial(day)]] if cover else []          # Cov-P!R7 report date
    extra = T.rebuild_sheets('DailyPMS', sid)          # the database's own figures too, to compare with the formulas
    return {'sheet': sheet, 'cols': {str(c): {str(r): x for r, x in rows.items()} for c, rows in cols.items()}, 'cells': cells,
            'extra': [[f'DB {n}'[:31], h_, r_] for n, h_, r_ in extra]}, f'{hit} of {len(vals)} activities matched rows of the template'


def daily_plan_p1(template, sid):
    """Phase 1 CSM Report: CSM_ODCC / CSM_SEI per Activity ID (header rows 7-8, like ppc.parsers_p1) + CSM_Overall 'Cut of Date'"""
    from ppc import parsers_p1 as P
    tmp = tempfile.mkdtemp(dir=T.TMPDIR)
    try:
        wb = Workbook(readable(template, tmp))
        try:
            targets, keys_all = [], {}
            for sheet, _ in P.SHEETS:
                if not wb.find_sheet(sheet):
                    continue
                h = P._hdr(wb, sheet, 7, 8, 45)
                F = h.map({'ActID': 'Activity ID', 'WV': 'Effective W.F', 'WF': 'Weight Factor', 'PlanLast': 'UP to Last|Plan',
                           'ActLast': 'UP to Last|Actual', 'PlanToday': ('This Period|Plan', 'Today|Plan'),
                           'ActToday': ('This Period|Actual', 'Today|Actual'), 'PlanCum': 'Up To Now|Plan', 'ActCum': 'Up To Now|Actual',
                           'AStart': 'Actual Start Date', 'AFinish': 'Actual Finish Date'}, optional=('AStart', 'AFinish', 'WV'))
                keys = {}
                for r, cells in wb.rows(sheet, max_col=45, min_row=9):
                    aid = txt(cells.get(F['ActID']))
                    if aid and not aid.startswith('#'):
                        keys.setdefault(aid, r)
                targets.append((sheet, F, keys))
            cut = None
            if wb.find_sheet('CSM_Overall'):
                ov = wb.grid('CSM_Overall', max_col=40, max_row=12)
                hit = P._find_label(ov, 'Cut of Date')
                if hit:
                    r, c = hit
                    cc = next((k for k, v in sorted(ov[r].items()) if k > c and from_serial(v)), c + 1)
                    cut = (r, cc)
        finally:
            wb.z.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    vals = {r[0]: r[1:] for r in db.query(f"""SELECT a.ActivityID, f.WV, f.WF, f.PlanLast, f.ActualLast, f.PlanToday, f.ActualToday, f.PlanCum, f.ActualCum,
        CONVERT(varchar(10), f.ActualStart, 23), CONVERT(varchar(10), f.ActualFinish, 23)
        FROM fact.ActivityProgress f JOIN rpt.DimActivity a ON a.ActivityKey = f.ActivityKey WHERE f.SnapshotID = {int(sid)}""")}
    names = ['WV', 'WF', 'PlanLast', 'ActLast', 'PlanToday', 'ActToday', 'PlanCum', 'ActCum', 'AStart', 'AFinish']
    out, hit = [], 0
    for sheet, F, keys in targets:
        cols = {F[n]: {} for n in names if F.get(n)}
        for aid, row in keys.items():
            v = vals.get(aid)
            if not v:
                continue
            hit += 1
            for i, n in enumerate(names):
                c = F.get(n)
                if c:
                    x = v[i]
                    cols[c][row] = None if x in ('NULL', '') else (serial(x) if n in ('AStart', 'AFinish') else float(x))
        out.append({'sheet': sheet, 'cols': {str(c): {str(r): x for r, x in rows.items()} for c, rows in cols.items()}})
    day = db.query(f"SELECT CONVERT(varchar(10), DataDate, 23) FROM dim.Snapshot WHERE SnapshotID = {int(sid)}")[0][0]
    cells = [['CSM_Overall', cut[0], cut[1], serial(day)]] if cut else []
    extra = T.rebuild_sheets('DailyPMS', sid)
    return {'sheets': out, 'cells': cells, 'extra': [[f'DB {n}'[:31], h_, r_] for n, h_, r_ in extra]},         f'{hit} of {len(vals)} activities matched rows of the template (CSM_ODCC + CSM_SEI)'


def mob_plan(template, sid):
    wb = Workbook(template)
    try:
        sheet = wb.find_sheet('Final Replan')
        if not sheet:
            raise RuntimeError('the template has no Final Replan sheet')
        grid = wb.grid(sheet, max_col=17)
    finally:
        wb.z.close()
    h = Header(grid, 3, 3, 1, 17, sheet)
    F = h.map({'Act': 'فعالیت', 'Bld': 'سازه', 'WF': 'ضریب وزنی', 'Plan': 'پیشرفت برنامه ای', 'Act%': 'پیشرفت واقعی'})
    keys = {}
    for r in sorted(grid):
        if r > 3:
            a, b = txt(grid[r].get(F['Act'])), txt(grid[r].get(F['Bld']))
            if a and b:
                keys.setdefault((b, a), r)
    vals = db.query(f"SELECT Building, ActivityName, WF, PlanPct, ActualPct FROM rpt.FactMobilization WHERE SnapshotID = {int(sid)}")
    cols = {F['WF']: {}, F['Plan']: {}, F['Act%']: {}}
    hit = 0
    for v in vals:
        row = keys.get((v[0], v[1]))
        if row:
            hit += 1
            for c, x in zip((F['WF'], F['Plan'], F['Act%']), v[2:5]):
                cols[c][row] = None if x in ('NULL', '') else float(x)
    return {'sheet': sheet, 'cols': {str(c): {str(r): x for r, x in rows.items()} for c, rows in cols.items()}, 'cells': [], 'extra': []}, \
        f'{hit} of {len(vals)} rows matched the template'


# ------------------------------------------------------------------ Excel writes it
PS = r"""
$ErrorActionPreference = 'Stop'
$job = Get-Content -Raw -Encoding UTF8 $args[0] | ConvertFrom-Json
$xl = New-Object -ComObject Excel.Application
$xl.Visible = $false; $xl.DisplayAlerts = $false; $xl.ScreenUpdating = $false
$xl.AutomationSecurity = 3
$script:written = 0; $script:kept = 0
try {
  $wb = $xl.Workbooks.Open($job.out, 0, $false)
  $xl.Calculation = -4135
  if ($job.sheets) { $targets = @($job.sheets) } else { $targets = @([pscustomobject]@{ sheet = $job.sheet; cols = $job.cols }) }
  foreach ($tg in $targets) {
  $ws = $wb.Worksheets.Item($tg.sheet)
  foreach ($p in $tg.cols.PSObject.Properties) {
    $c = [int]$p.Name
    $rows = @{}; foreach ($q in $p.Value.PSObject.Properties) { $rows[[int]$q.Name] = $q.Value }
    if ($rows.Count -eq 0) { continue }
    $lo = ($rows.Keys | Measure-Object -Minimum).Minimum; $hi = ($rows.Keys | Measure-Object -Maximum).Maximum
    $rng = $ws.Range($ws.Cells.Item($lo, $c), $ws.Cells.Item($hi, $c))
    $f = $rng.Formula
    if ($lo -eq $hi) {
      if (([string]$f).StartsWith('=')) { $script:kept++ } else { $rng.Value2 = $rows[$lo]; $script:written++ }
      continue
    }
    foreach ($r in $rows.Keys) {
      $cur = [string]$f[($r - $lo + 1), 1]
      if ($cur.StartsWith('=')) { $script:kept++; continue }          # a formula in your template stays a formula
      $v = $rows[$r]
      if ($v -eq $null) { $f[($r - $lo + 1), 1] = '' } else { $f[($r - $lo + 1), 1] = [double]$v }
      $script:written++
    }
    $rng.Formula = $f
  }
  }
  foreach ($x in $job.cells) { $wb.Worksheets.Item($x[0]).Cells.Item([int]$x[1], [int]$x[2]).Value2 = [double]$x[3] }
  foreach ($e in $job.extra) {
    $s = $wb.Worksheets.Add([Type]::Missing, $wb.Worksheets.Item($wb.Worksheets.Count)); $s.Name = $e[0]
    $h = @($e[1]); $data = @($e[2]); $n = $data.Count + 1; $m = $h.Count
    $arr = New-Object 'object[,]' $n, $m
    for ($j = 0; $j -lt $m; $j++) { $arr[0, $j] = [string]$h[$j] }
    for ($i = 0; $i -lt $data.Count; $i++) { $row = @($data[$i]); for ($j = 0; $j -lt $m; $j++) {
      $v = $row[$j]; $d = 0.0
      if ([double]::TryParse([string]$v, [Globalization.NumberStyles]::Float, [Globalization.CultureInfo]::InvariantCulture, [ref]$d)) { $arr[($i + 1), $j] = $d } else { $arr[($i + 1), $j] = [string]$v } } }
    $s.Range($s.Cells.Item(1, 1), $s.Cells.Item($n, $m)).Value2 = $arr
    $s.Rows.Item(1).Font.Bold = $true
  }
  $xl.Calculation = -4105
  $wb.Worksheets.Item(1).Activate()
  $xl.CalculateFull()
  $wb.Save(); $wb.Close($false)
  "ok written=$($script:written) formulas=$($script:kept)"
} finally { $xl.Quit(); [Runtime.InteropServices.Marshal]::ReleaseComObject($xl) | Out-Null }
"""


def excel_fill(template, out, plan, tmp):
    shutil.copy2(template, out)
    job = dict(plan, out=out)
    jp = os.path.join(tmp, 'job.json')
    with open(jp, 'w', encoding='utf-8') as f:
        json.dump(job, f, ensure_ascii=False)
    ps = os.path.join(tmp, 'fill.ps1')
    with open(ps, 'w', encoding='utf-8-sig') as f:
        f.write(PS)
    r = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', ps, jp],
                       capture_output=True, text=True, errors='replace', creationflags=NOWIN, timeout=1800)
    if r.returncode != 0 or 'ok' not in r.stdout:
        raise RuntimeError('Excel could not fill the template: ' + (r.stdout + r.stderr).strip()[-500:])
    m = re.search(r'written=(\d+) formulas=(\d+)', r.stdout)
    return (int(m.group(1)), int(m.group(2))) if m else (0, 0)


# ------------------------------------------------------------------ dates
def loads_between(kind, d0, d1):
    """[(SnapshotID, date)] of a kind from d0 to d1; a single date with no file = the newest before it"""
    r = db.query(f"SELECT SnapshotID, CONVERT(varchar(10), DataDate, 23) FROM dim.Snapshot WHERE SourceType = {db.lit(kind)} "
                 f"AND DataDate BETWEEN '{d0.isoformat()}' AND '{d1.isoformat()}' ORDER BY DataDate")
    out = [(int(x[0]), x[1]) for x in r if len(x) == 2]
    if not out and d0 == d1:
        s = T.snapshot_on(kind, d0)
        out = [(s[0], s[1])] if s else []
    return out


def sixm_weeks(d0, d1):
    r = db.query(f"SELECT DISTINCT CONVERT(varchar(10), _FileDate, 23) FROM imp.SixM_Plan__PMS_Overall WHERE _FileDate BETWEEN '{d0.isoformat()}' "
                 f"AND '{d1.isoformat()}' ORDER BY 1")
    out = [x[0] for x in r if x]
    if not out and d0 == d1:
        wk, _ = T.sixm_on(d0)
        out = [wk] if wk else []
    return out


def export(d0, d1, kinds, out_dir=None, log=print, stop=lambda: False):
    """every chosen kind, for every loaded date from d0 to d1 (or the one date), from the database in the template format"""
    out_dir = out_dir or os.path.join(EXPORTS, f'{d0.isoformat()}' + ('' if d1 == d0 else f' to {d1.isoformat()}'))
    os.makedirs(out_dir, exist_ok=True)
    tmp = tempfile.mkdtemp(dir=T.TMPDIR)
    files = []
    try:
        for kind in kinds:
            label = LABEL.get(kind, kind)
            if kind in ARCHIVE_KINDS:
                kept = archived_on(kind, d0, d1)
                for tid, day, name, ext in kept:
                    if stop():
                        return files
                    dst = os.path.join(out_dir, f'{label} {day} ({T.jalali(day)}) - {name}')
                    rebuild_template(tid, dst)
                    files.append(dst)
                    log(f'{label} {T.both(day)}: {name} rebuilt from the database (exact file: sheets, formulas, formats, values)')
                if kept:
                    continue
            if kind == 'SixM':
                for wk in sixm_weeks(d0, d1):
                    if stop():
                        return files
                    _, tabs = T.sixm_on(dt.date.fromisoformat(wk))
                    sheets = []
                    for t in tabs:
                        cols = [c for c, _ in T.table_columns(t) if not c.startswith('_') or c == '_Sheet']
                        sheets.append(T._sheet(t.split('__', 1)[-1][:31], f"SELECT {', '.join(f'[{c}]' for c in cols)} FROM {t} WHERE _FileDate = '{wk}' ORDER BY _RowNo", cols))
                    dst = os.path.join(out_dir, f'{label} {wk} ({T.jalali(wk)}).xlsx')
                    T.rows_to_xlsx_multi(dst, [s for s in sheets if s[2]])
                    files.append(dst)
                    log(f'{label} week {T.both(wk)}: from the database, {len(sheets)} sheets')
                continue
            loads = loads_between(kind, d0, d1)
            if not loads:
                log(f'{label}: nothing in the database for {d0}' + ('' if d1 == d0 else f' to {d1}'))
                continue
            tpl = kind in ('DailyPMS', 'Mobilization')
            for sid, day in loads:
                if stop():
                    log('stopped')
                    return files
                try:
                    if tpl:
                        tpl_file = template_for_snapshot(kind, sid, log)
                        ext = os.path.splitext(tpl_file)[1]
                        dst = os.path.join(out_dir, f'{label} {day} ({T.jalali(day)}){ext}')
                        from ppc import phase as _ph
                        fill = (daily_plan_p1 if _ph.IS_P1 else daily_plan) if kind == 'DailyPMS' else mob_plan
                        plan, note = fill(tpl_file, sid)
                        w, k = excel_fill(tpl_file, dst, plan, tmp)
                        log(f'{label} {T.both(day)}: your template filled from the database ({note}); '
                            f'{w} value cells written, {k} formula cells kept as formulas and recalculated')
                    else:
                        dst = os.path.join(out_dir, f'{label} {day} ({T.jalali(day)}).xlsx')
                        T.rows_to_xlsx_multi(dst, T.rebuild_sheets(kind, sid))
                        log(f'{label} {T.both(day)}: from the database (same sheets and columns)')
                    files.append(dst)
                except Exception as e:
                    log(f'{label} {day}: FAILED {str(e)[:300]}')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return files


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('date')
    ap.add_argument('--to')
    ap.add_argument('--kinds', default='DailyPMS')
    ap.add_argument('--out')
    a = ap.parse_args()
    d0 = T.parse_date(a.date)
    d1 = T.parse_date(a.to) if a.to else d0
    export(min(d0, d1), max(d0, d1), [k.strip() for k in a.kinds.split(',') if k.strip()], a.out)



def formulas_from_file(tid, sheet, text='', limit=3000):
    """formulas of one sheet read straight from the stored file (for templates without a formula index)"""
    import base64, html, zlib
    part = db.query(f"SELECT PartName FROM tpl.Sheet WHERE TemplateID = {int(tid)} AND SheetName = {db.lit(sheet)}")
    if not part:
        return [], 0
    raw = os.path.join(T.TMPDIR, f'tplf_{tid}_{os.getpid()}.txt')
    db.query_to_file(f"SELECT Data FROM tpl.Part WHERE TemplateID = {int(tid)} AND PartName = {db.lit(part[0][0])}", raw)
    try:
        b64 = open(raw, encoding='utf-8').read().split('|~~|')[0]
    finally:
        os.remove(raw)
    x = zlib.decompress(base64.b64decode(b64))
    out, n = [], 0
    for m in _CELL.finditer(x):
        body = m.group(2)
        if not body or b'<f' not in body:
            continue
        f = _F.search(body)
        if not f:
            continue
        cell = m.group(1).decode()
        ftxt = html.unescape((f.group(2) or b'').decode('utf-8', 'replace'))
        si = re.search(r'si="(\d+)"', f.group(1).decode('utf-8', 'replace'))
        if text and not (cell.upper().startswith(text.upper()) or text.lower() in ftxt.lower()):
            continue
        n += 1
        if len(out) < limit:
            out.append((sheet, cell, ftxt, si.group(1) if si else ''))
    return out, n


# ------------------------------------------------------------------ every unique layout = a template (2026-11-12)
LAYOUT_KINDS = ('DailyPMS', 'Mobilization')


def build_layouts(kinds=LAYOUT_KINDS, log=print, stop=lambda: False):
    """fingerprint every loaded file of these kinds, remember each file's layout, and keep ONE template per layout
    (the newest file of that layout: it has the most rows). The newest layout becomes the current template."""
    for kind in kinds:
        rows = db.query(f"SELECT SnapshotID, CONVERT(varchar(10), DataDate, 23), FilePath FROM dim.Snapshot WHERE SourceType = {db.lit(kind)} "
                        "AND FilePath IS NOT NULL ORDER BY DataDate")
        have = {r[0]: r[1] for r in db.query(f"SELECT CONVERT(varchar(12), SnapshotID), Fingerprint FROM tpl.SnapshotLayout WHERE Kind = {db.lit(kind)}")}
        groups = {}
        log(f'{kind}: reading the layout of {len(rows)} files ...')
        new = []
        for sid, d, p in rows:
            fp = have.get(sid)
            if not fp:
                if not os.path.exists(p):
                    continue
                try:
                    fp = fingerprint(p, kind)
                except Exception as e:
                    log(f'   {d}: could not read ({str(e)[:80]})')
                    continue
                new.append((sid, kind, fp))
            groups.setdefault(fp, []).append((d, sid, p))
        if new:
            tmp = tempfile.mkdtemp(dir=T.TMPDIR)
            try:
                f = os.path.join(tmp, 'l.tsv')
                with open(f, 'w', encoding='utf-8', newline='') as fh:
                    for r in new:
                        fh.write('\t'.join(map(str, r)) + '\n')
                db.bcp_in('tpl.SnapshotLayout', f)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
        stored = {r[0]: int(r[1]) for r in db.query(f"SELECT Fingerprint, MIN(TemplateID) FROM tpl.Template WHERE IsArchive = 0 AND Kind = {db.lit(kind)} "
                                                      "AND Fingerprint IS NOT NULL GROUP BY Fingerprint")}
        log(f'{kind}: {len(groups)} different layouts, {len(stored)} already stored')
        newest_fp = max(groups.items(), key=lambda kv: max(x[0] for x in kv[1]))[0] if groups else None
        for i, (fp, files) in enumerate(sorted(groups.items(), key=lambda kv: max(x[0] for x in kv[1])), 1):
            if stop():
                return
            if fp in stored:
                continue
            d, sid, p = max(files)
            first = min(files)[0]
            try:
                tid = store_template(p, kind, f'{LABEL.get(kind, kind)} layout {first} to {d}', log=lambda m: None,
                                     make_current=False, index_formulas=(fp == newest_fp))
                db.query(f"UPDATE tpl.Template SET Fingerprint = '{fp}', DataDate = '{d}', SnapshotID = {int(sid)}, "
                         f"Note = '{len(files)} file(s) with this layout, {first} to {d}' WHERE TemplateID = {tid}")
                stored[fp] = tid
                log(f'   [{i}/{len(groups)}] layout of {first} .. {d} ({len(files)} files) -> template #{tid}')
            except Exception as e:
                log(f'   [{i}/{len(groups)}] layout of {first} .. {d}: FAILED {str(e)[:200]}')
        if newest_fp in stored:
            set_current(stored[newest_fp])
            log(f'{kind}: current template = #{stored[newest_fp]} (newest layout)')


def template_for_snapshot(kind, sid, log=print):
    """the template of the layout THIS file had; else the current template of the kind"""
    r = db.query(f"SELECT TOP 1 t.TemplateID, t.FileExt FROM tpl.SnapshotLayout l JOIN tpl.Template t ON t.Fingerprint = l.Fingerprint "
                 f"AND t.Kind = l.Kind AND t.IsArchive = 0 WHERE l.SnapshotID = {int(sid)} ORDER BY t.TemplateID")
    if not r:
        return template_for(kind, log)
    tid, ext = int(r[0][0]), r[0][1]
    cache = os.path.join(T.TMPDIR, f'tpl_cache_{db.DATABASE}_{tid}{ext}')
    if not os.path.exists(cache):
        rebuild_template(tid, cache)
        log(f'   template #{tid} (the layout of that day) rebuilt from the database')
    return cache


if __name__ == '__main__':
    main()
