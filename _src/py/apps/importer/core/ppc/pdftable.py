"""Tables out of a text PDF (the technical office's drawing / material status prints) -> Excel -> the database.

python -I ppc\\pdftable.py <file.pdf> [out.xlsx]

Standard library only. The cells are rebuilt from the drawn borders (merged cells repeat their value in every row), the
text from the fonts' ToUnicode maps. A scanned PDF (pictures only) has no text and gives no table.
shortcut: no encrypted PDFs, no form XObjects, no LZW streams; add them when a real file needs one.
"""
import math, re, sys, unicodedata, zipfile, zlib
from xml.sax.saxutils import escape


# ---------------------------------------------------------------- objects and fonts
def _stream(obj):
    head, _, s = obj.partition(b'stream')
    s = s.lstrip(b'\r\n').rsplit(b'endstream', 1)[0]
    return zlib.decompressobj().decompress(s) if b'FlateDecode' in head else s


def _objects(data):
    if re.search(rb'/Encrypt\s+\d+\s+\d+\s+R', data):
        raise ValueError('the PDF is encrypted: not read')
    objs = {int(m.group(1)): m.group(2) for m in re.finditer(rb'(\d+)\s+\d+\s+obj\b(.*?)endobj', data, re.S)}
    for o in list(objs.values()):
        if re.search(rb'/Type\s*/ObjStm', o):
            body = _stream(o)
            n, first = (int(re.search(k + rb'\s+(\d+)', o).group(1)) for k in (rb'/N', rb'/First'))
            nums = [int(x) for x in body[:first].split()[:2 * n]]
            for i in range(n):
                end = first + nums[2 * i + 3] if i + 1 < n else len(body)
                objs[nums[2 * i]] = body[first + nums[2 * i + 1]:end]
    return objs


def _dict_after(objs, text, name):
    """the dictionary (or the object referenced) after /name"""
    m = re.search(rb'/' + name + rb'\s*(?:(\d+)\s+\d+\s+R|<<)', text)
    if not m:
        return b''
    if m.group(1):
        return objs.get(int(m.group(1)), b'')
    depth, i = 1, m.end()
    for t in re.finditer(rb'<<|>>', text[m.end():]):
        depth += 1 if t.group() == b'<<' else -1
        if not depth:
            return text[i:m.end() + t.start()]
    return text[i:]


def _cmap(stream):
    out = {}
    u = lambda h: bytes.fromhex(h.decode()).decode('utf-16-be', 'replace')
    for block in re.findall(rb'beginbfchar(.*?)endbfchar', stream, re.S):
        for a, b in re.findall(rb'<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]*)>', block):
            out[int(a, 16)] = u(b)
    for block in re.findall(rb'beginbfrange(.*?)endbfrange', stream, re.S):
        for a, b, dst in re.findall(rb'<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>\s*(<[0-9A-Fa-f]*>|\[.*?\])', block, re.S):
            a, b = int(a, 16), int(b, 16)
            if dst.startswith(b'['):
                for k, h in enumerate(re.findall(rb'<([0-9A-Fa-f]*)>', dst)):
                    out[a + k] = u(h)
            else:
                s = u(dst[1:-1])
                for k in range(b - a + 1):
                    out[a + k] = s[:-1] + chr(ord(s[-1]) + k) if s else ''
    return out


def _fonts(objs, resources):
    fonts = {}
    for name, ref in re.findall(rb'/([^\s/<>\[\]]+)\s+(\d+)\s+\d+\s+R', _dict_after(objs, resources, rb'Font')):
        f = objs.get(int(ref), b'')
        m = re.search(rb'/ToUnicode\s+(\d+)\s+\d+\s+R', f)
        fonts[name.decode('latin1')] = (2 if re.search(rb'/Subtype\s*/Type0', f) else 1,
                                        _cmap(_stream(objs[int(m.group(1))])) if m else {})
    return fonts


# ---------------------------------------------------------------- page content
TOKEN = re.compile(rb'\((?:\\.|[^\\()]|\((?:\\.|[^\\()])*\))*\)|<<|>>|<[0-9A-Fa-f\s]*>|\[|\]|/[^\s/<>\[\]()]*|[^\s/<>\[\]()]+')


