"""MOM & Letters: register table, advanced search, attachments, OCR, full export (added 2026-11-25).

Everything is read from the document library (doc.* tables of PPC_Soleh, see docindex.py):

    doc.Files       one row per file (MOM / Letter / Template ...)
    doc.Text        Word text + tables, and the OCR text of scanned PDFs / pictures (Kind 'ocr')
    doc.MomAction   the action table of every MOM
    doc.Register    NEW  what the team decides about one MOM / letter: Status, Owner, Reply due, Note
    doc.TextRef     NEW  "this letter's text mentions the number of that letter" (found in Word text / OCR text)

One *register row* = one MOM / letter, whatever the number of files: the Word file and the signed PDF of the same number
are one row (the group). The status is kept on the smallest FileID of the group.

Search syntax (register and the Documents list):
    word1 word2          all words (in the name, the number, the text inside, the actions)
    "land handover"      the exact phrase
    safety OR hse        either word
    -draft               without this word
    no:0617  name:اخطار  text:تعدیل  action:ASME   look only in that place
Persian / Arabic letter and digit variants (ي ی, ك ک, ۱ ١ 1) are found together.

OCR:  Tesseract (Persian + English) when it is installed, else the OCR of Windows (every language pack that is installed;
      Persian = Windows setting "Optional features > Add > Persian (Iran) OCR", see ocr_status()).
"""
import datetime as dt, json, os, re, shutil, subprocess, tempfile, time

from . import db
from . import docindex as DI

MAIN = DI.MAIN_DB
KINDS = ('MOM', 'Letter')
STATUSES = ['Open', 'In progress', 'Closed', 'No action']
ATTACH_WORDS = re.compile(r'پیوست|ضمیمه|attach|annex|enclos|appendix', re.I)
ATTACH_NO = re.compile(r'(?:پیوست|ضمیمه|attach\w*|annex\w*|enclos\w*)[^0-9]{0,40}(\d{3,8})', re.I)


def q(sql, database=MAIN):
    return db.query(sql, database=database)


def nn(v):
    return '' if v in (None, 'NULL') else v


# ------------------------------------------------------------------ schema
_DDL = """
IF OBJECT_ID('doc.Register') IS NULL
CREATE TABLE doc.Register (FileID int NOT NULL PRIMARY KEY, Status varchar(12), Owner nvarchar(100), ReplyDue date,
  Note nvarchar(1000), Changed datetime2(0), ByUser nvarchar(100));
IF OBJECT_ID('doc.TextRef') IS NULL
CREATE TABLE doc.TextRef (FileID int NOT NULL, ToFileID int NOT NULL, RefNo nvarchar(120), CONSTRAINT PK_TextRef PRIMARY KEY (FileID, ToFileID));
IF COL_LENGTH('doc.Files', 'OcrPages') IS NULL ALTER TABLE doc.Files ADD OcrPages int;
IF COL_LENGTH('doc.Files', 'OcrEngine') IS NULL ALTER TABLE doc.Files ADD OcrEngine varchar(60);
"""
_ready = []


def ensure():
    """tables of the register (once per program run; every sqlcmd / helper call costs about 2 seconds)"""
    if not _ready:
        q(DI.SCHEMA + _DDL)
        _ready.append(1)


def multi(parts, width=12):
    """several SELECTs in ONE round trip: parts = [(tag, 'FROM ... WHERE ...', [column expressions])] -> {tag: [rows]}
       (every cell is flattened to one line; short selects are padded with NULL)"""
    sel = []
    for tag, frm, cols in parts:
        cells = [f"REPLACE(REPLACE(REPLACE(CAST({c} AS nvarchar(max)), CHAR(9), ' '), CHAR(13), ' '), CHAR(10), ' ')" for c in cols]
        cells += ['NULL'] * (width - len(cells))
        sel.append(f"SELECT '{tag}' AS t, " + ', '.join(cells) + ' ' + frm)
    out = {t: [] for t, _, _ in parts}
    n = {t: len(c) for t, _, c in parts}
    for r in q(' UNION ALL '.join(sel)):
        out[r[0]].append(r[1:1 + n[r[0]]])
    return out


# ------------------------------------------------------------------ search
_AR2FA = str.maketrans({'ي': 'ی', 'ى': 'ی', 'ك': 'ک', 'ة': 'ه', 'ۀ': 'ه'})
_FA2AR = str.maketrans({'ی': 'ي', 'ک': 'ك'})
_TO_FADIG = str.maketrans('0123456789', '۰۱۲۳۴۵۶۷۸۹')
_TO_ARDIG = str.maketrans('0123456789', '٠١٢٣٤٥٦٧٨٩')


def variants(term):
    """the spellings of one search word: Persian / Arabic yeh and kaf, ASCII / Persian / Arabic-Indic digits, ZWNJ or space"""
    t = (term or '').translate(DI.FA_DIGITS).translate(_AR2FA)
    out = [t]
    if '\u200c' in t:
        out += [t.replace('\u200c', ' '), t.replace('\u200c', '')]
    if re.search('[یک]', t):
        out.append(t.translate(_FA2AR))
    if re.search(r'\d', t):
        out += [t.translate(_TO_FADIG), t.translate(_TO_ARDIG)]
    seen, res = set(), []
    for v in out:
        if v and v not in seen:
            seen.add(v)
            res.append(v)
    return res[:6]


