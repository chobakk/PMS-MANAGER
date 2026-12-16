"""
Import any file the main loader does not know into PPC_Soleh, schema imp:
Excel (.xlsx/.xlsm; .xlsb/.xls via the installed Excel), .csv, and PowerPoint/Word (.pptx/.docx; .ppt/.doc via Office)
-> imp.DocText / DocTable / DocChart (see ppc/docs.py).  Excel/CSV details:

    python -I generic_import.py <file.xlsx> [--dataset NAME] [--sheets "Sheet1;Sheet2"] [--header-row N] [--dry-run]

- Each sheet becomes the table  imp.[<dataset>]  (one sheet)  or  imp.[<dataset>__<sheet>]  (several sheets).
- Columns come from the header row (found automatically: the first row in the top 30 with at least
  2 text cells, or give --header-row).  Each column is float if every value is a number, else text.
- Every row also gets  _SourceFile, _Sheet, _RowNo, _ImportID, _ImportedAt.
- Importing a file with the same name again REPLACES that file's rows only; other files' rows stay
  (so weekly files with different names pile up as history in one table).
- New columns in a later file are added to the table; a number column that now holds text becomes text.
- Every import is listed in imp.ImportLog.
Standard library only (sqlcmd + bcp), works without internet.
"""
import argparse, datetime as dt, os, re, shutil, sys, tempfile, time, gc, zipfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
from ppc import db  # noqa: E402
from ppc.xlsx import Workbook  # noqa: E402

TMP_ROOT = os.path.join(HERE, 'loads', 'tmp')
LOG = os.path.join(HERE, 'loads', 'load_log.txt')
META = ['_SourceFile', '_FileDate', '_Sheet', '_RowNo', '_ImportID', '_ImportedAt']
PREVIEW = 0      # --preview N (dry run only): first N rows of every sheet as JSON lines for the app
DATE_COL = re.compile(r'^\d{4}-\d{2}-\d{2}$')
MAX_COLS = 1000         # SQL Server allows 1024 columns per table (6 are ours)
MIN_DATE_COLS = 10      # a sheet with this many date headers is split: date columns go to <table>__ByDate as rows


def log(msg):
    line = f'{dt.datetime.now():%Y-%m-%d %H:%M:%S}  {msg}'
    print(line, flush=True)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')


def clean_name(s, maxlen=100):
    s = re.sub(r'[\[\]\'"\t\r\n.;]+', ' ', str(s)).strip()
    s = re.sub(r'\s+', '_', s)
    return (s or 'Col')[:maxlen]


def table_name(s):
    """table names: letters, digits and _ only (bcp cannot take - or spaces), not starting with a digit"""
    s = re.sub(r'[^\w]+', '_', str(s)).strip('_')[:100] or 'Import'
    return 'T_' + s if s[0].isdigit() else s


def default_dataset(filename):
    """file name without extension, dates and version numbers: 'FRJ Cost 2026.10.30 rev2.xlsx' -> 'FRJ_Cost'"""
    s = os.path.splitext(filename)[0]
    s = re.sub(r'\d{2,4}[-_. /]\d{1,2}[-_. /]\d{1,4}', ' ', s)        # 2026.10.30, 1405-08-02
    s = re.sub(r'\b(rev|r|v)\s*\d+\b', ' ', s, flags=re.I)
    s = re.sub(r'\b\d+\b', ' ', s)
    s = re.sub(r'[()\-–]+', ' ', s)
    return table_name(s)


RULES_FILE = os.path.join(HERE, 'generic_rules.json')


def parsers_date(name):
    from ppc import parsers
    return parsers.date_from_name(name)


def rule_for(filename):
    """saved settings for files whose name matches a rule in generic_rules.json (first match wins)"""
    import json
    from ppc import filerules      # PMS MANAGER: the database's rules (imp.FileRule) first
    r = filerules.rule_for(filename)
    if r:
        return r
    if not os.path.exists(RULES_FILE):
        return {}
    try:
        rules = json.load(open(RULES_FILE, encoding='utf-8'))
    except (OSError, ValueError) as e:
        print(f'WARNING: generic_rules.json cannot be read, saved settings ignored: {e}', flush=True)
        return {}
    for r in rules.get('rules', []):
        if re.search(r['match'], filename, re.I):
            return r
    return {}