def _mul(a, b):
    return (a[0] * b[0] + a[1] * b[2], a[0] * b[1] + a[1] * b[3], a[2] * b[0] + a[3] * b[2], a[2] * b[1] + a[3] * b[3],
            a[4] * b[0] + a[5] * b[2] + b[4], a[4] * b[1] + a[5] * b[3] + b[5])


def _raw(tok):
    if tok.startswith(b'<'):
        h = re.sub(rb'\s', b'', tok[1:-1]).decode()
        return bytes.fromhex(h + '0' * (len(h) % 2))
    esc = {b'n': b'\n', b'r': b'\r', b't': b'\t', b'b': b'\b', b'f': b'\f'}
    return re.sub(rb'\\([0-7]{1,3}|.)', lambda m: bytes([int(m.group(1), 8) & 255]) if m.group(1)[:1].isdigit()
                  else esc.get(m.group(1), m.group(1)), tok[1:-1], flags=re.S)


def _page(content, fonts):
    """-> (texts [(x, y, size, ux, uy, string)], lines [(x0, y0, x1, y1)])"""
    texts, lines, stack, args = [], [], [], []
    ident = (1, 0, 0, 1, 0, 0)
    ctm, tm, tlm, lead, font, size = ident, ident, ident, 0.0, (1, {}), 1.0
    paths, start, cur = [], None, None
    content = re.sub(rb'\bBI\b.*?\bEI\b', b' ', content, flags=re.S)          # inline pictures
    point = lambda x, y: (x * ctm[0] + y * ctm[2] + ctm[4], x * ctm[1] + y * ctm[3] + ctm[5])
    for tok in TOKEN.findall(content):
        c = tok[:1]
        if c in b'(<[]/>' or c in b'+-.0123456789':
            args.append(tok)
            continue
        op = tok.decode('latin1')
        nums = []
        for a in args:
            try:
                nums.append(float(a))
            except ValueError:
                pass
        if op == 'q':
            stack.append(ctm)
        elif op == 'Q' and stack:
            ctm = stack.pop()
        elif op == 'cm' and len(nums) >= 6:
            ctm = _mul(tuple(nums[-6:]), ctm)
        elif op == 'BT':
            tm = tlm = ident
        elif op == 'Tm' and len(nums) >= 6:
            tm = tlm = tuple(nums[-6:])
        elif op in ('Td', 'TD') and len(nums) >= 2:
            tm = tlm = _mul((1, 0, 0, 1, nums[-2], nums[-1]), tlm)
            if op == 'TD':
                lead = -nums[-1]
        elif op == 'TL' and nums:
            lead = nums[-1]
        elif op in ('T*', "'", '"'):
            tm = tlm = _mul((1, 0, 0, 1, 0, -lead), tlm)
        elif op == 'Tf' and nums:
            name = next((a[1:].decode('latin1') for a in args if a.startswith(b'/')), '')
            font, size = fonts.get(name, (1, {})), nums[-1]
        if op in ('Tj', 'TJ', "'", '"'):
            width, cmap = font
            s = ''
            for a in args:
                if a[:1] in b'(<':
                    b = _raw(a)
                    for i in range(0, len(b) - width + 1, width):
                        code = int.from_bytes(b[i:i + width], 'big')
                        s += cmap.get(code, chr(code) if width == 1 else '')
            if s:
                m = _mul(tm, ctm)
                along = math.hypot(m[0], m[1]) or 1.0
                texts.append((m[4], m[5], abs(size) * math.hypot(m[2], m[3]), m[0] / along, m[1] / along, s))
        elif op == 're' and len(nums) >= 4:
            x, y, w, h = nums[-4:]
            paths.append([point(x, y), point(x + w, y + h)])
        elif op == 'm' and len(nums) >= 2:
            cur = [point(*nums[-2:])]
            paths.append(cur)
        elif op == 'l' and len(nums) >= 2 and cur is not None:
            cur.append(point(*nums[-2:]))
        elif op in ('f', 'F', 'f*', 'S', 's', 'B', 'B*', 'b', 'b*', 'n'):
            if op != 'n':
                for p in paths:
                    xs, ys = [q[0] for q in p], [q[1] for q in p]
                    box = (min(xs), min(ys), max(xs), max(ys))
                    w, h = box[2] - box[0], box[3] - box[1]
                    if min(w, h) <= 1.6 and max(w, h) >= 3:
                        lines.append(box)
                    elif op in ('S', 's', 'B', 'B*', 'b', 'b*'):        # a stroked box: its four sides
                        x0, y0, x1, y1 = box
                        lines += [(x0, y0, x1, y0), (x0, y1, x1, y1), (x0, y0, x0, y1), (x1, y0, x1, y1)]
            paths, cur = [], None
        args = []
    return texts, lines


