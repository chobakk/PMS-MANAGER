"""Document library: every office file of the project shares, indexed in SQL (added 2026-11-18).

Two databases on the same server:
  PPC_Soleh    (main)        doc.Files / doc.Sheet / doc.Text / doc.Link   MOM, letters, invoices (WPA), weekly
                                reports (heavy lift, remain, 6 month plan, holds, remain analysis ...), monthly
                                reports, presentations, planning, contracts ... everything under 1-Office\\2-Phase 2.2
                                except the contractors' scanned daily reports
  PPC_Soleh_Docs (separate)    doc.Files / doc.Sheet / doc.Text / doc.Link   the contractors' own daily files:
                                the contractor folder (their Excel + PDF) and the scanned daily reports folder (PDF); all set in File > Folders
                                -> never mixed into the main database

doc.Files   one row per file: Category, SubCategory, Party (contractor / company), Unit, Topic (HeavyLift, Remain,
           SixMonthPlan, Hold, RemainAnalysis ...), DocDate (from the name, else the folders: 1404\\07) Mehr\\12th),
           DocNo (ARUP-SI-...-ME-0617, EX-2-PCD-002625, letter 029902 ...), WeekDate (weekly meeting), size, path.
doc.Sheet  the Excel contents (.xlsx / .xlsm / .xlsb), C1..C40 as text, up to 5000 rows a sheet; identical files
           (same SHA1) keep one copy (ContentOf = the file that holds it).
doc.Text   text of Word / PowerPoint files (paragraphs + tables), for search and reading MOMs.
doc.Link   relations: same number (pdf + docx of one MOM), a file that mentions another's number, the Excel and
           PDF of one contractor daily report, the invoice and its approval letter.

    python -I -m ppc.docindex [--main] [--cnt] [--no-content] [--limit N]
"""
import datetime as dt, hashlib, os, re, shutil, sys, tempfile, time

from . import db, folders
from .dates import jalali_to_gregorian, gregorian_to_jalali

MAIN_DB = 'PPC_Soleh'
CNT_DB = 'PPC_Soleh_Docs'
OFFICE = folders.get('office')          # all roots: Importer > Folders ... (ppc/folders.py)
SCAN_DAILY = folders.get('scans')
SUBCON = folders.get('contractor')
MAIN_ROOTS = [r for r in (OFFICE,) if r]          # a root that is not set is not read
CNT_ROOTS = [r for r in (SUBCON, SCAN_DAILY) if r]


def _under(p, root):
    """p is root or inside it; an unset root ('') matches nothing"""
    return bool(root) and p.lower().startswith(root.lower())
SKIP_DIRS = {'20-Public Old', '6-Picture', '23-Learning', '22-BI'}
SKIP_EXT = {'.db', '.tmp', '.lnk', '.ini', ''}
EXCEL = ('.xlsx', '.xlsm', '.xlsb')
WORDPPT = ('.docx', '.pptx', '.doc')       # .doc = old Word: converted through the installed Word first
NCOL, MAXROWS, MAXSHEETS, MAXMB = 40, 5000, 40, 150
TMP_ROOT = os.environ.get('TMP') or tempfile.gettempdir()

# ------------------------------------------------------------------ schema
SCHEMA = """
IF SCHEMA_ID('doc') IS NULL EXEC('CREATE SCHEMA doc');
IF OBJECT_ID('doc.Files') IS NULL
CREATE TABLE doc.Files (FileID int NOT NULL PRIMARY KEY, Category varchar(40), SubCategory nvarchar(200), Party nvarchar(100),
  Unit nvarchar(100), Topic varchar(40), Path nvarchar(1000), Folder nvarchar(1000), Name nvarchar(400), Ext varchar(12),
  SizeKB int, Modified datetime2(0), DocDate date, DateSource varchar(20), DocNo nvarchar(120), WeekDate date,
  Title nvarchar(400), Sha1 char(40), ContentOf int, ContentRows int, ContentNote nvarchar(300), Indexed datetime2(0),
  Missing bit NOT NULL DEFAULT 0);
IF OBJECT_ID('doc.Sheet') IS NULL
CREATE TABLE doc.Sheet (FileID int NOT NULL, Sheet nvarchar(120), RowNo int, {cols});
IF OBJECT_ID('doc.Text') IS NULL
CREATE TABLE doc.Text (FileID int NOT NULL, Part int, PartTitle nvarchar(400), Kind varchar(10), Text nvarchar(max));
IF OBJECT_ID('doc.Link') IS NULL
CREATE TABLE doc.Link (FileID int NOT NULL, ToFileID int NOT NULL, Kind varchar(30), Detail nvarchar(200));
IF COL_LENGTH('doc.Files', 'ContentVer') IS NULL ALTER TABLE doc.Files ADD ContentVer int;
IF COL_LENGTH('doc.Text', 'Seq') IS NULL ALTER TABLE doc.Text ADD Seq int, TableNo int;
IF OBJECT_ID('doc.MomAction') IS NULL
CREATE TABLE doc.MomAction (FileID int NOT NULL, TableNo int, RowNo int, Section nvarchar(400), ItemNo nvarchar(20),
  Description nvarchar(4000), Responsible nvarchar(400), DueText nvarchar(100), DueDate date, Kind varchar(12));
IF OBJECT_ID('doc.ActionStatus') IS NULL
CREATE TABLE doc.ActionStatus (FileID int NOT NULL, TableNo int NOT NULL, RowNo int NOT NULL, Status varchar(12),
  Note nvarchar(400), Changed datetime2(0), ByUser nvarchar(100), CONSTRAINT PK_ActionStatus PRIMARY KEY (FileID, TableNo, RowNo));
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_docFiles_Cat')
CREATE INDEX IX_docFiles_Cat ON doc.Files (Category, DocDate) INCLUDE (Party, Topic, DocNo, Name);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_docSheet_File')
CREATE CLUSTERED INDEX IX_docSheet_File ON doc.Sheet (FileID, Sheet, RowNo);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_docText_File')
CREATE CLUSTERED INDEX IX_docText_File ON doc.Text (FileID, Part);
IF NOT EXISTS (SELECT 1 FROM sys.indexes WHERE name = 'IX_docLink_File')
CREATE CLUSTERED INDEX IX_docLink_File ON doc.Link (FileID);
""".replace('{cols}', ', '.join(f'C{i} nvarchar(400)' for i in range(1, NCOL + 1)))


