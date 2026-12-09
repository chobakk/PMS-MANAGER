"""Streaming .xlsx/.xlsm reader (Python standard library only).

    wb = Workbook(path)
    wb.sheet_names()
    for rownum, cells in wb.rows('PMS-Overall', max_col=51): ...   # cells = {col_no: value}
    wb.errors                                                     # [(sheet, ref, type, formula)] for every sheet read

Each sheet is read once, cell by cell, so 80 MB sheets do not fill the memory.
Error cells (#REF!, #N/A ...) and formulas that contain '#REF!' but show a value
(IFERROR hides them) are collected while reading.
"""
import re, zipfile
import xml.etree.ElementTree as ET

M = '{http://schemas.openxmlformats.org/spreadsheetml/2006/main}'
R = '{http://schemas.openxmlformats.org/officeDocument/2006/relationships}'
_REF = re.compile(r'([A-Z]+)(\d+)')


def col_no(letters):
    n = 0
    for ch in letters:
        n = n * 26 + ord(ch) - 64
    return n


def col_letters(n):
    s = ''
    while n:
        n, r = divmod(n - 1, 26)
        s = chr(65 + r) + s
    return s


class Workbook:
    def __init__(self, path):
        self.path = path
        self.z = zipfile.ZipFile(path)
        self._ss = None
        wb = ET.fromstring(self.z.read('xl/workbook.xml'))
        rels = {r.get('Id'): r.get('Target') for r in ET.fromstring(self.z.read('xl/_rels/workbook.xml.rels'))}
        self.sheets = {}
        self.states = {}
        for s in wb.find(M + 'sheets'):
            t = rels[s.get(R + 'id')].lstrip('/')
            self.sheets[s.get('name')] = t if t.startswith('xl/') else 'xl/' + t
            self.states[s.get('name')] = s.get('state', 'visible')
        self.errors = []            # sample: first ERROR_SAMPLE cells per sheet + error type
        self.error_counts = {}      # (sheet, type) -> full count
        self.ref_cols = set()       # (sheet, column letters) holding #REF! / hidden #REF!
        self.read_sheets = set()

    ERROR_SAMPLE = 2000

    def sheet_names(self):
        return list(self.sheets)

    def has_vba(self):
        return any('vbaProject' in n for n in self.z.namelist())

    def find_sheet(self, *names):
        """first existing sheet among names (compared trimmed, case-insensitive)"""
        low = {k.strip().lower(): k for k in self.sheets}
        for n in names:
            if n.strip().lower() in low:
                return low[n.strip().lower()]
        return None

    @property
    def ss(self):
        if self._ss is None:
            self._ss = []
            if 'xl/sharedStrings.xml' in self.z.namelist():
                for ev, el in ET.iterparse(self.z.open('xl/sharedStrings.xml')):
                    if el.tag == M + 'si':
                        self._ss.append(''.join(t.text or '' for t in el.iter(M + 't')))
                        el.clear()
        return self._ss

    def rows(self, sheet, max_col=None, min_row=1, max_row=None, collect_errors=True):
        """yield (row_number, {col_no: value}); numbers as float, text as str, errors as '#REF!' etc."""
        ss = self.ss
        shared = {}
        # errors are collected on the first read of a sheet only (later reads would repeat them)
        collect_errors = collect_errors and sheet not in self.read_sheets
        self.read_sheets.add(sheet)
        cur_row, cells = None, {}
        for ev, el in ET.iterparse(self.z.open(self.sheets[sheet])):
            tag = el.tag
            if tag == M + 'c':
                ref = el.get('r')
                m = _REF.match(ref)
                c, r = col_no(m.group(1)), int(m.group(2))
                t = el.get('t')
                v = el.find(M + 'v')
                if collect_errors:
                    f = el.find(M + 'f')
                    ftxt = None
                    if f is not None:
                        if f.get('t') == 'shared' and f.get('si') is not None:
                            if f.text:
                                shared[f.get('si')] = f.text
                                ftxt = f.text
                            else:
                                ftxt = shared.get(f.get('si'))
                        else:
                            ftxt = f.text
                    typ = v.text if (t == 'e' and v is not None) else ('HiddenREF' if ftxt and '#REF!' in ftxt else None)
                    if typ:
                        k = (sheet, typ)
                        n = self.error_counts.get(k, 0)
                        self.error_counts[k] = n + 1
                        if typ in ('HiddenREF', '#REF!'):
                            self.ref_cols.add((sheet, m.group(1)))
                        if n < self.ERROR_SAMPLE:   # some files hold millions of #N/A; keep a sample + the count
                            self.errors.append((sheet, ref, typ, ftxt))
                if (max_col is None or c <= max_col) and r >= min_row and (max_row is None or r <= max_row):
                    val = None
                    if v is not None and v.text is not None:
                        if t == 's':
                            val = ss[int(v.text)]
                        elif t in ('str', 'e', 'inlineStr'):
                            val = v.text
                        elif t == 'b':
                            val = float(v.text)
                        else:
                            try:
                                val = float(v.text)
                            except ValueError:
                                val = v.text
                    elif t == 'inlineStr':
                        val = ''.join(x.text or '' for x in el.iter(M + 't'))
                    if isinstance(val, str):
                        val = val.strip()
                        if val == '':
                            val = None
                    if val is not None:
                        if r != cur_row:
                            if cur_row is not None and cells:
                                yield cur_row, cells
                            cur_row, cells = r, {}
                        cells[c] = val
                el.clear()
            elif tag == M + 'row':
                el.clear()
        if cur_row is not None and cells:
            yield cur_row, cells

    def grid(self, sheet, max_col=None, min_row=1, max_row=None):
        return dict(self.rows(sheet, max_col, min_row, max_row))

    def scan_errors_rest(self):
        """read every sheet not yet read, only to collect its error cells"""
        for s in self.sheets:
            if s not in self.read_sheets:
                for _ in self.rows(s, max_col=0):
                    pass