def pages(path):
    with open(path, 'rb') as f:
        objs = _objects(f.read())
    out = []
    for num in sorted(objs):
        o = objs[num]
        if not re.search(rb'/Type\s*/Page(?![a-zA-Z])', o) or b'/Contents' not in o:
            continue
        res = _dict_after(objs, o, rb'Resources')
        m = re.search(rb'/Contents\s*(\[[^\]]*\]|\d+\s+\d+\s+R)', o)
        refs = [int(x) for x in re.findall(rb'(\d+)\s+\d+\s+R', m.group(1))] if m else []
        if len(refs) == 1 and b'stream' not in objs.get(refs[0], b''):
            refs = [int(x) for x in re.findall(rb'(\d+)\s+\d+\s+R', objs[refs[0]])]
        out.append(_page(b'\n'.join(_stream(objs[r]) for r in refs), _fonts(objs, res)))
    return out


# ---------------------------------------------------------------- tables
def _groups(n, pairs):
    root = list(range(n))

    def find(i):
        while root[i] != i:
            root[i] = root[root[i]]
            i = root[i]
        return i

    for a, b in pairs:
        root[find(a)] = find(b)
    out = {}
    for i in range(n):
        out.setdefault(find(i), []).append(i)
    return list(out.values())


def _cluster(values, tol=2.0):
    out = []
    for v in sorted(values):
        if out and v - out[-1][-1] <= tol:
            out[-1].append(v)
        else:
            out.append([v])
    return [sum(c) / len(c) for c in out]


def _join(items):
    """text items of one cell -> text: lines top to bottom, each line along its writing direction; Persian re-ordered"""
    if not items:
        return ''
    ux, uy = items[0][3], items[0][4]
    placed = sorted(((-(-x * uy + y * ux), x * ux + y * uy, size, s) for x, y, size, _, _, s in items))
    lines = []
    for down, along, size, s in placed:
        if not lines or down - lines[-1][0] > max(size * 0.6, 1.0):
            lines.append((down, []))
        lines[-1][1].append((along, s))
    out = []
    for _, parts in lines:
        s = ''.join(p for _, p in sorted(parts, key=lambda p: p[0]))
        if re.search('[؀-ۿﭐ-﻿]', s):        # drawn left to right: turn back, keep Latin / digits
            s = re.sub(r'[A-Za-z0-9][A-Za-z0-9 .,/:%_-]*[A-Za-z0-9%]|[A-Za-z0-9]', lambda m: m.group()[::-1], s[::-1])
            s = unicodedata.normalize('NFKC', s)
        out.append(s.strip())
    return ' '.join(x for x in out if x)