def ensure_log_table():
    db.query("""
IF SCHEMA_ID('imp') IS NULL EXEC('CREATE SCHEMA imp');
IF OBJECT_ID('imp.ImportLog') IS NULL
CREATE TABLE imp.ImportLog (ImportID int IDENTITY PRIMARY KEY, TableName nvarchar(256), SourceFile nvarchar(400),
  SourcePath nvarchar(1000), SheetName nvarchar(200), RowsLoaded int, ColumnsLoaded int,
  FileModified datetime2(0), ImportedAt datetime2(0) DEFAULT SYSDATETIME(), ImportedBy nvarchar(128) DEFAULT SUSER_SNAME());
IF OBJECT_ID('imp.DocText') IS NULL
CREATE TABLE imp.DocText (_ImportID int, SourceFile nvarchar(400), DocType varchar(20), Part int, PartTitle nvarchar(400),
  ItemNo int, Shape nvarchar(200), [Text] nvarchar(4000));
IF OBJECT_ID('imp.DocTable') IS NULL
CREATE TABLE imp.DocTable (_ImportID int, SourceFile nvarchar(400), DocType varchar(20), Part int, PartTitle nvarchar(400),
  TableNo int, RowNo int, ColNo int, [Value] nvarchar(4000), NumValue float);
IF OBJECT_ID('imp.DocChart') IS NULL
CREATE TABLE imp.DocChart (_ImportID int, SourceFile nvarchar(400), DocType varchar(20), Part int, PartTitle nvarchar(400),
  ChartNo int, ChartTitle nvarchar(400), SeriesNo int, SeriesName nvarchar(400), PointNo int, Category nvarchar(400), [Value] float);
""")


def csv_grid(path):
    """CSV/TXT -> [(row, {col: value})]; delimiter guessed; numbers become float"""
    import csv
    raw = open(path, 'rb').read()
    for enc in ('utf-8-sig', 'cp1256', 'latin-1'):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    try:
        dialect = csv.Sniffer().sniff(text[:20000], delimiters=',;\t|')
    except csv.Error:
        dialect = csv.excel
    grid = []
    for r, row in enumerate(csv.reader(text.splitlines(), dialect), 1):
        cells = {}
        for c, v in enumerate(row, 1):
            v = v.strip()
            if v == '':
                continue
            try:
                cells[c] = float(v.replace(',', '')) if re.fullmatch(r'-?[\d,]*\.?\d+(e-?\d+)?', v, re.I) else v
            except ValueError:
                cells[c] = v
        if cells:
            grid.append((r, cells))
    return grid


def load_rows(table, rows, imp_id, name, tmp):
    """bcp rows into a fixed imp table, then drop the older rows of the same file"""
    for d in rows:
        d['_ImportID'], d['SourceFile'] = imp_id, name
    p = os.path.join(tmp, f'{table}.tsv')
    try:
        db.write_tsv(p, f'imp.{table}', rows)
        db.bcp_in(f'imp.{table}', p)
    except Exception:
        db.query(f"DELETE imp.{table} WHERE _ImportID = {imp_id}")
        raise


