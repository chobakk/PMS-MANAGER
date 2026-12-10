"""Every filled cell of every imported Excel file -> the database, so nothing in a file is lost even where no table reads it.

    imp.SourceFile   one row per file content (same SHA1 again = stored once): name, path, kind (ppc.recognize), sheet / cell counts
    imp.FileSheet    the file's sheets in order -> SheetID
    imp.Sheet        one row per distinct sheet content (a sheet copied unchanged into the next day's file is stored once)
    imp.Cell         SheetID, row, column, text or number (page-compressed)
    imp.CellHeader   SheetID, column, header text (the header row found near the top of the sheet)
    imp.CellData     view: file, kind, sheet, address, header, value - the table to query
"""
import hashlib, os, tempfile
from . import db

DDL = """
IF SCHEMA_ID('imp') IS NULL EXEC('CREATE SCHEMA imp');
IF OBJECT_ID('imp.SourceFile') IS NULL
CREATE TABLE imp.SourceFile (FileID int IDENTITY PRIMARY KEY, SHA1 char(40) NOT NULL UNIQUE, FileName nvarchar(400) NOT NULL,
  FilePath nvarchar(1000) NULL, Kind nvarchar(200) NULL, Recognized bit NOT NULL DEFAULT 0, Sheets int NULL, Cells int NULL,
  FileModified datetime2(0) NULL, ImportedAt datetime2(0) DEFAULT SYSDATETIME(), ImportedBy nvarchar(128) DEFAULT SUSER_SNAME());
IF OBJECT_ID('imp.Sheet') IS NULL
CREATE TABLE imp.Sheet (SheetID int IDENTITY PRIMARY KEY, SheetHash char(40) NOT NULL UNIQUE, Cells int NOT NULL, HeaderRow int NULL);
IF OBJECT_ID('imp.FileSheet') IS NULL
CREATE TABLE imp.FileSheet (FileID int NOT NULL, SheetNo int NOT NULL, SheetName nvarchar(200) NOT NULL, SheetID int NOT NULL,
  PRIMARY KEY (FileID, SheetNo));
IF OBJECT_ID('imp.Cell') IS NULL
CREATE TABLE imp.Cell (SheetID int NOT NULL, R int NOT NULL, C smallint NOT NULL, Txt nvarchar(4000) NULL, Num float NULL,
  CONSTRAINT PK_imp_Cell PRIMARY KEY (SheetID, R, C)) WITH (DATA_COMPRESSION = PAGE);
IF OBJECT_ID('imp.CellHeader') IS NULL
CREATE TABLE imp.CellHeader (SheetID int NOT NULL, C smallint NOT NULL, Header nvarchar(400) NOT NULL, PRIMARY KEY (SheetID, C));
IF OBJECT_ID('imp.CellData') IS NULL EXEC('
CREATE VIEW imp.CellData AS
SELECT f.FileID, f.FileName, f.Kind, fs.SheetName, c.R AS [Row], c.C AS Col,
       RTRIM(CASE WHEN c.C <= 26 THEN CHAR(64 + c.C)
            WHEN c.C <= 702 THEN CHAR(64 + (c.C - 1) / 26) + CHAR(65 + (c.C - 1) % 26)
            ELSE CHAR(65 + (c.C - 703) / 676) + CHAR(65 + ((c.C - 703) / 26) % 26) + CHAR(65 + (c.C - 1) % 26) END)
         + CAST(c.R AS varchar(10)) AS Address,
       h.Header, ISNULL(c.Txt, FORMAT(c.Num, ''G15'')) AS Value, c.Num AS NumValue, f.ImportedAt
FROM imp.SourceFile f JOIN imp.FileSheet fs ON fs.FileID = f.FileID JOIN imp.Cell c ON c.SheetID = fs.SheetID
LEFT JOIN imp.CellHeader h ON h.SheetID = c.SheetID AND h.C = c.C');
"""


def _headers(grid):
    """header row = the row in the top 30 with the most text cells; a column's header = that cell, or the label above it"""
    top = [(r, cells) for r, cells in grid[:30]]
    best = max(top, key=lambda rc: sum(isinstance(v, str) for v in rc[1].values()), default=(None, {}))
    if best[0] is None or sum(isinstance(v, str) for v in best[1].values()) < 2:
        return None, {}
    above = dict(top).get(best[0] - 1, {})
    out = {}
    for c in sorted(set(best[1]) | set(above)):
        parts = [str(x).strip() for x in (above.get(c), best[1].get(c)) if isinstance(x, str) and x.strip()]
        if parts:
            out[c] = ' / '.join(parts)[:400]
    return best[0], out


