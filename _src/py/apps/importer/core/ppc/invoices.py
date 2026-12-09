"""Invoices (WPA = Work Progress Approval) of Phase 2-2, from 1-Office\\2-Phase 2.2\\2-WPA (added 2026-11-18).

How an invoice is built (studied on Invoice 01..09):
  - every month-ish an "Invoice NN <date>" folder; since Invoice 04 two packages: Overall (Invoice No NN Phase 2-Part 2)
    and Storage Tanks (Storage Tanks WPA NN, contract ARUP-CN-C-208, own WPA numbering);
  - <NN>-Final\\ holds the agreed Excel, <NN>-Final\\Send\\ the PDF/Excel sent, and the employer's approval letter
    EX-2-PCD-<no> - Construction Progress Approval for invoicing (WPA NN).pdf;
  - the sheets (PMS, WPA (Without Storage Tanks), WPA (Storage Tanks and Other Units), PMO PMS, Phase2 ...) all have
    the same block: Activity ID | ROW | Activity | W.V% | W.F% | Up to Last (approved last month) |
    This Period (WPA nn): CSM WPA, Approved | Cum. Up to <period end>: CSM WPA, Approved | SPI;
  - Activity ID is the same key as our PMS (O.2, O.2.CI, O.2.CI.52 ...) -> dim.Activity.ActivityID, and the period
    end ("Cum. Up to 2026-10-22") is a day of our daily PMS -> fact.ActivityProgress of that day.
  So per activity: what CSM claimed (CSM WPA), what the employer approved, and what our daily PMS said that day.

Tables (main database): inv.Invoice (one row per file + sheet), inv.Line (its activities),
views inv.vInvoiceLatest (the final file of each invoice / package / sheet) and inv.vInvoiceVsPMS.
"""
import datetime as dt, os, re, shutil, tempfile

from . import db

SCHEMA = """
IF SCHEMA_ID('inv') IS NULL EXEC('CREATE SCHEMA inv');
IF OBJECT_ID('inv.Invoice') IS NULL
CREATE TABLE inv.Invoice (InvoiceKey int NOT NULL PRIMARY KEY, FileID int, Path nvarchar(1000), FileName nvarchar(400),
  Package nvarchar(60), InvoiceNo int, WPANo int, Sheet nvarchar(120), PeriodFrom date, PeriodTo date,
  IsFinal bit, IsSent bit, Modified datetime2(0), Lines int, Loaded datetime2(0));
IF OBJECT_ID('inv.Line') IS NULL
CREATE TABLE inv.Line (InvoiceKey int NOT NULL, RowNo int, ActivityID nvarchar(80), Activity nvarchar(400), WV float, WF float,
  LastApproved float, ThisCSM float, ThisApproved float, CumCSM float, CumApproved float, SPI float);
"""
VIEWS = ["""
CREATE OR ALTER VIEW inv.vInvoiceLatest AS
SELECT * FROM (SELECT i.*, ROW_NUMBER() OVER (PARTITION BY i.Package, i.InvoiceNo, i.Sheet
       ORDER BY i.IsFinal DESC, i.IsSent ASC, i.Modified DESC) AS rk FROM inv.Invoice i) x WHERE rk = 1
""", """
CREATE OR ALTER VIEW inv.vInvoiceVsPMS AS
SELECT i.Package, i.InvoiceNo, i.WPANo, i.Sheet, i.PeriodFrom, i.PeriodTo, l.RowNo, l.ActivityID, l.Activity, l.WV, l.WF,
       l.LastApproved, l.ThisCSM, l.ThisApproved, l.CumCSM, l.CumApproved, l.SPI,
       s.DataDate AS PMSDate, p.PlanCum AS PMSPlanCum, p.ActualCum AS PMSActualCum,
       l.CumApproved - p.ActualCum AS ApprovedMinusPMS, l.CumCSM - l.CumApproved AS ClaimedNotApproved
FROM inv.vInvoiceLatest i JOIN inv.Line l ON l.InvoiceKey = i.InvoiceKey
OUTER APPLY (SELECT TOP 1 sn.SnapshotID, sn.DataDate FROM dim.Snapshot sn WHERE sn.SourceType = 'DailyPMS'
             AND sn.DataDate <= i.PeriodTo ORDER BY sn.DataDate DESC) s
LEFT JOIN dim.Activity a ON a.ActivityID = l.ActivityID
LEFT JOIN fact.ActivityProgress p ON p.SnapshotID = s.SnapshotID AND p.ActivityKey = a.ActivityKey
"""]


def _num(v):
    if v in (None, ''):
        return None
    try:
        return float(str(v).replace(',', '').replace('%', ''))
    except ValueError:
        return None


def _date(s):
    m = re.search(r'(20\d\d)-(\d\d)-(\d\d)', s or '')
    return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m else None