def import_document(local, name, path, mtime, tmp, dry):
    from ppc import docs
    res, parts, pics = docs.parse(local)
    kind = 'PowerPoint' if local.lower().endswith('.pptx') else 'Word'
    charts = len({(r['Part'], r['ChartNo']) for r in res['DocChart']})
    tables = len({(r['Part'], r['TableNo']) for r in res['DocTable']})
    log(f'   {kind}: {parts} {"slides" if kind == "PowerPoint" else "headings"}, {len(res["DocText"])} text lines, '
        f'{tables} tables ({len(res["DocTable"])} cells), {charts} charts ({len(res["DocChart"])} points)'
        + (f', {pics} pictures (no data in pictures)' if pics else ''))
    if dry:
        for t in sorted({(r['Part'], r['ChartNo'], r['ChartTitle']) for r in res['DocChart']}, key=lambda x: (x[0], x[1]))[:15]:
            log(f'      chart on {kind == "PowerPoint" and "slide" or "section"} {t[0]}: {t[2] or "(no title)"}')
        return True
    ensure_log_table()
    n = sum(len(v) for v in res.values())
    imp_id = db.query(
        "INSERT imp.ImportLog (TableName, SourceFile, SourcePath, SheetName, RowsLoaded, ColumnsLoaded, FileModified) "
        f"OUTPUT inserted.ImportID VALUES (N'imp.DocText/DocTable/DocChart', {db.lit(name)}, {db.lit(path)}, {db.lit(kind)}, "
        f"{n}, NULL, {db.lit(mtime)})")[-1][0]
    try:
        for t in ('DocText', 'DocTable', 'DocChart'):
            if res[t]:
                load_rows(t, res[t], imp_id, name, tmp)
    except Exception:
        db.query(f"DELETE imp.ImportLog WHERE ImportID = {imp_id}")
        raise
    for t in ('DocText', 'DocTable', 'DocChart'):
        db.query(f"DELETE imp.{t} WHERE SourceFile = {db.lit(name)} AND _ImportID <> {imp_id}")
    log(f'Generic {name}: loaded {n} rows into imp.DocText / DocTable / DocChart')
    return True


def read_sheet(wb, sheet, header_row=None):
    return read_grid(list(wb.rows(sheet, collect_errors=False)), header_row)


def head_text(h):
    """header cell -> text; date headers are Excel serial numbers (46163 -> 2026-05-20); other numbers lose the '.0'"""
    if isinstance(h, float):
        if 20000 < h < 80000 and h.is_integer():
            return (dt.date(1899, 12, 30) + dt.timedelta(days=int(h))).isoformat()
        return str(int(h)) if h.is_integer() else str(h)
    return h


def header_spec(spec, sheet):
    """header setting -> (rows, mode) for one sheet, or None (= find it).
    spec: 9 | '9+10' (join the rows) | '5/3' (row 5, else row 3) | 'PMS-Overall=9+10; QTY Base=5/3; *=4'"""
    if spec is None or str(spec).strip() == '':
        return None
    spec = str(spec)
    if '=' in spec:
        parts = dict((k.strip().lower(), v.strip()) for k, v in (p.split('=', 1) for p in spec.split(';') if '=' in p))
        spec = parts.get(sheet.strip().lower(), parts.get('*'))
        if spec is None:
            return None
    mode = '/' if '/' in spec else '+'
    return [int(x) for x in re.split(r'[+/]', spec) if x.strip()], mode


ERRORS = {'#N/A', '#REF!', '#VALUE!', '#DIV/0!', '#NAME?', '#NUM!', '#NULL!', '#SPILL!', '#CALC!', '#GETTING_DATA'}


def is_err(v):
    """Excel error cells are stored as empty, so a number column with some #N/A stays a number column"""
    return isinstance(v, str) and v.strip().upper() in ERRORS


