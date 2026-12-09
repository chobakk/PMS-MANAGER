"""Checks and tools on top of the document library (added 2026-11-18)

    gaps(...)              contractors' missing daily reports: days with no file, Excel without the signed PDF, PDF only
    actions(...)           MOM action items (doc.MomAction) with their status (doc.ActionStatus: done / open / note)
    compare_contractor(..) a contractor's own daily Excel vs what we entered in our daily PMS for that day
    invoice_draft(...)     the next WPA: the last invoice's lines + this period's claim from our daily PMS
    ocr_pdfs(...)          text of scanned PDFs with the OCR built into Windows (offline) -> doc.Text Kind 'ocr'
"""
import datetime as dt, json, os, re, shutil, subprocess, tempfile

from . import db
from . import docindex as DI

EXCEL = ('.xlsx', '.xlsm', '.xlsb')
GOOD_DATE = "('name', 'folder', 'folders', 'by number')"


def _n(v):
    if v in (None, '', 'NULL'):
        return None
    try:
        return float(str(v).replace(',', '').replace('%', ''))
    except ValueError:
        return None


# ------------------------------------------------------------------ 1. missing reports
def gaps(party=None, start=None, end=None, skip_fridays=True):
    """[(date, party, unit, problem, excel files, pdf files)] - per contractor (and unit) between its first and last report
    (or start .. end)"""
    q = lambda s: db.query(s, database=DI.CNT_DB)
    pw = f" AND Party = {db.lit(party)}" if party else ''
    rows = q("SELECT Party, ISNULL(Unit, ''), CONVERT(varchar(10), DocDate, 23), "
             "SUM(CASE WHEN Ext IN ('.xlsx','.xlsm','.xlsb','.xls') THEN 1 ELSE 0 END), SUM(CASE WHEN Ext = '.pdf' THEN 1 ELSE 0 END) "
             f"FROM doc.Files WHERE Missing = 0 AND Category = 'ContractorDaily' AND DateSource IN {GOOD_DATE}{pw} "
             "AND Party IS NOT NULL GROUP BY Party, ISNULL(Unit, ''), DocDate")
    by = {}
    for p, u, d, x, pdf in rows:
        by.setdefault((p, u), {})[dt.date.fromisoformat(d)] = (int(x), int(pdf))
    out = []
    today = dt.date.today()
    for (p, u), days in by.items():
        if len(days) < 20:                      # a unit with a handful of files is not a daily series
            continue
        lo, hi = min(days), min(max(days), today)
        if start:
            lo = max(lo, start)
        if end:
            hi = min(hi, end)
        d = lo
        while d <= hi:
            if not (skip_fridays and d.weekday() == 4):
                x, pdf = days.get(d, (0, 0))
                prob = 'no report' if not (x or pdf) else ('Excel only - no signed PDF' if not pdf else ('PDF only - no Excel' if not x else ''))
                if prob:
                    out.append((d, p, u, prob, x, pdf))
            d += dt.timedelta(days=1)
    out.sort(key=lambda r: (r[0], r[1], r[2]), reverse=True)
    return out


# ------------------------------------------------------------------ 2. MOM actions
def actions(state='open', party=None, words=None, start=None, end=None):
    """MOM actions with their meeting, due date and status. state: open / overdue / done / all"""
    w = ['f.Missing = 0']
    if party:
        w.append(f'f.Party = {db.lit(party)}')
    if start:
        w.append(f"f.DocDate >= '{start.isoformat()}'")
    if end:
        w.append(f"f.DocDate <= '{end.isoformat()}'")
    for x in (words or '').split():
        lk = db.lit('%' + x + '%')
        w.append(f'(a.Description LIKE {lk} OR a.Responsible LIKE {lk} OR f.Name LIKE {lk})')
    st = "ISNULL(s.Status, CASE WHEN a.Kind = 'info' THEN 'info' ELSE 'open' END)"
    if state == 'open':
        w.append(f"{st} = 'open'")
    elif state == 'overdue':
        w.append(f"{st} = 'open' AND a.DueDate < CAST(GETDATE() AS date)")
    elif state == 'done':
        w.append(f"{st} = 'done'")
    return db.query(
        f"SELECT a.FileID, a.TableNo, a.RowNo, CONVERT(varchar(10), a.DueDate, 23), a.DueText, a.Kind, {st}, a.Responsible, "
        "a.Section, a.ItemNo, a.Description, CONVERT(varchar(10), f.DocDate, 23), f.DocNo, f.Party, f.Name, f.Path, ISNULL(s.Note, '') "
        "FROM doc.MomAction a JOIN doc.Files f ON f.FileID = a.FileID "
        "LEFT JOIN doc.ActionStatus s ON s.FileID = a.FileID AND s.TableNo = a.TableNo AND s.RowNo = a.RowNo "
        f"WHERE {' AND '.join(w)} ORDER BY CASE WHEN a.DueDate IS NULL THEN 1 ELSE 0 END, a.DueDate, f.DocDate DESC, a.RowNo",
        database=DI.MAIN_DB)