def parse_sheet(wb, sheet):
    """the invoice block of one sheet -> (head, lines) or None"""
    rows = list(wb.rows(sheet, max_col=40, max_row=30000))
    hdr = None
    for i, (r, cells) in enumerate(rows[:40]):
        txt = {c: str(v) for c, v in cells.items()}
        if any('up to last' in t.lower() for t in txt.values()) and any('this period' in t.lower() for t in txt.values()):
            hdr = i
            break
    if hdr is None:
        return None
    H = {c: str(v).strip() for c, v in rows[hdr][1].items()}
    low = {c: t.lower() for c, t in H.items()}
    find = lambda *keys: next((c for c, t in sorted(low.items()) if any(k in t for k in keys)), None)
    c_id = next((c for c, t in sorted(low.items()) if t == 'activity id'), None) or next(
        (c for c, t in sorted(low.items()) if 'activity id' in t and 'sub' not in t), None)
    c_name = next((c for c, t in sorted(low.items()) if t in ('activity', 'task', 'task name')), None) or find('description', 'task', 'activity name')
    c_wv, c_wf = find('w.v'), find('w.f', 'weight factor')
    c_last, c_this, c_cum, c_spi = find('up to last'), find('this period'), find('cum. up to', 'cum up to'), find('spi')
    if not (c_this and c_cum and (c_id or c_name)):
        return None
    wpa = re.search(r'wpa\s*0*(\d+)', low[c_this])
    period_to = _date(H[c_cum])
    period_from = None
    for r, cells in rows[:hdr]:
        for v in cells.values():
            m = re.search(r'Period\s*:\s*(20\d\d-\d\d-\d\d)\s*~\s*(20\d\d-\d\d-\d\d)', str(v))
            if m:
                period_from, period_to = _date(m.group(1)), _date(m.group(2)) or period_to
    lines = []
    for r, cells in rows[hdr + 2:]:
        aid = str(cells.get(c_id, '')).strip() if c_id else ''
        name = str(cells.get(c_name, '')).strip() if c_name else ''
        if not name:                            # merged title cells: the text sits a few columns right
            lo, hi = min(x for x in (c_name, c_id) if x), (c_wv or c_wf or c_last or c_this)
            name = next((str(cells[c]).strip() for c in range(lo, hi) if isinstance(cells.get(c), str) and cells[c].strip()
                         and c != c_id and not re.fullmatch(r'[\d.]+', cells[c].strip())), '')
        vals = [_num(cells.get(c)) if c else None for c in (c_last, c_this, c_this + 1, c_cum, c_cum + 1)]
        if not (aid or name) or all(v is None for v in vals):
            continue
        lines.append({'RowNo': r, 'ActivityID': aid[:80] or None, 'Activity': name[:400] or None,
                      'WV': _num(cells.get(c_wv)) if c_wv else None, 'WF': _num(cells.get(c_wf)) if c_wf else None,
                      'LastApproved': vals[0], 'ThisCSM': vals[1], 'ThisApproved': vals[2], 'CumCSM': vals[3],
                      'CumApproved': vals[4], 'SPI': _num(cells.get(c_spi)) if c_spi else None})
    return {'WPANo': int(wpa.group(1)) if wpa else None, 'PeriodFrom': period_from, 'PeriodTo': period_to}, lines


def load(log=print, database=None):
    """(re)read every invoice Excel listed in doc.Files (Category Invoice) whose file changed"""
    from .xlsb import open_any
    database = database or db.DATABASE
    q = lambda s: db.query(s, database=database)
    q(SCHEMA)
    for v in VIEWS:
        q("EXEC(N'" + v.replace("'", "''") + "')")          # a view must be alone in its batch
    files = q("SELECT FileID, Path, Name, SubCategory, ISNULL(Unit, ''), CONVERT(varchar(19), Modified, 120) FROM doc.Files "
              "WHERE Category = 'Invoice' AND Missing = 0 AND Ext IN ('.xlsx', '.xlsm', '.xlsb') AND Name NOT LIKE 'Copy of%'")
    have = {(r[0], r[1]) for r in q("SELECT DISTINCT CAST(FileID AS varchar(20)), CONVERT(varchar(19), Modified, 120) FROM inv.Invoice")}
    nxt = int(q("SELECT ISNULL(MAX(InvoiceKey), 0) FROM inv.Invoice")[0][0]) + 1
    tmp = tempfile.mkdtemp(prefix='inv_', dir=os.environ.get('TMP') if os.path.isdir(os.environ.get('TMP') or '') else None)
    heads, lines, n_files = [], [], 0
    try:
        for fid, path, name, pkg, unit, mod in files:
            if (fid, mod) in have:
                continue
            q(f"DELETE inv.Line WHERE InvoiceKey IN (SELECT InvoiceKey FROM inv.Invoice WHERE FileID = {fid}); DELETE inv.Invoice WHERE FileID = {fid}")
            m = re.search(r'(\d+)', unit)
            inv_no = int(m.group(1)) if m else None
            local = os.path.join(tmp, 'x' + os.path.splitext(path)[1])
            try:
                shutil.copy2(path, local)
                wb = open_any(local)
            except Exception as e:
                log(f'  invoice {name}: cannot read ({type(e).__name__})')
                continue
            for sh in wb.sheet_names():
                try:
                    res = parse_sheet(wb, sh)
                except Exception:
                    res = None
                if not res or not res[1]:
                    continue
                head, ls = res
                heads.append(dict(head, InvoiceKey=nxt, FileID=fid, Path=path, FileName=name, Package=pkg, InvoiceNo=inv_no,
                                  Sheet=sh[:120], IsFinal=int(bool(re.search(r'\\\d+-final\\', path.lower()))),
                                  IsSent=int('\\send\\' in path.lower()), Modified=mod, Lines=len(ls),
                                  Loaded=dt.datetime.now().replace(microsecond=0)))
                for x in ls:
                    x['InvoiceKey'] = nxt
                lines += ls
                nxt += 1
            n_files += 1
        for t, rows in (('inv.Invoice', heads), ('inv.Line', lines)):
            if rows:
                p = os.path.join(tmp, t + '.tsv')
                db.write_tsv(p, t, rows, database=database)
                db.bcp_in(t, p, database=database)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    log(f'  invoices: {n_files} files read, {len(heads)} invoice sheets, {len(lines)} lines')
    return len(heads)


if __name__ == '__main__':
    load()