def _like(v):
    return db.lit('%' + v.replace('[', '[[]').replace('%', '[%]').replace('_', '[_]') + '%')


def parse_query(text):
    """'safety "land handover" -draft OR hse no:0617' -> [{'alts': [(term, field)], 'neg': bool}]  (clauses are AND-ed)"""
    toks = re.findall(r'(-?)(?:(\w+):)?"([^"]+)"|(-?)(?:(\w+):)?(\S+)', text or '')
    clauses, join_or = [], False
    for neg1, f1, quoted, neg2, f2, word in toks:
        neg, field, term = (neg1, f1, quoted) if quoted else (neg2, f2, word)
        if not quoted and term == 'OR' and not neg and not field:
            join_or = True
            continue
        field = field.lower() if field and field.lower() in ('no', 'name', 'text', 'action') else None
        if field is None and f1 or field is None and f2:
            term = (f1 or f2) + ':' + term                  # "12:30" is a word, not a field
        if join_or and clauses and not neg and not clauses[-1]['neg']:
            clauses[-1]['alts'].append((term, field))
        else:
            clauses.append({'alts': [(term, field)], 'neg': bool(neg)})
        join_or = False
    return clauses


def _term_sql(term, field, inside):
    lk = [_like(v) for v in variants(term)]

    def anyv(expr):
        return '(' + ' OR '.join(f'{expr} LIKE {l}' for l in lk) + ')'
    own = 'ISNULL(f.ContentOf, f.FileID)'
    p = []
    if field in (None, 'name', 'no'):
        p += [anyv('f.Name'), anyv('f.DocNo')]
        if field is None:
            p += [anyv('f.Folder')]
    if inside and field in (None, 'text'):
        p.append(f'{own} IN (SELECT FileID FROM doc.Text WHERE {anyv("Text")})')
        p.append(f'{own} IN (SELECT FileID FROM doc.Sheet WHERE ' + ' OR '.join(anyv(f'C{i}') for i in range(1, 11)) + ')')
    if inside and field in (None, 'action'):
        p.append(f'f.FileID IN (SELECT FileID FROM doc.MomAction WHERE {anyv("Description")} OR {anyv("Responsible")} OR {anyv("Section")})')
    return '(' + ' OR '.join(p) + ')' if p else '(1 = 0)'


def search_where(text, inside=True):
    """(sql condition on doc.Files alias f or '', [positive words for highlighting])"""
    conds, words = [], []
    for c in parse_query(text):
        s = ' OR '.join(_term_sql(t, f, inside) for t, f in c['alts'])
        conds.append(('NOT (' if c['neg'] else '(') + s + ')')
        if not c['neg']:
            words += [t for t, f in c['alts']]
    return ' AND '.join(conds), words


def _snippet(text, words, width=70):
    t = ' '.join((text or '').split())
    low = t.lower()
    best = None
    for w in words:
        for v in variants(w):
            i = low.find(v.lower())
            if i >= 0 and (best is None or i < best[0]):
                best = (i, len(v))
    if best is None:
        return t[:2 * width]
    a = max(0, best[0] - width)
    return ('…' if a else '') + t[a:best[0] + best[1] + width] + ('…' if best[0] + best[1] + width < len(t) else '')


def snippets(fids, words):
    """{FileID: 'where: …text around the first match…'} for the files of a search"""
    out = {}
    if not fids or not words:
        return out
    fids = list(fids)
    anyw = ' OR '.join(f'{{c}} LIKE {_like(v)}' for w in words for v in variants(w))
    for i in range(0, len(fids), 300):
        ids = ','.join(str(x) for x in fids[i:i + 300])
        for fid, kind, title, text in q(
                f"SELECT f.FileID, t.Kind, ISNULL(t.PartTitle, ''), LEFT(t.Text, 3000) FROM doc.Files f JOIN doc.Text t "
                f"ON t.FileID = ISNULL(f.ContentOf, f.FileID) WHERE f.FileID IN ({ids}) AND ({anyw.format(c='t.Text')}) ORDER BY t.FileID, t.Part, t.Seq"):
            fid = int(fid)
            if fid not in out:
                lab = {'ocr': 'scan', 'table': 'table', 'text': 'text'}.get(kind, kind)
                out[fid] = f'[{lab}{" " + title if kind == "ocr" else ""}] ' + _snippet(text, words)
        for fid, desc in q(f"SELECT FileID, LEFT(Description, 1500) FROM doc.MomAction WHERE FileID IN ({ids}) AND "
                           f"({anyw.format(c='Description')} OR {anyw.format(c='Responsible')})"):
            out.setdefault(int(fid), '[action] ' + _snippet(desc, words))
    return out


# ------------------------------------------------------------------ attachments
def _num_in(s):
    return DI.doc_no(s) or None


ATTACH_PARTS = [('L', "FROM doc.Link WHERE Kind = 'Mentions'", ['FileID', 'ToFileID']),
                ('R', 'FROM doc.TextRef', ['FileID', 'ToFileID']),
                ('N', "FROM doc.Files WHERE Missing = 0 AND Category IN ('MOM', 'Letter')", ['FileID', 'Name', 'Folder', 'DocNo'])]