def grids(texts, lines, tol=1.8):
    """-> the tables of one page, top first: lists of rows of cell text"""
    boxes = [(x0 - tol, y0 - tol, x1 + tol, y1 + tol) for x0, y0, x1, y1 in lines]
    pairs = [(i, j) for i, a in enumerate(boxes) for j in range(i + 1, len(boxes))
             if a[0] <= boxes[j][2] and boxes[j][0] <= a[2] and a[1] <= boxes[j][3] and boxes[j][1] <= a[3]]
    found = []
    for g in _groups(len(lines), pairs):
        hor = [lines[i] for i in g if lines[i][2] - lines[i][0] >= lines[i][3] - lines[i][1]]
        ver = [lines[i] for i in g if lines[i][2] - lines[i][0] < lines[i][3] - lines[i][1]]
        xs = _cluster([(a[0] + a[2]) / 2 for a in ver])
        ys = _cluster([(a[1] + a[3]) / 2 for a in hor])[::-1]
        if len(xs) < 3 or len(ys) < 3:
            continue
        rows, cols = len(ys) - 1, len(xs) - 1

        def drawn(segs, at, mid, axis):
            other = 1 - axis
            return any(abs((s[other] + s[other + 2]) / 2 - at) <= tol and s[axis] - tol <= mid <= s[axis + 2] + tol for s in segs)

        join = []
        for r in range(rows):
            for c in range(cols):
                if r + 1 < rows and not drawn(hor, ys[r + 1], (xs[c] + xs[c + 1]) / 2, 0):
                    join.append((r * cols + c, (r + 1) * cols + c))
                if c + 1 < cols and not drawn(ver, xs[c + 1], (ys[r] + ys[r + 1]) / 2, 1):
                    join.append((r * cols + c, r * cols + c + 1))
        inside = {}
        for t in texts:
            x, y, size, ux, uy = t[:5]
            px, py = x + ux * 0.4 - uy * size * 0.3, y + uy * 0.4 + ux * size * 0.3
            c = next((i for i in range(cols) if xs[i] <= px < xs[i + 1]), None)
            r = next((i for i in range(rows) if ys[i + 1] <= py < ys[i]), None)
            if c is not None and r is not None:
                inside.setdefault(r * cols + c, []).append(t)
        grid = [[''] * cols for _ in range(rows)]
        for region in _groups(rows * cols, join):
            s = _join([t for k in region for t in inside.get(k, [])])
            for k in region:
                grid[k // cols][k % cols] = s
        if any(any(row) for row in grid):
            found.append((ys[0], grid))
    return [g for _, g in sorted(found, key=lambda f: -f[0])]


def _number(s):
    t = s.replace(',', '').strip()
    if re.fullmatch(r'-?\d+(\.\d+)?%', t):
        return round(float(t[:-1]) / 100, 6)
    if re.fullmatch(r'-?(0|[1-9]\d*)(\.\d+)?', t):
        return float(t)
    return s or None


def records(path):
    """every table with a header row naming a tag column -> (headers, rows, report date or '', notes)"""
    headers, out, date, notes = None, [], '', []
    for p, (texts, lines) in enumerate(pages(path), 1):
        for grid in grids(texts, lines):
            head = next((i for i, r in enumerate(grid[:6])
                         if len(set(filter(None, r))) >= 3 and any(re.search(r'\btag\b', x, re.I) for x in r)), None)
            for r in grid[:head or 0]:
                m = re.search(r'20\d\d/\d\d/\d\d', ' '.join(r))
                date = date or (m.group() if m else '')
            if head is None:
                continue
            names = [x or 'Col%d' % (i + 1) for i, x in enumerate(grid[head])]
            keep = [i for i, x in enumerate(names) if i == 0 or x != names[i - 1]]         # a merged header cell
            names = [names[i] for i in keep]
            if headers is None:
                headers = names
            elif names != headers:
                notes.append('page %d: a table with other columns was left out: %s' % (p, ', '.join(names[:6])))
                continue
            tag = next(i for i, x in enumerate(names) if re.search(r'\btag\b', x, re.I))
            block = []
            for r in grid[head + 1:]:
                row = [r[i] for i in keep]
                if any(re.match(r'\s*(grand )?total\b', x, re.I) for x in row):
                    for i, x in enumerate(row):                     # the print's own totals check what was read
                        v = _number(x)
                        if isinstance(v, float) and re.search(r'qty|quantity|received', names[i], re.I) and '%' not in x:
                            got = sum(b[i] for b in block if isinstance(b[i], float))
                            ok = abs(got - v) <= max(1.0, 0.002 * abs(v))
                            notes.append('%s: rows add up to %g, the PDF total says %g%s'
                                         % (names[i], got, v, '' if ok else '  <-- CHECK'))
                    block = []
                    continue
                if not row[tag] or len(set(filter(None, row))) < 2:
                    continue
                values = [_number(x) for x in row]
                block.append(values)
                out.append(values)
    if not out:
        raise ValueError('no table with a "Tag" column was found in the PDF (a scanned PDF has no text to read)')
    return headers, out, date, notes


# ---------------------------------------------------------------- Excel
def write_xlsx(path, sheet, rows):
    def cell(r, c, v):
        n, ref = c + 1, ''
        while n:
            n, k = divmod(n - 1, 26)
            ref = chr(65 + k) + ref
        ref += str(r)
        if v is None:
            return ''
        if isinstance(v, float):
            return '<c r="%s"><v>%r</v></c>' % (ref, v)
        v = re.sub('[^\t\n\r\x20-퟿-�]', '', str(v))
        return '<c r="%s" t="inlineStr"><is><t xml:space="preserve">%s</t></is></c>' % (ref, escape(v))

    data = ''.join('<row r="%d">%s</row>' % (r, ''.join(cell(r, c, v) for c, v in enumerate(row)))
                   for r, row in enumerate(rows, 1))
    ns = 'http://schemas.openxmlformats.org/'
    ct = 'application/vnd.openxmlformats-officedocument.spreadsheetml.'
    parts = {
        '[Content_Types].xml': '<Types xmlns="%spackage/2006/content-types"><Default Extension="rels" ContentType='
        '"application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" ContentType="%ssheet.main+xml"/><Override PartName="/xl/worksheets/sheet1.xml" '
        'ContentType="%sworksheet+xml"/></Types>' % (ns, ct, ct),
        '_rels/.rels': '<Relationships xmlns="%spackage/2006/relationships"><Relationship Id="rId1" Type="%sofficeDocument/'
        '2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>' % (ns, ns),
        'xl/workbook.xml': '<workbook xmlns="%sspreadsheetml/2006/main" xmlns:r="%sofficeDocument/2006/relationships">'
        '<sheets><sheet name="%s" sheetId="1" r:id="rId1"/></sheets></workbook>' % (ns, ns, escape(sheet)),
        'xl/_rels/workbook.xml.rels': '<Relationships xmlns="%spackage/2006/relationships"><Relationship Id="rId1" Type='
        '"%sofficeDocument/2006/relationships/worksheet" Target="worksheets/sheet1.xml"/></Relationships>' % (ns, ns),
        'xl/worksheets/sheet1.xml': '<worksheet xmlns="%sspreadsheetml/2006/main"><sheetData>%s</sheetData></worksheet>' % (ns, data),
    }
    with zipfile.ZipFile(path, 'w', zipfile.ZIP_DEFLATED) as z:
        for name, text in parts.items():
            z.writestr(name, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + text)


def to_excel(pdf, xlsx, log=print):
    """writes the PDF's tag table as an .xlsx (header in row 1); returns the number of rows"""
    headers, rows, date, notes = records(pdf)
    if date:
        headers, rows = headers + ['Report date'], [r + [date] for r in rows]
    write_xlsx(xlsx, 'DWG', [headers] + rows)
    for n in notes:
        log('   PDF ' + n)
    log('   PDF -> Excel: %d rows, %d columns' % (len(rows), len(headers)))
    return len(rows)


def selftest():
    box = lambda x0, y0, x1, y1: [(x0, y0, x1, y0), (x0, y1, x1, y1), (x0, y0, x0, y1), (x1, y0, x1, y1)]
    lines = box(0, 0, 30, 30) + [(0, 20, 30, 20), (10, 10, 30, 10), (10, 0, 10, 30), (20, 0, 20, 30)]
    t = lambda x, y, s: (x, y, 6, 1.0, 0.0, s)
    g = grids([t(1, 22, 'Unit'), t(11, 22, 'Tag'), t(21, 22, 'Qty'), t(2, 10, '52'), t(11, 12, 'A'), t(21, 12, '1.5'),
               t(11, 2, 'B'), t(21, 2, '2')], lines)[0]
    assert g == [['Unit', 'Tag', 'Qty'], ['52', 'A', '1.5'], ['52', 'B', '2']], g          # unit cell merged over two rows
    assert _number('86%') == 0.86 and _number('1,234.5') == 1234.5 and _number('0012') == '0012' and _number('') is None
    print('pdftable selftest OK')


if __name__ == '__main__':
    if sys.argv[1] == '--selftest':
        selftest()
    else:
        to_excel(sys.argv[1], sys.argv[2] if len(sys.argv) > 2 else sys.argv[1] + '.xlsx')