def read_grid(grid, header_row=None):
    if not grid:
        return None, []
    if isinstance(header_row, tuple):
        hrows, mode = header_row
    else:
        if header_row is None:      # PMS MANAGER: Soleh's sheets have title / report-number rows above the header: take the row
            # with the most text cells in the first 30, plus the row right above / below when it is a second header row
            def txt(c):
                return len({v.strip() for v in c.values() if isinstance(v, str) and v.strip() != '' and not v.startswith('#')})      # distinct: a dragged row repeats one text
            top = grid[:30]
            best = max(top, key=lambda rc: (txt(rc[1]), -rc[0]))
            hrows = [best[0]]
            if txt(best[1]) < 2:
                hrows = [grid[0][0]]
            else:
                near = {r: c for r, c in top}
                tcols = [k for k, v in best[1].items() if isinstance(v, str) and v.strip()]
                for r in (best[0] - 1, best[0] + 1):
                    c = near.get(r)      # a second header row: enough text, and no numbers under the header's text cells
                    if c and txt(c) >= 3 and 2 * txt(c) >= txt(best[1]) and txt(c) > sum(isinstance(c.get(k), float) for k in tcols):
                        hrows.append(r)

                def dates(c):
                    return sum(isinstance(v, float) and v.is_integer() and 20000 < v < 80000 for v in c.values())
                above = [(dates(c), r) for r, c in top if r < min(hrows)]
                if above and max(above)[0] >= 10:      # a row of plan dates above the header (CBS, Overall PMS): keeps the date columns
                    hrows.append(max(above)[1])
                hrows.sort()
        else:
            hrows = [header_row]
        mode = '+'
    byrow = {r: c for r, c in grid if r in hrows}
    head = {}
    for k in sorted({k for r in hrows for k in byrow.get(r, {})}):
        vals = [head_text(byrow.get(r, {}).get(k)) for r in hrows]
        vals = [str(v) for v in vals if v is not None]
        if not vals:
            continue
        if mode == '/':
            head[k] = vals[0]
        else:
            out = []
            for v in vals:                      # 'Activity ID' over 'Activity ID' -> once
                if v not in out:
                    out.append(v)
            dv = [v for v in out if re.fullmatch(r'\d{4}-\d{2}-\d{2}', v)]      # PMS MANAGER: a date over/under a counter or label -> the date
            head[k] = dv[0] if dv and len(hrows) > 1 else ' '.join(out)
    data = [(r, c) for r, c in grid if r > max(hrows)]
    used = sorted({k for _, c in data for k in c} | set(head))
    names, seen = {}, set()
    for k in used:
        h = head.get(k)
        n = clean_name(h if h is not None else f'Col{k}')
        if n.lower() in {m.lower() for m in META}:
            n = n + '_x'
        base, i = n, 2
        while n.lower() in seen:
            n = f'{base}_{i}'; i += 1
        seen.add(n.lower())
        names[k] = n
    # drop columns that have no header and no data
    cols = [k for k in used if head.get(k) is not None or any(k in c for _, c in data)]
    rows = []
    for r, c in data:
        if not any(k in c for k in cols):
            continue
        rows.append((r, {names[k]: (None if is_err(c.get(k)) else c.get(k)) for k in cols}))
    return [names[k] for k in cols], rows


def trim_wide(cols, rows):
    """a sheet too wide for a table is usually cells dragged right to column XFD: drop the columns without a header
    that only repeat the column before them -> (cols, rows, number dropped)"""
    if len(cols) <= MAX_COLS:
        return cols, rows, 0
    values = {c: {} for c in cols}
    for r, d in rows:
        for c, v in d.items():
            if v is not None and c in values:
                values[c][r] = v
    keep, prev = [], None
    for c in cols:
        headless = re.fullmatch(r'Col\d+', c)
        if not (headless and (not values[c] or values[c] == prev)):
            keep.append(c)
        prev = values[c]
    rows = [(r, {c: d.get(c) for c in keep}) for r, d in rows]
    rows = [(r, d) for r, d in rows if any(v is not None for v in d.values())]
    return keep, rows, len(cols) - len(keep)


def col_types(cols, rows):
    t = {}
    for c in cols:
        vals = [d[c] for _, d in rows if d.get(c) is not None]
        t[c] = 'float' if vals and all(isinstance(v, float) for v in vals) else 'nvarchar(4000)'
    return t


def prepare_table(table, types):
    sch, name = table
    full = f'[{sch}].[{name}]'
    exists = db.query(f"SELECT COUNT(*) FROM sys.tables WHERE SCHEMA_NAME(schema_id)='{sch}' AND name=N'{name}'")[0][0] != '0'
    if not exists:
        coldefs = ', '.join(f'[{c}] {ty} NULL' for c, ty in types.items())
        db.query(f"CREATE TABLE {full} ([_SourceFile] nvarchar(400), [_FileDate] date, [_Sheet] nvarchar(200), [_RowNo] int, "
                 f"[_ImportID] int, [_ImportedAt] datetime2(0){', ' + coldefs if coldefs else ''})")
        return
    db.query(f"IF COL_LENGTH(N'{full}', '_FileDate') IS NULL ALTER TABLE {full} ADD [_FileDate] date NULL")
    have = {r[0].lower(): r[1] for r in db.query(
        f"SELECT c.name, ty.name FROM sys.columns c JOIN sys.types ty ON ty.user_type_id=c.user_type_id "
        f"WHERE c.object_id = OBJECT_ID(N'{full}')")}
    for c, ty in types.items():
        if c.lower() not in have:
            db.query(f"ALTER TABLE {full} ADD [{c}] {ty} NULL")
        elif ty.startswith('nvarchar') and have[c.lower()] != 'nvarchar':
            db.query(f"ALTER TABLE {full} ALTER COLUMN [{c}] nvarchar(4000) NULL")