def attach_index(data=None):
    """{FileID: {(how, ToFileID)}}  everything that belongs to a letter / MOM besides its own files:
         Attachment   a file named "... پیوست نامه شماره 0669" / "attachment of letter 0669" next to / under it
         Mentions     the file name carries the other number (docindex 'Mentions' links)
         Text         the text inside (Word / OCR) names the other number
       and the same the other way round ('Attachment of', 'Mentioned in', 'Mentioned in (text)')"""
    data = data or multi(ATTACH_PARTS)
    out = {}

    def add(a, b, how, back):
        a, b = int(a), int(b)
        if a != b:
            out.setdefault(a, set()).add((how, b))
            out.setdefault(b, set()).add((back, a))
    for a, b in data['L']:
        add(a, b, 'Mentions (name)', 'Mentioned in (name)')
    for a, b in data['R']:
        add(a, b, 'Text mentions', 'Mentioned in (text)')
    rows = data['N']
    by_no = {}
    for fid, name, folder, no in rows:
        for key in {no, re.sub(r'^\D*0*', '', no or '')}:
            if key and key != 'NULL' and len(key) >= 3:
                by_no.setdefault(key, []).append((int(fid), folder))
    for fid, name, folder, no in rows:
        m = ATTACH_NO.search(name.translate(DI.FA_DIGITS))
        if not m:
            continue
        num = m.group(1)
        for key in (num, num.lstrip('0')):
            for tid, tfolder in by_no.get(key, []):
                if tid != int(fid) and (tfolder == folder or folder.startswith(tfolder) or tfolder.startswith(folder)):
                    add(tid, fid, 'Attachment', 'Attachment of')
    return out


def attachments(fids):
    """rows for the Attachments tab of the group fids: (how, FileID, date, name, folder, path, ext)"""
    ensure()
    idx = attach_index()
    mine = {int(f) for f in fids}
    found = {}
    for f in mine:
        for how, t in idx.get(f, ()):
            if t not in mine:
                found.setdefault(t, set()).add(how)
    if not found:
        return []
    ids = ','.join(str(i) for i in found)
    out = []
    for fid, d, name, folder, path, ext in q(f"SELECT FileID, CONVERT(varchar(10), DocDate, 23), Name, Folder, Path, Ext FROM doc.Files "
                                              f"WHERE FileID IN ({ids}) AND Missing = 0 ORDER BY DocDate DESC, Name"):
        out.append((' + '.join(sorted(found[int(fid)])), int(fid), nn(d), name, folder, path, ext))
    out.sort(key=lambda r: (0 if r[0].startswith('Attachment') else 1, r[2] or '', r[3]))
    return out


def build_text_refs(log=print):
    """read the text of every MOM / letter (Word + OCR) and note which other numbers it names -> doc.TextRef"""
    ensure()
    files = {}
    for fid, no, name in q("SELECT FileID, DocNo, Name FROM doc.Files WHERE Missing = 0 AND DocNo IS NOT NULL AND LEN(DocNo) >= 5 "
                           "AND Category IN ('MOM', 'Letter')"):
        files.setdefault(no.upper(), []).append(int(fid))
        short = re.sub(r'^.*?-0*(\d{3,})$', r'\1', no)
        if short != no and len(short) >= 4:
            files.setdefault('#' + short, []).append(int(fid))
    rx = re.compile('|'.join(r.pattern for r in DI._NO) + r'|(?<!\d)(0\d{5})(?!\d)', re.I)
    refs = {}
    for fid, text in q("SELECT f.FileID, t.Text FROM doc.Files f JOIN doc.Text t ON t.FileID = ISNULL(f.ContentOf, f.FileID) "
                       "WHERE f.Missing = 0 AND f.Category IN ('MOM', 'Letter') AND t.Kind IN ('text', 'ocr', 'table')"):
        s = text.translate(DI.FA_DIGITS)
        for m in rx.finditer(s):
            key = next((g for g in m.groups() if g), '').upper()
            for t in files.get(key, []) + files.get('#' + key.lstrip('0'), [] if len(key) < 5 else []):
                if t != int(fid):
                    refs[(int(fid), t)] = key
    q("DELETE doc.TextRef")
    rows = list(refs.items())
    for i in range(0, len(rows), 400):
        q('INSERT doc.TextRef (FileID, ToFileID, RefNo) VALUES ' + ','.join(f'({a}, {b}, {db.lit(k)})' for (a, b), k in rows[i:i + 400]))
    log(f'  {len(rows)} references between documents found inside the text')
    return len(rows)


# ------------------------------------------------------------------ the register
def _subject(name, no, actions):
    stem = os.path.splitext(name)[0]
    s = stem
    if no and stem.upper().startswith(no.upper()):
        s = stem[len(no):]
    s = re.sub(r'^\s*(cc\b)?\s*[-–:]*\s*', '', s, flags=re.I).strip()
    s = re.sub(r'^(PDF_)', '', s).strip()
    if len(s) < 4 and actions:
        return actions[0][:110]
    return s or stem


