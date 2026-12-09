"""Reader for Excel binary workbooks (.xlsb), Python standard library only.

    wb = XlsbWorkbook(path)
    wb.sheet_names()
    for rownum, cells in wb.rows('Sheet1', max_col=40, max_row=5000): ...   # cells = {col_no: value}, 1-based

Values only (numbers, text, booleans, error codes as '#N/A' ...); formulas give their cached value.
Same shape as ppc.xlsx.Workbook.rows, so the two can be used the same way.
"""
import re, struct, zipfile
import xml.etree.ElementTree as ET

ERR = {0x00: '#NULL!', 0x07: '#DIV/0!', 0x0F: '#VALUE!', 0x17: '#REF!', 0x1D: '#NAME?', 0x24: '#NUM!', 0x2A: '#N/A', 0x2B: '#GETTING_DATA'}


def _records(data):
    """(type, payload) of every BIFF12 record"""
    i, n = 0, len(data)
    while i < n:
        t = data[i]; i += 1
        if t & 0x80:
            t = (t & 0x7F) | ((data[i] & 0x7F) << 7); i += 1
        size, shift = 0, 0
        for _ in range(4):
            b = data[i]; i += 1
            size |= (b & 0x7F) << shift
            shift += 7
            if not b & 0x80:
                break
        yield t, data[i:i + size]
        i += size


def _wstr(p, off=0):
    """XLWideString -> (text, next offset)"""
    (cnt,) = struct.unpack_from('<I', p, off)
    if cnt == 0xFFFFFFFF:
        return None, off + 4
    s = p[off + 4: off + 4 + 2 * cnt].decode('utf-16-le', errors='replace')
    return s, off + 4 + 2 * cnt


def _rk(v):
    if v & 0x02:
        x = v >> 2
        if x & 0x20000000:
            x -= 0x40000000
        val = float(x)
    else:
        val = struct.unpack('<d', struct.pack('<Q', (v & 0xFFFFFFFC) << 32))[0]
    if v & 0x01:
        val /= 100.0
    return int(val) if val == int(val) and abs(val) < 1e15 else val


class XlsbWorkbook:
    def __init__(self, path):
        self.z = zipfile.ZipFile(path)
        rels = {}
        try:
            for r in ET.fromstring(self.z.read('xl/_rels/workbook.bin.rels')):
                t = r.get('Target').lstrip('/')
                rels[r.get('Id')] = t if t.startswith('xl/') else 'xl/' + t
        except KeyError:
            pass
        self.sheets = []                         # (name, part)
        for t, p in _records(self.z.read('xl/workbook.bin')):
            if t == 156:                         # BrtBundleSh
                rid, off = _wstr(p, 8)
                name, _ = _wstr(p, off)
                if rid in rels:
                    self.sheets.append((name, rels[rid]))
        self._sst = None
        self.errors = []

    def sheet_names(self):
        return [n for n, _ in self.sheets]

    def find_sheet(self, *names):
        low = {n.lower().strip(): n for n in self.sheet_names()}
        for x in names:
            if x.lower().strip() in low:
                return low[x.lower().strip()]
        return None

    @property
    def sst(self):
        if self._sst is None:
            self._sst = []
            if 'xl/sharedStrings.bin' in self.z.namelist():
                for t, p in _records(self.z.read('xl/sharedStrings.bin')):
                    if t == 19:                  # BrtSSTItem: flags (1 byte) + XLWideString
                        s, _ = _wstr(p, 1)
                        self._sst.append(s or '')
        return self._sst

    def rows(self, sheet, max_col=None, min_row=1, max_row=None, collect_errors=False):
        part = dict(self.sheets)[sheet]
        data = self.z.read(part)
        row, cells = None, {}
        for t, p in _records(data):
            if t == 0:                           # BrtRowHdr
                if row is not None and cells:
                    if row >= min_row:
                        yield row, cells
                (r0,) = struct.unpack_from('<I', p, 0)
                row, cells = r0 + 1, {}
                if max_row and row > max_row:
                    return
                continue
            if 1 <= t <= 11 and row is not None:
                (c0,) = struct.unpack_from('<I', p, 0)
                col = c0 + 1
                if max_col and col > max_col:
                    continue
                v = None
                if t == 2:
                    v = _rk(struct.unpack_from('<I', p, 8)[0])
                elif t in (3, 11):
                    v = ERR.get(p[8], '#ERR')
                elif t in (4, 10):
                    v = bool(p[8])
                elif t in (5, 9):
                    v = struct.unpack_from('<d', p, 8)[0]
                    if v == int(v) and abs(v) < 1e15:
                        v = int(v)
                elif t in (6, 8):
                    v, _ = _wstr(p, 8)
                elif t == 7:
                    (k,) = struct.unpack_from('<I', p, 8)
                    v = self.sst[k] if k < len(self.sst) else None
                if v not in (None, ''):
                    cells[col] = v
            elif t == 146:                       # BrtEndSheetData
                break
        if row is not None and cells and row >= min_row and not (max_row and row > max_row):
            yield row, cells


def open_any(path):
    """Workbook for .xlsx/.xlsm, XlsbWorkbook for .xlsb"""
    if path.lower().endswith('.xlsb'):
        return XlsbWorkbook(path)
    from .xlsx import Workbook
    return Workbook(path)