def ensure(database):
    if database == CNT_DB:
        db.query(f"IF DB_ID('{CNT_DB}') IS NULL CREATE DATABASE [{CNT_DB}]", database='master')
        try:
            db.query(f"ALTER DATABASE [{CNT_DB}] SET RECOVERY SIMPLE", database='master')
        except db.SqlError:
            pass
    db.query(SCHEMA, database=database)


# ------------------------------------------------------------------ dates
FA_DIGITS = str.maketrans('۰۱۲۳۴۵۶۷۸۹٠١٢٣٤٥٦٧٨٩', '01234567890123456789')
EN_MON = {m: i for i, m in enumerate(['jan', 'feb', 'mar', 'apr', 'may', 'jun', 'jul', 'aug', 'sep', 'oct', 'nov', 'dec'], 1)}
FA_MON = [('farvardin', 1), ('فروردین', 1), ('ordibehesht', 2), ('ordibehest', 2), ('اردیبهشت', 2), ('khordad', 3), ('kordad', 3),
          ('خرداد', 3), ('tir', 4), ('تیر', 4), ('mordad', 5), ('مرداد', 5), ('shahrivar', 6), ('sharivar', 6), ('shahrevar', 6),
          ('شهریور', 6), ('mehr', 7), ('مهر', 7), ('aban', 8), ('ababn', 8), ('آبان', 8), ('ابان', 8), ('azar', 9), ('آذر', 9),
          ('اذر', 9), ('dey', 10), ('dei', 10), ('دی', 10), ('bahman', 11), ('بهمن', 11), ('esfand', 12), ('اسفند', 12)]


def _mk(y, m, d):
    try:
        if 1300 <= y <= 1500:
            g = jalali_to_gregorian(y, m, d)
            return g if dt.date(2015, 1, 1) <= g <= dt.date(2035, 1, 1) else None
        if 2015 <= y <= 2035:
            return dt.date(y, m, d)
    except (ValueError, TypeError):
        return None
    return None


_PAT = [  # (regex, order)  order: ymd / dmy / d-mon-y / y-mon-d
    (re.compile(r'(?<!\d)((?:20|1[34])\d\d)\s*[.\-_/]\s*(\d{1,2})\s*[.\-_/]\s*(\d{1,2})(?!\d)'), 'ymd'),
    (re.compile(r'(?<!\d)(\d{1,2})\s*[.\-_/]\s*([A-Za-z]{3,9})\s*[.\-_/,]?\s*(20\d\d)(?!\d)'), 'dMy'),
    (re.compile(r'(?<!\d)(20\d\d)\s*[.\-_/]\s*([A-Za-z]{3,9})\s*[.\-_/]?\s*(\d{1,2})(?!\d)'), 'yMd'),
    (re.compile(r'(?<![\d.])(\d{1,2})[.\-_/](\d{1,2})[.\-_/](20\d\d)(?!\d)'), 'dmy'),
    (re.compile(r'(?<!\d)(14\d\d)(\d\d)(\d\d)(?!\d)'), 'ymd'),
    (re.compile(r'(?<!\d)(20[12]\d)(\d\d)(\d\d)(?!\d)'), 'ymd'),
]


def date_in(text):
    """first real date in a file / folder name, or None"""
    t = (text or '').translate(FA_DIGITS)
    found = []
    for rx, order in _PAT:
        for m in rx.finditer(t):
            a, b, c = m.groups()
            try:
                if order == 'ymd':
                    d = _mk(int(a), int(b), int(c))
                elif order == 'dmy':
                    d = _mk(int(c), int(b), int(a))
                elif order == 'dMy':
                    mo = EN_MON.get(b[:3].lower())
                    d = _mk(int(c), mo, int(a)) if mo else None
                else:
                    mo = EN_MON.get(b[:3].lower())
                    d = _mk(int(a), mo, int(c)) if mo else None
            except ValueError:
                d = None
            if d:
                found.append((m.start(), d))
    return min(found)[1] if found else None


def _month_of(part):
    p = part.translate(FA_DIGITS).lower()
    for name, m in FA_MON:
        if re.search(r'(?<![a-z\u0600-\u06ff])' + re.escape(name) + r'(?![a-z\u0600-\u06ff])', p):
            return m, 'fa'
    for name, m in EN_MON.items():
        if re.search(r'(?<![a-z])' + name + r'[a-z]*(?![a-z])', p):
            return m, 'en'
    m = re.fullmatch(r'\s*(\d{1,2})\s*[).\-]?\s*(?:[\-_]\s*(20\d\d|1[34]\d\d))?.*', p)
    if m and 1 <= int(m.group(1)) <= 12:
        return int(m.group(1)), None
    return None, None


def date_from_path(path, root=''):
    d, src = _date_from_path(path, root)
    if d and d > dt.date.today() + dt.timedelta(days=31):
        return None, None              # 'up to Bahman 1405' in a folder name is a plan, not the file's date
    return d, src