def register(kinds=KINDS, words='', inside=True, party=None, start=None, end=None):
    """one row (dict) per MOM / letter (the Word + signed PDF of one number are one row), newest first.
       Search: only the rows of the matching files are returned, with 'found' = where the words were found"""
    ensure()
    kl = ','.join(db.lit(k) for k in kinds)
    w = [f'f.Missing = 0 AND f.Category IN ({kl})']
    if start:
        w.append(f"f.DocDate >= '{start.isoformat()}'")
    if end:
        w.append(f"f.DocDate <= '{end.isoformat()}'")
    if party:
        w.append(f'f.Party = {db.lit(party)}')
    cond = None
    if words.strip():
        cond, hl = search_where(words, inside)
    else:
        hl = []
    parts = [('F', f"FROM doc.Files f WHERE {' AND '.join(w)}",
              ['f.FileID', 'f.Category', 'f.SubCategory', 'f.Party', "CONVERT(varchar(10), f.DocDate, 23)", 'f.DocNo', 'f.Name', 'f.Ext', 'f.Path',
               'ISNULL(f.ContentRows, 0)', 'f.OcrPages', 'f.ContentNote']),
             ('T', 'FROM doc.Text t GROUP BY t.FileID', ['t.FileID', 'COUNT(*)']),
             ('A', "FROM doc.MomAction a LEFT JOIN doc.ActionStatus s ON s.FileID = a.FileID AND s.TableNo = a.TableNo AND s.RowNo = a.RowNo GROUP BY a.FileID",
              ['a.FileID', 'COUNT(*)', "SUM(CASE WHEN ISNULL(s.Status, CASE WHEN a.Kind = 'info' THEN 'info' ELSE 'open' END) = 'open' THEN 1 ELSE 0 END)",
               "SUM(CASE WHEN ISNULL(s.Status, 'open') = 'open' AND a.DueDate < CAST(GETDATE() AS date) THEN 1 ELSE 0 END)",
               "CONVERT(varchar(10), MIN(CASE WHEN ISNULL(s.Status, 'open') = 'open' THEN a.DueDate END), 23)", 'MIN(LEFT(a.Description, 140))']),
             ('G', 'FROM doc.Register', ['FileID', 'Status', 'Owner', "CONVERT(varchar(10), ReplyDue, 23)", 'Note', "CONVERT(varchar(16), Changed, 120)", 'ByUser'])]
    if cond:
        parts.append(('M', f"FROM doc.Files f WHERE {' AND '.join(w)} AND ({cond})", ['f.FileID']))
    data = multi(parts + ATTACH_PARTS)
    files = data['F']
    matched = {int(r[0]) for r in data['M']} if cond else None
    texts = {int(a): int(n) for a, n in data['T']}
    acts = {int(fid): (int(tot), int(op or 0), int(od or 0), nn(nxt), first) for fid, tot, op, od, nxt, first in (r[:6] for r in data['A'])}
    reg = {int(r[0]): r for r in data['G']}
    att = attach_index(data)
    groups = {}
    for fid, cat, sub, party_, d, no, name, ext, path, rows_, ocr, note in files:
        fid = int(fid)
        key = (cat, no.upper()) if no not in ('NULL', '', None) else (cat, 'F%d' % fid)
        groups.setdefault(key, []).append({'fid': fid, 'cat': cat, 'sub': nn(sub), 'party': nn(party_), 'date': nn(d), 'no': nn(no), 'name': name,
                                           'ext': ext, 'path': path, 'rows': int(rows_), 'ocr': nn(ocr), 'note': nn(note)})
    out = []
    for key, mem in groups.items():
        ids = sorted(m['fid'] for m in mem)
        if matched is not None and not (set(ids) & matched):
            continue
        mem.sort(key=lambda m: (0 if m['ext'] in ('.docx', '.doc') else 1, m['fid']))
        p = mem[0]
        gid = ids[0]
        a_tot = sum(acts.get(i, (0, 0, 0, '', ''))[0] for i in ids)
        a_open = sum(acts.get(i, (0, 0, 0, '', ''))[1] for i in ids)
        a_late = sum(acts.get(i, (0, 0, 0, '', ''))[2] for i in ids)
        nxt = min([acts[i][3] for i in ids if i in acts and acts[i][3]] or [''])
        first_act = next((acts[i][4] for i in ids if i in acts), '')
        r = reg.get(gid)
        n_text = sum(texts.get(i, 0) for i in ids)
        att_set = {t for i in ids for how, t in att.get(i, ()) if t not in ids}
        status = r[1] if r and r[1] not in ('NULL', '') else ''
        auto = ''
        if not status and a_tot:
            auto = 'Open' if a_open else 'Closed'
        out.append({'gid': gid, 'view': p['fid'], 'ids': ids, 'kind': p['cat'], 'group': p['sub'], 'party': p['party'] or next((m['party'] for m in mem if m['party']), ''),
                    'date': p['date'], 'no': p['no'], 'name': p['name'], 'subject': _subject(p['name'], p['no'], [first_act] if first_act else []),
                    'files': [m['name'] for m in mem], 'paths': [m['path'] for m in mem], 'exts': sorted({m['ext'].strip('.') for m in mem}),
                    'n_files': len(mem), 'n_att': len(att_set), 'a_tot': a_tot, 'a_open': a_open, 'a_late': a_late, 'next_due': nxt,
                    'status': status or auto, 'status_set': bool(status), 'owner': nn(r[2]) if r else '', 'reply_due': nn(r[3]) if r else '',
                    'note': nn(r[4]) if r else '', 'n_text': n_text, 'ocr': any(m['ocr'] != '' for m in mem), 'found': ''})
    out.sort(key=lambda x: (x['date'] or '', x['no']), reverse=True)
    if hl and out:
        sn = snippets([i for x in out[:600] for i in x['ids']], hl)
        for x in out[:600]:
            x['found'] = next((sn[i] for i in x['ids'] if i in sn), 'name / number / folder')
    return out, hl