def store(local, name, path=None, kind=None, sha1=None, log=print):
    """local: a readable copy (.xlsx/.xlsm/.xlsb); returns FileID (None = this content was stored before)"""
    from .xlsb import open_any
    from . import recognize
    if sha1 is None:
        h = hashlib.sha1()
        with open(local, 'rb') as f:
            for b in iter(lambda: f.read(1 << 20), b''):
                h.update(b)
        sha1 = h.hexdigest()
    db.query(DDL)
    if db.query(f"SELECT 1 FROM imp.SourceFile WHERE SHA1 = '{sha1}'"):
        return None
    kind = kind or recognize.describe(local)[0]
    wb = open_any(local)
    tmp = tempfile.mkdtemp(prefix='cells_', dir=os.environ.get('TMP') or None)
    sheets, total, new = [], 0, 0
    try:
        for no, s in enumerate(wb.sheet_names(), 1):
            grid = list(wb.rows(s))
            h = hashlib.sha1()
            for r, cells in grid:
                h.update(repr((r, sorted(cells.items(), key=lambda kv: kv[0]))).encode('utf-8', 'replace'))
            sh = h.hexdigest()
            n = sum(len(c) for _, c in grid)
            total += n
            sheets.append((no, s, sh))
            if db.query(f"SELECT 1 FROM imp.Sheet WHERE SheetHash = '{sh}'"):
                continue
            hr, heads = _headers(grid)
            sid = db.query(f"INSERT imp.Sheet (SheetHash, Cells, HeaderRow) OUTPUT INSERTED.SheetID VALUES ('{sh}', {n}, {db.lit(hr)})")[-1][0]
            rows = []
            for r, cells in grid:
                for c, v in cells.items():
                    if isinstance(v, bool):
                        v = 'TRUE' if v else 'FALSE'
                    num = isinstance(v, (int, float))
                    rows.append({'SheetID': sid, 'R': r, 'C': c, 'Txt': None if num else str(v)[:4000], 'Num': float(v) if num else None})
            if rows:
                p = os.path.join(tmp, f'c{no}.tsv')
                db.write_tsv(p, 'imp.Cell', rows)
                db.bcp_in('imp.Cell', p)
            if heads:
                p = os.path.join(tmp, f'h{no}.tsv')
                db.write_tsv(p, 'imp.CellHeader', [{'SheetID': sid, 'C': c, 'Header': t} for c, t in heads.items()])
                db.bcp_in('imp.CellHeader', p)
            new += n
        mod = None
        if path and os.path.exists(path):
            import datetime as dt
            mod = dt.datetime.fromtimestamp(os.path.getmtime(path)).replace(microsecond=0)
        fid = db.query("INSERT imp.SourceFile (SHA1, FileName, FilePath, Kind, Recognized, Sheets, Cells, FileModified) OUTPUT INSERTED.FileID "
                       f"VALUES ('{sha1}', {db.lit(name)}, {db.lit(path)}, {db.lit(kind)}, {0 if kind == 'Unrecognized' else 1}, "
                       f"{len(sheets)}, {total}, {db.lit(mod)})")[-1][0]
        db.query('; '.join(f"INSERT imp.FileSheet (FileID, SheetNo, SheetName, SheetID) SELECT {fid}, {no}, {db.lit(s[:200])}, SheetID "
                           f"FROM imp.Sheet WHERE SheetHash = '{sh}'" for no, s, sh in sheets))
        log(f'   cells: {total:,} in {len(sheets)} sheets kept ({new:,} new, the rest already stored from earlier files) - kind: {kind}')
        return fid
    finally:
        import shutil
        shutil.rmtree(tmp, ignore_errors=True)


def safe_store(local, name, path=None, kind=None, sha1=None, log=print):
    """never stops an import: a failure is only reported"""
    try:
        return store(local, name, path, kind, sha1, log)
    except Exception as e:
        log(f'   note: cells not stored ({str(e)[:200]})')