def is_protected(path):
    """True for a password-protected (encrypted) Office file. These are never loaded (user rule 2026-11-10).
    An encrypted .xlsx/.xlsm/.docx/.pptx is an OLE container holding an 'EncryptedPackage' stream."""
    try:
        with open(path, 'rb') as f:
            if f.read(8) != b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1':     # normal zip-based file: not encrypted
                return False
            data = f.read()
    except OSError:
        return False
    return 'EncryptedPackage'.encode('utf-16-le') in data


# ---- folder rules shared by weekly_6m_load.py and the app's "Add folder" (added 2026-11-10)
_OLD = re.compile(r'(^|[^a-z])old([^a-z]|$)')


def skip_dir(d):
    """OLD / Old files / Archive folders hold superseded copies"""
    low = d.strip().lower()
    return bool(_OLD.search(low)) or low.startswith('archive')


def skip_name(n):
    """Excel lock files, 'Copy of ...' and '... -Old' copies"""
    low = n.lower()
    return n.startswith('~$') or low.startswith('copy of') or bool(_OLD.search(low))


def meeting_date(path):
    """date of the 'Weekly Meeting yyyy.mm.dd ...' folder the file sits in (None outside the weekly folders)"""
    for part in reversed(os.path.normpath(os.path.dirname(path)).split(os.sep)):
        m = re.match(r'Weekly Meeting (\d{4})\.(\d\d)\.(\d\d)', part)
        if m:
            return dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
    return None


def in_6m_folder(path):
    """inside ...\\Consurtium\\6 Month Plan (...)\\"""
    return any(re.match(r'6\s*month\s*plan', p, re.I) for p in os.path.normpath(os.path.dirname(path)).split(os.sep))


def sixm_dataset(name):
    """table for a file of the 6 Month Plan folder: the saved rule, else SixM_<file name>"""
    return rule_for(name).get('dataset') or 'SixM_' + default_dataset(name)


def version_rank(path):
    """to keep the newest of several versions: date in the name, then last saved"""
    return (parsers_date(os.path.basename(path)) or dt.date.min, os.path.getmtime(path))