def set_register(fids, status=None, owner=None, reply_due=None, note=None, clear=False):
    """save the team's decision on the groups (gid = FileID): only the fields that are given change"""
    ensure()
    who = os.environ.get('USERNAME', '')
    for f in fids:
        cur = q(f"SELECT Status, Owner, CONVERT(varchar(10), ReplyDue, 23), Note FROM doc.Register WHERE FileID = {int(f)}")
        c = [nn(x) for x in cur[0]] if cur else ['', '', '', '']
        if clear:
            q(f"DELETE doc.Register WHERE FileID = {int(f)}")
            continue
        st = c[0] if status is None else status
        ow = c[1] if owner is None else owner
        rd = c[2] if reply_due is None else reply_due
        nt = c[3] if note is None else note
        rds = db.lit(rd) if rd else 'NULL'
        q(f"MERGE doc.Register t USING (SELECT {int(f)} f) s ON t.FileID = s.f "
          f"WHEN MATCHED THEN UPDATE SET Status = {db.lit(st)}, Owner = {db.lit(ow)}, ReplyDue = {rds}, Note = {db.lit(nt)}, "
          f"Changed = SYSDATETIME(), ByUser = {db.lit(who)} "
          f"WHEN NOT MATCHED THEN INSERT (FileID, Status, Owner, ReplyDue, Note, Changed, ByUser) VALUES ({int(f)}, {db.lit(st)}, {db.lit(ow)}, {rds}, "
          f"{db.lit(nt)}, SYSDATETIME(), {db.lit(who)});")


# ------------------------------------------------------------------ OCR
OCR_PS = r'''
$ErrorActionPreference = 'Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType = WindowsRuntime]
$null = [Windows.Globalization.Language, Windows.Globalization, ContentType = WindowsRuntime]
$null = [Windows.Data.Pdf.PdfDocument, Windows.Data.Pdf, ContentType = WindowsRuntime]
$null = [Windows.Storage.StorageFile, Windows.Storage, ContentType = WindowsRuntime]
$null = [Windows.Storage.Streams.IRandomAccessStreamWithContentType, Windows.Storage.Streams, ContentType = WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder, Windows.Graphics.Imaging, ContentType = WindowsRuntime]
$m1 = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
$m2 = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncAction' })[0]
function Aw($op, [Type]$t) { $k = $m1.MakeGenericMethod($t).Invoke($null, @($op)); $k.Wait(-1) | Out-Null; $k.Result }
function AwA($op) { $m2.Invoke($null, @($op)).Wait(-1) | Out-Null }
$utf8 = New-Object Text.UTF8Encoding $false
function Emit($o) { [IO.File]::AppendAllText($env:OCR_OUT, ((ConvertTo-Json $o -Compress) + "`n"), $utf8) }
$engines = @()
if (-not $env:OCR_TESS) {
  foreach ($tag in ($env:OCR_LANGS -split ',')) {
    $e = [Windows.Media.Ocr.OcrEngine]::TryCreateFromLanguage((New-Object Windows.Globalization.Language($tag)))
    if ($e) { $engines += @{tag = $tag; eng = $e} }
  }
  if (-not $engines.Count) { $engines += @{tag = 'profile'; eng = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()} }
}
$maxp = [int]$env:OCR_MAXPAGES
$tmpd = $env:OCR_TMP
function Read-Bitmap($stream) {
  $dec = Aw ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($stream)) ([Windows.Graphics.Imaging.BitmapDecoder])
  Aw ($dec.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
}
function Do-Page($id, $page, $pages, $bmp, $png) {
  if ($env:OCR_TESS) {
    $txt = (& $env:OCR_TESS $png stdout -l $env:OCR_TESSLANG --psm 3 2>$null) -join "`n"
    Emit @{id = $id; page = $page; pages = $pages; lang = 'tess'; text = $txt}
  } else {
    foreach ($e in $engines) {
      $r = Aw ($e.eng.RecognizeAsync($bmp)) ([Windows.Media.Ocr.OcrResult])
      Emit @{id = $id; page = $page; pages = $pages; lang = $e.tag; text = $r.Text}
    }
  }
}
foreach ($line in [IO.File]::ReadAllLines($env:OCR_LIST, [Text.Encoding]::UTF8)) {
  $id, $path = $line.Split("`t", 2)
  try {
    $f = Aw ([Windows.Storage.StorageFile]::GetFileFromPathAsync($path)) ([Windows.Storage.StorageFile])
    if ($path.ToLower().EndsWith('.pdf')) {
      $pdf = Aw ([Windows.Data.Pdf.PdfDocument]::LoadFromFileAsync($f)) ([Windows.Data.Pdf.PdfDocument])
      $n = [Math]::Min([int]$pdf.PageCount, $maxp)
      for ($i = 0; $i -lt $n; $i++) {
        $pg = $pdf.GetPage($i)
        $ms = New-Object Windows.Storage.Streams.InMemoryRandomAccessStream
        $o = New-Object Windows.Data.Pdf.PdfPageRenderOptions
        $o.DestinationWidth = 2400
        AwA ($pg.RenderToStreamAsync($ms, $o))
        $png = $null
        if ($env:OCR_TESS) {
          $ms.Seek(0)
          $dr = New-Object Windows.Storage.Streams.DataReader($ms)
          $null = Aw ($dr.LoadAsync([uint32]$ms.Size)) ([uint32])
          $bytes = New-Object byte[] ([int]$ms.Size)
          $dr.ReadBytes($bytes)
          $png = Join-Path $tmpd 'page.png'
          [IO.File]::WriteAllBytes($png, $bytes)
          $bmp = $null
        } else {
          $bmp = Read-Bitmap $ms
        }
        Do-Page $id ($i + 1) ([int]$pdf.PageCount) $bmp $png
        $pg.Dispose(); $ms.Dispose()
      }
    } else {
      if ($env:OCR_TESS) { $bmp = $null; $png = $path }
      else {
        $st = Aw ($f.OpenReadAsync()) ([Windows.Storage.Streams.IRandomAccessStreamWithContentType])
        $bmp = Read-Bitmap $st; $png = $null
      }
      Do-Page $id 1 1 $bmp $png
    }
    Emit @{id = $id; page = -1; pages = 0; lang = ''; text = ''}
  } catch {
    Emit @{id = $id; page = 0; pages = 0; lang = ''; text = ''; err = $_.Exception.Message}
  }
}
'''
OCR_EXTS = ('.pdf', '.png', '.jpg', '.jpeg', '.tif', '.tiff', '.bmp')


