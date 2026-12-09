"""Read PowerPoint (.pptx) and Word (.docx) files with the standard library: text, tables and chart data.

parse(path) -> {'DocText': [...], 'DocTable': [...], 'DocChart': [...]}, rows as dicts with
    Part      slide number (PowerPoint) or section number (Word: counts headings)
    PartTitle slide title / current heading
Charts keep the numbers PowerPoint/Word cached from the Excel data behind them (what the chart shows).
Pictures (pasted tables as images, EMF, PNG) hold no data and are only counted.
Also: office_convert() turns .xls/.xlsb/.ppt/.doc into the x-format through the installed Office (offline).
"""
import datetime as dt, os, posixpath, re, subprocess, zipfile
import xml.etree.ElementTree as ET

NS = {'a': 'http://schemas.openxmlformats.org/drawingml/2006/main',
      'p': 'http://schemas.openxmlformats.org/presentationml/2006/main',
      'c': 'http://schemas.openxmlformats.org/drawingml/2006/chart',
      'w': 'http://schemas.openxmlformats.org/wordprocessingml/2006/main',
      'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships',
      'rel': 'http://schemas.openxmlformats.org/package/2006/relationships'}
A, P, C, W, R = (('{%s}' % NS[k]) for k in ('a', 'p', 'c', 'w', 'r'))


def _num(s):
    try:
        v = float(str(s).replace(',', ''))
        return v if v == v else None
    except (TypeError, ValueError):
        return None


def _rels(z, part):
    d, f = posixpath.split(part)
    rp = posixpath.join(d, '_rels', f + '.rels')
    if rp not in z.namelist():
        return {}
    out = {}
    for r in ET.fromstring(z.read(rp)):
        t = r.get('Target')
        out[r.get('Id')] = t if r.get('TargetMode') == 'External' else posixpath.normpath(posixpath.join(d, t))
    return out


def _text(el, tag):
    return ''.join(t.text or '' for t in el.iter(tag)).strip()


def _chart(z, part, doc, partno, chartno):
    """one chart part -> rows (series x point) with category and value"""
    root = ET.fromstring(z.read(part))
    title_el = root.find(f'.//{C}title')
    title = _text(title_el, A + 't') if title_el is not None else ''
    rows, sno = [], 0
    for ser in root.iter(C + 'ser'):
        sno += 1
        tx = ser.find(C + 'tx')
        sname = (_text(tx, C + 'v') or _text(tx, A + 't')) if tx is not None else f'Series {sno}'
        cat_el = ser.find(C + 'cat') if ser.find(C + 'cat') is not None else ser.find(C + 'xVal')
        val_el = ser.find(C + 'val') if ser.find(C + 'val') is not None else ser.find(C + 'yVal')
        cats, is_date = {}, False
        if cat_el is not None:
            fc = cat_el.find(f'.//{C}formatCode')
            is_date = fc is not None and bool(re.search(r'[dy]', (fc.text or '').lower())) and 'general' not in (fc.text or '').lower()
            for pt in cat_el.iter(C + 'pt'):
                v = pt.find(C + 'v')
                cats[int(pt.get('idx'))] = v.text if v is not None else None
        vals = {}
        if val_el is not None:
            for pt in val_el.iter(C + 'pt'):
                v = pt.find(C + 'v')
                vals[int(pt.get('idx'))] = _num(v.text) if v is not None else None
        for i in sorted(set(cats) | set(vals)):
            cat = cats.get(i)
            n = _num(cat)
            if is_date and n and 20000 < n < 80000:
                cat = (dt.date(1899, 12, 30) + dt.timedelta(days=int(n))).isoformat()
            rows.append({'DocType': doc, 'Part': partno, 'ChartNo': chartno, 'ChartTitle': title[:400] or None,
                         'SeriesNo': sno, 'SeriesName': (sname or '')[:400] or None, 'PointNo': i,
                         'Category': (str(cat)[:400] if cat is not None else None), 'Value': vals.get(i)})
    return rows


def _table(tbl, cell_tag, row_tag, text_tag, doc, partno, tno, title):
    out = []
    for ri, tr in enumerate(tbl.iter(row_tag), 1):
        for ci, tc in enumerate([c for c in tr if c.tag == cell_tag], 1):
            v = ' '.join(_text(p, text_tag) for p in tc.iter(A + 'p' if doc == 'PowerPoint' else W + 'p')).strip()
            if v:
                out.append({'DocType': doc, 'Part': partno, 'PartTitle': title, 'TableNo': tno, 'RowNo': ri, 'ColNo': ci,
                            'Value': v[:4000], 'NumValue': _num(v.replace('%', '')) if len(v) < 40 else None})
    return out