def import_file(path, dataset=None, sheets=None, header_row=None, dry=False, file_date=None):
    """file_date: snapshot date (e.g. the weekly meeting date). With it, the same file name in another week is kept
    as its own snapshot; a reload replaces only that file + date."""
    name = os.path.basename(path)
    from ppc import phase
    other = phase.other_phase_file(path)
    if other:
        log(f'   SKIPPED {name}: file of {phase.PHASES[other]["label"]}, this run is {phase.INFO["label"]} -> {db.DATABASE}')
        return False
    if is_protected(path):
        log(f'   SKIPPED {name}: password-protected file, not loaded')
        return True     # passed over, not a failure (ARUP 2.4.23)
    rule = rule_for(name)
    dataset = table_name(dataset or rule.get('dataset') or default_dataset(name))
    header_row = header_row if header_row not in (None, '') else rule.get('header')
    sheets = sheets or rule.get('sheets')
    if rule:
        log(f"   rule '{rule.get('name', rule['match'])}': table imp.{dataset}" + (f', header {header_row}' if header_row else ''))
    os.makedirs(TMP_ROOT, exist_ok=True)
    tmp = tempfile.mkdtemp(prefix='imp_', dir=TMP_ROOT)
    wb = None
    try:
        ext = os.path.splitext(name)[1].lower()
        local = os.path.join(tmp, 'src' + ext)
        shutil.copy2(path, local)
        mtime = dt.datetime.fromtimestamp(os.path.getmtime(path)).replace(microsecond=0)
        from ppc import docs, parsers
        fdate = file_date or parsers.date_from_name(name)
        same = f"_SourceFile = {db.lit(name)} AND " + (f"_FileDate = {db.lit(fdate)}" if fdate else '_FileDate IS NULL')
        if ext == '.pdf':           # 2026-12-05: a drawing status print: its table -> Excel (kept for the user) -> database
            from ppc import pdftable
            local = os.path.join(tmp, 'src.xlsx')
            pdftable.to_excel(os.path.join(tmp, 'src.pdf'), local, log)
            ext = '.xlsx'
            if not dry:
                keep = os.path.join(os.environ.get('PPC_DATA') or os.path.join(os.path.dirname(os.path.abspath(__file__)), 'loads'),
                                    'Exports', 'PDF to Excel')
                os.makedirs(keep, exist_ok=True)
                try:
                    shutil.copyfile(local, os.path.join(keep, os.path.splitext(name)[0] + '.xlsx'))
                    log(f'   Excel copy: {os.path.join(keep, os.path.splitext(name)[0])}.xlsx')
                except PermissionError:
                    log('   the Excel copy is open in Excel: it was not replaced')
        if ext in ('.xlsx', '.xlsm', '.pptx', '.docx') and not zipfile.is_zipfile(local):
            # an old binary Office file saved under a new-format name (e.g. Cash Flow.xlsx is really .xls)
            old = {'.xlsx': '.xls', '.xlsm': '.xls', '.pptx': '.ppt', '.docx': '.doc'}[ext]
            log(f'   note: {name} is an old {old} file with a {ext} name; converting it')
            os.replace(local, local[:-len(ext)] + old)
            local, ext = local[:-len(ext)] + old, old
        if ext in docs.CONVERT:
            log(f'   converting {ext} with the installed Office (macros off) ...')
            local = docs.office_convert(local)
            ext = os.path.splitext(local)[1].lower()
        if ext in ('.pptx', '.docx'):
            return import_document(local, name, path, mtime, tmp, dry)
        if ext in ('.csv', '.txt'):
            wb = None
            grids = {'csv': csv_grid(local)}
            all_sheets = ['csv']
        else:
            wb = Workbook(local)
            all_sheets = [s for s in wb.sheet_names() if wb.states.get(s) == 'visible']
            grids = None
            if not dry:      # every cell kept (also hidden sheets and what the tables below skip)
                from ppc import cells
                cells.safe_store(local, name, path, log=log)
        if sheets and wb is not None:
            want = {s.strip().lower() for s in sheets}
            todo = [s for s in wb.sheet_names() if s.strip().lower() in want]
            missing = want - {s.strip().lower() for s in todo}
            if missing:
                log(f'   note: sheet(s) not found: {", ".join(sorted(missing))}')
        else:
            todo = all_sheets
        if not dry:
            ensure_log_table()
        total, skipped = 0, []
        for sh in todo:
            hs = header_spec(header_row, sh)
            cols, rows = read_grid(grids[sh], hs) if grids else read_sheet(wb, sh, hs)
            if not cols or not rows:
                log(f'   {sh}: empty, skipped')
                continue
            tname = dataset if len(todo) == 1 else table_name(f'{dataset}__{sh}')
            if not tname.isascii():
                # bcp cannot take non-English table names: keep the English part + a short code of the sheet name
                # (same sheet name -> same code every week); the real sheet name is in _Sheet / imp.ImportLog
                import hashlib
                tname = table_name(f'{dataset}__{"".join(ch for ch in sh if ch.isascii())}') + '_S' +                     hashlib.sha1(sh.strip().encode('utf-8')).hexdigest()[:6]
                tname = re.sub(r'_+', '_', tname)
            if tname.lower() in ('importlog', 'doctext', 'doctable', 'docchart'):
                tname = 'T_' + tname
            dcols = [c for c in cols if DATE_COL.match(c)]
            long_rows = []
            if len(dcols) >= MIN_DATE_COLS:
                # wide day-by-day sheet: keep the row description wide, put every date cell in a long table
                for r, d in rows:
                    for c in dcols:
                        v = d.get(c)
                        if v is not None:
                            long_rows.append({'_RowNo': r, 'Date': c, 'Value': v if isinstance(v, float) else None,
                                              'ValueText': None if isinstance(v, float) else str(v)[:400]})
                dset = set(dcols)
                cols = [c for c in cols if c not in dset]
                rows = [(r, {k: v for k, v in d.items() if k not in dset}) for r, d in rows]
            cols, rows, dropped = trim_wide(cols, rows)
            if dropped:
                log(f'   {sh}: {dropped} columns without a header that only repeat the column before them were left out')
            if len(cols) > MAX_COLS:
                log(f'   {sh}: SKIPPED, {len(cols)} different columns are more than a database table can hold ({MAX_COLS})')
                skipped.append(sh)
                continue
            types = col_types(cols, rows)
            cells, size = [], 600      # PMS MANAGER: SQL Server holds at most 8060 bytes in a row; columns past that go to imp.<table>__Cells
            extra = []
            for c in cols:      # a text value takes up to 24 bytes in the row (longer ones move off the row), a number 8
                w = 8 if types[c] == 'float' else 2 + min(24, 2 * max((len(str(d[c])) for _, d in rows if d.get(c) is not None), default=0))
                if extra or size + w > 6500:
                    extra.append(c)
                else:
                    size += w
            if extra:
                xs = set(extra)
                cells = [{'_RowNo': r, 'Column': c[:200], 'Value': d[c] if isinstance(d[c], float) else None,
                          'ValueText': None if isinstance(d[c], float) else str(d[c])[:4000]} for r, d in rows for c in extra if d.get(c) is not None]
                cols = [c for c in cols if c not in xs]
                rows = [(r, {k: v for k, v in d.items() if k not in xs}) for r, d in rows]
                types = {c: types[c] for c in cols}
                log(f'   {sh}: a row is too wide for one table: the last {len(extra)} columns go to imp.{tname}__Cells ({len(cells)} values)')
            log(f'   {sh} -> imp.{tname}: {len(rows)} rows, {len(cols)} columns '
                f'(header row found, numbers: {sum(t == "float" for t in types.values())})'
                + (f'; {len(dcols)} date columns -> imp.{tname}__ByDate ({len(long_rows)} values)' if long_rows or len(dcols) >= MIN_DATE_COLS else ''))
            if dry:
                log('      columns: ' + ', '.join(cols[:25]) + (' ...' if len(cols) > 25 else ''))
                if PREVIEW:
                    # one machine-readable line per sheet for the app's Preview window
                    import json
                    sample = [[r] + [None if d.get(c) is None else str(d.get(c))[:60] for c in cols] for r, d in rows[:PREVIEW]]
                    print('PREVIEW\t' + json.dumps({'sheet': sh, 'table': f'imp.{tname}', 'rows_total': len(rows),
                                                    'cols': ['Excel row'] + cols, 'rows': sample,
                                                    'types': [types.get(c, '') for c in cols]}, ensure_ascii=False), flush=True)
                continue
            prepare_table(('imp', tname), types)
            imp_id = db.query(
                "INSERT imp.ImportLog (TableName, SourceFile, SourcePath, SheetName, RowsLoaded, ColumnsLoaded, FileModified) "
                f"OUTPUT inserted.ImportID VALUES (N'imp.{tname}', {db.lit(name)}, {db.lit(path)}, {db.lit(sh)}, "
                f"{len(rows)}, {len(cols)}, {db.lit(mtime)})")[-1][0]
            now = f'{dt.datetime.now():%Y-%m-%d %H:%M:%S}'
            out = []
            for r, d in rows:
                d = dict(d)
                d.update({'_SourceFile': name, '_FileDate': fdate, '_Sheet': sh, '_RowNo': r, '_ImportID': imp_id, '_ImportedAt': now})
                out.append(d)
            for d in long_rows:
                d.update({'_SourceFile': name, '_FileDate': fdate, '_Sheet': sh, '_ImportID': imp_id})
            db._cols_cache.pop((db.DATABASE, f'imp.{tname}'), None)
            p = os.path.join(tmp, f'{len(os.listdir(tmp))}.tsv')
            try:
                db.write_tsv(p, f'imp.{tname}', out)
                db.bcp_in(f'imp.{tname}', p)
            except Exception:
                db.query(f"DELETE imp.[{tname}] WHERE _ImportID = {imp_id}; DELETE imp.ImportLog WHERE ImportID = {imp_id}")
                raise
            if long_rows:
                lt = f'{tname}__ByDate'
                db.query(f"IF OBJECT_ID(N'imp.{lt}') IS NULL CREATE TABLE imp.[{lt}] ([_SourceFile] nvarchar(400), [_FileDate] date, "
                         f"[_Sheet] nvarchar(200), [_RowNo] int, [_ImportID] int, [Date] date, [Value] float, [ValueText] nvarchar(400))")
                db._cols_cache.pop((db.DATABASE, f'imp.{lt}'), None)
                p2 = p + '.long.tsv'
                try:
                    db.write_tsv(p2, f'imp.{lt}', long_rows)
                    db.bcp_in(f'imp.{lt}', p2)
                except Exception:
                    db.query(f"DELETE imp.[{tname}] WHERE _ImportID = {imp_id}; DELETE imp.[{lt}] WHERE _ImportID = {imp_id}; "
                             f"DELETE imp.ImportLog WHERE ImportID = {imp_id}")
                    raise
                db.query(f"DELETE imp.[{lt}] WHERE {same} AND _ImportID <> {imp_id}")
            if cells:      # PMS MANAGER: the columns that did not fit in the row (see above)
                ct = f'{tname}__Cells'
                db.query(f"IF OBJECT_ID(N'imp.{ct}') IS NULL CREATE TABLE imp.[{ct}] ([_SourceFile] nvarchar(400), [_FileDate] date, "
                         f"[_Sheet] nvarchar(200), [_RowNo] int, [_ImportID] int, [Column] nvarchar(200), [Value] float, [ValueText] nvarchar(4000))")
                for d in cells:
                    d.update({'_SourceFile': name, '_FileDate': fdate, '_Sheet': sh, '_ImportID': imp_id})
                db._cols_cache.pop((db.DATABASE, f'imp.{ct}'), None)
                p3 = p + '.cells.tsv'
                try:
                    db.write_tsv(p3, f'imp.{ct}', cells)
                    db.bcp_in(f'imp.{ct}', p3)
                except Exception:
                    db.query(f"DELETE imp.[{tname}] WHERE _ImportID = {imp_id}; DELETE imp.[{ct}] WHERE _ImportID = {imp_id}; "
                             f"DELETE imp.ImportLog WHERE ImportID = {imp_id}")
                    raise
                db.query(f"DELETE imp.[{ct}] WHERE {same} AND _ImportID <> {imp_id}")
            # replace: remove the older rows of the same file name
            db.query(f"DELETE imp.[{tname}] WHERE {same} AND _ImportID <> {imp_id}")
            total += len(rows)
        log(f'Generic {name}: checked, nothing written' if dry else f'Generic {name}: loaded {total} rows into imp.{dataset}*')
        if skipped:
            log(f'FAILED {name}: sheet(s) not loaded (too many columns): {", ".join(skipped)}')
        return not skipped
    except Exception as e:
        log(f'FAILED {name}: {e}')
        return False
    finally:
        if wb is not None:
            wb.z.close()
        wb = None
        gc.collect()
        for _ in range(3):
            shutil.rmtree(tmp, ignore_errors=True)
            if not os.path.exists(tmp):
                break
            time.sleep(1)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('files', nargs='+')
    ap.add_argument('--dataset', help='table name under imp (default: file name without dates/numbers)')
    ap.add_argument('--sheets', help='sheet names separated by ; (default: all visible sheets)')
    ap.add_argument('--header-row', help="9 | '9+10' (join rows) | '5/3' (row 5, else 3) | 'SheetA=9+10; SheetB=5/3'")
    ap.add_argument('--dry-run', action='store_true')
    ap.add_argument('--file-date', help='YYYY-MM-DD snapshot date (default: date in the file name)')
    ap.add_argument('--preview', type=int, default=0, help='with --dry-run: print the first N rows of every sheet (for the app)')
    a = ap.parse_args()
    global PREVIEW
    PREVIEW = a.preview
    sheets = [s for s in a.sheets.split(';') if s.strip()] if a.sheets else None
    ok = 0
    for i, f in enumerate(a.files, 1):
        log(f'[{i}/{len(a.files)}] generic import {f}')
        ok += import_file(f, a.dataset, sheets, a.header_row, a.dry_run,
                          dt.date.fromisoformat(a.file_date) if a.file_date else None)
    return 0 if ok == len(a.files) else 1


if __name__ == '__main__':
    sys.exit(main())