def _tesseract():
    """(exe, 'fas+eng') when Tesseract with Persian is installed, else None"""
    cands = [shutil.which('tesseract'), r'C:\Program Files\Tesseract-OCR\tesseract.exe', r'C:\Program Files (x86)\Tesseract-OCR\tesseract.exe',
             r'D:\CLAUDE\tools\tesseract\tesseract.exe', r'D:\Tesseract-OCR\tesseract.exe']
    for c in cands:
        if c and os.path.exists(c):
            try:
                r = subprocess.run([c, '--list-langs'], capture_output=True, text=True, creationflags=0x08000000, timeout=30)
                langs = set(r.stdout.split())
            except (OSError, subprocess.SubprocessError):
                continue
            use = [l for l in ('fas', 'eng') if l in langs]
            if use:
                return c, '+'.join(use)
    return None


def _win_langs():
    r = subprocess.run(['powershell', '-NoProfile', '-Command',
                        "Add-Type -AssemblyName System.Runtime.WindowsRuntime; $null=[Windows.Media.Ocr.OcrEngine, Windows.Foundation, ContentType=WindowsRuntime]; "
                        "([Windows.Media.Ocr.OcrEngine]::AvailableRecognizerLanguages | % { $_.LanguageTag }) -join ','"],
                       capture_output=True, text=True, creationflags=0x08000000)
    return [x for x in r.stdout.strip().split(',') if x]


def ocr_status():
    """what OCR can read on this PC: dict(engine tag, text for the window, persian True / False, how to add Persian)"""
    t = _tesseract()
    if t:
        return {'tag': f'tess:{t[1]}', 'persian': 'fas' in t[1], 'tess': t, 'langs': [], 'text': f'Tesseract ({t[1]})'}
    langs = _win_langs()
    fa = any(l.lower().startswith(('fa', 'ar')) for l in langs)
    return {'tag': 'win:' + '+'.join(langs), 'persian': fa, 'tess': None, 'langs': langs,
            'text': 'Windows OCR (' + ', '.join(langs) + ')' + ('' if fa else ' - NO Persian: Persian scans cannot be read yet')}


PERSIAN_HELP = ('Windows has a Persian OCR language pack. Install it once (administrator PowerShell):\n'
                '    Add-WindowsCapability -Online -Name "Language.OCR~~~fa-IR~0.0.1.0"\n'
                'then press "Read scans (OCR)" again - files read with a weaker engine are read again.\n'
                '(Alternative: install Tesseract with the Persian data file fas.traineddata; it is found automatically.)')


def install_persian_ocr(log=print):
    """adds the Windows Persian OCR pack: starts an administrator PowerShell (Windows asks the user to allow it) and waits"""
    base = DI.TMP_ROOT if os.path.isdir(DI.TMP_ROOT) else tempfile.gettempdir()
    out = os.path.join(base, 'persian_ocr_install.txt')
    if os.path.exists(out):
        os.remove(out)
    ps1 = os.path.join(base, 'persian_ocr_install.ps1')
    with open(ps1, 'w', encoding='utf-8-sig') as fh:
        fh.write(f"$o = try {{ $r = Add-WindowsCapability -Online -Name 'Language.OCR~~~fa-IR~0.0.1.0'; 'OK, restart needed: ' + $r.RestartNeeded }} "
                 f"catch {{ 'ERROR ' + $_.Exception.Message }}\n$o | Out-File -Encoding utf8 '{out}'\n")
    log('Windows asks for permission (administrator) - allow it; the download can take a few minutes ...')
    subprocess.run(['powershell', '-NoProfile', '-Command',
                    f"Start-Process powershell -Verb RunAs -Wait -WindowStyle Hidden -ArgumentList '-NoProfile','-ExecutionPolicy','Bypass','-File','{ps1}'"],
                   capture_output=True, text=True, creationflags=0x08000000)
    res = open(out, encoding='utf-8-sig').read().strip() if os.path.exists(out) else 'cancelled (no permission given)'
    st = ocr_status()
    log(f'Persian OCR: {res}. Now: {st["text"]}')
    return st['persian'], res