def set_action(file_id, table_no, row_no, status, note=''):
    who = os.environ.get('USERNAME', '')
    db.query(f"MERGE doc.ActionStatus t USING (SELECT {int(file_id)} f, {int(table_no)} tn, {int(row_no)} rn) s "
             "ON t.FileID = s.f AND t.TableNo = s.tn AND t.RowNo = s.rn "
             f"WHEN MATCHED THEN UPDATE SET Status = {db.lit(status)}, Note = {db.lit(note)}, Changed = SYSDATETIME(), ByUser = {db.lit(who)} "
             f"WHEN NOT MATCHED THEN INSERT (FileID, TableNo, RowNo, Status, Note, Changed, ByUser) VALUES (s.f, s.tn, s.rn, "
             f"{db.lit(status)}, {db.lit(note)}, SYSDATETIME(), {db.lit(who)});", database=DI.MAIN_DB)


# ------------------------------------------------------------------ 3. contractor file vs our daily PMS
_ID = re.compile(r'^\s*(activity\s*id|activity\s*code|act\.?\s*id|activity\s*no)\s*$', re.I)


def contractor_id(party):
    for cid, code, name in db.query("SELECT ContractorID, Code, Name FROM dim.Contractor", database=DI.MAIN_DB):
        if DI.party_of(name) == party or DI.party_of(code) == party:
            return int(cid), name
    return None, None


def _sheet_rows(fid, path):
    """{sheet: [(row, {col: text})]} from the library, else straight from the file"""
    cols = ', '.join(f'C{i}' for i in range(1, DI.NCOL + 1))
    r = db.query(f"SELECT Sheet, RowNo, {cols} FROM doc.Sheet WHERE FileID = (SELECT ISNULL(ContentOf, FileID) FROM doc.Files "
                 f"WHERE FileID = {int(fid)}) ORDER BY Sheet, RowNo", database=DI.CNT_DB) if fid else []
    out = {}
    if r:
        for x in r:
            out.setdefault(x[0], []).append((int(x[1]), {i: x[i + 1] for i in range(1, DI.NCOL + 1) if x[i + 1] not in ('', 'NULL')}))
        return out
    from .xlsb import open_any
    tmp = tempfile.mkdtemp(prefix='cmp_', dir=DI.TMP_ROOT if os.path.isdir(DI.TMP_ROOT) else None)
    try:
        local = os.path.join(tmp, 'f' + os.path.splitext(path)[1])
        shutil.copy2(path, local)
        wb = open_any(local)
        for s in wb.sheet_names():
            try:
                out[s] = [(rn, {c: str(v) for c, v in cells.items()}) for rn, cells in wb.rows(s, max_col=DI.NCOL, max_row=6000)]
            except Exception:
                pass
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return out


def their_progress(fid, path):
    """{activity id: dict(name, today, cum, pct, sheet)} from every sheet with an 'Activity ID' column"""
    acts = {}
    for sheet, rows in _sheet_rows(fid, path).items():
        idx = next((i for i, (rn, c) in enumerate(rows[:40]) if any(_ID.match(v) for v in c.values())), None)
        if idx is None:
            continue
        lab = {}
        for rn, c in rows[idx:idx + 3]:
            for k, v in c.items():
                lab[k] = (lab.get(k, '') + ' ' + v).lower()
        c_id = next(k for k, v in rows[idx][1].items() if _ID.match(v))
        find = lambda *ks: next((k for k in sorted(lab) if any(x in lab[k] for x in ks)), None)
        c_name = find('activity name', 'description', 'activity title')
        c_today = find('today')
        c_cum = find('up to now', 'cumulative', 'to date')
        c_pct = next((k for k in sorted(lab, reverse=True) if re.search(r'actual\s*%|actual\s*progress|progress\s*%', lab[k])), None)
        if not (c_today or c_cum or c_pct):
            continue
        for rn, c in rows[idx + 1:]:
            aid = (c.get(c_id) or '').strip()
            if not aid or len(aid) < 3 or _ID.match(aid) or not re.search(r'\d', aid):
                continue
            pct = _n(c.get(c_pct)) if c_pct else None
            if pct is not None and pct > 1.5:
                pct /= 100
            acts[aid] = {'name': (c.get(c_name) or '')[:200] if c_name else '', 'today': _n(c.get(c_today)) if c_today else None,
                         'cum': _n(c.get(c_cum)) if c_cum else None, 'pct': pct, 'sheet': sheet}
    return acts