def parse_pptx(path):
    z = zipfile.ZipFile(path)
    res = {'DocText': [], 'DocTable': [], 'DocChart': []}
    pres = ET.fromstring(z.read('ppt/presentation.xml'))
    prels = _rels(z, 'ppt/presentation.xml')
    slides = [prels[s.get(R + 'id')] for s in pres.iter(P + 'sldId')]
    pictures = 0
    for sno, part in enumerate(slides, 1):
        root = ET.fromstring(z.read(part))
        rels = _rels(z, part)
        title, item = None, 0
        for sp in root.iter(P + 'sp'):
            ph = sp.find(f'.//{P}ph')
            if ph is not None and ph.get('type') in ('title', 'ctrTitle'):
                title = _text(sp, A + 't')[:400] or None
                break
        for sp in root.iter(P + 'sp'):
            nm = sp.find(f'.//{P}cNvPr')
            shape = nm.get('name') if nm is not None else None
            for para in sp.iter(A + 'p'):
                t = _text(para, A + 't')
                if t:
                    item += 1
                    res['DocText'].append({'DocType': 'PowerPoint', 'Part': sno, 'PartTitle': title, 'ItemNo': item,
                                           'Shape': (shape or '')[:200] or None, 'Text': t[:4000]})
        for tno, tbl in enumerate(root.iter(A + 'tbl'), 1):
            res['DocTable'] += _table(tbl, A + 'tc', A + 'tr', A + 't', 'PowerPoint', sno, tno, title)
        cno = 0
        for gf in root.iter(C + 'chart'):
            target = rels.get(gf.get(R + 'id'))
            if target and target in z.namelist():
                cno += 1
                res['DocChart'] += [dict(r, PartTitle=title) for r in _chart(z, target, 'PowerPoint', sno, cno)]
        pictures += sum(1 for _ in root.iter(P + 'pic'))
    z.close()
    return res, len(slides), pictures


def parse_docx(path):
    z = zipfile.ZipFile(path)
    res = {'DocText': [], 'DocTable': [], 'DocChart': []}
    part = 'word/document.xml'
    rels = _rels(z, part)
    body = ET.fromstring(z.read(part)).find(W + 'body')
    sec, title, item, tno, cno = 0, None, 0, 0, 0
    for el in body:
        if el.tag == W + 'p':
            st = el.find(f'{W}pPr/{W}pStyle')
            t = _text(el, W + 't')
            if st is not None and re.match(r'(heading|title|عنوان)', (st.get(W + 'val') or ''), re.I) and t:
                sec += 1
                title = t[:400]
            if t:
                item += 1
                res['DocText'].append({'DocType': 'Word', 'Part': sec, 'PartTitle': title, 'ItemNo': item,
                                       'Shape': st.get(W + 'val')[:200] if st is not None else None, 'Text': t[:4000]})
            for ch in el.iter(C + 'chart'):
                target = rels.get(ch.get(R + 'id'))
                if target and target in z.namelist():
                    cno += 1
                    res['DocChart'] += [dict(r, PartTitle=title) for r in _chart(z, target, 'Word', sec, cno)]
        elif el.tag == W + 'tbl':
            tno += 1
            res['DocTable'] += [dict(c, ItemNo=item) for c in _table(el, W + 'tc', W + 'tr', W + 't', 'Word', sec, tno, title)]
    z.close()
    return res, sec, 0


def parse(path):
    return parse_pptx(path) if path.lower().endswith('.pptx') else parse_docx(path)


# ---------------------------------------------------------------- old formats through the installed Office
_PS = {
    'excel': "$a=New-Object -ComObject Excel.Application;$a.DisplayAlerts=$false;$a.AutomationSecurity=3;"
             "try{$d=$a.Workbooks.Open($env:SRC,0,$true);$d.SaveAs($env:DST,51);$d.Close($false)}finally{$a.Quit()}",
    'powerpoint': "$a=New-Object -ComObject PowerPoint.Application;$a.AutomationSecurity=3;"
                  "try{$d=$a.Presentations.Open($env:SRC,$true,$false,$false);$d.SaveAs($env:DST,24);$d.Close()}finally{$a.Quit()}",
    'word': "$a=New-Object -ComObject Word.Application;$a.Visible=$false;$a.DisplayAlerts=0;$a.AutomationSecurity=3;"
            "try{$d=$a.Documents.Open($env:SRC,$false,$true);$d.SaveAs2($env:DST,16);$d.Close($false)}finally{$a.Quit()}",
}
CONVERT = {'.xls': ('excel', '.xlsx'), '.xlsb': ('excel', '.xlsx'), '.ppt': ('powerpoint', '.pptx'), '.doc': ('word', '.docx')}


def office_convert(src):
    """.xls/.xlsb/.ppt/.doc -> new x-format file next to src (macros disabled, source opened read-only)"""
    app, ext = CONVERT[os.path.splitext(src)[1].lower()]
    dst = os.path.splitext(src)[0] + '_conv' + ext
    env = dict(os.environ, SRC=os.path.abspath(src), DST=os.path.abspath(dst))
    r = subprocess.run(['powershell', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-Command', _PS[app]],
                       env=env, capture_output=True, text=True, timeout=900, creationflags=0x08000000 if os.name == 'nt' else 0)
    if not os.path.exists(dst):
        raise RuntimeError(f'{app} could not convert the file: {(r.stderr or r.stdout).strip()[:400]}')
    return dst