def _date_from_path(path, root=''):
    """(date, source): the file name first, then folder names, then year\\month\\day folders"""
    name = os.path.basename(path)
    stem = os.path.splitext(name)[0]
    d = date_in(stem)
    if d:
        return d, 'name'
    try:
        rel = os.path.relpath(os.path.dirname(path), root) if root else os.path.dirname(path)
    except ValueError:                  # file on another drive than root (Soleh's Y:)
        rel = os.path.dirname(path)
    parts = [p for p in rel.split(os.sep) if p not in ('.', '')]
    for p in reversed(parts):
        d = date_in(p)
        if d:
            return d, 'folder'
    year = month = day = None
    for p in parts:
        q = p.translate(FA_DIGITS).strip()
        y = re.search(r'(?<!\d)(20[12]\d|1[34]\d\d)(?!\d)', q)
        if y:
            year, month, day = int(y.group(1)), None, None
            m, mcal = _month_of(q.replace(y.group(1), ' '))
            if m and re.search(r'[A-Za-z؀-ۿ]|^\d{1,2}\s*[-)]', q.replace(y.group(1), '')):
                month = None if (mcal == 'fa' and year > 1600) else m
            continue
        if not year:
            continue
        if month is None:
            m, mcal = _month_of(q)
            if m and not (mcal == 'fa' and year > 1600):
                month = m
            continue
        dd = re.match(r'(\d{1,2})\s*(?:th|st|nd|rd)?(?![\d])', q, re.I)
        if day is None and dd and 1 <= int(dd.group(1)) <= 31:
            day = int(dd.group(1))
    if year and month and not day:
        sm = re.match(r'\s*(\d{1,2})(?![\d.])', stem.translate(FA_DIGITS))       # "06.pdf" / "19-NOV.pdf" inside 2025\\11
        if sm:
            day = int(sm.group(1))
    if year and month and day:
        d = _mk(year, month, day)
        if d:
            return d, 'folders'
    if year and month:
        d = _mk(year, month, 1)
        if d:
            return d, 'month'
    return None, None


# ------------------------------------------------------------------ numbers, parties, categories
_NO = [re.compile(r'\b(ARUP-[A-Z0-9]+(?:-[A-Z0-9]+){1,5}-\d{3,6})\b', re.I),
       re.compile(r'\b(EX-\d-[A-Z]{2,5}-\d{4,8})\b', re.I),
       re.compile(r'\b(\d{4}-(?:[A-Z0-9]{1,6}-){1,5}\d{3,8})\b'),
       re.compile(r'\b([A-Z]{2,4}-DR-[A-Z]{2,4}-\d{3,5})\b'),
       re.compile(r'\b(CN-\d{3}-[A-Z]{2,5}-[A-Z.]{2,8}-\d{3,5})\b'),
       re.compile(r'\b((?:INT|CON|ORC|EST)-ME-\d{3,5})\b'),
       re.compile(r'\b(L-[A-Z]{1,4}-[A-Z]-[A-Z0-9]{2,6}-\d{2,5})\b')]
_FA_NO = re.compile(r'شماره\s*[-:]?\s*([A-Z0-9\-]*\d{3,})')


def doc_no(name):
    s = os.path.splitext(name)[0].translate(FA_DIGITS)
    for rx in _NO:
        m = rx.search(s)
        if m:
            return m.group(1).upper()
    m = _FA_NO.search(s)
    if m:
        return m.group(1)
    m = re.match(r'\s*(0\d{5})\b', s)           # letter numbers 029902 - ...
    if m:
        return m.group(1)
    m = re.search(r'\bATTENDEE-(\d{3,5})\b', s, re.I)
    if m:
        return 'ATTENDEE-' + m.group(1)
    return None


PARTY = [  # (pattern in a folder / file name, party)
    (r'sol+e+h?\s*-?\s*iran|soole|souleh|sooleh|solehiran|\bsoi\b|\bsol\b|sole iran', 'Soleh Iran'),
    (r'ehdas|ehdass|\behd\b|احداث', 'Ehdas'),
    (r'exir|\bexr\b|exgtg|اکسیر', 'Exir Sanaat'),
    (r'sekaf|\bsek\b|farjud|farjoud|\bfrj\b|\bskf\b|فرجود|سکاف', 'Farjud-Sekaf'),
    (r'\bigc\b', 'IGC'), (r'\bici\b', 'ICI'), (r'absan|آبسان', 'Absan'),
    (r'poya|pouya|padra|p\.t\.', 'Pouya Toseh Padra'), (r'\bmsa\b', 'MSA'), (r'\barp\b', 'ARP'),
    (r'consortium|consurtium|کنسرسیوم', 'Consortium'),
]


def party_of(text):
    t = (text or '').lower()
    for rx, p in PARTY:
        if re.search(rx, t):
            return p
    return None


TOPIC = [(r'heavy\s*lift', 'HeavyLift'), (r'remain\w*\s*anal', 'RemainAnalysis'), (r'remain', 'Remain'),
         (r'6\s*-?\s*m(onth)?\s*plan|six\s*month', 'SixMonthPlan'), (r'\bhold', 'Hold'), (r'dwg\s*status', 'DWGStatus'),
         (r'anchor\s*bolt', 'AnchorBolt'), (r'man\s*power|manpower', 'Manpower'), (r'concrete', 'Concrete'),
         (r'piling', 'Piling'), (r'mobili[sz]ation', 'Mobilization'), (r'procurement', 'Procurement'),
         (r's-?curve', 'SCurve'), (r'punch', 'Punch'), (r'invoice|\bwpa\b', 'Invoice')]


def topic_of(path):
    t = path.lower().replace('_', ' ')
    for rx, k in TOPIC:
        if re.search(rx, os.path.basename(t)):
            return k
    for rx, k in TOPIC[:5]:                     # main topics also from the folder
        if re.search(rx, os.path.dirname(t)):
            return k
    return None


def _clean(folder):
    return re.sub(r'^\s*\d+\s*[)\-.]\s*', '', folder).strip()


def rel_to(path, root):
    """path below root; just the file name for a file on another drive (Downloads, Desktop ...)"""
    try:
        return os.path.relpath(path, root)
    except ValueError:                  # relpath cannot go from one drive to another
        return os.path.basename(path)