def our_progress(contractor_id_, day):
    """{activity id: dict} of our daily PMS (contractor sheets) on that day, or the day before it"""
    snap = db.query(f"SELECT TOP 1 SnapshotID, CONVERT(varchar(10), DataDate, 23) FROM dim.Snapshot WHERE SourceType = 'DailyPMS' "
                    f"AND DataDate <= '{day.isoformat()}' ORDER BY DataDate DESC", database=DI.MAIN_DB)
    if not snap:
        return {}, None
    sid, sday = snap[0]
    rows = db.query("SELECT a.ActivityID, a.ActivityName, p.QtyPeriod, p.QtyCum, p.ActualPeriod, p.ActualCum, a.Package, p.SourceSheet "
                    "FROM fact.ContractorProgress p JOIN dim.ContractorActivity a ON a.CActKey = p.CActKey "
                    f"WHERE p.SnapshotID = {sid} AND a.ContractorID = {int(contractor_id_)}", database=DI.MAIN_DB)
    return {r[0]: {'name': r[1], 'today': _n(r[2]), 'cum': _n(r[3]), 'pct_today': _n(r[4]), 'pct': _n(r[5]), 'pkg': r[6], 'sheet': r[7]}
            for r in rows if r[0] not in ('', 'NULL')}, sday


def _close(a, b, tol=0.005):
    if a is None or b is None:
        return a is None and b is None
    return abs(a - b) <= max(tol, abs(b) * tol)


def compare_contractor(party, day, only_problems=False):
    """(rows, info): their daily Excel of that day vs our daily PMS. rows = (status, activity id, name, their today,
    our today, their cumulative, our cumulative, their %, our %, their sheet, our sheet)"""
    cid, cname = contractor_id(party)
    files = db.query(f"SELECT FileID, Path, Name FROM doc.Files WHERE Missing = 0 AND Party = {db.lit(party)} AND DocDate = '{day.isoformat()}' "
                     "AND Ext IN ('.xlsx', '.xlsm', '.xlsb')", database=DI.CNT_DB)
    if not files:
        return [], f'No Excel file from {party} on {day}.'
    if not cid:
        return [], f'{party} has no contractor sheet in our daily PMS (dim.Contractor), nothing to compare with.'
    theirs = {}
    for fid, path, name in files:
        theirs.update(their_progress(fid, path))
    ours, sday = our_progress(cid, day)
    out = []
    for aid in sorted(set(theirs) | set(ours)):
        t, o = theirs.get(aid), ours.get(aid)
        if t and o:
            same_today = _close(t['today'] or 0, o['today'] or 0) or _close(t['today'] or 0, o['pct_today'] or 0)
            same_cum = t['cum'] is None or _close(t['cum'], o['cum'] or 0) or _close(t['cum'], o['pct'] or 0)
            same_pct = t['pct'] is None or _close(t['pct'], o['pct'] or 0, 0.0005)
            st = 'same' if same_today and same_cum and same_pct else 'differs'
        elif t:
            if not (t['today'] or 0):
                continue                         # an activity of theirs with nothing today: not a finding
            st = 'only in their file'
        else:
            if not (o['today'] or o['pct_today'] or 0):
                continue
            st = 'only in our PMS'
        if only_problems and st == 'same':
            continue
        out.append((st, aid, (o or t)['name'], t and t['today'], o and o['today'], t and t['cum'], o and o['cum'],
                    t and t['pct'], o and o['pct'], t and t['sheet'], o and o['sheet']))
    order = {'differs': 0, 'only in their file': 1, 'only in our PMS': 2, 'same': 3}
    out.sort(key=lambda r: (order[r[0]], r[1]))
    n = {k: sum(1 for r in out if r[0] == k) for k in order}
    info = (f'{party} ({cname}) on {day}: their file(s) {", ".join(f[2] for f in files)} - {len(theirs)} activities read; '
            f'our daily PMS of {sday}: {len(ours)} activities.   Same {n["same"]}, differs {n["differs"]}, '
            f'only theirs {n["only in their file"]}, only ours {n["only in our PMS"]}.')
    return out, info