def ocr_run(kinds=KINDS, exts=OCR_EXTS, max_pages=12, batch=8, log=print, stop=lambda: False, limit=None, force=False):
    """OCR of the scanned PDFs / pictures of the MOM & Letter library -> doc.Text (Kind 'ocr'), searchable at once.
       A file is read again only when the engine changed (e.g. Persian was added) or force is set."""
    ensure()
    st = ocr_status()
    tag = st['tag'] + f'/{max_pages}p'
    el = ','.join(db.lit(e) for e in exts)
    kl = ','.join(db.lit(k) for k in kinds)
    todo = q(f"SELECT FileID, Path FROM doc.Files WHERE Missing = 0 AND Category IN ({kl}) AND Ext IN ({el}) "
             + ('' if force else f"AND (OcrPages IS NULL OR ISNULL(OcrEngine, '') <> {db.lit(tag)}) ") + "ORDER BY DocDate DESC")
    if limit:
        todo = todo[:limit]
    log(f'OCR engine: {st["text"]}; {len(todo)} file(s) to read, up to {max_pages} page(s) each')
    if not st['persian']:
        log('  ' + PERSIAN_HELP.replace('\n', '\n  '))
    if not todo:
        return 0
    base = DI.TMP_ROOT if os.path.isdir(DI.TMP_ROOT) else None
    tmp = tempfile.mkdtemp(prefix='ocr_', dir=base)
    ps1 = os.path.join(tmp, 'ocr.ps1')
    with open(ps1, 'w', encoding='utf-8-sig') as fh:
        fh.write(OCR_PS)
    done, n_pages = 0, 0
    try:
        for i in range(0, len(todo), batch):
            if stop():
                log('OCR: stopped - the rest is read next time')
                break
            part = todo[i:i + batch]
            lst, out = os.path.join(tmp, 'list.txt'), os.path.join(tmp, 'out.jsonl')
            with open(lst, 'w', encoding='utf-8') as fh:
                fh.write('\n'.join(f'{fid}\t{p}' for fid, p in part))
            if os.path.exists(out):
                os.remove(out)
            env = dict(os.environ, OCR_LIST=lst, OCR_OUT=out, OCR_TMP=tmp, OCR_MAXPAGES=str(max_pages), OCR_LANGS=','.join(_pref(st['langs'])))
            if st['tess']:
                env.update(OCR_TESS=st['tess'][0], OCR_TESSLANG=st['tess'][1])
            try:
                subprocess.run(['powershell', '-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', ps1], env=env, capture_output=True, text=True,
                               encoding='utf-8', errors='replace', creationflags=0x08000000, timeout=3600)
            except subprocess.TimeoutExpired:
                log('  a batch took too long and was skipped')
            rows, pages, errs = [], {}, {}
            if os.path.exists(out):
                with open(out, encoding='utf-8', errors='replace') as fh:
                    for line in fh:
                        try:
                            x = json.loads(line, strict=False)
                        except ValueError:
                            continue
                        fid = int(x['id'])
                        if x.get('err'):
                            errs[fid] = x['err'][:200]
                        pages[fid] = max(pages.get(fid, 0), int(x.get('pages') or 0))
                        txt = (x.get('text') or '').strip()
                        if txt and x['page'] > 0:
                            lang = x.get('lang') or ''
                            rows.append({'FileID': fid, 'Part': int(x['page']), 'PartTitle': f"p{x['page']}" + (f' {lang}' if lang else ''), 'Kind': 'ocr',
                                         'Seq': int(x['page']) * 1000 + (len(rows) % 7), 'TableNo': None, 'Text': txt[:30000]})
            ids = ','.join(str(f) for f, _ in part)
            q(f"DELETE doc.Text WHERE Kind = 'ocr' AND FileID IN ({ids})")
            if rows:
                p = os.path.join(tmp, 'ocr.tsv')
                db.write_tsv(p, 'doc.Text', rows, database=MAIN)
                db.bcp_in('doc.Text', p, database=MAIN)
            for fid, _ in part:
                q(f"UPDATE doc.Files SET OcrPages = {pages.get(int(fid), 0)}, OcrEngine = {db.lit(tag)}"
                  + (f", ContentNote = {db.lit('OCR: ' + errs[int(fid)])}" if int(fid) in errs else '') + f" WHERE FileID = {fid}")
            done += len(part)
            n_pages += len(rows)
            log(f'  OCR {done} / {len(todo)} files, {n_pages} page texts so far' + (f', {len(errs)} unreadable in this batch' if errs else ''))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    try:
        build_text_refs(log)
    except db.SqlError as e:
        log(f'  references: {str(e)[:120]}')
    return done


def _pref(langs):
    """Windows languages to run, Persian / Arabic first, English second"""
    fa = [l for l in langs if l.lower().startswith(('fa', 'ar'))]
    en = [l for l in langs if l.lower().startswith('en')]
    return (fa + en)[:3] or langs[:2]