def classify_main(path):
    rel = rel_to(path, OFFICE)
    parts = rel.split(os.sep)
    top = parts[0] if len(parts) > 1 else ''
    sub = parts[1] if len(parts) > 2 else ''
    info = {'Category': 'Office', 'SubCategory': _clean(top) or 'Root', 'Party': None, 'Unit': None, 'WeekDate': None}
    low = rel.lower()
    if top == '3-MOM & Letter':
        if sub.startswith('01) MOM'):
            info.update(Category='MOM', SubCategory=_clean(parts[2]) if len(parts) > 3 else 'MOM')
            if len(parts) > 4 and not re.match(r'^\d{4}$', parts[3]):
                info['Party'] = party_of(parts[3]) or _clean(parts[3])
        elif sub.startswith('02) Letter'):
            info.update(Category='Letter', SubCategory='Letter')
            if len(parts) > 3 and not re.match(r'^\d{4}$', parts[2]):
                info['Party'] = party_of(parts[2]) or _clean(parts[2])
        elif 'تحویل زمین' in sub:
            info.update(Category='MOM', SubCategory='Land handover')
        elif 'فصل مشترک' in sub:
            info.update(Category='MOM', SubCategory='Interface')
        else:
            info.update(Category='Template', SubCategory=_clean(sub) or 'Format')
    elif top == '2-WPA':
        info.update(Category='Invoice', SubCategory='Storage Tanks' if 'storage tank' in low else 'Overall')
        m = re.search(r'Invoice\s*(\d{1,2})\s', rel)
        info['Unit'] = f'Invoice {int(m.group(1)):02d}' if m else None
    elif top == '4-Reporting':
        k = {'1-Daily Reports': 'DailyReport', '3-Monthly report': 'MonthlyReport', '4-Presentation': 'Presentation',
             '5-Other': 'ReportOther', '6-Demolish': 'ReportOther', '7-Weekly Report': 'WeeklyReport',
             '8-Subcontractor': 'SubcontractorReport'}.get(sub, 'Reporting')
        info.update(Category=k, SubCategory=_clean(parts[2]) if len(parts) > 3 else _clean(sub))
        if k == 'WeeklyReport':
            for i, wk in enumerate(parts[:-1]):
                m = re.match(r'Weekly Meeting (\d{4})\.(\d\d)\.(\d\d)', wk)
                if m:
                    info['WeekDate'] = dt.date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
                    info['SubCategory'] = _clean(parts[i + 1]) if i + 2 < len(parts) else 'Weekly meeting'
                    if 'Old' in parts[:i]:
                        info['SubCategory'] = 'Old - ' + info['SubCategory']
                    break
            else:
                if len(parts) > 3 and parts[2] == 'Old':
                    info['SubCategory'] = 'Old'
    if info['Party'] is None and info['Category'] not in ('Invoice',):
        info['Party'] = party_of(rel)
    return info


CNT_UNITS = [(r'\\report\\100\\', 'Unit 100 Compressor'), (r'\\report\\75\\', 'Unit 75 Gas Compressor'),
             (r'\\report\\gtg\\|\\gtg\\|sgt-?700', 'GTG SGT-700'), (r'\\report\\pr\\|\\pr\s*86|pr-8601', 'PR-8601 / PR-66'),
             (r'\\report\\ssu\\|\\ssu\\', 'SSU'), (r'compressor-100|\\100\\', 'Unit 100 Compressor'),
             (r'compressor-75|\\75\\', 'Unit 75 Gas Compressor'),
             (r'mobili[sz]ation', 'Mobilization'), (r'pil(e|ing)', 'Piling'), (r'site\s*2', 'Site 2')]


OUR_DAILY = folders.get('daily')
_CNT_NAME = re.compile(r'sek-|sekaf|farj|exgtg|exir|\bexr|msa-|igc|\barp\b|\bici\b|frj|\bsoi\b|soleh|sole\s*iran|ehd|ehdas|\bsol\s*\d', re.I)


def route(path):
    """'cnt' = a contractor's own file (separate database PPC_Soleh_Docs), 'main' = everything else"""
    low = path.lower()
    if _under(low, SUBCON) or _under(low, SCAN_DAILY):
        return 'cnt'
    name = os.path.basename(path)
    if _under(low, OUR_DAILY) or re.search(r'daily|\bdr\b|-dr-', name, re.I):
        from .parsers import detect
        if detect(name) or re.match(r'\s*(odcc|csm)', name, re.I):
            return 'main'                        # our own daily report (CSM-DR-P2 ..., the 2023 ODCC-DR)
        if _CNT_NAME.search(name):
            return 'cnt'                         # SEK-075.xlsb, EXGTG.xlsb, ARP.xlsx ... next to ours in 2023
    return 'main'


def classify_cnt(path):
    low = path.lower()
    scan = _under(low, SCAN_DAILY)
    ours = _under(low, OFFICE) and not scan
    if ours:                                     # a contractor daily kept in our own daily folder (2023)
        rel = rel_to(path, OFFICE)
        parts = [os.path.basename(path)]
    else:
        rel = rel_to(path, SCAN_DAILY if scan else SUBCON)
        parts = rel.split(os.sep)
    first = parts[0] if (scan or ours) else (parts[1] if parts[0].upper() == 'PPC' and len(parts) > 1 else parts[0])
    party = party_of(first) or party_of(rel) or (_clean(os.path.splitext(first)[0]) if ours else _clean(first))
    ext = os.path.splitext(low)[1]
    daily = scan or ours or bool(re.search(r'daily|\\report\\|dr-|\bdr\b|-dr-|\\scan\\|\\file\\|گزارش روزانه', low))
    kind = 'PDF' if ext == '.pdf' else ('Excel' if ext in EXCEL + ('.xls',) else 'Other')
    unit = next((u for rx, u in CNT_UNITS if re.search(rx, low)), None)
    src = 'Scan (our share)' if scan else ('Our daily folder' if ours else 'Contractor share')
    return {'Category': 'ContractorDaily' if daily else 'ContractorOther', 'SubCategory': f'{src} - {kind}',
            'Party': party, 'Unit': unit, 'WeekDate': None}


# ------------------------------------------------------------------ walking
def walk(roots, skip_under=(), accept=None):
    """(path, stat) of every file under roots (a root may also be one file); accept(path) filters"""
    def ok_name(f):
        return not (f.startswith('~$') or f.lower() in ('thumbs.db', 'desktop.ini') or os.path.splitext(f)[1].lower() in SKIP_EXT)
    for root in roots:
        if os.path.isfile(root):
            if ok_name(os.path.basename(root)) and (accept is None or accept(root)):
                yield root, os.stat(root)
            continue
        for dp, dns, fns in os.walk(root):
            dns[:] = [d for d in dns if d not in SKIP_DIRS and not any(
                os.path.join(dp, d).lower().startswith(s.lower()) for s in skip_under)]
            for f in fns:
                if not ok_name(f):
                    continue
                p = os.path.join(dp, f)
                if accept is not None and not accept(p):
                    continue
                try:
                    st = os.stat(p)
                except OSError:
                    continue
                yield p, st