# ------------------------------------------------------------------ 4. next invoice draft
def invoice_draft(package='Overall', day=None):
    """(columns, rows, info): the newest final invoice of the package, lines with an Activity ID get this period's claim
    from our daily PMS (Cum = our ActualCum on the period end, This period = Cum - approved up to last)"""
    q = lambda s: db.query(s, database=DI.MAIN_DB)
    inv = q(f"SELECT TOP 1 InvoiceKey, InvoiceNo, WPANo, Sheet, CONVERT(varchar(10), PeriodTo, 23) FROM inv.vInvoiceLatest "
            f"WHERE Package = {db.lit(package)} AND Lines > 0 ORDER BY InvoiceNo DESC, "
            "CASE WHEN Sheet = 'PMS' THEN 0 WHEN Sheet LIKE 'WPA (Without%' THEN 1 WHEN Sheet LIKE 'WPA%' THEN 2 ELSE 3 END")
    if not inv:
        return [], [], f'No {package} invoice in the database yet.'
    key, ino, wpa, sheet, pto = inv[0]
    snap = q("SELECT TOP 1 SnapshotID, CONVERT(varchar(10), DataDate, 23) FROM dim.Snapshot WHERE SourceType = 'DailyPMS' "
             + (f"AND DataDate <= '{day.isoformat()}' " if day else '') + "ORDER BY DataDate DESC")
    sid, sday = snap[0]
    rows = q("SELECT l.RowNo, l.ActivityID, l.Activity, l.WV, l.WF, l.CumApproved, p.ActualCum FROM inv.Line l "
             "LEFT JOIN dim.Activity a ON a.ActivityID = l.ActivityID "
             f"LEFT JOIN fact.ActivityProgress p ON p.ActivityKey = a.ActivityKey AND p.SnapshotID = {sid} "
             f"WHERE l.InvoiceKey = {key} ORDER BY l.RowNo")
    out, matched = [], 0
    for rn, aid, act, wv, wf, last, cum in rows:
        last, cum = _n(last), _n(cum)
        this = cum - (last or 0) if cum is not None else None
        matched += cum is not None
        out.append([aid if aid != 'NULL' else '', act if act != 'NULL' else '', _n(wv), _n(wf), last, this, cum,
                    'from our PMS' if cum is not None else 'no Activity ID match - fill by hand'])
    cols = ['Activity ID', 'Activity', 'W.V', 'W.F', f'Up to last (approved WPA {wpa})', f'This period (WPA {int(wpa) + 1 if wpa.isdigit() else "?"}) CSM',
            f'Cum. up to {sday} CSM', 'Source']
    info = (f'Based on invoice {ino} ({package}, WPA {wpa}, sheet "{sheet}", period to {pto}); our daily PMS of {sday}. '
            f'{matched} of {len(out)} lines filled from our PMS; the rest need the usual manual entry.')
    return cols, out, info


# ------------------------------------------------------------------ 5. OCR of scanned PDFs
OCR_PS = r'''
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType = WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
$m1 = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
$m2 = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' })[0]
function Aw($op, [Type]$t) { $k = $m1.MakeGenericMethod($t).Invoke($null, @($op)); $k.Wait(-1) | Out-Null; $k.Result }
function AwA($op) { $m2.Invoke($null, @($op)).Wait(-1) | Out-Null }
$eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
$maxp = [int]$env:OCR_MAXPAGES
foreach ($line in [IO.File]::ReadAllLines($env:OCR_LIST, [Text.Encoding]::UTF8)) {
  $id, $path = $line.Split("`t", 2)
  try {
    $f = Aw ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
    $pdf = Aw ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($f)) ([Windows.Data.Pdf.PdfDocument])
    $n = [Math]::Min([int]$pdf.PageCount, $maxp)
    for ($i = 0; $i -lt $n; $i++) {
      $pg = $pdf.GetPage($i)
      $ms = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
      $o = New-Object Windows.Data.Pdf.PdfPageRenderOptions
      $o.DestinationWidth = 2000
      AwA ($pg.RenderToStreamAsync($ms, $o))
      $dec = Aw ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($ms)) ([Windows.Graphics.Imaging.BitmapDecoder])
      $bmp = Aw ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
      $r = Aw ($eng.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
      [Console]::Out.WriteLine((@{id = $id; page = $i + 1; pages = [int]$pdf.PageCount; text = $r.Text} | ConvertTo-Json -Compress))
      $pg.Dispose(); $ms.Dispose()
    }
  } catch {
    [Console]::Out.WriteLine((@{id = $id; page = 0; pages = 0; text = ''; err = $_.Exception.Message} | ConvertTo-Json -Compress))
  }
}
'''