# ------------------------------------------------------------------ export
def export_all(path, groups=None, log=print):
    """one Excel with everything about the MOMs and letters: Register, Action items, Files, Attachments, Full text, By party"""
    from app_tools import rows_to_xlsx_multi, jalali
    nm = None
    ensure()
    if groups is None:
        groups, _ = register(KINDS)
    jl = lambda d: jalali(d) if d else ''
    reg = [[g['date'], jl(g['date']), g['kind'], g['no'], g['party'], g['group'], g['subject'], g['status'], g['owner'], g['reply_due'], g['note'],
            g['n_files'], ', '.join(g['exts']), g['n_att'], g['a_tot'], g['a_open'], g['a_late'], g['next_due'], g['n_text'],
            'yes' if g['ocr'] else '', ' | '.join(g['files']), g['paths'][0]] for g in groups]
    ids = {i for g in groups for i in g['ids']}
    il = ','.join(str(i) for i in sorted(ids)) or '0'
    st = "ISNULL(s.Status, CASE WHEN a.Kind = 'info' THEN 'info' ELSE 'open' END)"
    acts = [[nn(r[0]), jl(nn(r[0])), nn(r[1]), nn(r[2]), nn(r[3]), nn(r[4]), nn(r[5]), nn(r[6]), nn(r[7]), nn(r[8]), nn(r[9]), nn(r[10]), nn(r[11])]
            for r in q("SELECT CONVERT(varchar(10), a.DueDate, 23), a.DueText, a.Kind, " + st + ", a.Responsible, a.Description, a.Section, a.ItemNo, "
                       "CONVERT(varchar(10), f.DocDate, 23), f.DocNo, f.Party, ISNULL(s.Note, '') FROM doc.MomAction a JOIN doc.Files f ON f.FileID = a.FileID "
                       f"LEFT JOIN doc.ActionStatus s ON s.FileID = a.FileID AND s.TableNo = a.TableNo AND s.RowNo = a.RowNo "
                       f"WHERE f.FileID IN ({il}) ORDER BY f.DocDate DESC, f.DocNo, a.RowNo")]
    files = [[nn(r[0]), jl(nn(r[0])), r[1], nn(r[2]), nn(r[3]), nn(r[4]), r[5], r[6], r[7], nn(r[8]), nn(r[9]), r[10]]
             for r in q("SELECT CONVERT(varchar(10), DocDate, 23), Category, SubCategory, Party, DocNo, Name, Ext, SizeKB, ContentRows, OcrPages, ContentNote, Path "
                        f"FROM doc.Files WHERE FileID IN ({il}) ORDER BY DocDate DESC, Name")]
    att = []
    nm = {int(r[0]): r for r in q(f"SELECT FileID, DocNo, Name FROM doc.Files WHERE FileID IN ({il})")}
    for g in groups:
        for how, fid, d, name, folder, p, ext in attachments(g['ids']) if g['n_att'] else []:
            att.append([g['date'], g['kind'], g['no'], g['subject'], how, d, name, p])
    text = []
    for fid, d, no, party, kind, part, title, t in q(
            "SELECT f.FileID, CONVERT(varchar(10), f.DocDate, 23), f.DocNo, f.Party, t.Kind, t.Part, ISNULL(t.PartTitle, ''), t.Text FROM doc.Files f "
            f"JOIN doc.Text t ON t.FileID = ISNULL(f.ContentOf, f.FileID) WHERE f.FileID IN ({il}) ORDER BY f.DocDate DESC, f.FileID, t.Part, t.Seq"):
        text.append([nn(d), nn(no), nn(party), {'ocr': 'scan (OCR)'}.get(kind, kind), part, title, ' '.join(t.split())[:32000], nm[int(fid)][2]])
    parties = {}
    for g in groups:
        p = parties.setdefault(g['party'] or '(none)', [0, 0, 0, 0, 0, 0])
        p[0 if g['kind'] == 'MOM' else 1] += 1
        p[2] += g['a_tot']
        p[3] += g['a_open']
        p[4] += g['a_late']
        p[5] += 1 if g['status'] in ('Open', 'In progress') else 0
    by_party = [[k] + v for k, v in sorted(parties.items(), key=lambda kv: -sum(kv[1][:2]))]
    sheets = [('Register', ['Date', 'Persian date', 'Kind', 'No.', 'Party', 'Group', 'Subject', 'Status', 'Owner', 'Reply due', 'Note', 'Files', 'Types',
                            'Attachments', 'Actions', 'Open actions', 'Overdue', 'Next due', 'Text rows', 'Scanned', 'File names', 'Path'], reg),
              ('Action items', ['Due', 'Persian due', 'Due text', 'Kind', 'Status', 'Responsible', 'Action', 'Section', 'Item', 'MOM date', 'MOM no.',
                                'Party', 'Note'], acts),
              ('Files', ['Date', 'Persian date', 'Kind', 'Group', 'Party', 'No.', 'Name', 'Type', 'KB', 'Text rows', 'OCR pages', 'Note', 'Path'], files),
              ('Attachments', ['Date', 'Kind', 'No.', 'Subject', 'How linked', 'Attachment date', 'Attachment', 'Path'], att),
              ('Full text', ['Date', 'No.', 'Party', 'Kind', 'Part', 'Title', 'Text', 'File'], text),
              ('By party', ['Party', 'MOMs', 'Letters', 'Actions', 'Open actions', 'Overdue', 'Open / in progress documents'], by_party)]
    rows_to_xlsx_multi(path, sheets)
    log(f'exported: {len(reg)} MOM / letters, {len(acts)} actions, {len(files)} files, {len(att)} attachments, {len(text)} text rows')
    return path