# ------------------------------------------------------------------ content
def _txt(v):
    if v is None:
        return ''
    if isinstance(v, float):
        v = int(v) if v == int(v) and abs(v) < 1e15 else round(v, 10)
    return str(v).replace('\t', ' ').replace('\r', ' ').replace('\n', ' ')[:400]


def excel_rows(path, file_id):
    from .xlsb import open_any
    wb = open_any(path)
    out, note = [], []
    for s in wb.sheet_names()[:MAXSHEETS]:
        n = 0
        try:
            for r, cells in wb.rows(s, max_col=NCOL, max_row=None, collect_errors=False):
                if not cells:
                    continue
                n += 1
                if n > MAXROWS:
                    note.append(f'{s}: first {MAXROWS} rows')
                    break
                row = {'FileID': file_id, 'Sheet': s[:120], 'RowNo': r}
                for c, v in cells.items():
                    if 1 <= c <= NCOL:
                        row[f'C{c}'] = _txt(v)
                out.append(row)
        except Exception as e:                  # a chart sheet / odd sheet: skip it, keep the rest
            note.append(f'{s}: {type(e).__name__}')
    return out, '; '.join(note)[:300]


CONTENT_VER = 2          # 2 (2026-11-18): Word / PowerPoint text really stored + MOM actions; files read before are read again

SEP = ' ¦ '
_H_DESC = re.compile(r'شرح|description|subject|موضوع', re.I)
_H_RESP = re.compile(r'مسئول|مسؤول|اقدام\s*کننده|responsib|action\s*by|by\s*whom', re.I)
_H_DATE = re.compile(r'تاریخ|مهلت|date|due|deadline', re.I)
_H_NO = re.compile(r'^\s*(ردیف|no\.?|item|#)\s*$', re.I)