def ocr_languages():
    r = subprocess.run(['powershell', '-NoProfile', '-Command',
                        "Add-Type -AssemblyName System.Runtime.WindowsRuntime; $null=[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]; "
                        "([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | % { $_.LanguageTag }) -join ','"],
                       capture_output=True, text=True, creationflags=0x08000000)
    return r.stdout.strip()


def ocr_pdfs(database, folder=None, max_pages=3, batch=25, log=print, stop=lambda: False, limit=None):
    """scanned PDFs of the library (of one folder, or all) that were not read yet -> doc.Text (Kind 'ocr')"""
    q = lambda s: db.query(s, database=database)
    DI.ensure(database)
    q("IF COL_LENGTH('doc.Files', 'OcrPages') IS NULL ALTER TABLE doc.Files ADD OcrPages int")
    fw = f" AND Path LIKE {db.lit(folder.rstrip(chr(92)) + chr(92) + '%')}" if folder else ''
    todo = q(f"SELECT FileID, Path FROM doc.Files WHERE Missing = 0 AND Ext = '.pdf' AND OcrPages IS NULL{fw} ORDER BY DocDate DESC")
    if limit:
        todo = todo[:limit]
    log(f'OCR: {len(todo)} PDF(s) to read ({database}), first {max_pages} page(s) each; Windows OCR languages: {ocr_languages()}')
    tmp = tempfile.mkdtemp(prefix='ocr_', dir=DI.TMP_ROOT if os.path.isdir(DI.TMP_ROOT) else None)
    ps1 = os.path.join(tmp, 'ocr.ps1')
    open(ps1, 'w', encoding='utf-8-sig').write(OCR_PS)
    done = 0
    try:
        for i in range(0, len(todo), batch):
            if stop():
                log('OCR: stopped - the rest is read next time')
                break
            part = todo[i:i + batch]
            lst = os.path.join(tmp, 'list.txt')
            open(lst, 'w', encoding='utf-8').write('\n'.join(f'{fid}\t{p}' for fid, p in part))
            env = dict(os.environ, OCR_LIST=lst, OCR_MAXPAGES=str(max_pages))
            r = subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ps1], env=env, capture_output=True,
                               text=True, encoding='utf-8', errors='replace', creationflags=0x08000000, timeout=3600)
            text_rows, pages = [], {}
            for line in r.stdout.splitlines():
                try:
                    x = json.loads(line, strict=False)
                except ValueError:
                    continue
                fid = int(x['id'])
                pages[fid] = max(pages.get(fid, 0), int(x.get('pages') or 0))
                if (x.get('text') or '').strip():
                    text_rows.append({'FileID': fid, 'Part': int(x['page']), 'PartTitle': f"page {x['page']}", 'Kind': 'ocr',
                                      'Seq': int(x['page']) * 1000, 'TableNo': None, 'Text': x['text'][:20000]})
            ids = ','.join(str(f) for f, _ in part)
            q(f"DELETE doc.Text WHERE Kind = 'ocr' AND FileID IN ({ids})")
            if text_rows:
                p = os.path.join(tmp, 'ocr.tsv')
                db.write_tsv(p, 'doc.Text', text_rows, database=database)
                db.bcp_in('doc.Text', p, database=database)
            for fid, _ in part:
                q(f"UPDATE doc.Files SET OcrPages = {pages.get(fid, 0)} WHERE FileID = {fid}")
            done += len(part)
            log(f'  OCR {done} / {len(todo)} PDFs, {len(text_rows)} pages with text in this batch')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return done