def due_of(txt):
    """'27/08/1405' -> (date, 'date'); 'مستمر' -> (None, 'continuous'); 'جهت اطلاع ...' -> (None, 'info')"""
    t = (txt or '').translate(FA_DIGITS).strip()
    m = re.search(r'(\d{1,2})\s*/\s*(\d{1,2})\s*/\s*(1[34]\d\d|20\d\d)', t) or None
    if m:
        d = _mk(int(m.group(3)), int(m.group(2)), int(m.group(1)))
        if d:
            return d, 'date'
    m = re.search(r'(1[34]\d\d|20\d\d)\s*[/.\-]\s*(\d{1,2})\s*[/.\-]\s*(\d{1,2})', t)
    if m:
        d = _mk(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        if d:
            return d, 'date'
    if re.search(r'مستمر|continu|ongoing', t, re.I):
        return None, 'continuous'
    if re.search(r'اطلاع|info', t, re.I):
        return None, 'info'
    return None, 'other' if t else 'none'


def mom_actions(tables, file_id):
    """the action table of a MOM: header Date | Responsible | Description | No (Persian or English), section rows"""
    out = []
    for tno, rows in tables.items():
        hdr = None
        for rno in sorted(rows)[:4]:
            cells = rows[rno]
            if any(_H_DESC.search(v) for v in cells.values()) and any(_H_RESP.search(v) for v in cells.values()):
                hdr = rno
                break
        if hdr is None:
            continue
        H = rows[hdr]
        col = lambda rx: next((c for c, v in H.items() if rx.search(v)), None)
        c_desc, c_resp, c_date = col(_H_DESC), col(_H_RESP), col(_H_DATE)
        c_no = next((c for c, v in H.items() if _H_NO.search(v)), None)
        section = None
        for rno in sorted(rows):
            if rno <= hdr:
                continue
            cells = rows[rno]
            vals = [v for v in cells.values() if v.strip()]
            if len(vals) == 1 and not cells.get(c_desc):
                section = vals[0][:400]           # a topic row (HSE, quality, planning ...)
                continue
            desc = cells.get(c_desc, '').strip()
            if not desc:
                continue
            due_txt = cells.get(c_date, '').strip() if c_date else ''
            d, kind = due_of(due_txt)
            out.append({'FileID': file_id, 'TableNo': tno, 'RowNo': rno, 'Section': section,
                        'ItemNo': (cells.get(c_no, '') if c_no else '')[:20], 'Description': desc[:4000],
                        'Responsible': (cells.get(c_resp, '') if c_resp else '')[:400], 'DueText': due_txt[:100],
                        'DueDate': d, 'Kind': kind})
    return out


def word_text(path, file_id, actions=False):
    """(text rows, MOM action rows): paragraphs, table rows (cells joined by ' ¦ ') in document order"""
    from . import docs
    r = docs.parse(path)
    d = r[0] if isinstance(r, tuple) else r
    out = []
    for x in d.get('DocText', []):
        out.append({'FileID': file_id, 'Part': x.get('Part'), 'PartTitle': (x.get('PartTitle') or '')[:400], 'Kind': 'text',
                    'Seq': int(x.get('ItemNo') or 0) * 1000, 'TableNo': None, 'Text': x.get('Text') or ''})
    tables = {}
    for c in d.get('DocTable', []):
        t = tables.setdefault(c.get('TableNo') or 0, {})
        t.setdefault(c.get('RowNo') or 0, {})[c.get('ColNo') or 0] = str(c.get('Value') or '')
        t.setdefault('_meta', {})[0] = (c.get('Part'), c.get('PartTitle'), c.get('ItemNo') or 0)
    for tno, rows in tables.items():
        part, title, item = rows.pop('_meta')[0]
        for rno in sorted(rows):
            cells = rows[rno]
            n = max(cells) if cells else 0
            out.append({'FileID': file_id, 'Part': part, 'PartTitle': (title or '')[:400], 'Kind': 'table', 'TableNo': tno,
                        'Seq': int(item) * 1000 + 100 + rno, 'Text': SEP.join(cells.get(i, '') for i in range(1, n + 1))})
    return out, (mom_actions(tables, file_id) if actions else [])


# ------------------------------------------------------------------ main scan
def _log(s):
    print(s, flush=True)


FILE_COLS = ['FileID', 'Category', 'SubCategory', 'Party', 'Unit', 'Topic', 'Path', 'Folder', 'Name', 'Ext', 'SizeKB', 'Modified',
             'DocDate', 'DateSource', 'DocNo', 'WeekDate', 'Title', 'Sha1', 'ContentOf', 'ContentRows', 'ContentNote', 'Indexed', 'Missing']


class Loader:
    """everything goes to SQL in bulk (bcp), a few hundred files at a time"""
    def __init__(self, database, log=_log):
        self.database, self.log = database, log
        self.tmp = tempfile.mkdtemp(prefix='docidx_', dir=TMP_ROOT if os.path.isdir(TMP_ROOT) else None)
        self.buf = {'doc.Files': [], 'doc.Sheet': [], 'doc.Text': [], 'doc.MomAction': []}
        self.replace = []                        # FileIDs re-read: old rows removed before the new ones go in

    def flush(self):
        q = lambda x: db.query(x, database=self.database)
        for i in range(0, len(self.replace), 500):
            ids = ','.join(str(x) for x in self.replace[i:i + 500])
            q(f"DELETE doc.Sheet WHERE FileID IN ({ids}); DELETE doc.Text WHERE FileID IN ({ids}); DELETE doc.MomAction WHERE FileID IN ({ids}); "
              f"DELETE doc.Files WHERE FileID IN ({ids})")
        self.replace.clear()
        for t in ('doc.Files', 'doc.Sheet', 'doc.Text', 'doc.MomAction'):
            rows = self.buf[t]
            if rows:
                p = os.path.join(self.tmp, t.replace('.', '_') + '.tsv')
                db.write_tsv(p, t, rows, database=self.database)
                db.bcp_in(t, p, database=self.database)
                rows.clear()

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


def scan(database, roots, classify, skip_under=(), content=True, limit=None, log=_log, stop=lambda: False, accept=None,
         mark_missing=True):
    """index new / changed files of roots into database; returns counts"""
    ensure(database)
    q = lambda s: db.query(s, database=database)
    known = {}
    for r in q("SELECT FileID, Path, SizeKB, CONVERT(varchar(19), Modified, 120), ISNULL(ContentRows, -1), ISNULL(Sha1, ''), Missing, "
               "ISNULL(ContentVer, 1), Ext FROM doc.Files"):
        known[r[1].lower()] = r
    sha_owner = {r[5]: int(r[0]) for r in known.values() if r[5] and r[4] != '-1' and r[6] == '0'}
    next_id = max([int(r[0]) for r in known.values()] or [0]) + 1
    seen, new, changed, n_content = set(), 0, 0, 0
    L = Loader(database, log)
    t0, done, pend = time.time(), 0, 0
    try:
        for path, st in walk(roots, skip_under, accept):
            if stop():
                break
            seen.add(path.lower())
            mod = dt.datetime.fromtimestamp(int(st.st_mtime))
            size_kb = int(st.st_size // 1024)
            k = known.get(path.lower())
            if k and k[2] == str(size_kb) and k[3] == mod.strftime('%Y-%m-%d %H:%M:%S') and k[6] == '0' and not (
                    content and k[8] in WORDPPT and int(k[7]) < CONTENT_VER):
                continue
            name = os.path.basename(path)
            info = classify(path)
            d, src = date_from_path(path, OFFICE if _under(path, OFFICE) else SUBCON)
            if not d:
                d, src = mod.date(), 'modified'          # last resort: the day the file was saved
            if k:
                fid = int(k[0])
                L.replace.append(fid)
                if k[5] and sha_owner.get(k[5]) == fid:
                    sha_owner.pop(k[5], None)
                changed += 1
            else:
                fid = next_id
                next_id += 1
                new += 1
            row = dict(info, FileID=fid, Path=path, Folder=os.path.dirname(path), Name=name,
                       Ext=os.path.splitext(name)[1].lower()[:12], SizeKB=size_kb, Modified=mod, DocDate=d, DateSource=src,
                       DocNo=doc_no(name), Topic=topic_of(path), Title=os.path.splitext(name)[0][:400],
                       Indexed=dt.datetime.now().replace(microsecond=0), Missing=0, ContentRows=0, ContentVer=CONTENT_VER)
            if content and row['Ext'] in EXCEL + WORDPPT and st.st_size < MAXMB * 1e6 and not _skip_content(path):
                n = _content(L, row, path, sha_owner)
                n_content += n
                pend += n
            L.buf['doc.Files'].append(row)
            done += 1
            if len(L.buf['doc.Files']) >= 300 or pend > 60000:
                L.flush()
                pend = 0
                log(f'  {done} files indexed ({new} new, {changed} changed), {n_content} content rows, {int(time.time() - t0)} s')
            if limit and done >= limit:
                break
        L.flush()
        if mark_missing and not stop() and not limit:
            gone = [k for k in known if k not in seen and known[k][6] == '0']
            for i in range(0, len(gone), 500):
                ids = ','.join(known[g][0] for g in gone[i:i + 500])
                q(f"UPDATE doc.Files SET Missing = 1 WHERE FileID IN ({ids})")
    finally:
        L.close()
    return {'new': new, 'changed': changed, 'content_rows': n_content, 'seconds': int(time.time() - t0)}


def _skip_content(path):
    """our own daily PMS files are already in the database in full (load.py): only listed here"""
    low = path.lower()
    return '\\4-reporting\\1-daily reports\\' in low


def _content(L, row, path, sha_owner):
    fid, ext = row['FileID'], row['Ext']
    try:
        data = open(path, 'rb').read()
    except OSError as e:
        row['ContentNote'] = ('cannot read: ' + str(e))[:300]
        return 0
    sha = hashlib.sha1(data).hexdigest()
    row['Sha1'] = sha
    owner = sha_owner.get(sha)
    if owner and owner != fid:
        row['ContentOf'] = owner
        row['ContentNote'] = f'same file as {owner}'
        return 0
    local = os.path.join(L.tmp, 'f' + ext)
    with open(local, 'wb') as f:
        f.write(data)
    n, note = 0, ''
    try:
        if ext in EXCEL:
            rows, note = excel_rows(local, fid)
            L.buf['doc.Sheet'].extend(rows)
            from . import cells      # the library keeps the first rows / columns only: every cell also goes to imp.Cell, as for loaded files
            cells.safe_store(local, row.get('Name') or os.path.basename(path), path, sha1=sha)
        else:
            if ext == '.doc':
                from . import docs
                local = docs.office_convert(local)
            rows, acts = word_text(local, fid, actions=row.get('Category') in ('MOM', 'Letter', 'WeeklyReport'))
            L.buf['doc.Text'].extend(rows)
            L.buf['doc.MomAction'].extend(acts)
        n = len(rows)
    except Exception as e:
        note = f'not readable: {type(e).__name__} {str(e)[:150]}'
    sha_owner[sha] = fid
    row['ContentRows'] = n
    row['ContentNote'] = note[:300] or None
    return n


# ------------------------------------------------------------------ relations
LINK_SQL = """
DELETE doc.Link;
-- the same document number (MOM docx + its signed pdf, letter + attachment ...)
INSERT doc.Link (FileID, ToFileID, Kind, Detail)
SELECT a.FileID, b.FileID, 'SameNumber', a.DocNo FROM doc.Files a JOIN doc.Files b ON b.DocNo = a.DocNo AND b.FileID <> a.FileID
WHERE a.DocNo IS NOT NULL AND a.Missing = 0 AND b.Missing = 0;
-- the same name in the same folder, other format (x.xlsx + x.pdf)
INSERT doc.Link (FileID, ToFileID, Kind, Detail)
SELECT a.FileID, b.FileID, 'SameName', b.Ext FROM doc.Files a JOIN doc.Files b ON b.Folder = a.Folder AND b.Title = a.Title
AND b.FileID <> a.FileID WHERE a.Missing = 0 AND b.Missing = 0;
-- the same day, party and unit, Excel <-> PDF (contractor daily reports: the file + its signed scan)
INSERT doc.Link (FileID, ToFileID, Kind, Detail)
SELECT a.FileID, b.FileID, 'SameDay', CONVERT(varchar(10), a.DocDate, 23) FROM doc.Files a JOIN doc.Files b
ON b.DocDate = a.DocDate AND b.Party = a.Party AND ISNULL(b.Unit, '') = ISNULL(a.Unit, '') AND b.FileID <> a.FileID
AND ((a.Ext IN ('.xlsx', '.xlsm', '.xlsb', '.xls') AND b.Ext = '.pdf') OR (b.Ext IN ('.xlsx', '.xlsm', '.xlsb', '.xls') AND a.Ext = '.pdf'))
WHERE a.Category IN ('ContractorDaily', 'MOM') AND a.DateSource IN ('name', 'folder', 'folders') AND b.DateSource IN ('name', 'folder', 'folders')
AND a.Missing = 0 AND b.Missing = 0;
-- one file mentions another's number in its name (a letter replying to a letter, an attachment of a letter)
INSERT doc.Link (FileID, ToFileID, Kind, Detail)
SELECT a.FileID, b.FileID, 'Mentions', b.DocNo FROM doc.Files a JOIN doc.Files b ON b.DocNo IS NOT NULL AND LEN(b.DocNo) >= 6
AND a.FileID <> b.FileID AND ISNULL(a.DocNo, '') <> b.DocNo AND a.Name LIKE '%' + b.DocNo + '%'
WHERE a.Missing = 0 AND b.Missing = 0;
-- the same invoice (its Excel, the PDF sent, the approval letter)
INSERT doc.Link (FileID, ToFileID, Kind, Detail)
SELECT a.FileID, b.FileID, 'SameInvoice', a.Unit FROM doc.Files a JOIN doc.Files b ON b.Category = 'Invoice' AND b.Unit = a.Unit
AND b.SubCategory = a.SubCategory AND b.FileID <> a.FileID WHERE a.Category = 'Invoice' AND a.Unit IS NOT NULL AND a.Missing = 0 AND b.Missing = 0;
SELECT Kind, COUNT(*) FROM doc.Link GROUP BY Kind;
"""


def dates_by_number(database, log=_log):
    """daily reports numbered without a date (EHS-DR-CIV-0192.pdf in 2026\\08) AUG): one report a day, so
    date = a dated report of the same series +/- the number difference, kept only if it falls in the folder's month"""
    q = lambda s: db.query(s, database=database)
    rows = q("SELECT FileID, DocNo, CONVERT(varchar(10), DocDate, 23), DateSource FROM doc.Files "
             "WHERE DocNo LIKE '%-DR-%' AND Missing = 0")
    series = {}
    for fid, no, d, src in rows:
        m = re.match(r'(.*-)(\d+)$', no)
        if m and d not in ('', 'NULL'):
            series.setdefault(m.group(1), []).append((int(m.group(2)), dt.date.fromisoformat(d), src, int(fid)))
    fixed = 0
    for s, items in series.items():
        anchors = sorted((n, d) for n, d, src, _ in items if src in ('name', 'folder', 'folders'))
        if not anchors:
            continue
        for n, d, src, fid in items:
            if src not in ('month', 'modified'):
                continue
            an, ad = min(anchors, key=lambda a: abs(a[0] - n))
            g = ad + dt.timedelta(days=n - an)
            if src == 'modified' or (g.year, g.month) == (d.year, d.month):
                q(f"UPDATE doc.Files SET DocDate = '{g.isoformat()}', DateSource = 'by number' WHERE FileID = {fid}")
                fixed += 1
    if fixed:
        log(f'  {fixed} dates worked out from the report number')
    return fixed


def build_links(database, log=_log):
    r = db.query(LINK_SQL, database=database)
    log('  links: ' + ', '.join(f'{k} {n}' for k, n in r))
    return r


def run(main=True, cnt=True, content=True, limit=None, log=_log, stop=lambda: False):
    out = {}
    if cnt:
        log(f'Contractor files -> {CNT_DB} (separate database)')
        out['cnt'] = scan(CNT_DB, CNT_ROOTS + [r for r in (OUR_DAILY,) if r], classify_cnt, content=content, limit=limit, log=log, stop=stop,
                          accept=lambda p: route(p) == 'cnt')
        dates_by_number(CNT_DB, log)
        build_links(CNT_DB, log)
        try:                                           # contractor daily Excels -> cnt.* tables (2026-11-18)
            from . import cntsheets
            cntsheets.build(CNT_DB, log=log, stop=stop)
        except Exception as e:
            log(f'  contractor tables: {type(e).__name__}: {e}')
        log(f"  done: {out['cnt']}")
    if main and not stop():
        log(f'Office files -> {MAIN_DB} (doc schema)')
        out['main'] = scan(MAIN_DB, MAIN_ROOTS, classify_main, skip_under=tuple(r for r in (SCAN_DAILY,) if r), content=content, limit=limit, log=log,
                           stop=stop, accept=lambda p: route(p) == 'main')
        build_links(MAIN_DB, log)
        log(f"  done: {out['main']}")
        try:
            from . import invoices
            invoices.load(log=log, database=MAIN_DB)
        except Exception as e:
            log(f'  invoices: {type(e).__name__}: {e}')
    return out


def index_files(paths, log=_log):
    """the files picked in the Import tab: each into its own library (contractor files -> PPC_Soleh_Docs)"""
    n = 0
    for p in paths:
        if route(p) == 'cnt':
            r = scan(CNT_DB, [p], classify_cnt, log=log, mark_missing=False)
            build_links(CNT_DB, lambda s: None)
            try:                                           # contractor daily Excels -> cnt.* tables (2026-11-18)
                from . import cntsheets
                cntsheets.build(CNT_DB, log=log, stop=lambda: False)
            except Exception as e:
                log(f'  contractor tables: {type(e).__name__}: {e}')
            log(f'{os.path.basename(p)} -> contractor library ({CNT_DB}): {r}')
        else:
            r = scan(MAIN_DB, [p], classify_main, log=log, mark_missing=False)
            build_links(MAIN_DB, lambda s: None)
            log(f'{os.path.basename(p)} -> document library ({MAIN_DB}): {r}')
            if classify_main(p)['Category'] == 'Invoice':
                from . import invoices
                invoices.load(log=log, database=MAIN_DB)
        n += 1
    return n


STOP_FILE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'loads', 'doc_index.stop')


def stop_requested():
    """the Import tab's Stop button writes this file; the scan stops after the current batch"""
    return os.path.exists(STOP_FILE)


def index_folders(folders, content=True, log=_log, stop=stop_requested):
    """new / changed files of these folders, each file into its own library (contractor files -> PPC_Soleh_Docs)"""
    out = {}
    folders = [os.path.normpath(f) for f in folders]
    cnt_f = [f for f in folders if any(f.lower().startswith(r.lower()) or r.lower().startswith(f.lower()) for r in CNT_ROOTS + [r for r in (OUR_DAILY,) if r])
             or route(os.path.join(f, 'x.xlsx')) == 'cnt']
    if cnt_f:
        log(f'Contractor files -> {CNT_DB} (separate database)')
        out['cnt'] = scan(CNT_DB, cnt_f, classify_cnt, content=content, log=log, stop=stop, mark_missing=False,
                          accept=lambda p: route(p) == 'cnt')
        dates_by_number(CNT_DB, log)
        build_links(CNT_DB, log)
        try:                                           # contractor daily Excels -> cnt.* tables (2026-11-18)
            from . import cntsheets
            cntsheets.build(CNT_DB, log=log, stop=stop)
        except Exception as e:
            log(f'  contractor tables: {type(e).__name__}: {e}')
        log(f"  done: {out['cnt']}")
    main_f = [f for f in folders if _under(f, OFFICE) or _under(OFFICE, f)
              or not any(f.lower().startswith(r.lower()) for r in CNT_ROOTS)]
    if main_f and not stop():
        log(f'Office files -> {MAIN_DB} (doc schema)')
        out['main'] = scan(MAIN_DB, main_f, classify_main, skip_under=tuple(r for r in (SCAN_DAILY,) if r), content=content, log=log, stop=stop,
                           mark_missing=False, accept=lambda p: route(p) == 'main')
        build_links(MAIN_DB, log)
        log(f"  done: {out['main']}")
        if any('2-wpa' in f.lower() or _under(OFFICE, f) for f in main_f):
            from . import invoices
            invoices.load(log=log, database=MAIN_DB)
    return out


def where_to(path):
    """short text for the Import tab: what this file is and where it goes"""
    if route(path) == 'cnt':
        c = classify_cnt(path)
        return f"Contractor daily ({c['Party'] or '?'}) -> contractor library (separate database, not the main one)"
    c = classify_main(path)
    names = {'MOM': 'MOM', 'Letter': 'Letter', 'Invoice': 'Invoice (WPA)', 'WeeklyReport': 'Weekly report', 'DailyReport': 'Daily report',
             'MonthlyReport': 'Monthly report', 'Presentation': 'Presentation', 'Template': 'Blank format',
             'SubcontractorReport': 'Subcontractor report', 'ReportOther': 'Report', 'Office': 'Office file' if c['SubCategory'] in (None, '', 'Root') else c['SubCategory']}
    t = topic_of(path)
    return names.get(c['Category'], c['Category']) + (f' - {t}' if t and t != 'Invoice' else '')


if __name__ == '__main__':
    a = sys.argv[1:]
    if '--file' in a:
        index_files([x for x in a if x != '--file'])
        sys.exit(0)
    lim = int(a[a.index('--limit') + 1]) if '--limit' in a else None
    both = '--main' not in a and '--cnt' not in a
    run(main=both or '--main' in a, cnt=both or '--cnt' in a, content='--no-content' not in a, limit=lim)
